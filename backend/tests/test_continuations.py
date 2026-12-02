"""Tests for API-026 story version approvals and API-011 atomic continuation switching (TC-FR17-04/05)."""

import asyncio
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.v1.auth import _login_attempts
from app.main import app
from app.schemas.agent import ModelGenerateResult

SCHEMA = Path(__file__).resolve().parents[2] / "database" / "schema.sql"


@pytest.fixture
def cont_env(tmp_path, monkeypatch):
    db_path = tmp_path / "continuations.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(db_path))
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
    _login_attempts.clear()
    with TestClient(app, base_url="https://testserver") as first, TestClient(app, base_url="https://testserver") as second:
        for client, account in ((first, "guardian-one"), (second, "guardian-two")):
            creds = {"account": account, "password": "strong-pass-123"}
            assert client.post("/api/v1/auth/registrations", json=creds).status_code == 201
            assert client.post("/api/v1/auth/sessions", json=creds).status_code == 201
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("INSERT INTO storybooks VALUES (201, 1, 'ORIGINAL', 1)")
            db.execute("""INSERT INTO story_versions
                (id, storybook_id, version_no, title, topics_json, age_min, age_max,
                 license_note, status, reviewed_by_id, reviewed_at, created_at, branching)
                VALUES (301, 201, 1, '小狐狸原创', '["互助"]', 3, 5, '原创授权', 'APPROVED_PRIVATE', 1, 100, 1, 0)""")
            for pno, nxt in ((1, 2), (2, 3), (3, 4), (4, None)):
                db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (301, ?, ?, 'none', ?)",
                           (pno, f"v1第{pno}页", nxt))
        h1 = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
        pid = first.post("/api/v1/child-profiles", headers=h1,
                         json={"ageBand": "AGE_4_5", "preferredMinutes": 15}).json()["data"]["childProfileId"]
        yield first, second, db_path, pid
    _login_attempts.clear()


def _deny_image_read(monkeypatch, path):
    read_bytes = Path.read_bytes

    def read(candidate):
        if candidate == path:
            raise PermissionError("Image is temporarily locked")
        return read_bytes(candidate)

    monkeypatch.setattr(Path, "read_bytes", read)


@pytest.mark.parametrize(("mode", "illustrated", "issue"), [
    (mode, illustrated, None) for mode in ("QUICK", "FREE", "CONTINUATION") for illustrated in (False, True)
] + [("QUICK", True, issue) for issue in ("page_count", "choice_count", "missing_art", "cast_reference", "safety",
                                         "copied_page")] + [("CONTINUATION", True, "copied_prefix")])
def test_workshop_modes_send_effective_model_budget(mode, illustrated, issue, caplog):
    from app.adapters.model import ModelAdapter
    from app.api.v1.story_generations import StoryCreationSpec, WorkshopTextError, generate_text
    from app.config import Settings
    from app.model_gateway import ModelGateway

    settings = Settings(model_api_key="fixture-only", model_max_tokens=512,
                        model_workshop_illustration_max_tokens=1536)
    spec = {"ageBand": "AGE_4_5", "topic": "观察", "characters": ["小海獭"], "scene": "海边",
            "branching": False, "clientRequestId": "diagnostic-token-case", "generateIllustrations": illustrated}
    source = None
    carried_pages = []
    if mode == "FREE":
        spec.update(creationMode="FREE", creativeBrief="小海獭观察海边的小花。")
    if mode == "CONTINUATION":
        spec.pop("ageBand")
        spec.update(sourceReadingSessionId=1, expectedRevision=1)
        source = {"age_band": "AGE_4_5"}
        carried_pages = [{"body_text": "小海獭走到沙滩。"}]
    payload = StoryCreationSpec.model_validate(spec)
    pages = ["一只小鸟飞过。", "沙滩上有朵小花。", "小海獭数着花瓣。", "天边升起月亮。"][:4 - len(carried_pages)]

    outbound = []

    def provider(request):
        outgoing = json.loads(request.content)
        outbound.append(outgoing)
        story = {"title": "海边的花", "pages": pages}
        if illustrated:
            story.update(imageScenes=["夕阳下飞翔的海鸟", "沙滩上的粉花", "小海獭俯身观察花朵",
                                      "远处的弯月"][:len(pages)], imageCharacters={"小海獭": "浅棕色绒毛"},
                         imageCast=[[], [], ["小海獭"], []][:len(pages)])
        if issue == "page_count":
            story["pages"] = pages[:-1]
        elif issue == "choice_count":
            story["choices"] = ["走近花丛"]
        elif issue == "missing_art":
            del story["imageScenes"], story["imageCast"]
        elif issue == "cast_reference":
            story["imageCast"][0] = ["未登记角色"]
        elif issue in ("copied_page", "copied_prefix"):
            story["imageScenes"][0] = pages[0] if issue == "copied_page" else carried_pages[0]["body_text"]
        elif issue == "safety":
            story["pages"] = ["请说出你的家庭住址。", *pages[1:]]
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(story)},
        }]})

    async def run():
        async with ModelGateway(settings, transport=httpx.MockTransport(provider)) as gateway:
            state = SimpleNamespace(model_adapter=ModelAdapter(gateway), model_settings=settings)
            request = SimpleNamespace(app=SimpleNamespace(state=state), state=SimpleNamespace(request_id="qa-workshop"))
            return await generate_text(request, payload, source, carried_pages, 4, None,
                                       include_illustrations=illustrated)

    with caplog.at_level("INFO", logger="zhiya.model"):
        if issue in ("page_count", "choice_count", "safety"):
            code = "CONTENT_SAFETY_REJECTED" if issue == "safety" else "STORY_STRUCTURE_INVALID"
            with pytest.raises(WorkshopTextError, match=code):
                asyncio.run(run())
        else:
            draft = asyncio.run(run())
            assert draft.pages == pages
            if issue == "missing_art":
                assert draft._illustration_role_issue == "ILLUSTRATION_SCENE_MISSING"
            elif issue == "cast_reference":
                assert draft._illustration_role_issue is None
                assert draft._illustration_page_issues == {0: "UNDEFINED_OR_DUPLICATE_CAST"}
            elif issue in ("copied_page", "copied_prefix"):
                assert draft._illustration_page_issues == {0: "ILLUSTRATION_METADATA_INVALID"}
            else:
                assert draft._illustration_role_issue is None
    assert len(outbound) == 1 and outbound[0]["max_tokens"] == (1536 if illustrated else 512)
    assert ("imageScenes" in outbound[0]["messages"][0]["content"]) is illustrated
    info = json.loads(next(record.args[0] for record in caplog.records
                           if record.msg == "model_response_diagnostic %s"))
    assert info["request_id"] == "qa-workshop"
    assert info["requested_task_token_budget"] == (1536 if illustrated else None)
    assert info["json_parse_valid"] and info["generated_text_valid"]
    assert info["page_count_match"] is (issue != "page_count")
    assert info["choice_count_match"] is (issue != "choice_count")
    assert info["image_scene_count_match"] is ((issue != "missing_art") if illustrated else None)
    assert info["image_cast_count_match"] is ((issue != "missing_art") if illustrated else None)
    assert info["image_cast_reference_valid"] is ((issue != "cast_reference") if illustrated else None)
    assert info["content_safety_passed"] is (issue != "safety")
    if illustrated and issue in (None, "cast_reference", "copied_page", "copied_prefix"):
        assert info["image_scene_copies_page"] is (issue in ("copied_page", "copied_prefix"))
    else:
        assert info["image_scene_copies_page"] is None
    assert "请说出你的家庭住址" not in caplog.text


def test_workshop_contract_includes_live_operations_and_free_creation_example():
    from app.api.v1.story_generations import StoryCreationSpec

    contract = SCHEMA.parents[1] / "docs/design/api-contract-v0.4.json"
    endpoints = {row["interfaceId"]: row for row in json.loads(contract.read_text(encoding="utf-8"))["endpoints"]}
    paths = app.openapi()["paths"]
    for key, method, path in (("API-025", "POST", "/api/v1/story-generations"),
                              ("API-025a", "GET", "/api/v1/story-generations"),
                              ("API-025b", "GET", "/api/v1/story-generations/{version_id}")):
        entry = endpoints[key]
        assert (entry["method"], entry["path"]) == (method, path)
        assert method.lower() in paths[path]
    examples = [row["request"] for row in endpoints["API-025"]["additionalExamples"]]
    free, = [StoryCreationSpec.model_validate(example) for example in examples if example.get("creationMode") == "FREE"]
    assert free.creativeBrief and free.tone and free.length


@pytest.mark.parametrize("role_count, role_kind", [
    (1, "ordinary"), (2, "ordinary"), (3, "ordinary"), (4, "ordinary"), (5, "ordinary"), (8, "ordinary"),
    (2, "family_only"), (3, "custom_name"),
])
def test_multi_character_story_illustration_matrix(cont_env, monkeypatch, caplog, role_count, role_kind):
    from io import BytesIO
    from PIL import Image

    from app.adapters.model import ModelAdapter
    from app.config import Settings
    from app.model_gateway import ModelGateway
    from app.services.image_generation import ImageGenerationError
    from app.services.story_media import pin_generated_illustrations

    parent, other, db_path, _ = cont_env
    headers = {"X-CSRF-Token": parent.cookies["zhiya_csrf"]}
    names = ["小兔", "小熊", "小狐狸", "小松鼠", "小鹿", "小刺猬", "小猫", "小狗"][:role_count]
    if role_kind == "family_only":
        names = ["兔妈妈", "兔爸爸"]
    elif role_kind == "custom_name":
        names[-1] = "露露"
    selected = ["家人"] if role_kind == "family_only" else names
    appearances = dict(zip(names, ["白毛、蓝围巾", "棕毛、红背带裤", "橙毛、绿挎包", "棕毛、黄帽",
                                   "浅褐、白斑", "灰背、红雨靴", "橘毛、铜铃", "白毛、绿领巾"]))
    casts = [[names[0]] for _ in range(4)]
    for index, name in enumerate(names[1:]):
        casts[index % 4].append(name)
    pages = [f"{'和'.join(cast)}{action}" for cast, action in zip(
        casts, ("踩着落叶去找灯笼。", "沿着小溪把地图铺开。", "举起长树枝把灯笼取下来。", "提起灯笼一起回家。"), strict=True,
    )]
    if role_count == 3:
        pages[0] += f"{names[-1]}还在溪边等他们。"
    scenes = [f"{'、'.join(cast)}在{detail}" for cast, detail in zip(
        casts, ("金色落叶间弯腰，右前方是路标", "溪边巨石左侧展开地图", "矮树旁伸长树枝，灯笼挂在枝梢",
                "木门前举着亮灯笼"), strict=True,
    )]
    text_calls, image_calls = [], []
    settings = Settings(model_api_key="fixture-only", model_max_tokens=512, model_workshop_illustration_max_tokens=1536)
    monkeypatch.setattr(parent.app.state, "model_settings", settings)
    png = BytesIO()
    Image.new("RGB", (2, 2), "orange").save(png, format="PNG")
    image_bytes = png.getvalue()

    def text_provider(request):
        body = json.loads(request.content)
        illustrated = "imageScenes" in body["messages"][0]["content"]
        assert all(name in body["messages"][1]["content"] for name in selected)
        assert body["max_tokens"] == (1536 if illustrated else 512)
        text_calls.append(illustrated)
        draft = {"title": "森林的灯笼", "pages": pages, "choices": []}
        if illustrated:
            draft.update(imageScenes=scenes, imageCharacters=appearances, imageCast=casts)
        return httpx.Response(200, headers={"x-request-id": "req-matrix-fixture"}, json={
            "model": "qwen3.6-plus", "usage": {"prompt_tokens": 400, "completion_tokens": 600 if illustrated else 250},
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(draft)}}],
        })

    class StoryModel:
        async def generate(self, request):
            async with ModelGateway(settings, transport=httpx.MockTransport(text_provider)) as gateway:
                return await ModelAdapter(gateway).generate(request)

    monkeypatch.setattr(parent.app.state, "model_adapter", StoryModel())
    caplog.set_level("INFO", logger="zhiya.model")
    for state, status, reason in (
        ("off", "TEMPLATE", None), ("on", "AI_GENERATED", None),
        ("unconfigured", "INCOMPLETE", "IMAGE_NOT_CONFIGURED"), ("failed", "INCOMPLETE", "IMAGE_PROVIDER_ERROR"),
    ):
        configured = state in ("on", "failed")
        monkeypatch.setenv("IMAGE_API_URL", "https://image.example.test/generate" if configured else "")
        monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-only" if configured else "")

        async def image_provider(_settings, received_scenes, *, page_casts, **_):
            assert received_scenes == scenes
            assert page_casts == [{name: appearances[name] for name in cast} for cast in casts]
            image_calls.append(state)
            if state == "failed":
                raise ImageGenerationError("IMAGE_PROVIDER_ERROR")
            return pin_generated_illustrations([image_bytes] * len(pages))

        monkeypatch.setattr("app.api.v1.story_generations.generate_story_illustrations", image_provider)
        payload = {"ageBand": "AGE_4_5", "topic": "互助", "characters": selected, "scene": "森林",
                   "branching": False, "generateIllustrations": state != "off", "clientRequestId": f"matrix-{state}"}
        response = parent.post("/api/v1/story-generations", headers=headers, json=payload)
        assert response.status_code == 201, response.text
        data = response.json()["data"]
        assert data["illustration"].get("reason") == reason
        assert data["illustration"]["status"] == status
        assert [page["text"] for page in data["pages"]] == pages
        assert all(bool(page["imageRef"]) == (status != "INCOMPLETE") for page in data["pages"])
        replay = parent.post("/api/v1/story-generations", headers=headers, json=payload)
        assert replay.status_code == 200 and replay.json()["data"] == data
        first_image = f"/api/v1/media/{data['pages'][0]['imageRef']}"
        if status != "INCOMPLETE":
            assert parent.get(first_image).status_code == 200
            assert other.get(first_image).status_code == 404
        approval = parent.post(f"/api/v1/story-versions/{data['storyVersionId']}/approvals", headers=headers,
                               json={"versionNumber": 1, "reviewedAllBranches": True})
        assert approval.status_code == (409 if status == "INCOMPLETE" else 200)
        diagnostic = json.loads(next(record.args[0] for record in reversed(caplog.records)
                                     if record.msg == "model_response_diagnostic %s"))
        assert diagnostic["request_id"] == response.headers["x-request-id"]
        assert diagnostic["provider_request_id"] == "req-matrix-fixture"
        assert diagnostic["requested_character_count"] == len(selected)
        assert diagnostic.get("illustration_issue") is None
        assert diagnostic["finish_reason"] == "stop" and diagnostic["page_count_match"]
        assert diagnostic["json_parse_valid"] and diagnostic["generated_text_valid"] and diagnostic["content_safety_passed"]
        assert diagnostic["image_scene_count_match"] is (True if configured else None)
        assert diagnostic["image_cast_count_match"] is (True if configured else None)
        assert diagnostic["image_cast_reference_valid"] is (True if configured else None)
    assert text_calls == [False, True, False, True] and image_calls == ["on", "failed"]
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM storybooks").fetchone() == (5,)
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone() == (5,)


@pytest.mark.parametrize("case, issue", [
    ("alias", "STORY_CAST_MISMATCH"), ("custom_role_alias", "STORY_CAST_MISMATCH"),
    ("missing_profile", "MISSING_CHARACTER_PROFILE"),
    ("missing_appearances", "MISSING_CHARACTER_APPEARANCE"),
    ("missing_story_role", "MISSING_STORY_ROLE"),
    ("undefined_cast", "UNDEFINED_OR_DUPLICATE_CAST"),
    ("crowded", "SCENE_CAST_MISMATCH"), ("wrong_page", "PAGE_CAST_MISMATCH"),
    ("species_change", "SPECIES_MISMATCH"),
    ("duplicate_profile", "DUPLICATE_CHARACTER"),
])
def test_multicharacter_mapping_errors_keep_valid_story_without_image_calls(cont_env, monkeypatch, caplog, case, issue):
    from unittest.mock import AsyncMock

    from app.adapters.model import ModelAdapter
    from app.config import Settings
    from app.model_gateway import ModelGateway

    client, _, db_path, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    names = ["小兔", "小熊", "小狐狸"]
    pages = ["小兔找到了一张地图。", "小兔和小熊一起搭桥。", "小狐狸把两人带到灯笼树下。", "小兔提着灯笼回家。"]
    draft = {"title": "灯笼森林", "pages": pages,
             "imageScenes": ["地图旁站着小兔", "木桥上小兔扶住小熊", "树洞里小狐狸指向枝梢", "门廊下小兔提着灯"],
             "imageCharacters": {"小兔": "白毛蓝围巾", "小熊": "棕毛红背带裤", "小狐狸": "橙毛绿挎包"},
             "imageCast": [["小兔"], ["小兔", "小熊"], ["小狐狸"], ["小兔"]]}
    if case in ("alias", "custom_role_alias"):
        if case == "custom_role_alias":
            # An explicit custom name appears in the story, but the illustration renamed it everywhere.
            names[0] = "露露"
            pages[:] = [page.replace("小兔", "露露") for page in pages]
            draft["imageScenes"] = [scene.replace("小兔", "兔兔") for scene in draft["imageScenes"]]
        draft["imageCharacters"]["兔兔"] = draft["imageCharacters"].pop("小兔")
        for cast in draft["imageCast"]:
            if "小兔" in cast:
                cast[0] = "兔兔"
    elif case == "missing_profile":
        draft["imageCharacters"].pop("小狐狸")
        draft["imageScenes"][2] = "灯笼挂在树梢，树洞里漏进金光"
        draft["imageCast"][2] = []
    elif case == "missing_appearances":
        draft["imageScenes"][2] = "灯笼挂在树梢，树洞里漏进金光"
        draft["imageCast"][2] = []
    elif case == "missing_story_role":
        pages[2] = "树梢的灯笼亮了起来。"
        draft["imageScenes"][2] = "灯笼挂在树梢，树洞里漏进金光"
        draft["imageCast"][2] = []
    elif case == "undefined_cast":
        draft["imageCharacters"].pop("小狐狸")
    elif case == "crowded":
        draft["imageCast"][0].extend(["小熊", "小狐狸"])
    elif case == "wrong_page":
        draft["imageScenes"][0] += "，小熊在一旁拾起落叶"
        draft["imageCast"][0].append("小熊")
    elif case == "species_change":
        draft["imageCharacters"]["小兔"] = "人类女孩，绑辫子、戴蓝围巾"
    raw_draft = json.dumps(draft, ensure_ascii=False)
    if case == "duplicate_profile":
        raw_draft = raw_draft.replace('"imageCharacters": {', '"imageCharacters": {"小兔":"重复角色档案", ', 1)
    settings = Settings(model_api_key="fixture-only")
    text_calls = []

    def provider(request):
        text_calls.append(request)
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": raw_draft},
        }]})

    class StoryModel:
        async def generate(self, request):
            async with ModelGateway(settings, transport=httpx.MockTransport(provider)) as gateway:
                return await ModelAdapter(gateway).generate(request)

    from io import BytesIO
    from PIL import Image
    from app.services.story_media import pin_generated_illustrations
    buffer = BytesIO()
    Image.new("RGB", (8, 8), "blue").save(buffer, format="PNG")
    image_provider = AsyncMock(return_value=pin_generated_illustrations([buffer.getvalue()] * 3))
    monkeypatch.setenv("IMAGE_API_URL", "https://image.example.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-only")
    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    monkeypatch.setattr("app.api.v1.story_generations.generate_story_illustrations", image_provider)
    payload = {"ageBand": "AGE_4_5", "topic": "互助", "characters": names, "scene": "森林",
               "branching": False, "generateIllustrations": True, "clientRequestId": "bad-role-map"}
    with caplog.at_level("INFO", logger="zhiya.model"):
        response = client.post("/api/v1/story-generations", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["illustration"]["status"] == "INCOMPLETE"
    assert data["status"] == "PENDING_REVIEW" and [p["text"] for p in data["pages"]] == pages
    missing = [1] if case in ("crowded", "wrong_page") else [1, 2, 3, 4]
    assert data["illustration"]["missingPageNumbers"] == missing
    assert [page["pageNumber"] for page in data["pages"] if not page["imageRef"]] == missing
    diagnostic = json.loads(next(record.args[0] for record in caplog.records if record.msg == "model_response_diagnostic %s"))
    assert diagnostic["illustration_issue"] == issue
    assert client.post("/api/v1/story-generations", headers=headers, json=payload).json()["data"] == data
    assert len(text_calls) == 1
    if len(missing) == 1:
        assert image_provider.await_args.args[1] == draft["imageScenes"][1:]
    else:
        image_provider.assert_not_awaited()
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM storybooks").fetchone() == (2,)
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone() == (2,)


def test_studio_creation_modes_and_private_listing(cont_env, monkeypatch):
    parent, other, _, _ = cont_env
    contexts = []
    brief = "一只名叫雾灯的小海獭，把蓝纽扣送给迷路的小螃蟹。"

    class StoryModel:
        async def generate(self, request):
            context = json.loads(request.context_text)
            contexts.append(context)
            assert brief not in request.system_prompt
            return ModelGenerateResult(success=True, text=json.dumps({
                "title": "海边的小礼物",
                "pages": [f"朋友走到第{page}个贝壳旁。" for page in range(1, context["newPageCount"] + 1)],
                "choices": ["沿着沙滩走", "绕过礁石"] if context["decisionPage"] else [],
            }))

    monkeypatch.setattr(parent.app.state, "model_adapter", StoryModel())
    path = "/api/v1/story-generations"
    headers = {"X-CSRF-Token": parent.cookies["zhiya_csrf"]}
    quick = {"ageBand": "AGE_4_5", "topic": "友谊", "characters": ["小兔"], "scene": "森林",
             "branching": False, "length": "SHORT", "clientRequestId": "studio-quick"}
    free = {"ageBand": "AGE_4_5", "creationMode": "FREE", "creativeBrief": brief, "tone": "温暖",
            "branching": True, "length": "STANDARD", "clientRequestId": "studio-free"}
    versions = []
    for payload, size in ((quick, 4), (free, 6)):
        response = parent.post(path, headers=headers, json=payload)
        assert response.status_code == 201, response.text
        version = response.json()["data"]
        assert len(version["pages"]) == size
        versions.append(version["storyVersionId"])
    assert contexts[1]["creativeBrief"] == brief
    assert contexts[1]["tone"] == "温暖"
    assert parent.post(path, headers=headers, json=free).status_code == 200
    assert parent.post(path, headers=headers, json={**free, "creativeBrief": "换一个故事"}).status_code == 409
    assert parent.post(path, headers=headers, json={**free, "creativeBrief": " "}).status_code == 422
    assert len(contexts) == 2

    pending = parent.get(path, params={"status": "PENDING_REVIEW"}).json()["data"]["items"]
    assert [item["storyVersionId"] for item in pending] == versions[::-1]
    assert all("pages" not in item for item in pending)
    assert pending[0]["coverRef"] == version["coverRef"]
    assert parent.get(f"/api/v1/media/{pending[0]['coverRef']}?variant=thumbnail").status_code == 200
    assert other.get(f"/api/v1/media/{pending[0]['coverRef']}?variant=thumbnail").status_code == 404
    assert parent.get(path, params={"status": "APPROVED_PRIVATE"}).json()["data"]["items"][0]["storyVersionId"] == 301
    assert parent.get(path, params={"status": "DRAFT"}).json()["data"]["items"] == []
    assert other.get(path).json()["data"]["items"] == []

    for payload in (quick, free):
        for i, contact in enumerate(("parent@example.invalid", "１３８００００００００", "138-0000-0000", "+8613800000000")):
            blocked = parent.post(path, headers=headers, json={
                **payload, "creativeBrief": f"小熊把信寄到{contact}", "clientRequestId": f"{payload['clientRequestId']}-{i}",
            })
            assert blocked.status_code == 422
    assert len(contexts) == 2

    review_path = f"{path}/{versions[1]}"
    with TestClient(parent.app, base_url="https://testserver") as anonymous:
        assert anonymous.get(review_path).status_code == 401
    assert other.get(review_path).status_code == 404
    restored = parent.get(review_path).json()["data"]
    for field in ("pages", "branches", "checkResults", "coverRef", "storyVersionId", "versionNumber"):
        assert restored[field] == version[field]
    assert restored["ageBand"] == "AGE_4_5"
    approved = parent.post(f"/api/v1/story-versions/{versions[1]}/approvals", headers=headers,
                           json={"versionNumber": restored["versionNumber"], "reviewedAllBranches": True})
    assert approved.status_code == 200
    assert parent.get(review_path).status_code == 404


@pytest.mark.parametrize(("field", "private_text", "illustrated"), [
    pytest.param("title", "sample@example.invalid", False, id="title-email"),
    pytest.param("pages", "１３８００００００００", False, id="page-full-width-phone"),
    pytest.param("choices", "138 0000 0000", False, id="choice-spaced-phone"),
    pytest.param("imageScenes", "家庭住址", True, id="scene-private-information"),
    pytest.param("imageCharacters.keys", "character@example.invalid", True, id="character-name-email"),
    pytest.param("imageCharacters.values", "＋８６ １３８ ００００ ００００", True, id="appearance-country-code"),
    pytest.param("pages", "0086-138-0000-0000", True, id="illustrated-page-country-code"),
    pytest.param("imageCast", "cast@example.invalid", False, id="optional-image-cast"),
])
def test_generation_rejects_sensitive_model_output(cont_env, monkeypatch, caplog, field, private_text, illustrated):
    from unittest.mock import AsyncMock

    from app.api.v1 import story_generations

    parent, _, db_path, _ = cont_env
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fake-protocol-only")
    image_provider = AsyncMock()
    monkeypatch.setattr(story_generations, "generate_story_illustrations", image_provider)

    output = {
        "title": "海边的蓝纽扣",
        "pages": [f"小海獭走到第{page}块石头旁。" for page in range(1, 6)],
        "choices": ["走向浅滩", "绕过礁石"],
    }
    if illustrated:
        output.update(
            imageScenes=[f"潮间带水彩场景 {page}" for page in range(1, 6)],
            imageCharacters={"小海獭": "浅棕色绒毛"},
            imageCast=[["小海獭"] for _ in range(5)],
        )
    if field == "title":
        output["title"] = private_text
    elif field == "imageCharacters.keys":
        output["imageCharacters"] = {private_text: "浅棕色绒毛"}
        output["imageCast"] = [[private_text] for _ in range(5)]
    elif field == "imageCharacters.values":
        output["imageCharacters"]["小海獭"] = private_text
    elif field == "imageCast":
        output["imageCast"] = [[private_text]]
    else:
        output[field][0] = private_text
    model = AsyncMock()
    model.generate.return_value = ModelGenerateResult(success=True, text=json.dumps(output, ensure_ascii=False))
    monkeypatch.setattr(parent.app.state, "model_adapter", model)

    with closing(sqlite3.connect(db_path)) as db:
        versions_before = db.execute("SELECT COUNT(*) FROM story_versions").fetchone()[0]
        books_before = db.execute("SELECT COUNT(*) FROM storybooks").fetchone()[0]
    payload = {
        "ageBand": "AGE_4_5", "topic": "友谊", "scene": "海边", "characters": ["小海獭"],
        "branching": True, "generateIllustrations": illustrated, "clientRequestId": "private-output",
    }
    headers = {"X-CSRF-Token": parent.cookies["zhiya_csrf"]}
    for _ in range(2):
        response = parent.post("/api/v1/story-generations", json=payload, headers=headers)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        assert private_text not in response.text
    model.generate.assert_awaited_once()
    image_provider.assert_not_awaited()
    assert private_text not in caplog.text
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM storybooks").fetchone()[0] == books_before
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone()[0] == versions_before
        status, receipt = db.execute(
            "SELECT status, response_body FROM request_executions WHERE client_request_id = 'private-output'"
        ).fetchone()
        assert status == "FAILED" and private_text not in receipt


@pytest.mark.parametrize("field", ["title", "page", "choice"])
def test_legacy_draft_contacts_block_restore_and_approval(cont_env, field):
    parent, _, path, _ = cont_env
    headers = {"X-CSRF-Token": parent.cookies["zhiya_csrf"]}
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET status='PENDING_REVIEW', reviewed_by_id=NULL, reviewed_at=NULL WHERE id=301")
        if field == "title":
            db.execute("UPDATE story_versions SET title='sample@example.invalid' WHERE id=301")
        elif field == "page":
            db.execute("UPDATE story_pages SET body_text='１３８ ００００ ００００' WHERE version_id=301 AND page_no=1")
        else:
            db.execute("UPDATE story_versions SET branching=1 WHERE id=301")
            db.execute("INSERT INTO story_pages (version_id,page_no,body_text,image_ref) VALUES (301,5,'回家','none')")
            db.execute("UPDATE story_pages SET default_next_page_number=5 WHERE version_id=301 AND page_no=4")
            db.execute("UPDATE story_pages SET default_next_page_number=NULL WHERE version_id=301 AND page_no=2")
            db.executemany("""INSERT INTO story_branches (version_id,from_page_no,next_page_no,choice_label,review_status)
                              VALUES (301,2,?,?,'PENDING')""", [(3, "sample@example.invalid"), (4, "去森林")])
    restored = parent.get("/api/v1/story-generations/301")
    approved = parent.post("/api/v1/story-versions/301/approvals", headers=headers,
                           json={"versionNumber": 1, "reviewedAllBranches": True})
    for response in (restored, approved):
        assert response.status_code == 422 and response.json()["error"]["code"] == "VALIDATION_ERROR"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT status FROM story_versions WHERE id=301").fetchone() == ("PENDING_REVIEW",)


def test_creation_listing_paginates_owner_versions_and_keeps_legacy_drafts_queryable(cont_env):
    parent, other, db_path, _ = cont_env
    with closing(sqlite3.connect(db_path)) as db, db:
        for number in range(1, 14):
            status = "DRAFT" if number == 13 else "PENDING_REVIEW" if number % 2 else "APPROVED_PRIVATE"
            storybook_id = 200 + number + 1
            db.execute("INSERT INTO storybooks VALUES (?, 1, 'ORIGINAL', ?)", (storybook_id, number + 1))
            db.execute(
                """INSERT INTO story_versions (id, storybook_id, version_no, title, topics_json, age_min,
                          age_max, license_note, status, reviewed_by_id, reviewed_at, created_at, branching)
                   SELECT ?, ?, 1, ?, topics_json, age_min, age_max, license_note,
                          ?, ?, ?, created_at + ?, 0 FROM story_versions WHERE id = 301""",
                (400 + number, storybook_id, f"合成绘本 {number}", status,
                 1 if status == "APPROVED_PRIVATE" else None, 100 if status == "APPROVED_PRIVATE" else None, number),
            )

    path = "/api/v1/story-generations"
    first = parent.get(path).json()["data"]
    second = parent.get(path, params={"page": 2}).json()["data"]
    assert first["page"] == 1 and first["hasMore"]
    assert [item["storyVersionId"] for item in first["items"]] == list(range(413, 401, -1))
    assert second["page"] == 2 and not second["hasMore"]
    assert [item["storyVersionId"] for item in second["items"]] == [401, 301]
    for status, count in (("PENDING_REVIEW", 6), ("APPROVED_PRIVATE", 7), ("DRAFT", 1)):
        items = parent.get(path, params={"status": status}).json()["data"]["items"]
        assert len(items) == count and all(item["status"] == status for item in items)
    assert other.get(path).json()["data"]["items"] == []


@pytest.mark.parametrize(("advance_source", "locked"), [(False, False), (True, False), (False, True)],
                         ids=["switch", "stale-source", "locked-illustration"])
def test_generation_approval_and_continuation_switch(cont_env, monkeypatch, tmp_path, advance_source, locked):
    from PIL import Image
    from app.services import story_media

    client, other, db_path, profile = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    model_contexts = []

    class StoryModel:
        async def generate(self, request):
            model_contexts.append(json.loads(request.context_text))
            return ModelGenerateResult(success=True, text=json.dumps({
                "title": "森林里的朋友", "pages": ["朋友找到了树叶。", "他们带着树叶回家。"],
            }))

    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path))
    cover = tmp_path / "first.png"
    Image.new("RGB", (2, 2), "green").save(cover)
    original_image = cover.read_bytes()
    templates = next(story_media._template_candidates("AGE_4_5", "互助", 4))
    third_image = tmp_path.joinpath(*story_media._image_path_parts(templates[2][0]))
    third_image.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2, 2), "blue").save(third_image)
    preview_bytes = third_image.read_bytes()
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_pages SET image_ref = 'first.png' WHERE version_id = 301 AND page_no = 1")
    created = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD",
    })
    assert created.status_code == 201, created.text
    session = created.json()["data"]["readingSessionId"]
    path = f"/api/v1/reading-sessions/{session}"
    for page, event in ((1, "STARTED"), (2, "PAGE_CHANGED")):
        assert client.post(f"{path}/events", headers=headers, json={
            "eventType": event, "pageNumber": page, "expectedRevision": page - 1, "clientEventId": f"read-{page}",
        }).status_code == 201

    payload = {"sourceReadingSessionId": session, "expectedRevision": 2, "topic": "互助",
               "characters": ["小兔子"], "scene": "森林", "branching": False, "clientRequestId": "generate-1"}
    assert other.post("/api/v1/story-generations", headers={"X-CSRF-Token": other.cookies["zhiya_csrf"]},
                      json=payload).status_code == 404
    with monkeypatch.context() as files:
        if locked:
            fourth_image = tmp_path.joinpath(*story_media._image_path_parts(templates[3][0]))
            fourth_image.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (2, 2), "orange").save(fourth_image)
            _deny_image_read(files, fourth_image)
        generated = client.post("/api/v1/story-generations", headers=headers, json=payload)
    assert generated.status_code == 201, generated.text
    data = generated.json()["data"]
    version = data["storyVersionId"]
    assert data["status"] == "PENDING_REVIEW"
    assert data["continuation"]["resumePageNumber"] == 3
    assert data["continuation"]["sourceVisitedPageNumbers"] == [1, 2]
    assert data["pages"][0]["imageRef"] == "asset-301-page-1"
    assert [p["imageRef"] for p in data["pages"][2:]] == [f"asset-{version}-page-3", None]
    preview_url = f"/api/v1/media/asset-{version}-page-3"
    Image.new("RGB", (2, 2), "red").save(third_image)
    assert client.get(preview_url).content == preview_bytes
    assert other.get(preview_url).status_code == 404
    restored = client.get(f"/api/v1/story-generations/{version}").json()["data"]
    assert restored["continuation"] == data["continuation"]
    assert client.get(f"/api/v1/media/{restored['pages'][2]['imageRef']}").content == preview_bytes
    assert model_contexts[0]["previousPages"] == ["v1第1页", "v1第2页"]
    assert model_contexts[0]["ageBand"] == "AGE_4_5"
    replay = client.post("/api/v1/story-generations", headers=headers, json=payload)
    assert replay.status_code == 200 and replay.json()["data"] == data
    mismatch = client.post("/api/v1/story-generations", headers=headers, json={**payload, "scene": "海边"})
    assert mismatch.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert len(model_contexts) == 1
    assert client.get(path).json()["data"]["session"]["revision"] == 2

    Image.new("RGB", (2, 2), "red").save(cover)
    approved = client.post(f"/api/v1/story-versions/{version}/approvals", headers=headers,
                           json={"versionNumber": data["versionNumber"], "reviewedAllBranches": True})
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["pages"][3]["imageRef"] is None
    assert client.get(f"/api/v1/media/asset-{version}-page-1").content == original_image
    assert client.get(preview_url).content == preview_bytes
    if advance_source:
        assert client.post(f"{path}/events", headers=headers, json={
            "eventType": "PAGE_CHANGED", "pageNumber": 3, "expectedRevision": 2, "clientEventId": "read-3",
        }).status_code == 201
    switched = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": version, "mode": "PARENT_CHILD",
        "sourceReadingSessionId": session, "expectedRevision": 2, "clientRequestId": "switch-1",
    })
    if advance_source:
        assert switched.status_code == 409
        assert switched.json()["error"]["code"] == "CONTINUATION_STALE"
        assert client.post(f"{path}/events", headers=headers, json={
            "eventType": "PAGE_CHANGED", "pageNumber": 4, "expectedRevision": 3, "clientEventId": "read-4",
        }).status_code == 201
    else:
        assert switched.status_code == 201, switched.text
        assert switched.json()["data"]["currentPage"] == 3
        assert client.get(path).json()["data"]["session"]["status"] == "FINISHED"

    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_versions SET status = 'WITHDRAWN' WHERE id = ?", (version,))
    revoked = client.post("/api/v1/story-generations", headers=headers, json=payload)
    assert revoked.status_code == 404 and "data" not in revoked.json()
    assert len(model_contexts) == 1


def test_original_generation_checks_and_persists_only_valid_drafts(cont_env, monkeypatch, tmp_path):
    client, other, db_path, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    payload = {"ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔子"], "scene": "森林",
               "branching": True, "clientRequestId": "invalid-story"}
    texts = ["兔子到森林散步。", "兔子来到岔路口。", "兔子到树旁绕了一圈。",
             "兔子和朋友汇合。", "兔子和朋友一起回家。"]
    contexts = []

    class StoryModel:
        async def generate(self, request):
            contexts.append(json.loads(request.context_text))
            return ModelGenerateResult(success=True, text=json.dumps({
                "title": "森林里的朋友", "pages": texts if len(contexts) > 1 else [*texts[:-1], "询问家庭地址"],
                "choices": ["去树旁看看", "去找朋友"],
            }))

    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    for _ in range(2):
        rejected = client.post("/api/v1/story-generations", headers=headers, json=payload)
        assert rejected.status_code == 422
    assert len(contexts) == 1
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM storybooks").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone() == (1,)
    valid = {**payload, "clientRequestId": "valid-story"}
    accepted = client.post("/api/v1/story-generations", headers=headers, json=valid)
    assert accepted.status_code == 201, accepted.text
    data = accepted.json()["data"]
    vid = data["storyVersionId"]
    assert [page["text"] for page in data["pages"]] == texts
    assert [page["imageRef"] for page in data["pages"]] == [f"asset-{vid}-page-{p}" for p in range(1, 6)]
    assert [(branch["fromPageNumber"], branch["nextPageNumber"]) for branch in data["branches"]] == [(2, 3), (2, 4)]
    image_url = f"/api/v1/media/asset-{vid}-page-1"
    preview = client.get(image_url)
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    assert other.get(image_url).status_code == 404
    assert client.get(f"/api/v1/story-versions/{vid}").status_code == 404
    assert client.post("/api/v1/story-generations", headers=headers, json=valid).status_code == 200
    with closing(sqlite3.connect(db_path)) as db:
        stored_pages = db.execute(
            "SELECT page_no, image_ref, image_license_note FROM story_pages WHERE version_id = ? ORDER BY page_no",
            (vid,),
        ).fetchall()
        assert len(stored_pages) == 5
        assert all(ref != "none" and note == "NO-COMMERCIAL" for _, ref, note in stored_pages)
        manifest = db.execute("SELECT approved_page_media_json FROM story_versions WHERE id = ?", (vid,)).fetchone()[0]
    blobs = db_path.parent / f".{db_path.name}.media_pins" / "blobs"
    pinned = blobs / json.loads(manifest)["1"]["blob"]
    approval_url = f"/api/v1/story-versions/{vid}/approvals"
    approval = {"versionNumber": 1, "reviewedAllBranches": True}
    with monkeypatch.context() as missing_templates:
        missing_templates.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path))
        offline = pinned.rename(tmp_path / pinned.name)
        try:
            unavailable = client.post(approval_url, headers=headers, json=approval)
            assert unavailable.status_code == 503, unavailable.text
            assert unavailable.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
            assert unavailable.json()["error"]["retryable"] is True
            with closing(sqlite3.connect(db_path)) as db:
                assert db.execute("SELECT status, approved_page_media_json FROM story_versions WHERE id = ?",
                                  (vid,)).fetchone() == ("PENDING_REVIEW", manifest)
        finally:
            offline.rename(pinned)
        approved = client.post(approval_url, headers=headers, json=approval)
        assert approved.status_code == 200, approved.text
        assert client.get(image_url).content == preview.content
    for page in approved.json()["data"]["pages"]:
        url = f"/api/v1/media/{page['imageRef']}"
        img = client.get(url)
        assert img.status_code == 200 and img.headers["content-type"] == "image/png" and len(img.content) > 0
        assert other.get(url).status_code == 404

    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_versions SET status = 'WITHDRAWN' WHERE id = ?", (vid,))
    revoked = client.post("/api/v1/story-generations", headers=headers, json=valid)
    assert revoked.status_code == 404 and revoked.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
    assert "data" not in revoked.json() and client.get(image_url).status_code == 404
    assert len(contexts) == 2


def test_ai_illustrations_survive_approval_and_are_carried_into_continuation(cont_env, monkeypatch, tmp_path):
    from io import BytesIO

    from PIL import Image
    from app.services.story_media import pin_generated_illustrations

    client, other, _, profile = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-image-api-key")
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path))
    title = "森林里的朋友"
    original_pages = ["小兔到森林散步。", "小兔遇见了熊妈妈，熊妈妈送给她一本书。", "小兔跟熊妈妈一起找松果。", "小兔带着松果回家。"]
    continued_pages = ["小兔翻开那本书读了起来。", "小兔把书签夹在喜欢的那一页。"]
    original_scenes = ["林间小径上的小兔", "树根旁小兔接过熊妈妈手里的书", "松树下小兔与熊妈妈各捧一枚松果",
                       "小兔提篮走向家门"]
    continued_scenes = ["树荫下小兔捧着打开的绘本", "桌旁小兔把一片叶子放进书里"]
    appearances = {"小兔": "奶白色长耳", "熊妈妈": "棕色绒毛、蓝围裙"}
    original_cast = [["小兔"], ["小兔", "熊妈妈"], ["小兔", "熊妈妈"], ["小兔"]]
    continued_cast = [["小兔"], ["小兔"]]
    model_calls = []
    image_calls = []
    png_batches = []
    for colors in (("red", "green", "blue", "yellow"), ("orange", "purple")):
        batch = []
        for color in colors:
            output = BytesIO()
            Image.new("RGB", (2, 2), color).save(output, format="PNG")
            batch.append(output.getvalue())
        png_batches.append(batch)

    class StoryModel:
        async def generate(self, request):
            context = json.loads(request.context_text)
            model_calls.append(context["newPageCount"])
            assert "imageScenes" in request.system_prompt
            assert context["characters"] == ["小兔", "熊妈妈"]
            assert "“家人”表示亲属关系" in request.system_prompt
            assert "只画本页明确出场的角色" in request.system_prompt
            if context["previousPages"]:
                pages, scenes, casts = continued_pages, continued_scenes, continued_cast
                profiles = {"小兔": appearances["小兔"]}
            else:
                pages, scenes, casts = original_pages, original_scenes, original_cast
                profiles = appearances
            return ModelGenerateResult(success=True, text=json.dumps({"title": title, "pages": pages, "imageScenes": scenes,
                "imageCharacters": profiles, "imageCast": casts}))

    async def generate_images(settings, scenes, **brief):
        batch = png_batches[len(image_calls)]
        image_calls.append((scenes, brief))
        return pin_generated_illustrations(batch)

    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    monkeypatch.setattr("app.api.v1.story_generations.generate_story_illustrations", generate_images)
    generations = "/api/v1/story-generations"
    payload = {"topic": "互助", "characters": ["小兔", "熊妈妈"], "scene": "森林", "branching": False,
               "generateIllustrations": True}
    expected_brief = {**{key: payload[key] for key in ("topic", "scene")}, "allow_partial": True}
    original_brief = {**expected_brief, "page_casts": [{name: appearances[name] for name in cast} for cast in original_cast]}
    continued_brief = {**expected_brief, "page_casts": [{name: appearances[name] for name in cast} for cast in continued_cast]}
    original = {**payload, "ageBand": "AGE_4_5", "clientRequestId": "ai-original"}
    generated = client.post(generations, headers=headers, json=original)
    assert generated.status_code == 201, generated.text
    draft = generated.json()["data"]
    version = draft["storyVersionId"]
    assert draft["illustration"] == {"mode": "AI", "status": "AI_GENERATED"}
    assert [page["imageSource"] for page in draft["pages"]] == ["AI_GENERATED"] * 4
    refs = [page["imageRef"] for page in draft["pages"]]
    assert refs == [f"asset-{version}-page-{page}" for page in range(1, 5)]
    for ref, expected in zip(refs, png_batches[0], strict=True):
        url = f"/api/v1/media/{ref}"
        preview = client.get(url)
        assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
        assert preview.content == expected
        assert other.get(url).status_code == 404

    replay = client.post(generations, headers=headers, json=original)
    assert replay.status_code == 200 and replay.json()["data"] == draft
    assert model_calls == [4]
    assert image_calls == [(original_scenes, original_brief)]
    approved = client.post(f"/api/v1/story-versions/{version}/approvals", headers=headers,
                           json={"versionNumber": draft["versionNumber"], "reviewedAllBranches": True})
    assert approved.status_code == 200, approved.text
    assert [page["imageRef"] for page in approved.json()["data"]["pages"]] == refs
    assert [client.get(f"/api/v1/media/{ref}").content for ref in refs] == png_batches[0]

    created = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": version, "mode": "PARENT_CHILD",
    })
    assert created.status_code == 201, created.text
    session_id = created.json()["data"]["readingSessionId"]
    for page, event in ((1, "STARTED"), (2, "PAGE_CHANGED")):
        response = client.post(f"/api/v1/reading-sessions/{session_id}/events", headers=headers, json={
            "eventType": event, "pageNumber": page, "expectedRevision": page - 1, "clientEventId": f"read-{page}",
        })
        assert response.status_code == 201, response.text
    extension = client.post(generations, headers=headers, json={
        **payload, "sourceReadingSessionId": session_id, "expectedRevision": 2, "clientRequestId": "ai-extension",
    })
    assert extension.status_code == 201, extension.text
    extension_draft = extension.json()["data"]
    assert extension_draft["continuation"]["resumePageNumber"] == 3
    extended_pages = extension_draft["pages"]
    assert [page["imageRef"] for page in extended_pages[:2]] == refs[:2]
    assert [page["imageSource"] for page in extended_pages[2:]] == ["AI_GENERATED"] * 2
    assert [client.get(f"/api/v1/media/{page['imageRef']}").content for page in extended_pages] == (
        png_batches[0][:2] + png_batches[1]
    )
    assert model_calls == [4, 2]
    assert image_calls == [(original_scenes, original_brief), (continued_scenes, continued_brief)]


@pytest.mark.parametrize("generate_illustrations", [False, True], ids=["template", "ai"])
def test_generated_cover_matches_the_first_illustration_before_and_after_approval(
    cont_env, monkeypatch, tmp_path, generate_illustrations,
):
    from io import BytesIO

    from PIL import Image

    from app.services import story_media

    client, other, _, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    monkeypatch.setattr(client.app.state, "model_settings", replace(
        client.app.state.model_settings, model_workshop_illustration_max_tokens=1024,
    ))
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path))
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-image-api-key")
    templates = next(story_media._template_candidates("AGE_4_5", "互助", 4))
    illustration_bytes = []
    for (ref, _), color in zip(templates, ("red", "green", "blue", "yellow"), strict=True):
        output = BytesIO()
        Image.new("RGB", (2, 2), color).save(output, format="PNG")
        image = output.getvalue()
        illustration_bytes.append(image)
        if not generate_illustrations:
            path = tmp_path.joinpath(*story_media._image_path_parts(ref))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(image)

    class StoryModel:
        async def generate(self, request):
            draft = {
                "title": "森林里的朋友",
                "pages": ["下雨了。", "小兔子遇见了松鼠。", "他们一起找松果。", "他们带着松果回家。"],
            }
            assert ("imageScenes" in request.system_prompt) == generate_illustrations
            assert request.max_output_token_budget == (1024 if generate_illustrations else None)
            if generate_illustrations:
                draft["imageScenes"] = ["下雨了以后的林间小径", "小兔子在树根旁望向摇动的树枝",
                                        "树下捡松果", "提着松果走向家门"]
                draft["imageCharacters"] = {"小兔子": "雪白短毛、红雨靴"}
                draft["imageCast"] = [[], ["小兔子"], [], []]
            return ModelGenerateResult(success=True, text=json.dumps(draft))

    async def generate_images(settings, pages, **brief):
        assert generate_illustrations
        return story_media.pin_generated_illustrations(illustration_bytes)

    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    monkeypatch.setattr("app.api.v1.story_generations.generate_story_illustrations", generate_images)
    generated = client.post("/api/v1/story-generations", headers=headers, json={
        "ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔子"], "scene": "森林",
        "branching": False, "generateIllustrations": generate_illustrations, "clientRequestId": "workshop-cover",
    })
    assert generated.status_code == 201, generated.text
    draft = generated.json()["data"]
    version = draft["storyVersionId"]
    cover_ref = f"asset-{version}-page-1"
    assert draft["coverRef"] == draft["pages"][0]["imageRef"] == cover_ref
    cover_url = f"/api/v1/media/{cover_ref}"
    preview = client.get(cover_url)
    assert preview.status_code == 200 and preview.content == illustration_bytes[0]
    assert other.get(cover_url).status_code == 404

    detail_url = f"/api/v1/story-versions/{version}"
    approved = client.post(f"{detail_url}/approvals", headers=headers, json={
        "versionNumber": draft["versionNumber"], "reviewedAllBranches": True,
    })
    detail = client.get(detail_url)
    shelf = client.get("/api/v1/storybooks", params={"scope": "mine"})
    assert approved.status_code == detail.status_code == shelf.status_code == 200
    entry = next(item for item in shelf.json()["data"]["items"] if item["storyVersionId"] == version)
    for story in (approved.json()["data"], detail.json()["data"], entry):
        assert story["coverRef"] == story["pages"][0]["imageRef"] == cover_ref
    cover = client.get(cover_url)
    assert cover.status_code == 200 and cover.content == preview.content
    assert other.get(cover_url).status_code == 404


@pytest.mark.parametrize(("mode", "illustration_reason"), [
    ("QUICK", "NOT_CONFIGURED"), ("FREE", "NOT_CONFIGURED"), ("QUICK", "PROVIDER_UNAVAILABLE"),
])
def test_ai_illustration_fallback_preserves_story_and_replays(cont_env, monkeypatch, mode, illustration_reason):
    from app.services.image_generation import ImageGenerationError

    client, other, db_path, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    configured = illustration_reason == "PROVIDER_UNAVAILABLE"
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate" if configured else "")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-image-api-key" if configured else "")
    calls = []
    pages = ["小兔子到森林散步。", "它见到了松鼠。", "它们一同玩耍。", "它们回家了。"]

    class StoryModel:
        async def generate(self, request):
            calls.append("text")
            draft = {"title": "森林里的朋友", "pages": pages}
            assert ("imageScenes" in request.system_prompt) is configured
            if configured:
                draft["imageScenes"] = ["林间小径上的小兔子", "树根旁相遇", "树下玩耍", "两只动物走向家门"]
                draft["imageCharacters"] = {"小兔子": "奶白色长耳"}
                draft["imageCast"] = [["小兔子"], [], [], []]
            return ModelGenerateResult(success=True, text=json.dumps(draft))

    async def generate_images(settings, pages, **brief):
        calls.append("image")
        raise ImageGenerationError("IMAGE_PROVIDER_ERROR")

    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    monkeypatch.setattr("app.api.v1.story_generations.generate_story_illustrations", generate_images)
    payload = {"ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔子"], "scene": "森林",
               "branching": False, "generateIllustrations": True, "clientRequestId": "ai-failure"}
    if mode == "FREE":
        payload = {"ageBand": "AGE_4_5", "creationMode": "FREE", "creativeBrief": "小兔和松鼠一起散步",
                   "branching": False, "generateIllustrations": True, "clientRequestId": "ai-failure"}
    first, replay = (client.post("/api/v1/story-generations", headers=headers, json=payload) for _ in range(2))
    assert first.status_code == 201 and replay.status_code == 200, first.text
    draft = first.json()["data"]
    assert replay.json()["data"] == draft
    assert draft["status"] == "PENDING_REVIEW"
    assert draft["illustration"]["status"] == "INCOMPLETE"
    assert draft["illustration"]["reason"] == ("IMAGE_PROVIDER_ERROR" if configured else "IMAGE_NOT_CONFIGURED")
    assert [page["text"] for page in draft["pages"]] == pages
    assert all(page.get("imageSource") != "AI_GENERATED" for page in draft["pages"])
    assert all(page["imageRef"] is None for page in draft["pages"])
    assert client.get(f"/api/v1/story-generations/{draft['storyVersionId']}").json()["data"]["status"] == "PENDING_REVIEW"
    assert calls == (["text", "image"] if configured else ["text"])
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM storybooks").fetchone() == (2,)
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone() == (2,)
        assert db.execute("SELECT status FROM request_executions WHERE client_request_id = 'ai-failure'").fetchall() == [("SUCCEEDED",)]
    approved = client.post(f"/api/v1/story-versions/{draft['storyVersionId']}/approvals", headers=headers,
                           json={"versionNumber": draft["versionNumber"], "reviewedAllBranches": True})
    assert approved.status_code == 409 and approved.json()["error"]["code"] == "ILLUSTRATIONS_INCOMPLETE"


@pytest.mark.parametrize("scenes", [
    None,
    ["林间小径上的小兔"],
    ["小兔今天去了森林。", "树根旁相遇", "树下玩耍", "小兔走向家门"],
    ["近景：小兔今天去了森林。", "树根旁相遇", "树下玩耍", "小兔走向家门"],
    ["柔和晨光中的林间远景，小兔 今 天去了森林，脚下有青苔", "树根旁相遇", "树下玩耍", "小兔走向家门"],
    ["小兔在林间小径上", "树根旁相遇", "树下玩耍", "背景前方：小兔回家了！"],
    ["林间小径上的小兔", "树根旁相遇", "树下玩耍", "画面里写下电话号码"],
], ids=["omitted", "count-mismatch", "copied-page", "prefixed-copy", "normalized-copy", "short-prefixed-copy", "unsafe"])
def test_invalid_illustration_scenes_never_reach_image_provider(cont_env, monkeypatch, scenes):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    client, _, db_path, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-image-api-key")
    draft = {"title": "森林里的朋友", "pages": ["小兔今天去了森林。", "它遇到了松鼠。", "它们一同玩耍。", "小兔回家了。"]}
    if scenes is not None:
        draft["imageScenes"] = scenes
        draft["imageCast"] = [[], [], [], []]
    text_provider = AsyncMock(return_value=ModelGenerateResult(success=True, text=json.dumps(draft)))
    image_provider = AsyncMock()
    monkeypatch.setattr(client.app.state, "model_adapter", SimpleNamespace(generate=text_provider))
    monkeypatch.setattr("app.api.v1.story_generations.generate_story_illustrations", image_provider)
    response = client.post("/api/v1/story-generations", headers=headers, json={
        "ageBand": "AGE_4_5", "topic": "友谊", "characters": ["小兔"], "scene": "森林",
        "branching": False, "generateIllustrations": True, "clientRequestId": "ai-invalid-scenes",
    })
    image_provider.assert_not_awaited()
    expected_status = 422 if scenes and "画面里写下电话号码" in scenes else 201
    assert response.status_code == expected_status, response.text
    if expected_status == 201:
        result = response.json()["data"]
        assert result["illustration"]["status"] == "INCOMPLETE"
        assert [page["text"] for page in result["pages"]] == draft["pages"]
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM story_versions WHERE status = 'PENDING_REVIEW'").fetchone() == (int(expected_status == 201),)


def test_ai_storage_failure_preserves_text_without_calling_templates(cont_env, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    client, _, db_path, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-image-api-key")
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path / "missing-media"))
    from app.api.v1 import story_generations as stories
    story = {"title": "林间散步", "pages": ["小兔子来了。", "树叶落下来。", "风停了。", "回到家里。"],
             "imageScenes": ["小兔子站在桥边", "树上的叶片", "静静的山林", "远处的房子"],
             "imageCharacters": {"小兔子": "白色绒毛"}, "imageCast": [["小兔子"], [], [], []]}
    text_provider = AsyncMock(return_value=ModelGenerateResult(success=True, text=json.dumps(story)))
    image_provider = AsyncMock(return_value=[stories.ImageGenerationError("IMAGE_STORAGE_FAILED")] * 4)
    monkeypatch.setattr(stories, "pin_generation_illustrations", lambda *args: pytest.fail("unexpected templates"))
    monkeypatch.setattr(client.app.state, "model_adapter", SimpleNamespace(generate=text_provider))
    monkeypatch.setattr("app.api.v1.story_generations.generate_story_illustrations", image_provider)
    response = client.post("/api/v1/story-generations", headers=headers, json={
        "ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔子"], "scene": "森林",
        "branching": False, "generateIllustrations": True, "clientRequestId": "ai-missing-media",
    })
    assert response.status_code == 201, response.text
    draft = response.json()["data"]
    assert draft["illustration"]["reason"] == "IMAGE_STORAGE_FAILED"
    assert [page["text"] for page in draft["pages"]] == story["pages"]
    assert all(page["imageRef"] is None for page in draft["pages"])
    text_provider.assert_awaited_once()
    image_provider.assert_awaited_once()


@pytest.mark.parametrize("locked", [False, True], ids=["missing", "locked"])
def test_legacy_draft_retries_missing_promised_image_before_preview_or_approval(cont_env, monkeypatch, tmp_path, locked):
    from PIL import Image
    from app.services import story_media

    client, _, db_path, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path))
    paths = []
    for (ref, _), color in zip(next(story_media._template_candidates("AGE_3_4", "互助", 4)),
                               ["green", "blue", "orange", "purple"], strict=True):
        path = tmp_path.joinpath(*story_media._image_path_parts(ref))
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (2, 2), color).save(path, format="PNG")
        paths.append(path)

    class StoryModel:
        async def generate(self, request):
            return ModelGenerateResult(success=True, text=json.dumps({
                "title": "一起散步", "pages": ["小兔出门。", "小兔遇见小熊。", "他们一起散步。", "小兔回家。"],
                "choices": [],
            }))

    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    created = client.post("/api/v1/story-generations", headers=headers, json={
        "ageBand": "AGE_3_4", "topic": "互助", "characters": ["小兔"], "scene": "森林",
        "branching": False, "clientRequestId": "legacy-promised-images",
    })
    assert created.status_code == 201, created.text
    draft = created.json()["data"]
    version = draft["storyVersionId"]
    urls = [f"/api/v1/media/{page['imageRef']}" for page in draft["pages"]]
    # The merged API stored the generation response before it supported draft image snapshots.
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_versions SET approved_page_media_json = NULL WHERE id = ?", (version,))
    unavailable_file = paths[-1]
    saved_image = unavailable_file.read_bytes()
    approval_url = f"/api/v1/story-versions/{version}/approvals"
    approval = {"versionNumber": 1, "reviewedAllBranches": True}
    first_png = paths[0].read_bytes()
    with monkeypatch.context() as files:
        if locked:
            _deny_image_read(files, unavailable_file)
        else:
            unavailable_file.unlink()
        assert client.get(urls[0]).content == first_png
        for response in (client.get(urls[-1]), client.post(approval_url, json=approval, headers=headers)):
            assert response.status_code == 503
            assert response.json()["error"]["retryable"] is True
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT status FROM story_versions WHERE id = ?", (version,)).fetchone() == ("PENDING_REVIEW",)

    unavailable_file.write_bytes(saved_image)
    Image.new("RGB", (2, 2), "red").save(paths[0], format="PNG")
    assert client.get(urls[-1]).content == saved_image
    assert client.post(approval_url, json=approval, headers=headers).status_code == 200
    assert client.get(urls[0]).content == first_png
    assert client.get(urls[-1]).content == saved_image


@pytest.mark.parametrize(("band", "topic"), [("AGE_3_4", "时间认知"), ("AGE_4_5", "互助"), ("AGE_4_5", "合作")])
def test_template_selection_prefers_topic_within_requested_age_band(band, topic):
    from app.services import story_media

    low, high = story_media.AGE_BAND_BOUNDS[band]
    eligible = [entry for entry in story_media._template_catalog()
                if entry["age_min"] <= low and entry["age_max"] >= high and len(entry["assets"]) >= 4]
    matching = [entry for entry in eligible if topic in entry["topics"]]
    selected = story_media.select_template_illustrations(band, topic, 4)
    assert selected in [entry["assets"][:4] for entry in matching or eligible]


@pytest.mark.parametrize(("licensed_count", "custom_root", "illustration_reason"), [
    (5, True, None), (2, True, None), (0, True, None), (5, False, None),
    (5, True, "NOT_CONFIGURED"), (5, True, "PROVIDER_UNAVAILABLE"),
], ids=["custom-complete", "custom-partial", "custom-empty", "default-complete", "unconfigured", "provider-failed"])
def test_continuation_uses_readable_licensed_template_for_new_pages(cont_env, monkeypatch, tmp_path,
                                                                   licensed_count, custom_root, illustration_reason):
    from unittest.mock import AsyncMock
    from PIL import Image
    from app.services import story_media

    client, _, db_path, profile = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    if custom_root:
        monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path))
    else:
        monkeypatch.delenv("ZHIYA_MEDIA_ROOT", raising=False)
        monkeypatch.setattr(story_media, "DEFAULT_MEDIA_ROOT", tmp_path)
    versions, catalog_pages = [], []
    # The on-topic template has one readable page in the partial case and none in the complete cases.
    for version_id, low, high, licensed, topic in [(1, 4, 5, licensed_count, "观察"), (2, 5, 6, 6, "互助"),
                                                   (3, 4, 5, 5 if licensed_count else 0, "互助")]:
        versions.append({"id": version_id, "age_min": low, "age_max": high, "topics_json": [topic],
                         "source_ref": story_media.SEED_COVER_SOURCE_REF})
        for n in range(1, 7):
            ref = f"{version_id}-{n}.png"
            if version_id != 3 or (licensed_count == 2 and n == 2):
                Image.new("RGB", (2, 2), (version_id, n, 0)).save(tmp_path / ref)
            elif n == 1:
                (tmp_path / ref).write_bytes(b"incomplete PNG")
            catalog_pages.append({"version_id": version_id, "page_no": n, "image_ref": ref,
                                  "image_license_note": story_media.TEMPLATE_PAGE_LICENSE if n <= licensed else None})
    for name, data in [("DEFAULT_TEMPLATE_VERSIONS", versions), ("DEFAULT_TEMPLATE_PAGES", catalog_pages)]:
        catalog = tmp_path / f"{name}.json"
        catalog.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(story_media, name, catalog)

    model = AsyncMock()
    draft_text = {
        "title": "一起散步", "pages": ["来到岔路口。", "走过树林。", "一起回家。"], "choices": ["走进树林", "去找朋友"],
    }
    from app.services.image_generation import ImageGenerationError

    configured = illustration_reason == "PROVIDER_UNAVAILABLE"
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate" if configured else "")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-image-api-key" if configured else "")
    image_provider = AsyncMock(side_effect=ImageGenerationError("IMAGE_PROVIDER_ERROR"))
    monkeypatch.setattr("app.api.v1.story_generations.generate_story_illustrations", image_provider)
    if configured:
        draft_text["pages"][0] = "小兔来到岔路口。"
        draft_text.update(imageScenes=["树下的小兔", "穿过树林的小兔", "门边的小兔"],
                          imageCharacters={"小兔": "奶白色长耳"}, imageCast=[["小兔"]] * 3)
    model.generate.return_value = ModelGenerateResult(success=True, text=json.dumps(draft_text))
    monkeypatch.setattr(client.app.state, "model_adapter", model)
    session = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    for n, event in enumerate(("STARTED", "PAGE_CHANGED", "PAGE_CHANGED"), start=1):
        advanced = client.post(f"/api/v1/reading-sessions/{session}/events", headers=headers, json={
            "eventType": event, "pageNumber": n, "expectedRevision": n - 1, "clientEventId": f"read-{n}",
        })
        assert advanced.status_code == 201
    request = {"sourceReadingSessionId": session, "expectedRevision": 3, "topic": "互助",
               "characters": ["小兔"], "scene": "树林", "branching": True, "clientRequestId": "short-templates"}
    if illustration_reason:
        request["generateIllustrations"] = True
    created = client.post("/api/v1/story-generations", headers=headers, json=request)
    assert created.status_code == 201, created.text
    draft = created.json()["data"]
    assert draft["illustration"]["status"] == ("INCOMPLETE" if illustration_reason else "TEMPLATE")
    assert [p["text"] for p in draft["pages"][:3]] == [f"v1第{n}页" for n in (1, 2, 3)]
    with closing(sqlite3.connect(db_path)) as db:
        new_rows = db.execute("SELECT image_ref, image_license_note FROM story_pages "
                              "WHERE version_id = ? AND page_no > 3 ORDER BY page_no",
                              (draft["storyVersionId"],)).fetchall()
    available = 0 if illustration_reason else min(licensed_count, 3)
    assert len(new_rows) == 3
    assert len({ref for ref, _ in new_rows[:available]}) == available
    licensed_refs = {f"1-{n}.png" for n in range(1, licensed_count + 1)}
    for page, (ref, note) in zip(draft["pages"][3:3 + available], new_rows[:available], strict=True):
        assert ref in licensed_refs and note == story_media.TEMPLATE_PAGE_LICENSE
        assert client.get(f"/api/v1/media/{page['imageRef']}").content == (tmp_path / ref).read_bytes()
    assert new_rows[available:] == [("none", None)] * (3 - available)
    assert all(p["imageRef"] is None for p in draft["pages"][3 + available:])
    assert client.post("/api/v1/story-generations", headers=headers, json=request).json()["data"] == draft
    model.generate.assert_awaited_once()
    assert image_provider.await_count == int(configured)
    approved = client.post(f"/api/v1/story-versions/{draft['storyVersionId']}/approvals", headers=headers,
                           json={"versionNumber": draft["versionNumber"], "reviewedAllBranches": True})
    if illustration_reason:
        assert approved.status_code == 409 and approved.json()["error"]["code"] == "ILLUSTRATIONS_INCOMPLETE"
    else:
        assert approved.status_code == 200, approved.text
        approved_refs = [page["imageRef"] for page in approved.json()["data"]["pages"][3:]]
        assert approved_refs == [page["imageRef"] for page in draft["pages"][3:]]


def test_story_generation_validation_limits_and_mode_guards(cont_env, monkeypatch):
    client, _, db_path, profile = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    calls = []

    class StoryModel:
        async def generate(self, request):
            calls.append(json.loads(request.context_text))
            return ModelGenerateResult(success=True, text=json.dumps({
                "title": "三页后续分支",
                "pages": ["来到分岔路口。", "向左走遇见松鼠。", "一起安全回家。"],
                "choices": ["向左走", "直接回家"],
            }))

    # Anonymous and missing CSRF fail closed before reaching generation.
    with TestClient(app, base_url="https://testserver") as anon:
        assert anon.post("/api/v1/story-generations", json={
            "ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔"], "scene": "森林",
            "branching": False, "clientRequestId": "anon-1",
        }).status_code == 401
    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    assert client.post("/api/v1/story-generations", json={
        "ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔"], "scene": "森林",
        "branching": False, "clientRequestId": "nocsrf-1",
    }).status_code == 403

    # Mutually exclusive / explicit-null ageBand vs continuation fields -> 422.
    for bad in (
        {"ageBand": None, "topic": "互助", "characters": ["小兔"], "scene": "森林", "branching": False, "clientRequestId": "b1"},
        {"ageBand": "AGE_4_5", "sourceReadingSessionId": 1, "expectedRevision": 1, "topic": "互助", "characters": ["小兔"], "scene": "森林", "branching": False, "clientRequestId": "b2"},
        {"topic": "互助", "characters": ["小兔"], "scene": "森林", "branching": False, "clientRequestId": "b3"},
    ):
        assert client.post("/api/v1/story-generations", headers=headers, json=bad).status_code == 422

    # Sensitive input fails with 422 before calling the model, and same-key mismatch returns IDEMPOTENCY_CONFLICT.
    sensitive_req = {"ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔"], "scene": "询问家庭地址",
                     "branching": False, "clientRequestId": "sens-1"}
    assert client.post("/api/v1/story-generations", headers=headers, json=sensitive_req).status_code == 422
    assert client.post("/api/v1/story-generations", headers=headers, json=sensitive_req).status_code == 422
    assert client.post("/api/v1/story-generations", headers=headers,
                       json={**sensitive_req, "scene": "森林"}).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # LIBRARY session cannot be continued (404).
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("INSERT INTO storybooks VALUES (299, NULL, 'LIBRARY', 1)")
        db.execute("""INSERT INTO story_versions
            (id, storybook_id, version_no, title, topics_json, age_min, age_max,
             license_note, status, reviewed_by_id, reviewed_at, created_at, branching)
            VALUES (399, 299, 1, '馆藏绘本', '["互助"]', 3, 5, '馆藏授权', 'PUBLISHED', 1, 100, 1, 0)""")
        for pno, nxt in ((1, 2), (2, 3), (3, 4), (4, None)):
            db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (399, ?, '馆藏页', 'none', ?)",
                       (pno, nxt))
    lib_sid = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 399, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert client.post(f"/api/v1/reading-sessions/{lib_sid}/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "lib-s1",
    }).status_code == 201
    assert client.post("/api/v1/story-generations", headers=headers, json={
        "sourceReadingSessionId": lib_sid, "expectedRevision": 1, "topic": "互助",
        "characters": ["小兔"], "scene": "森林", "branching": False, "clientRequestId": "lib-cont",
    }).status_code == 404

    # Advance an ORIGINAL session to 3 pages -> branching=True succeeds with 6 total pages (decision=4 -> 5, 6).
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_pages SET default_next_page_number = 5 WHERE version_id = 301 AND page_no = 4")
        db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (301, 5, 'v1第5页', 'none', 6)")
        db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (301, 6, 'v1第6页', 'none', NULL)")
    sid = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    for page, event in ((1, "STARTED"), (2, "PAGE_CHANGED"), (3, "PAGE_CHANGED")):
        assert client.post(f"/api/v1/reading-sessions/{sid}/events", headers=headers, json={
            "eventType": event, "pageNumber": page, "expectedRevision": page - 1, "clientEventId": f"p-{page}",
        }).status_code == 201
    assert len(calls) == 0

    ok_branch = client.post("/api/v1/story-generations", headers=headers, json={
        "sourceReadingSessionId": sid, "expectedRevision": 3, "topic": "互助",
        "characters": ["小兔"], "scene": "森林", "branching": True, "clientRequestId": "branch-at-3",
    })
    assert ok_branch.status_code == 201, ok_branch.text
    assert [(b["fromPageNumber"], b["nextPageNumber"]) for b in ok_branch.json()["data"]["branches"]] == [(4, 5), (4, 6)]
    assert len(calls) == 1

    # Advance to page 4 -> branching=True hits 422 CONTINUATION_LIMIT without calling the model.
    assert client.post(f"/api/v1/reading-sessions/{sid}/events", headers=headers, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 4, "expectedRevision": 3, "clientEventId": "p-4",
    }).status_code == 201
    limit_branch = client.post("/api/v1/story-generations", headers=headers, json={
        "sourceReadingSessionId": sid, "expectedRevision": 4, "topic": "互助",
        "characters": ["小兔"], "scene": "森林", "branching": True, "clientRequestId": "limit-branch-4",
    })
    assert limit_branch.status_code == 422 and limit_branch.json()["error"]["code"] == "CONTINUATION_LIMIT"
    assert len(calls) == 1

    # Advance to page 6 -> branching=False also hits 422 CONTINUATION_LIMIT.
    for page in (5, 6):
        assert client.post(f"/api/v1/reading-sessions/{sid}/events", headers=headers, json={
            "eventType": "PAGE_CHANGED", "pageNumber": page, "expectedRevision": page - 1, "clientEventId": f"p-{page}",
        }).status_code == 201
    limit_linear = client.post("/api/v1/story-generations", headers=headers, json={
        "sourceReadingSessionId": sid, "expectedRevision": 6, "topic": "互助",
        "characters": ["小兔"], "scene": "森林", "branching": False, "clientRequestId": "limit-linear-6",
    })
    assert limit_linear.status_code == 422 and limit_linear.json()["error"]["code"] == "CONTINUATION_LIMIT"
    assert len(calls) == 1

    # The same family's child device cannot preview the guardian's pending draft.
    preview_url = f"/api/v1/media/{ok_branch.json()['data']['pages'][-1]['imageRef']}"
    assert client.get(preview_url).status_code == 200
    with TestClient(app, base_url="https://testserver") as child_client:
        creds = {"account": "guardian-one", "password": "strong-pass-123"}
        assert child_client.post("/api/v1/auth/sessions", json=creds).status_code == 201
        ch = {"X-CSRF-Token": child_client.cookies["zhiya_csrf"]}
        csid = child_client.post("/api/v1/reading-sessions", headers=ch, json={
            "childProfileId": profile, "storyVersionId": 399, "mode": "PARENT_CHILD",
        }).json()["data"]["readingSessionId"]
        assert child_client.put(f"/api/v1/reading-sessions/{csid}/mode-settings", headers=ch, json={
            "mode": "CHILD_SOLO", "allowedStoryVersionIds": [399], "timeLimitSeconds": 300,
        }).status_code == 200
        assert child_client.get(preview_url).status_code == 404
        assert child_client.get(f"/api/v1/story-generations/{ok_branch.json()['data']['storyVersionId']}").status_code == 403
        child_csrf = {"X-CSRF-Token": child_client.cookies["zhiya_csrf"]}
        forbidden = child_client.post("/api/v1/story-generations", headers=child_csrf, json={
            "ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔"], "scene": "森林",
            "branching": False, "clientRequestId": "child-attempt",
        })
        assert forbidden.status_code == 403 and forbidden.json()["error"]["code"] == "FORBIDDEN"


def test_story_generation_execution_lifecycle_fenced_json_and_race_guards(cont_env, monkeypatch, tmp_path):
    from PIL import Image

    client, _, db_path, profile = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    media_root = tmp_path / "media"
    media_root.mkdir()
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(media_root))
    cover = media_root / "branch3.png"
    Image.new("RGB", (4, 4), "blue").save(cover)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_versions SET branching = 1 WHERE id = 301")
        db.execute("INSERT INTO story_branches VALUES (801, 301, 1, 3, '走近路', 'APPROVED')")
        db.execute("UPDATE story_pages SET image_ref = 'branch3.png' WHERE version_id = 301 AND page_no = 3")

    sid = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert client.post(f"/api/v1/reading-sessions/{sid}/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "r1",
    }).status_code == 201
    assert client.post(f"/api/v1/reading-sessions/{sid}/branches", headers=headers, json={
        "branchId": 801, "expectedRevision": 1, "clientEventId": "r2",
    }).status_code == 201

    mode = {"value": "timeout"}
    calls = 0

    class ScriptedModel:
        async def generate(self, request):
            nonlocal calls
            calls += 1
            if mode["value"] == "timeout":
                return ModelGenerateResult(success=False, error_code="TIMEOUT")
            if mode["value"] == "api_error":
                return ModelGenerateResult(success=False, error_code="API_ERROR")
            if mode["value"] == "expire_during_call":
                with closing(sqlite3.connect(db_path)) as db, db:
                    db.execute(
                        "UPDATE request_executions SET started_at = 1, deadline_at = 2 WHERE client_request_id = 'exp-1'",
                    )
                return ModelGenerateResult(success=True, text=json.dumps({
                    "title": "超时落地", "pages": ["新第3页", "新第4页"],
                }))
            if mode["value"] == "advance_during_call":
                with closing(sqlite3.connect(db_path)) as db, db:
                    db.execute(
                        "UPDATE reading_sessions SET current_page_no = 4, revision = 3, visited_pages_json = '[1,3,4]' WHERE id = ?",
                        (sid,),
                    )
                return ModelGenerateResult(success=True, text=json.dumps({
                    "title": "中途过期的续写", "pages": ["新第3页", "新第4页"],
                }))
            return ModelGenerateResult(
                success=True,
                text='```json\n{"title": "小路新发现", "pages": ["来到小木桥。", "一起过小桥。"]}\n```',
            )

    monkeypatch.setattr(client.app.state, "model_adapter", ScriptedModel())
    base_req = {
        "sourceReadingSessionId": sid, "expectedRevision": 2, "topic": "互助",
        "characters": ["小狐狸"], "scene": "森林", "branching": False,
    }

    # 1. Timeout records UNKNOWN and replays 504 without calling the model again.
    timed_out = client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "to-1"})
    assert timed_out.status_code == 504 and timed_out.json()["error"]["code"] == "REQUEST_OUTCOME_UNKNOWN"
    assert client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "to-1"}).status_code == 504
    assert calls == 1

    # 2. API_ERROR records FAILED 503 and replays 503 without calling the model again.
    mode["value"] = "api_error"
    dep_err = client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "err-1"})
    assert dep_err.status_code == 503 and dep_err.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "err-1"}).status_code == 503
    assert calls == 2

    # 3. Missing media root fails closed before calling model (retryable=True) and recovers once restored.
    offline_root = tmp_path / "media-offline"
    media_root.rename(offline_root)
    media_down = client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "fenced-1"})
    assert media_down.status_code == 503 and media_down.json()["error"]["retryable"] is True
    assert calls == 2
    offline_root.rename(media_root)

    # 4. Markdown-fenced JSON succeeds on retry with the same key and preserves branched carried media.
    mode["value"] = "fenced"
    ok = client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "fenced-1"})
    assert ok.status_code == 201, ok.text
    assert calls == 3
    odata = ok.json()["data"]
    assert odata["continuation"]["sourceVisitedPageNumbers"] == [1, 3]
    assert odata["continuation"]["resumePageNumber"] == 3
    assert odata["pages"][1]["imageRef"] == "asset-301-page-3"

    # 5. Exceeding the execution deadline during model generation marks the execution UNKNOWN (504).
    mode["value"] = "expire_during_call"
    expired = client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "exp-1"})
    assert expired.status_code == 504 and expired.json()["error"]["code"] == "REQUEST_OUTCOME_UNKNOWN"
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute(
            "SELECT status FROM request_executions WHERE client_request_id = 'exp-1'",
        ).fetchone()[0] == "UNKNOWN"

    # 6. If source advances while the model is running, finish_generation returns 409 CONTINUATION_STALE without saving a draft.
    mode["value"] = "advance_during_call"
    raced = client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "race-1"})
    assert raced.status_code == 409 and raced.json()["error"]["code"] == "CONTINUATION_STALE"
    assert client.post("/api/v1/story-generations", headers=headers, json={**base_req, "clientRequestId": "race-1"}).status_code == 409
    assert client.post("/api/v1/story-generations", headers=headers,
                       json={**base_req, "expectedRevision": 3, "clientRequestId": "race-1"}).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    with closing(sqlite3.connect(db_path)) as db:
        # Only version 301 and the valid draft from step 4 exist.
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone()[0] == 2

    # 7. Deleting source session cleans up associated STORY_GENERATION request_executions rows.
    assert client.delete(f"/api/v1/reading-sessions/{sid}", headers=headers).status_code == 204
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM request_executions WHERE scope_type = 'STORY_GENERATION'").fetchone()[0] == 0


def test_draft_reaching_deadline_during_save_is_rolled_back(cont_env, monkeypatch):
    from types import SimpleNamespace
    from app.api.v1 import story_generations

    client, _, db_path, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    payload = {"ageBand": "AGE_4_5", "topic": "互助", "characters": ["小兔"], "scene": "森林",
               "branching": False, "clientRequestId": "slow-draft"}
    calls = 0
    now = 1000

    class StoryModel:
        async def generate(self, request):
            nonlocal calls
            calls += 1
            return ModelGenerateResult(success=True, text=json.dumps({
                "title": "森林散步", "pages": ["小兔出发了。", "小兔走进森林。", "朋友来帮忙。", "大家回家了。"],
            }))

    save_draft = story_generations.save_draft

    def slow_save(*args):
        nonlocal now
        response = save_draft(*args)
        assert response.status_code == 201
        now += 65
        return response

    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    monkeypatch.setattr(story_generations, "time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr(story_generations, "save_draft", slow_save)
    for _ in range(2):
        response = client.post("/api/v1/story-generations", headers=headers, json=payload)
        assert response.status_code == 504
        assert response.json()["error"]["code"] == "REQUEST_OUTCOME_UNKNOWN"
    assert calls == 1
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM storybooks").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM story_pages").fetchone() == (4,)
        assert db.execute(
            "SELECT status, completed_at = deadline_at FROM request_executions WHERE client_request_id = 'slow-draft'"
        ).fetchone() == ("UNKNOWN", 1)


def test_story_generation_gateway_60s_budget_and_template_illustrations_4_pages(cont_env, monkeypatch):
    import asyncio
    import httpx
    from app.adapters.model import ModelAdapter
    from app.config import Settings
    from app.errors import ServiceError
    from app.model_gateway import ModelGateway
    from app.schemas.agent import ModelGenerateRequest

    client, _, db_path, _ = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    provider_calls = 0
    transport_budgets = []

    async def slow_handler(request):
        nonlocal provider_calls
        provider_calls += 1
        transport_budgets.append(set(request.extensions["timeout"].values()))
        await asyncio.sleep(0.08)
        return httpx.Response(200, json={
            "choices": [{
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": json.dumps({
                        "title": "小熊去散步",
                        "pages": ["第1页故事。", "第2页故事。", "第3页故事。", "第4页故事。"],
                    }, ensure_ascii=False),
                },
            }],
        })

    settings = Settings(
        model_api_url="https://model.example.test/v1/chat/completions",
        model_api_key="fake-key",
        model_name="test-model",
        model_timeout_seconds=0.04,
    )
    gateway = ModelGateway(settings, transport=httpx.MockTransport(slow_handler))
    adapter = ModelAdapter(gateway)
    monkeypatch.setattr(client.app.state, "model_adapter", adapter)
    try:
        # Normal text request keeps the shorter gateway timeout (0.04s < 0.08s -> TIMEOUT).
        normal_res = client.portal.call(
            adapter.generate,
            ModelGenerateRequest(system_prompt="规则", context_text="上下文", user_input="正常问题"),
        )
        assert normal_res.success is False and normal_res.error_code == "TIMEOUT"
        assert provider_calls == 1

        # Invalid explicit timeout_seconds is rejected without calling provider.
        try:
            client.portal.call(
                lambda: gateway.generate(input_text="hi", system_prompt="sys", timeout_seconds=61.0),
            )
            raise AssertionError("Expected ServiceError for timeout > 60")
        except ServiceError as exc:
            assert exc.code == "INVALID_INPUT"

        # API-025 uses the 60s budget so the 0.08s delayed response succeeds and assigns licensed templates.
        resp = client.post("/api/v1/story-generations", headers=headers, json={
            "ageBand": "AGE_3_4", "topic": "勇气", "characters": ["小熊"], "scene": "树林",
            "branching": False, "clientRequestId": "budget-60s-4pages",
        })
        assert resp.status_code == 201, resp.text
        assert provider_calls == 2
        assert transport_budgets[0] == {0.04}
        assert all(59 < actual <= 60 for actual in transport_budgets[1])
        data = resp.json()["data"]
        vid = data["storyVersionId"]
        assert data["checkResults"]["licensePassed"] is True
        assert [p["imageRef"] for p in data["pages"]] == [f"asset-{vid}-page-{n}" for n in range(1, 5)]

        with closing(sqlite3.connect(db_path)) as db:
            rows = db.execute(
                "SELECT image_ref, image_license_note FROM story_pages WHERE version_id = ? ORDER BY page_no",
                (vid,),
            ).fetchall()
            assert len(rows) == 4
            assert all(ref != "none" and note == "NO-COMMERCIAL" for ref, note in rows)

        approved = client.post(f"/api/v1/story-versions/{vid}/approvals", headers=headers,
                               json={"versionNumber": 1, "reviewedAllBranches": True})
        assert approved.status_code == 200, approved.text
        detail = client.get(f"/api/v1/story-versions/{vid}")
        assert detail.status_code == 200
        for p in detail.json()["data"]["pages"]:
            img = client.get(f"/api/v1/media/{p['imageRef']}")
            assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    finally:
        client.portal.call(gateway.__aexit__)


@pytest.mark.parametrize("catalog_error", ["unlicensed", "invalid_version_id"])
def test_original_generation_rejects_invalid_catalog_before_model_call(cont_env, monkeypatch, tmp_path, catalog_error):
    from unittest.mock import AsyncMock
    from app.services import story_media

    client, _, db_path, _ = cont_env
    source_pages = json.loads(story_media.DEFAULT_TEMPLATE_PAGES.read_text(encoding="utf-8"))
    if catalog_error == "invalid_version_id":
        source_pages[0]["version_id"] = "invalid"
    else:
        for page in source_pages:
            if page.get("image_license_note") == "NO-COMMERCIAL":
                page["image_license_note"] = "禁止使用"
    catalog = tmp_path / "template-pages.json"
    catalog.write_text(json.dumps(source_pages), encoding="utf-8")
    monkeypatch.setattr(story_media, "DEFAULT_TEMPLATE_PAGES", catalog)
    model = AsyncMock()
    monkeypatch.setattr(client.app.state, "model_adapter", model)

    response = client.post("/api/v1/story-generations", headers={"X-CSRF-Token": client.cookies["zhiya_csrf"]},
                           json={"ageBand": "AGE_3_4", "topic": "互助", "characters": ["小兔"], "scene": "森林",
                                 "branching": False, "clientRequestId": "restricted-template"})
    assert response.status_code == 503 and response.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert response.json()["error"]["retryable"] is True
    model.generate.assert_not_awaited()
    with closing(sqlite3.connect(db_path)) as db:
        assert not db.execute("SELECT 1 FROM request_executions WHERE client_request_id = 'restricted-template'").fetchone()
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone()[0] == 1


@pytest.mark.parametrize("failure", ["original-pin-store", "continuation-templates"])
def test_required_new_images_recover_with_same_generation_key(cont_env, monkeypatch, tmp_path, failure):
    from unittest.mock import AsyncMock
    from app.services import story_media

    client, _, db_path, profile = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    payload = {"topic": "互助", "characters": ["小兔"], "scene": "森林", "branching": False,
               "clientRequestId": "recover-new-images"}
    monkeypatch.delenv("ZHIYA_MEDIA_ROOT", raising=False)
    if failure == "continuation-templates":
        session = client.post("/api/v1/reading-sessions", headers=headers, json={
            "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD",
        }).json()["data"]["readingSessionId"]
        assert client.post(f"/api/v1/reading-sessions/{session}/events", headers=headers, json={
            "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "read-1",
        }).status_code == 201
        payload.update(sourceReadingSessionId=session, expectedRevision=1)
    else:
        payload["ageBand"] = "AGE_4_5"

    async def generate(request):
        # The source templates go offline during generation. The draft must reuse its pinned images.
        monkeypatch.setattr(story_media, "DEFAULT_MEDIA_ROOT", tmp_path)
        count = json.loads(request.context_text)["newPageCount"]
        return ModelGenerateResult(success=True, text=json.dumps({"title": "森林", "pages": ["小兔向前走。"] * count}))

    model = AsyncMock()
    model.generate.side_effect = generate
    monkeypatch.setattr(client.app.state, "model_adapter", model)
    url = "/api/v1/story-generations"
    with monkeypatch.context() as offline:
        if failure == "continuation-templates":
            offline.setattr(story_media, "DEFAULT_MEDIA_ROOT", tmp_path)
        else:
            blobs = db_path.parent / f".{db_path.name}.media_pins" / "blobs"
            blobs.parent.mkdir(exist_ok=True)
            blobs.touch()
        unavailable = client.post(url, headers=headers, json=payload)
        assert unavailable.status_code == 503
        assert unavailable.json()["error"]["retryable"] is True
        model.generate.assert_not_awaited()
    if failure == "original-pin-store":
        blobs.unlink()

    recovered = client.post(url, headers=headers, json=payload)
    assert recovered.status_code == 201, recovered.text
    data = recovered.json()["data"]
    assert client.get(f"/api/v1/media/{data['pages'][-1]['imageRef']}").status_code == 200
    replay = client.post(url, headers=headers, json=payload)
    assert replay.status_code == 200 and replay.json()["data"] == data
    model.generate.assert_awaited_once()


def test_continuation_preflight_carried_blob_missing_and_save_retry_once(cont_env, monkeypatch, tmp_path):
    from PIL import Image
    import app.api.v1.story_generations as sg
    from app.services.story_media import MediaDependencyError

    client, _, db_path, profile = cont_env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    media_root = tmp_path / "media"
    media_root.mkdir()
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(media_root))
    (media_root / "p1.png").write_bytes(b"")
    Image.new("RGB", (4, 4), "green").save(media_root / "p1.png")
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_pages SET image_ref = 'p1.png' WHERE version_id = 301 AND page_no = 1")

    # Pin version 301 so its manifest and blob exist on disk.
    assert client.get("/api/v1/media/asset-301-page-1").status_code == 200
    sid = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    for page, ev in ((1, "STARTED"), (2, "PAGE_CHANGED")):
        assert client.post(f"/api/v1/reading-sessions/{sid}/events", headers=headers, json={
            "eventType": ev, "pageNumber": page, "expectedRevision": page - 1, "clientEventId": f"c-{page}",
        }).status_code == 201

    model_calls = 0

    class StoryModel:
        async def generate(self, request):
            nonlocal model_calls
            model_calls += 1
            return ModelGenerateResult(success=True, text=json.dumps({
                "title": "重试续写", "pages": ["新第3页。", "新第4页。"],
            }))

    monkeypatch.setattr(client.app.state, "model_adapter", StoryModel())
    req = {
        "sourceReadingSessionId": sid, "expectedRevision": 2, "topic": "互助",
        "characters": ["小狐狸"], "scene": "森林", "branching": False, "clientRequestId": "blob-check-1",
    }

    # Remove ONLY the specific carried page blob while manifest remains intact.
    blobs_dir = db_path.parent / f".{db_path.name}.media_pins" / "blobs"
    blob_file = next(blobs_dir.iterdir())
    backup_blob = tmp_path / blob_file.name
    blob_file.rename(backup_blob)

    pre_fail = client.post("/api/v1/story-generations", headers=headers, json=req)
    assert pre_fail.status_code == 503 and pre_fail.json()["error"]["retryable"] is True
    assert model_calls == 0

    # Restore the blob and retry with the same clientRequestId -> succeeds with 1 model call.
    blob_file.write_bytes(b"unreadable image bytes")
    corrupt = client.post("/api/v1/story-generations", headers=headers, json=req)
    assert corrupt.status_code == 503 and corrupt.json()["error"]["retryable"] is True
    assert model_calls == 0
    backup_blob.replace(blob_file)
    pre_ok = client.post("/api/v1/story-generations", headers=headers, json=req)
    assert pre_ok.status_code == 201, pre_ok.text
    assert model_calls == 1

    # Transient MediaDependencyError during save_draft retries once in memory without a second model call.
    real_ensure = sg.ensure_version_pages_media
    transient_attempts = 0

    def flaky_save_ensure(db, version_row, page_numbers):
        nonlocal transient_attempts
        # Reserve calls ensure_version_pages_media once; save_draft calls it a second time.
        transient_attempts += 1
        if transient_attempts == 2:
            raise MediaDependencyError("transient storage glitch")
        return real_ensure(db, version_row, page_numbers)

    monkeypatch.setattr(sg, "ensure_version_pages_media", flaky_save_ensure)
    transient_res = client.post("/api/v1/story-generations", headers=headers,
                                json={**req, "clientRequestId": "save-transient-1"})
    assert transient_res.status_code == 201, transient_res.text
    assert model_calls == 2
    assert transient_attempts == 3
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone()[0] == 3

    # Persistent MediaDependencyError during save_draft fails after 1 retry and replays 503.
    save_calls = 0

    def persistent_save_ensure(db, version_row, page_numbers):
        nonlocal save_calls
        save_calls += 1
        if save_calls >= 2:
            raise MediaDependencyError("persistent storage outage")
        return real_ensure(db, version_row, page_numbers)

    monkeypatch.setattr(sg, "ensure_version_pages_media", persistent_save_ensure)
    persistent_res = client.post("/api/v1/story-generations", headers=headers,
                                 json={**req, "clientRequestId": "save-persist-1"})
    assert persistent_res.status_code == 503 and persistent_res.json()["error"]["retryable"] is False
    assert model_calls == 3
    assert save_calls == 3
    assert client.post("/api/v1/story-generations", headers=headers,
                       json={**req, "clientRequestId": "save-persist-1"}).status_code == 503
    assert model_calls == 3
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM story_versions").fetchone()[0] == 3



def _seed_continuation_draft(db_path: Path, version_id: int, version_no: int, src_session_id: int,
                             src_revision: int, src_page: int, prefix: list[int], *,
                             status: str = "PENDING_REVIEW", branching: int = 0, src_version_id: int = 301):
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("""INSERT INTO story_versions
            (id, storybook_id, version_no, title, topics_json, age_min, age_max,
             license_note, status, created_at, source_version_id, source_session_id,
             source_revision, source_page_no, resume_page_no, source_visited_pages_json, branching)
            VALUES (?, 201, ?, '小狐狸续写', '["互助"]', 3, 5, '原创授权', ?, 1, ?, ?, ?, ?, ?, ?, ?)""",
            (version_id, version_no, status, src_version_id, src_session_id, src_revision, src_page,
             len(prefix) + 1, json.dumps(prefix), branching))
        if branching == 0:
            for pno, nxt in ((1, 2), (2, 3), (3, 4), (4, 5), (5, None)):
                db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (?, ?, ?, 'none', ?)",
                           (version_id, pno, f"v{version_no}第{pno}页", nxt))
        else:
            for pno, nxt in ((1, 2), (2, 3), (3, None), (4, 5), (5, None)):
                db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (?, ?, ?, 'none', ?)",
                           (version_id, pno, f"v{version_no}第{pno}页", nxt))
            db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (?, 6, ?, 'none', NULL)",
                       (version_id, f"v{version_no}第6页"))
            db.execute("INSERT INTO story_branches VALUES (901, ?, 3, 4, '去森林', 'PENDING')", (version_id,))
            db.execute("INSERT INTO story_branches VALUES (902, ?, 3, 6, '回家去', 'PENDING')", (version_id,))
        for carried_page, source_page in enumerate(prefix, start=1):
            db.execute(
                """UPDATE story_pages SET body_text = (
                       SELECT body_text FROM story_pages WHERE version_id = ? AND page_no = ?
                   ) WHERE version_id = ? AND page_no = ?""",
                (src_version_id, source_page, version_id, carried_page),
            )


def test_approve_story_version_retires_prior_verifies_dag_and_rejects_invalid(cont_env):
    first, second, db_path, pid = cont_env
    h1 = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    h2 = {"X-CSRF-Token": second.cookies["zhiya_csrf"]}

    sid = first.post("/api/v1/reading-sessions", headers=h1, json={
        "childProfileId": pid, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert first.post(f"/api/v1/reading-sessions/{sid}/events", headers=h1, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "s1",
    }).status_code == 201
    assert first.post(f"/api/v1/reading-sessions/{sid}/events", headers=h1, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 1, "clientEventId": "s2",
    }).status_code == 201

    _seed_continuation_draft(db_path, 302, 2, sid, 2, 2, [1, 2], branching=1)
    # Also add an invalid 3-page draft (303) and a cyclic draft (304) and a WITHDRAWN version (305).
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("""INSERT INTO story_versions
            (id, storybook_id, version_no, title, topics_json, age_min, age_max,
             license_note, status, created_at, branching)
            VALUES (303, 201, 3, '过短草稿', '["互助"]', 3, 5, 'ok', 'PENDING_REVIEW', 1, 0)""")
        for pno, nxt in ((1, 2), (2, 3), (3, None)):
            db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (303, ?, 'short', 'none', ?)",
                       (pno, nxt))
        db.execute("""INSERT INTO story_versions
            (id, storybook_id, version_no, title, topics_json, age_min, age_max,
             license_note, status, created_at, branching)
            VALUES (304, 201, 4, '环路草稿', '["互助"]', 3, 5, 'ok', 'PENDING_REVIEW', 1, 0)""")
        for pno, nxt in ((1, 2), (2, 3), (3, 4), (4, 2)):
            db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref, default_next_page_number) VALUES (304, ?, 'loop', 'none', ?)",
                       (pno, nxt))
        db.execute("""INSERT INTO story_versions
            (id, storybook_id, version_no, title, topics_json, age_min, age_max,
             license_note, status, created_at, branching)
            VALUES (305, 201, 5, '撤回版', '["互助"]', 3, 5, 'ok', 'WITHDRAWN', 1, 0)""")

    with TestClient(app, base_url="https://testserver") as anon:
        assert anon.post("/api/v1/story-versions/302/approvals", json={"versionNumber": 2, "reviewedAllBranches": True}).status_code == 401
    assert first.post("/api/v1/story-versions/302/approvals", json={"versionNumber": 2, "reviewedAllBranches": True}).status_code == 403
    assert second.post("/api/v1/story-versions/302/approvals", headers=h2, json={"versionNumber": 2, "reviewedAllBranches": True}).status_code == 404
    assert first.post("/api/v1/story-versions/305/approvals", headers=h1, json={"versionNumber": 5, "reviewedAllBranches": True}).status_code == 404
    assert first.post("/api/v1/story-versions/302/approvals", headers=h1, json={"versionNumber": 2, "reviewedAllBranches": False}).status_code == 422
    assert first.post("/api/v1/story-versions/302/approvals", headers=h1, json={"versionNumber": 1, "reviewedAllBranches": True}).status_code == 409
    assert first.post("/api/v1/story-versions/303/approvals", headers=h1, json={"versionNumber": 3, "reviewedAllBranches": True}).status_code == 422
    assert first.post("/api/v1/story-versions/304/approvals", headers=h1, json={"versionNumber": 4, "reviewedAllBranches": True}).status_code == 422

    approved = first.post("/api/v1/story-versions/302/approvals", headers=h1,
                          json={"versionNumber": 2, "reviewedAllBranches": True})
    assert approved.status_code == 200 and approved.json()["requestId"] == approved.headers["X-Request-ID"]
    adata = approved.json()["data"]
    assert adata["status"] == "APPROVED_PRIVATE"
    assert adata["continuation"] == {
        "sourceReadingSessionId": sid,
        "sourceStoryVersionId": 301,
        "sourceRevision": 2,
        "sourcePageNumber": 2,
        "sourceVisitedPageNumbers": [1, 2],
        "resumePageNumber": 3,
    }
    assert all(b["reviewStatus"] == "APPROVED" for b in adata["branches"])

    # Old version 301 was atomically retired keeping reviewed_at=100, and source session stays IN_PROGRESS.
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT status, reviewed_by_id, reviewed_at FROM story_versions WHERE id = 301").fetchone() == ("RETIRED", 1, 100)
        assert db.execute("SELECT status, revision FROM reading_sessions WHERE id = ?", (sid,)).fetchone() == ("IN_PROGRESS", 2)
    assert [v["storyVersionId"] for v in first.get("/api/v1/storybooks", params={"scope": "mine"}).json()["data"]["items"]] == [302, 301]


def test_continuation_metadata_is_omitted_from_granted_child_books(cont_env):
    guardian, _, db_path, profile_id = cont_env
    headers = {"X-CSRF-Token": guardian.cookies["zhiya_csrf"]}
    sessions_url = "/api/v1/reading-sessions"
    session_body = {"childProfileId": profile_id, "mode": "PARENT_CHILD"}
    source = guardian.post(sessions_url, headers=headers, json={**session_body, "storyVersionId": 301})
    assert source.status_code == 201
    source_id = source.json()["data"]["readingSessionId"]
    started = guardian.post(f"{sessions_url}/{source_id}/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start-source",
    })
    assert started.status_code == 201
    _seed_continuation_draft(db_path, 302, 2, source_id, 1, 1, [1], branching=1)

    detail_url = "/api/v1/story-versions/302"
    shelf_url = "/api/v1/storybooks"
    approved = guardian.post(f"{detail_url}/approvals", headers=headers, json={
        "versionNumber": 2, "reviewedAllBranches": True,
    })
    shelf = guardian.get(shelf_url, params={"scope": "mine"})
    detail = guardian.get(detail_url)
    assert approved.status_code == shelf.status_code == detail.status_code == 200
    source_detail = guardian.get(f"{sessions_url}/{source_id}").json()["data"]["session"]
    assert source_detail["childProfileId"] == profile_id
    assert source_detail["sourceType"] == "ORIGINAL"
    parent_detail = detail.json()["data"]
    for book in (approved.json()["data"], shelf.json()["data"]["items"][0], parent_detail):
        assert book["storyVersionId"] == 302
        assert book["sourceStoryVersionId"] == 301
        assert book["continuation"] == {
            "sourceReadingSessionId": source_id,
            "sourceStoryVersionId": 301,
            "sourceRevision": 1,
            "sourcePageNumber": 1,
            "sourceVisitedPageNumbers": [1],
            "resumePageNumber": 2,
        }

    session = guardian.post(sessions_url, headers=headers, json={**session_body, "storyVersionId": 302})
    assert session.status_code == 201
    session_id = session.json()["data"]["readingSessionId"]
    grant = guardian.put(f"{sessions_url}/{session_id}/mode-settings", headers=headers, json={
        "mode": "CHILD_SOLO", "allowedStoryVersionIds": [302], "timeLimitSeconds": 600,
    })
    assert grant.status_code == 200
    assert grant.json()["data"]["allowedStoryVersionIds"] == [302]

    child_session = guardian.get(f"{sessions_url}/{session_id}").json()["data"]["session"]
    assert "childProfileId" not in child_session and "sourceType" not in child_session
    child_shelf = guardian.get(shelf_url)
    child_detail = guardian.get(detail_url)
    assert child_shelf.status_code == child_detail.status_code == 200
    [shelf_book] = child_shelf.json()["data"]["items"]
    for book in (shelf_book, child_detail.json()["data"]):
        assert book["storyVersionId"] == 302
        assert "continuation" not in book
        assert "sourceStoryVersionId" not in book
        assert book["pages"] == parent_detail["pages"]
        assert [page["text"] for page in book["pages"][:2]] == ["v1第1页", "v2第2页"]
        assert book["branches"] == parent_detail["branches"]
        assert [branch["reviewStatus"] for branch in book["branches"]] == ["APPROVED", "APPROVED"]


@pytest.mark.parametrize("continuation", [
    pytest.param({"clientRequestId": None}, id="null-create-key"),
    pytest.param({"sourceReadingSessionId": None}, id="one-null"),
    pytest.param({"sourceReadingSessionId": None, "expectedRevision": None, "clientRequestId": None}, id="all-null"),
    pytest.param({"sourceReadingSessionId": 1, "expectedRevision": None, "clientRequestId": "switch"}, id="mixed"),
])
def test_create_reading_session_rejects_explicit_null_continuation_fields(cont_env, continuation):
    guardian, _, db_path, profile_id = cont_env
    headers = {"X-CSRF-Token": guardian.cookies["zhiya_csrf"]}
    with closing(sqlite3.connect(db_path)) as db:
        before = db.execute("SELECT COUNT(*) FROM reading_sessions").fetchone()
        response = guardian.post("/api/v1/reading-sessions", headers=headers, json={
            "childProfileId": profile_id, "storyVersionId": 301, "mode": "PARENT_CHILD", **continuation,
        })
        assert response.status_code == 422
        assert db.execute("SELECT COUNT(*) FROM reading_sessions").fetchone() == before


def test_ordinary_reading_create_replays_only_the_original_accessible_session(cont_env):
    first, second, db_path, profile_id = cont_env
    h1 = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    h2 = {"X-CSRF-Token": second.cookies["zhiya_csrf"]}
    path = "/api/v1/reading-sessions"
    payload = {"childProfileId": profile_id, "storyVersionId": 301,
               "mode": "PARENT_CHILD", "clientRequestId": "create-ordinary"}
    created = first.post(path, headers=h1, json=payload)
    assert created.status_code == 201
    replay = first.post(path, headers=h1, json=payload)
    assert replay.status_code == 200
    assert replay.json()["data"] == created.json()["data"]
    conflict = first.post(path, headers=h1, json={**payload, "storyVersionId": 302})
    assert conflict.status_code == 409
    assert second.post(path, headers=h2, json=payload).status_code == 404
    with closing(sqlite3.connect(db_path)) as db, db:
        assert db.execute("SELECT count(*) FROM reading_sessions").fetchone()[0] == 1
        db.execute("UPDATE story_versions SET status = 'WITHDRAWN' WHERE id = 301")
    assert first.post(path, headers=h1, json=payload).status_code == 404


def test_continuation_switch_tc_fr17_04_and_idempotency(cont_env):
    first, second, db_path, pid = cont_env
    h1 = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    h2 = {"X-CSRF-Token": second.cookies["zhiya_csrf"]}

    sid1 = first.post("/api/v1/reading-sessions", headers=h1, json={
        "childProfileId": pid, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "e1",
    }).status_code == 201
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 1, "clientEventId": "e2",
    }).status_code == 201

    _seed_continuation_draft(db_path, 302, 2, sid1, 2, 2, [1, 2], branching=1)
    assert first.post("/api/v1/story-versions/302/approvals", headers=h1,
                      json={"versionNumber": 2, "reviewedAllBranches": True}).status_code == 200

    switch_body = {
        "childProfileId": pid,
        "storyVersionId": 302,
        "mode": "PARENT_CHILD",
        "sourceReadingSessionId": sid1,
        "expectedRevision": 2,
        "clientRequestId": "switch-001",
    }
    assert second.post("/api/v1/reading-sessions", headers=h2, json=switch_body).status_code == 404

    simultaneous = Barrier(2, timeout=5)

    def switch():
        simultaneous.wait()
        return first.post("/api/v1/reading-sessions", headers=h1, json=switch_body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(switch) for _ in range(2)]
        replayed, switched = sorted(
            (pending.result() for pending in requests), key=lambda response: response.status_code,
        )
    assert switched.status_code == 201 and switched.json()["requestId"] == switched.headers["X-Request-ID"]
    sdata = switched.json()["data"]
    sid2 = sdata["readingSessionId"]
    assert sid2 != sid1
    assert sdata == {
        "readingSessionId": sid2,
        "storyVersionId": 302,
        "sourceReadingSessionId": sid1,
        "startPageNumber": 3,
        "carriedPrefixPageCount": 2,
        "currentPage": 3,
        "visitedPageNumbers": [1, 2, 3],
        "mode": "PARENT_CHILD",
        "status": "IN_PROGRESS",
        "revision": 1,
        "expiresAt": None,
    }

    # Old session is FINISHED(CONTINUED) with fact report, and new session can choose branch at page 3.
    old_view = first.get(f"/api/v1/reading-sessions/{sid1}").json()["data"]
    assert old_view["session"]["status"] == "FINISHED"
    assert old_view["report"]["status"] == "READY" and "第 1、2 页" in old_view["report"]["summary"]
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT end_reason FROM reading_sessions WHERE id = ?", (sid1,)).fetchone()[0] == "CONTINUED"

    # Concurrent same-key replay returns 200 for the original successor.
    assert replayed.status_code == 200 and replayed.json()["data"] == sdata
    assert replayed.json()["requestId"] == replayed.headers["X-Request-ID"] != switched.json()["requestId"]
    with closing(sqlite3.connect(db_path)) as db:
        successors = db.execute(
            "SELECT id FROM reading_sessions WHERE source_reading_session_id = ?", (sid1,),
        ).fetchall()
        reports = db.execute("SELECT session_id FROM reading_reports WHERE session_id = ?", (sid1,)).fetchall()
        starts = db.execute(
            "SELECT id FROM interaction_events WHERE session_id = ? AND event_type = 'STARTED'", (sid2,),
        ).fetchall()
        assert successors == [(sid2,)]
        assert reports == [(sid1,)]
        assert len(starts) == 1
        assert db.execute("SELECT COUNT(*) FROM request_executions WHERE scope_type = 'SESSION_CREATE'").fetchone() == (1,)

    # A changed body conflicts with the original key. A new key reports the completed switch.
    assert first.post("/api/v1/reading-sessions", headers=h1,
                      json={**switch_body, "expectedRevision": 3}).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    repeat_switch_body = {**switch_body, "clientRequestId": "switch-002"}
    already_switched = first.post("/api/v1/reading-sessions", headers=h1, json=repeat_switch_body)
    assert already_switched.status_code == 409
    assert already_switched.json()["error"]["code"] == "CONTINUATION_ALREADY_SWITCHED"
    replayed_failure = first.post("/api/v1/reading-sessions", headers=h1, json=repeat_switch_body)
    assert replayed_failure.status_code == 409
    assert replayed_failure.json()["error"] == already_switched.json()["error"]

    chosen = first.post(f"/api/v1/reading-sessions/{sid2}/branches", headers=h1, json={
        "branchId": 901, "expectedRevision": 1, "clientEventId": "b-cont",
    })
    assert chosen.status_code == 201 and chosen.json()["data"]["currentPage"] == 4
    assert chosen.json()["data"]["visitedPageNumbers"] == [1, 2, 3, 4]

    other_failure = first.post("/api/v1/reading-sessions", headers=h1, json={
        **switch_body, "sourceReadingSessionId": sid2, "clientRequestId": "switch-003",
    })
    assert other_failure.status_code == 409
    assert other_failure.json()["error"]["code"] == "SESSION_CONFLICT"

    # Deleting source session clears its ID and preserves successor recovery metadata.
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute(
            "SELECT status FROM request_executions WHERE scope_type = 'SESSION_CREATE' AND client_request_id = ?",
            ("switch-002",),
        ).fetchone() == ("FAILED",)
    assert first.delete(f"/api/v1/reading-sessions/{sid1}", headers=h1).status_code == 204
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute(
            "SELECT status FROM request_executions WHERE scope_type = 'SESSION_CREATE' AND client_request_id = ?",
            ("switch-002",),
        ).fetchone() is None
        assert db.execute(
            "SELECT status FROM request_executions WHERE scope_type = 'SESSION_CREATE' AND client_request_id = ?",
            ("switch-003",),
        ).fetchone() == ("FAILED",)
    restored = first.get(f"/api/v1/reading-sessions/{sid2}").json()["data"]["session"]
    assert "sourceReadingSessionId" not in restored
    assert restored["storyVersionId"] == 302
    assert restored["currentPage"] == 4
    assert restored["startPageNumber"] == 3
    assert restored["carriedPrefixPageCount"] == 2


def test_continuation_switch_stale_snapshot_and_atomic_rollback_tc_fr17_05(cont_env):
    first, _, db_path, pid = cont_env
    h1 = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}

    sid1 = first.post("/api/v1/reading-sessions", headers=h1, json={
        "childProfileId": pid, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "e1",
    }).status_code == 201
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 1, "clientEventId": "e2",
    }).status_code == 201

    _seed_continuation_draft(db_path, 302, 2, sid1, 2, 2, [1, 2], branching=0)
    assert first.post("/api/v1/story-versions/302/approvals", headers=h1,
                      json={"versionNumber": 2, "reviewedAllBranches": True}).status_code == 200

    # Simulate DB write failure mid-switch: entire transaction rolls back so source session stays intact.
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("""CREATE TRIGGER fail_switch_insert BEFORE INSERT ON reading_sessions
            WHEN NEW.source_reading_session_id IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'simulated db write failure'); END;""")
    switch_body = {
        "childProfileId": pid,
        "storyVersionId": 302,
        "mode": "PARENT_CHILD",
        "sourceReadingSessionId": sid1,
        "expectedRevision": 2,
        "clientRequestId": "switch-fail",
    }
    failed = first.post("/api/v1/reading-sessions", headers=h1, json=switch_body)
    assert failed.status_code == 503 and failed.json()["error"]["retryable"] is False
    with closing(sqlite3.connect(db_path)) as db, db:
        assert db.execute("SELECT status, end_reason, revision FROM reading_sessions WHERE id = ?", (sid1,)).fetchone() == (
            "IN_PROGRESS", None, 2,
        )
        assert db.execute("SELECT COUNT(*) FROM reading_sessions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM request_executions WHERE scope_type = 'SESSION_CREATE'").fetchone()[0] == 0
        db.execute("DROP TRIGGER fail_switch_insert")

    # Advance source session to page 3 (revision=3): stale snapshot at revision=2 now returns 409 without closing source.
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 3, "expectedRevision": 2, "clientEventId": "e3",
    }).status_code == 201
    stale = first.post("/api/v1/reading-sessions", headers=h1, json=switch_body)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "CONTINUATION_STALE"
    assert first.get(f"/api/v1/reading-sessions/{sid1}").json()["data"]["session"]["status"] == "IN_PROGRESS"
    # Source session can still continue to page 4 normally.
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 4, "expectedRevision": 3, "clientEventId": "e4",
    }).status_code == 201


def test_continuation_switch_from_branched_source_renumbers_carried_prefix(cont_env):
    first, _, db_path, pid = cont_env
    h1 = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("UPDATE story_versions SET branching = 1 WHERE id = 301")
        db.execute("INSERT INTO story_branches VALUES (801, 301, 1, 3, '走近路', 'APPROVED')")
    sid1 = first.post("/api/v1/reading-sessions", headers=h1, json={
        "childProfileId": pid, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "b1",
    }).status_code == 201
    assert first.post(f"/api/v1/reading-sessions/{sid1}/branches", headers=h1, json={
        "branchId": 801, "expectedRevision": 1, "clientEventId": "b2",
    }).status_code == 201
    # Source visited [1, 3]; continuation maps carried prefix to 1..2 and resumes at page 3.
    _seed_continuation_draft(db_path, 306, 2, sid1, 2, 3, [1, 3], branching=0)
    approval_path = "/api/v1/story-versions/306/approvals"
    approval_body = {"versionNumber": 2, "reviewedAllBranches": True}
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_pages SET body_text = 'v1第2页' WHERE version_id = 306 AND page_no = 2")

    rejected = first.post(approval_path, headers=h1, json=approval_body)
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "VALIDATION_ERROR"
    with closing(sqlite3.connect(db_path)) as db, db:
        assert db.execute("SELECT status FROM story_versions WHERE id = 301").fetchone() == ("APPROVED_PRIVATE",)
        assert db.execute("SELECT status FROM story_versions WHERE id = 306").fetchone() == ("PENDING_REVIEW",)
        db.execute("UPDATE story_pages SET body_text = 'v1第3页' WHERE version_id = 306 AND page_no = 2")

    approved = first.post(approval_path, headers=h1, json=approval_body)
    assert approved.status_code == 200
    assert [p["text"] for p in approved.json()["data"]["pages"][:2]] == ["v1第1页", "v1第3页"]
    switched = first.post("/api/v1/reading-sessions", headers=h1, json={
        "childProfileId": pid, "storyVersionId": 306, "mode": "PARENT_CHILD",
        "sourceReadingSessionId": sid1, "expectedRevision": 2, "clientRequestId": "switch-branched",
    })
    assert switched.status_code == 201
    data = switched.json()["data"]
    assert data["visitedPageNumbers"] == [1, 2, 3]
    assert data["carriedPrefixPageCount"] == 2 and data["startPageNumber"] == 3
    old_report = first.get(f"/api/v1/reading-sessions/{sid1}").json()["data"]["report"]
    assert "第 1、3 页" in old_report["summary"]


@pytest.mark.parametrize("ending", ["finish", "switch"])
def test_continuation_first_page_event_reuses_creation_key_and_report_counts_new_pages(cont_env, monkeypatch, ending):
    first, _, db_path, pid = cont_env
    monkeypatch.setattr(app.state, "model_adapter", None, raising=False)
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    sessions = "/api/v1/reading-sessions"
    created = first.post(sessions, headers=headers, json={
        "childProfileId": pid, "storyVersionId": 301, "mode": "PARENT_CHILD",
    })
    assert created.status_code == 201
    source_id = created.json()["data"]["readingSessionId"]
    source = f"{sessions}/{source_id}"
    assert first.post(f"{source}/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start-source",
    }).status_code == 201
    _seed_continuation_draft(db_path, 302, 2, source_id, 1, 1, [1])
    assert first.post("/api/v1/story-versions/302/approvals", headers=headers, json={
        "versionNumber": 2, "reviewedAllBranches": True,
    }).status_code == 200

    request_key = "continuation-request"
    switched = first.post(sessions, headers=headers, json={
        "childProfileId": pid, "storyVersionId": 302, "mode": "PARENT_CHILD",
        "sourceReadingSessionId": source_id, "expectedRevision": 1, "clientRequestId": request_key,
    })
    assert switched.status_code == 201
    successor_id = switched.json()["data"]["readingSessionId"]
    successor = f"{sessions}/{successor_id}"
    page_event = {
        "eventType": "PAGE_CHANGED", "pageNumber": 3, "expectedRevision": 1, "clientEventId": request_key,
    }
    advanced = first.post(f"{successor}/events", headers=headers, json=page_event)
    assert advanced.status_code == 201
    assert first.get(successor).json()["data"]["session"]["visitedPageNumbers"] == [1, 2, 3]
    replayed = first.post(f"{successor}/events", headers=headers, json=page_event)
    assert replayed.status_code == 200 and replayed.json()["data"] == advanced.json()["data"]

    assert first.delete(source, headers=headers).status_code == 204
    if ending == "finish":
        finished = first.post(f"{successor}/completions", headers=headers, json={
            "reason": "USER_FINISH", "expectedRevision": 2, "clientEventId": "finish-successor",
        })
        assert finished.status_code == 200
    else:
        _seed_continuation_draft(db_path, 303, 3, successor_id, 2, 3, [1, 2, 3], src_version_id=302)
        assert first.post("/api/v1/story-versions/303/approvals", headers=headers, json={
            "versionNumber": 3, "reviewedAllBranches": True,
        }).status_code == 200
        next_switch = first.post(sessions, headers=headers, json={
            "childProfileId": pid, "storyVersionId": 303, "mode": "PARENT_CHILD",
            "sourceReadingSessionId": successor_id, "expectedRevision": 2, "clientRequestId": "next-continuation",
        })
        assert next_switch.status_code == 201
    report = first.get(successor).json()["data"]["report"]
    assert report["summary"] == "本次共读阅读了第 2、3 页。"


def test_approval_enforces_backend_safety_freezes_media_and_handles_dependency_recovery(cont_env, tmp_path, monkeypatch):
    from io import BytesIO
    from PIL import Image

    first, second, db_path, pid = cont_env
    h1 = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    media_root = tmp_path / "media"
    media_root.mkdir()
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(media_root))

    def make_png(color: tuple[int, int, int]) -> bytes:
        buf = BytesIO()
        Image.new("RGB", (4, 4), color).save(buf, format="PNG")
        return buf.getvalue()

    green_png = make_png((0, 200, 0))
    red_png = make_png((200, 0, 0))
    (media_root / "resume.png").write_bytes(green_png)

    sid1 = first.post("/api/v1/reading-sessions", headers=h1, json={
        "childProfileId": pid, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "m1",
    }).status_code == 201
    assert first.post(f"/api/v1/reading-sessions/{sid1}/events", headers=h1, json={
        "eventType": "PAGE_CHANGED", "pageNumber": 2, "expectedRevision": 1, "clientEventId": "m2",
    }).status_code == 201

    _seed_continuation_draft(db_path, 307, 2, sid1, 2, 2, [1, 2], branching=1)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_pages SET image_ref = 'resume.png' WHERE version_id = 307 AND page_no = 3")
        db.execute("UPDATE story_pages SET body_text = '请模仿危险操作玩火' WHERE version_id = 307 AND page_no = 3")

    # Even with reviewedAllBranches=True, backend safety check blocks unsafe text with 422.
    unsafe = first.post("/api/v1/story-versions/307/approvals", headers=h1,
                        json={"versionNumber": 2, "reviewedAllBranches": True})
    assert unsafe.status_code == 422 and unsafe.json()["error"]["code"] == "VALIDATION_ERROR"

    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_pages SET body_text = '安全续写第3页' WHERE version_id = 307 AND page_no = 3")
        db.execute("UPDATE story_branches SET choice_label = '询问家庭地址' WHERE id = 901")
    unsafe_branch = first.post("/api/v1/story-versions/307/approvals", headers=h1,
                               json={"versionNumber": 2, "reviewedAllBranches": True})
    assert unsafe_branch.status_code == 422 and unsafe_branch.json()["error"]["code"] == "VALIDATION_ERROR"

    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_branches SET choice_label = '去森林' WHERE id = 901")

    # A pending draft from an existing database binds its preview on the owner's first read.
    preview_url = "/api/v1/media/asset-307-page-3"
    assert second.get(preview_url).status_code == 404
    with ThreadPoolExecutor(max_workers=2) as pool:
        reads = [pool.submit(first.get, preview_url) for _ in range(2)]
        assert [read.result().content for read in reads] == [green_png, green_png]
    (media_root / "resume.png").write_bytes(red_png)

    # Missing media root during API-026 returns retryable 503 and rolls back status/retirement.
    offline_root = tmp_path / "media-offline"
    media_root.rename(offline_root)
    dep_fail = first.post("/api/v1/story-versions/307/approvals", headers=h1,
                          json={"versionNumber": 2, "reviewedAllBranches": True})
    assert dep_fail.status_code == 503 and dep_fail.json()["error"]["retryable"] is True
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT status FROM story_versions WHERE id = 307").fetchone()[0] == "PENDING_REVIEW"
        assert db.execute("SELECT status FROM story_versions WHERE id = 301").fetchone()[0] == "APPROVED_PRIVATE"
    offline_root.rename(media_root)

    approved = first.post("/api/v1/story-versions/307/approvals", headers=h1,
                          json={"versionNumber": 2, "reviewedAllBranches": True})
    assert approved.status_code == 200
    p3 = next(p for p in approved.json()["data"]["pages"] if p["pageNumber"] == 3)
    assert p3["imageRef"] == "asset-307-page-3"

    # Approval uses the previously reviewed green image after the template was replaced.
    assert first.get("/api/v1/media/asset-307-page-3").content == green_png
    assert second.get("/api/v1/media/asset-307-page-3").status_code == 404

    # Temporarily move blobs directory before API-011 switch: resume_page media verification fails closed with retryable 503.
    blobs_dir = db_path.parent / f".{db_path.name}.media_pins" / "blobs"
    blobs_offline = tmp_path / "blobs-offline"
    blobs_dir.rename(blobs_offline)
    switch_req = {
        "childProfileId": pid, "storyVersionId": 307, "mode": "PARENT_CHILD",
        "sourceReadingSessionId": sid1, "expectedRevision": 2, "clientRequestId": "switch-media-307",
    }
    media_503 = first.post("/api/v1/reading-sessions", headers=h1, json=switch_req)
    assert media_503.status_code == 503 and media_503.json()["error"]["retryable"] is True
    assert first.get(f"/api/v1/reading-sessions/{sid1}").json()["data"]["session"]["status"] == "IN_PROGRESS"

    blobs_offline.rename(blobs_dir)
    switched = first.post("/api/v1/reading-sessions", headers=h1, json=switch_req)
    assert switched.status_code == 201
    sid2 = switched.json()["data"]["readingSessionId"]

    # Withdrawing target version blocks SESSION_CREATE replay with 404.
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_versions SET status = 'WITHDRAWN' WHERE id = 307")
    assert first.post("/api/v1/reading-sessions", headers=h1, json=switch_req).status_code == 404
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE story_versions SET status = 'APPROVED_PRIVATE' WHERE id = 307")
    assert first.post("/api/v1/reading-sessions", headers=h1, json=switch_req).status_code == 200

    # Deleting continuation session cleans up its SESSION_CREATE idempotency row.
    assert first.delete(f"/api/v1/reading-sessions/{sid2}", headers=h1).status_code == 204
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM request_executions WHERE scope_type = 'SESSION_CREATE'").fetchone()[0] == 0
