"""API-022/023 and audio part of API-024; no client-supplied text or identity."""

import asyncio
import hashlib
import json
import re
import sqlite3
from time import perf_counter
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException

from app.api.v1.auth import authorized_db
from app.services.story_media import SEED_COVER_SOURCE_REF
from app.api.v1.storybooks import owned_generation_version, readable_story_version
from app.audio_conversion import MAX_UPLOAD_BYTES, normalize_recording
from app.errors import ServiceError
from app.schemas.voice import PageVoiceRequest, SynthesisRequest
from app.services.story_media import (
    ImageVariant, MediaDependencyError, delivery_image, freeze_approval_page_media, parse_asset_key, read_pinned_asset_bytes,
)
from app.services.voice_access import VoicePrincipal, read_voice_source, recheck_source

router = APIRouter(prefix="/api/v1")


def invalid():
    return ServiceError("VALIDATION_ERROR", "请求参数不符合要求", 422)


async def authenticate(request, *, write):
    principal = await request.app.state.voice_auth.authenticate(request, write=write)
    if not isinstance(principal, VoicePrincipal):
        raise ServiceError("VOICE_AUTH_NOT_CONFIGURED", "语音业务认证未正确接入", 503)
    return principal


async def refresh(request, principal, snapshot, *, write):
    if await authenticate(request, write=write) != principal:
        raise ServiceError("RESOURCE_NOT_FOUND", "请求的资源不存在", 404)
    recheck_source(principal, snapshot)


async def bounded_body(request, limit):
    body = bytearray()
    try:
        async with asyncio.timeout(10):
            async for chunk in request.stream():
                if len(body) + len(chunk) > limit:
                    raise ServiceError("UPLOAD_TOO_LARGE", "上传超过大小限制", 413)
                body.extend(chunk)
    except TimeoutError:
        raise ServiceError("UPLOAD_TIMEOUT", "上传超时，请重新录音", 504) from None
    return bytes(body)


async def operation_until_disconnect(request, operation):
    async def watch():
        while not await request.is_disconnected():
            await asyncio.sleep(0.1)

    work, watcher = asyncio.create_task(operation), asyncio.create_task(watch())
    try:
        done, _ = await asyncio.wait((work, watcher), return_when=asyncio.FIRST_COMPLETED)
        if watcher in done:
            raise asyncio.CancelledError
        return await work
    finally:
        for task in (work, watcher):
            if not task.done():
                task.cancel()
        await asyncio.gather(work, watcher, return_exceptions=True)


@router.post("/voice/transcriptions", openapi_extra={"requestBody": {"required": True, "content": {
    "multipart/form-data": {"schema": {"type": "object", "required": ["file", "readingSessionId", "pageNumber", "revision"],
        "properties": {"file": {"type": "string", "format": "binary"}, **PageVoiceRequest.model_json_schema()["properties"]}}}}}})
async def transcribe(request: Request):
    principal = await authenticate(request, write=True)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise ServiceError("UNSUPPORTED_MEDIA_TYPE", "请使用录音文件上传格式", 415)
    body = await bounded_body(request, MAX_UPLOAD_BYTES + 65536)

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    # Parsing a bounded buffer prevents multipart headers/parts bypassing the upload limit.
    parsed_request = Request(request.scope, receive)
    try:
        async with parsed_request.form(max_files=1, max_fields=3, max_part_size=128) as form:
            if len(form.multi_items()) != 4 or set(form) != {"file", "readingSessionId", "pageNumber", "revision"}:
                raise invalid()
            upload = form["file"]
            if not isinstance(upload, UploadFile):
                raise invalid()
            values = {}
            for key in ("readingSessionId", "pageNumber", "revision"):
                value = form[key]
                if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,16}", value):
                    raise invalid()
                values[key] = int(value)
            fields = PageVoiceRequest.model_validate(values)
            snapshot = read_voice_source(principal, session_id=fields.reading_session_id,
                                         page_number=fields.page_number, revision=fields.revision)
            audio = await upload.read(MAX_UPLOAD_BYTES + 1)
            media_type = upload.content_type or ""
    except (ValidationError, HTTPException):
        raise invalid() from None
    # The multipart context has closed its spooled files before conversion/provider I/O.
    async def recognize():
        wav = await normalize_recording(audio, media_type)
        await refresh(request, principal, snapshot, write=True)
        result = await request.app.state.voice_gateway.transcribe(audio=wav, media_type="audio/wav")
        await refresh(request, principal, snapshot, write=True)
        return {"data": {"text": result.text, "status": "RECOGNIZED", "reliable": result.reliable},
                "requestId": request.state.request_id}

    with request.app.state.voice_media.claim(snapshot.session_id):
        return await operation_until_disconnect(request, recognize())


@router.post("/voice/syntheses", status_code=201, openapi_extra={"requestBody": {"required": True,
    "content": {"application/json": {"schema": SynthesisRequest.model_json_schema()}}}})
async def synthesize(request: Request):
    principal = await authenticate(request, write=True)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise ServiceError("UNSUPPORTED_MEDIA_TYPE", "请使用 JSON 请求格式", 415)
    try:
        fields = SynthesisRequest.model_validate(json.loads(await bounded_body(request, 4096)))
    except (ValidationError, ValueError, RecursionError):
        raise invalid() from None
    snapshot = read_voice_source(principal, session_id=fields.reading_session_id,
                                 page_number=fields.page_number, revision=fields.revision,
                                 event_id=fields.interaction_event_id, visit_scoped=fields.preload, read_reply=fields.read_reply,
                                 replay_event=fields.replay_event)
    config = request.app.state.speech_settings
    if not config.tts_configured:
        raise ServiceError("TTS_NOT_CONFIGURED", "语音合成尚未配置", 503)
    store = request.app.state.voice_media
    # Profile preference persistence is not in the current schema; use configured default/NORMAL.
    voice_id, speech_rate = config.tts_voice, "NORMAL"

    async def generate():
        await refresh(request, principal, snapshot, write=True)
        audio = await request.app.state.voice_gateway.synthesize(text=snapshot.text, voice_id=voice_id, speech_rate=speech_rate)
        await refresh(request, principal, snapshot, write=True)
        return store.put(principal, snapshot, voice_id, speech_rate, config.tts_model, audio)

    found = store.find(principal, snapshot, voice_id, speech_rate, config.tts_model)
    if found is not None:
        await refresh(request, principal, snapshot, write=True)
        key, media = found
    else:
        with store.claim(snapshot.session_id):
            key, media = await operation_until_disconnect(request, generate())
    return {"data": {"audioUrl": f"/api/v1/media/{key}",
                     "expiresAt": datetime.fromtimestamp(media.expires_at, timezone.utc).isoformat().replace("+00:00", "Z")},
            "requestId": request.state.request_id}


def _unavailable_read() -> ServiceError:
    exc = ServiceError("DEPENDENCY_UNAVAILABLE", "服务暂不可用", 503)
    exc.retryable = True
    return exc


def _read_story_image(request: Request, version_id: int, page_no: int | None, variant: ImageVariant | None) -> Response:
    timings = request.state.performance = {}
    try:
        for cache_write in (False, True):
            with authorized_db(request, cache_write=cache_write, allow_admin=True) as (db, principal, failure):
                if failure is not None:
                    return failure
                if principal.role == "ADMIN":
                    version = db.execute(
                        """SELECT v.* FROM story_versions v JOIN storybooks b ON b.id=v.storybook_id
                           WHERE v.id=? AND b.source_type='LIBRARY' AND ((? IS NOT NULL
                             AND v.status IN ('DRAFT','PENDING_REVIEW','PUBLISHED')) OR
                             (v.source_ref=? AND v.status IN ('DRAFT','PENDING_REVIEW','PUBLISHED','RETIRED')) OR
                             (v.status='RETIRED' AND v.version_no>1 AND v.source_ref IS NULL
                              AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL AND EXISTS
                              (SELECT 1 FROM story_versions origin WHERE origin.storybook_id=v.storybook_id
                               AND origin.source_ref=?)))""",
                        (version_id, page_no, SEED_COVER_SOURCE_REF, SEED_COVER_SOURCE_REF),
                    ).fetchone()
                    preview = page_no is not None and version is not None and version["status"] in ('DRAFT','PENDING_REVIEW')
                else:
                    version = readable_story_version(db, principal, version_id)
                    if version is None and page_no is None and principal.role == "GUARDIAN":
                        version = db.execute("""SELECT v.* FROM story_versions v JOIN storybooks b ON b.id=v.storybook_id
                            WHERE v.id=? AND b.source_type='LIBRARY' AND v.status='RETIRED'
                            AND (v.source_ref=? OR (v.version_no>1 AND v.source_ref IS NULL AND EXISTS
                                (SELECT 1 FROM story_versions origin WHERE origin.storybook_id=v.storybook_id AND origin.source_ref=?)))
                            AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL AND EXISTS
                            (SELECT 1 FROM reading_sessions s JOIN child_profiles p ON p.id=s.profile_id
                             WHERE s.version_id=v.id AND p.guardian_id=?)""",
                            (version_id, SEED_COVER_SOURCE_REF, SEED_COVER_SOURCE_REF, principal.guardian_id)).fetchone()
                    preview = version is None and page_no is not None and principal.role == "GUARDIAN"
                    if preview:
                        version = owned_generation_version(db, principal.guardian_id, version_id)
                if not version:
                    raise ServiceError("RESOURCE_NOT_FOUND", "请求的资源不存在", 404)
                if preview and json.loads(version["approved_page_media_json"] or "{}").get(str(page_no)) is None:
                    if db.execute("SELECT 1 FROM story_pages WHERE version_id = ? AND page_no = ?",
                                  (version_id, page_no)).fetchone() is None:
                        raise ServiceError("RESOURCE_NOT_FOUND", "请求的资源不存在", 404)
                    if not cache_write:
                        continue
                    version = dict(version)
                    version["approved_page_media_json"] = freeze_approval_page_media(db, version, preview_page_no=page_no)
                asset = read_pinned_asset_bytes(db, version, page_no, timings=timings)
                if asset is None:
                    raise ServiceError("RESOURCE_NOT_FOUND", "请求的资源不存在", 404)
                break
        data, media_type = asset
        variant_started = perf_counter()
        try:
            data, media_type = delivery_image(data, media_type, variant, timings=timings)
        except (OSError, ValueError):
            # Encoding failures do not prevent the already verified original from loading.
            timings['variant_cache'] = 'fallback'
        timings['variant_ms'] = round((perf_counter() - variant_started) * 1000, 2)
        if preview or version["status"] in ("DRAFT", "PENDING_REVIEW"):
            return Response(data, media_type=media_type, headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            })
        etag = '"' + hashlib.sha256(data).hexdigest() + '"'
        headers = {
            "Cache-Control": "private, no-cache",
            "Vary": "Cookie",
            "ETag": etag,
            "X-Content-Type-Options": "nosniff",
        }
        validators = request.headers.getlist("if-none-match")
        if any(tag.strip().removeprefix("W/") in (etag, "*")
               for value in validators for tag in value.split(",")):
            return Response(status_code=304, headers=headers)
        return Response(data, media_type=media_type, headers=headers)
    except (sqlite3.Error, MediaDependencyError):
        raise _unavailable_read() from None


@router.get("/media/{resource_key}", response_class=Response,
            responses={200: {"content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}},
                                         "image/png": {"schema": {"type": "string", "format": "binary"}},
                                         "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                                         "image/webp": {"schema": {"type": "string", "format": "binary"}}}}})
async def media(request: Request, resource_key: str, variant: ImageVariant | None = None):
    asset_target = parse_asset_key(resource_key)
    if asset_target is not None:
        return await run_in_threadpool(_read_story_image, request, *asset_target, variant)
    try:
        principal = await authenticate(request, write=False)
        store = request.app.state.voice_media
        if re.fullmatch(r"audio-[A-Za-z0-9_-]{32}", resource_key):
            value = store.get(resource_key)
        else:
            store.expire()
            value = None
        if value is None or value.principal != principal:
            raise ServiceError("RESOURCE_NOT_FOUND", "请求的资源不存在", 404)
        recheck_source(principal, value.snapshot)
    except ServiceError as exc:
        if exc.status_code == 503 and exc.code == "DEPENDENCY_UNAVAILABLE":
            # Retrying this GET only rechecks access and reads existing audio; it never synthesizes.
            exc.retryable = True
        raise
    return Response(value.audio, media_type="audio/wav", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": 'inline; filename="speech.wav"',
    })
