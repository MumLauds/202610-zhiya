import asyncio
import json
from dataclasses import replace
from functools import partial

import httpx
import pytest

from app.services import image_generation


SETTINGS = image_generation.ImageSettings(
    endpoint="https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
    api_key="test-key",
    model="qwen-image-3.0-pro",
)
RESULT_BASE = "https://dashscope-result.oss-cn-beijing.aliyuncs.com"
BRIEF = {"topic": "友谊", "scene": "森林"}


def mock_provider(monkeypatch, handler):
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(image_generation.httpx, "AsyncClient", client)


def provider_response(content):
    return httpx.Response(200, json={"output": {"choices": [{"message": {"content": content}}]}})


@pytest.mark.parametrize("valid", [False, True])
def test_admin_probe_requires_a_decodable_image_and_never_pins_it(monkeypatch, valid):
    from io import BytesIO
    from PIL import Image
    from app.services.illustration_probe import run_probe

    png = BytesIO()
    Image.new("RGB", (8, 8), "green").save(png, format="PNG")
    calls = []
    def handler(request):
        calls.append(request.method)
        if request.method == "POST":
            return provider_response([{"image": f"{RESULT_BASE}/test.png"}])
        assert "authorization" not in request.headers
        return httpx.Response(200, headers={"content-type": "image/png"}, content=png.getvalue() if valid else b"bad")

    mock_provider(monkeypatch, handler)
    monkeypatch.setattr(image_generation, "pin_generated_illustrations", lambda _: pytest.fail("Probe pinned an image"))
    assert asyncio.run(run_probe(SETTINGS)) == ("AVAILABLE" if valid else "UNAVAILABLE")
    assert calls == ["POST", "GET"]


@pytest.mark.parametrize("first_failure", ["connection", 502, 503, 504])
def test_download_retry_reuses_the_same_generated_image(monkeypatch, first_failure):
    calls = []
    def handler(request):
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            return provider_response([{"image": f"{RESULT_BASE}/one.png"}])
        assert "authorization" not in request.headers
        if len(calls) == 2:
            if first_failure == "connection":
                raise httpx.ConnectError("transient test connection failure", request=request)
            return httpx.Response(first_failure)
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"sample")
    mock_provider(monkeypatch, handler)
    monkeypatch.setattr(image_generation, "pin_generated_illustrations", lambda images: images)
    measures = {}
    assert asyncio.run(image_generation.generate_story_illustrations(
        SETTINGS, ["草地上的篮子"], page_casts=[{}], diagnostics=measures, **BRIEF)) == [b"sample"]
    assert [method for method, _ in calls] == ["POST", "GET", "GET"] and calls[1] == calls[2]
    assert measures["downloadAttempts"] == 2 and measures["downloadBytes"] == 6


@pytest.mark.parametrize("model, supports_negative_prompt", [
    ("qwen-image-3.0", True),
    ("qwen-image-3.0-pro", True),
    ("qwen-image-2.1-turbo", False),
])
def test_dashscope_sends_consistent_illustration_brief_for_each_page(monkeypatch, model, supports_negative_prompt):
    settings = replace(SETTINGS, model=model)
    scenes = ["小兔背着印有小熊图案的书包跃过树根", "小兔在树根旁把松果递给小松鼠", "小松鼠带着松果走向树洞"]
    rabbit = {"小兔": "奶白色绒毛、粉色长耳"}
    squirrel = {"小松鼠": "棕色绒毛、戴黄帽子"}
    page_casts = [rabbit, {**rabbit, **squirrel}, squirrel]
    requests = []
    downloads = []

    def handler(request):
        if request.method == "POST":
            requests.append(request)
            return provider_response([{"image": f"{RESULT_BASE}/{len(requests)}.png?signature=test"}])
        downloads.append(request)
        return httpx.Response(200, headers={"content-type": "image/png"}, content=request.url.path.encode())

    mock_provider(monkeypatch, handler)
    pinned = []
    assets = [{"id": "first"}, {"id": "second"}, {"id": "third"}]

    def pin(images):
        pinned.extend(images)
        return assets

    monkeypatch.setattr(image_generation, "pin_generated_illustrations", pin)

    result = asyncio.run(image_generation.generate_story_illustrations(settings, scenes, page_casts=page_casts, **BRIEF))

    assert result == assets
    assert pinned == [b"/1.png", b"/2.png", b"/3.png"]
    assert len(requests) == len(downloads) == len(scenes)
    prompts = []
    for request, scene, cast in zip(requests, scenes, page_casts, strict=True):
        assert str(request.url) == settings.endpoint
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        prompt = body["input"]["messages"][0]["content"][0]["text"]
        prompts.append(prompt)
        assert "单一连续场景" in prompt
        assert "森林" in prompt and "友谊" in prompt
        assert ("戴黄帽子" in prompt) == ("小松鼠" in cast)
        assert "小熊沿用" not in prompt and "家人" not in prompt
        assert ("奶白色绒毛" in prompt) == ("小兔" in cast)
        assert "只画本页明确出场的角色" in prompt and "自然动物体态" in prompt
        assert "物种、毛色和体态沿用角色档案" in prompt
        assert "仅按画面明确的剧情变更服饰或道具" in prompt
        assert "无字" in prompt and "无标识" in prompt
        assert "适合3至6岁" in prompt
        assert "不含暴力或成人内容" in prompt
        assert all(label not in prompt for label in ("书名", "故事主题", "故事场景", "固定角色设定", "本页画面素材"))
        assert all(mark not in prompt for mark in ('{', '}', '\n', '"'))
        assert scene in prompt
        parameters = {"size": "1024*1024", "n": 1, "prompt_extend": False}
        if supports_negative_prompt:
            parameters["negative_prompt"] = body["parameters"]["negative_prompt"]
            excluded = parameters["negative_prompt"].split("、")
            assert all(item in excluded for item in ("文字", "角色设定表", "多格分镜", "暴力", "成人内容", "额外角色"))
        assert body == {
            "model": model,
            "input": {"messages": [{"role": "user", "content": [{"text": prompt}]}]},
            "parameters": parameters,
        }
    assert scenes[1] not in prompts[0] and scenes[0] not in prompts[1]
    for index, request in enumerate(downloads, start=1):
        assert request.method == "GET"
        assert str(request.url) == f"{RESULT_BASE}/{index}.png?signature=test"
        assert "Authorization" not in request.headers


@pytest.mark.parametrize(("description", "other_role"), [
    ("背着红书包的小熊独自走在林间小道上", "小女孩"),
    ("小女孩牵着妈妈的手走过林间小道", "小熊"),
], ids=["animal", "human-family"])
def test_image_request_keeps_the_family_story_scene_cast(monkeypatch, description, other_role):
    prompts = []

    def handler(request):
        if request.method == "POST":
            body = json.loads(request.content)
            prompts.append(body["input"]["messages"][0]["content"][0]["text"])
            return provider_response([{"image": f"{RESULT_BASE}/family.png"}])
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"illustration")

    mock_provider(monkeypatch, handler)
    monkeypatch.setattr(image_generation, "pin_generated_illustrations", lambda images: images)
    asyncio.run(image_generation.generate_story_illustrations(
        SETTINGS, [description], page_casts=[{"小熊": "棕色绒毛"} if other_role == "小女孩"
                                                else {"小女孩": "蓝色外套", "妈妈": "长发"}], **BRIEF,
    ))

    assert len(prompts) == 1
    assert description in prompts[0]
    assert "家人" not in prompts[0] and other_role not in prompts[0]


def test_image_settings_reuse_only_an_official_speech_workspace(monkeypatch):
    monkeypatch.delenv("IMAGE_API_URL", raising=False)
    monkeypatch.delenv("IMAGE_MODEL", raising=False)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fake-workspace-key")
    monkeypatch.setenv("TTS_API_URL", "https://workspace.cn-beijing.maas.aliyuncs.com/voice/synthesis")
    settings = image_generation.image_generation_settings()
    assert settings.endpoint == (
        "https://workspace.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
    )
    assert settings.model == "qwen-image-2.1-turbo"
    monkeypatch.setenv("TTS_API_URL", "https://workspace.cn-beijing.maas.aliyuncs.com.invalid/voice/synthesis")
    assert image_generation.image_generation_settings() is None


@pytest.mark.parametrize("content", [
    [{"image": "https://example.test/image.png"}],
    [{"text": "No image was generated"}],
], ids=["unexpected-host", "missing-image"])
def test_dashscope_rejects_invalid_results_without_downloading(monkeypatch, content):
    methods = []

    def handler(request):
        methods.append(request.method)
        return provider_response(content)

    mock_provider(monkeypatch, handler)

    with pytest.raises(image_generation.ImageGenerationError, match="^Illustration generation failed$"):
        asyncio.run(image_generation.generate_story_illustrations(SETTINGS, ["第一页正文"], page_casts=[{}], **BRIEF))

    assert methods == ["POST"]


def test_turbo_rejects_download_over_eight_mib_before_media_pinning(monkeypatch):
    calls = []

    def handle(request):
        calls.append(request.method)
        if request.method == "POST":
            return provider_response([{"image": f"{RESULT_BASE}/oversized.png"}])
        assert "Authorization" not in request.headers
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"x" * (8 * 1024 * 1024 + 1))

    mock_provider(monkeypatch, handle)
    monkeypatch.setattr(image_generation, "pin_generated_illustrations", lambda _: pytest.fail("Media was pinned"))
    with pytest.raises(image_generation.ImageGenerationError):
        asyncio.run(image_generation.generate_story_illustrations(
            replace(SETTINGS, model="qwen-image-2.1-turbo"), ["海边的小海獭"], page_casts=[{}], **BRIEF,
        ))
    assert calls == ["POST", "GET"]


@pytest.mark.parametrize("failure", [401, 403, 404, 429, 500, 502, 503, "download", "expired", "decode", "timeout", "partial"])
def test_provider_failures_are_reported_as_illustration_errors(monkeypatch, failure):
    from io import BytesIO

    from PIL import Image
    from app.db import operational_events

    png = BytesIO()
    Image.new("RGB", (2, 2), "orange").save(png, format="PNG")
    downloads = []
    requests = []

    def handle(request):
        if request.method == "POST":
            requests.append(request)
            if isinstance(failure, int):
                return httpx.Response(failure)
            if failure == "timeout":
                raise httpx.ReadTimeout("transport timed out", request=request)
            if failure == "partial" and len(requests) == 2:
                return httpx.Response(500)
            return provider_response([{"image": f"{RESULT_BASE}/{len(requests)}.png"}])
        downloads.append(request.url.path)
        if failure == "download":
            return httpx.Response(502)
        if failure == "expired":
            return httpx.Response(403)
        return httpx.Response(200, headers={"content-type": "image/png"},
                              content=b"not an image" if failure == "decode" else png.getvalue())

    mock_provider(monkeypatch, handle)
    scenes = ["小海獭看海"] if failure != "partial" else ["小海獭看海", "小海獭打开篮子"]
    if failure != "decode":
        monkeypatch.setattr(image_generation, "pin_generated_illustrations", lambda _: pytest.fail("Media was pinned"))
    expected = {
        401: "IMAGE_AUTH_FAILED", 403: "IMAGE_AUTH_FAILED", 429: "IMAGE_RATE_LIMITED",
        "download": "IMAGE_DOWNLOAD_FAILED", "expired": "IMAGE_DOWNLOAD_FAILED",
        "decode": "IMAGE_DECODE_FAILED", "timeout": "IMAGE_PROVIDER_TIMEOUT",
    }.get(failure, "IMAGE_PROVIDER_ERROR")
    events = []
    token = operational_events.capture.set(events)
    measures = {}
    try:
        with pytest.raises(image_generation.ImageGenerationError, match="^Illustration generation failed$") as result:
            asyncio.run(image_generation.generate_story_illustrations(
                SETTINGS, scenes, page_casts=[{} for _ in scenes], diagnostics=measures, **BRIEF,
            ))
    finally:
        operational_events.capture.reset(token)
    assert result.value.code == expected
    if isinstance(failure, int):
        assert measures["httpStatus"] == failure and "downloadHttpStatus" not in measures
    if failure == "decode":
        assert measures["downloadHttpStatus"] == 200 and measures["decoded"] is False
    outcomes = [(service, outcome) for _, service, outcome, *_ in events]
    assert outcomes.count(("IMAGE_BATCH", "FAILED")) == 1
    assert outcomes.count(("IMAGE_PAGE", "FAILED")) == (0 if failure == "decode" else 1)
    assert sum(service == "IMAGE_PAGE" for service, _ in outcomes) == len(scenes)
    assert len(requests) == len(scenes)
    if failure == "download":
        assert downloads == ["/1.png", "/1.png"]
        assert measures["downloadAttempts"] == 2 and measures["downloadHttpStatus"] == 502
    else:
        assert len(downloads) == int(failure in ("expired", "decode", "partial"))


@pytest.mark.parametrize("fail_again", [False, True])
def test_local_storage_retry_uses_same_bytes_without_repeating_provider(monkeypatch, fail_again):
    calls = []
    saves = []
    def handler(request):
        calls.append(request.method)
        if request.method == "POST":
            return provider_response([{"image": f"{RESULT_BASE}/one.png"}])
        return httpx.Response(200, headers={"Content-Type": "image/png"}, content=b"fixture-image")

    def pin(images):
        saves.append(images)
        if fail_again or len(saves) == 1:
            raise image_generation.MediaDependencyError("fixture storage unavailable")
        return [{"id": "stored"}]

    mock_provider(monkeypatch, handler)
    monkeypatch.setattr(image_generation, "pin_generated_illustrations", pin)
    generation = image_generation.generate_story_illustrations(SETTINGS, ["山边的树"], page_casts=[{}], **BRIEF)
    if fail_again:
        with pytest.raises(image_generation.ImageGenerationError) as issue:
            asyncio.run(generation)
        assert issue.value.code == "IMAGE_STORAGE_FAILED" and not issue.value.unknown
    else:
        assert asyncio.run(generation) == [{"id": "stored"}]
    assert calls == ["POST", "GET"]
    assert saves == [[b"fixture-image"], [b"fixture-image"]]
