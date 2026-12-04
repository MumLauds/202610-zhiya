"""H10-A2 pairing transactions. Call inside BEGIN IMMEDIATE, with FK enabled.

Expected DeviceAuthError must be caught *inside* the transaction so that rate
counters, expired-slot settlement and failed proof attempts commit. Unexpected
DB exceptions must roll back. No HTTP, AI, media or Web principal dependency.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timezone

from app.services.device_auth import (
    DeviceAuthError, DeviceConfig, decode32, device_code_digest, device_token_digest,
    read_state, recent_authentication, require_transaction, revoke_pairings,
    settle_expired_pairings,
)

MAX_ID = 9007199254740991
WINDOW_MS = 60000
RETENTION_MS = 86400000
# Service-wide budget is a provisional conservative isolated-test parameter.
GLOBAL_LIMIT = 120
IDENT = re.compile(r'[A-Za-z0-9_-]{16,64}')
REQUEST_KEY = re.compile(r'[A-Za-z0-9_-]{1,64}')


def fail(status, code):
    raise DeviceAuthError(status, code)


def utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat().replace('+00:00', 'Z')


def canonical32(raw):
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def valid_id(value):
    return type(value) is int and 1 <= value <= MAX_ID


def valid_string(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def validate_issue(body):
    if not isinstance(body, dict) or set(body) != {'readingSessionId','deviceId','deviceCommitment','clientRequestId'}:
        fail(422, 'VALIDATION_ERROR')
    if not valid_id(body['readingSessionId']) or not valid_string(body['deviceId'], IDENT) or not valid_string(body['clientRequestId'], REQUEST_KEY):
        fail(422, 'VALIDATION_ERROR')
    try:
        decode32(body['deviceCommitment'])
    except ValueError:
        fail(422, 'VALIDATION_ERROR')


def validate_claim(body):
    if not isinstance(body, dict) or set(body) != {'deviceId','pairingCode','deviceProof'}:
        fail(422, 'VALIDATION_ERROR')
    if not valid_string(body['deviceId'], IDENT) or not valid_string(body['pairingCode'], re.compile(r'[0-9]{8}')):
        fail(422, 'VALIDATION_ERROR')
    try:
        decode32(body['deviceProof'])
    except ValueError:
        fail(422, 'VALIDATION_ERROR')


def gate(db, config):
    require_transaction(db)
    if not config.usable:
        fail(503, 'DEPENDENCY_UNAVAILABLE')
    state = read_state(db)
    if state is None or state[0] != 1 or state[2] != config.key_version:
        fail(503, 'DEPENDENCY_UNAVAILABLE')
    return state[1]


def enable_isolated_gate(db, config: DeviceConfig):
    """Explicit internal operator/test helper, not a route or automatic startup.
    All workers must be stopped, old keys/restore checked separately.
    A7 must supply the actual approved operational procedure before any release.
    """
    require_transaction(db)
    state = read_state(db)
    if state is None or not config.usable or state[0] or state[2] not in (None, config.key_version):
        fail(503, 'DEPENDENCY_UNAVAILABLE')
    if db.execute("SELECT 1 FROM device_pairings WHERE status IN ('PENDING','ACTIVE')").fetchone():
        fail(503, 'DEPENDENCY_UNAVAILABLE')
    db.execute('UPDATE device_auth_state SET enabled=1,key_version=? WHERE id=1', (config.key_version,))


def rate_limit(db, config, *, kind, subject, now):
    # No raw IP, account identifiers or proof/token are stored in the rate table.
    # Source comes only from trusted ASGI peer resolution, not arbitrary XFF.
    if kind not in ('claim','issue') or not isinstance(subject, str) or len(subject) > 256:
        fail(422, 'VALIDATION_ERROR')
    key = hmac.new(config.keys[1], ('zhiya-device-rate-v1\0'+kind+'\0'+subject).encode('utf-8'), hashlib.sha256).hexdigest()
    buckets = [('global', GLOBAL_LIMIT), (kind+':'+key, 10 if kind == 'claim' else 5)]
    db.execute('DELETE FROM device_pairing_rate_events WHERE occurred_at <= ?', (now-WINDOW_MS,))
    # Global first: exhausted requests cannot create unbounded new source rows.
    for bucket, limit in buckets:
        count = db.execute('SELECT COUNT(*) FROM device_pairing_rate_events WHERE bucket=?', (bucket,)).fetchone()[0]
        if count >= limit:
            fail(429, 'RATE_LIMITED')
    db.executemany('INSERT INTO device_pairing_rate_events(bucket,occurred_at) VALUES (?,?)',
                   [(bucket, now) for bucket,_ in buckets])


def settle(db, now):
    settle_expired_pairings(db, now)
    # Natural auth-session expiry must release slots even when devices send zero requests.
    db.execute("""UPDATE device_pairings SET status='REVOKED',terminal_at=?,terminal_reason='UPSTREAM',
        code_digest=NULL,token_digest=NULL WHERE status IN ('PENDING','ACTIVE') AND NOT EXISTS (
        SELECT 1 FROM auth_sessions a JOIN accounts u ON u.id=a.account_id
        WHERE a.id=device_pairings.issued_by_session_id AND a.account_id=device_pairings.guardian_id
        AND a.revoked_at IS NULL AND a.expires_at>? AND u.role='GUARDIAN')""", (now, now))
    db.execute("DELETE FROM device_pairings WHERE status IN ('EXPIRED','REVOKED') AND terminal_at<=?", (now-RETENTION_MS,))
    db.execute('DELETE FROM device_pairing_rate_events WHERE occurred_at<=?', (now-WINDOW_MS,))


def require_recent_guardian(db, guardian, auth_session, now):
    session = db.execute("""SELECT a.authenticated_at FROM auth_sessions a
        JOIN accounts u ON u.id=a.account_id
        WHERE a.id=? AND a.account_id=? AND a.revoked_at IS NULL AND a.expires_at>? AND u.role='GUARDIAN'""",
        (auth_session, guardian, now)).fetchone()
    if session is None:
        fail(401, 'AUTH_REQUIRED')
    if not recent_authentication(session[0], now):
        fail(403, 'REAUTH_REQUIRED')


def target(db, guardian, auth_session, session_id, now):
    return db.execute("""SELECT s.id,s.profile_id,s.version_id,s.current_page_no,s.status,s.mode,s.grant_id,
        a.expires_at,p.body_text
        FROM reading_sessions s
        JOIN child_profiles c ON c.id=s.profile_id AND c.guardian_id=?
        JOIN auth_sessions a ON a.id=? AND a.account_id=c.guardian_id
        JOIN accounts u ON u.id=c.guardian_id AND u.role='GUARDIAN'
        JOIN story_versions v ON v.id=s.version_id JOIN storybooks b ON b.id=v.storybook_id
        LEFT JOIN story_pages p ON p.version_id=s.version_id AND p.page_no=s.current_page_no
        WHERE s.id=? AND a.revoked_at IS NULL AND a.expires_at>?
        AND ((b.source_type='LIBRARY' AND v.status IN ('PUBLISHED','RETIRED') AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL)
            OR (b.source_type='ORIGINAL' AND b.owner_guardian_id=c.guardian_id AND v.status IN ('APPROVED_PRIVATE','RETIRED')
                AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL))""", (guardian, auth_session, session_id, now)).fetchone()


def projectable_text(value):
    try:
        return isinstance(value,str) and '\0' not in value and 0 < len(value.encode('utf-8')) <= 768
    except UnicodeError:
        return False


def eligible(row):
    return row is not None and row[4]=='IN_PROGRESS' and row[5]=='PARENT_CHILD' and row[6] is None and row[3] is not None


def issue_pairing(db, config, *, guardian, auth_session, body, now):
    epoch = gate(db, config)
    validate_issue(body)
    rate_limit(db,config,kind='issue',subject=str(guardian),now=now)
    settle(db,now)
    require_recent_guardian(db, guardian, auth_session, now)
    digest=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    saved=db.execute('SELECT request_digest FROM device_pairing_issue_receipts WHERE guardian_id=? AND client_request_id=?',
                     (guardian,body['clientRequestId'])).fetchone()
    if saved:
        fail(409,'PAIRING_ALREADY_ISSUED' if hmac.compare_digest(saved[0],digest) else 'IDEMPOTENCY_CONFLICT')
    row = target(db,guardian,auth_session,body['readingSessionId'],now)
    if row is None:
        fail(404,'RESOURCE_NOT_FOUND')
    if not eligible(row):
        fail(409,'SESSION_CONFLICT')
    if not projectable_text(row[8]):
        fail(422,'DEVICE_CONTENT_UNSUPPORTED')
    if db.execute("SELECT 1 FROM device_pairings WHERE status IN ('PENDING','ACTIVE') AND (session_id=? OR device_id=?)",(row[0],body['deviceId'])).fetchone():
        fail(409,'PAIRING_CONFLICT')
    for _ in range(8):
        code=f'{secrets.randbelow(100000000):08d}'
        code_digest=device_code_digest(config,code)
        if not db.execute('SELECT 1 FROM device_pairings WHERE code_digest=?',(code_digest,)).fetchone():
            break
    else:
        fail(503,'DEPENDENCY_UNAVAILABLE')
    pid=secrets.token_urlsafe(24)
    generation=secrets.token_urlsafe(24)
    expires=min(now+120000,row[7])
    db.execute("""INSERT INTO device_pairings(pairing_id,generation,guardian_id,issued_by_session_id,profile_id,session_id,version_id,
        device_id,commitment,code_digest,status,auth_epoch,created_at,code_expires_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,'PENDING',?,?,?)""",
        (pid,generation,guardian,auth_session,row[1],row[0],row[2],body['deviceId'],body['deviceCommitment'],code_digest,epoch,now,expires))
    db.execute('INSERT INTO device_pairing_issue_receipts(guardian_id,client_request_id,request_digest,pairing_id,created_at) VALUES (?,?,?,?,?)',
               (guardian,body['clientRequestId'],digest,pid,now))
    return {'pairingId':pid,'pairingCode':code,'expiresAt':utc(expires)}


def claim_pairing(db,config,*,body,source,now):
    epoch=gate(db,config)
    validate_claim(body)
    rate_limit(db,config,kind='claim',subject=source,now=now)
    settle(db,now)
    row=db.execute("""SELECT pairing_id,device_id,commitment,guardian_id,issued_by_session_id,session_id,
        profile_id,version_id,failed_attempts FROM device_pairings
        WHERE code_digest=? AND status='PENDING' AND auth_epoch=? AND code_expires_at>?""",
        (device_code_digest(config,body['pairingCode']),epoch,now)).fetchone()
    proof=canonical32(hashlib.sha256(decode32(body['deviceProof'])).digest())
    if row is None:
        fail(404,'RESOURCE_NOT_FOUND')
    # Wrong device ID is still rate-limited but cannot exhaust another device's pending slot.
    if not hmac.compare_digest(row[1],body['deviceId']):
        fail(404,'RESOURCE_NOT_FOUND')
    if not hmac.compare_digest(row[2],proof):
        if row[8]>=4:
            db.execute('UPDATE device_pairings SET failed_attempts=5 WHERE pairing_id=?',(row[0],))
            revoke_pairings(db,field='pairing_id',value=row[0],now_ms=now,reason='ATTEMPTS_EXHAUSTED')
        else:
            db.execute('UPDATE device_pairings SET failed_attempts=failed_attempts+1 WHERE pairing_id=?',(row[0],))
        fail(404,'RESOURCE_NOT_FOUND')
    t=target(db,row[3],row[4],row[5],now)
    if not eligible(t) or t[1]!=row[6] or t[2]!=row[7] or not projectable_text(t[8]):
        revoke_pairings(db,field='pairing_id',value=row[0],now_ms=now)
        fail(404,'RESOURCE_NOT_FOUND')
    token=secrets.token_urlsafe(32)
    expires=min(now+900000,t[7])
    updated=db.execute("""UPDATE device_pairings SET status='ACTIVE',code_digest=NULL,token_digest=?,claimed_at=?,token_expires_at=?
        WHERE pairing_id=? AND status='PENDING' AND auth_epoch=?""",(device_token_digest(config,token),now,expires,row[0],epoch)).rowcount
    if updated!=1:
        raise RuntimeError('pairing transaction invariant failed')
    return {'deviceId':row[1],'accessToken':token,'expiresAt':utc(expires)}


def pairing_status(db,config,*,guardian,session_id,now):
    gate(db,config)
    if not valid_id(session_id):
        fail(422,'VALIDATION_ERROR')
    if not db.execute('SELECT 1 FROM reading_sessions s JOIN child_profiles p ON p.id=s.profile_id WHERE s.id=? AND p.guardian_id=?',(session_id,guardian)).fetchone():
        fail(404,'RESOURCE_NOT_FOUND')
    settle(db,now)
    row=db.execute("""SELECT pairing_id,status,COALESCE(token_expires_at,code_expires_at) FROM device_pairings
        WHERE guardian_id=? AND session_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1""",(guardian,session_id)).fetchone()
    return {'pairing':None if row is None else {'pairingId':row[0],'status':row[1],'expiresAt':utc(row[2])}}


def cancel_pairing(db, config, *, guardian, auth_session, pairing_id, now):
    gate(db,config)
    if not valid_string(pairing_id,IDENT):
        fail(422,'VALIDATION_ERROR')
    settle(db,now)
    if not db.execute('SELECT 1 FROM device_pairings WHERE pairing_id=? AND guardian_id=?',(pairing_id,guardian)).fetchone():
        fail(404,'RESOURCE_NOT_FOUND')
    # Use the current guardian's session, which may differ from the issuing session.
    require_recent_guardian(db, guardian, auth_session, now)
    revoke_pairings(db,field='pairing_id',value=pairing_id,now_ms=now,reason='CANCELLED')
