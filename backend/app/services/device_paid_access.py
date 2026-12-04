"""Formal H09 B scope boundary, sealed release v1.

Do not extend device_auth.SCOPES: an A bearer alone cannot confer paid
authority. No imported simulation policies, model/voice gateways or callbacks.
The only outcome of a valid B scope check in release v1 is a denial.
"""
import sqlite3
from types import MappingProxyType

from app.db.device_release_migration import RELEASE_SCHEMA_VERSION
from app.services.device_auth import DeviceAuthError, authenticate_device

PAID_SCOPES=MappingProxyType({"ask":"reading:ask","asr":"voice:asr","tts":"voice:tts"})
AUDIO_SCOPE="media:audio"
B_SCOPES=frozenset((*PAID_SCOPES.values(),AUDIO_SCOPE))


def require_paid_scope(db,config,*,authorization,cookies,now_ms,scope=None,operation=None):
    """Authenticate the live A principal, resolve the server-selected B scope,
    and deny before reading any payload or acquiring execution authority.

    Unknown receipt operation is not a resource. Missing/corrupt migration
    is a dependency failure, not permission to use the prototype tables.
    Deliberately has no success path in this release.
    """
    authenticate_device(db,config,authorization=authorization,cookies=cookies,
                        now_ms=now_ms,required_scope="assignment:read")
    if operation is not None:
        if scope is not None or operation not in PAID_SCOPES:
            raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
        scope=PAID_SCOPES[operation]
    if scope not in B_SCOPES:
        raise DeviceAuthError(403,"FORBIDDEN")
    try:
        row=db.execute("SELECT schema_version,outbound_enabled FROM device_b_release_state WHERE id=1").fetchone()
    except sqlite3.Error:
        raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE") from None
    if row is None or tuple(row)!=(RELEASE_SCHEMA_VERSION,0):
        raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
    # This unconditional denial is an independent code seal. Even tampering
    # with the database CHECK or draft gate/consent cannot make this succeed.
    raise DeviceAuthError(403,"CAPABILITY_UNAVAILABLE")
