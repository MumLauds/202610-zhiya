"""Structured input shares the old authorization, revision, safety and replay boundaries."""
import json

import pytest
from pydantic import ValidationError

from app.api.v1.guidance import QuestionRequest
from app.api.v1.reading_sessions import ReadingEvent
from app.model_gateway import ModelReply
from app.services import yaya_agent
from reading_fixtures import child_guidance_session, env, started_session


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


def test_child_solo_keeps_reviewed_choices(child_guidance_session):
    client, _, _, sid, headers = child_guidance_session
    base = f"/api/v1/reading-sessions/{sid}"
    for endpoint, fields in (("events", {"eventType": "ANSWER"}), ("questions", {})):
        response = client.post(f"{base}/{endpoint}", headers=headers, json={**BASE, **fields, "segments": [HUG]})
        assert response.status_code == 422
    assert client.get(base).json()["data"]["session"]["revision"] == 1
