"""Independent H10-A device authorization. No Web Principal or HTTP routes."""
import base64
import hashlib
import hmac
import os
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Sequence

SCOPES = frozenset({'assignment:read', 'reading:page-change', 'media:image'})
KEY_NAMES = ('ZHIYA_DEVICE_TOKEN_HMAC_KEY', 'ZHIYA_DEVICE_CODE_HMAC_KEY', 'ZHIYA_DEVICE_MEDIA_HMAC_KEY')


class DeviceAuthError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def decode32(value: str) -> bytes:
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9_-]{43}', value) is None:
        raise ValueError('invalid canonical device value')
    raw = base64.urlsafe_b64decode(value + '=')
    if len(raw) != 32 or base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=') != value:
        raise ValueError('invalid canonical device value')
    return raw


@dataclass(frozen=True)
class DeviceConfig:
    enabled: bool = False
    keys: tuple[bytes, ...] = field(default=(), repr=False)

    @property
    def usable(self) -> bool:
        return self.enabled is True and len(self.keys) == 3 and all(type(k) is bytes and len(k) == 32 for k in self.keys) and len(set(self.keys)) == 3

    @property
    def key_version(self) -> str:
        if not self.usable:
            raise DeviceAuthError(503, 'DEPENDENCY_UNAVAILABLE')
        return hashlib.sha256(b'zhiya-device-key-set-v1\0' + b''.join(self.keys)).hexdigest()

    @classmethod
    def from_env(cls):
        if os.getenv('ZHIYA_DEVICE_API_ENABLED', 'false').strip().lower() != 'true':
            return cls()
        try:
            result = cls(True, tuple(decode32(os.getenv(name, '')) for name in KEY_NAMES))
            return result if result.usable else cls()
        except ValueError:
            return cls()  # No secret details in logs or exceptions.


def device_token_digest(config: DeviceConfig, token: str) -> str:
    if not config.usable:
        raise DeviceAuthError(503, 'DEPENDENCY_UNAVAILABLE')
    return hmac.new(config.keys[0], b'zhiya-device-token-v1\0' + decode32(token), hashlib.sha256).hexdigest()


def device_code_digest(config: DeviceConfig, code: str) -> str:
    if not config.usable:
        raise DeviceAuthError(503, 'DEPENDENCY_UNAVAILABLE')
    if not isinstance(code, str) or re.fullmatch(r'[0-9]{8}', code) is None:
        raise ValueError('invalid device code')
    return hmac.new(config.keys[1], b'zhiya-device-code-v1\0' + code.encode('ascii'), hashlib.sha256).hexdigest()


def recent_authentication(authenticated_at, now_ms: int) -> bool:
    return type(authenticated_at) is int and type(now_ms) is int and 0 <= now_ms - authenticated_at <= 300000


def require_transaction(db):
    if not db.in_transaction or db.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
        raise sqlite3.OperationalError('device operation requires caller transaction and foreign keys')


def read_state(db):
    return db.execute('SELECT enabled,auth_epoch,key_version FROM device_auth_state WHERE id=1').fetchone()


def disable_device_gate(db, now_ms: int, *, reason: str = 'DISABLED', force_epoch: bool = False):
    """Caller holds BEGIN IMMEDIATE. No network I/O. Idempotent ordinary shutdown."""
    require_transaction(db)
    if reason not in {'DISABLED','KEY_ROTATED','RESTORED'}:
        raise ValueError('invalid gate reason')
    state = read_state(db)
    if state is None:
        raise sqlite3.OperationalError('device state missing')
    changed = db.execute("""UPDATE device_pairings SET status='REVOKED', terminal_at=?,terminal_reason=?,
        code_digest=NULL,token_digest=NULL WHERE status IN ('PENDING','ACTIVE')""", (now_ms, reason)).rowcount
    db.execute('UPDATE device_auth_state SET enabled=0, auth_epoch=auth_epoch+? WHERE id=1',
               (int(bool(state[0] or changed or force_epoch)),))


def reconcile_device_gate(db, config: DeviceConfig, now_ms: int):
    """Startup/reconfiguration only. Does not enable routes or authorize new pairings."""
    require_transaction(db)
    state = read_state(db)
    if state is None:
        raise sqlite3.OperationalError('device state missing')
    if not config.usable or not state[0]:
        disable_device_gate(db, now_ms)
    elif state[2] != config.key_version:
        disable_device_gate(db, now_ms, reason='KEY_ROTATED')


def reset_after_restore(db, config: DeviceConfig, now_ms: int):
    """Offline operator step only, after independent fresh key generation; never auto-enable.
    Caller must stop all workers, clear old private media and complete restore checks separately.
    A database cannot detect its own wholesale rollback.
    """
    require_transaction(db)
    state = read_state(db)
    if state is None or not config.usable or state[2] == config.key_version:
        raise DeviceAuthError(503, 'DEPENDENCY_UNAVAILABLE')
    disable_device_gate(db, now_ms, reason='RESTORED', force_epoch=True)
    db.execute('UPDATE device_auth_state SET key_version=? WHERE id=1', (config.key_version,))


@dataclass(frozen=True)
class DevicePrincipal:
    pairing_id: str
    generation: str
    device_id: str
    guardian_id: int
    issued_by_session_id: int
    profile_id: int
    session_id: int
    version_id: int
    expires_at: int
    auth_epoch: int


def authenticate_device(db, config: DeviceConfig, *, authorization: Sequence[str], cookies: Sequence[str],
                        required_scope: str, now_ms: int) -> DevicePrincipal:
    """Use raw header lists (duplicates rejected), within the same DB snapshot as protected work.
    Writes must start BEGIN IMMEDIATE and call again before writing. A2 must wire durable
    upstream invalidation in authoritative transactions; this read check is not sufficient alone.
    """
    require_transaction(db)
    if not config.usable or type(now_ms) is not int or now_ms < 0:
        raise DeviceAuthError(401, 'AUTH_REQUIRED')
    if cookies or len(authorization) != 1:
        raise DeviceAuthError(401, 'AUTH_REQUIRED')
    match = re.fullmatch(r'(?i:Bearer) ([A-Za-z0-9_-]{43})', authorization[0])
    if not match:
        raise DeviceAuthError(401, 'AUTH_REQUIRED')
    try:
        digest = device_token_digest(config, match[1])
    except ValueError:
        raise DeviceAuthError(401, 'AUTH_REQUIRED') from None
    # The exact currently pinned parent-child session is required; no Web principal fallback.
    row = db.execute("""SELECT d.pairing_id,d.generation,d.device_id,d.guardian_id,d.issued_by_session_id,
        d.profile_id,d.session_id,d.version_id,min(d.token_expires_at,a.expires_at),d.auth_epoch
        FROM device_pairings d JOIN device_auth_state g ON g.id=1
        JOIN auth_sessions a ON a.id=d.issued_by_session_id
        JOIN accounts u ON u.id=d.guardian_id AND u.id=a.account_id
        JOIN child_profiles p ON p.id=d.profile_id AND p.guardian_id=d.guardian_id
        JOIN reading_sessions s ON s.id=d.session_id AND s.profile_id=p.id AND s.version_id=d.version_id
        JOIN story_versions v ON v.id=s.version_id JOIN storybooks b ON b.id=v.storybook_id
        WHERE g.enabled=1 AND g.key_version=? AND d.auth_epoch=g.auth_epoch AND d.token_digest=?
          AND d.status='ACTIVE' AND d.claimed_at<=? AND d.token_expires_at>?
          AND a.revoked_at IS NULL AND a.expires_at>? AND u.role='GUARDIAN'
          AND s.mode='PARENT_CHILD' AND s.grant_id IS NULL AND s.status='IN_PROGRESS' AND s.current_page_no IS NOT NULL
          AND ((b.source_type='LIBRARY' AND v.status IN ('PUBLISHED','RETIRED') AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL)
            OR (b.source_type='ORIGINAL' AND b.owner_guardian_id=d.guardian_id AND v.status IN ('APPROVED_PRIVATE','RETIRED')
                AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL))""",
        (config.key_version, digest, now_ms, now_ms, now_ms)).fetchone()
    if row is None:
        raise DeviceAuthError(401, 'AUTH_REQUIRED')
    if required_scope not in SCOPES:
        raise DeviceAuthError(403, 'FORBIDDEN')
    return DevicePrincipal(*row)


def revoke_pairings(db, *, field: str, value, now_ms: int, reason: str = 'UPSTREAM') -> int:
    """A2 must call from authoritative write transactions, never a nested connection."""
    require_transaction(db)
    if field not in {'pairing_id','issued_by_session_id','session_id','profile_id','version_id','guardian_id'}:
        raise ValueError('invalid revocation scope')
    if reason not in {'UPSTREAM','CANCELLED','ATTEMPTS_EXHAUSTED'}:
        raise ValueError('invalid revocation reason')
    return db.execute(f"""UPDATE device_pairings SET status='REVOKED',terminal_at=?,terminal_reason=?,
        code_digest=NULL,token_digest=NULL WHERE {field}=? AND status IN ('PENDING','ACTIVE')""",
        (now_ms, reason, value)).rowcount


def settle_expired_pairings(db, now_ms: int) -> int:
    """Run before allocating a slot, inside the same BEGIN IMMEDIATE transaction."""
    require_transaction(db)
    return db.execute("""UPDATE device_pairings SET status='EXPIRED',
        terminal_at=CASE status WHEN 'PENDING' THEN code_expires_at ELSE token_expires_at END,
        terminal_reason='EXPIRED',code_digest=NULL,token_digest=NULL
        WHERE (status='PENDING' AND code_expires_at<=?) OR (status='ACTIVE' AND token_expires_at<=?)""",
        (now_ms, now_ms)).rowcount
