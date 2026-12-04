"""H10-B5 current-page synthetic audio and controlled RAM media.

No provider, real synthesis, public route, production migration or arbitrary
input text. ASK event synthesis stays denied until a separately approved
GENERATED result source and its original Agent permission can be verified.
"""
import hashlib
import json
import math
import re
import secrets
import struct
from dataclasses import dataclass, field
from threading import Lock

from app.services import device_paid_draft as paid
from app.db.device_voice_accounting import begin_costed_simulation,finish_costed_simulation
from app.services.device_auth import DeviceAuthError, authenticate_device, require_transaction
from app.services.device_pairing import utc, projectable_text
from app.services.device_voice_draft import inspect_voice, fail

MEDIA_PREFIX = "/api/v1/devices/me/media/"
MEDIA_TTL_MS = 60_000
MAX_AUDIO_BYTES = 256 * 1024
MAX_ENTRIES = 8
# Candidate fixed local playback test, not an approved production voice.
VOICE_CONFIG = "synthetic-pcm16-16000-mono-v1"


@dataclass(frozen=True)
class TTSMarker:
    execution_id: str = field(repr=False)
    key: str = field(repr=False)
    visit: object = field(repr=False)
    deadline: int
    cost_call_id: str | None = field(default=None,repr=False)


@dataclass(frozen=True)
class AudioEntry:
    marker: TTSMarker = field(repr=False)
    resource_key: str = field(repr=False)
    expires_at: int
    audio: bytes = field(repr=False)


def local_test_wav():
    """0.5 seconds of low-amplitude 440Hz tone; no speech or remote I/O."""
    pcm = struct.pack("<8000h", *(int(1200*math.sin(2*math.pi*440*i/16000))
                                   for i in range(8000)))
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF",36+len(pcm),b"WAVE",b"fmt ",
                       16,1,1,16000,32000,2,16,b"data",len(pcm))+pcm


def _body_for(visit):
    b=visit.binding
    return {"readingSessionId":b.session_id,"pageNumber":b.page_no,"revision":b.revision}


def inspect_tts(db, config, *, body, authorization, cookies, now_ms, policy):
    # Authenticate before exposing validation/source distinctions.
    authenticate_device(db,config,authorization=authorization,cookies=cookies,
                        required_scope="assignment:read",now_ms=now_ms)
    paid.synthesis_request(body)
    if "interactionEventId" in body:
        # No eligible GENERATED device ASK is implemented in B3b.
        fail(404,"RESOURCE_NOT_FOUND")
    session,page,revision=body["readingSessionId"],body["pageNumber"],body["revision"]
    scope=dict(authorization=authorization,cookies=cookies,operation="tts",
               session=session,page=page,revision=revision,now_ms=now_ms,policy=policy)
    visit=inspect_voice(db,config,**scope)
    row=db.execute("SELECT body_text FROM story_pages WHERE version_id=? AND page_no=?",
                   (visit.binding.version_id,page)).fetchone()
    if not row or not projectable_text(row[0]):
        fail(422,"DEVICE_CONTENT_UNSUPPORTED")
    # Server-derived source identity. No text or voice is accepted from device.
    tag=hashlib.sha256(json.dumps(["page",visit.binding.version_id,page,VOICE_CONFIG,row[0]],
                                 ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    return inspect_voice(db,config,source_tag=tag,**scope)


def begin_tts(db,config,*,key,body,now_ms,simulation_cost_limits=None,**scope):
    require_transaction(db)
    key=paid.request_key(key)
    visit=inspect_tts(db,config,body=body,now_ms=now_ms,**scope)
    digest=paid.synthesis_request(body)
    db.execute("SAVEPOINT draft_tts_begin")
    try:
        row,created=paid.reserve(db,visit.binding,"tts",key,digest,now_ms)
        if not created:
            if row["state"]=="UNKNOWN":
                fail(504,"REQUEST_OUTCOME_UNKNOWN")
            if row["state"]=="SUCCEEDED":
                fail(409,"PAID_RESULT_UNAVAILABLE")
            fail(409,"REQUEST_IN_PROGRESS" if row["state"] in ("RESERVED","DISPATCHED") else "SESSION_CONFLICT")
        call_id=begin_costed_simulation(db,row["execution_id"],"tts",now_ms,simulation_cost_limits)
    except BaseException:
        db.execute("ROLLBACK TO draft_tts_begin")
        db.execute("RELEASE draft_tts_begin")
        raise
    db.execute("RELEASE draft_tts_begin")
    return TTSMarker(row["execution_id"],key,visit,min(now_ms+10_000,visit.expires_at),call_id)


def finish_tts(db,marker,config,*,now_ms,outcome="SUCCEEDED",**scope):
    require_transaction(db)
    if outcome not in ("SUCCEEDED","FAILED","UNKNOWN"):
        raise ValueError("invalid simulation outcome")
    row=paid._lookup(db,marker.visit.binding,"tts",marker.key)
    if not row or row["execution_id"]!=marker.execution_id or row["state"]!="DISPATCHED":
        return None
    if now_ms>=marker.deadline:
        outcome="UNKNOWN"
    if outcome=="SUCCEEDED":
        try:
            live=inspect_tts(db,config,body=_body_for(marker.visit),now_ms=now_ms,**scope)
            if live!=marker.visit:
                outcome="FAILED"
        except DeviceAuthError as exc:
            outcome="UNKNOWN" if exc.status==503 else "FAILED"
    entry=None
    if outcome=="SUCCEEDED":
        audio=local_test_wav()
        if len(audio)>MAX_AUDIO_BYTES:
            fail(503,"DEPENDENCY_UNAVAILABLE")
        entry=AudioEntry(marker,"audio-"+secrets.token_urlsafe(24),
                         min(now_ms+MEDIA_TTL_MS,marker.visit.expires_at),audio)
    if not finish_costed_simulation(db,marker.execution_id,"tts",marker.cost_call_id,now_ms,outcome):
        fail(503,"DEPENDENCY_UNAVAILABLE")
    return entry


class AudioCache:
    """Bounded process RAM, explicitly published only after durable commit."""
    def __init__(self):
        self._items={}
        self._lock=Lock()

    def publish_after_commit(self,entry):
        if not isinstance(entry,AudioEntry) or not 0<len(entry.audio)<=MAX_AUDIO_BYTES:
            raise ValueError("invalid audio entry")
        with self._lock:
            self._items[entry.resource_key]=entry
            while len(self._items)>MAX_ENTRIES:
                self._items.pop(next(iter(self._items)))

    def _expire(self,now):
        for key,entry in list(self._items.items()):
            if entry.expires_at<=now:
                del self._items[key]

    def get(self,key,now):
        with self._lock:
            self._expire(now)
            return self._items.get(key)

    def find(self,execution,now):
        with self._lock:
            self._expire(now)
            return next((e for e in self._items.values() if e.marker.execution_id==execution),None)

    def expire(self,now):
        with self._lock:
            self._expire(now)

    def clear(self):
        with self._lock:
            self._items.clear()


def _project(entry):
    return {"audioUrl":MEDIA_PREFIX+entry.resource_key,"expiresAt":utc(entry.expires_at)}


def recover_tts(db,config,cache,*,key,body,now_ms,**scope):
    """Read-only original-key receipt; never acquire another execution."""
    require_transaction(db)
    visit=inspect_tts(db,config,body=body,now_ms=now_ms,**scope)
    row=paid._lookup(db,visit.binding,"tts",paid.request_key(key))
    if row is None or row["revision"]!=visit.binding.revision:
        fail(404,"RESOURCE_NOT_FOUND")
    result=paid.receipt(db,visit.binding,"tts",key)
    if result["state"]=="SUCCEEDED":
        entry=cache.find(row["execution_id"],now_ms)
        if entry and entry.marker.visit==visit:
            result["result"]=_project(entry)
    return result


def read_audio(db,config,cache,*,resource_key,now_ms,authorization,cookies,policy):
    """Authenticate and revalidate all source/receipt constraints in one snapshot.
    The future ASGI adapter must repeat this check immediately before response
    start; the returned bytes alone are not persistent delivery authority.
    """
    require_transaction(db)
    principal=authenticate_device(db,config,authorization=authorization,cookies=cookies,
                                  required_scope="assignment:read",now_ms=now_ms)
    if not isinstance(resource_key,str) or not re.fullmatch(r"audio-[A-Za-z0-9_-]{32}",resource_key):
        fail(404,"RESOURCE_NOT_FOUND")
    entry=cache.get(resource_key,now_ms)
    if entry is None or entry.marker.visit.binding.generation!=principal.generation:
        fail(404,"RESOURCE_NOT_FOUND")
    try:
        live=inspect_tts(db,config,body=_body_for(entry.marker.visit),authorization=authorization,
                         cookies=cookies,now_ms=now_ms,policy=policy)
    except DeviceAuthError as exc:
        if exc.status in (401,503):
            raise
        fail(404,"RESOURCE_NOT_FOUND")
    if live!=entry.marker.visit:
        fail(404,"RESOURCE_NOT_FOUND")
    row=paid._lookup(db,live.binding,"tts",entry.marker.key)
    if (row is None or row["execution_id"]!=entry.marker.execution_id
            or row["state"]!="SUCCEEDED" or row["revision"]!=live.binding.revision):
        fail(404,"RESOURCE_NOT_FOUND")
    return entry.audio
