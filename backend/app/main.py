"""Shared business, model and speech API host."""

import asyncio
import logging
import os
import sqlite3
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTasks as StarletteBackgroundTasks
from starlette.exceptions import HTTPException

from app.api.v1.health import router as health_router
from app.api.v1.auth import router as auth_router
from app.api.v1.admin import router as admin_router
from app.api.v1.admin_console import router as admin_console_router
from app.api.v1.profiles import router as profiles_router
from app.api.v1.storybooks import router as storybooks_router
from app.api.v1.story_generations import router as story_generations_router
from app.api.v1.voice import router as voice_router
from app.api.v1.reading_sessions import router as reading_sessions_router
from app.api.v1.reading_history import router as reading_history_router
from app.api.v1.guidance import router as guidance_router
from app.api.v1.yaya_memories import router as yaya_memories_router
from app.adapters.model import ModelAdapter
from app.config import Settings
from app.db import yaya_agent as yaya_db
from app.db import yaya_memory as memory_db
from app.db import operational_events as operations
from app.db import library_edition_migration
from app.errors import ServiceError
from app.model_gateway import ModelGateway
from app.speech_config import SpeechSettings
from app.voice_gateway import VoiceGateway
from app.services.voice_access import VoiceAuthenticator
from app.services.voice_auth import GuardianVoiceAuthenticator
from app.services.voice_media import VoiceMediaStore
from app.services.reading_reports import recover_pending_reports
from app.services.device_operations import maintain_devices
from app.services.device_release import approved_a_route_registration
from app.services import workshop_jobs
from app.services.yaya_agent import YayaAgent
from app.services.yaya_agent_config import YayaSettings
from app.services.yaya_memory.worker import worker as memory_worker

logger = logging.getLogger("zhiya.http")


def create_app(settings: Settings | None = None, speech_settings: SpeechSettings | None = None,
               *, voice_auth: VoiceAuthenticator | None = None, yaya_settings: YayaSettings | None = None,
               isolated_device_routes: bool = False, sealed_device_b_routes: bool = False,
               yaya_memory_enabled: bool | None = None) -> FastAPI:
    if sealed_device_b_routes and not isolated_device_routes:
        raise ValueError("sealed B routes require explicit isolated A factory")
    config = settings if settings is not None else Settings.from_env()
    speech_config = speech_settings if speech_settings is not None else SpeechSettings.from_env()
    yaya_config = yaya_settings if yaya_settings is not None else YayaSettings.from_env()
    memory_default = "true" if yaya_config.mode != "off" else "false"
    memory_requested = (os.getenv("YAYA_MEMORY_ENABLED", memory_default) == "true"
                        if yaya_memory_enabled is None else yaya_memory_enabled)
    if memory_requested and yaya_config.mode == "off":
        raise ValueError("YAYA_MEMORY_ENABLED requires an enabled YAYA_AGENT2_MODE")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    # HTTPX info/debug logs include provider URLs; keep this bootstrap's logs metadata-only.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from app.services import guardian_deletion
        library_edition_migration.migrate()
        app.state.guardian_deletion_available = guardian_deletion.before_serving()
        # Single-worker first release: settle leftover PENDING reports before serving requests.
        recover_pending_reports()
        operations.maintain()
        maintain_devices()
        async with ModelGateway(config) as gateway, VoiceGateway(speech_config) as voice_gateway, AsyncExitStack() as stack:
            app.state.model_settings = config
            app.state.model_gateway = gateway
            app.state.model_adapter = ModelAdapter(gateway)
            app.state.voice_gateway = voice_gateway
            memory_task = None
            if yaya_config.mode != "off":
                yaya_db.install()
                yaya_gateway = await stack.enter_async_context(ModelGateway(yaya_config.model))
                app.state.yaya_agent = YayaAgent(yaya_config, yaya_gateway)
                if memory_requested:
                    try:
                        memory_db.install()
                    except sqlite3.Error as exc:
                        raise RuntimeError("Yaya memory migration failed; check database readiness") from exc
                    else:
                        app.state.yaya_memory_enabled = True
                        app.state.yaya_agent.memory_enabled = True
                        memory_task = asyncio.create_task(memory_worker(app.state.yaya_agent))

            async def expire_usage():
                while True:
                    await asyncio.sleep(3600)
                    await asyncio.to_thread(operations.maintain)
                    await asyncio.to_thread(maintain_devices)
                    try:
                        await asyncio.to_thread(yaya_db.expire, yaya_config)
                    except Exception as exc:
                        logger.warning("yaya ledger cleanup failed error=%s", type(exc).__name__)

            usage_task = asyncio.create_task(expire_usage())
            async def expire_audio():
                while True:
                    await asyncio.sleep(30)
                    app.state.voice_media.expire()
                    if app.state.device_routes_registered:
                        await asyncio.to_thread(maintain_devices)
            expiry_task = asyncio.create_task(expire_audio())
            workshop_task = asyncio.create_task(workshop_jobs.worker(app))
            try:
                yield
            finally:
                expiry_task.cancel()
                usage_task.cancel()
                workshop_task.cancel()
                if memory_task is not None:
                    memory_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await memory_task
                with suppress(asyncio.CancelledError):
                    await workshop_task
                with suppress(asyncio.CancelledError):
                    await expiry_task
                with suppress(asyncio.CancelledError):
                    await usage_task
                app.state.voice_media.clear()

    app = FastAPI(title="知芽后端", version="0.1.0", lifespan=lifespan)
    app.state.yaya_agent = YayaAgent(yaya_config)
    app.state.yaya_memory_enabled = False
    app.state.voice_auth = voice_auth if voice_auth is not None else GuardianVoiceAuthenticator()
    app.state.voice_media = VoiceMediaStore()
    app.state.speech_settings = speech_config
    app.state.isolated_device_routes = isolated_device_routes
    app.state.sealed_device_b_routes = sealed_device_b_routes is True
    # No automatic gate enable, schema install, or B route registration.
    app.state.device_routes_registered = isolated_device_routes or approved_a_route_registration()

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = uuid4().hex
        request.state.deferred_reports = []
        started = perf_counter()
        events = []
        token = operations.capture.set(events)
        try:
            try:
                response = await call_next(request)
            except Exception:
                error = ServiceError("INTERNAL_ERROR", "服务暂时不可用", 500)
                response = JSONResponse(error.as_response(request.state.request_id), status_code=500)
            route = request.scope.get("route")
            route_path = getattr(route, "path", "")
            path = request.scope.get("path", "")
            device_path = path == "/api/v1/devices" or path.startswith("/api/v1/devices/")
            passive_sync = route_path == "/api/v1/reading-sessions/{session_id}" and request.query_params.get("view") == "device-sync"
            device_consent_path = path.startswith('/api/v1/child-profiles/') and '/device-consents' in path
            if device_path or passive_sync or device_consent_path:
                response.headers["Cache-Control"] = "private, no-store"
                if path.startswith("/api/v1/devices/me/media/"):
                    response.headers["X-Content-Type-Options"] = "nosniff"
            if route_path.startswith("/api/v1/child-profiles/{profile_id}/memor"):
                response.headers["Cache-Control"] = "private, no-store"
            # Avoid individual success audit rows on high-frequency private reads.
            quiet_read = response.status_code < 400 and request.method == "GET" and (passive_sync or route_path in {
                "/api/v1/devices/me/assignment", "/api/v1/devices/me/media/{resource_key}", "/api/v1/devices/pairing-sessions"})
            duration = int((perf_counter() - started) * 1000)
            if not quiet_read and route_path.startswith("/api/v1/") and (route_path != "/api/v1/health" or response.status_code >= 400):
                level = "OK"
                if response.status_code in (401, 403):
                    level = "DENIED"
                elif response.status_code >= 400:
                    level = "FAILED"
                operations.record("HTTP", level, duration=duration, status=response.status_code, route=route_path)
        finally:
            operations.capture.reset(token)
        deferred = getattr(request.state, "deferred_reports", None)
        if deferred or events:
            bg = StarletteBackgroundTasks()
            if events:
                bg.add_task(operations.persist, request.state.request_id, tuple(events))
            if response.background is not None:
                bg.add_task(response.background)
            for fn, args, kwargs in deferred or ():
                bg.add_task(fn, *args, **kwargs)
            response.background = bg
        response.headers["X-Request-ID"] = request.state.request_id
        logger.info("http_request request_id=%s route=%s status=%d duration_ms=%d",
                    request.state.request_id, getattr(route, "path", "<unmatched>"),
                    response.status_code, int((perf_counter() - started) * 1000))
        performance = getattr(request.state, "performance", None)
        if performance:
            logger.info("http_performance request_id=%s status=%d bytes=%s %s", request.state.request_id,
                        response.status_code, response.headers.get("Content-Length", "0"),
                        " ".join(f"{key}={value}" for key, value in performance.items()))
        return response

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError):
        return JSONResponse(exc.as_response(request.state.request_id), status_code=exc.status_code)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code, message = {
            404: ("NOT_FOUND", "请求的资源不存在"),
            405: ("METHOD_NOT_ALLOWED", "请求方法不支持"),
        }.get(exc.status_code, ("HTTP_ERROR", "请求未能完成"))
        error = ServiceError(code, message, exc.status_code)
        return JSONResponse(error.as_response(request.state.request_id),
                            status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, _exc: RequestValidationError):
        error = ServiceError("VALIDATION_ERROR", "请求参数不符合要求", 422)
        return JSONResponse(error.as_response(request.state.request_id), status_code=422)

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(admin_console_router)
    app.include_router(profiles_router)
    app.include_router(yaya_memories_router)
    app.include_router(storybooks_router)
    app.include_router(story_generations_router)
    app.include_router(voice_router)
    app.include_router(reading_sessions_router)
    app.include_router(reading_history_router)
    app.include_router(guidance_router)
    # Default public app is unchanged; A release registration needs separate
    # explicit approval and usable keys. B routes remain unregistered.
    if app.state.device_routes_registered:
        from app.api.v1.devices import router as device_router
        app.include_router(device_router)
    if app.state.sealed_device_b_routes:
        from app.api.v1.device_paid import router as paid_device_router
        app.include_router(paid_device_router)
        from app.api.v1.device_guardian_consents import router as guardian_device_consent_router
        app.include_router(guardian_device_consent_router)

    return app


app = create_app()
