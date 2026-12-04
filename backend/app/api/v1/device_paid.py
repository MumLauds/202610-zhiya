"""H09 B routes, formal request boundary but no dispatch in sealed release.

Explicit isolated app factory only. Requests are denied before consuming
JSON or WAV bodies; no temporary files, receipts or provider traffic.
"""
import sqlite3
import time
from contextlib import closing

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from app.api.v1.devices import failure, device_headers
from app.db.connection import connect
from app.services.device_auth import DeviceConfig, DeviceAuthError
from app.services.device_paid_access import require_paid_scope, PAID_SCOPES, AUDIO_SCOPE

router=APIRouter(prefix="/api/v1/devices/me")


def _deny(request,scope,operation):
    if not getattr(request.app.state,"sealed_device_b_routes",False):
        return failure(request,DeviceAuthError(404,"RESOURCE_NOT_FOUND"))
    authorization,cookies=device_headers(request)
    try:
        with closing(connect(timeout=0.2)) as db,db:
            db.execute("BEGIN")
            require_paid_scope(db,DeviceConfig.from_env(),authorization=authorization,cookies=cookies,
                               now_ms=int(time.time()*1000),scope=scope,operation=operation)
        # Fail closed even if a future helper accidentally returns normally.
        return failure(request,DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE"))
    except DeviceAuthError as exc:
        return failure(request,exc)
    except sqlite3.Error:
        return failure(request,DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE"))


async def deny_paid(request,*,scope=None,operation=None):
    return await run_in_threadpool(_deny,request,scope,operation)


@router.post("/questions")
async def ask(request:Request):
    return await deny_paid(request,scope=PAID_SCOPES["ask"])


@router.post("/voice/transcriptions")
async def asr(request:Request):
    return await deny_paid(request,scope=PAID_SCOPES["asr"])


@router.post("/voice/syntheses")
async def tts(request:Request):
    return await deny_paid(request,scope=PAID_SCOPES["tts"])


@router.get("/paid-operations/{operation}")
async def receipt(request:Request,operation:str):
    return await deny_paid(request,operation=operation)


async def deny_audio(request):
    return await deny_paid(request,scope=AUDIO_SCOPE)
