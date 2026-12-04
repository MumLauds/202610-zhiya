import base64
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import time
from contextlib import closing
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.v1.auth import csrf_for, token_digest
from app.api.v1.devices import router
from app.config import Settings
from app.db.connection import connect
from app.db.device_migration import migrate_devices
from app.main import create_app
from app.model_gateway import ModelGateway
from app.services.device_auth import KEY_NAMES, DeviceAuthError, DeviceConfig
from app.services.device_pairing import cancel_pairing, claim_pairing, enable_isolated_gate, issue_pairing
from app.services.device_reading import build_assignment
from app.services.yaya_agent_config import YayaSettings
from app.speech_config import SpeechSettings
from app.voice_gateway import VoiceGateway

PAIRINGS = "/api/v1/devices/pairing-sessions"
CLAIM = "/api/v1/devices/pairings/claim"
SCHEMA = Path(__file__).resolve().parents[2] / "database/schema.sql"
GUARDIAN = "test-guardian-session"
RELOGIN = "test-guardian-relogin"
OTHER = "test-other-session"
ADMIN = "test-admin-session"
DEVICE = "installation-001"
KEYS = (b"a" * 32, b"b" * 32, b"c" * 32)
CONFIG = DeviceConfig(True, KEYS)


def base64url(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


PROOF = base64url(bytes(range(32)))
COMMITMENT = base64url(hashlib.sha256(bytes(range(32))).digest())


def guardian_headers(token=GUARDIAN):
    return {"Cookie": f"zhiya_session={token}", "X-CSRF-Token": csrf_for(token)}


def issue_body(session=1, device=DEVICE, key="issue-1"):
    return {"readingSessionId": session, "deviceId": device, "deviceCommitment": COMMITMENT, "clientRequestId": key}


def claim_body(code, device=DEVICE, proof=PROOF):
    return {"deviceId": device, "pairingCode": code, "deviceProof": proof}


def assert_error(response, status, code, *, retryable=False):
    assert response.status_code == status, f"expected HTTP {status}, got {response.status_code}"
    assert response.headers["Cache-Control"] == "private, no-store"
    envelope = response.json()
    assert set(envelope) == {"error", "requestId"}
    assert envelope["requestId"] == response.headers["X-Request-ID"]
    assert set(envelope["error"]) == {"code", "message", "retryable"}
    assert envelope["error"]["code"] == code
    assert envelope["error"]["retryable"] is retryable
    assert isinstance(envelope["error"]["message"], str)
    return envelope["error"]


def assert_data(response, status):
    assert response.status_code == status, f"expected HTTP {status}, got {response.status_code}"
    assert response.headers["Cache-Control"] == "private, no-store"
    envelope = response.json()
    assert set(envelope) == {"data", "requestId"}
    assert envelope["requestId"] == response.headers["X-Request-ID"]
    return envelope["data"]


@pytest.fixture
def database(tmp_path, monkeypatch):
    return seed_device_database(tmp_path, monkeypatch, CONFIG)


def seed_device_database(tmp_path, monkeypatch, config):
    path = tmp_path / "device.sqlite3"
    path.touch()
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    monkeypatch.setenv("ZHIYA_DEVICE_API_ENABLED", "true")
    for name, key in zip(KEY_NAMES, config.keys, strict=True):
        monkeypatch.setenv(name, base64url(key))
    now = int(time.time() * 1000)
    with closing(connect()) as db, db:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        db.execute("BEGIN IMMEDIATE")
        db.execute("""INSERT INTO accounts(id,account,password_hash,role,created_at)
            VALUES (1,'guardian-test','!','GUARDIAN',1),(2,'admin-test','!','ADMIN',1),(3,'second-test','!','GUARDIAN',1)""")
        db.executemany("""INSERT INTO auth_sessions(id,account_id,token_digest,expires_at,authenticated_at)
            VALUES (?,?,?,?,?)""", [
                (1, 1, token_digest(GUARDIAN), now + 3_600_000, now),
                (2, 2, token_digest(ADMIN), now + 3_600_000, now),
                (3, 3, token_digest(OTHER), now + 3_600_000, now),
                (4, 1, token_digest(RELOGIN), now + 3_600_000, now),
            ])
        db.execute("""INSERT INTO child_profiles(id,guardian_id,age_band,preferred_minutes,created_at,updated_at)
            VALUES (1,1,'AGE_3_4',10,1,1),(2,3,'AGE_3_4',10,1,1)""")
        db.execute("INSERT INTO storybooks(id,source_type,created_at) VALUES (1,'LIBRARY',1)")
        db.execute("""INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,age_min,age_max,
            license_note,status,reviewed_by_id,reviewed_at,created_at,branching)
            VALUES (1,1,3,'fixture','[]',3,4,'fixture','PUBLISHED',2,1,1,0)""")
        db.execute("""INSERT INTO story_pages(version_id,page_no,body_text,image_ref,default_next_page_number)
            VALUES (1,2,'other-page-text','fake-page-two.jpg',NULL),(1,1,'current-page-text','fake-page-one.jpg',2)""")
        db.execute("""INSERT INTO reading_sessions(id,profile_id,version_id,current_page_no,mode,status,revision,
            visited_pages_json,created_at,started_at) VALUES
            (1,1,1,1,'PARENT_CHILD','IN_PROGRESS',1,'[1]',1,1),(2,2,1,2,'PARENT_CHILD','IN_PROGRESS',1,'[2]',1,1)""")
        db.execute("""INSERT INTO interaction_events(id,session_id,version_id,request_key,request_digest,
            response_json,page_no,event_type,result_status,revision_after,created_at) VALUES
            (1,1,1,NULL,'fixture','{}',1,'STARTED','SUCCESS',1,1),
            (2,2,1,NULL,'fixture','{}',2,'STARTED','SUCCESS',1,1)""")
        enable_isolated_gate(db, config)
    return now


@pytest.fixture
def client(database, monkeypatch):
    outbound = []

    async def call_provider(*args, **kwargs):
        outbound.append("provider")
        pytest.fail("unexpected provider request")

    monkeypatch.setattr(ModelGateway, "generate", call_provider)
    monkeypatch.setattr(ModelGateway, "generate_detailed", call_provider)
    monkeypatch.setattr(VoiceGateway, "transcribe", call_provider)
    monkeypatch.setattr(VoiceGateway, "synthesize", call_provider)
    app = create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings())
    assert not any(getattr(route, "path", "").startswith("/api/v1/devices") for route in app.routes)
    assert not any(path.startswith("/api/v1/devices") for path in app.openapi()["paths"])
    app = create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings(), isolated_device_routes=True)
    with TestClient(app, base_url="https://testserver", client=("test-peer", 50000)) as isolated:
        yield isolated
    assert outbound == []


def issue_http(client, **kwargs):
    return assert_data(client.post(PAIRINGS, headers=guardian_headers(), json=issue_body(**kwargs)), 201)


def test_duplicate_content_type_is_rejected(client):
    headers = list(guardian_headers().items()) + [
        ("Content-Type", "application/json"), ("Content-Type", "text/plain"),
    ]
    assert_error(client.post(PAIRINGS, headers=headers, json=issue_body()), 422, "VALIDATION_ERROR")
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM device_pairings").fetchone()[0] == 0


def test_revoke_requires_recent_authentication_in_isolation(client):
    issued = issue_http(client)
    with closing(connect()) as db, db:
        db.execute("UPDATE auth_sessions SET authenticated_at=NULL WHERE id=4")
    route = f"{PAIRINGS}/{issued['pairingId']}"
    assert_error(client.delete(route, headers=guardian_headers(RELOGIN)), 403, "REAUTH_REQUIRED")
    assert_data(client.get(PAIRINGS, params={"readingSessionId": 1}, headers=guardian_headers(RELOGIN)), 200)
    response = client.delete(route, headers=guardian_headers())
    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["Cache-Control"] == "private, no-store"


def test_late_first_settlement_respects_terminal_retention(client, monkeypatch):
    issued = issue_http(client)
    with closing(connect()) as db, db:
        expires, = db.execute("SELECT code_expires_at FROM device_pairings").fetchone()
        db.execute("UPDATE auth_sessions SET expires_at=? WHERE id=4", (expires + 90_000_000,))
    monkeypatch.setattr("app.api.v1.devices.time", SimpleNamespace(time=lambda: (expires + 86_400_000 + 0.25) / 1000))
    status = client.get(PAIRINGS, params={"readingSessionId": 1}, headers=guardian_headers(RELOGIN))
    assert assert_data(status, 200) == {"pairing": None}
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM device_pairing_issue_receipts WHERE pairing_id=?", (issued["pairingId"],)).fetchone()[0] == 0


def lookup(client, token=GUARDIAN, session=1):
    return client.get(PAIRINGS, params={"readingSessionId": session}, headers=guardian_headers(token))


def test_pairing_http_recovery_and_credential_boundaries(client, monkeypatch):
    monkeypatch.setattr("app.services.device_pairing.secrets.randbelow", lambda _: 1234)
    assert assert_data(lookup(client), 200) == {"pairing": None}
    issued = issue_http(client)
    assert set(issued) == {"pairingId", "pairingCode", "expiresAt"}
    assert issued["pairingCode"] == "00001234"
    assert assert_data(lookup(client, token=RELOGIN), 200) == {
        "pairing": {"pairingId": issued["pairingId"], "status": "PENDING", "expiresAt": issued["expiresAt"]}
    }
    assert_error(client.post(PAIRINGS, headers=guardian_headers(RELOGIN), json=issue_body()), 409, "PAIRING_ALREADY_ISSUED")
    assert_error(client.post(PAIRINGS, headers=guardian_headers(), json=issue_body(device="installation-002")),
                 409, "IDEMPOTENCY_CONFLICT")
    assert_error(lookup(client, token=OTHER), 404, "RESOURCE_NOT_FOUND")
    assert_error(client.post(PAIRINGS, headers=guardian_headers(OTHER), json=issue_body()), 404, "RESOURCE_NOT_FOUND")
    assert_error(client.post(PAIRINGS, headers=guardian_headers(OTHER), json=issue_body(session=2)),
                 409, "PAIRING_CONFLICT")
    missing = assert_error(client.post(CLAIM, json=claim_body("00001235")), 404, "RESOURCE_NOT_FOUND")
    for payload in (claim_body("00001234", device="installation-002"),
                    claim_body("00001234", proof=PROOF[0].swapcase() + PROOF[1:])):
        assert assert_error(client.post(CLAIM, json=payload), 404, "RESOURCE_NOT_FOUND") == missing
    redeemed = assert_data(client.post(CLAIM, json=claim_body("00001234")), 201)
    assert set(redeemed) == {"deviceId", "accessToken", "expiresAt"}
    assert len(redeemed["accessToken"]) == 43 and redeemed["deviceId"] == DEVICE
    assert assert_error(client.post(CLAIM, json=claim_body("00001234")), 404, "RESOURCE_NOT_FOUND") == missing
    assert assert_data(lookup(client, token=RELOGIN), 200) == {
        "pairing": {"pairingId": issued["pairingId"], "status": "ACTIVE", "expiresAt": redeemed["expiresAt"]}
    }
    with closing(connect()) as db:
        stored = db.execute("SELECT code_digest,token_digest,issued_by_session_id FROM device_pairings").fetchone()
        assert stored[0] is None and stored[1] != redeemed["accessToken"] and stored[2] == 1
    route = f"{PAIRINGS}/{issued['pairingId']}"
    assert_error(client.delete(route, headers=guardian_headers(OTHER)), 404, "RESOURCE_NOT_FOUND")
    assert_error(client.delete(route, headers={"Cookie": f"zhiya_session={RELOGIN}"}), 403, "CSRF_INVALID")
    for _ in range(2):
        response = client.delete(route, headers=guardian_headers(RELOGIN))
        assert response.status_code == 204 and response.content == b""
        assert response.headers["Cache-Control"] == "private, no-store"
    assert assert_data(lookup(client), 200)["pairing"]["status"] == "REVOKED"
    assert issue_http(client, key="replacement")["pairingId"] != issued["pairingId"]
    assert rejected_assignment(redeemed["accessToken"]) == (401, "AUTH_REQUIRED")


@pytest.mark.parametrize("age_ms", [None, -1, 300000, 300001], ids=["legacy-null", "future", "exact", "over"])
def test_issue_recent_auth_boundary(client, database, monkeypatch, age_ms):
    monkeypatch.setattr("app.api.v1.devices.time", SimpleNamespace(time=lambda: (database + 0.25) / 1000))
    with closing(connect()) as db, db:
        db.execute("UPDATE auth_sessions SET authenticated_at=? WHERE id=1",
                   (None if age_ms is None else database - age_ms,))
    response = client.post(PAIRINGS, headers=guardian_headers(), json=issue_body())
    if age_ms == 300000:
        assert_data(response, 201)
    else:
        assert_error(response, 403, "REAUTH_REQUIRED")


def test_four_pairing_routes_auth_and_shape(client, database):
    valid = guardian_headers()
    assert_error(client.post(PAIRINGS, json=issue_body()), 401, "AUTH_REQUIRED")
    assert_error(client.post(PAIRINGS, headers={"Cookie": valid["Cookie"]}, json=issue_body()), 403, "CSRF_INVALID")
    assert_error(lookup(client, token=ADMIN), 403, "FORBIDDEN")
    with closing(connect()) as db, db:
        db.execute("""INSERT INTO child_grants(profile_id,issued_by_session_id,token_digest,issued_at,expires_at)
            VALUES(1,4,?,?,?)""", (token_digest("test-child-session"), database, database + 60_000))
    assert_error(client.post(PAIRINGS, headers=guardian_headers("test-child-session"), json=issue_body()), 403, "FORBIDDEN")
    mixed = {**valid, "Authorization": f"Bearer {PROOF}"}
    issued = issue_http(client)
    route = f"{PAIRINGS}/{issued['pairingId']}"
    requests = (
        ("POST", PAIRINGS, {"json": issue_body()}),
        ("GET", PAIRINGS, {"params": {"readingSessionId": 1}}),
        ("POST", CLAIM, {"json": claim_body(issued["pairingCode"])}),
        ("DELETE", route, {}),
    )
    for method, path, kwargs in requests:
        assert_error(client.request(method, path, headers=mixed, **kwargs), 401, "AUTH_REQUIRED")
    for headers in (valid, {"Authorization": f"Bearer {PROOF}"}):
        assert_error(client.post(CLAIM, headers=headers, json=claim_body(issued["pairingCode"])), 401, "AUTH_REQUIRED")
    assert_error(client.get(PAIRINGS, params={"readingSessionId": "01"}, headers=valid), 422, "VALIDATION_ERROR")
    assert_error(client.get(PAIRINGS, params=[("readingSessionId", 1)] * 2, headers=valid), 422, "VALIDATION_ERROR")
    assert_error(client.get(PAIRINGS, params={"readingSessionId": 9007199254740992}, headers=valid), 422, "VALIDATION_ERROR")
    assert_error(client.request("GET", PAIRINGS, params={"readingSessionId": 1}, headers=valid, content=b"{}"),
                 422, "VALIDATION_ERROR")
    assert_error(client.request("DELETE", route, headers=valid, content=b"{}"), 422, "VALIDATION_ERROR")
    assert_error(client.delete(f"{PAIRINGS}/not-a-pairing", headers=valid), 422, "VALIDATION_ERROR")
    assert assert_data(lookup(client), 200)["pairing"]["status"] == "PENDING"


@pytest.mark.parametrize("body", [
    b'{"readingSessionId":1,"readingSessionId":1}',
    b'{"nested":{"name":1,"name":2}}',
    b'{"value":NaN}',
    b'{"value":Infinity}',
    b'{"value":"\xff"}',
    br'{"value":"\u0000"}',
    br'{"value":"\ud800"}',
    b"\xef\xbb\xbf{}",
    b"{}{}",
    b"null",
])
def test_strict_json_errors(client, body):
    headers = {**guardian_headers(), "Content-Type": "application/json"}
    assert_error(client.post(PAIRINGS, headers=headers, content=body), 422, "VALIDATION_ERROR")


def test_payload_limits_scalars_and_proof_encoding(client):
    body = issue_body()
    for payload in (
        dict(body, readingSessionId=True), dict(body, readingSessionId=1.0), dict(body, readingSessionId="1"),
        dict(body, childProfileId=1), dict(body, deviceCommitment=COMMITMENT + "="),
        dict(body, deviceCommitment=COMMITMENT[:-1] + "B"), dict(body, deviceCommitment="%41" + COMMITMENT[1:]),
    ):
        assert_error(client.post(PAIRINGS, headers=guardian_headers(), json=payload), 422, "VALIDATION_ERROR")
    headers = {**guardian_headers(), "Content-Type": "application/json"}
    assert_error(client.post(PAIRINGS, headers={**headers, "Content-Length": "2049"}, content=b"{}"), 413, "REQUEST_TOO_LARGE")
    chunks = iter([b" " * 1024, b" " * 1024, b" "])
    assert_error(client.post(PAIRINGS, headers=headers, content=chunks), 413, "REQUEST_TOO_LARGE")
    boundary = client.build_request("POST", PAIRINGS, json=body).content
    boundary += b" " * (2048 - len(boundary))
    issued = assert_data(client.post(PAIRINGS, headers=headers, content=boundary), 201)
    for invalid in (12345678, "1234567", "１２３４５６７８", " " + issued["pairingCode"][1:]):
        assert_error(client.post(CLAIM, json=claim_body(invalid)), 422, "VALIDATION_ERROR")
    for proof in (PROOF[:-1] + "B", PROOF + "=", PROOF[:-2], PROOF + " "):
        assert_error(client.post(CLAIM, json=claim_body(issued["pairingCode"], proof=proof)), 422, "VALIDATION_ERROR")
    assert_data(client.post(CLAIM, json=claim_body(issued["pairingCode"])), 201)


def test_persistent_http_rate_limits_ignore_untrusted_forwarding(client, database, monkeypatch):
    monkeypatch.setattr("app.api.v1.devices.time", SimpleNamespace(time=lambda: (database + 0.25) / 1000))
    for idx in range(10):
        response = client.post(CLAIM, headers={"X-Forwarded-For": f"192.0.2.{idx}"}, json=claim_body("00000000"))
        assert_error(response, 404, "RESOURCE_NOT_FOUND")
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM device_pairing_rate_events").fetchone()[0] == 20
    response = client.post(CLAIM, headers={"X-Forwarded-For": "192.0.2.100"}, json=claim_body("00000000"))
    assert_error(response, 429, "RATE_LIMITED", retryable=True)
    assert response.headers["Retry-After"] == "60"
    for idx in range(5):
        assert_error(client.post(PAIRINGS, headers=guardian_headers(RELOGIN if idx % 2 else GUARDIAN),
                                 json=issue_body(session=99, key=f"miss-{idx}")), 404, "RESOURCE_NOT_FOUND")
    response = client.post(PAIRINGS, headers=guardian_headers(), json=issue_body())
    assert_error(response, 429, "RATE_LIMITED", retryable=True)
    assert response.headers["Retry-After"] == "60"
    monkeypatch.setattr("app.api.v1.devices.time", SimpleNamespace(time=lambda: (database + 60_000 + 0.25) / 1000))
    issue_http(client)


def test_global_attempt_budget_across_sources(database):
    args = {"body": claim_body("00000000"), "now": database}
    for idx in range(120):
        assert call_pairing(claim_pairing, source=f"peer-{idx // 10}", **args) == (404, "RESOURCE_NOT_FOUND")
    assert call_pairing(claim_pairing, source="new-peer", **args) == (429, "RATE_LIMITED")
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM device_pairing_rate_events").fetchone()[0] == 240


def call_pairing(fn, *, start=None, **kwargs):
    with closing(connect()) as db, db:
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        if start is not None:
            start.wait(timeout=5)
        db.execute("BEGIN IMMEDIATE")
        try:
            return 204 if (outcome := fn(db, CONFIG, **kwargs)) is None else outcome
        except DeviceAuthError as exc:
            return exc.status, exc.code


def concurrent_pairing(*operations):
    start = Barrier(len(operations))
    with ThreadPoolExecutor(max_workers=len(operations)) as threads:
        futures = [threads.submit(call_pairing, fn, start=start, **kwargs) for fn, kwargs in operations]
        return [future.result(timeout=10) for future in futures]


@pytest.mark.parametrize("same_session", [True, False], ids=["one-session", "one-installation-across-families"])
def test_two_connections_compete_for_one_slot(database, same_session):
    first, second = concurrent_pairing(
        (issue_pairing, {"guardian": 1, "auth_session": 1, "body": issue_body(), "now": database}),
        (issue_pairing, {"guardian": 1 if same_session else 3, "auth_session": 4 if same_session else 3,
                         "body": issue_body(session=1 if same_session else 2,
                                            device="installation-002" if same_session else DEVICE, key="race"),
                         "now": database}),
    )
    results = (first, second)
    assert sum(isinstance(item, dict) for item in results) == 1
    assert (409, "PAIRING_CONFLICT") in results
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM device_pairings WHERE status='PENDING'").fetchone()[0] == 1


@pytest.mark.parametrize("revoke", [False, True], ids=["claim-twice", "claim-vs-revoke"])
def test_two_connections_consume_or_cancel_atomically(database, revoke):
    issued = call_pairing(issue_pairing, guardian=1, auth_session=1, body=issue_body(), now=database)
    claim = (claim_pairing, {"body": claim_body(issued["pairingCode"]), "source": "race-peer", "now": database})
    cancel = (cancel_pairing, {"guardian": 1, "auth_session": 4, "pairing_id": issued["pairingId"], "now": database})
    first, second = concurrent_pairing(claim, cancel if revoke else claim)
    with closing(connect()) as db:
        rows = [tuple(row) for row in db.execute("SELECT status,code_digest,token_digest FROM device_pairings")]
    if revoke:
        assert second == 204
        assert rows == [("REVOKED", None, None)]
        if isinstance(first, dict):
            assert rejected_assignment(first["accessToken"]) == (401, "AUTH_REQUIRED")
        else:
            assert first == (404, "RESOURCE_NOT_FOUND")
    else:
        assert (404, "RESOURCE_NOT_FOUND") in (first, second)
        assert sum(isinstance(item, dict) for item in (first, second)) == 1
        assert len(rows) == 1 and rows[0][:2] == ("ACTIVE", None) and rows[0][2] is not None


def assignment(token, *, cookies=()):
    with closing(connect()) as db, db:
        db.execute("BEGIN")
        return build_assignment(db, CONFIG, authorization=[f"Bearer {token}"], cookies=cookies,
                                now_ms=int(time.time() * 1000))


def rejected_assignment(token, **kwargs):
    with pytest.raises(DeviceAuthError) as caught:
        assignment(token, **kwargs)
    return caught.value.status, caught.value.code


def claim_http(client, **kwargs):
    issued = issue_http(client, **kwargs)
    redeemed = assert_data(client.post(CLAIM, json=claim_body(issued["pairingCode"], device=kwargs.get("device", DEVICE))), 201)
    return issued, redeemed


def add_event_receipt(db, pairing_id, event, *, key, generation, session=1, page=1, revision=2):
    db.execute("""INSERT INTO interaction_events(id,session_id,version_id,request_key,request_digest,
        response_json,page_no,event_type,result_status,revision_after,created_at)
        VALUES (?,?,1,?,'fixture','{}',?,'PAGE_CHANGED','SUCCESS',?,1)""", (event, session, key, page, revision))
    db.execute("INSERT INTO device_event_origins(interaction_event_id,pairing_generation) VALUES (?,?)", (event, generation))
    db.execute("""INSERT INTO device_event_receipts(pairing_id,client_event_id,request_digest,outcome,
        interaction_event_id,revision,response_status,created_at) VALUES (?,? ,?,'SUCCEEDED',?,?,201,1)""",
        (pairing_id, key, "x" * 64, event, revision))


def test_assignment_narrow_dto_current_generation_and_utf8(client):
    first, old = claim_http(client)
    with closing(connect()) as db, db:
        generation, = db.execute("SELECT generation FROM device_pairings WHERE pairing_id=?", (first["pairingId"],)).fetchone()
        add_event_receipt(db, first["pairingId"], 3, key="first", generation=generation, page=2)
        db.execute("""UPDATE reading_sessions SET current_page_no=2,revision=2,visited_pages_json='[1,2]' WHERE id=1""")
    assert assignment(old["accessToken"])["lastDeviceEvent"] == {"clientEventId": "first", "interactionEventId": 3, "revision": 2}
    assert client.delete(f"{PAIRINGS}/{first['pairingId']}", headers=guardian_headers()).status_code == 204
    second, current = claim_http(client, key="second")
    assert rejected_assignment(old["accessToken"]) == (401, "AUTH_REQUIRED")
    assert rejected_assignment(current["accessToken"], cookies=["zhiya_session=test"]) == (401, "AUTH_REQUIRED")
    with closing(connect()) as db, db:
        new_generation, = db.execute("SELECT generation FROM device_pairings WHERE pairing_id=?", (second["pairingId"],)).fetchone()
        add_event_receipt(db, second["pairingId"], 4, key="other-family", generation=new_generation, session=2, page=2, revision=3)
        add_event_receipt(db, second["pairingId"], 5, key="old-generation", generation=generation, page=2, revision=3)
        db.execute("UPDATE reading_sessions SET revision=4 WHERE id=1")
        db.execute("UPDATE story_pages SET body_text=?,default_next_page_number=1 WHERE version_id=1 AND page_no=2", ("芽" * 256,))
    assert assignment(current["accessToken"]) == {
        "deviceId": DEVICE, "readingSessionId": 1, "storybookId": 1, "storyVersionId": 1, "versionNumber": 3,
        "mode": "PARENT_CHILD", "status": "IN_PROGRESS", "expiresAt": current["expiresAt"], "currentPage": 2, "revision": 4,
        "page": {"text": "芽" * 256, "imageRef": None, "defaultNextPageNumber": None},
        "capabilities": {"ask": "UNAVAILABLE", "asr": "UNAVAILABLE", "tts": "UNAVAILABLE"},
        "capabilityRevision": 0, "lastDeviceEvent": None,
    }
    for invalid in ("芽" * 256 + "a", "bad\x00"):
        with closing(connect()) as db, db:
            db.execute("UPDATE story_pages SET body_text=? WHERE version_id=1 AND page_no=2", (invalid,))
        assert rejected_assignment(current["accessToken"]) == (422, "DEVICE_CONTENT_UNSUPPORTED")


@pytest.mark.parametrize("cause", ["logout", "withdraw", "finish", "invalid-visibility"])
def test_authoritative_revocation_without_device_requests(client, monkeypatch, cause):
    issued, token = claim_http(client)
    if cause == "logout":
        assert client.delete("/api/v1/auth/sessions/current", headers=guardian_headers()).status_code == 204
    elif cause == "withdraw":
        response = client.patch("/api/v1/admin/story-versions/1", headers=guardian_headers(ADMIN), json={"status": "WITHDRAWN"})
        assert response.status_code == 200, response.text
    elif cause == "finish":
        async def local_report_only(*args, **kwargs):
            return None

        monkeypatch.setattr("app.api.v1.reading_sessions.generate_report", local_report_only)
        response = client.post("/api/v1/reading-sessions/1/completions", headers=guardian_headers(),
                               json={"reason": "USER_FINISH", "expectedRevision": 1, "clientEventId": "finish"})
        assert response.status_code == 200, response.text
    else:
        with closing(connect()) as db, db:
            db.execute("UPDATE story_versions SET status='APPROVED_PRIVATE' WHERE id=1")
    with closing(connect()) as db:
        row = db.execute("SELECT status,token_digest,terminal_reason FROM device_pairings WHERE pairing_id=?", (issued["pairingId"],))
        assert tuple(row.fetchone()) == ("REVOKED", None, "UPSTREAM")
    if cause in ("withdraw", "invalid-visibility"):
        response = client.post(PAIRINGS, headers=guardian_headers(RELOGIN), json=issue_body())
        assert_error(response, 409, "PAIRING_ALREADY_ISSUED")
        with closing(connect()) as db, db:
            db.execute("UPDATE story_versions SET status='PUBLISHED' WHERE id=1")
    assert assert_data(lookup(client, token=RELOGIN), 200)["pairing"]["status"] == "REVOKED"
    assert rejected_assignment(token["accessToken"]) == (401, "AUTH_REQUIRED")


def test_revocation_trigger_rollback_preserves_authoritative_state(client):
    _, token = claim_http(client)
    with closing(connect()) as db, pytest.raises(sqlite3.IntegrityError), db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE story_versions SET status='WITHDRAWN' WHERE id=1")
        assert db.execute("SELECT status FROM device_pairings").fetchone()[0] == "REVOKED"
        db.execute("INSERT INTO storybooks(id,source_type,created_at) VALUES(1,'LIBRARY',1)")
    with closing(connect()) as db:
        assert db.execute("SELECT status FROM story_versions").fetchone()[0] == "PUBLISHED"
    assert assignment(token["accessToken"])["readingSessionId"] == 1


@pytest.mark.parametrize("delete_profile", [False, True], ids=["delete-session", "delete-profile"])
def test_web_deletion_cleans_device_rows_and_preserves_other_family(client, delete_profile):
    first, token = claim_http(client)
    other = assert_data(client.post(PAIRINGS, headers=guardian_headers(OTHER),
                                   json=issue_body(session=2, device="installation-002")), 201)
    with closing(connect()) as db, db:
        generation, = db.execute("SELECT generation FROM device_pairings WHERE pairing_id=?", (first["pairingId"],)).fetchone()
        add_event_receipt(db, first["pairingId"], 3, key="first", generation=generation)
    route = "/api/v1/child-profiles/1" if delete_profile else "/api/v1/reading-sessions/1"
    assert client.delete(route, headers=guardian_headers()).status_code == 204
    with closing(connect()) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT pairing_id FROM device_pairings").fetchone()[0] == other["pairingId"]
        assert db.execute("SELECT pairing_id FROM device_pairing_issue_receipts").fetchone()[0] == other["pairingId"]
        assert db.execute("SELECT COUNT(*) FROM device_event_receipts").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM device_event_origins").fetchone()[0] == 0
        assert (db.execute("SELECT 1 FROM child_profiles WHERE id=1").fetchone() is None) is delete_profile
    assert_error(lookup(client), 404, "RESOURCE_NOT_FOUND")
    assert rejected_assignment(token["accessToken"]) == (401, "AUTH_REQUIRED")


def test_claim_write_failure_rolls_back_consumption(client):
    issued = issue_http(client)
    with closing(connect()) as db, db:
        db.execute("""CREATE TRIGGER test_abort_claim BEFORE UPDATE OF status ON device_pairings
            WHEN NEW.status='ACTIVE' BEGIN SELECT RAISE(ABORT,'test fault'); END""")
    response = client.post(CLAIM, json=claim_body(issued["pairingCode"]))
    assert_error(response, 503, "DEPENDENCY_UNAVAILABLE")
    with closing(connect()) as db, db:
        row = db.execute("SELECT status,code_digest,token_digest FROM device_pairings").fetchone()
        assert row[0] == "PENDING" and row[1] and row[2] is None
        assert db.execute("SELECT COUNT(*) FROM device_pairing_rate_events").fetchone()[0] == 2
        db.execute("DROP TRIGGER test_abort_claim")
    assert_data(client.post(CLAIM, json=claim_body(issued["pairingCode"])), 201)


def test_isolated_endpoints_fail_closed_if_keys_unavailable(client, monkeypatch):
    monkeypatch.delenv(KEY_NAMES[0])
    assert_error(lookup(client), 503, "DEPENDENCY_UNAVAILABLE", retryable=True)
    assert_error(client.post(PAIRINGS, headers=guardian_headers(), json=issue_body()), 503, "DEPENDENCY_UNAVAILABLE")
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM device_pairings").fetchone()[0] == 0


def test_web_progress_updates_assignment_without_web_event_receipt(client):
    _, token = claim_http(client)
    first = assignment(token["accessToken"])
    assert first["page"] == {"text": "current-page-text", "imageRef": None, "defaultNextPageNumber": 2}
    response = client.post("/api/v1/reading-sessions/1/events", headers=guardian_headers(), json={
        "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 1, "clientEventId": "web-next",
    })
    assert response.status_code == 201, response.text
    second = assignment(token["accessToken"])
    assert (second["currentPage"], second["revision"], second["lastDeviceEvent"]) == (2, 2, None)
    assert second["page"] == {"text": "other-page-text", "imageRef": None, "defaultNextPageNumber": None}


@pytest.mark.parametrize("invalid_fk", [False, True], ids=["upgrade-a1", "rollback-on-foreign-key-check"])
def test_a2_incremental_migration_preserves_existing_a1_data(database, invalid_fk):
    issued = call_pairing(issue_pairing, guardian=1, auth_session=1, body=issue_body(), now=database)
    token = call_pairing(claim_pairing, body=claim_body(issued["pairingCode"]), source="test-peer", now=database)
    with closing(connect()) as db:
        with db:
            triggers = [row[0] for row in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='trigger' AND name GLOB 'device_a2_*'"
            )]
            for trigger in triggers:
                assert trigger.isidentifier()
                db.execute(f"DROP TRIGGER {trigger}")
            db.execute("DROP TABLE device_pairing_rate_events")
        if invalid_fk:
            db.execute("PRAGMA foreign_keys=OFF")
            with db:
                db.execute("INSERT INTO storybooks(id,source_type,owner_guardian_id,created_at) VALUES(2,'ORIGINAL',999,1)")
            db.execute("PRAGMA foreign_keys=ON")
            with pytest.raises(sqlite3.IntegrityError):
                migrate_devices(db)
            assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='device_pairing_rate_events'").fetchone() is None
            assert db.execute("SELECT 1 FROM sqlite_schema WHERE name GLOB 'device_a2_*'").fetchone() is None
            with db:
                db.execute("DELETE FROM storybooks WHERE id=2")
        migrate_devices(db)
        migrate_devices(db)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='device_pairing_rate_events'").fetchone()
        assert db.execute("SELECT COUNT(*) FROM reading_sessions").fetchone()[0] == 2
        assert db.execute("SELECT status FROM device_pairings").fetchone()[0] == "ACTIVE"
        with db:
            db.execute("UPDATE story_versions SET status='WITHDRAWN' WHERE id=1")
        assert db.execute("SELECT status FROM device_pairings").fetchone()[0] == "REVOKED"
    assert rejected_assignment(token["accessToken"]) == (401, "AUTH_REQUIRED")


def test_guardian_deletion_replays_from_backup_before_device_migration(client, tmp_path, monkeypatch):
    from app.api.v1.auth import password_hash
    from app.services import guardian_deletion

    _, token = claim_http(client)
    legacy = tmp_path / "before-devices.sqlite3"
    with closing(connect()) as db, db:
        db.execute("UPDATE accounts SET password_hash=? WHERE id=1", (password_hash("synthetic-erase-password"),))
    with closing(connect()) as db, closing(sqlite3.connect(legacy)) as backup:
        db.backup(backup)
        backup.execute("PRAGMA foreign_keys=ON")
        triggers = [row[0] for row in backup.execute(
            "SELECT name FROM sqlite_schema WHERE type='trigger' AND name GLOB 'device_a2_*'"
        )]
        for trigger in triggers:
            assert trigger.isidentifier()
            backup.execute(f"DROP TRIGGER {trigger}")
        backup.executescript("""
            DROP TABLE device_event_receipts;
            DROP TABLE device_event_origins;
            DROP TABLE device_pairing_issue_receipts;
            DROP TABLE device_pairings;
            DROP TABLE device_auth_state;
            DROP TABLE device_pairing_rate_events;
            ALTER TABLE auth_sessions DROP COLUMN authenticated_at;
        """)
    journal_dir = tmp_path / "isolated-journal"
    journal_dir.mkdir()
    monkeypatch.setenv("ZHIYA_DELETION_LEDGER", str(journal_dir / "erasures.sqlite3"))
    monkeypatch.setenv("ZHIYA_DELETION_KEY", "ab" * 32)
    monkeypatch.setenv("ZHIYA_DELETION_LEDGER_ID", guardian_deletion.initialize())
    response = client.post("/api/v1/auth/account-deletion", headers=guardian_headers(), json={
        "expectedAccountId": 1, "password": "synthetic-erase-password", "confirmation": "DELETE_MY_FAMILY",
    })
    assert response.status_code == 204, response.text
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM device_pairings").fetchone()[0] == 0
    assert rejected_assignment(token["accessToken"]) == (401, "AUTH_REQUIRED")
    monkeypatch.setenv("ZHIYA_DB_PATH", str(legacy))
    assert guardian_deletion.before_serving()
    with closing(connect()) as db:
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='device_pairings'").fetchone() is None
        assert [row[0] for row in db.execute("SELECT id FROM reading_sessions")] == [2]
        assert db.execute("SELECT id FROM accounts WHERE role='GUARDIAN'").fetchone()[0] == 3
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

# A4/A5 isolated HTTP acceptance. Reuse the same real-schema fixture and provider tripwire.
ASSIGNMENT = "/api/v1/devices/me/assignment"
EVENTS = "/api/v1/devices/me/events"
MEDIA = "/api/v1/devices/me/media/"


def device_headers(token):
    return {"Authorization":f"Bearer {token}"}


def turn_body(key="turn-1",revision=1,page=2):
    return {"eventType":"PAGE_CHANGED","pageNumber":page,"expectedRevision":revision,"clientEventId":key}


def install_pinned_images():
    import json
    from io import BytesIO
    from PIL import Image
    from app.services.story_media import _pin_store_root
    root=_pin_store_root()/"blobs"
    root.mkdir(parents=True,exist_ok=True)
    pages={}
    for page,fmt in ((1,"PNG"),(2,"WEBP")):
        out=BytesIO()
        Image.new("RGBA",(640,480),(0,0,0,0)).save(out,fmt)
        data=out.getvalue()
        name=hashlib.sha256(data).hexdigest()+"."+fmt.lower()
        (root/name).write_bytes(data)
        pages[str(page)]={"blob":name}
    with closing(connect()) as db,db:
        db.execute("UPDATE story_versions SET approved_page_media_json=? WHERE id=1",(json.dumps(pages),))


def test_a4_replay_revision_receipts_and_web_key_collision(client):
    _,claimed=claim_http(client)
    headers=device_headers(claimed["accessToken"])
    payload=turn_body()
    first=assert_data(client.post(EVENTS,headers=headers,json=payload),201)
    assert first["revision"]==2
    assert assert_data(client.post(EVENTS,headers=headers,json=payload),200)==first
    assert_error(client.post(EVENTS,headers=headers,json=turn_body(page=1)),409,"IDEMPOTENCY_CONFLICT")
    assert_error(client.post(EVENTS,headers=headers,json=turn_body(key="stale")),409,"SESSION_CONFLICT")
    assert_error(client.post(EVENTS,headers=headers,json=turn_body(key="stale",revision=2)),409,"IDEMPOTENCY_CONFLICT")
    assert_error(client.post(EVENTS,headers=headers,json=turn_body(key="stale")),409,"SESSION_CONFLICT")
    with closing(connect()) as db:
        internal=db.execute("SELECT request_key FROM interaction_events WHERE id=?",(first["interactionEventId"],)).fetchone()[0]
        assert db.execute("SELECT COUNT(*) FROM request_executions WHERE scope_type='SESSION_EVENT' AND scope_id=1").fetchone()[0]==0
        assert db.execute("SELECT COUNT(*) FROM device_event_origins").fetchone()[0]==1
    web=client.post("/api/v1/reading-sessions/1/events",headers=guardian_headers(),
                    json=turn_body(key=internal,revision=2,page=1))
    assert web.status_code==409
    assert web.json()["error"]["code"]=="IDEMPOTENCY_CONFLICT"
    with closing(connect()) as db:
        assert db.execute("SELECT current_page_no,revision FROM reading_sessions WHERE id=1").fetchone()[:]==(2,2)
        assert db.execute("SELECT COUNT(*) FROM interaction_events WHERE session_id=1").fetchone()[0]==2
        assert db.execute("SELECT COUNT(*) FROM request_executions WHERE scope_type='SESSION_EVENT' AND scope_id=1").fetchone()[0]==0


def test_a4_web_pending_key_collision_retries_and_stable_failure(client,monkeypatch):
    _,claimed=claim_http(client)
    headers=device_headers(claimed["accessToken"])
    with closing(connect()) as db,db:
        db.execute("""INSERT INTO request_executions(owner_account_id,session_id,scope_type,scope_id,
            client_request_id,request_digest,status,execution_token,started_at,deadline_at)
            VALUES (1,1,'SESSION_EVENT',1,'occupied','test','RUNNING','test',1,2)""")
    monkeypatch.setattr("app.services.device_events.secrets.token_urlsafe",lambda _: "occupied")
    assert_error(client.post(EVENTS,headers=headers,json=turn_body()),409,"IDEMPOTENCY_CONFLICT")
    # Fixture tears down the patch after this test.
    # Original failed key remains stable and no write happened.
    with closing(connect()) as db:
        assert db.execute("SELECT revision FROM reading_sessions WHERE id=1").fetchone()[0]==1
        assert db.execute("SELECT outcome,error_code FROM device_event_receipts").fetchone()[:]==("FAILED","IDEMPOTENCY_CONFLICT")


def test_a4_unprojectable_next_page_and_replay_after_revoke(client):
    issued,claimed=claim_http(client)
    headers=device_headers(claimed["accessToken"])
    with closing(connect()) as db,db:
        db.execute("UPDATE story_pages SET body_text=? WHERE version_id=1 AND page_no=2",("芽"*257,))
        db.execute("UPDATE story_versions SET approved_page_media_json='{}' WHERE id=1")
    assignment = assert_data(client.get(ASSIGNMENT, headers=headers), 200)
    assert assignment["page"]["defaultNextPageNumber"] is None
    assert_error(client.post(EVENTS,headers=headers,json=turn_body()),422,"DEVICE_CONTENT_UNSUPPORTED")
    with closing(connect()) as db,db:
        db.execute("UPDATE story_pages SET body_text='fixed' WHERE version_id=1 AND page_no=2")
    assert_error(client.post(EVENTS,headers=headers,json=turn_body()),422,"DEVICE_CONTENT_UNSUPPORTED")
    assert_data(client.post(EVENTS,headers=headers,json=turn_body(key="new")),201)
    assert client.delete(f"{PAIRINGS}/{issued['pairingId']}",headers=guardian_headers()).status_code==204
    assert_error(client.post(EVENTS,headers=headers,json=turn_body(key="new")),401,"AUTH_REQUIRED")


def test_a4_web_and_device_same_revision_serialize(client):
    _, claimed = claim_http(client)
    barrier = Barrier(2)

    def turn(path, headers, key):
        barrier.wait(timeout=5)
        return client.post(path, headers=headers, json=turn_body(key=key))

    with ThreadPoolExecutor(2) as executor:
        web = executor.submit(turn, "/api/v1/reading-sessions/1/events", guardian_headers(), "web")
        device = executor.submit(turn, EVENTS, device_headers(claimed["accessToken"]), "device")
        results = [web.result(timeout=10), device.result(timeout=10)]
    assert sorted(result.status_code for result in results) == [201, 409]
    assert next(result for result in results if result.status_code == 409).json()["error"]["code"] == "SESSION_CONFLICT"
    with closing(connect()) as db:
        assert db.execute("SELECT revision, visited_pages_json FROM reading_sessions WHERE id=1").fetchone()[:] == (2, "[1, 2]")
        assert db.execute("SELECT COUNT(*) FROM interaction_events WHERE session_id=1 AND event_type='PAGE_CHANGED'").fetchone()[0] == 1


def test_a4_receipt_failure_rolls_back_and_same_key_can_retry(client):
    _, claimed = claim_http(client)
    headers = device_headers(claimed["accessToken"])
    with closing(connect()) as db, db:
        db.execute("""CREATE TRIGGER fail_device_receipt BEFORE INSERT ON device_event_receipts
                      BEGIN SELECT RAISE(ABORT, 'test'); END""")
    assert_error(client.post(EVENTS, headers=headers, json=turn_body()), 504, "REQUEST_OUTCOME_UNKNOWN")
    with closing(connect()) as db, db:
        assert db.execute("SELECT current_page_no,revision FROM reading_sessions WHERE id=1").fetchone()[:] == (1, 1)
        assert db.execute("SELECT COUNT(*) FROM interaction_events WHERE session_id=1").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM device_event_origins").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM device_event_receipts").fetchone()[0] == 0
        db.execute("DROP TRIGGER fail_device_receipt")
    assert_data(client.post(EVENTS, headers=headers, json=turn_body()), 201)


def test_a4_new_pairing_has_independent_success_receipts(client):
    issued, claimed = claim_http(client)
    old_headers = device_headers(claimed["accessToken"])
    first = assert_data(client.post(EVENTS, headers=old_headers, json=turn_body()), 201)
    assert client.delete(f"{PAIRINGS}/{issued['pairingId']}", headers=guardian_headers()).status_code == 204
    with closing(connect()) as db, db:
        db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES (1,3,'fixture','')")
        db.execute("UPDATE story_pages SET default_next_page_number=3 WHERE version_id=1 AND page_no=2")
        db.execute("UPDATE story_versions SET approved_page_media_json='{}' WHERE id=1")
    issued = issue_http(client, key="issue-again")
    new = assert_data(client.post(CLAIM, json=claim_body(issued["pairingCode"])), 201)
    new_headers = device_headers(new["accessToken"])
    assert assert_data(client.get(ASSIGNMENT, headers=new_headers), 200)["lastDeviceEvent"] is None
    second = assert_data(client.post(EVENTS, headers=new_headers, json=turn_body(revision=2, page=3)), 201)
    assert second["revision"] == 3 and second["interactionEventId"] != first["interactionEventId"]
    assert_error(client.post(EVENTS, headers=old_headers, json=turn_body()), 401, "AUTH_REQUIRED")


def test_a5_real_jpeg_current_visit_and_cross_family(client):
    from io import BytesIO
    from PIL import Image
    install_pinned_images()
    _,claimed=claim_http(client)
    headers=device_headers(claimed["accessToken"])
    snapshot=assert_data(client.get(ASSIGNMENT,headers=headers),200)
    key=snapshot["page"]["imageRef"]
    assert isinstance(key,str) and len(key)==43
    image=client.get(MEDIA+key,headers=headers)
    assert image.status_code==200
    assert image.headers["Content-Type"]=="image/jpeg"
    assert image.headers["Cache-Control"]=="private, no-store"
    assert image.headers["X-Content-Type-Options"]=="nosniff"
    assert len(image.content)<=256*1024
    with Image.open(BytesIO(image.content)) as decoded:
        decoded.load()
        assert decoded.format=="JPEG" and decoded.mode=="RGB"
        assert decoded.size==(400,300)
        assert not decoded.info.get("progressive")
        assert min(decoded.getpixel((0,0)))>=250
    other=assert_data(client.post(PAIRINGS,headers=guardian_headers(OTHER),json=issue_body(session=2,device="installation-002",key="other")),201)
    other_token=assert_data(client.post(CLAIM,json=claim_body(other["pairingCode"],device="installation-002")),201)["accessToken"]
    assert_error(client.get(MEDIA+key,headers=device_headers(other_token)),404,"RESOURCE_NOT_FOUND")
    assert_data(client.post(EVENTS,headers=headers,json=turn_body()),201)
    assert_error(client.get(MEDIA+key,headers=headers),404,"RESOURCE_NOT_FOUND")
    new=assert_data(client.get(ASSIGNMENT,headers=headers),200)
    assert new["page"]["imageRef"]!=key
    assert new["lastDeviceEvent"]["clientEventId"]=="turn-1"
    assert client.get(MEDIA+new["page"]["imageRef"],headers=headers).status_code==200


def test_a5_revoke_during_conversion_no_private_bytes(client,monkeypatch):
    from app.services import device_media
    install_pinned_images()
    issued,claimed=claim_http(client)
    headers=device_headers(claimed["accessToken"])
    key=assert_data(client.get(ASSIGNMENT,headers=headers),200)["page"]["imageRef"]
    original=device_media.render_visit
    def revoke(visit):
        image=original(visit)
        with closing(connect()) as db,db:
            db.execute("UPDATE auth_sessions SET revoked_at=? WHERE id=1",(int(time.time()*1000),))
        return image
    monkeypatch.setattr(device_media,"render_visit",revoke)
    assert_error(client.get(MEDIA+key,headers=headers),401,"AUTH_REQUIRED")


def test_a5_revoke_before_asgi_response_start(client, monkeypatch):
    from app.api.v1 import devices

    install_pinned_images()
    _, claimed = claim_http(client)
    headers = device_headers(claimed["accessToken"])
    key = assert_data(client.get(ASSIGNMENT, headers=headers), 200)["page"]["imageRef"]
    original = devices.fresh_visit

    def revoke(*args, **kwargs):
        with closing(connect()) as db, db:
            db.execute("UPDATE auth_sessions SET revoked_at=? WHERE id=1", (int(time.time()*1000),))
        return original(*args, **kwargs)

    monkeypatch.setattr(devices, "fresh_visit", revoke)
    assert_error(client.get(MEDIA+key, headers=headers), 401, "AUTH_REQUIRED")


@pytest.mark.parametrize("name", ["1", "1.released"])
def test_a5_bound_filesystem_snapshot_and_missing_binding(client, name):
    import json
    from app.services import story_media

    install_pinned_images()
    meta, binding = story_media._manifest_paths(story_media._pin_store_root(), name)
    with closing(connect()) as db, db:
        version = db.execute("SELECT * FROM story_versions WHERE id=1").fetchone()
        manifest = {"identity": story_media._identity_for_row(version, "LIBRARY"), "cover": None,
                    "pages": json.loads(version["approved_page_media_json"])}
        db.execute("UPDATE story_versions SET approved_page_media_json=NULL WHERE id=1")
    raw = json.dumps(manifest).encode()
    meta.parent.mkdir(parents=True, exist_ok=True)
    binding.parent.mkdir(parents=True, exist_ok=True)
    meta.write_bytes(raw)
    binding.write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")
    _, claimed = claim_http(client)
    headers = device_headers(claimed["accessToken"])
    key = assert_data(client.get(ASSIGNMENT, headers=headers), 200)["page"]["imageRef"]
    assert client.get(MEDIA+key, headers=headers).status_code == 200
    binding.unlink()
    assert_error(client.get(MEDIA+key, headers=headers), 503, "DEPENDENCY_UNAVAILABLE", retryable=True)
    assert not binding.exists()


def test_a5_cmyk_is_rgb_with_preserved_aspect_ratio():
    from io import BytesIO
    from PIL import Image
    from app.services.device_media import jpeg_from_bytes

    out = BytesIO()
    Image.new("CMYK", (200, 800), (0, 255, 255, 0)).save(out, "JPEG")
    result = jpeg_from_bytes(out.getvalue())
    assert len(result) <= 256*1024
    with Image.open(BytesIO(result)) as decoded:
        decoded.load()
        assert decoded.mode == "RGB" and decoded.size == (75, 300)
        r, g, b = decoded.getpixel((10, 10))
        assert r > 245 and g < 10 and b < 10
    assert jpeg_from_bytes(out.getvalue()[:-2]) is None


def test_a5_bad_source_limits():
    from io import BytesIO
    from PIL import Image
    from app.services.device_media import jpeg_from_bytes,MAX_SOURCE_BYTES
    assert jpeg_from_bytes(b"not-image") is None
    assert jpeg_from_bytes(b"x"*(MAX_SOURCE_BYTES+1)) is None
    out=BytesIO()
    Image.new("RGB",(4001,2000)).save(out,"PNG")
    assert jpeg_from_bytes(out.getvalue()) is None



def test_a6_passive_sync_is_guardian_read_only_with_origin(client):
    _,claimed=claim_http(client)
    headers=device_headers(claimed["accessToken"])
    result=assert_data(client.post(EVENTS,headers=headers,json=turn_body()),201)
    route="/api/v1/reading-sessions/1?view=device-sync"
    with closing(connect()) as db:
        event_count=db.execute("SELECT COUNT(*) FROM interaction_events").fetchone()[0]
        receipts=db.execute("SELECT COUNT(*) FROM request_executions").fetchone()[0]
    synced=assert_data(client.get(route,headers=guardian_headers()),200)
    assert synced["session"]["revision"]==2
    assert synced["events"][-1]=={"interactionEventId":result["interactionEventId"],"eventType":"PAGE_CHANGED","pageNumber":2,"source":"DEVICE"}
    assert_error(client.get(route,headers=guardian_headers(OTHER)),404,"RESOURCE_NOT_FOUND")
    assert_error(client.get(route,headers=guardian_headers(ADMIN)),403,"FORBIDDEN")
    assert_error(client.get(route,headers=headers),401,"AUTH_REQUIRED")
    child = "synthetic-passive-sync-child"
    now = int(time.time() * 1000)
    with closing(connect()) as db, db:
        db.execute("""INSERT INTO child_grants(profile_id,issued_by_session_id,token_digest,issued_at,expires_at)
                      VALUES (1,4,?,?,?)""", (token_digest(child), now-1000, now+60000))
    assert_error(client.get(route,headers=guardian_headers(child)),403,"FORBIDDEN")
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM interaction_events").fetchone()[0]==event_count
        assert db.execute("SELECT COUNT(*) FROM request_executions").fetchone()[0]==receipts


def test_a7_device_route_errors_no_store_and_unmounted_default(client):
    response=client.get("/api/v1/devices/me/not-implemented")
    assert response.status_code==404
    assert response.headers["Cache-Control"]=="private, no-store"
    response=client.post(MEDIA+"unimplemented")
    assert response.status_code==405
    assert response.headers["Cache-Control"]=="private, no-store"
    assert response.headers["X-Content-Type-Options"]=="nosniff"


def test_a7_default_gate_and_error_responses(database, monkeypatch):
    from app.api.v1 import devices

    with TestClient(create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings())) as ordinary:
        assert ordinary.get(ASSIGNMENT).status_code == 404
        assert ordinary.get(ASSIGNMENT).headers["Cache-Control"] == "private, no-store"
        sync = ordinary.get("/api/v1/reading-sessions/1?view=device-sync", headers=guardian_headers())
        assert_error(sync, 503, "DEPENDENCY_UNAVAILABLE")
    monkeypatch.delenv("ZHIYA_DEVICE_API_ENABLED")
    with TestClient(create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings(),
                               isolated_device_routes=True)) as isolated:
        assert_error(isolated.get(ASSIGNMENT), 401, "AUTH_REQUIRED")
        assert_error(isolated.get("/api/v1/reading-sessions/0?view=device-sync"), 422, "VALIDATION_ERROR")

        def fail_inside_route(*_args, **_kwargs):
            raise RuntimeError("test unexpected endpoint error")

        monkeypatch.setattr(devices, "reserve_request", fail_inside_route)
        error = isolated.get(MEDIA+"synthetic-key")
        assert_error(error, 500, "INTERNAL_ERROR")
        assert error.headers["X-Content-Type-Options"] == "nosniff"


def test_a7_authenticated_operation_rate_limit(client,monkeypatch):
    from app.services import device_operations
    _,claimed=claim_http(client)
    headers=device_headers(claimed["accessToken"])
    monkeypatch.setitem(device_operations.LIMITS,"event",2)
    body=turn_body()
    assert_data(client.post(EVENTS,headers=headers,json=body),201)
    assert_data(client.post(EVENTS,headers=headers,json=body),200)
    denied=client.post(EVENTS,headers=headers,json=body)
    assert_error(denied,429,"RATE_LIMITED",retryable=True)
    assert denied.headers["Retry-After"]=="60"


def test_a7_read_limits_are_durable_and_separate(client, monkeypatch):
    from app.services import device_operations

    install_pinned_images()
    _, claimed = claim_http(client)
    headers = device_headers(claimed["accessToken"])
    for operation in ("assignment", "media"):
        monkeypatch.setitem(device_operations.LIMITS, operation, 1)
    key = assert_data(client.get(ASSIGNMENT, headers=headers), 200)["page"]["imageRef"]
    image = client.get(MEDIA+key, headers=headers)
    assert image.status_code == 200 and image.headers["Content-Type"] == "image/jpeg"
    for url in (ASSIGNMENT, MEDIA+key):
        denied = client.get(url, headers=headers)
        assert_error(denied, 429, "RATE_LIMITED", retryable=True)
        assert denied.headers["Retry-After"] == "60"
    with closing(connect()) as db:
        counts = db.execute("SELECT bucket,COUNT(*) FROM device_pairing_rate_events WHERE bucket LIKE 'usage:%' GROUP BY bucket").fetchall()
    assert sorted(row[1] for row in counts) == [1, 1, 2]
    assert all(claimed["accessToken"] not in row[0] and DEVICE not in row[0] for row in counts)


def test_a7_media_conversion_saturation_releases_slots(client, monkeypatch):
    from threading import Event, Lock
    from app.services import device_media

    install_pinned_images()
    _, claimed = claim_http(client)
    headers = device_headers(claimed["accessToken"])
    key = assert_data(client.get(ASSIGNMENT, headers=headers), 200)["page"]["imageRef"]
    ready, release = Event(), Event()
    lock = Lock()
    conversions = 0
    render = device_media.render_visit

    def hold_conversion(visit):
        nonlocal conversions
        with lock:
            conversions += 1
            if conversions == 2:
                ready.set()
        assert release.wait(timeout=15)
        return render(visit)

    with monkeypatch.context() as patch:
        patch.setattr(device_media, "render_visit", hold_conversion)
        with ThreadPoolExecutor(2) as pool:
            requests = [pool.submit(client.get, MEDIA+key, headers=headers) for _ in range(2)]
            try:
                assert ready.wait(timeout=15)
                assert_error(client.get(MEDIA+key, headers=headers), 503, "DEPENDENCY_UNAVAILABLE", retryable=True)
            finally:
                release.set()
            assert [request.result(timeout=15).status_code for request in requests] == [200, 200]
    assert client.get(MEDIA+key, headers=headers).status_code == 200


def test_a7_disabled_gate_durably_revokes_and_cleans(client,monkeypatch):
    from app.services.device_operations import maintain_devices
    issued,claimed=claim_http(client)
    monkeypatch.setenv("ZHIYA_DEVICE_API_ENABLED","false")
    assert maintain_devices()
    with closing(connect()) as db:
        assert db.execute("SELECT enabled FROM device_auth_state").fetchone()[0]==0
        assert db.execute("SELECT status,token_digest FROM device_pairings WHERE pairing_id=?",(issued["pairingId"],)).fetchone()[:]==("REVOKED",None)
    monkeypatch.setenv("ZHIYA_DEVICE_API_ENABLED","true")
    assert_error(client.post(EVENTS,headers=device_headers(claimed["accessToken"]),json=turn_body()),401,"AUTH_REQUIRED")


def test_a7_periodic_cleanup_expires_then_purges_receipts(database, monkeypatch):
    import asyncio
    from threading import Event
    from app import main
    from app.services import device_operations

    tick = Event()
    maintained = Event()
    now = [time.time()]
    monkeypatch.setattr(device_operations, "time", SimpleNamespace(time=lambda: now[0]))
    maintain = main.maintain_devices

    async def sleep(delay):
        if delay == 30:
            await asyncio.to_thread(tick.wait, 10)
            tick.clear()
        else:
            await asyncio.sleep(delay)

    def observed_maintenance():
        result = maintain()
        maintained.set()
        return result

    monkeypatch.setattr(main, "asyncio", SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread,
                       create_task=asyncio.create_task, CancelledError=asyncio.CancelledError))
    monkeypatch.setattr(main, "maintain_devices", observed_maintenance)
    app = create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings(), isolated_device_routes=True)
    with TestClient(app, base_url="https://testserver") as isolated:
        issued, _ = claim_http(isolated)
        with closing(connect()) as db:
            expiry = db.execute("SELECT token_expires_at FROM device_pairings WHERE pairing_id=?",
                                (issued["pairingId"],)).fetchone()[0]
        maintained.clear()
        now[0] = (expiry + 1000) / 1000
        tick.set()
        assert maintained.wait(10)
        with closing(connect()) as db:
            assert db.execute("SELECT status,terminal_at,token_digest FROM device_pairings WHERE pairing_id=?",
                              (issued["pairingId"],)).fetchone()[:] == ("EXPIRED", expiry, None)
            assert db.execute("SELECT COUNT(*) FROM device_pairing_issue_receipts").fetchone()[0] == 1
        maintained.clear()
        now[0] = (expiry + 86400000 + 1000) / 1000
        tick.set()
        assert maintained.wait(10)
        with closing(connect()) as db:
            assert db.execute("SELECT COUNT(*) FROM device_pairings").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM device_pairing_issue_receipts").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM device_pairing_rate_events").fetchone()[0] == 0
        tick.set()


def test_a7_restore_copy_rejects_old_token_receipt_and_media(client, tmp_path, monkeypatch):
    from shutil import copytree
    from app.services.device_auth import reset_after_restore
    from app.services.story_media import _pin_store_root

    install_pinned_images()
    _, claimed = claim_http(client)
    old = device_headers(claimed["accessToken"])
    turn = assert_data(client.post(EVENTS, headers=old, json=turn_body()), 201)
    old_key = assert_data(client.get(ASSIGNMENT, headers=old), 200)["page"]["imageRef"]
    original_media = _pin_store_root()
    backup = tmp_path / "restore-copy.sqlite3"
    with closing(connect()) as original, closing(sqlite3.connect(backup)) as restored:
        original.backup(restored)
    monkeypatch.setenv("ZHIYA_DB_PATH", str(backup))
    copytree(original_media, _pin_store_root())
    assert client.get(MEDIA+old_key, headers=old).status_code == 200
    for name, key in zip(KEY_NAMES, (b"d"*32, b"e"*32, b"f"*32), strict=True):
        monkeypatch.setenv(name, base64url(key))
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        reset_after_restore(db, DeviceConfig.from_env(), int(time.time()*1000))
    assert_error(client.get(ASSIGNMENT, headers=old), 401, "AUTH_REQUIRED")
    assert_error(client.post(EVENTS, headers=old, json=turn_body()), 401, "AUTH_REQUIRED")
    assert_error(client.get(MEDIA+old_key, headers=old), 401, "AUTH_REQUIRED")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        assert db.execute("SELECT enabled FROM device_auth_state").fetchone()[0] == 0
        assert db.execute("SELECT revision FROM reading_sessions WHERE id=1").fetchone()[0] == turn["revision"]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        enable_isolated_gate(db, DeviceConfig.from_env())
    issued = issue_http(client, key="fixture-restored")
    claimed = assert_data(client.post(CLAIM, json=claim_body(issued["pairingCode"])), 201)
    new = device_headers(claimed["accessToken"])
    assert assert_data(client.get(ASSIGNMENT, headers=new), 200)["lastDeviceEvent"] is None
    assert_error(client.get(MEDIA+old_key, headers=new), 404, "RESOURCE_NOT_FOUND")
