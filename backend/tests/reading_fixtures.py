"""Shared fixtures and request helpers for reading API tests."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.api.v1.auth import _login_attempts
from app.main import app
from app.schemas.agent import ModelGenerateResult


SCHEMA_SQL = (Path(__file__).resolve().parents[2] / "database" / "schema.sql").read_text(encoding="utf-8")


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "interactions.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA_SQL)
    _login_attempts.clear()
    with TestClient(app, base_url="https://testserver") as first, TestClient(app, base_url="https://testserver") as second:
        for client, account in ((first, "guardian-one"), (second, "guardian-two")):
            creds = {"account": account, "password": "strong-pass-123"}
            assert client.post("/api/v1/auth/registrations", json=creds).status_code == 201
            assert client.post("/api/v1/auth/sessions", json=creds).status_code == 201
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            for bid, owner, src in ((1, None, "LIBRARY"), (2, 1, "ORIGINAL"), (3, 2, "ORIGINAL"), (4, None, "LIBRARY")):
                db.execute("INSERT INTO storybooks VALUES (?, ?, ?, 1)", (bid, owner, src))
            for vid, bid, vno, topics, age_min, age_max, status in (
                (11, 1, 1, '["互助"]', 3, 5, "PUBLISHED"),
                (21, 2, 1, '["动物"]', 3, 4, "APPROVED_PRIVATE"),
                (31, 3, 1, '["动物"]', 3, 4, "APPROVED_PRIVATE"),
                (41, 4, 1, '["动物"]', 3, 4, "RETIRED"),
                (42, 4, 2, '["动物"]', 3, 4, "WITHDRAWN"),
            ):
                db.execute("""INSERT INTO story_versions
                    (id, storybook_id, version_no, title, topics_json, age_min, age_max,
                     license_note, status, reviewed_by_id, reviewed_at, created_at, branching)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'ok', ?, 1, 1, 1, 1)""",
                    (vid, bid, vno, f"story-{vid}", topics, age_min, age_max, status))
                db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref) VALUES (?, 4, '分支第四页', 'none')", (vid,))
                db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (?, 3, '常规第三页', 'none', 4)", (vid,))
                db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (?, 2, '第二页', 'none', 3)", (vid,))
                db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (?, 1, '第一页', 'none', 2)", (vid,))
            db.execute("INSERT INTO story_branches VALUES (501, 11, 2, 4, '走小桥', 'APPROVED')")
            db.execute("INSERT INTO story_branches VALUES (502, 11, 2, 3, '待审分支', 'PENDING')")
            db.execute("INSERT INTO story_branches VALUES (503, 11, 1, 3, '第一页分支', 'APPROVED')")
        yield first, second, path
    _login_attempts.clear()


@pytest.fixture
def started_session(env):
    first, _, path = env
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    profile = first.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_3_4", "preferredMinutes": 10
    }).json()["data"]
    sid = first.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile["childProfileId"], "storyVersionId": 11, "mode": "PARENT_CHILD"
    }).json()["data"]["readingSessionId"]
    assert first.post(f"/api/v1/reading-sessions/{sid}/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start"
    }).status_code == 201
    return first, headers, path, sid


def enter_child_mode(first, version_id):
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    profile = first.post("/api/v1/child-profiles", headers=headers,
                         json={"ageBand": "AGE_3_4", "preferredMinutes": 10}).json()["data"]
    sid = first.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile["childProfileId"], "storyVersionId": version_id, "mode": "PARENT_CHILD"
    }).json()["data"]["readingSessionId"]
    assert first.put(f"/api/v1/reading-sessions/{sid}/mode-settings", headers=headers, json={
        "mode": "CHILD_SOLO", "allowedStoryVersionIds": [version_id], "timeLimitSeconds": 600
    }).status_code == 200
    return sid, profile["childProfileId"], {"X-CSRF-Token": first.cookies["zhiya_csrf"]}


def save_question(path, sid, data, *, status="SUCCESS", text="你听到了什么？"):
    # API-017 commits the displayed question and its response together with the new revision.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        version, page, revision = db.execute(
            """UPDATE reading_sessions SET revision = revision + 1 WHERE id = ?
               RETURNING version_id, current_page_no, revision""", (sid,)
        ).fetchone()
        db.execute("""INSERT INTO interaction_events
            (session_id, version_id, request_key, request_digest, response_json, page_no, event_type,
             output_text, result_status, revision_after, created_at)
            VALUES (?, ?, ?, 'd', ?, ?, 'QUESTION', ?, ?, ?, 1)""",
            (sid, version, f"question-{revision}", json.dumps({"data": data}), page, text, status, revision))
    return revision


def guidance(client, headers, session_id, key, *, feedback="INITIAL", page=1, revision=1):
    return client.post(f"/api/v1/reading-sessions/{session_id}/guidance", headers=headers, json={
        "pageNumber": page, "feedback": feedback, "expectedRevision": revision, "clientEventId": key,
    })


def assert_saved_answer(client, path, sid, key, data, followup=None):
    with closing(sqlite3.connect(path)) as db:
        execution = db.execute(
            """SELECT status, response_status, response_body FROM request_executions
               WHERE scope_type = 'SESSION_EVENT' AND scope_id = ? AND client_request_id = ?""", (sid, key),
        ).fetchone()
        event_response, output, revision = db.execute(
            "SELECT response_json, output_text, revision_after FROM interaction_events WHERE id = ?",
            (data["interactionEventId"],),
        ).fetchone()
    assert execution[:2] == ("SUCCEEDED", 201)
    assert json.loads(execution[2]) == json.loads(event_response)
    assert json.loads(event_response)["data"] == data and output == followup
    detail = client.get(f"/api/v1/reading-sessions/{sid}").json()["data"]
    event = next(item for item in detail["events"] if item["interactionEventId"] == data["interactionEventId"])
    assert event["eventType"] == "ANSWER"
    assert event["replyText"] == data["replyText"]
    if followup:
        assert data["followupQuestion"] == event["followupQuestion"] == followup
    else:
        assert "followupQuestion" not in data and "followupQuestion" not in event
    assert revision == data["revision"] <= detail["session"]["revision"]


@pytest.fixture
def guidance_knowledge(env):
    _, _, path = env
    page = "小兔打开雨伞，走到小熊身边。"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_pages SET body_text=? WHERE version_id=11 AND page_no=1", (page,))
        for item_id, topic, age, content in (
            (81, "互助", "AGE_3_4", "观察雨伞，聊聊怎样关心朋友。"),
            (82, "节奏", "AGE_3_4", page),
            (83, "互助", "AGE_5_6", page),
        ):
            db.execute("""INSERT INTO knowledge_items
                (id, version_no, item_key, title, source_title, source_ref, locator, age_band,
                 topics_json, task_types_json, content, status, reviewed_at, created_at)
                VALUES (?, 1, ?, '观察', '共读手册', 'fixture', 'p1', ?, ?, '["GUIDANCE"]', ?, 'APPROVED', 1, 1)""",
                       (item_id, f"fixture-{item_id}", age, json.dumps([topic], ensure_ascii=False), content))


@pytest.fixture
def guidance_model(guidance_knowledge, monkeypatch):
    model = AsyncMock(return_value=ModelGenerateResult(success=True, text="小兔打开雨伞了吗？"))
    monkeypatch.setattr(app.state.model_adapter, "generate", model)
    return model


@pytest.fixture
def child_guidance_session(env):
    client, other_guardian, path = env
    sid, _, headers = enter_child_mode(client, 11)
    url = f"/api/v1/reading-sessions/{sid}"
    assert client.post(url + "/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start",
    }).status_code == 201
    return client, other_guardian, path, sid, headers
