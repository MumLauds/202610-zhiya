"""Exercise authenticated erasure and replay on isolated synthetic SQLite files."""

import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v1.auth import _login_attempts, password_hash
from app.db.connection import connect
from app.main import app
from app.services import guardian_deletion as gd

SCHEMA = Path(__file__).resolve().parents[2] / "database" / "schema.sql"
URL = "/api/v1/auth/account-deletion"
CREDS = {"account": "synthetic-parent", "password": "synthetic-password-1"}
CONFIRM = {"password": CREDS["password"], "confirmation": "DELETE_MY_FAMILY", "expectedAccountId": 1}


@pytest.fixture
def stores(tmp_path, monkeypatch):
    live = tmp_path / "business.sqlite"
    with closing(sqlite3.connect(live)) as db:
        db.executescript(SCHEMA.read_text("utf8"))
    journal = tmp_path / "isolated-journal" / "deletions.sqlite"
    journal.parent.mkdir()
    monkeypatch.setenv("ZHIYA_DB_PATH", str(live))
    monkeypatch.setenv("ZHIYA_DELETION_LEDGER", str(journal))
    monkeypatch.setenv("ZHIYA_DELETION_KEY", secrets.token_hex(32))
    monkeypatch.setenv("ZHIYA_DELETION_LEDGER_ID", gd.initialize())
    _login_attempts.clear()
    return live, journal


def login(client, creds):
    client.post("/api/v1/auth/registrations", json=creds).raise_for_status()
    response = client.post("/api/v1/auth/sessions", json=creds)
    response.raise_for_status()
    return response.json()["data"]["accountId"], {"X-CSRF-Token": client.cookies["zhiya_csrf"]}


def snapshot(source, destination):
    with closing(sqlite3.connect(source)) as origin, closing(sqlite3.connect(destination)) as target:
        origin.backup(target)


def add_private(db, owner, title):
    book = db.execute("INSERT INTO storybooks VALUES(NULL,?,'ORIGINAL',1)", (owner,)).lastrowid
    version = db.execute("""INSERT INTO story_versions(storybook_id,version_no,title,topics_json,
        age_min,age_max,license_note,status,created_at,branching) VALUES(?,1,?,'[]',3,6,'synthetic','DRAFT',1,0)""",
        (book, title)).lastrowid
    db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES(?,1,?,'none')", (version, title))
    return version


def test_guardian_erasure_replay_and_registration(stores, tmp_path, monkeypatch):
    live, journal = stores
    # A pre-upgrade account has its original salt, but no guardian_births table.
    with closing(connect()) as db, db:
        old = db.execute("INSERT INTO accounts VALUES(NULL,?,?,'GUARDIAN',1)", (CREDS["account"], password_hash(CREDS["password"]))).lastrowid
        add_private(db, old, "private synthetic story")
    before = tmp_path / "legacy-copy.sqlite"
    snapshot(live, before)
    with TestClient(app, base_url="https://testserver") as client, TestClient(app, base_url="https://testserver") as other:
        client.post("/api/v1/auth/sessions", json=CREDS).raise_for_status()
        headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
        old_token = client.cookies["zhiya_session"]
        other_id, other_headers = login(other, dict(CREDS, account="synthetic-other"))
        with closing(connect()) as db, db:
            other_version = add_private(db, other_id, "other family story")
        profile = {"nickname": "虚构芽", "ageBand": "AGE_4_5", "preferredMinutes": 12}
        client.post("/api/v1/child-profiles", json=profile, headers=headers).raise_for_status()
        other.post("/api/v1/child-profiles", json=profile, headers=other_headers).raise_for_status()
        assert client.post(URL, json=CONFIRM).status_code == 403
        assert client.post(URL, json=dict(CONFIRM, confirmation=""), headers=headers).status_code == 422
        assert client.post(URL, json=dict(CONFIRM, password="wrong-password"), headers=headers).status_code == 401
        assert client.post(URL, json=dict(CONFIRM, guardianId=other_id), headers=headers).status_code == 422
        assert client.post(URL, json=dict(CONFIRM, expectedAccountId=other_id), headers=headers).status_code == 409
        assert client.post(URL, json=CONFIRM, headers=headers).status_code == 204
        assert client.get("/api/v1/auth/sessions/current", headers={"Cookie": "zhiya_session=" + old_token}).status_code == 401
        assert other.get("/api/v1/child-profiles").status_code == 200
        with closing(connect()) as db:
            assert [r[0] for r in db.execute("SELECT id FROM accounts")] == [other_id]
            assert [r[0] for r in db.execute("SELECT id FROM story_versions")] == [other_version]
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        recreated, _ = login(client, CREDS)
        assert recreated != old
        gd.before_serving()
        assert client.get("/api/v1/auth/sessions/current").status_code == 200
    with closing(sqlite3.connect(journal)) as db:
        assert [(len(tag),) for tag, in db.execute("SELECT tag FROM markers")] == [(64,)]
        assert db.execute("SELECT count(*) FROM audit").fetchone() == (1,)
    monkeypatch.setenv("ZHIYA_DB_PATH", str(before))
    gd.before_serving()
    gd.before_serving()
    with closing(connect()) as db:
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM story_versions").fetchone()[0] == 0


def test_media_sweep_keeps_family_and_running_job_references(stores):
    import hashlib
    import json
    import time
    from app.services.erased_media import sweep
    from app.services.story_media import _pin_store_root

    live, _ = stores
    store = _pin_store_root(live)
    blobs = store / "blobs"
    blobs.mkdir(parents=True)
    def blob(color):
        from io import BytesIO
        from PIL import Image
        image = BytesIO()
        Image.new("RGB", (2, 2), (color, 100, 120)).save(image, format="PNG")
        content = image.getvalue()
        name = hashlib.sha256(content).hexdigest() + ".png"
        (blobs / name).write_bytes(content)
        return name
    shared, private, pending, late = [blob(color) for color in (10, 20, 30, 40)]
    with TestClient(app, base_url="https://testserver") as first, TestClient(app, base_url="https://testserver") as second:
        owner, headers = login(first, CREDS)
        survivor, _ = login(second, dict(CREDS, account="synthetic-other"))
        with closing(connect()) as db, db:
            mine, theirs = add_private(db, owner, "erase"), add_private(db, survivor, "keep")
            for version, names in ((mine, [shared, private]), (theirs, [shared])):
                db.execute("UPDATE story_versions SET approved_page_media_json=? WHERE id=?",
                           (json.dumps({str(i): {"blob": n} for i,n in enumerate(names, 1)}), version))
            db.execute("""CREATE TABLE IF NOT EXISTS workshop_generation_jobs(id INTEGER PRIMARY KEY
                    REFERENCES request_executions(id) ON DELETE CASCADE, request_id TEXT,images_json TEXT,
                    phase TEXT,art_mode TEXT,total_pages INTEGER,new_page_count INTEGER,lease_until INTEGER)""")
            db.execute("""CREATE TABLE IF NOT EXISTS operational_events(request_id TEXT,occurred_at INTEGER,
                          service TEXT,outcome TEXT)""")
            lease_until = int(time.time() * 1000) + 600_000
            for account, token, names in ((owner, "e"*32, [private]), (survivor, "a"*32, [pending])):
                row = db.execute("""INSERT INTO request_executions(owner_account_id,scope_type,scope_id,client_request_id,
                    request_digest,status,execution_token,started_at,deadline_at) VALUES(?,'STORY_GENERATION',?,
                    'generate','test','RUNNING','lease',1,2)""", (account, account)).lastrowid
                db.execute("""INSERT INTO workshop_generation_jobs(id,request_id,images_json,phase,art_mode,
                              total_pages,new_page_count,lease_until) VALUES(?,?,?,'IMAGE','AI',2,2,?)""",
                           (row, token, json.dumps([{"blob": name} for name in names]), lease_until))
                db.execute("INSERT INTO operational_events(request_id,occurred_at,service,outcome) VALUES(?,1,'IMAGE','OK')", (token,))
        assert first.post(URL, json=CONFIRM, headers=headers).status_code == 204
        assert (blobs/private).is_file()
        with closing(connect()) as db, db:
            assert [r[0] for r in db.execute("SELECT request_id FROM workshop_generation_jobs")] == ["a"*32]
            traces = db.execute("""SELECT request_id FROM operational_events
                                WHERE request_id IN (?,?)""", ("e"*32, "a"*32)).fetchall()
            assert [row[0] for row in traces] == ["a"*32]
            assert sweep(db, live) == 2
            assert sweep(db, live) == 0
        assert {p.name for p in blobs.iterdir()} == {shared, pending}


def test_http_diagnostics_remove_receipt_links_and_keep_only_route_metadata(stores, tmp_path, monkeypatch):
    import json
    import re

    pytest.importorskip("app.db.operational_events", reason="requires the operational-history middleware")
    media = tmp_path / "source-media"
    media.mkdir()
    mapping = tmp_path / "covers.json"
    mapping.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(media))
    monkeypatch.setenv("ZHIYA_COVER_MAPPING_PATH", str(mapping))
    with TestClient(app, base_url="https://testserver") as client:
        owner, headers = login(client, CREDS)
        profile = client.post("/api/v1/child-profiles", headers=headers,
                              json={"ageBand": "AGE_4_5", "preferredMinutes": 12})
        profile.raise_for_status()
        profile_id = profile.json()["data"]["childProfileId"]
        private_nickname = "合成私有昵称"
        updated = client.patch(f"/api/v1/child-profiles/{profile_id}", headers=headers,
                               params={"note": "synthetic-private-query"}, json={"nickname": private_nickname})
        updated.raise_for_status()
        routine_id = updated.headers["X-Request-ID"]
        with closing(connect()) as db, db:
            version = add_private(db, owner, "synthetic-private-story")
            db.execute("""UPDATE story_versions SET status='APPROVED_PRIVATE', reviewed_by_id=?, reviewed_at=1,
                          approved_page_media_json='{}' WHERE id=?""", (owner, version))
        created = client.post("/api/v1/reading-sessions", headers=headers, json={
            "childProfileId": profile_id, "storyVersionId": version,
            "mode": "PARENT_CHILD", "clientRequestId": "synthetic-reading-key",
        })
        created.raise_for_status()
        linked_id = created.headers["X-Request-ID"]
        assert linked_id != routine_id
        with closing(connect()) as db:
            assert db.execute("""SELECT 1 FROM request_executions WHERE owner_account_id=?
                              AND json_extract(response_body,'$.requestId')=?""", (owner, linked_id)).fetchone()
            assert db.execute("SELECT 1 FROM operational_events WHERE request_id=? AND service='HTTP'", (linked_id,)).fetchone()
        deleted = client.post(URL, json=CONFIRM, headers=headers)
        assert deleted.status_code == 204
        with closing(connect()) as db:
            assert not db.execute("SELECT 1 FROM operational_events WHERE request_id=?", (linked_id,)).fetchone()
            assert not db.execute("SELECT 1 FROM request_executions WHERE owner_account_id=?", (owner,)).fetchone()
            for trace_id, route, status in ((routine_id, "/api/v1/child-profiles/{profile_id}", 200),
                                             (deleted.headers["X-Request-ID"], URL, 204)):
                assert re.fullmatch("[a-f0-9]{32}", trace_id)
                rows = db.execute("SELECT * FROM operational_events WHERE request_id=?", (trace_id,)).fetchall()
                assert len(rows) == 1
                row = dict(rows[0])
                assert set(row) == {"id", "request_id", "occurred_at", "service", "outcome", "reason", "duration_ms",
                                    "prompt_tokens", "completion_tokens", "http_status", "route", "model"}
                assert (row["service"], row["outcome"], row["http_status"], row["route"]) == ("HTTP", "OK", status, route)
                assert all(row[field] is None for field in ("reason", "model", "prompt_tokens", "completion_tokens"))
                assert all(type(row[field]) is int for field in ("id", "occurred_at", "duration_ms"))
                serialized = json.dumps(row, ensure_ascii=False)
                assert all(value not in serialized for value in
                           (private_nickname, CREDS["account"], CREDS["password"], "synthetic-private-query"))


def test_pruned_markers_block_older_snapshot_and_missing_journal(stores, tmp_path, monkeypatch):
    import time

    live, journal = stores
    before = tmp_path / "before.sqlite"
    with TestClient(app, base_url="https://testserver") as client:
        _, headers = login(client, CREDS)
        snapshot(live, before)
        assert client.post(URL, json=CONFIRM, headers=headers).status_code == 204
    now = int(time.time())
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        assert gd.expire_journal(db, now + 44 * gd.DAY) == (0, 0)
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        assert gd.expire_journal(db, now + 46 * gd.DAY) == (1, 0)
    monkeypatch.setenv("ZHIYA_DB_PATH", str(before))
    with pytest.raises(sqlite3.OperationalError, match="complete replay"):
        gd.before_serving()
    monkeypatch.setenv("ZHIYA_DELETION_LEDGER", str(journal.parent / "missing.sqlite"))
    with pytest.raises(sqlite3.OperationalError, match="unavailable"):
        gd.before_serving()
    assert not (journal.parent / "missing.sqlite").exists()


def test_bad_journal_and_foreign_review_preserve_data(stores, monkeypatch):
    _, journal = stores
    with TestClient(app, base_url="https://testserver") as client:
        owner, headers = login(client, CREDS)
        with closing(connect()) as db, db:
            db.execute("INSERT INTO storybooks VALUES(41,NULL,'LIBRARY',1)")
            db.execute("""INSERT INTO story_versions(storybook_id,version_no,title,topics_json,age_min,age_max,
                    license_note,status,created_at,branching,reviewed_at,reviewed_by_id)
                    VALUES(41,1,'legacy','[]',3,6,'ok','PUBLISHED',1,0,1,?)""", (owner,))
        assert client.post(URL, json=CONFIRM, headers=headers).status_code == 409
        with closing(sqlite3.connect(journal)) as db:
            assert db.execute("SELECT count(*) FROM markers").fetchone() == (0,)
        monkeypatch.setenv("ZHIYA_DELETION_LEDGER_ID", "0" * 32)
        assert client.post(URL, json=CONFIRM, headers=headers).status_code == 503
        with pytest.raises(sqlite3.OperationalError):
            gd.before_serving()
        assert client.get("/api/v1/auth/sessions/current").status_code == 200


@pytest.mark.parametrize("configured", [False, True])
def test_guardian_identity_advertises_ready_erasure_only(stores, monkeypatch, configured):
    if not configured:
        for name in ("ZHIYA_DELETION_LEDGER", "ZHIYA_DELETION_KEY", "ZHIYA_DELETION_LEDGER_ID"):
            monkeypatch.delenv(name)
    with TestClient(app, base_url="https://testserver") as client:
        owner, headers = login(client, CREDS)
        identity = client.get("/api/v1/auth/sessions/current").json()["data"]
        assert identity.get("accountDeletionAvailable", False) is configured
        if not configured:
            assert client.post(URL, json=CONFIRM, headers=headers).status_code == 503
            assert client.get("/api/v1/auth/sessions/current").json()["data"]["accountId"] == owner


@pytest.mark.parametrize("reference", ["session", "version", "event", "generation", "create_receipt"])
def test_foreign_dependencies_on_family_session_preserve_both_families(stores, reference):
    _, journal = stores
    with TestClient(app, base_url="https://testserver") as first, TestClient(app, base_url="https://testserver") as second:
        owner, headers = login(first, CREDS)
        survivor, _ = login(second, dict(CREDS, account="synthetic-other"))
        with closing(connect()) as db, db:
            # Both read a book owned by the surviving family. Only the source session belongs to the first.
            version = add_private(db, survivor, "shared synthetic reference")
            for guardian in (owner, survivor):
                db.execute("""INSERT INTO child_profiles(id,guardian_id,age_band,preferred_minutes,created_at,updated_at)
                              VALUES(?,?,'AGE_4_5',12,1,1)""", (guardian, guardian))
            source = db.execute("""INSERT INTO reading_sessions(profile_id,version_id,mode,status,created_at)
                                VALUES(?,?,'PARENT_CHILD','CREATED',1)""", (owner, version)).lastrowid
            if reference == "session":
                db.execute("""INSERT INTO reading_sessions(profile_id,version_id,mode,status,created_at,source_reading_session_id)
                              VALUES(?,?,'PARENT_CHILD','CREATED',1,?)""", (survivor, version, source))
            elif reference == "version":
                derived = add_private(db, survivor, "derived synthetic reference")
                db.execute("""UPDATE story_versions SET status='PENDING_REVIEW',source_session_id=?,source_version_id=?,
                              source_revision=0,source_page_no=1,resume_page_no=1,source_visited_pages_json='[1]' WHERE id=?""",
                           (source, version, derived))
            else:
                import json
                scope = {"event": "SESSION_EVENT", "generation": "STORY_GENERATION", "create_receipt": "SESSION_CREATE"}[reference]
                db.execute("""INSERT INTO request_executions(owner_account_id,scope_type,scope_id,session_id,
                            source_reading_session_id,client_request_id,request_digest,status,execution_token,started_at,
                            deadline_at,response_body) VALUES(?,?,?,?,?,'legacy','test','RUNNING','lease',1,2,?)""",
                           (survivor, scope, source if reference == "event" else survivor,
                            source if reference == "event" else None, source if reference == "generation" else None,
                            json.dumps({"data": {"readingSessionId": source}}) if reference == "create_receipt" else None))
            def family_rows():
                return [db.execute("SELECT * FROM " + table + " ORDER BY id").fetchall()
                        for table in ("accounts", "child_profiles", "reading_sessions", "story_versions", "request_executions")]
            db.commit()
            before = family_rows()
            assert first.post(URL, json=CONFIRM, headers=headers).status_code == 409
            assert family_rows() == before
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
        with closing(sqlite3.connect(journal)) as db:
            assert db.execute("SELECT count(*) FROM markers").fetchone() == (0,)


def test_child_admin_and_failed_audit_cannot_erase_family(stores):
    import time
    from app.api.v1.auth import csrf_for, token_digest

    _, journal = stores
    with TestClient(app, base_url="https://testserver") as parent, TestClient(app, base_url="https://testserver") as guest:
        owner, headers = login(parent, CREDS)
        profile = parent.post("/api/v1/child-profiles", json={"ageBand": "AGE_4_5", "preferredMinutes": 10}, headers=headers).json()["data"]["childProfileId"]
        now = int(time.time() * 1000)
        child_token, admin_token = secrets.token_urlsafe(), secrets.token_urlsafe()
        with closing(connect()) as db, db:
            guardian_session = db.execute("SELECT id FROM auth_sessions WHERE account_id=?", (owner,)).fetchone()[0]
            db.execute("""INSERT INTO child_grants(profile_id,issued_by_session_id,token_digest,issued_at,expires_at)
                       VALUES(?,?,?,?,?)""", (profile,guardian_session,token_digest(child_token),now-1000,now+600000))
            aid = db.execute("INSERT INTO accounts VALUES(NULL,'synthetic-admin',?,'ADMIN',?)", (password_hash("synthetic-admin-pass"),now)).lastrowid
            db.execute("INSERT INTO auth_sessions(account_id,token_digest,expires_at) VALUES(?,?,?)",
                       (aid,token_digest(admin_token),now+600000))
        for token in (child_token, admin_token):
            assert guest.post(URL, json=CONFIRM, headers={"Cookie": "zhiya_session="+token, "X-CSRF-Token": csrf_for(token)}).status_code == 403
        with closing(sqlite3.connect(journal)) as db, db:
            db.execute("CREATE TRIGGER fail_receipt BEFORE INSERT ON audit BEGIN SELECT raise(ABORT,'test'); END")
        assert parent.post(URL, json=CONFIRM, headers=headers).status_code == 503
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM child_profiles WHERE guardian_id=?", (owner,)).fetchone()[0] == 1
        with closing(sqlite3.connect(journal)) as db, db:
            assert db.execute("SELECT count(*) FROM markers").fetchone() == (0,)
            db.execute("DROP TRIGGER fail_receipt")
        assert parent.post(URL, json=CONFIRM, headers=headers).status_code == 204
        assert guest.get("/api/v1/auth/sessions/current", headers={"Cookie":"zhiya_session="+child_token}).status_code == 401


def test_restore_receipt_age_and_database_digest(stores, tmp_path, monkeypatch):
    import hashlib
    import json
    from datetime import datetime, timedelta, timezone
    from infra.hk.guardian_privacy import prepare_restore

    live, _ = stores
    candidate = tmp_path / "candidate" / "data.sqlite3"
    candidate.parent.mkdir()
    manifest_path, receipt_path = tmp_path / "manifest.json", tmp_path / "receipt.json"
    with TestClient(app, base_url="https://testserver") as client:
        _, headers = login(client, CREDS)
        snapshot(live, candidate)
        assert client.post(URL, json=CONFIRM, headers=headers).status_code == 204
    with candidate.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    clock = datetime.now(timezone.utc)
    captured = (clock-timedelta(days=31)).isoformat()
    manifest = {"format":"zhiya-private-backup-v1", "snapshotId":"f"*32, "capturedAt":captured, "files":{"data.sqlite3":sha}}
    receipt = {"format":"zhiya-backup-receipt-v1", "snapshotId":"f"*32, "capturedAt":captured, "status":"VERIFIED", "sqliteIntegrity":"OK", "foreignKeyViolations":0}
    def save():
        manifest_path.write_text(json.dumps(manifest), "utf8")
        receipt_path.write_text(json.dumps(receipt), "utf8")
    save()
    with pytest.raises(ValueError, match="window"):
        prepare_restore(candidate, manifest_path, receipt_path)
    manifest["capturedAt"] = receipt["capturedAt"] = clock.isoformat()
    manifest["files"]["data.sqlite3"] = "0"*64
    save()
    with pytest.raises(ValueError, match="differs"):
        prepare_restore(candidate, manifest_path, receipt_path)
    manifest["files"]["data.sqlite3"] = sha
    save()
    monkeypatch.setenv("ZHIYA_DB_PATH", str(candidate))
    assert prepare_restore(candidate, manifest_path, receipt_path)["removedFamilies"] == 1
    with closing(connect()) as db:
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 0


@pytest.mark.parametrize("journal_available", [True, False])
def test_lifespan_replays_before_any_background_reader(stores, monkeypatch, journal_available):
    import asyncio
    from app import main

    order = []
    scheduled = []
    schedule = asyncio.create_task
    expected_startup = ["privacy", "reports"]
    if hasattr(main, "operations"):
        expected_startup.append("operations")
        monkeypatch.setattr(main.operations, "maintain", lambda **kwargs: order.append("operations"))
    def gate():
        order.append("privacy")
        if not journal_available:
            raise sqlite3.OperationalError("journal unavailable")
    def observe(coro, *args, **kwargs):
        frame = getattr(coro, "cr_frame", None)
        if frame and frame.f_globals.get("__name__") in ("app.main", "app.services.workshop_jobs"):
            scheduled.append(coro.cr_code.co_name)
            assert order == expected_startup
        return schedule(coro, *args, **kwargs)
    monkeypatch.setattr(gd, "before_serving", gate)
    monkeypatch.setattr(main, "recover_pending_reports", lambda: order.append("reports"))
    monkeypatch.setattr(asyncio, "create_task", observe)
    if not journal_available:
        with pytest.raises(sqlite3.OperationalError, match="journal unavailable"):
            with TestClient(main.create_app()):
                pytest.fail("service opened with unavailable deletion journal")
        assert order == ["privacy"] and not scheduled
        return
    with TestClient(main.create_app()):
        assert {"expire_usage", "expire_audio"} <= set(scheduled)
        if hasattr(main, "workshop_jobs"):
            assert "worker" in scheduled
