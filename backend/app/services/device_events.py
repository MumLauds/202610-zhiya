"""A4 non-paid device page transition. Caller owns BEGIN IMMEDIATE.

Expected DeviceAuthError is caught inside the transaction to commit a stable
failed receipt; unexpected database errors roll back all event side effects.
No Web Principal, Web execution receipt or provider calls.
"""
import hashlib
import hmac
import json
import re
import secrets

from app.services.device_auth import DeviceAuthError, authenticate_device
from app.services.device_pairing import MAX_ID, valid_id
from app.services.reading_page_rules import device_successor


def validate_event(body):
    if (not isinstance(body, dict) or set(body) != {"eventType","pageNumber","expectedRevision","clientEventId"}
            or body["eventType"] != "PAGE_CHANGED" or not valid_id(body["pageNumber"])
            or type(body["expectedRevision"]) is not int or not 0 <= body["expectedRevision"] <= MAX_ID
            or not isinstance(body["clientEventId"], str)
            or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", body["clientEventId"]) is None):
        raise DeviceAuthError(422, "VALIDATION_ERROR")


def save_device_page_event(db, config, *, authorization, cookies, body, now_ms, request_id):
    principal = authenticate_device(db, config, authorization=authorization, cookies=cookies,
                                    required_scope="reading:page-change", now_ms=now_ms)
    validate_event(body)
    key = body["clientEventId"]
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",",":")).encode("utf-8")).hexdigest()
    prior = db.execute("""SELECT request_digest,outcome,interaction_event_id,revision,response_status,error_code
        FROM device_event_receipts WHERE pairing_id=? AND client_event_id=?""",
        (principal.pairing_id,key)).fetchone()
    if prior:
        if not hmac.compare_digest(prior[0],digest):
            raise DeviceAuthError(409,"IDEMPOTENCY_CONFLICT")
        if prior[1] == "FAILED":
            raise DeviceAuthError(prior[4],prior[5])
        # Fail closed if a corrupt receipt points across a generation/session.
        if not db.execute("""SELECT 1 FROM interaction_events e JOIN device_event_origins o ON o.interaction_event_id=e.id
            WHERE e.id=? AND e.session_id=? AND e.version_id=? AND e.revision_after=?
            AND e.event_type='PAGE_CHANGED' AND e.result_status='SUCCESS' AND o.pairing_generation=?""",
            (prior[2],principal.session_id,principal.version_id,prior[3],principal.generation)).fetchone():
            raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
        return 200, {"interactionEventId":prior[2],"revision":prior[3]}

    def reject(status, code):
        db.execute("""INSERT INTO device_event_receipts(pairing_id,client_event_id,request_digest,outcome,response_status,error_code,created_at)
            VALUES (?,?,?,'FAILED',?,?,?)""",(principal.pairing_id,key,digest,status,code,now_ms))
        raise DeviceAuthError(status,code)

    session=db.execute("""SELECT current_page_no,revision,visited_pages_json FROM reading_sessions
        WHERE id=? AND version_id=? AND profile_id=? AND status='IN_PROGRESS' AND mode='PARENT_CHILD' AND grant_id IS NULL""",
        (principal.session_id,principal.version_id,principal.profile_id)).fetchone()
    if session is None:
        raise DeviceAuthError(401,"AUTH_REQUIRED")
    if session[1] != body["expectedRevision"] or session[1] >= MAX_ID:
        reject(409,"SESSION_CONFLICT")
    try:
        successor, projectable = device_successor(db, principal.version_id, session[0], session[2])
    except (ValueError, TypeError, RecursionError):
        raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE") from None
    if successor != body["pageNumber"]:
        reject(409,"SESSION_CONFLICT")
    # Unprojectable next page must not advance the device reading session.
    if not projectable:
        reject(422,"DEVICE_CONTENT_UNSUPPORTED")
    # Check both committed event keys and pending/failed Web execution keys.
    for _ in range(8):
        internal_key=secrets.token_urlsafe(32)
        if not db.execute("""SELECT 1 FROM interaction_events WHERE session_id=? AND request_key=?
            UNION ALL SELECT 1 FROM request_executions WHERE scope_type='SESSION_EVENT' AND scope_id=? AND client_request_id=?""",
            (principal.session_id,internal_key,principal.session_id,internal_key)).fetchone():
            break
    else:
        reject(409,"IDEMPOTENCY_CONFLICT")
    revision=session[1]+1
    visited=json.loads(session[2]); visited.append(successor)
    updated=db.execute("""UPDATE reading_sessions SET current_page_no=?,revision=?,visited_pages_json=?
        WHERE id=? AND revision=? AND status='IN_PROGRESS'""",
        (successor,revision,json.dumps(visited),principal.session_id,session[1])).rowcount
    if updated != 1:
        raise RuntimeError("device transition lost write lock")
    cursor=db.execute("""INSERT INTO interaction_events(session_id,version_id,request_key,request_digest,response_json,
        page_no,event_type,result_status,revision_after,created_at) VALUES (?,?,?,?,'{}',?,'PAGE_CHANGED','SUCCESS',?,?)""",
        (principal.session_id,principal.version_id,internal_key,digest,successor,revision,now_ms))
    event_id=cursor.lastrowid
    if not valid_id(event_id):
        raise RuntimeError("device event id outside contract")
    data={"interactionEventId":event_id,"revision":revision}
    db.execute("UPDATE interaction_events SET response_json=? WHERE id=?",
               (json.dumps({"data":data,"requestId":request_id},ensure_ascii=False),event_id))
    db.execute("INSERT INTO device_event_origins(interaction_event_id,pairing_generation) VALUES (?,?)",
               (event_id,principal.generation))
    db.execute("""INSERT INTO device_event_receipts(pairing_id,client_event_id,request_digest,outcome,interaction_event_id,
        revision,response_status,created_at) VALUES (?,?,?,'SUCCEEDED',?,?,201,?)""",
        (principal.pairing_id,key,digest,event_id,revision,now_ms))
    return 201,data
