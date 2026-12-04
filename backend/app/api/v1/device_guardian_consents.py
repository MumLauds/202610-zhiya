"""Guardian-only management boundary. No grant path before policy approval."""
import sqlite3
import time
from contextlib import closing

from fastapi import APIRouter, Request, Path
from starlette.concurrency import run_in_threadpool

from app.api.v1.auth import _identify
from app.api.v1.devices import failure, success, NO_STORE, read_body
from app.db.connection import connect
from app.db import device_guardian_consent as consent
from app.services.device_auth import DeviceAuthError
from app.db.device_release_migration import RELEASE_SCHEMA_VERSION

router=APIRouter(prefix="/api/v1/child-profiles")


def manage(request,profile_id,operation=None):
    if not getattr(request.app.state,"sealed_device_b_routes",False):
        return failure(request,DeviceAuthError(404,"RESOURCE_NOT_FOUND"))
    write=request.method!="GET"
    try:
        with closing(connect(timeout=0.5)) as db,db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if request.headers.getlist("authorization") or len(request.headers.getlist("cookie"))!=1:
                raise DeviceAuthError(401,"AUTH_REQUIRED")
            now=int(time.time()*1000)
            principal,denial=_identify(db,request,csrf=write,now=now)
            if denial is not None:
                denial.headers.update(NO_STORE)
                return denial
            if principal is None or principal.role!="GUARDIAN" or principal.auth_session_id is None:
                raise DeviceAuthError(403,"FORBIDDEN")
            if not db.execute("SELECT 1 FROM child_profiles WHERE id=? AND guardian_id=?",
                              (profile_id,principal.guardian_id)).fetchone():
                raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
            if operation is not None and operation not in consent.OPERATIONS:
                raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
            seal=db.execute("SELECT schema_version,outbound_enabled FROM device_b_release_state WHERE id=1").fetchone()
            if seal is None or tuple(seal)!=(RELEASE_SCHEMA_VERSION,0):
                raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
            if request.method=="PUT":
                # Never issue a grant or create a misleading consent record
                # for a not-yet-approved notice or processing purpose.
                raise DeviceAuthError(403,"CAPABILITY_UNAVAILABLE")
            if request.method=="DELETE":
                consent.revoke(db,profile_id,operation)
            return success(request,consent.status(db,profile_id,now),200)
    except DeviceAuthError as exc:
        return failure(request,exc)
    except sqlite3.Error:
        return failure(request,DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE"))


async def dispatch(request,profile_id,operation=None):
    try:
        if request.query_params.multi_items():
            raise DeviceAuthError(422,"VALIDATION_ERROR")
        # Disabled grant is rejected without reading any personal data.
        if request.method!="PUT":
            await read_body(request,False)
        return await run_in_threadpool(manage,request,profile_id,operation)
    except DeviceAuthError as exc:
        return failure(request,exc)


@router.get("/{profile_id}/device-consents")
async def get_consents(request:Request,profile_id:int=Path(ge=1,le=9007199254740991)):
    return await dispatch(request,profile_id)


@router.put("/{profile_id}/device-consents/{operation}")
async def grant(request:Request,operation:str,profile_id:int=Path(ge=1,le=9007199254740991)):
    return await dispatch(request,profile_id,operation)


@router.delete("/{profile_id}/device-consents/{operation}")
async def revoke(request:Request,operation:str,profile_id:int=Path(ge=1,le=9007199254740991)):
    return await dispatch(request,profile_id,operation)
