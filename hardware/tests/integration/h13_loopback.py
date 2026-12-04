"""Run the #179 B simulation over the H11 test TLS listener and fixtures."""

import argparse
import asyncio
from contextlib import asynccontextmanager, closing
import io
import ipaddress
from pathlib import Path
import secrets
import ssl
import sys
import tempfile
import time
import wave

from fastapi import FastAPI
import httpx
from pytest import MonkeyPatch
from starlette.responses import JSONResponse, Response

from h11_loopback import ca_files, certificates, pair_at_console, server

PREFIX = "/api/v1/devices/me"
OPERATIONS = ("ask", "asr", "tts")
PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def clock():
    return time.time_ns() // 1_000_000


def seed(path, config, f, ask, voice, mp):
    from app.db import yaya_agent as ledger
    from app.db.device_b_migration import migrate_device_b_capabilities
    from app.db.device_b_receipt_migration import migrate_device_b_receipts
    from app.services.device_capability_draft import set_simulated_gate

    f.seed_device_database(path, mp, config)
    with closing(f.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for ddl in ledger.SCHEMA:
            db.execute(ddl)
        ledger.pin_new_session(db, ask.SETTINGS, 1, 1)
        now = clock()
        ledger.grant_input_consent(1, 1, now + 300_000,
                                   notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION,
                                   connection=db, now_ms=now)
        db.execute("UPDATE story_pages SET body_text='小兔在森林里散步。' WHERE version_id=1 AND page_no=1")
    with closing(f.connect()) as db:
        migrate_device_b_capabilities(db)
        migrate_device_b_receipts(db)
        with db:
            db.execute("BEGIN IMMEDIATE")
            for op in OPERATIONS:
                set_simulated_gate(db, op, True)
            db.executemany("INSERT INTO draft_device_voice_consents VALUES (?,?,?,?,?,?)",
                           [(1, op, "fixture-1", voice.generation, now, now + 300_000)
                            for op in ("asr", "tts")])


def router(a, b, f, fault):
    @asynccontextmanager
    async def lifespan(_app):
        async with a.router.lifespan_context(a), b.router.lifespan_context(b):
            yield

    app = FastAPI(lifespan=lifespan)
    b_paths = {"/assignment", "/questions", "/voice/transcriptions", "/voice/syntheses"}

    async def dispatch(scope, receive, send):
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        path = scope["path"]
        suffix = path.removeprefix(PREFIX)
        if path.startswith(PREFIX + "/") and (
            suffix in b_paths or suffix.startswith(("/paid-operations/", "/media/audio-"))
        ):
            async def report(message):
                if (fault and message["type"] == "http.response.start" and
                    fault[0][0] == suffix and message["status"] in (200, 201)):
                    _suffix, mode = fault.pop()
                    if mode == "slow":
                        await asyncio.sleep(4)
                    elif mode == "unknown":
                        response = JSONResponse(
                            {"error": {"code": "REQUEST_OUTCOME_UNKNOWN",
                                       "message": "Isolated result loss", "retryable": False},
                             "requestId": "isolated-fault"}, status_code=504,
                            headers={"Cache-Control": "private, no-store",
                                     "X-Request-ID": "isolated-fault"})
                        await response(scope, receive, send)
                        report.replaced = True
                        return
                if not report.replaced:
                    await send(message)

            report.replaced = False
            await b(scope, receive, report)
        elif (path in (f.CLAIM, f.PAIRINGS, PREFIX + "/events", "/api/v1/reading-sessions/1",
                       "/api/v1/reading-sessions/1/events") or
              (scope["method"] == "DELETE" and path.startswith(f.PAIRINGS + "/"))):
            await a(scope, receive, send)
        else:
            await Response(status_code=404)(scope, receive, send)

    return dispatch


def upload():
    wav = io.BytesIO()
    with wave.open(wav, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        out.writeframes(bytes(64000))
    fields = [(b"readingSessionId", b"1"), (b"pageNumber", b"1"), (b"revision", b"1")]
    boundary = b"ZhiyaH13Fixture"
    parts = [b'Content-Disposition: form-data; name="' + name + b'"\r\n\r\n' + value
             for name, value in fields]
    parts.append(b'Content-Disposition: form-data; name="file"; filename="recording.wav"\r\n'
                 b'Content-Type: audio/wav\r\n\r\n' + wav.getvalue())
    return b"--" + boundary + b"\r\n" + (b"\r\n--" + boundary + b"\r\n").join(parts) + b"\r\n--" + boundary + b"--\r\n"


def exercise(origin, trust, f, fault):
    timings = []
    tls_ms = []
    asr_send_ms = []
    with httpx.Client(base_url=origin, verify=trust, trust_env=False,
                      headers={"Connection": "close"}, timeout=3) as http:
        def request(method, path, **kw):
            starts = {}

            def trace(name, _info):
                stage, _, event = name.rpartition(".")
                if stage not in ("connection.start_tls", "http11.send_request_body"):
                    return
                if event == "started":
                    starts[stage] = time.perf_counter_ns()
                elif event == "complete" and stage in starts:
                    elapsed = round((time.perf_counter_ns() - starts[stage]) / 1_000_000, 2)
                    if stage == "connection.start_tls":
                        tls_ms.append(elapsed)
                    elif path == PREFIX + "/voice/transcriptions":
                        asr_send_ms.append(elapsed)

            start = time.perf_counter_ns()
            response = http.request(method, path, extensions={"trace": trace}, **kw)
            route = "/pairing-revoke" if method == "DELETE" else path.removeprefix(PREFIX).split("/audio-")[0]
            timings.append((route, round((time.perf_counter_ns() - start) / 1_000_000, 1)))
            return response

        guardian = f.guardian_headers()
        issued = f.assert_data(request("POST", f.PAIRINGS, headers=guardian, json=f.issue_body()), 201)
        claim = f.assert_data(request("POST", f.CLAIM, json=f.claim_body(issued["pairingCode"])), 201)
        bearer = {"Authorization": "Bearer " + claim["accessToken"]}

        def assignment():
            return f.assert_data(request("GET", PREFIX + "/assignment", headers=bearer), 200)

        first = assignment()
        assert first["capabilities"] == dict.fromkeys(OPERATIONS, "AVAILABLE")
        raw = upload()
        transcript = f.assert_data(request("POST", PREFIX + "/voice/transcriptions", content=raw,
            headers=bearer | {"Idempotency-Key": "record1",
                              "Content-Type": "multipart/form-data; boundary=ZhiyaH13Fixture"}), 200)
        assert transcript["reliable"] is False and transcript["text"] == "故事里有谁？"
        with closing(f.connect()) as db:
            assert db.execute("SELECT count(*) FROM interaction_events WHERE event_type='ASK'").fetchone()[0] == 0
        fault.append(("/questions", "unknown"))
        ask = {"pageNumber": 1, "expectedRevision": first["revision"], "clientEventId": "select1",
               "inputText": "故事里有谁？"}
        response = request("POST", PREFIX + "/questions", headers=bearer, json=ask)
        f.assert_error(response, 504, "REQUEST_OUTCOME_UNKNOWN")
        updated = assignment()
        assert updated["revision"] == first["revision"] + 1
        assert updated["lastDeviceEvent"] == first["lastDeviceEvent"]
        receipt = f.assert_data(request("GET", PREFIX + "/paid-operations/ask",
            headers=bearer | {"Idempotency-Key": "select1"}), 200)
        assert receipt["state"] == "SUCCEEDED" and receipt["result"]["status"] == "FALLBACK"
        assert receipt["result"]["revision"] == updated["revision"]
        media = f.assert_data(request("POST", PREFIX + "/voice/syntheses",
            headers=bearer | {"Idempotency-Key": "sound1"},
            json={"readingSessionId": 1, "pageNumber": 1, "revision": updated["revision"]}), 201)
        wav = request("GET", media["audioUrl"], headers=bearer)
        assert wav.status_code == 200
        assert wav.headers["Cache-Control"] == "private, no-store"
        assert wav.headers["Content-Type"] == "audio/wav"
        assert wav.headers["X-Content-Type-Options"] == "nosniff"
        assert int(wav.headers["Content-Length"]) == len(wav.content) == 16044
        with wave.open(io.BytesIO(wav.content), "rb") as pcm:
            assert (pcm.getnchannels(), pcm.getsampwidth(), pcm.getframerate(), pcm.getnframes()) == (1, 2, 16000, 8000)
        from app.services.device_capability_draft import set_simulated_gate
        with closing(f.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            set_simulated_gate(db, "tts", False)
        changed = assignment()
        assert changed["capabilityRevision"] > updated["capabilityRevision"]
        assert changed["capabilities"]["tts"] == "UNAVAILABLE"
        assert request("GET", media["audioUrl"], headers=bearer).status_code == 404
        assert request("DELETE", f"{f.PAIRINGS}/{issued['pairingId']}", headers=guardian).status_code == 204
        f.assert_error(request("GET", PREFIX + "/assignment", headers=bearer), 401, "AUTH_REQUIRED")
    print("PASS verified HTTPS pairing, B Assignment, ASR, explicit ASK, 504/original receipt, "
          "TTS WAV, capability revision and 401")
    print("Loopback elapsed ms (fresh TLS connection per request):", timings)
    print("TLS handshake ms:", tls_ms, "64,000-byte ASR body send ms:", asr_send_ms)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", required=True, type=Path)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--console", action="store_true")
    parser.add_argument("--lan", type=ipaddress.IPv4Address)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--lab-ca-dir", type=Path)
    parser.add_argument("--prepare-ca", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be in 0..65535")
    if args.lan and (not args.serve or not args.port or not args.lab_ca_dir or
                     not any(args.lan in net for net in PRIVATE)):
        parser.error("--lan requires --serve, an explicit port and a private lab CA")
    if args.console and (not args.serve or not sys.stdin.isatty() or not sys.stdout.isatty()):
        parser.error("--console requires --serve in an interactive terminal")
    if args.lab_ca_dir:
        args.lab_ca_dir = args.lab_ca_dir.resolve()
        if (not args.lab_ca_dir.is_dir() or any(args.lab_ca_dir.is_relative_to(root) for root in
                (Path(__file__).resolve().parents[3], args.backend.resolve()))):
            parser.error("Use an existing private directory outside both repositories")
    if args.prepare_ca and (not args.lab_ca_dir or args.serve or args.lan):
        parser.error("--prepare-ca requires only a private --lab-ca-dir")
    with tempfile.TemporaryDirectory(prefix="zhiya-h13-tls-") as scratch, MonkeyPatch.context() as mp:
        path = Path(scratch)
        if args.prepare_ca:
            ca, _ = ca_files(args.lab_ca_dir, path, create=True)
            print(f"Lab CA ready: {ca}")
            return

        backend = args.backend.resolve() / "backend"
        sys.path[:0] = [str(backend), str(backend / "tests")]
        from app.services.device_auth import DeviceConfig
        from app.services.device_voice_draft import VoicePolicy
        from device_b_simulation_app import build_simulation_app
        import test_device_a2_a3_integration as fixtures
        import test_device_ask_draft as ask

        outbound = []

        async def tripwire(*_args, **_kwargs):
            outbound.append(True)
            raise RuntimeError("Provider calls disabled in the H13 lab")

        for cls, methods in ((fixtures.ModelGateway, ("generate", "generate_detailed")),
                             (fixtures.VoiceGateway, ("transcribe", "synthesize"))):
            for method in methods:
                mp.setattr(cls, method, tripwire)

        config = DeviceConfig(True, tuple(secrets.token_bytes(32) for _ in range(3)))
        voice = VoicePolicy(frozenset({"asr", "tts"}), "h13-lab")
        seed(path, config, fixtures, ask, voice, mp)
        a = fixtures.create_app(fixtures.Settings(), fixtures.SpeechSettings(),
                                yaya_settings=fixtures.YayaSettings(), isolated_device_routes=True)
        b = build_simulation_app(db_path=path / "device.sqlite3", config=config, settings=ask.SETTINGS,
                                 ask_policy=ask.POLICY, voice_policy=voice, clock=clock)
        fault = []
        ip = args.lan or ipaddress.IPv4Address("127.0.0.1")
        ca = certificates(path, ip, args.lab_ca_dir)
        trust = ssl.create_default_context(cafile=str(ca))
        with server(path, router(a, b, fixtures, fault), ip, args.port) as origin:
            if not args.serve:
                with httpx.Client(base_url=origin, trust_env=False) as untrusted:
                    try:
                        untrusted.get(PREFIX + "/assignment")
                    except httpx.ConnectError as exc:
                        assert "CERTIFICATE_VERIFY_FAILED" in str(exc)
                    else:
                        raise AssertionError("System roots accepted the test CA")
                exercise(origin, trust, fixtures, fault)
            else:
                print(f"H13 isolated HTTPS at {origin}. Ctrl+C stops it and removes temporary data.")
                try:
                    if args.console:
                        with httpx.Client(base_url=origin, verify=trust, trust_env=False) as browser:
                            pair_at_console(browser, fixtures, [], extra=console_actions(fixtures, fault))
                            input("Verify the board cleared, then press Enter to stop: ")
                    else:
                        while True:
                            time.sleep(1)
                except KeyboardInterrupt:
                    pass
        assert not outbound
        print("Provider calls: 0")


def console_actions(fixtures, fault):
    from app.services.device_capability_draft import set_simulated_gate

    def command(action):
        if action == "ask504":
            fault[:] = [("/questions", "unknown")]
            print("Next successful ASK will return 504 after committing its receipt.")
        elif action == "slow":
            fault[:] = [("/assignment", "slow")]
            print("Next successful Assignment response will be delayed by four seconds.")
        elif action in ("on", "off"):
            with closing(fixtures.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                for op in OPERATIONS:
                    set_simulated_gate(db, op, action == "on")
            print("Simulated capabilities", action)
        else:
            return False
        return True

    return "on / off / ask504 / slow", command


if __name__ == "__main__":
    main()
