"""Exercise the checked-in pilot books against real seed media and the public reading APIs."""
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.main import app
from app.schemas.agent import ModelGenerateResult
from test_admin_content import ADMIN, auth, editorial

ROOT = Path(__file__).resolve().parents[2]


def test_pilot_editions_keep_current_and_historical_readers(editorial, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "database"))
    from import_seed import import_seed
    from prepare_original_pilot import prepare

    admin, parent, database, _ = editorial
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(ROOT / "knowledge-base_v2.5" / "图片"))
    assert import_seed(database)
    catalog = admin.get(ADMIN + "/original-editions").json()["data"]["items"]
    assert len(catalog) == 20

    def session(version, profile):
        response = parent.post("/api/v1/reading-sessions", headers=auth(parent), json={
            "childProfileId": profile, "storyVersionId": version, "mode": "PARENT_CHILD"})
        assert response.status_code == 201, response.text
        url = "/api/v1/reading-sessions/" + str(response.json()["data"]["readingSessionId"])
        event = parent.post(url + "/events", headers=auth(parent), json={
            "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "open"})
        assert event.status_code == 201, event.text
        return url

    packs = json.loads((ROOT / "data/seed/original_upgrade_pilots.json").read_text(encoding="utf-8"))
    for pilot in packs:
        entry, = [v for v in catalog if v["title"] == pilot["title"]]
        first, book = entry["storyVersionId"], entry["storybookId"]
        base = f"{ADMIN}/story-versions/{first}"
        detail = admin.get(base).json()["data"]
        with pytest.raises(ValueError):
            prepare({**detail, "pages": []})
        old_grade = {"猫咪和蝴蝶": "B", "小刺猬的礼物": "C", "图书馆的小老鼠": "C"}[pilot["title"]]
        graded = admin.put(f"{ADMIN}/original-editions/{first}/review", headers=auth(admin), json={
            "qualityGrade": old_grade, "workStage": "ASSESSMENT", "reviewNotes": "旧版初评参见试点任务卡"})
        assert graded.status_code == 200, graded.text
        draft = prepare(detail)
        profile = parent.post("/api/v1/child-profiles", headers=auth(parent), json={
            "ageBand": draft["ageBand"], "preferredMinutes": 10}).json()["data"]["childProfileId"]
        old_session = session(first, profile)
        old = parent.get(f"/api/v1/story-versions/{first}").json()["data"]
        original_bytes = {}
        for ref in [old["coverRef"], *(page["imageRef"] for page in old["pages"])]:
            image = parent.get("/api/v1/media/" + ref)
            assert image.status_code == 200
            original_bytes[ref] = image.content
        created = admin.post(ADMIN + "/storybooks", headers=auth(admin), json=draft)
        assert created.status_code == 201, created.text
        second = created.json()["data"]["storyVersionId"]
        review = {"qualityGrade": "A", "workStage": "REVIEW", "reviewNotes": "隔离演练：五页路径、正文与素材核验"}
        assert admin.put(f"{ADMIN}/original-editions/{second}/review", json=review, headers=auth(admin)).status_code == 200
        partial = admin.patch(f"{ADMIN}/story-versions/{second}", headers=auth(admin), json={
            "status": "PUBLISHED", "expectedCurrentVersionId": first, "reviewedPageNumbers": [1, 2, 3, 4]})
        assert partial.status_code == 422
        publish = admin.patch(f"{ADMIN}/story-versions/{second}", headers=auth(admin),
                              json={"status": "PUBLISHED", "expectedCurrentVersionId": first,
                                    "reviewedPageNumbers": [page["pageNumber"] for page in pilot["pages"]]})
        assert publish.status_code == 200, publish.text
        public = parent.get("/api/v1/storybooks").json()["data"]["items"]
        current, = [v for v in public if v["storybookId"] == book]
        assert current["storyVersionId"] == second
        assert current["author"] == old["author"] and current["author"]
        assert [p["text"] for p in current["pages"]] == [p["text"] for p in pilot["pages"]]
        for ref, source in [(current["coverRef"], pilot["coverRef"]), *[
            (page["imageRef"], expected["imageRef"]) for page, expected in zip(current["pages"], pilot["pages"], strict=True)
        ]]:
            assert parent.get("/api/v1/media/" + ref).content == (ROOT / source).read_bytes()
        assert parent.get(f"/api/v1/story-versions/{first}").json()["data"]["pages"] == old["pages"]
        for ref, content in original_bytes.items():
            assert parent.get("/api/v1/media/" + ref).content == content
        rec = parent.post("/api/v1/recommendations", headers=auth(parent),
                          json={"childProfileId": profile, "topic": pilot["topics"][0]}).json()["data"]["items"]
        assert second in [r["storyVersionId"] for r in rec] and first not in [r["storyVersionId"] for r in rec]
        fresh = session(second, profile)
        excerpt = pilot["pages"][0]["text"].split("。")[0]
        proposed = f"“{excerpt}”，看到这里你有什么感觉？"
        model = AsyncMock(return_value=ModelGenerateResult(success=True, text=proposed))
        monkeypatch.setattr(app.state.model_adapter, "generate", model)
        question = parent.post(fresh + "/guidance", headers=auth(parent), json={
            "feedback": "INITIAL", "expectedRevision": 1, "pageNumber": 1, "clientEventId": "ask"})
        assert question.status_code == 201, question.text
        assert question.json()["data"]["outputText"] == proposed
        assert excerpt in model.await_args.args[0].context_text
        assert parent.post(old_session + "/events", headers=auth(parent), json={
            "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 1, "clientEventId": "old-page"
        }).status_code == 201
        done = parent.post(old_session + "/completions", headers=auth(parent), json={
            "reason": "USER_FINISH", "expectedRevision": 2, "clientEventId": "finish"})
        assert done.status_code == 200, done.text
        assert parent.get(old_session).json()["data"]["report"]["readingSessionId"] == int(old_session.split("/")[-1])
        assert parent.get("/api/v1/media/" + old["coverRef"]).content == original_bytes[old["coverRef"]]
        shelf = parent.get("/api/v1/reading-history/books", params={"childProfileId": profile, "growth": True}).json()["data"]
        assert shelf["summary"]["books"] == 1 and shelf["summary"]["sessions"] == 2
        assert [v["storybookId"] for v in shelf["items"]] == [book]
        undo = admin.patch(base, headers=auth(admin), json={"status": "PUBLISHED", "expectedCurrentVersionId": second})
        assert undo.status_code == 200, undo.text
        assert parent.get(fresh).status_code == 200
        assert admin.patch(f"{ADMIN}/story-versions/{second}", headers=auth(admin), json={
            "status": "PUBLISHED", "expectedCurrentVersionId": first}).status_code == 200
        active = admin.get(ADMIN + "/original-editions", params={"storybookId": book}).json()["data"]["items"]
        assert [(v["storyVersionId"], v["status"], v["qualityGrade"]) for v in active] == [
            (second, "PUBLISHED", "A"), (first, "RETIRED", old_grade)]
