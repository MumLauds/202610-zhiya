"""Run the H11 contract against the H10-A isolated app over verified local HTTPS."""

import argparse
import asyncio
from contextlib import contextmanager
import ctypes
import hashlib
import ipaddress
import logging
import os
import json
from io import BytesIO
from pathlib import Path
import re
import secrets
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
from starlette.responses import JSONResponse
import uvicorn


def openssl(path, *args):
    result = subprocess.run(["openssl", *args], cwd=path, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"OpenSSL {args[0]} failed: {result.stderr.strip()}")


def ca_files(path, scratch, create=False):
    ca, key = path / "ca.pem", path / "ca.key"
    if create and not ca.exists() and not key.exists():
        (scratch / "openssl.cnf").write_text("[req]\ndistinguished_name=cn\n[cn]\n", encoding="ascii")
        openssl(scratch, "req", "-config", "openssl.cnf", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(key), "-out", str(ca), "-sha256", "-days", "14",
                "-subj", "/CN=Zhiya H11 isolated test CA", "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    if not ca.is_file() or not key.is_file():
        raise ValueError("Prepare a complete lab CA in a private directory before starting HTTPS")
    openssl(scratch, "x509", "-in", str(ca), "-noout", "-checkend", "172800")
    return ca, key


def certificates(path, ip, ca_dir=None):
    ca, key = ca_files(ca_dir or path, path, create=ca_dir is None)
    (path / "openssl.cnf").write_text("[req]\ndistinguished_name=cn\n[cn]\n", encoding="ascii")
    openssl(path, "req", "-config", "openssl.cnf", "-newkey", "rsa:2048", "-nodes", "-keyout", "leaf.key",
            "-out", "leaf.csr", "-subj", "/CN=Zhiya H11 isolated test server")
    (path / "extensions.conf").write_text(f"subjectAltName=IP:{ip}\nextendedKeyUsage=serverAuth\n",
                                         encoding="ascii")
    openssl(path, "x509", "-req", "-in", "leaf.csr", "-CA", str(ca), "-CAkey", str(key),
            "-set_serial", "0x" + secrets.token_hex(16), "-extfile", "extensions.conf", "-out", "leaf.pem",
            "-sha256", "-days", "2")
    openssl(path, "verify", "-CAfile", str(ca), "-verify_ip", str(ip), "leaf.pem")
    return ca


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
    first_image = device.get(f.MEDIA + first["page"]["imageRef"], headers=headers)
    assert first_image.status_code == 200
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
    assert int(image.headers["Content-Length"]) == len(image.content)
    assert_visible_jpeg(first_image.content, 1)
    assert_visible_jpeg(image.content, 2)
    if firmware and hasattr(firmware, "h11_probe_jpeg"):
        assert firmware.h11_probe_jpeg(first_image.content, len(first_image.content))
        assert firmware.h11_probe_jpeg(image.content, len(image.content))
        print("PASS firmware baseline JPEG decoder on two authorized TLS responses")
    f.assert_error(device.get(f.MEDIA + first["page"]["imageRef"], headers=headers),
                   404, "RESOURCE_NOT_FOUND")
    web_turn = browser.post("/api/v1/reading-sessions/1/events", headers=f.guardian_headers(),
                            json=f.turn_body(key="web-forward", revision=2, page=3))
    assert web_turn.status_code == 201
    third = assignment(3, 3)
    assert third["revision"] == third["currentPage"] == 3 and third["lastDeviceEvent"] == second["lastDeviceEvent"]
    assert third["page"]["imageRef"] is None and third["page"]["defaultNextPageNumber"] is None
    assert browser.delete(f"{f.PAIRINGS}/{issue['pairingId']}", headers=f.guardian_headers()).status_code == 204
    f.assert_error(device.get(f.ASSIGNMENT, headers=headers), 401, "AUTH_REQUIRED")
    f.assert_error(device.get(f.MEDIA + second["page"]["imageRef"], headers=headers),
                   401, "AUTH_REQUIRED")
    print("PASS H10-A TLS claim, Assignment, mutation, readback, replay, conflict, JPEG and revoke")
    if firmware:
        print("PASS firmware C decoder on live TLS claim and Assignment bodies")


def install_visible_lab_images(f):
    """Replace transparent backend unit fixtures only in this disposable lab."""
    from PIL import Image, ImageDraw
    from app.services.story_media import _pin_store_root
    root = _pin_store_root() / "blobs"
    root.mkdir(parents=True, exist_ok=True)
    pages = {}
    for page, fmt, color in ((1, "PNG", (34, 132, 185)), (2, "WEBP", (220, 95, 42))):
        image = Image.new("RGB", (640, 480), color)
        draw = ImageDraw.Draw(image)
        draw.rectangle((40, 40, 600, 440), outline="white", width=12)
        for index in range(page):
            x = 160 + index * 220
            draw.ellipse((x, 125, x + 130, 255), fill="white")
        draw.rectangle((120, 330, 520, 375), fill=(25, 45, 65))
        out = BytesIO()
        image.save(out, fmt)
        data = out.getvalue()
        name = hashlib.sha256(data).hexdigest() + "." + fmt.lower()
        (root / name).write_bytes(data)
        pages[str(page)] = {"blob": name}
    with f.closing(f.connect()) as db, db:
        db.execute("UPDATE story_versions SET approved_page_media_json=? WHERE id=1", (json.dumps(pages),))


def install_product_lab_book(f):
    """Use the same three approved course pages as the adult product voice lab."""
    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root / "hardware/tools"))
    from h13_product_books import fixture_books, online_pages
    from app.services.story_media import _pin_store_root

    dest = _pin_store_root() / "blobs"
    dest.mkdir(parents=True, exist_ok=True)
    images = {}
    pages = online_pages()
    for page in pages:
        asset = page.get("localPageAsset")
        if not asset:
            continue
        source = (root / asset["assetPath"]).resolve()
        if not source.is_relative_to(root / "hardware/assets/generated-pages"):
            raise ValueError("Unexpected product fixture image")
        data = source.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != asset["sha256"]:
            raise ValueError("Product fixture image digest mismatch")
        name = digest + ".jpg"
        (dest / name).write_bytes(data)
        images[str(page["pageNumber"])] = {"blob": name}
    with f.closing(f.connect()) as db, db:
        db.execute("UPDATE story_versions SET title=?, approved_page_media_json=? WHERE id=1",
                   (fixture_books()[0]["title"], json.dumps(images)))
        for page in pages:
            db.execute("UPDATE story_pages SET body_text=? WHERE version_id=1 AND page_no=?",
                       (page["text"], page["pageNumber"]))


def assert_visible_jpeg(data, page):
    from PIL import Image
    with Image.open(BytesIO(data)) as image:
        assert image.format == "JPEG"
        rgb = image.convert("RGB")
        r, g, b = rgb.getpixel((rgb.width // 2, rgb.height // 16))
        assert (b > r + 50 and b > g + 20) if page == 1 else (r > g + 60 and r > b + 60)
        assert len(rgb.getcolors(rgb.width * rgb.height)) > 4


def refresh_lab_guardian(f):
    """Simulate recent authentication ONLY for the synthetic scratch fixture."""
    path = Path(os.environ["ZHIYA_DB_PATH"]).resolve()
    if path.name != "device.sqlite3" or not path.parent.name.startswith("zhiya-h11-tls-"):
        raise RuntimeError("Refusing authentication refresh outside isolated lab")
    with f.closing(f.connect()) as db, db:
        actual = Path(db.execute("PRAGMA database_list").fetchone()[2]).resolve()
        if actual != path:
            raise RuntimeError("Unexpected lab database")
        now = int(time.time() * 1000)
        count = db.execute("""UPDATE auth_sessions SET authenticated_at=?
            WHERE id=1 AND account_id=1 AND token_digest=? AND revoked_at IS NULL
            AND expires_at>? AND EXISTS (SELECT 1 FROM accounts WHERE id=1
            AND account='guardian-test' AND role='GUARDIAN')""",
            (now, f.token_digest(f.GUARDIAN), now)).rowcount
        if count != 1:
            raise RuntimeError("Synthetic guardian session unavailable")


class QuietAssignment(logging.Filter):
    def filter(self, record):
        message = record.getMessage()
        return not ("route=/api/v1/devices/me/assignment " in message and
                    "status=200 " in message)


def pair_at_console(browser, f, media_fault):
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
        raise RuntimeError(f"Pairing issue failed with HTTP {response.status_code}. "
                           "For expired recent authentication, restart this fixture with the same lab CA.")
    issue = response.json()["data"]
    try:
        print(f"Enter claim {issue['pairingCode']} on the board in a private serial terminal.")
        url = "/api/v1/reading-sessions/1"
        while True:
            action = input("state / next / media404 / mediaslow / revoke: ").strip().lower()
            if action in ("revoke", ""):
                break
            if action in ("media404", "mediaslow"):
                media_fault[:] = [action]
                print("Armed for the next authorized JPEG request.")
                continue
            if action not in ("state", "next"):
                continue
            reply = browser.get(url, headers=f.guardian_headers())
            reply.raise_for_status()
            snapshot = reply.json()["data"]["session"]
            page, revision = snapshot["currentPage"], snapshot["revision"]
            if action == "next":
                turn = browser.post(url + "/events", headers=f.guardian_headers(),
                                    json=f.turn_body(key="lan-" + secrets.token_hex(8), revision=revision, page=page + 1))
                print(f"Web page turn returned HTTP {turn.status_code}")
            else:
                print(f"Web page {page}, revision {revision}")
    finally:
        revoked = browser.delete(f"{f.PAIRINGS}/{issue['pairingId']}", headers=f.guardian_headers())
        if revoked.status_code != 204:
            raise RuntimeError(f"Revoke failed with HTTP {revoked.status_code}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", required=True, type=Path, help="Independent main repository root")
    parser.add_argument("--serve", action="store_true", help="Keep isolated fixtures running until interrupted")
    parser.add_argument('--guided', action='store_true', help='Skip duplicate console exit prompt')
    parser.add_argument("--console", action="store_true", help="Confirm board pairing in a private local terminal")
    parser.add_argument("--lan", type=ipaddress.IPv4Address, help="Explicit private-LAN bind address")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--ca-out", type=Path, help="Optional new file for the public test CA")
    parser.add_argument("--lab-ca-dir", type=Path, help="Private directory outside both repositories for a reusable test CA")
    parser.add_argument("--prepare-ca", action="store_true", help="Create or check the reusable CA without opening a listener")
    parser.add_argument("--wire-library", type=Path, help="Use the compiled firmware decoder on wire data")
    parser.add_argument("--product-fixture", action="store_true", help="Expose the approved product lab book")
    args = parser.parse_args()
    if args.product_fixture and not args.serve:
        parser.error("--product-fixture requires --serve")
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if args.lan and (not args.serve or not args.port or not (args.ca_out or args.lab_ca_dir) or
                     not any(args.lan in ipaddress.ip_network(net) for net in networks)):
        parser.error("--lan requires --serve, --port and a lab CA on a private IPv4 host")
    if not 0 <= args.port <= 65535:
        parser.error("--port must be in 0..65535")
    if args.ca_out and args.ca_out.exists():
        parser.error("--ca-out must be a new file")
    if args.console and (not args.serve or not sys.stdin.isatty() or not sys.stdout.isatty()):
        parser.error("--console requires --serve and an interactive terminal")
    if args.lab_ca_dir:
        args.lab_ca_dir = args.lab_ca_dir.resolve()
        if (not args.lab_ca_dir.is_dir() or any(args.lab_ca_dir.is_relative_to(root) for root in
                (Path(__file__).resolve().parents[3], args.backend.resolve()))):
            parser.error("Pass an existing, private lab CA directory outside both repositories")
    if args.prepare_ca:
        if not args.lab_ca_dir or args.serve or args.lan or args.ca_out:
            parser.error("--prepare-ca requires --lab-ca-dir and no listener or CA export")
        with tempfile.TemporaryDirectory(prefix="zhiya-h11-ca-") as scratch:
            ca, _ = ca_files(args.lab_ca_dir, Path(scratch), create=True)
            print(f"Lab CA ready: {ca}")
        return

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
        if hasattr(firmware, "h11_probe_jpeg"):
            firmware.h11_probe_jpeg.argtypes = (ctypes.c_char_p, ctypes.c_size_t)
            firmware.h11_probe_jpeg.restype = ctypes.c_bool
    with tempfile.TemporaryDirectory(prefix="zhiya-h11-tls-") as scratch, MonkeyPatch.context() as mp:
        path = Path(scratch)
        f.database.__wrapped__(path, mp)
        with f.closing(f.connect()) as db, db:
            db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES (1,3,'web-page-text','')")
            db.execute("UPDATE story_pages SET default_next_page_number=3 WHERE version_id=1 AND page_no=2")
        mp.setattr(story_media, "_pin_store_root", lambda: path / "pins")
        if args.product_fixture:
            install_product_lab_book(f)
        else:
            install_visible_lab_images(f)
        if args.guided:
            mp.setattr(f, 'refresh_lab_guardian', lambda: refresh_lab_guardian(f), raising=False)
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
        media_fault = []
        from h14_specialized import FaultControl
        special = FaultControl()
        if args.guided:
            mp.setattr(f, "h14_fault", special, raising=False)
        if args.console:
            @app.middleware("http")
            async def fault_next_authorized_picture(request, call_next):
                response = await call_next(request)
                if (request.method == "GET" and request.url.path == f.ASSIGNMENT
                        and response.status_code == 200 and special.assignment_blocked()):
                    import uuid
                    rid = getattr(request.state, "request_id", None) or uuid.uuid4().hex
                    print("H14 Assignment fault: authorized response replaced with 503", flush=True)
                    return JSONResponse({"error": {"code": "DEPENDENCY_UNAVAILABLE",
                        "message": "Isolated H14 fault", "retryable": True}, "requestId": rid},
                        status_code=503, headers={"Cache-Control": "private, no-store",
                        "X-Content-Type-Options": "nosniff", "X-Request-ID": rid})
                if (request.method == "GET" and request.url.path.startswith(f.MEDIA)
                        and response.status_code == 200 and special.consume_slow()):
                    try:
                        await asyncio.sleep(4)
                    finally:
                        special.finish_slow()
                    return response
                if (media_fault and request.method == "GET" and request.url.path.startswith(f.MEDIA)
                        and response.status_code == 200):
                    fault = media_fault.pop()
                    if fault == "media404":
                        return JSONResponse({"error": {"code": "RESOURCE_NOT_FOUND"}}, status_code=404,
                                            headers={"Cache-Control": "private, no-store",
                                                     "X-Content-Type-Options": "nosniff"})
                    await asyncio.sleep(4)
                return response
        ca = certificates(path, ip, args.lab_ca_dir)
        trust = ssl.create_default_context(cafile=str(ca))
        with server(path, app, ip, args.port) as origin:
            if args.ca_out:
                with args.ca_out.open("xb") as target, ca.open("rb") as source:
                    shutil.copyfileobj(source, target)
            if args.serve:
                print(f"Isolated HTTPS listening at {origin}. Ctrl+C removes the scratch DB and leaf keys.")
                try:
                    if args.console:
                        with httpx.Client(base_url=origin, verify=trust, trust_env=False) as browser:
                            pair_at_console(browser, f, media_fault)
                            if not args.guided:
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
