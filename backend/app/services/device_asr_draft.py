"""B4 synthetic ASR with durable device budget and short-lived RAM result.
No arbitrary transcript input, provider callable, gateway or registered route.
"""
from dataclasses import dataclass, field
from threading import Lock

from app.services import device_paid_draft as paid
from app.db.device_voice_accounting import begin_costed_simulation,finish_costed_simulation
from app.services.device_auth import require_transaction
from app.services.device_voice_draft import inspect_voice, fail

CACHE_MS=60_000
MAX_ENTRIES=64


@dataclass(frozen=True)
class ASRMarker:
    execution_id: str = field(repr=False)
    visit: object = field(repr=False)
    key: str = field(repr=False)
    deadline: int
    cost_call_id: str | None = field(default=None,repr=False)


@dataclass(frozen=True)
class RAMResult:
    marker: ASRMarker = field(repr=False)
    expires_at: int


class TranscriptCache:
    def __init__(self):
        self._entries={}
        self._lock=Lock()

    def publish_after_commit(self,entry):
        # Caller invokes only after successful commit. Reads still verify the
        # durable receipt and live authority; no publication can grant access.
        with self._lock:
            self._entries[entry.marker.execution_id]=entry
            while len(self._entries)>MAX_ENTRIES:
                self._entries.pop(next(iter(self._entries)))

    def lookup(self,execution,visit,now):
        with self._lock:
            for key,entry in list(self._entries.items()):
                if entry.expires_at<=now:
                    del self._entries[key]
            entry=self._entries.get(execution)
            if entry and entry.marker.visit==visit:
                return {"text":"故事里有谁？","status":"RECOGNIZED","reliable":False}
            self._entries.pop(execution,None)
            return None

    def expire(self,now):
        with self._lock:
            for key,entry in list(self._entries.items()):
                if entry.expires_at<=now:
                    del self._entries[key]

    def clear(self):
        with self._lock:
            self._entries.clear()


def begin_asr(db,config,*,key,audio,now_ms,simulation_cost_limits=None,**scope):
    require_transaction(db)
    key=paid.request_key(key)
    visit=inspect_voice(db,config,operation="asr",now_ms=now_ms,**scope)
    digest=paid.transcription_request(audio,scope["session"],scope["page"],scope["revision"])
    db.execute("SAVEPOINT draft_asr_begin")
    try:
        row,created=paid.reserve(db,visit.binding,"asr",key,digest,now_ms)
        if not created:
            if row["state"]=="UNKNOWN":
                fail(504,"REQUEST_OUTCOME_UNKNOWN")
            if row["state"]=="SUCCEEDED":
                fail(409,"PAID_RESULT_UNAVAILABLE")
            fail(409,"REQUEST_IN_PROGRESS" if row["state"] in ("RESERVED","DISPATCHED") else "SESSION_CONFLICT")
        call_id=begin_costed_simulation(db,row["execution_id"],"asr",now_ms,simulation_cost_limits)
    except BaseException:
        db.execute("ROLLBACK TO draft_asr_begin")
        db.execute("RELEASE draft_asr_begin")
        raise
    db.execute("RELEASE draft_asr_begin")
    return ASRMarker(row["execution_id"],visit,key,min(now_ms+10_000,visit.expires_at),call_id)


def finish_asr(db,marker,config,*,now_ms,outcome="SUCCEEDED",**scope):
    """Synthetic only. Commit state first; publish returned RAM marker afterward."""
    require_transaction(db)
    if outcome not in ("SUCCEEDED","FAILED","UNKNOWN"):
        raise ValueError("invalid simulation outcome")
    row=paid._lookup(db,marker.visit.binding,"asr",marker.key)
    if not row or row["execution_id"]!=marker.execution_id or row["state"]!="DISPATCHED":
        return None
    if now_ms>=marker.deadline:
        outcome="UNKNOWN"
    if outcome=="SUCCEEDED":
        from app.services.device_auth import DeviceAuthError
        try:
            live=inspect_voice(db,config,operation="asr",now_ms=now_ms,**scope)
            if live!=marker.visit:
                outcome="FAILED"
        except DeviceAuthError:
            outcome="FAILED"
    if not finish_costed_simulation(db,marker.execution_id,"asr",marker.cost_call_id,now_ms,outcome):
        fail(503,"DEPENDENCY_UNAVAILABLE")
    if outcome!="SUCCEEDED":
        return None
    return RAMResult(marker,min(now_ms+CACHE_MS,marker.visit.expires_at))


def recover_asr(db,config,cache,*,key,now_ms,**scope):
    require_transaction(db)
    visit=inspect_voice(db,config,operation="asr",now_ms=now_ms,**scope)
    row=paid._lookup(db,visit.binding,"asr",paid.request_key(key))
    if row is None or row["revision"]!=visit.binding.revision:
        fail(404,"RESOURCE_NOT_FOUND")
    result=paid.receipt(db,visit.binding,"asr",key)
    if result["state"]=="SUCCEEDED":
        result["result"]=cache.lookup(row["execution_id"],visit,now_ms)
    return result
