"""H10-B4/B5 voice consent and bounded upload candidates, no provider access.

Tables are installed only in disposable test fixtures. Consent is independent
of Agent input consent and has no public grant endpoint. No real dispatch.
"""
import asyncio
import hashlib
import json
import re
from dataclasses import dataclass, field

from app.services.device_auth import DeviceAuthError, authenticate_device
from app.services import device_paid_draft as paid
from app.services.device_pairing import MAX_ID, valid_id

VOICE_DDL = """
CREATE TABLE draft_device_voice_consents (
    profile_id INTEGER NOT NULL REFERENCES child_profiles(id) ON DELETE CASCADE,
    operation TEXT NOT NULL CHECK(operation IN ('asr','tts')),
    generation TEXT NOT NULL,
    policy_generation TEXT NOT NULL,
    granted_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK(expires_at>granted_at),
    PRIMARY KEY(profile_id,operation)
) STRICT;
"""
BODY_MAX = 400 * 1024
FILE_MAX = 384 * 1024


def fail(status, code):
    raise DeviceAuthError(status, code)


@dataclass(frozen=True)
class VoicePolicy:
    # Independent synthetic approval per operation, not derived from Agent.
    approved_operations: frozenset = frozenset()
    generation: str = ""


@dataclass(frozen=True)
class VoiceVisit:
    binding: paid.Binding = field(repr=False)
    expires_at: int
    pairing_id: str = field(repr=False)


def inspect_voice(db, config, *, authorization, cookies, operation, session, page, revision,
                  now_ms, policy=VoicePolicy(), source_tag="current-visit"):
    principal = authenticate_device(db,config,authorization=authorization,cookies=cookies,
                                    required_scope="assignment:read",now_ms=now_ms)
    if (operation not in ("asr","tts") or operation not in policy.approved_operations
            or not policy.generation):
        fail(403,"FORBIDDEN")
    if not valid_id(session) or not valid_id(page) or not paid.revision(revision):
        fail(422,"VALIDATION_ERROR")
    if session != principal.session_id:
        fail(404,"RESOURCE_NOT_FOUND")
    consent = db.execute("""SELECT generation,policy_generation,granted_at,expires_at
        FROM draft_device_voice_consents WHERE profile_id=? AND operation=?""",
        (principal.profile_id,operation)).fetchone()
    if (not consent or not consent[0] or consent[1]!=policy.generation
            or not 0<consent[2]<=now_ms<consent[3]):
        fail(403,"FORBIDDEN")
    current = db.execute("SELECT current_page_no,revision FROM reading_sessions WHERE id=? AND version_id=?",
                         (session,principal.version_id)).fetchone()
    if not current or tuple(current)!=(page,revision):
        fail(409,"SESSION_CONFLICT")
    arrival = db.execute("""SELECT id,CASE WHEN event_type='BRANCH_CHOSEN'
        AND json_type(response_json,'$.data.currentPage')='integer'
        THEN json_extract(response_json,'$.data.currentPage') ELSE page_no END
        FROM interaction_events WHERE session_id=? AND version_id=? AND result_status='SUCCESS'
        AND event_type IN ('STARTED','PAGE_CHANGED','BRANCH_CHOSEN') ORDER BY id DESC LIMIT 1""",
        (session,principal.version_id)).fetchone()
    if not arrival or not valid_id(arrival[0]) or arrival[1]!=page:
        fail(409,"SESSION_CONFLICT")
    permit=hashlib.sha256(json.dumps([principal.auth_epoch,*consent],separators=(",",":")).encode()).hexdigest()
    binding=paid.Binding(principal.generation,principal.guardian_id,session,principal.version_id,
                         arrival[0],page,revision,permit,source_tag)
    return VoiceVisit(binding,min(principal.expires_at,consent[3]),principal.pairing_id)


async def bounded_upload(request):
    """Read ASGI chunks under a total cap and timeout; no spooled files."""
    lengths=request.headers.getlist("content-length")
    if len(lengths)>1 or (lengths and not re.fullmatch(r"[0-9]{1,9}",lengths[0])):
        fail(422,"VALIDATION_ERROR")
    if lengths and int(lengths[0])>BODY_MAX:
        fail(413,"REQUEST_TOO_LARGE")
    data=bytearray()
    try:
        async with asyncio.timeout(10):
            async for chunk in request.stream():
                if len(data)+len(chunk)>BODY_MAX:
                    fail(413,"REQUEST_TOO_LARGE")
                data.extend(chunk)
    except TimeoutError:
        fail(408,"VALIDATION_ERROR")
    if lengths and int(lengths[0])!=len(data):
        fail(422,"VALIDATION_ERROR")
    return bytes(data)


def parse_upload(content_type, raw):
    """Conservative ESP32 multipart subset; bounded buffer, no disk.
    Exactly 4 parts, CRLF, unquoted ASCII boundary, canonical headers, WAV MIME.
    Reject ambiguous framing instead of attempting general MIME compatibility.
    """
    if type(raw) is not bytes:
        fail(422,"VALIDATION_ERROR")
    if len(raw)>BODY_MAX:
        fail(413,"REQUEST_TOO_LARGE")
    match=re.fullmatch(r"multipart/form-data;\s*boundary=([A-Za-z0-9_-]{1,70})",content_type or "",re.I)
    if not match:
        fail(415,"UNSUPPORTED_MEDIA_TYPE")
    boundary=b"--"+match[1].encode("ascii")
    if not raw.startswith(boundary+b"\r\n") or not raw.endswith(b"\r\n"+boundary+b"--\r\n"):
        fail(422,"VALIDATION_ERROR")
    parts=raw[len(boundary)+2:-(len(boundary)+6)].split(b"\r\n"+boundary+b"\r\n")
    if len(parts)!=4:
        fail(422,"VALIDATION_ERROR")
    values={}
    for part in parts:
        header,sep,value=part.partition(b"\r\n\r\n")
        if not sep or len(header)>512:
            fail(422,"VALIDATION_ERROR")
        lines=header.split(b"\r\n")
        field=re.fullmatch(rb'Content-Disposition: form-data; name="(readingSessionId|pageNumber|revision)"',lines[0],re.I)
        file=re.fullmatch(rb'Content-Disposition: form-data; name="file"; filename="[A-Za-z0-9_.-]{1,64}"',lines[0],re.I)
        if file:
            key="file"
            if len(lines)!=2 or lines[1].lower()!=b"content-type: audio/wav":
                fail(415,"UNSUPPORTED_MEDIA_TYPE")
            if len(value)>FILE_MAX:
                fail(413,"REQUEST_TOO_LARGE")
        elif field and len(lines)==1:
            # Field names are case-sensitive, headers are not.
            key=field[1].decode("ascii")
            if key not in ("readingSessionId","pageNumber","revision") or not re.fullmatch(rb"(0|[1-9][0-9]{0,15})",value):
                fail(422,"VALIDATION_ERROR")
            value=int(value)
            if value>MAX_ID:
                fail(422,"VALIDATION_ERROR")
        else:
            fail(422,"VALIDATION_ERROR")
        if key in values:
            fail(422,"VALIDATION_ERROR")
        values[key]=value
    if set(values)!={"file","readingSessionId","pageNumber","revision"}:
        fail(422,"VALIDATION_ERROR")
    paid.transcription_request(values["file"],values["readingSessionId"],values["pageNumber"],values["revision"])
    return values


async def read_asr_request(request):
    content=request.headers.getlist("content-type")
    keys=request.headers.getlist("idempotency-key")
    if len(content)!=1 or len(keys)!=1:
        fail(422,"VALIDATION_ERROR")
    key=paid.request_key(keys[0])
    return key,parse_upload(content[0],await bounded_upload(request))
