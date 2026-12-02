"""Run the H11 contract against the H10-A isolated app over verified local HTTPS."""

import argparse
from contextlib import contextmanager
import ctypes
import hashlib
import ipaddress
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
from threading import Thread
import time

import httpx
from pytest import MonkeyPatch
import uvicorn


def certificates(path, ip):
    def openssl(*args):
        result = subprocess.run(["openssl", *args], cwd=path, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f"OpenSSL {args[0]} failed: {result.stderr.strip()}")

    (path / "openssl.cnf").write_text("[req]\ndistinguished_name=cn\n[cn]\n", encoding="ascii")
    openssl("req", "-config", "openssl.cnf", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key",
            "-out", "ca.pem", "-sha256", "-days", "2", "-subj", "/CN=Zhiya H11 isolated test CA",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    openssl("req", "-config", "openssl.cnf", "-newkey", "rsa:2048", "-nodes", "-keyout", "leaf.key", "-out",
            "leaf.csr", "-subj", "/CN=Zhiya H11 isolated test server")
    (path / "extensions.conf").write_text(f"subjectAltName=IP:{ip}\nextendedKeyUsage=serverAuth\n",
                                         encoding="ascii")
    openssl("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
            "-CAcreateserial", "-extfile", "extensions.conf", "-out", "leaf.pem",
            "-sha256", "-days", "2")


@contextmanager
def server(path, app, ip, port):
    with socket.socket() as listener:
        listener.bind((str(ip), port))
        config = uvicorn.Config(app, ssl_keyfile=str(path / "leaf.key"),
                                ssl_certfile=str(path / "leaf.pem"), access_log=False,
                                log_level="warning", lifespan="on")
        worker = uvicorn.Server(config)
        task = Thread(target=worker.run, kwargs={"sockets": [listener]}, daemon=True)
        task.start()
        try:
            limit = time.monotonic() + 10
            while task.is_alive() and not worker.started and time.monotonic() < limit:
                task.join(0.02)
            if not worker.started:
                raise RuntimeError("Isolated H10-A did not start")
            yield f"https://{ip}:{listener.getsockname()[1]}"
        finally:
            worker.should_exit = True
            task.join(10)
            if task.is_alive():
                raise RuntimeError("Isolated H10-A did not stop")


def exercise(browser, device, fixtures, firmware):
    f = fixtures
    issued = browser.post(f.PAIRINGS, headers=f.guardian_headers(), json=f.issue_body())
    assert issued.status_code == 201
    issue = f.assert_data(issued, 201)
    claim_response = device.post(f.CLAIM, json=f.claim_body(issue["pairingCode"]))
    assert claim_response.status_code == 201
    claim = f.assert_data(claim_response, 201)
    assert set(claim) == {"deviceId", "accessToken", "expiresAt"}
    if firmware:
        raw = ctypes.create_string_buffer(claim_response.content)
        assert firmware.h11_probe_claim(raw, len(claim_response.content), f.DEVICE.encode("ascii"))
        assert raw.value == b""
    headers = f.device_headers(claim["accessToken"])

    def assignment(page, revision):
        response = device.get(f.ASSIGNMENT, headers=headers)
        data = f.assert_data(response, 200)
        if firmware:
            assert firmware.h11_probe_assignment(response.content, len(response.content), page, revision)
        return data

    first = assignment(1, 1)
    assert first["currentPage"] == first["revision"] == 1
    assert first["page"]["defaultNextPageNumber"] == 2
    accepted = f.assert_data(device.post(f.EVENTS, headers=headers, json=f.turn_body()), 201)
    # Act as if the device lost the success reply, then read the authoritative receipt.
    second = assignment(2, 2)
    assert second["revision"] == second["currentPage"] == 2
    assert second["lastDeviceEvent"] == {**accepted, "clientEventId": "turn-1"}
    assert f.assert_data(device.post(f.EVENTS, headers=headers, json=f.turn_body()), 200) == accepted
    f.assert_error(device.post(f.EVENTS, headers=headers, json=f.turn_body(key="stale")),
                   409, "SESSION_CONFLICT")

    web_page = browser.get("/api/v1/reading-sessions/1", headers=f.guardian_headers())
    assert web_page.status_code == 200 and web_page.json()["data"]["session"]["revision"] == 2
    image = device.get(f.MEDIA + second["page"]["imageRef"], headers=headers)
    assert image.status_code == 200 and image.headers["Content-Type"] == "image/jpeg"
    assert image.headers["Cache-Control"] == "private, no-store"
    assert image.headers["X-Content-Type-Options"] == "nosniff" and image.content[:2] == b"\xff\xd8"
    f.assert_error(device.get(f.MEDIA + first["page"]["imageRef"], headers=headers),
                   404, "RESOURCE_NOT_FOUND")
    web_turn = browser.post("/api/v1/reading-sessions/1/events", headers=f.guardian_headers(),
                            json=f.turn_body(key="web-forward", revision=2, page=3))
    assert web_turn.status_code == 201
    third = assignment(3, 3)
    assert third["revision"] == third["currentPage"] == 3 and third["lastDeviceEvent"] == second["lastDeviceEvent"]
    assert browser.delete(f"{f.PAIRINGS}/{issue['pairingId']}", headers=f.guardian_headers()).status_code == 204
    f.assert_error(device.get(f.ASSIGNMENT, headers=headers), 401, "AUTH_REQUIRED")
    print("PASS H10-A TLS claim, Assignment, mutation, readback, replay, conflict, JPEG and revoke")
    if firmware:
        print("PASS firmware C decoder on live TLS claim and Assignment bodies")


def pair_at_console(browser, f):
    public = input("Enter the public pairing string shown on the board: ").strip()
    parsed = re.fullmatch(
        r"ZYPAIR/1:([A-Za-z0-9_-]{16,64}):([A-Za-z0-9_-]{42}[AEIMQUYcgkosw048])(?::([0-9a-f]{4}-[0-9a-f]{4}))?",
        public,
    )
    if not parsed:
        raise ValueError("Invalid public pairing format")
    device_id, commitment, supplied = parsed.groups()
    digest = hashlib.sha256(commitment.encode("ascii")).hexdigest()
    short = digest[:4] + "-" + digest[4:8]
    if supplied and supplied != short:
        raise ValueError("Public fingerprint does not match")
    if input(f"Confirm the board fingerprint {short} (yes/no): ").strip().lower() != "yes":
        return
    payload = {**f.issue_body(device=device_id), "deviceCommitment": commitment}
    response = browser.post(f.PAIRINGS, headers=f.guardian_headers(), json=payload)
    if response.status_code != 201:
        raise RuntimeError(f"Pairing issue failed with HTTP {response.status_code}")
    issue = response.json()["data"]
    try:
        input(f"Enter claim {issue['pairingCode']} on the board, then press Enter here to revoke and stop: ")
    finally:
        revoked = browser.delete(f"{f.PAIRINGS}/{issue['pairingId']}", headers=f.guardian_headers())
        if revoked.status_code != 204:
            raise RuntimeError(f"Revoke failed with HTTP {revoked.status_code}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", required=True, type=Path, help="Independent #141 repository root")
    parser.add_argument("--serve", action="store_true", help="Keep isolated fixtures running until interrupted")
    parser.add_argument("--console", action="store_true", help="Confirm board pairing in a private local terminal")
    parser.add_argument("--lan", type=ipaddress.IPv4Address, help="Explicit private-LAN bind address")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--ca-out", type=Path, help="Optional new file for the public test CA")
    parser.add_argument("--wire-library", type=Path, help="Use the compiled firmware decoder on wire data")
    args = parser.parse_args()
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if args.lan and (not args.serve or not args.port or not args.ca_out or
                     not any(args.lan in ipaddress.ip_network(net) for net in networks)):
        parser.error("--lan requires --serve, --port and --ca-out on a private IPv4 host")
    if not 0 <= args.port <= 65535:
        parser.error("--port must be in 0..65535")
    if args.ca_out and args.ca_out.exists():
        parser.error("--ca-out must be a new file")
    if args.console and (not args.serve or not sys.stdin.isatty() or not sys.stdout.isatty()):
        parser.error("--console requires --serve and an interactive terminal")

    backend = args.backend.resolve() / "backend"
    sys.path[:0] = [str(backend), str(backend / "tests")]
    import test_device_a2_a3_integration as f
    from app.services import story_media

    ip = args.lan or ipaddress.IPv4Address("127.0.0.1")
    firmware = None
    if args.wire_library:
        firmware = ctypes.CDLL(str(args.wire_library.resolve()))
        firmware.h11_probe_claim.argtypes = (ctypes.POINTER(ctypes.c_char), ctypes.c_size_t, ctypes.c_char_p)
        firmware.h11_probe_claim.restype = ctypes.c_bool
        firmware.h11_probe_assignment.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint64, ctypes.c_uint64)
        firmware.h11_probe_assignment.restype = ctypes.c_bool
    with tempfile.TemporaryDirectory(prefix="zhiya-h11-tls-") as scratch, MonkeyPatch.context() as mp:
        path = Path(scratch)
        f.database.__wrapped__(path, mp)
        with f.closing(f.connect()) as db, db:
            db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES (1,3,'web-page-text','')")
            db.execute("UPDATE story_pages SET default_next_page_number=3 WHERE version_id=1 AND page_no=2")
        mp.setattr(story_media, "_pin_store_root", lambda: path / "pins")
        f.install_pinned_images()
        outbound = []

        async def tripwire(*_args, **_kwargs):
            outbound.append(True)
            raise RuntimeError("Provider calls are disabled in H11")

        for owner, names in ((f.ModelGateway, ("generate", "generate_detailed")),
                             (f.VoiceGateway, ("transcribe", "synthesize"))):
            for name in names:
                mp.setattr(owner, name, tripwire)
        app = f.create_app(f.Settings(), f.SpeechSettings(), yaya_settings=f.YayaSettings(),
                           isolated_device_routes=True)
        certificates(path, ip)
        trust = ssl.create_default_context(cafile=str(path / "ca.pem"))
        with server(path, app, ip, args.port) as origin:
            if args.ca_out:
                with args.ca_out.open("xb") as target, (path / "ca.pem").open("rb") as source:
                    shutil.copyfileobj(source, target)
            if args.serve:
                print(f"Isolated HTTPS listening at {origin}. Ctrl+C removes the scratch DB and private keys.")
                try:
                    if args.console:
                        with httpx.Client(base_url=origin, verify=trust, trust_env=False) as browser:
                            pair_at_console(browser, f)
                            input("Check that the board cleared the read view, then press Enter to stop: ")
                    else:
                        while True:
                            time.sleep(1)
                except KeyboardInterrupt:
                    pass
            else:
                with httpx.Client(base_url=origin, trust_env=False) as untrusted:
                    try:
                        untrusted.get(f.ASSIGNMENT)
                    except httpx.ConnectError as exc:
                        if "CERTIFICATE_VERIFY_FAILED" not in str(exc):
                            raise
                    else:
                        raise AssertionError("System roots accepted the unsigned lab CA")
                with httpx.Client(base_url=origin, verify=trust, trust_env=False) as browser, \
                        httpx.Client(base_url=origin, verify=trust, trust_env=False) as device:
                    exercise(browser, device, f, firmware)
        assert not outbound


if __name__ == "__main__":
    main()
