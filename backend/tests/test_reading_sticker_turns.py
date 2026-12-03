"""Structured input shares the old authorization, revision, safety and replay boundaries."""
import json
import sqlite3
from contextlib import closing

import pytest
from pydantic import ValidationError

from app.api.v1.guidance import QuestionRequest
from app.api.v1.reading_sessions import ReadingEvent
from app.model_gateway import ModelReply
from app.services import yaya_agent
from reading_fixtures import child_guidance_session, enter_child_mode, env, started_session


TEXT = {"type": "text", "text": "我觉得小熊很难过"}
REASON = {"type": "text", "text": "因为他找不到妈妈了"}
HUG = {"type": "sticker", "sticker_code": "hug"}
BASE = {"expectedRevision": 1, "pageNumber": 1, "clientEventId": "turn"}


@pytest.mark.parametrize("parts", [[], [TEXT] * 3, [HUG] * 2, [{**HUG, "sticker_code": "wrong"}],
                                  [{**TEXT, "url": "/image"}], [{**HUG, "sameMessage": True}]])
def test_reject_invalid_segments(parts):
    for model, fields in ((ReadingEvent, {"eventType": "ANSWER"}), (QuestionRequest, {})):
        with pytest.raises(ValidationError):
            model(**BASE, **fields, segments=parts)


@pytest.mark.parametrize("endpoint", ["events", "questions"])
def test_one_ordered_receipt_survives_snapshot_and_replay(started_session, endpoint):
    client, headers, _, sid = started_session
    base = f"/api/v1/reading-sessions/{sid}"
    fields = {"eventType": "ANSWER"} if endpoint == "events" else {}
    parts = [TEXT, REASON, {**HUG, "sameMessage": True}]
    payload = {**BASE, **fields, "segments": parts}
    first = client.post(f"{base}/{endpoint}", headers=headers, json=payload)
    assert first.status_code == 201, first.text
    saved = first.json()["data"]
    assert saved["segments"] == parts and saved["revision"] == 2
    replay = client.post(f"{base}/{endpoint}", headers=headers, json=payload)
    assert replay.status_code == 200 and replay.json()["data"] == saved
    assert client.post(f"{base}/{endpoint}", headers=headers, json={**payload, "segments": [HUG]}).status_code == 409
    snapshot = client.get(base).json()["data"]
    assert snapshot["events"][-1]["segments"] == parts
    assert snapshot["session"]["revision"] == 2


def test_plain_sticker_legacy_receipt(started_session):
    client, headers, _, sid = started_session
    data = client.post(f"/api/v1/reading-sessions/{sid}/events", headers=headers,
                       json={**BASE, "eventType": "ANSWER", "segments": [HUG]}).json()["data"]
    assert data["replyText"] and data["sticker_code"] == "hug_comfort"


@pytest.mark.parametrize("code, expected", [("comfort_gentle", "comfort_gentle"), (None, None), ("outside", None)])
def test_assistant_sticker_respects_projection_and_question_budget(code, expected):
    draft = {"reply": "我陪着你。", "next_action": "RESPOND", "sticker_code": code}
    assert yaya_agent.project(ModelReply(json.dumps(draft)), ()).sticker_code == expected
    draft.update(next_action="ASK_FOLLOWUP", followup_question="小熊在哪里？")
    blocked = yaya_agent.project(ModelReply(json.dumps(draft)), ("小熊在哪里？",))
    assert blocked.followup is None and blocked.sticker_code is None


def test_private_split_text_is_not_exposed_to_legacy_model_or_snapshot(started_session):
    client, headers, _, sid = started_session
    base = f"/api/v1/reading-sessions/{sid}"
    parts = [{"type": "text", "text": "我的手机号是138"}, HUG, {"type": "text", "text": "00138000"}]
    for endpoint, fields in (("events", {"eventType": "ANSWER"}), ("questions", {})):
        response = client.post(f"{base}/{endpoint}", headers=headers, json={**BASE, **fields, "segments": parts})
        assert response.status_code == 422
    assert len(client.get(base).json()["data"]["events"]) == 1


@pytest.mark.parametrize("code", list(yaya_agent.CHILD_STICKERS))
def test_solo_stickers_and_reviewed_answers_round_trip(child_guidance_session, code):
    client, _, _, sid, headers = child_guidance_session
    base = f"/api/v1/reading-sessions/{sid}"
    choice = client.get(base).json()["data"]["answerOptions"][0]
    for revision, parts in enumerate((
        [{"type": "sticker", "sticker_code": code}],
        [{"type": "text", "text": choice}, {"type": "sticker", "sticker_code": code, "sameMessage": True}],
    ), 1):
        payload = {**BASE, "expectedRevision": revision, "clientEventId": f"child-{revision}",
                   "eventType": "ANSWER", "segments": parts}
        first = client.post(base + "/events", headers=headers, json=payload)
        assert first.status_code == 201, first.text
        saved = first.json()["data"]
        assert saved["segments"] == parts and saved["replyText"]
        assert saved["sticker_code"] in yaya_agent.ASSISTANT_STICKERS
        replay = client.post(base + "/events", headers=headers, json=payload)
        assert replay.status_code == 200 and replay.json()["data"] == saved
        history = client.get(base).json()["data"]
        assert len(history["events"]) == revision + 1
        assert history["events"][-1] == {k: v for k, v in saved.items() if k != "revision"} | {
            "eventType": "ANSWER", "pageNumber": 1}
        assert history["report"] is None


def test_solo_segments_cannot_bypass_fixed_choices(child_guidance_session):
    client, _, _, sid, headers = child_guidance_session
    base = f"/api/v1/reading-sessions/{sid}"
    for parts in ([TEXT, HUG], [TEXT, REASON], [{**HUG, "sticker_code": "unknown"}],
                  [{"type": "text", "text": " 第一页分支 "}, HUG], [HUG, HUG]):
        assert client.post(base + "/events", headers=headers, json={
            **BASE, "clientEventId": str(parts)[:55], "eventType": "ANSWER", "segments": parts}).status_code == 422
    for parts in ([HUG], [TEXT, HUG], [{"type": "text", "text": "故事里有谁？"}, HUG]):
        assert client.post(base + "/questions", headers=headers, json={**BASE, "segments": parts}).status_code == 422
    assert client.get(base).json()["data"]["session"]["revision"] == 1


def test_solo_sticker_history_and_replay_require_live_matching_grant(child_guidance_session):
    client, other, path, sid, headers = child_guidance_session
    base = f"/api/v1/reading-sessions/{sid}"
    payload = {**BASE, "eventType": "ANSWER", "segments": [HUG]}
    saved = client.post(base + "/events", headers=headers, json=payload)
    assert saved.status_code == 201
    _, _, other_headers = enter_child_mode(other, 11)
    assert other.get(base).status_code == 404
    assert other.post(base + "/events", headers=other_headers, json=payload).status_code == 404
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE child_grants SET issued_at = issued_at - 700000, expires_at = expires_at - 700000 WHERE id = "
                   "(SELECT grant_id FROM reading_sessions WHERE id = ?)", (sid,))
    assert client.post(base + "/events", headers=headers, json=payload).status_code in (401, 403)


def test_long_reviewed_option_stays_intact_with_a_sticker(child_guidance_session):
    client, _, path, sid, headers = child_guidance_session
    option = "看" * 200
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_branches SET choice_label=? WHERE id=503", (option,))
    base = f"/api/v1/reading-sessions/{sid}"
    parts = [{"type": "text", "text": option}, {**HUG, "sameMessage": True}]
    response = client.post(base + "/events", headers=headers, json={**BASE, "eventType": "ANSWER", "segments": parts})
    assert response.status_code == 201, response.text
    assert client.get(base).json()["data"]["events"][-1]["segments"] == parts
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT input_text FROM interaction_events WHERE request_key='turn'").fetchone() == (option,)


def test_parent_segment_projection_still_limited_to_200(started_session):
    client, headers, _, sid = started_session
    parts = [{"type": "text", "text": "看" * 200}, HUG]
    for endpoint, fields in (("events", {"eventType": "ANSWER"}), ("questions", {})):
        assert client.post(f"/api/v1/reading-sessions/{sid}/{endpoint}", headers=headers,
                           json={**BASE, **fields, "segments": parts}).status_code == 422


def test_solo_projection_does_not_expose_unmarked_or_earlier_answers(child_guidance_session):
    client, _, path, sid, headers = child_guidance_session
    base = f"/api/v1/reading-sessions/{sid}"
    payload = {**BASE, "eventType": "ANSWER", "segments": [HUG]}
    first = client.post(base + "/events", headers=headers, json=payload)
    assert first.status_code == 201
    event_id = first.json()["data"]["interactionEventId"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""UPDATE interaction_events SET response_json=json_remove(response_json, '$.soloGrantId')
                      WHERE id=?""", (event_id,))
    assert client.get(base).json()["data"]["events"][-1] == {
        "interactionEventId": event_id, "pageNumber": 1, "eventType": "ANSWER"}
    marked = {**payload, "expectedRevision": 2, "clientEventId": "marked"}
    assert client.post(base + "/events", headers=headers, json=marked).status_code == 201
    moved = client.post(base + "/events", headers=headers, json={
        "pageNumber": 2, "eventType": "PAGE_CHANGED", "expectedRevision": 3, "clientEventId": "next"})
    assert moved.status_code == 201
    assert all(e["pageNumber"] == 2 for e in client.get(base).json()["data"]["events"])
    replay = client.post(base + "/events", headers=headers, json=marked)
    assert replay.status_code == 200 and set(replay.json()["data"]) == {"revision", "interactionEventId"}


def test_another_guardian_device_cannot_speak_as_the_solo_child(child_guidance_session):
    _, other, _, sid, _ = child_guidance_session
    assert other.post("/api/v1/auth/sessions", json={
        "account": "guardian-one", "password": "strong-pass-123"}).status_code == 201
    headers = {"X-CSRF-Token": other.cookies["zhiya_csrf"]}
    base = f"/api/v1/reading-sessions/{sid}"
    assert other.get(base).status_code == 200
    for fields in ({"segments": [HUG]}, {"inputText": "第一页分支"}):
        response = other.post(base + "/events", headers=headers, json={**BASE, "eventType": "ANSWER", **fields})
        assert response.status_code == 403
    assert other.post(base + "/questions", headers=headers, json={**BASE, "inputText": "故事里有谁？"}).status_code == 403
