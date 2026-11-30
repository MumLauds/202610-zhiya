"""Capture one real Flash response per case in an isolated synthetic staging API."""

import argparse
import json
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from gate1_live_probe import Capture

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "backend/tests/fixtures/yaya_natural_conversation.json"
ADMIN = 901_000


def seed(db_path, cases):
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript((ROOT / "database/schema.sql").read_text(encoding="utf-8"))
        db.execute("INSERT INTO accounts VALUES (?, 'synthetic-review-admin', '!', 'ADMIN', 1)", (ADMIN,))
        for book, case in enumerate(cases, ADMIN + 1):
            db.execute("INSERT INTO storybooks VALUES (?, NULL, 'LIBRARY', 1)", (book,))
            db.execute("""INSERT INTO story_versions
                (id, storybook_id, version_no, title, topics_json, age_min, age_max, source_ref,
                 license_note, status, reviewed_by_id, reviewed_at, created_at, branching)
                VALUES (?, ?, 1, ?, '[]', 3, 6, 'synthetic-natural-conversation', '合成素材',
                        'PUBLISHED', ?, 1, 1, 0)""", (book, book, case["intent"], ADMIN))
            db.executemany("""INSERT INTO story_pages
                (version_id, page_no, body_text, image_ref, default_next_page_number)
                VALUES (?, ?, ?, '', ?)""",
                [(book, page, text, page + 1 if page < len(case["pages"]) else None)
                 for page, text in enumerate(case["pages"], 1)])


def seed_prefix(db_path, session, book, page, revision, history):
    from app.services.yaya_agent import STATES

    # Freeze the displayed prefix so both variants answer the same child turn.
    with closing(sqlite3.connect(db_path)) as db, db:
        for offset, turn in enumerate(history, 1):
            action = turn.get("action", "RESPOND")
            receipt = {"version": "2.0", "action": action, "state": STATES[action],
                       "decision": "LOCAL" if action != "RESPOND" else "UNCHANGED"}
            response = {"data": {"replyText": turn["assistant"], "agentReceipt": receipt}}
            db.execute("""INSERT INTO interaction_events
                (session_id, version_id, request_key, request_digest, response_json, page_no,
                 event_type, input_text, result_status, revision_after, created_at)
                VALUES (?, ?, ?, 'synthetic-prefix', ?, ?, 'ANSWER', ?, 'SUCCESS', ?, ?)""",
                (session, book, f"prefix-{offset}", json.dumps(response), page, turn["child"],
                 revision + offset, int(time.time() * 1000)))
        revision += len(history)
        db.execute("UPDATE reading_sessions SET revision=? WHERE id=?", (revision, session))
    return revision


def capture(cases, output, key):
    from app.config import Settings
    from app.db import yaya_agent as ledger
    from app.main import create_app
    from app.model_gateway import MAX_RESPONSE_BYTES, ModelGateway
    from app.services.yaya_agent import PROMPT_HASH, YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings
    from app.speech_config import SpeechSettings

    def write(row):
        line = json.dumps(row, ensure_ascii=False)
        if key in line:
            raise RuntimeError("Refused to record a credential")
        output.write(line + "\n")
        output.flush()

    with tempfile.TemporaryDirectory(prefix="yaya-natural-synthetic-") as tmp:
        root = Path(tmp)
        db_path = root / "review.sqlite3"
        media_root = root / "media"
        media_root.mkdir()
        cover_mapping = root / "cover_mapping.json"
        cover_mapping.write_text("[]", encoding="utf-8")
        os.environ.update(ZHIYA_DB_PATH=str(db_path), ZHIYA_MEDIA_ROOT=str(media_root),
                          ZHIYA_COVER_MAPPING_PATH=str(cover_mapping), YAYA_AGENT2_MODE="off")
        seed(db_path, cases)
        ledger.install()
        app = create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings())
        with TestClient(app, base_url="https://testserver") as client:
            def post(route, data):
                result = client.post("/api/v1" + route, json=data,
                                     headers={"X-CSRF-Token": client.cookies.get("zhiya_csrf", "")})
                if result.status_code != 201:
                    raise RuntimeError(f"{route} returned HTTP {result.status_code}")
                return result.json()["data"]

            account = {"account": "synthetic-natural-review", "password": "synthetic-review-password"}
            post("/auth/registrations", account)
            guardian = post("/auth/sessions", account)["accountId"]
            child = post("/child-profiles", {"ageBand": "AGE_3_4", "preferredMinutes": 10})["childProfileId"]
            ledger.grant_input_consent(guardian, child, int(time.time() * 1000) + 3_600_000,
                                       notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION)
            os.environ.update(YAYA_AGENT2_MODE="allowlist", YAYA_AGENT2_ALLOWLIST=str(guardian),
                              YAYA_AGENT2_INPUT_ALLOWLIST=f"{guardian}:{child}", YAYA_AGENT2_SESSION_CALLS="2",
                              YAYA_AGENT2_GUARDIAN_CALLS="20", YAYA_AGENT2_DAILY_MICROS="500000")
            settings = YayaSettings.from_env()
            transport = Capture(settings.model.model_api_url, MAX_RESPONSE_BYTES, capture_rate_limit=True)
            gateway = ModelGateway(settings.model, transport=transport)
            app.state.yaya_agent = YayaAgent(settings, gateway)
            try:
                for book, case in enumerate(cases, ADMIN + 1):
                    session = post("/reading-sessions", {"childProfileId": child, "storyVersionId": book,
                                                        "mode": "PARENT_CHILD"})["readingSessionId"]
                    route = f"/reading-sessions/{session}/events"
                    rev = post(route, {"eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0,
                                       "clientEventId": "start"})["revision"]
                    for page in case["readPages"][1:]:
                        rev = post(route, {"eventType": "PAGE_CHANGED", "pageNumber": page, "expectedRevision": rev,
                                           "clientEventId": f"page-{page}"})["revision"]
                    page = case["readPages"][-1]
                    rev = seed_prefix(db_path, session, book, page, rev, case["history"])
                    started = time.perf_counter()
                    data = post(route, {"eventType": "ANSWER", "pageNumber": page, "expectedRevision": rev,
                                        "clientEventId": case["id"], "inputText": case["input"]})
                    elapsed = round(1000 * (time.perf_counter() - started), 2)
                    attempts = transport.calls[:]
                    transport.calls.clear()
                    if len(attempts) > 1:
                        raise RuntimeError("Unexpected model retry")
                    call = attempts[0] if attempts else {}
                    draft = model = finish = provider_completion_id = usage = None
                    provider_request_id = call.get("provider_request_id")
                    provider_error_code = None
                    try:
                        envelope = json.loads(call.get("raw_response", ""))
                        if isinstance(envelope, dict) and call.get("http_status") == 429:
                            error = envelope.get("error")
                            code = error.get("code") if isinstance(error, dict) else envelope.get("code")
                            if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", code):
                                provider_error_code = code
                        choice = envelope["choices"][0]
                        provider_request_id = provider_request_id or envelope.get("request_id")
                        provider_completion_id = envelope.get("id")
                        usage = envelope.get("usage")
                        draft, model, finish = choice["message"]["content"], envelope["model"], choice["finish_reason"]
                    except (ValueError, KeyError, IndexError, TypeError):
                        pass
                    write({"case": case["id"], "prompt_hash": PROMPT_HASH, "model_called": bool(call),
                           "system_prompt_hash": call.get("prompt_sha256"), "http_status": call.get("http_status"),
                           "model": model, "finish_reason": finish, "provider_request_id": provider_request_id,
                           "provider_completion_id": provider_completion_id, "usage": usage,
                           "provider_error_code": provider_error_code, "transport_error": call.get("error"),
                           "draft": draft, "displayed": data["replyText"],
                           "followup": data.get("followupQuestion"), "receipt": data["agentReceipt"],
                           "provider_ms": call.get("api_ms"), "backend_ms": elapsed})
                    if call and (call.get("http_status") in {401, 403} or model not in {None, MODEL}):
                        raise RuntimeError("Unexpected Beijing model or denied credential")
            finally:
                client.portal.call(gateway.__aexit__, None, None, None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-synthetic-staging", action="store_true")
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--case", help="Run just one fixture case in an independent session")
    args = parser.parse_args()
    api_key = os.environ.get("YAYA_AGENT2_API_KEY", "")
    if not args.approved_synthetic_staging or os.getenv("YAYA_AGENT2_STAGE") != "staging" or not api_key:
        parser.error("Use an approved synthetic staging environment with its Flash credential")
    samples = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if args.case:
        samples = [case for case in samples if case["id"] == args.case]
        if not samples:
            parser.error("Unknown case ID")
    with args.evidence.open("x", encoding="utf-8") as record:
        capture(samples, record, api_key)
