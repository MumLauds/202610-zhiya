"""An imported edition must keep public reading, page media and narration bound to one version."""
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.schemas.agent import ModelGenerateResult
from app.speech_config import SpeechSettings
from test_admin_content import ADMIN, auth, editorial
from test_voice_api import wav

ROOT = Path(__file__).resolve().parents[2]
MEDIA = "/api/v1/media/"


def data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def start_reading(parent, profile, version):
    reading = data(parent.post("/api/v1/reading-sessions", headers=auth(parent), json={
        "childProfileId": profile, "storyVersionId": version, "mode": "PARENT_CHILD",
    }), 201)["readingSessionId"]
    data(parent.post(f"/api/v1/reading-sessions/{reading}/events", headers=auth(parent), json={
        "eventType": "STARTED", "expectedRevision": 0, "pageNumber": 1, "clientEventId": "open",
    }), 201)
    return reading


def test_remaster_preserves_old_media_text_voice_and_current_book(editorial, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "database"))
    from import_seed import import_seed
    from prepare_original_pilot import prepare

    admin, parent, db, _ = editorial
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(ROOT / "knowledge-base_v2.5" / "图片"))
    assert import_seed(db)
    target = json.loads((ROOT / "data/seed/library_upgrades/B006-v2.json").read_text("utf8"))
    catalog = data(admin.get(ADMIN + "/original-editions"))["items"]
    old_entry, = [entry for entry in catalog if entry["title"] == target["title"]]
    old = old_entry["storyVersionId"]
    book = old_entry["storybookId"]
    base = ADMIN + "/story-versions/"
    detail = data(admin.get(base + str(old)))
    profile = data(parent.post("/api/v1/child-profiles", headers=auth(parent), json={
        "ageBand": target["ageBand"], "preferredMinutes": 10,
    }), 201)["childProfileId"]
    old_reading = start_reading(parent, profile, old)
    old_page = detail["pages"][0]
    old_image = parent.get(MEDIA + old_page["imageRef"])
    assert old_image.status_code == 200

    with pytest.raises(ValueError):
        prepare({**detail, "upgradeCoverRef": "unrelated.png"})
    with pytest.raises(ValueError):
        prepare({**detail, "topics": ["其他主题"]})
    with pytest.raises(ValueError, match="授权说明"):
        prepare({**detail, "licenseNote": "仅限内部线下使用"})
    changed_page = {**old_page, "sourceImageRef": detail["pages"][1]["sourceImageRef"]}
    with pytest.raises(ValueError):
        prepare({**detail, "pages": [changed_page, *detail["pages"][1:]]})
    draft = prepare(detail)
    key = auth(admin, "carrot-remaster-v2")
    endpoint = ADMIN + "/storybooks"
    created = data(admin.post(endpoint, headers=key, json=draft), 201)
    new = created["storyVersionId"]
    assert created["storybookId"] == book and new != old
    replay = data(admin.post(endpoint, headers=key, json=draft))
    assert replay["storyVersionId"] == new
    versions = data(admin.get(base + str(new)))["versions"]
    assert len(versions) == 2
    assert admin.post(endpoint, headers=key, json={**draft, "licenseNote": "changed"}).status_code == 409
    review = {"workStage": "REVIEW", "qualityGrade": "A", "reviewNotes": "合成演练逐页复核"}
    numbers = [page["pageNumber"] for page in target["pages"]]
    publish = {"status": "PUBLISHED", "expectedCurrentVersionId": old, "reviewedPageNumbers": numbers}
    assert admin.patch(base + str(new), headers=auth(admin), json=publish).status_code == 409
    data(admin.put(f"{ADMIN}/original-editions/{new}/review", headers=auth(admin), json=review))
    assert admin.patch(base + str(new), headers=auth(admin), json={
        **publish, "reviewedPageNumbers": numbers[:-1],
    }).status_code == 422
    assert data(admin.get(base + str(old)))["status"] == "PUBLISHED"
    data(admin.patch(base + str(new), headers=auth(admin), json=publish))
    visible = data(parent.get("/api/v1/storybooks"))["items"]
    current, = [item for item in visible if item["storybookId"] == book]
    assert current["storyVersionId"] == new
    assert len(current["pages"]) == len(target["pages"]) > len(detail["pages"])
    for item, expected in zip(current["pages"], target["pages"], strict=True):
        assert (item["pageNumber"], item["text"], item["defaultNextPageNumber"]) == (
            expected["pageNumber"], expected["text"], expected["defaultNextPageNumber"])
        media = parent.get(MEDIA + item["imageRef"])
        assert media.status_code == 200 and media.content == (ROOT / expected["imageRef"]).read_bytes()
    assert parent.get(MEDIA + current["coverRef"]).content == (ROOT / target["coverRef"]).read_bytes()
    assert current["pages"][0]["imageRef"] != old_page["imageRef"]
    assert parent.get(MEDIA + old_page["imageRef"]).content == old_image.content
    new_reading = start_reading(parent, profile, new)

    state = parent.app.state
    monkeypatch.setitem(state._state, "speech_settings", SpeechSettings(api_key="synthetic", tts_api_url="https://example.test/tts"))
    synth = AsyncMock(return_value=wav(24000))
    monkeypatch.setattr(state.voice_gateway, "synthesize", synth)
    guided = AsyncMock(return_value=ModelGenerateResult(success=True, text="我们再看看这一页。"))
    monkeypatch.setattr(state.model_adapter, "generate", guided)
    for reading, page, foreign in ((old_reading, old_page, current["pages"][0]),
                                   (new_reading, current["pages"][0], old_page)):
        voice = data(parent.post("/api/v1/voice/syntheses", headers=auth(parent), json={
            "readingSessionId": reading, "pageNumber": 1, "revision": 1,
        }), 201)
        assert synth.await_args.kwargs["text"] == page["text"]
        assert parent.get(voice["audioUrl"]).content == wav(24000)
        data(parent.post(f"/api/v1/reading-sessions/{reading}/guidance", headers=auth(parent), json={
            "feedback": "INITIAL", "expectedRevision": 1, "pageNumber": 1, "clientEventId": "question",
        }), 201)
        context = guided.await_args.args[0].context_text
        assert page["text"] in context and foreign["text"] not in context
    assert synth.await_count == guided.await_count == 2

    data(admin.patch(base + str(old), headers=auth(admin), json={"status": "PUBLISHED", "expectedCurrentVersionId": new}))
    with pytest.raises(ValueError, match="已有更高版本"):
        prepare(data(admin.get(base + str(old))))
    entries = data(parent.get("/api/v1/storybooks"))["items"]
    assert [entry["storyVersionId"] for entry in entries if entry["storybookId"] == book] == [old]
    assert parent.get(MEDIA + current["pages"][0]["imageRef"]).content == (ROOT / target["pages"][0]["imageRef"]).read_bytes()
    for reading in (old_reading, new_reading):
        result = parent.post(f"/api/v1/reading-sessions/{reading}/events", headers=auth(parent), json={
            "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 2, "clientEventId": "after-rollback",
        })
        assert result.status_code == 201, result.text
