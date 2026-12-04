"""Reading session creation, recommendations, branches and child access."""

import sqlite3
from contextlib import closing
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.api.v1.auth import iso_utc
from app.main import app

from reading_fixtures import child_guidance_session, enter_child_mode, env, save_question, started_session


def test_guardian_history_returns_session_timestamps_only_for_owned_sessions(started_session, env):
    first, headers, path, sid = started_session
    _, second, _ = env
    url = "/api/v1/reading-sessions"
    result = first.get(url)
    assert result.status_code == 200
    item, = result.json()["data"]["items"]
    with closing(sqlite3.connect(path)) as db:
        created, started, profile_id = db.execute(
            "SELECT created_at, started_at, profile_id FROM reading_sessions WHERE id = ?", (sid,)
        ).fetchone()
    assert item["readingSessionId"] == sid
    assert item["createdAt"] == iso_utc(created)
    assert item["startedAt"] == iso_utc(started)
    assert item["endedAt"] is None
    assert second.get(url).json()["data"]["items"] == []
    another_profile = first.post("/api/v1/child-profiles", headers=headers,
                                  json={"ageBand": "AGE_4_5", "preferredMinutes": 10}).json()["data"]["childProfileId"]
    profile_filter = {"childProfileId": profile_id, "pageSize": 20}
    assert first.get(url, params=profile_filter).json()["data"]["items"] == [item | {"childProfileId": profile_id}]
    assert first.get(url, params={"childProfileId": another_profile}).json()["data"]["items"] == []
    assert second.get(url, params=profile_filter).json()["data"]["items"] == []

    complete = first.post(f"{url}/{sid}/completions", headers=headers, json={
        "reason": "USER_FINISH", "expectedRevision": item["revision"], "clientEventId": "history-finish",
    })
    assert complete.status_code == 200
    updated, = first.get(url).json()["data"]["items"]
    with closing(sqlite3.connect(path)) as db:
        ended, = db.execute("SELECT ended_at FROM reading_sessions WHERE id = ?", (sid,)).fetchone()
    assert updated["endedAt"] == iso_utc(ended)
    assert updated["status"] == "FINISHED"


def test_recommendations_filter_age_interests_and_access(env):
    first, second, _ = env
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    other_headers = {"X-CSRF-Token": second.cookies["zhiya_csrf"]}
    profile = first.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_3_4", "preferredMinutes": 10, "interests": ["动物"]
    }).json()["data"]
    p_id = profile["childProfileId"]

    with TestClient(app, base_url="https://testserver") as anon:
        assert anon.post("/api/v1/recommendations", json={"childProfileId": p_id}).status_code == 401
    assert first.post("/api/v1/recommendations", json={"childProfileId": p_id}).status_code == 403
    assert second.post("/api/v1/recommendations", headers=other_headers, json={"childProfileId": p_id}).status_code == 404
    assert first.post("/api/v1/recommendations", headers=headers, json={"childProfileId": p_id, "minutes": 31}).status_code == 422

    # Prioritizes matching interest (21) before other accessible age-matched books (11); excludes 31, 41, 42.
    rec = first.post("/api/v1/recommendations", headers=headers, json={"childProfileId": p_id, "minutes": 10})
    assert rec.status_code == 200 and rec.json()["requestId"] == rec.headers["X-Request-ID"]
    items = rec.json()["data"]["items"]
    assert [item["storyVersionId"] for item in items] == [21, 11]
    assert all(item["sources"] == [] and item["reason"] for item in items)

    by_topic = first.post("/api/v1/recommendations", headers=headers, json={"childProfileId": p_id, "topic": " 互助 "})
    assert [item["storyVersionId"] for item in by_topic.json()["data"]["items"]] == [11]
    empty = first.post("/api/v1/recommendations", headers=headers, json={"childProfileId": p_id, "topic": "太空"})
    assert empty.status_code == 200 and empty.json()["data"]["items"] == []


def test_recommendations_rank_all_eligible_versions_before_limiting(env):
    first, _, path = env
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    profile = first.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_3_4", "preferredMinutes": 10, "interests": ["星星", "太空"]
    }).json()["data"]
    # The fixture already has two eligible books. The 51st is the only interest match.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        for book_id in range(100, 149):
            topics = '["太空", "星星"]' if book_id == 148 else '[]'
            db.execute("INSERT INTO storybooks (id, source_type, created_at) VALUES (?, 'LIBRARY', 1)", (book_id,))
            db.execute("""INSERT INTO story_versions
                (id, storybook_id, version_no, title, topics_json, age_min, age_max, license_note,
                 status, reviewed_by_id, reviewed_at, created_at, branching)
                VALUES (?, ?, 1, '绘本', ?, 3, 4, 'ok', 'PUBLISHED', 1, 1, 1, 0)""", (book_id, book_id, topics))
            db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref) VALUES (?, 1, '第一页', 'none')",
                       (book_id,))

    response = first.post("/api/v1/recommendations", headers=headers, json={"childProfileId": profile["childProfileId"]})
    assert response.status_code == 200
    items = response.json()["data"]["items"]
    assert [item["storyVersionId"] for item in items] == [148, 11, 21, *range(100, 107)]
    assert items[0]["reason"] == "符合 3～4 岁 与兴趣「太空」"


def test_recommendation_database_failure_is_retryable(env, monkeypatch):
    first, _, path = env
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path.with_name("missing.sqlite3")))
    response = first.post("/api/v1/recommendations", headers=headers, json={"childProfileId": 1})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert response.json()["error"]["retryable"] is True


def test_branch_is_scoped_to_session_version(started_session):
    first, headers, path, sid = started_session
    url = f"/api/v1/reading-sessions/{sid}/branches"
    # Version 21 also belongs to this guardian, but the session is reading version 11.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO story_branches VALUES (504, 21, 1, 3, '另一版本分支', 'APPROVED')")
    outside = first.post(url, headers=headers, json={"branchId": 504, "expectedRevision": 1, "clientEventId": "other-version"})
    missing = first.post(url, headers=headers, json={"branchId": 999, "expectedRevision": 1, "clientEventId": "missing"})
    assert outside.status_code == missing.status_code == 404
    assert outside.json()["error"] == missing.json()["error"]
    assert outside.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_missing_branch_replays_failure(started_session):
    first, headers, path, sid = started_session
    url = f"/api/v1/reading-sessions/{sid}/branches"
    payload = {"branchId": 700, "expectedRevision": 1, "clientEventId": "choice"}
    original = first.post(url, headers=headers, json=payload)
    assert original.status_code == 404
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO story_branches VALUES (700, 11, 1, 4, '后来添加的分支', 'APPROVED')")
    replay = first.post(url, headers=headers, json=payload)
    assert replay.status_code == 404 and replay.json()["error"] == original.json()["error"]
    assert replay.json()["requestId"] == replay.headers["X-Request-ID"] != original.json()["requestId"]
    conflict = first.post(url, headers=headers, json={**payload, "branchId": 503})
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    chosen = first.post(url, headers=headers, json={**payload, "clientEventId": "new-choice"})
    assert chosen.status_code == 201 and chosen.json()["data"]["visitedPageNumbers"] == [1, 4]
    assert chosen.json()["data"]["revision"] == 2


def test_branch_replay_respects_retired_library_content_access(started_session):
    first, headers, path, sid = started_session
    session_url = f"/api/v1/reading-sessions/{sid}"
    branch = {"branchId": 503, "expectedRevision": 1, "clientEventId": "branch"}
    chosen = first.post(f"{session_url}/branches", headers=headers, json=branch)
    assert chosen.status_code == 201
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET status = 'RETIRED' WHERE id = 11")
    assert first.get("/api/v1/story-versions/11").status_code == 200
    replay = first.post(f"{session_url}/branches", headers=headers, json=branch)
    assert replay.status_code == 200 and replay.json()["data"] == chosen.json()["data"]

    finish = {"reason": "USER_FINISH", "expectedRevision": 2, "clientEventId": "end"}
    assert first.post(f"{session_url}/completions", headers=headers, json=finish).status_code == 200
    assert first.get("/api/v1/story-versions/11").status_code == 404
    replay = first.post(f"{session_url}/branches", headers=headers, json=branch)
    assert replay.status_code == 404 and replay.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
    history = first.get(session_url).json()["data"]
    assert history["session"]["status"] == "FINISHED" and history["report"]["readingSessionId"] == sid
    assert first.post(f"{session_url}/completions", headers=headers, json=finish).status_code == 200


def test_answer_feedback_and_branch_choice_lifecycle(env):
    first, second, path = env
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    other = {"X-CSRF-Token": second.cookies["zhiya_csrf"]}
    profile = first.post("/api/v1/child-profiles", headers=headers,
                         json={"ageBand": "AGE_3_4", "preferredMinutes": 10}).json()["data"]
    sid = first.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile["childProfileId"], "storyVersionId": 11, "mode": "PARENT_CHILD"
    }).json()["data"]["readingSessionId"]
    events_url = f"/api/v1/reading-sessions/{sid}/events"
    branches_url = f"/api/v1/reading-sessions/{sid}/branches"

    # Branch selection is rejected while CREATED.
    assert first.post(branches_url, headers=headers,
                      json={"branchId": 501, "expectedRevision": 0, "clientEventId": "early-b"}).status_code == 409

    assert first.post(events_url, headers=headers,
                      json={"eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "e1"}).status_code == 201
    assert first.post(events_url, headers=headers,
                      json={"eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 1, "clientEventId": "e2"}).status_code == 201

    # Validation for ANSWER and FEEDBACK payloads.
    assert first.post(events_url, headers=headers,
                      json={"eventType": "ANSWER", "pageNumber": 2, "expectedRevision": 2, "clientEventId": "bad-a", "inputText": "   "}).status_code == 422
    assert first.post(events_url, headers=headers,
                      json={"eventType": "FEEDBACK", "pageNumber": 2, "expectedRevision": 2, "clientEventId": "bad-f"}).status_code == 422

    # FEEDBACK requires a prior QUESTION event on the current page.
    no_q = first.post(events_url, headers=headers,
                      json={"eventType": "FEEDBACK", "pageNumber": 2, "expectedRevision": 2, "clientEventId": "f1", "feedback": "UNDERSTOOD"})
    assert no_q.status_code == 409 and no_q.json()["error"]["code"] == "PROMPT_REQUIRED"

    # ANSWER succeeds on current page without changing currentPage.
    ans = first.post(events_url, headers=headers,
                     json={"eventType": "ANSWER", "pageNumber": 2, "expectedRevision": 2, "clientEventId": "a1", "inputText": " 小兔子帮了朋友 "})
    assert ans.status_code == 201 and ans.json()["data"]["revision"] == 3
    ans_replay = first.post(events_url, headers=headers,
                            json={"eventType": "ANSWER", "pageNumber": 2, "expectedRevision": 2, "clientEventId": "a1", "inputText": "小兔子帮了朋友"})
    assert ans_replay.status_code == 200 and ans_replay.json()["data"] == ans.json()["data"]

    # Seed a QUESTION on page 2, then FEEDBACK succeeds.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""INSERT INTO interaction_events
            (session_id, version_id, request_key, request_digest, response_json, page_no,
             event_type, output_text, result_status, revision_after, created_at)
            VALUES (?, 11, 'q1', 'd', '{}', 2, 'QUESTION', '小兔子在做什么？', 'SUCCESS', 3, 1)""", (sid,))
    fb = first.post(events_url, headers=headers,
                    json={"eventType": "FEEDBACK", "pageNumber": 2, "expectedRevision": 3, "clientEventId": "f2", "feedback": "SKIPPED"})
    assert fb.status_code == 201 and fb.json()["data"]["revision"] == 4

    # Branch validation: auth/ownership/missing/unapproved/wrong-page/shared-idempotency.
    assert first.post(branches_url, json={"branchId": 501, "expectedRevision": 4, "clientEventId": "b1"}).status_code == 403
    assert second.post(branches_url, headers=other, json={"branchId": 501, "expectedRevision": 4, "clientEventId": "b1"}).status_code == 404
    assert first.post(branches_url, headers=headers, json={"branchId": 9999, "expectedRevision": 4, "clientEventId": "b-miss"}).status_code == 404
    assert first.post(branches_url, headers=headers, json={"branchId": 502, "expectedRevision": 4, "clientEventId": "b-pend"}).status_code == 409
    assert first.post(branches_url, headers=headers, json={"branchId": 503, "expectedRevision": 4, "clientEventId": "b-page"}).status_code == 409
    assert first.post(branches_url, headers=headers, json={"branchId": 501, "expectedRevision": 4, "clientEventId": "a1"}).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    chosen = first.post(branches_url, headers=headers, json={"branchId": 501, "expectedRevision": 4, "clientEventId": "b1"})
    assert chosen.status_code == 201 and chosen.json()["requestId"] == chosen.headers["X-Request-ID"]
    cdata = chosen.json()["data"]
    assert cdata["currentPage"] == 4 and cdata["revision"] == 5 and cdata["visitedPageNumbers"] == [1, 2, 4]
    assert cdata["nextPage"] == {"pageNumber": 4, "text": "分支第四页", "imageRef": None, "defaultNextPageNumber": None}

    b_replay = first.post(branches_url, headers=headers, json={"branchId": 501, "expectedRevision": 4, "clientEventId": "b1"})
    assert b_replay.status_code == 200 and b_replay.json()["data"] == cdata
    assert b_replay.json()["requestId"] == b_replay.headers["X-Request-ID"] != chosen.json()["requestId"]
    assert first.post(branches_url, headers=headers, json={"branchId": 501, "expectedRevision": 5, "clientEventId": "b1"}).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT page_no, branch_id, event_type FROM interaction_events WHERE id = ?",
                         (cdata["interactionEventId"],)).fetchone()
        assert tuple(row) == (2, 501, "BRANCH_CHOSEN")
        ans_row = db.execute("SELECT input_text FROM interaction_events WHERE id = ?",
                             (ans.json()["data"]["interactionEventId"],)).fetchone()
        assert ans_row[0] == "小兔子帮了朋友"


def test_child_mode_can_choose_branch_and_cannot_call_recommendations(env):
    first, _, _ = env
    sid, profile_id, child_headers = enter_child_mode(first, 11)
    assert first.post("/api/v1/recommendations", headers=child_headers,
                      json={"childProfileId": profile_id}).status_code == 403
    assert first.post(f"/api/v1/reading-sessions/{sid}/events", headers=child_headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "cs"
    }).status_code == 201
    assert first.post(f"/api/v1/reading-sessions/{sid}/events", headers=child_headers, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 1, "clientEventId": "cp"
    }).status_code == 201
    assert first.get(f"/api/v1/reading-sessions/{sid}").json()["data"]["answerOptions"] == ["走小桥"]
    events_url = f"/api/v1/reading-sessions/{sid}/events"
    answer = {"eventType": "ANSWER", "pageNumber": 2, "expectedRevision": 2}
    for index, label in enumerate(("未经审核的文本", "待审分支", "第一页分支")):
        payload = {**answer, "clientEventId": f"answer-invalid-{index}", "inputText": label}
        refused = first.post(events_url, headers=child_headers, json=payload)
        assert refused.status_code == 422 and refused.json()["error"]["code"] == "VALIDATION_ERROR"
        repeated = first.post(events_url, headers=child_headers, json=payload)
        assert repeated.status_code == 422 and repeated.json()["error"] == refused.json()["error"]
    assert first.get(f"/api/v1/reading-sessions/{sid}").json()["data"]["session"]["revision"] == 2
    accepted = first.post(events_url, headers=child_headers, json={
        **answer, "clientEventId": "answer-valid", "inputText": " 走小桥 "
    })
    assert accepted.status_code == 201 and accepted.json()["data"]["revision"] == 3
    branch = first.post(f"/api/v1/reading-sessions/{sid}/branches", headers=child_headers, json={
        "branchId": 501, "expectedRevision": 3, "clientEventId": "cb"
    })
    assert branch.status_code == 201 and branch.json()["data"]["currentPage"] == 4


def test_child_can_answer_a_question_on_a_linear_page(env):
    first, _, path = env
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET branching = 0 WHERE id = 21")
    sid, _, headers = enter_child_mode(first, 21)
    url = f"/api/v1/reading-sessions/{sid}"
    assert first.post(url + "/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start"
    }).status_code == 201
    save_question(path, sid, {"answerOptions": ["风声"]})
    save_question(path, sid, {"answerOptions": ["滴答滴答", "轰隆轰隆"]}, status="FALLBACK")
    revision = save_question(path, sid, {"answerOptions": ["失效选项"]}, status="FAILED", text=None)
    answer = {"eventType": "ANSWER", "pageNumber": 1, "expectedRevision": revision,
              "clientEventId": "answer", "inputText": "滴答滴答"}
    accepted = first.post(url + "/events", headers=headers, json=answer)
    assert accepted.status_code == 201
    assert accepted.json()["data"]["revision"] == revision + 1
    assert "followupQuestion" not in accepted.json()["data"]
    # Even already-stored parent-style metadata must not be projected to children.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""UPDATE interaction_events SET response_json =
                      json_set(response_json, '$.data.followupQuestion', '先看这一页？')
                      WHERE session_id = ? AND request_key = 'answer'""", (sid,))
        db.execute("""UPDATE request_executions SET response_body =
                      json_set(response_body, '$.data.followupQuestion', '先看这一页？')
                      WHERE session_id = ? AND client_request_id = 'answer'""", (sid,))
    child_detail = first.get(url).json()["data"]
    assert child_detail["answerOptions"] == ["滴答滴答", "轰隆轰隆"]
    child_answer = next(event for event in child_detail["events"] if event["eventType"] == "ANSWER")
    assert "inputText" not in child_answer and "followupQuestion" not in child_answer

    for index, label in enumerate(("风声", "失效选项", "不是", "别的答案")):
        refused = first.post(url + "/events", headers=headers, json={
            **answer, "expectedRevision": revision + 1, "clientEventId": f"refused-{index}", "inputText": label
        })
        assert refused.status_code == 422 and refused.json()["error"]["code"] == "VALIDATION_ERROR"
    progress = first.get(url).json()["data"]["session"]
    assert (progress["currentPage"], progress["revision"]) == (1, revision + 1)
    replay = first.post(url + "/events", headers=headers, json=answer)
    assert replay.status_code == 200 and replay.json()["data"] == accepted.json()["data"]

    assert first.post(url + "/events", headers=headers, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": revision + 1, "clientEventId": "page"
    }).status_code == 201
    assert first.get(url).json()["data"]["answerOptions"] == []
    revision = save_question(path, sid, {})  # An older question with only a text prompt.
    assert first.get(url).json()["data"]["answerOptions"] == ["是", "不是", "不知道"]
    current = {**answer, "pageNumber": 2, "expectedRevision": revision}
    assert first.post(url + "/events", headers=headers, json={**current, "clientEventId": "old-page"}).status_code == 422
    short_answer = first.post(url + "/events", headers=headers, json={
        **current, "clientEventId": "short", "inputText": " 不知道 "
    })
    assert short_answer.status_code == 201 and short_answer.json()["data"]["revision"] == revision + 1


def test_expired_child_cannot_submit_an_answer(child_guidance_session, monkeypatch):
    client, _, path, sid, headers = child_guidance_session
    generate_reply = AsyncMock()
    monkeypatch.setattr("app.api.v1.reading_sessions.generate_answer_reply", generate_reply)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE child_grants SET issued_at = 1, expires_at = 60001 WHERE id = (SELECT grant_id FROM reading_sessions WHERE id = ?)",
                   (sid,))
    result = client.post(f"/api/v1/reading-sessions/{sid}/events", headers=headers, json={
        "eventType":"ANSWER", "pageNumber":1, "expectedRevision":1, "clientEventId":"expired-answer", "inputText":"不知道",
    })
    assert result.status_code == 401
    generate_reply.assert_not_awaited()
