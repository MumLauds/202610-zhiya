"""Administrator authoring, publication and knowledge versioning on an isolated database."""
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.v1.auth import _login_attempts
from app.config import Settings
from app.db import yaya_agent as ledger
from app.main import app
from app.services.story_media import SEED_COVER_SOURCE_REF

ADMIN = "/api/v1/admin"
BOOK = {"title": "湖边的纸船", "ageBand": "AGE_4_5", "topics": ["观察"], "licenseNote": "课程内已授权插图",
        "pages": [{"pageNumber": 1, "text": "湖面有一只绿色纸船。", "imageRef": "page.png"}]}
KNOWLEDGE = {"itemKey": "boat-watch", "title": "观察船", "content": "看看湖边的小船。", "ageBand": None,
             "topicTags": ["观察"], "taskTypes": ["GUIDANCE"], "sourceTitle": "课程资料",
             "sourceReference": "教学手册", "locator": "第2页", "status": "APPROVED"}


@pytest.fixture
def editorial(tmp_path, monkeypatch):
    path = tmp_path / "test.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    media = tmp_path / "images"
    media.mkdir()
    Image.new("RGB", (4, 4), "green").save(media / "page.png")
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(media))
    schema = Path(__file__).resolve().parents[2] / "database" / "schema.sql"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(schema.read_text(encoding="utf-8"))
    _login_attempts.clear()
    with TestClient(app, base_url="https://testserver") as admin, TestClient(app, base_url="https://testserver") as parent:
        for client, account in ((admin, "test-editor"), (parent, "test-parent")):
            payload = {"account": account, "password": "test-password-456"}
            assert client.post("/api/v1/auth/registrations", json=payload).status_code == 201
            assert client.post("/api/v1/auth/sessions", json=payload).status_code == 201
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE accounts SET role='ADMIN' WHERE account='test-editor'")
        yield admin, parent, path, media
    _login_attempts.clear()


def auth(client, key=None):
    result = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    if key:
        result["Idempotency-Key"] = key
    return result


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/storybooks", BOOK), ("PATCH", "/story-versions/1", {"status": "PUBLISHED"}),
    ("GET", "/original-editions", None),
    ("PUT", "/original-editions/1/review", {"qualityGrade": "C", "workStage": "ASSESSMENT", "reviewNotes": "需要重绘"}),
    ("GET", "/knowledge-items", None), ("POST", "/knowledge-items", KNOWLEDGE),
    ("PATCH", "/knowledge-items/1", {"status": "RETIRED"}),
])
def test_editor_permissions(editorial, method, path, body):
    admin, parent, _, _ = editorial
    with TestClient(app, base_url="https://testserver") as anonymous:
        assert anonymous.request(method, ADMIN + path, json=body).status_code == 401
    assert parent.request(method, ADMIN + path, json=body, headers=auth(parent)).status_code == 403
    if body:
        assert admin.request(method, ADMIN + path, json=body).status_code == 403


def test_admin_get_responses_are_not_cacheable(editorial):
    admin, parent, _, _ = editorial
    profile = parent.post("/api/v1/child-profiles", headers=auth(parent), json={
        "ageBand": "AGE_4_5", "preferredMinutes": 15,
    })
    assert profile.status_code == 201
    profile_id = profile.json()["data"]["childProfileId"]
    book = admin.post(ADMIN + "/storybooks", headers=auth(admin), json=BOOK)
    assert book.status_code == 201
    version_id = book.json()["data"]["storyVersionId"]

    paths = ["/overview", "/users", "/child-profiles", "/consents", f"/consents/{profile_id}",
             "/agents", "/agents/usage", "/system/health", "/audit-events", "/knowledge-items",
             "/story-versions", f"/story-versions/{version_id}"]
    for path in paths:
        response = admin.get(ADMIN + path)
        assert response.status_code == 200, path
        assert response.headers.get("Cache-Control") == "no-store", path
        assert set(response.json()) == {"data", "requestId"}, path
        assert response.json()["requestId"] == response.headers["X-Request-ID"], path


def test_console_reads_only_allowed_metadata_and_audits_committed_operations(editorial):
    admin, parent, path, _ = editorial
    profile_id = parent.post("/api/v1/child-profiles", headers=auth(parent), json={
        "ageBand": "AGE_4_5", "preferredMinutes": 15, "nickname": "synthetic-private-nickname",
        "interests": ["synthetic-private-interest"],
    }).json()["data"]["childProfileId"]
    with closing(sqlite3.connect(path)) as db, db:
        guardian_id, = db.execute("SELECT id FROM accounts WHERE role='GUARDIAN'").fetchone()
        book = db.execute("INSERT INTO storybooks(source_type,owner_guardian_id,created_at) VALUES('ORIGINAL',?,1)",
                          (guardian_id,)).lastrowid
        private = db.execute("""INSERT INTO story_versions
            (storybook_id,version_no,title,topics_json,age_min,age_max,license_note,status,created_at,branching)
            VALUES(?,1,'synthetic-private-story','[]',4,5,'家庭私有','PENDING_REVIEW',1,0)""", (book,)).lastrowid
        ledger.install_input_consents(db)
        db.execute("INSERT INTO yaya_agent_input_consents VALUES(?,?,?,?,'synthetic-secret-generation')",
                   (profile_id, int(time.time()*1000)+60000, 1, ledger.YAYA_CONSENT_NOTICE_VERSION))
    assert admin.get(f"{ADMIN}/story-versions/{private}").status_code == 404
    overview = admin.get(ADMIN + "/overview", params={"days": 30}).json()["data"]
    assert overview["counts"] == {"guardians": 1, "profiles": 1, "libraryBooks": 0, "originalBooks": 1,
                                  "pendingReview": 0, "readingSessions": 0}
    assert len(overview["readingTrend"]) == 30
    users = admin.get(ADMIN + "/users", params={"query": guardian_id}).json()["data"]["items"]
    assert users[0]["accountLabel"] == "t***" and users[0]["profiles"] == 1
    profiles = admin.get(ADMIN + "/child-profiles", params={"guardianId": guardian_id}).json()["data"]["items"]
    assert profiles[0]["interestCount"] == 1
    assert "nickname" not in profiles[0] and "interests" not in profiles[0]
    consent = admin.get(f"{ADMIN}/consents/{profile_id}")
    assert consent.json()["data"]["status"] == "ACTIVE"
    assert "synthetic-secret-generation" not in consent.text
    created = admin.post(ADMIN + "/storybooks", headers=auth(admin, "audited"), json=BOOK)
    assert created.status_code == 201
    vid = created.json()["data"]["storyVersionId"]
    assert admin.post(ADMIN + "/storybooks", headers=auth(admin, "audited"), json=BOOK).status_code == 200
    assert admin.patch(f"{ADMIN}/story-versions/{vid}", headers=auth(admin), json={"status": "WITHDRAWN"}).status_code == 409
    filtered = admin.get(ADMIN + "/story-versions", params={"query": "纸船", "topic": "观察", "versionNumber": 1})
    assert [item["storyVersionId"] for item in filtered.json()["data"]["items"]] == [vid]
    events = admin.get(ADMIN + "/audit-events").json()["data"]["items"]
    assert [event["action"] for event in events] == ["CREATE_DRAFT", "VERIFY"]
    assert {event["requestId"] for event in events} == {created.json()["requestId"], consent.json()["requestId"]}
    assert all(event["outcome"] == "SUCCESS" for event in events)
    matches = admin.get(ADMIN + "/audit-events", params={"requestId": created.json()["requestId"]})
    assert matches.json()["data"]["items"] == [events[0]]


def test_library_index_survives_missing_media_but_detail_remains_strict(editorial, monkeypatch):
    admin, _, _, media = editorial
    version = admin.post(ADMIN + "/storybooks", json=BOOK, headers=auth(admin)).json()["data"]["storyVersionId"]
    detail = f"{ADMIN}/story-versions/{version}"
    assert admin.patch(detail, json={"status": "PUBLISHED"}, headers=auth(admin)).status_code == 200
    draft = admin.post(ADMIN + "/storybooks", json=BOOK, headers=auth(admin)).json()["data"]["storyVersionId"]
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(media.parent / "missing"))
    response = admin.get(ADMIN + "/story-versions")
    assert response.status_code == 200
    items = {item["storyVersionId"]: item for item in response.json()["data"]["items"]}
    assert items[version]["coverRef"] is None and items[version]["title"] == BOOK["title"]
    assert items[version]["coverUnavailable"] is True
    assert items[draft]["status"] == "DRAFT"
    assert admin.get(detail).status_code == 503


def test_usage_counts_reservations_without_provider_usage(editorial):
    admin, _, path, _ = editorial
    ledger.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany("""INSERT INTO yaya_agent_calls
            (call_id,day,guardian_tag,session_tag,ceiling_micros,lease_until,settled_micros,priced)
            VALUES(?,'2026-01-01','g','s',100,0,?,?)""",
                       [("settled", 20, 1), ("missing-usage", None, 1), ("free", 0, 1), ("unpriced", None, 0)])
    row, = admin.get(ADMIN + "/agents/usage").json()["data"]["items"]
    assert (row["reservations"], row["priced"], row["estimatedCostMicros"]) == (4, 3, 120)


def test_workshop_panel_reports_both_text_generation_modes(editorial, monkeypatch):
    admin, _, _, _ = editorial
    settings = Settings(model_max_tokens=384, model_workshop_illustration_max_tokens=1280, model_timeout_seconds=7)
    monkeypatch.setattr(app.state, "model_settings", settings)
    rows = admin.get(ADMIN + "/agents").json()["data"]["services"]
    limits = {row["name"]: (row["maxTokens"], row["timeoutSeconds"])
              for row in rows if row["name"].startswith("原创绘本文本")}
    assert limits == {"原创绘本文本（纯文本）": (384, 60), "原创绘本文本（含插画）": (1280, 60)}


def test_console_roles_include_real_child_mode(editorial):
    admin, parent, _, _ = editorial
    paths = ["/overview", "/users", "/child-profiles", "/consents", "/consents/1",
             "/agents", "/agents/usage", "/system/health", "/audit-events", "/story-versions/1"]
    with TestClient(app, base_url="https://testserver") as anonymous:
        for path in paths:
            assert anonymous.get(ADMIN + path).status_code == 401
            assert parent.get(ADMIN + path).status_code == 403
    vid = admin.post(ADMIN + "/storybooks", headers=auth(admin), json=BOOK).json()["data"]["storyVersionId"]
    assert admin.patch(f"{ADMIN}/story-versions/{vid}", headers=auth(admin), json={"status": "PUBLISHED"}).status_code == 200
    pid = parent.post("/api/v1/child-profiles", headers=auth(parent), json={
        "ageBand": "AGE_4_5", "preferredMinutes": 10,
    }).json()["data"]["childProfileId"]
    sid = parent.post("/api/v1/reading-sessions", headers=auth(parent), json={
        "childProfileId": pid, "storyVersionId": vid, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert parent.put(f"/api/v1/reading-sessions/{sid}/mode-settings", headers=auth(parent), json={
        "mode": "CHILD_SOLO", "allowedStoryVersionIds": [vid], "timeLimitSeconds": 600,
    }).status_code == 200
    for path in paths:
        assert parent.get(ADMIN + path).status_code == 403


def test_library_publish_replace_withdraw_and_replay(editorial):
    admin, parent, path, _ = editorial
    def create(book, key):
        return admin.post(ADMIN + "/storybooks", json=book, headers=auth(admin, key))
    def status(vid, value):
        return admin.patch(f"{ADMIN}/story-versions/{vid}", json={"status": value}, headers=auth(admin))
    reply = create(BOOK, "book")
    assert reply.status_code == 201, reply.text
    draft = reply.json()["data"]
    vid, bid = draft["storyVersionId"], draft["storybookId"]
    assert draft["status"] == "DRAFT" and not parent.get("/api/v1/storybooks").json()["data"]["items"]
    assert create(BOOK, "book").json()["data"] == draft
    assert create({**BOOK, "title": "不同请求"}, "book").status_code == 409
    assert status(vid, "PUBLISHED").status_code == 200
    published = parent.get(f"/api/v1/story-versions/{vid}").json()["data"]
    image = published["pages"][0]["imageRef"]
    assert image and parent.get(f"/api/v1/media/{image}").status_code == 200
    profile = parent.post("/api/v1/child-profiles", headers=auth(parent),
                          json={"ageBand": "AGE_4_5", "preferredMinutes": 10}).json()["data"]
    session = parent.post("/api/v1/reading-sessions", headers=auth(parent), json={
        "childProfileId": profile["childProfileId"], "storyVersionId": vid, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    session_url = f"/api/v1/reading-sessions/{session}"
    with closing(sqlite3.connect(path)) as db:
        editor_id, = db.execute("SELECT id FROM accounts WHERE role='ADMIN'").fetchone()
        assert db.execute("SELECT reviewed_by_id, reviewed_at IS NOT NULL FROM story_versions WHERE id=?", (vid,)).fetchone() == (editor_id, 1)
    version = create({**BOOK, "storybookId": bid, "title": "纸船新版"}, "new-edition").json()["data"]
    assert version["versionNumber"] == 2
    assert status(version["storyVersionId"], "PUBLISHED").status_code == 200
    listed = parent.get("/api/v1/storybooks").json()["data"]["items"]
    assert [item["storyVersionId"] for item in listed] == [version["storyVersionId"]]
    assert parent.get(session_url).status_code == 200
    assert parent.get(f"/api/v1/media/{image}").status_code == 200
    assert status(vid, "WITHDRAWN").status_code == 200
    assert parent.get(session_url).status_code == 404
    assert parent.get(f"/api/v1/media/{image}").status_code == 404
    assert status(vid, "PUBLISHED").status_code == 409


def test_missing_image_can_be_repaired_without_publishing_partial_data(editorial):
    admin, _, path, media = editorial
    (media / "page.png").rename(media / "later.png")
    draft = admin.post(ADMIN + "/storybooks", json=BOOK, headers=auth(admin)).json()["data"]
    url = f"{ADMIN}/story-versions/{draft['storyVersionId']}"
    assert admin.get("/api/v1/media/" + draft["pages"][0]["imageRef"]).status_code == 404
    for expected in (422, 200):
        result = admin.patch(url, json={"status": "PUBLISHED"}, headers=auth(admin, "release"))
        assert result.status_code == expected, result.text
        if expected == 422:
            with closing(sqlite3.connect(path)) as db:
                assert db.execute("SELECT status,reviewed_at,approved_page_media_json FROM story_versions").fetchone() == ("DRAFT", None, None)
            (media / "later.png").rename(media / "page.png")


def test_admin_previews_the_same_page_bytes_that_are_published(editorial):
    admin, parent, _, media = editorial
    pages = admin.post(ADMIN + "/storybooks", json=BOOK, headers=auth(admin)).json()["data"]["pages"]
    listed = admin.get(ADMIN + "/story-versions").json()["data"]["items"][0]
    assert listed["pages"][0]["imageRef"] == pages[0]["imageRef"]
    url = "/api/v1/media/" + pages[0]["imageRef"]
    original = (media / "page.png").read_bytes()
    assert parent.get(url).status_code == 404
    preview = admin.get(url)
    assert preview.status_code == 200 and preview.content == original
    assert "no-store" in preview.headers["Cache-Control"]
    assert parent.get(url).status_code == 404
    Image.new("RGB", (4, 4), "blue").save(media / "page.png")
    release = admin.patch(f"{ADMIN}/story-versions/{listed['storyVersionId']}",
                          json={"status": "PUBLISHED"}, headers=auth(admin))
    assert release.status_code == 200
    assert parent.get(url).content == original


def test_knowledge_revisions_retirement_and_concurrent_replay(editorial):
    admin, _, path, _ = editorial
    url = ADMIN + "/knowledge-items"
    assert admin.post(url, json={k: v for k, v in KNOWLEDGE.items() if k != "ageBand"}, headers=auth(admin)).status_code == 422
    first = admin.post(url, json={**KNOWLEDGE, "ageBand": "AGE_4_5"}, headers=auth(admin)).json()["data"]
    id1 = first["knowledgeItemId"]
    assert admin.post(url, json=KNOWLEDGE, headers=auth(admin)).status_code == 409
    def patch(source, payload, key=None):
        return admin.patch(f"{url}/{source}", json=payload, headers=auth(admin, key))
    draft = patch(id1, {"content": "看看湖边的蓝色纸船。"}).json()["data"]
    assert draft["versionNumber"] == 2 and draft["ageBand"] == "AGE_4_5"
    assert draft["status"] == "DRAFT" and not draft["current"] and draft["reviewedAt"] is None
    assert admin.get(url, params={"status": "APPROVED", "query": "观察"}).json()["data"]["items"] == [first]
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: patch(draft["knowledgeItemId"], {"status": "APPROVED", "ageBand": None}, "approve"), range(2)))
    assert all(r.status_code == 200 for r in replies)
    assert replies[0].json()["data"] == replies[1].json()["data"]
    approved = replies[0].json()["data"]
    assert approved["versionNumber"] == 3 and approved["ageBand"] is None
    history = admin.get(url, params={"itemKey": first["itemKey"]}).json()["data"]["items"]
    assert [(item["versionNumber"], item["status"], item["current"]) for item in history] == [
        (3, "APPROVED", True), (2, "DRAFT", False), (1, "RETIRED", False),
    ]
    assert [item["content"] for item in history] == [draft["content"], draft["content"], first["content"]]
    assert patch(id1, {"status": "RETIRED"}).status_code == 409
    assert patch(approved["knowledgeItemId"], {"status": "RETIRED", "content": "不可混入"}).status_code == 422
    retired = patch(approved["knowledgeItemId"], {"status": "RETIRED"}).json()["data"]
    assert retired["versionNumber"] == 4
    assert admin.get(url, params={"status": "APPROVED"}).json()["data"]["items"] == []
    assert [r["versionNumber"] for r in admin.get(url, params={"page": 2, "pageSize": 2}).json()["data"]["items"]] == [2, 1]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT content,status,reviewed_at IS NOT NULL FROM knowledge_items WHERE id=?", (id1,)).fetchone() == (
            KNOWLEDGE["content"], "RETIRED", 1)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_seed_cover_and_reviewed_page_keep_their_published_bytes(editorial, monkeypatch):
    admin, parent, path, media = editorial
    draft = admin.post(ADMIN + "/storybooks", json=BOOK, headers=auth(admin)).json()["data"]
    vid, bid = draft["storyVersionId"], draft["storybookId"]
    original = (media / "page.png").read_bytes()
    mapping = media.parent / "covers.json"
    mapping.write_text(json.dumps([{"storybook_id": bid, "story_version_id": vid, "cover_path": "page.png"}]))
    monkeypatch.setenv("ZHIYA_COVER_MAPPING_PATH", str(mapping))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET source_ref=? WHERE id=?", (SEED_COVER_SOURCE_REF, vid))
    assert admin.patch(f"{ADMIN}/story-versions/{vid}", json={"status": "PUBLISHED"}, headers=auth(admin)).status_code == 200
    (media / "page.png").unlink()
    data = parent.get(f"/api/v1/story-versions/{vid}").json()["data"]
    for ref in (data["coverRef"], data["pages"][0]["imageRef"]):
        assert ref and parent.get(f"/api/v1/media/{ref}").content == original


def test_rejects_unusable_paths_and_excludes_family_owned_versions(editorial):
    admin, parent, path, _ = editorial
    pages = [{"pageNumber": 1, "text": "纸船", "imageRef": "page.png", "defaultNextPageNumber": 2},
             {"pageNumber": 2, "text": "湖边", "imageRef": "page.png"}]
    assert admin.post(ADMIN + "/storybooks", json={**BOOK, "pages": pages, "branches": [
        {"fromPageNumber": 2, "nextPageNumber": 1, "choiceLabel": "回起点"}]}, headers=auth(admin)).status_code == 422
    with closing(sqlite3.connect(path)) as db, db:
        owner, = db.execute("SELECT id FROM accounts WHERE role='GUARDIAN'").fetchone()
        book = db.execute("INSERT INTO storybooks(owner_guardian_id,source_type,created_at) VALUES(?,'ORIGINAL',1)", (owner,)).lastrowid
        private = db.execute("""INSERT INTO story_versions(storybook_id,version_no,title,topics_json,age_min,age_max,
            license_note,status,created_at,branching) VALUES(?,1,'家庭私稿','[]',3,4,'自用','PENDING_REVIEW',1,0)""", (book,)).lastrowid
        db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES(?,1,'小船','page.png')", (private,))
    assert admin.post(ADMIN + "/storybooks", json={**BOOK, "storybookId": book}, headers=auth(admin)).status_code == 404
    assert admin.patch(f"{ADMIN}/story-versions/{private}", json={"status": "PUBLISHED"}, headers=auth(admin)).status_code == 404
    private_image = f"/api/v1/media/asset-{private}-page-1"
    assert parent.get(private_image).status_code == 200
    assert admin.get(private_image).status_code == 404


def test_old_database_gains_receipts_and_audit_without_losing_existing_knowledge(editorial):
    admin, _, path, _ = editorial
    existing = admin.post(ADMIN + "/knowledge-items", json=KNOWLEDGE, headers=auth(admin)).json()["data"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE admin_write_receipts")
        db.execute("DROP TABLE admin_audit_events")
    with TestClient(app, base_url="https://testserver"):
        reply = admin.patch(f"{ADMIN}/knowledge-items/{existing['knowledgeItemId']}",
                            json={"status": "DRAFT"}, headers=auth(admin, "after-upgrade"))
        assert reply.status_code == 200 and reply.json()["data"]["versionNumber"] == 2
        events = admin.get(ADMIN + "/audit-events").json()["data"]["items"]
        assert len(events) == 1 and events[0]["requestId"] == reply.json()["requestId"]
        with closing(sqlite3.connect(path)) as db:
            indexed = db.execute("PRAGMA index_info(idx_admin_audit_request)").fetchall()
            assert [column[2] for column in indexed] == ["request_id"]


def test_team_edition_review_publish_and_rollback(editorial, monkeypatch):
    admin, parent, path, media = editorial
    base = admin.post(ADMIN + "/storybooks", json=BOOK, headers=auth(admin)).json()["data"]
    book, first = base["storybookId"], base["storyVersionId"]
    uri = lambda version: f"{ADMIN}/story-versions/{version}"
    mapping = media.parent / "covers.json"
    mapping.write_text(json.dumps([{"storybook_id": book, "cover_path": "page.png"}]))
    monkeypatch.setenv("ZHIYA_COVER_MAPPING_PATH", str(mapping))
    Image.new("RGB", (5, 4), "orange").save(media / "new.png")
    draft = {**BOOK, "storybookId": book, "upgrade": {"previousVersionId": first, "coverRef": "new.png"}}
    assert admin.post(ADMIN + "/storybooks", json=draft, headers=auth(admin)).status_code == 404
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET source_ref=? WHERE id=?", (SEED_COVER_SOURCE_REF, first))
    assert admin.patch(uri(first), json={"status": "PUBLISHED"}, headers=auth(admin)).status_code == 200
    detail = admin.get(uri(first)).json()["data"]
    assert detail["isTeamOriginal"] and detail["upgradeCoverRef"] == "page.png"
    assert detail["pages"][0]["sourceImageRef"] == "page.png"
    ordinary = {**BOOK, "storybookId": book}
    assert admin.post(ADMIN + "/storybooks", json=ordinary, headers=auth(admin)).status_code == 409
    for ref in ("../page.png", "missing.png", f"asset-{first}-cover"):
        bad = {**draft, "upgrade": {**draft["upgrade"], "coverRef": ref}}
        assert admin.post(ADMIN + "/storybooks", json=bad, headers=auth(admin)).status_code == 422
    response = admin.post(ADMIN + "/storybooks", json=draft, headers=auth(admin, "draft-two"))
    assert response.status_code == 201, response.text
    second = response.json()["data"]["storyVersionId"]
    draft_cover = admin.get(f"/api/v1/media/asset-{second}-cover", headers={"If-None-Match": "*"})
    assert draft_cover.status_code == 200 and draft_cover.content == (media / "new.png").read_bytes()
    assert "no-store" in draft_cover.headers["Cache-Control"] and "etag" not in draft_cover.headers
    assert admin.post(ADMIN + "/storybooks", json=draft, headers=auth(admin, "draft-two")).json()["data"]["storyVersionId"] == second
    review = f"{ADMIN}/original-editions/{second}/review"
    body = {"qualityGrade": "A", "workStage": "REVIEW", "reviewNotes": "核对正文、分镜与封面"}
    assert parent.get(ADMIN + "/original-editions").status_code == 403
    assert parent.put(review, json=body, headers=auth(parent)).status_code == 403
    assert admin.put(review, json=body).status_code == 403
    publish = {"status": "PUBLISHED", "expectedCurrentVersionId": first, "reviewedPageNumbers": [1]}
    assert admin.patch(uri(second), json=publish, headers=auth(admin)).status_code == 409
    for grade, stage in (("B", "REVIEW"), ("C", "REVIEW"), ("A", "ASSESSMENT"), ("A", "SCRIPT"), ("A", "ART")):
        assert admin.put(review, json={**body, "qualityGrade": grade, "workStage": stage}, headers=auth(admin)).status_code == 200
        assert admin.patch(uri(second), json=publish, headers=auth(admin)).status_code == 409
    assert admin.put(review, json=body, headers=auth(admin)).status_code == 200
    for pages in (None, [], [2], [1, 1]):
        incomplete = {**publish, "reviewedPageNumbers": pages}
        assert admin.patch(uri(second), json=incomplete, headers=auth(admin)).status_code in (409, 422)
    sibling = admin.post(ADMIN + "/storybooks", json=draft, headers=auth(admin)).json()["data"]["storyVersionId"]
    assert admin.put(f"{ADMIN}/original-editions/{sibling}/review", json=body, headers=auth(admin)).status_code == 200
    # A draft created by the earlier generic route still belongs to this team book.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET source_ref=NULL WHERE id=?", (sibling,))
        db.execute("DELETE FROM library_edition_reviews WHERE version_id=?", (sibling,))
    assert admin.patch(uri(sibling), json=publish, headers=auth(admin)).status_code == 409
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET source_ref=? WHERE id=?", (SEED_COVER_SOURCE_REF, sibling))
        db.execute("""INSERT INTO library_edition_reviews
            (version_id,previous_version_id,cover_ref,quality_grade,work_stage,review_notes)
            VALUES(?,?,?,'A','REVIEW','旧草稿复核')""", (sibling, first, "new.png"))
    assert admin.get(uri(second)).json()["data"]["editionReview"] == {**body, "previousVersionId": first}
    assert admin.patch(uri(second), json=publish, headers=auth(admin)).status_code == 200
    assert admin.patch(uri(sibling), json={**publish, "expectedCurrentVersionId": second}, headers=auth(admin)).status_code == 409
    assert admin.patch(uri(first), json=publish, headers=auth(admin)).status_code == 409
    history = admin.get(ADMIN + "/original-editions", params={"storybookId": book}).json()["data"]["items"]
    assert [(v["status"], v["previousVersionId"]) for v in history] == [("DRAFT", first), ("PUBLISHED", first), ("RETIRED", None)]
    assert admin.get(f"/api/v1/media/asset-{second}-cover").content == (media / "new.png").read_bytes()
    assert admin.patch(uri(first), json={"status": "PUBLISHED"}, headers=auth(admin)).status_code == 409
    assert admin.patch(uri(first), json={**publish, "expectedCurrentVersionId": second}, headers=auth(admin)).status_code == 200
    current = admin.get(ADMIN + "/original-editions").json()["data"]["items"]
    assert [v["storyVersionId"] for v in current] == [first]
    rollback = {"status": "PUBLISHED", "expectedCurrentVersionId": first}
    for grade, stage in (("B", "REVIEW"), ("A", "ART")):
        assert admin.put(review, json={**body, "qualityGrade": grade, "workStage": stage}, headers=auth(admin)).is_success
        assert admin.patch(uri(second), json=rollback, headers=auth(admin)).status_code == 409
        assert admin.get(ADMIN + "/original-editions").json()["data"]["items"][0]["storyVersionId"] == first
    assert admin.put(review, json=body, headers=auth(admin)).is_success
    assert admin.patch(uri(second), json=rollback, headers=auth(admin)).is_success
    assert admin.patch(uri(first), json={**rollback, "expectedCurrentVersionId": second}, headers=auth(admin)).is_success
    assert parent.get(f"/api/v1/media/asset-{first}-cover").content == (media / "page.png").read_bytes()


def test_recover_withdrawn_original_without_a_current_version(editorial, monkeypatch):
    admin, parent, path, media = editorial
    def create(payload):
        return admin.post(ADMIN + "/storybooks", json=payload, headers=auth(admin))

    def status(version, state="PUBLISHED", **fields):
        return admin.patch(f"{ADMIN}/story-versions/{version}", json={"status": state, **fields}, headers=auth(admin))

    def grade(version):
        response = admin.put(f"{ADMIN}/original-editions/{version}/review", headers=auth(admin),
                             json={"qualityGrade": "A", "workStage": "REVIEW", "reviewNotes": "重新核对正文和图像"})
        assert response.status_code == 200

    first = create(BOOK).json()["data"]
    book, v1 = first["storybookId"], first["storyVersionId"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET source_ref=? WHERE id=?", (SEED_COVER_SOURCE_REF, v1))
    mapping = media.parent / "covers.json"
    mapping.write_text(json.dumps([{"storybook_id": book, "cover_path": "page.png"}]))
    monkeypatch.setenv("ZHIYA_COVER_MAPPING_PATH", str(mapping))
    assert status(v1).status_code == 200
    draft = {**BOOK, "storybookId": book, "upgrade": {"previousVersionId": v1, "coverRef": "page.png"}}
    stale = create(draft).json()["data"]["storyVersionId"]
    grade(stale)
    assert status(v1, "WITHDRAWN").is_success
    assert status(stale, expectedCurrentVersionId=None, reviewedPageNumbers=[1]).status_code == 409
    assert create(draft).status_code == 409
    draft["upgrade"]["expectedCurrentVersionId"] = None
    recovery = create(draft)
    assert recovery.status_code == 201, recovery.text
    replacement = recovery.json()["data"]["storyVersionId"]
    assert admin.get(f"{ADMIN}/story-versions/{replacement}").json()["data"]["isRecoveryDraft"]
    grade(replacement)
    assert status(replacement, reviewedPageNumbers=[1]).status_code == 409
    assert status(replacement, expectedCurrentVersionId=None).status_code == 422
    assert status(replacement, expectedCurrentVersionId=None, reviewedPageNumbers=[1]).is_success
    assert status(v1, expectedCurrentVersionId=replacement).status_code == 409
    assert parent.get(f"/api/v1/story-versions/{v1}").status_code == 404
    assert create(draft).status_code == 409
    assert status(v1, expectedCurrentVersionId=None).status_code == 409
    followup = create({**draft, "upgrade": {"previousVersionId": replacement, "coverRef": "page.png"}})
    current = followup.json()["data"]["storyVersionId"]
    grade(current)
    assert status(current, expectedCurrentVersionId=replacement, reviewedPageNumbers=[1]).is_success
    assert status(current, "WITHDRAWN").is_success
    assert status(replacement).status_code == 409
    assert status(replacement, expectedCurrentVersionId=None).is_success


def test_legacy_published_edition_can_be_reviewed_and_restored(editorial):
    admin, parent, path, media = editorial
    def draft(book=None):
        payload = {**BOOK, "storybookId": book}
        return admin.post(ADMIN + "/storybooks", json=payload, headers=auth(admin)).json()["data"]

    def publish(version, **fields):
        return admin.patch(f"{ADMIN}/story-versions/{version}", headers=auth(admin),
                           json={"status": "PUBLISHED", **fields})

    first = draft()
    book = first["storybookId"]
    ids = [first["storyVersionId"]]
    for number in (1, 2, 3):
        if number > 1:
            ids.append(draft(book)["storyVersionId"])
        assert publish(ids[-1]).is_success
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET source_ref=? WHERE id=?", (SEED_COVER_SOURCE_REF, ids[0]))
    _, archived, current = ids
    detail = admin.get(f"{ADMIN}/story-versions/{archived}").json()["data"]
    assert detail["isLegacyPublishedEdition"]
    cover_url = "/api/v1/media/" + detail["coverRef"]
    page_url = "/api/v1/media/" + detail["pages"][0]["imageRef"]
    original = (media / "page.png").read_bytes()
    assert admin.get(cover_url).content == admin.get(page_url).content == original
    assert parent.get(cover_url).status_code == 404
    assert publish(archived, expectedCurrentVersionId=current).status_code == 409
    assert admin.put(f"{ADMIN}/original-editions/{archived}/review", headers=auth(admin),
                     json={"qualityGrade": "A", "workStage": "REVIEW", "reviewNotes": "已复核历史归档"}).is_success
    assert publish(archived, expectedCurrentVersionId=current).is_success
    data = parent.get(f"/api/v1/story-versions/{archived}").json()["data"]
    assert data["coverRef"] == detail["coverRef"]
    catalog = parent.get("/api/v1/storybooks?view=summary").json()["data"]["items"]
    assert next(item["coverRef"] for item in catalog if item["storyVersionId"] == archived) == data["coverRef"]
    assert parent.get(cover_url).content == parent.get(page_url).content == original
    profile = parent.post("/api/v1/child-profiles", headers=auth(parent), json={
        "ageBand": "AGE_4_5", "preferredMinutes": 10}).json()["data"]["childProfileId"]
    session = parent.post("/api/v1/reading-sessions", headers=auth(parent), json={
        "childProfileId": profile, "storyVersionId": archived, "mode": "PARENT_CHILD"}).json()["data"]["readingSessionId"]
    uri = f"/api/v1/reading-sessions/{session}"
    assert parent.post(uri + "/events", headers=auth(parent), json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "read"}).is_success
    assert parent.post(uri + "/completions", headers=auth(parent), json={
        "reason": "USER_FINISH", "expectedRevision": 1, "clientEventId": "finish"}).is_success
    assert admin.put(f"{ADMIN}/original-editions/{current}/review", headers=auth(admin),
                     json={"qualityGrade": "A", "workStage": "REVIEW", "reviewNotes": "复核第三版"}).is_success
    assert publish(current, expectedCurrentVersionId=archived).is_success
    assert parent.get(cover_url).content == original
    assert parent.get(page_url).status_code == 404
