import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v1.auth import SESSION_SECONDS, _login_attempts, token_digest
from app.api.v1.profiles import YAYA_CONSENT_NOTICE_VERSION
from app.main import app

SCHEMA = Path(__file__).resolve().parents[2] / "database" / "schema.sql"


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "test.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
    _login_attempts.clear()
    with TestClient(app, base_url="https://testserver") as test_client:
        yield test_client, path
    _login_attempts.clear()


def register_and_login(client, account="guardian"):
    credentials = {"account": account, "password": "strong-pass-123"}
    assert client.post("/api/v1/auth/registrations", json=credentials).status_code == 201
    response = client.post("/api/v1/auth/sessions", json=credentials)
    assert response.status_code == 201
    cookies = response.headers.get_list("set-cookie")
    assert any("zhiya_session=" in item and "Secure" in item and "HttpOnly" in item
               and "SameSite=lax" in item for item in cookies)
    return {"X-CSRF-Token": client.cookies["zhiya_csrf"]}


def test_first_web_login_recovers_legacy_auth_schema_after_startup_lock(tmp_path, monkeypatch, lock_for_business_startup):
    path = tmp_path / "legacy-auth.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    _login_attempts.clear()
    legacy_schema = SCHEMA.read_text(encoding="utf-8").split("-- H10-A1 additive device schema", 1)[0]
    legacy_schema = legacy_schema.replace(",\n    authenticated_at INTEGER", "")
    with closing(sqlite3.connect(path, check_same_thread=False)) as blocker:
        blocker.executescript(legacy_schema)
        with blocker:
            blocker.execute("INSERT INTO accounts(id,account,password_hash,role,created_at) "
                            "VALUES (1,'legacy','fixture','GUARDIAN',1)")
            blocker.execute("INSERT INTO auth_sessions (account_id,token_digest,expires_at) "
                            "VALUES (1,'legacy-digest',?)", (int(time.time() * 1000) + 600_000,))
        lock_for_business_startup(blocker)
        with TestClient(app, base_url="https://testserver") as web:
            assert "authenticated_at" not in {row[1] for row in blocker.execute("PRAGMA table_info(auth_sessions)")}
            blocker.rollback()
            before = int(time.time() * 1000)
            register_and_login(web)
            after = int(time.time() * 1000)
            authenticated, expires = blocker.execute(
                "SELECT authenticated_at,expires_at FROM auth_sessions WHERE token_digest=?",
                (token_digest(web.cookies["zhiya_session"]),),
            ).fetchone()
            assert before <= authenticated <= after
            assert expires == authenticated + SESSION_SECONDS * 1000
            assert blocker.execute(
                "SELECT authenticated_at FROM auth_sessions WHERE token_digest='legacy-digest'"
            ).fetchone() == (None,)
            assert blocker.execute("SELECT enabled,auth_epoch FROM device_auth_state").fetchone() == (0, 0)


def test_registration_login_csrf_and_logout(client):
    client, path = client
    headers = register_and_login(client)
    duplicate = client.post("/api/v1/auth/registrations", json={"account": "guardian", "password": "strong-pass-123"})
    assert duplicate.status_code == 409
    with closing(sqlite3.connect(path)) as db:
        session_id, revoked = db.execute("SELECT id, revoked_at FROM auth_sessions").fetchone()
        assert revoked is None
        stored = db.execute("SELECT password_hash FROM accounts").fetchone()[0]
        assert stored.startswith("scrypt$") and "strong-pass-123" not in stored
    assert client.post("/api/v1/child-profiles", json={"ageBand": "AGE_4_5", "preferredMinutes": 10}).status_code == 403
    response = client.post("/api/v1/child-profiles", headers=headers, json={
        "nickname": " 小芽 ", "ageBand": "AGE_4_5", "preferredMinutes": 10
    })
    assert response.status_code == 201
    profile = response.json()["data"]
    assert profile["nickname"] == "小芽" and profile["interests"] == []
    assert client.delete("/api/v1/auth/sessions/current").status_code == 403
    assert client.delete("/api/v1/auth/sessions/current", headers=headers).status_code == 204
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT revoked_at FROM auth_sessions WHERE id = ?", (session_id,)).fetchone()[0] is not None
    assert client.get("/api/v1/child-profiles").status_code == 401


def test_current_identity_restores_admin_without_granting_guardian_access(client):
    client, path = client
    url = "/api/v1/auth/sessions/current"
    assert client.get(url).status_code == 401
    headers = register_and_login(client)
    guardian = client.get(url)
    assert guardian.json()["data"]["role"] == "GUARDIAN"
    account_id = guardian.json()["data"]["accountId"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE accounts SET role = 'ADMIN' WHERE id = ?", (account_id,))
    response = client.get(url)
    assert response.json()["data"] == {"role": "ADMIN", "accountId": account_id}
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/api/v1/child-profiles").status_code == 403
    assert client.delete(url).status_code == 403
    assert client.delete(url, headers=headers).status_code == 204
    assert client.get(url).status_code == 401


def test_expired_revoked_and_invalid_sessions_are_rejected(client):
    client, path = client
    headers = register_and_login(client)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE auth_sessions SET expires_at = 0")
    assert client.get("/api/v1/child-profiles").status_code == 401
    assert client.delete("/api/v1/auth/sessions/current", headers=headers).status_code == 401


def test_non_ascii_csrf_rejected_without_changing_profile_or_session(client):
    client, _ = client
    headers = register_and_login(client)
    payload = {"ageBand": "AGE_4_5", "preferredMinutes": 10}
    bad_headers = {"X-CSRF-Token": b"\xff"}
    profile = client.post("/api/v1/child-profiles", headers=headers, json=payload).json()["data"]
    for response in (
        client.post("/api/v1/child-profiles", headers=bad_headers, json=payload),
        client.patch(f"/api/v1/child-profiles/{profile['childProfileId']}", headers=bad_headers,
                     json={"preferredMinutes": 20}),
        client.delete("/api/v1/auth/sessions/current", headers=bad_headers),
    ):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "CSRF_INVALID"
    assert client.get("/api/v1/child-profiles").json()["data"]["items"] == [profile]
    assert client.delete("/api/v1/auth/sessions/current", headers=headers).status_code == 204


def test_profile_ownership_and_partial_updates(client):
    first, _ = client
    headers = register_and_login(first)
    create = first.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_3_4", "preferredMinutes": 12, "interests": [" 动物 "]
    })
    profile_id = create.json()["data"]["childProfileId"]
    update = first.patch(f"/api/v1/child-profiles/{profile_id}", headers=headers,
                         json={"interests": [], "nickname": None})
    assert update.status_code == 200
    assert update.json()["data"]["ageBand"] == "AGE_3_4"
    assert update.json()["data"]["interests"] == []
    assert first.patch(f"/api/v1/child-profiles/{profile_id}", headers=headers, json={}).status_code == 422
    assert first.patch(f"/api/v1/child-profiles/{profile_id}", headers=headers, json={"ageBand": None}).status_code == 422
    with TestClient(app, base_url="https://testserver") as second:
        other_headers = register_and_login(second, "second-guardian")
        assert second.get("/api/v1/child-profiles").json()["data"]["items"] == []
        assert second.patch(f"/api/v1/child-profiles/{profile_id}", headers=other_headers,
                            json={"preferredMinutes": 9}).status_code == 404


def test_yaya_consent_lifecycle_requires_owner_and_explicit_confirmation(client):
    guardian, path = client
    headers = register_and_login(guardian)
    profile = {"ageBand": "AGE_3_4", "preferredMinutes": 12}
    profile_id, sibling_id = [
        guardian.post("/api/v1/child-profiles", headers=headers, json=profile).json()["data"]["childProfileId"]
        for _ in range(2)
    ]
    route = f"/api/v1/child-profiles/{profile_id}/yaya-consent"
    grant = {"confirmed": True, "noticeVersion": YAYA_CONSENT_NOTICE_VERSION}
    initial = guardian.get(route)
    assert initial.headers["cache-control"] == "private, no-store"
    assert initial.json()["data"] == {
        "status": "NOT_GRANTED", "expiresAt": None, "grantedAt": None, "grantedNoticeVersion": None,
        "noticeVersion": YAYA_CONSENT_NOTICE_VERSION, "durationDays": 30, "deploymentEligible": False,
    }

    with TestClient(app, base_url="https://testserver") as other:
        assert other.get(route).status_code == 401
        other_headers = register_and_login(other, "unrelated-guardian")
        assert other.get(route).status_code == 404
        assert other.put(route, headers=other_headers, json=grant).status_code == 404
        assert other.delete(route, headers=other_headers).status_code == 404
    assert guardian.put(route, json=grant).status_code == 403
    assert guardian.put(route, headers=headers, json={**grant, "confirmed": 1}).status_code == 422
    assert guardian.put(route, headers=headers, json={**grant, "confirmed": False}).status_code == 422
    assert guardian.put(route, headers=headers, json={**grant, "noticeVersion": "yaya-parent-v1"}).status_code == 409
    assert guardian.put(route, headers=headers, json={**grant, "expiresAt": 123}).status_code == 422
    assert guardian.get(route).json()["data"]["status"] == "NOT_GRANTED"

    # Older deployments only store expiry. A fresh grant must work against this schema with the agent off.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE yaya_agent_input_consents (profile_id INTEGER PRIMARY KEY, expires_at INTEGER NOT NULL)")
    active = guardian.put(route, headers=headers, json=grant).json()["data"]
    assert active["status"] == "ACTIVE" and active["deploymentEligible"] is False
    assert 0 < active["expiresAt"] - active["grantedAt"] <= 30 * 86_400_000
    assert active["grantedNoticeVersion"] == YAYA_CONSENT_NOTICE_VERSION
    assert guardian.put(route, headers=headers, json=grant).json()["data"] == active
    assert guardian.get(f"/api/v1/child-profiles/{sibling_id}/yaya-consent").json()["data"]["status"] == "NOT_GRANTED"
    assert guardian.delete(route).status_code == 403

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE yaya_agent_input_consents SET expires_at=1 WHERE profile_id=?", (profile_id,))
    assert guardian.get(route).json()["data"]["status"] == "EXPIRED"
    assert guardian.put(route, headers=headers, json=grant).json()["data"]["status"] == "ACTIVE"
    assert guardian.delete(route, headers=headers).json()["data"]["status"] == "NOT_GRANTED"
    assert guardian.delete(route, headers=headers).json()["data"]["status"] == "NOT_GRANTED"


@pytest.mark.parametrize("older_notice", [None, "yaya-parent-v1", YAYA_CONSENT_NOTICE_VERSION])
def test_confirm_active_legacy_consent_preserves_expiry_and_records_notice_once(client, older_notice):
    guardian, path = client
    headers = register_and_login(guardian)
    child = guardian.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_3_4", "preferredMinutes": 10,
    }).json()["data"]["childProfileId"]
    route = f"/api/v1/child-profiles/{child}/yaya-consent"
    expires_at = int(time.time() * 1000) + 86_400_000
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE yaya_agent_input_consents (profile_id INTEGER PRIMARY KEY, expires_at INTEGER NOT NULL)")
        db.execute("INSERT INTO yaya_agent_input_consents VALUES (?, ?)", (child, expires_at))
        if older_notice:
            db.execute("ALTER TABLE yaya_agent_input_consents ADD COLUMN granted_at INTEGER")
            db.execute("ALTER TABLE yaya_agent_input_consents ADD COLUMN notice_version TEXT")
            db.execute("UPDATE yaya_agent_input_consents SET granted_at=1, notice_version=?", (older_notice,))
    before = guardian.get(route).json()["data"]
    assert before["status"] == "REVIEW_REQUIRED" and before["grantedNoticeVersion"] == older_notice
    assert before["expiresAt"] == expires_at and before["grantedAt"] is None
    payload = {"confirmed": True, "noticeVersion": YAYA_CONSENT_NOTICE_VERSION}
    confirmed = guardian.put(route, headers=headers, json=payload).json()["data"]
    assert confirmed["expiresAt"] == expires_at and confirmed["grantedAt"] is not None
    assert 1 < confirmed["grantedAt"] < expires_at and confirmed["grantedNoticeVersion"] == YAYA_CONSENT_NOTICE_VERSION
    assert guardian.put(route, headers=headers, json=payload).json()["data"] == confirmed
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT consent_generation FROM yaya_agent_input_consents WHERE profile_id=?",
                          (child,)).fetchone()[0]


def test_database_unavailable_and_login_limit(client, monkeypatch, tmp_path):
    client, _ = client
    for _ in range(10):
        assert client.post("/api/v1/auth/sessions", json={"account": "unknown", "password": "bad-pass-123"}).status_code == 401
    response = client.post("/api/v1/auth/sessions", json={"account": "unknown", "password": "bad-pass-123"})
    assert response.status_code == 429 and response.headers["Retry-After"]
    monkeypatch.setenv("ZHIYA_DB_PATH", str(tmp_path / "missing.sqlite3"))
    response = client.post("/api/v1/auth/registrations", json={"account": "guardian", "password": "strong-pass-123"})
    assert response.status_code == 503
    assert not (tmp_path / "missing.sqlite3").exists()


def test_concurrent_distinct_profile_updates_are_preserved(client):
    client, _ = client
    headers = register_and_login(client)
    profile_id = client.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_4_5", "preferredMinutes": 10
    }).json()["data"]["childProfileId"]
    def update(payload):
        return client.patch(f"/api/v1/child-profiles/{profile_id}", headers=headers, json=payload).status_code
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(update, [{"nickname": "小芽"}, {"preferredMinutes": 20}]))
    assert results == [200, 200]
    profile = client.get("/api/v1/child-profiles").json()["data"]["items"][0]
    assert profile["nickname"] == "小芽" and profile["preferredMinutes"] == 20
