"""Generate private story illustrations with the native DashScope image API."""

import asyncio
import os
import re
from dataclasses import dataclass, field
from time import perf_counter
from urllib.parse import urlsplit

import httpx
from starlette.concurrency import run_in_threadpool

from app.db.operational_events import observe_image
from app.config import validate_key, validate_text, validate_url
from app.services.story_media import GeneratedImageDecodeError, MediaDependencyError, pin_generated_illustrations

IMAGE_GENERATION_SECONDS = 45
MAX_IMAGE_BYTES = 8 * 1024 * 1024
RESULT_HOST = re.compile(r"dashscope-[a-z0-9-]+\.oss-[a-z0-9-]+\.aliyuncs\.com")
WORKSPACE_HOST = re.compile(r"[a-z0-9-]+\.(?:cn-beijing|cn-hongkong|ap-southeast-1|us-east-1|eu-central-1|ap-northeast-1)\.maas\.aliyuncs\.com")
IMAGE_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
UNWANTED_CONTENT = (
    "文字、书名、标题、正文、字幕、签名、标识、水印、角色设定表、多格分镜、拼贴、封面和留白文字框、"
    "额外角色、重复角色、暴力、成人内容"
)


class ImageGenerationError(RuntimeError):
    """The illustration provider did not return a complete usable result."""

    def __init__(self, code="IMAGE_PROVIDER_ERROR", *, unknown=False):
        super().__init__("Illustration generation failed")
        self.code = code
        self.unknown = unknown


@dataclass(frozen=True)
class ImageSettings:
    endpoint: str
    api_key: str = field(repr=False)
    model: str


def image_generation_settings() -> ImageSettings | None:
    endpoint = os.getenv("IMAGE_API_URL", "").strip()
    api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    model = os.getenv("IMAGE_MODEL", "qwen-image-2.1-turbo").strip()
    if api_key and model and not endpoint:
        try:
            speech = urlsplit(os.getenv("TTS_API_URL", ""))
        except ValueError:
            return None
        if speech.scheme == "https" and WORKSPACE_HOST.fullmatch(speech.netloc):
            endpoint = f"https://{speech.netloc}{IMAGE_PATH}"
    if not endpoint or not api_key or not model:
        return None
    try:
        validate_url(endpoint, "IMAGE_API_URL")
        validate_key(api_key, "DASHSCOPE_API_KEY")
        validate_text(model, "IMAGE_MODEL")
    except ValueError:
        return None
    return ImageSettings(endpoint, api_key, model)


@observe_image("IMAGE_PAGE")
async def _generate_page(client: httpx.AsyncClient, settings: ImageSettings, art_direction: str,
                         illustration_scene: str, page_cast: dict[str, str], measures: dict) -> bytes:
    prompt = f"{art_direction}{illustration_scene.rstrip('。')}。"
    if page_cast:
        appearances = "；".join(f"{name}沿用{appearance}" for name, appearance in page_cast.items())
        prompt += f"本页角色：{appearances}。物种、毛色和体态沿用角色档案，仅按画面明确的剧情变更服饰或道具。"
    else:
        prompt += "本页没有出场角色。"
    prompt += (
        "把正在行动的主角放在视觉中心。只画本页明确出场的角色，保持物种、数量和相对位置，动物保持自然动物体态。"
        "本页的地点、动作和道具以描述为准，背景仅呈现环境。"
    )
    parameters = {"size": "1024*1024", "n": 1, "prompt_extend": False}
    if settings.model in ("qwen-image-3.0", "qwen-image-3.0-pro"):
        parameters["negative_prompt"] = UNWANTED_CONTENT
    started = perf_counter()
    try:
        response = await client.post(
            settings.endpoint, headers={"Authorization": f"Bearer {settings.api_key}"},
            json={"model": settings.model, "input": {"messages": [{"role": "user", "content": [{"text": prompt}]}]},
                  "parameters": parameters},
        )
    except httpx.TimeoutException:
        raise ImageGenerationError("IMAGE_PROVIDER_TIMEOUT", unknown=True) from None
    except httpx.RequestError:
        raise ImageGenerationError(unknown=True) from None
    finally:
        measures["generationMs"] = int((perf_counter() - started) * 1000)
    status = response.status_code
    measures["httpStatus"] = status
    request_id = response.headers.get("x-dashscope-request-id") or response.headers.get("x-request-id")
    if isinstance(request_id, str) and re.fullmatch(r"[a-fA-F0-9-]{8,80}", request_id):
        measures["providerRequestId"] = request_id
    code = {401: "IMAGE_AUTH_FAILED", 403: "IMAGE_AUTH_FAILED", 429: "IMAGE_RATE_LIMITED"}.get(status)
    if status != 200:
        raise ImageGenerationError(code or "IMAGE_PROVIDER_ERROR", unknown=status >= 500 or status == 408)
    try:
        result = response.json()
        provider_id = result.get("request_id")
        if isinstance(provider_id, str) and re.fullmatch(r"[a-fA-F0-9-]{8,80}", provider_id):
            measures["providerRequestId"] = provider_id
        usage = result.get("usage")
        if isinstance(usage, dict) and type(usage.get("image_count")) is int and usage["image_count"] == 1:
            measures["providerImageCount"] = 1
        content = result["output"]["choices"][0]["message"]["content"]
        url = next(item["image"] for item in content if isinstance(item.get("image"), str))
        target = urlsplit(url)
        if target.scheme != "https" or not RESULT_HOST.fullmatch(target.netloc.lower()):
            raise ValueError
    except (AttributeError, ValueError, IndexError, KeyError, TypeError, StopIteration, RecursionError):
        raise ImageGenerationError("IMAGE_RESULT_INVALID", unknown="providerImageCount" not in measures) from None
    # Only the provider POST receives credentials. Never follow a result URL redirect.
    measures["resultUrlValid"] = True
    started = perf_counter()
    try:
        for attempt in (1, 2):
            measures["downloadAttempts"] = attempt
            try:
                async with client.stream("GET", url) as image:
                    measures["downloadHttpStatus"] = image.status_code
                    if attempt == 1 and image.status_code in (502, 503, 504):
                        continue
                    image.raise_for_status()
                    content_type = image.headers.get("content-type", "").partition(";")[0].strip().lower()
                    if content_type not in ("image/png", "image/jpeg", "image/webp", "application/octet-stream"):
                        raise ImageGenerationError("IMAGE_DOWNLOAD_FAILED")
                    data = bytearray()
                    async for chunk in image.aiter_bytes(chunk_size=65536):
                        if len(data) + len(chunk) > MAX_IMAGE_BYTES:
                            raise ImageGenerationError("IMAGE_DOWNLOAD_FAILED")
                        data.extend(chunk)
                measures["downloadBytes"] = len(data)
                return bytes(data)
            except httpx.TransportError:
                # Only repeat the same uncredentialed GET, under the original deadline.
                if attempt == 2:
                    raise ImageGenerationError("IMAGE_DOWNLOAD_FAILED") from None
    except httpx.HTTPError:
        raise ImageGenerationError("IMAGE_DOWNLOAD_FAILED") from None
    finally:
        measures["downloadMs"] = int((perf_counter() - started) * 1000)


@observe_image("IMAGE_BATCH")
async def generate_story_illustrations(
    settings: ImageSettings, illustration_scenes: list[str], *, page_casts: list[dict[str, str]], topic: str, scene: str,
    diagnostics: dict | None = None,
    allow_partial: bool = False,
) -> list[dict | ImageGenerationError]:
    if allow_partial:
        # The synchronous API already dispatches pages concurrently. Bound each independently.
        async def generate_one(description, cast):
            try:
                assets = await generate_story_illustrations(
                    settings, [description], page_casts=[cast], topic=topic, scene=scene)
            except ImageGenerationError as issue:
                return issue
            return assets[0]

        return await asyncio.gather(*(generate_one(description, cast)
                                      for description, cast in zip(illustration_scenes, page_casts, strict=True)))
    art_direction = (
        "一幅满版的温暖手绘水彩插画，构图简洁，单一连续场景，柔和自然光。"
        "画面完整、无字、无标识，适合3至6岁亲子共读。不含暴力或成人内容。"
        f"全书以{topic}为线索，延续{scene}的氛围。"
    )
    measures = [dict() for _ in illustration_scenes]
    if diagnostics is not None:
        measures[0] = diagnostics
    try:
        async with asyncio.timeout(IMAGE_GENERATION_SECONDS):
            async with httpx.AsyncClient(follow_redirects=False, trust_env=False,
                                         timeout=IMAGE_GENERATION_SECONDS) as client:
                async with asyncio.TaskGroup() as group:
                    jobs = [group.create_task(_generate_page(client, settings, art_direction, description, cast, item))
                            for description, cast, item in zip(illustration_scenes, page_casts, measures, strict=True)]
            data = [job.result() for job in jobs]
            try:
                assets = await run_in_threadpool(pin_generated_illustrations, data)
            except GeneratedImageDecodeError:
                measures[0]["decoded"] = False
                raise ImageGenerationError("IMAGE_DECODE_FAILED") from None
            except (MediaDependencyError, OSError):
                # Retry the local save with the same bytes. Never repeat the provider POST.
                measures[0]["decoded"] = True
                assets = await run_in_threadpool(pin_generated_illustrations, data)
            measures[0]["decoded"] = True
    except ExceptionGroup as group:
        issue = group.exceptions[0]
        if isinstance(issue, ImageGenerationError):
            raise issue from None
        raise ImageGenerationError(unknown=True) from None
    except TimeoutError:
        downloaded = "downloadBytes" in measures[0]
        code = "IMAGE_STORAGE_FAILED" if downloaded else (
            "IMAGE_DOWNLOAD_FAILED" if measures[0].get("httpStatus") == 200 else "IMAGE_PROVIDER_TIMEOUT")
        raise ImageGenerationError(code, unknown=code == "IMAGE_PROVIDER_TIMEOUT") from None
    except (MediaDependencyError, OSError):
        raise ImageGenerationError("IMAGE_STORAGE_FAILED") from None
    return assets
