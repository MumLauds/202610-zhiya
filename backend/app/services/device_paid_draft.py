"""H10-B1 executable contract prototype; NOT a production dispatch adapter.

Only disposable DBs in tests install this DDL. No startup migration, HTTP route,
provider import, real call authority or consent approval. Caller supplies an
already resolved synthetic binding; B2 must replace that boundary with live
authorization in the same write transaction and the authoritative Agent ledger.
"""
import hashlib
import json
import secrets
import sqlite3
import struct
from dataclasses import dataclass

from app.services.device_auth import DeviceAuthError
from app.services.device_pairing import MAX_ID, REQUEST_KEY, valid_id, valid_string

QUESTIONS = ("这一页发生了什么？", "故事里有谁？")
LIMITS = {"ask": 4, "asr": 4, "tts": 6}
SESSION_LIMIT = 12
FAMILY_HOUR_LIMIT = 40
FAMILY_MINUTE_LIMIT = 4
SOURCE_INTERVAL_MS = 10_000
WAV_MAX = 320_044


def fail(status, code):
    raise DeviceAuthError(status, code)


def revision(value):
    return type(value) is int and 0 <= value <= MAX_ID


def request_key(value):
    if not valid_string(value, REQUEST_KEY):
        fail(422, "VALIDATION_ERROR")
    return value


def question_request(body):
    if type(body) is not dict or set(body) != {"pageNumber", "expectedRevision", "clientEventId", "inputText"}:
        fail(422, "VALIDATION_ERROR")
    if not valid_id(body["pageNumber"]) or not revision(body["expectedRevision"]) or body["inputText"] not in QUESTIONS:
        fail(422, "VALIDATION_ERROR")
    request_key(body["clientEventId"])
    return request_digest("ask", body)


def synthesis_request(body):
    if type(body) is not dict:
        fail(422, "VALIDATION_ERROR")
    if set(body) == {"interactionEventId"} and valid_id(body["interactionEventId"]):
        return request_digest("tts", body)
    if (set(body) == {"readingSessionId", "pageNumber", "revision"}
            and valid_id(body["readingSessionId"]) and valid_id(body["pageNumber"]) and revision(body["revision"])):
        return request_digest("tts", body)
    fail(422, "VALIDATION_ERROR")


def request_digest(operation, body):
    return hashlib.sha256(json.dumps([operation, body], ensure_ascii=False,
                                     sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def transcription_request(raw, session, page, rev):
    """Candidate canonical 44-byte RIFF/WAVE PCM header only; no decoding/provider.
    Multipart streaming, MIME and header handling are a separate adapter task.
    """
    if not valid_id(session) or not valid_id(page) or not revision(rev) or type(raw) is not bytes:
        fail(422, "VALIDATION_ERROR")
    if len(raw) > 384 * 1024:
        fail(413, "REQUEST_TOO_LARGE")
    if len(raw) < 44:
        fail(415, "UNSUPPORTED_MEDIA_TYPE")
    riff, size, wave, fmt, fmt_size, codec, channels, rate, byte_rate, align, bits, data, count = struct.unpack(
        "<4sI4s4sIHHIIHH4sI", raw[:44])
    if (riff, wave, fmt, fmt_size, codec, channels, rate, byte_rate, align, bits, data) != (
            b"RIFF", b"WAVE", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data"):
        fail(415, "UNSUPPORTED_MEDIA_TYPE")
    if size != len(raw)-8 or count != len(raw)-44 or count % 2 or not 16000 <= count <= 320000:
        fail(422, "VALIDATION_ERROR")
    return request_digest("asr", {"readingSessionId": session, "pageNumber": page, "revision": rev,
                                  "audioDigest": hashlib.sha256(raw).hexdigest()})


DDL = """
CREATE TABLE draft_device_paid_receipts (
    execution_id TEXT PRIMARY KEY,
    generation TEXT NOT NULL,
    operation TEXT NOT NULL CHECK (operation IN ('ask','asr','tts')),
    client_key TEXT NOT NULL,
    digest TEXT NOT NULL,
    guardian_id INTEGER NOT NULL,
    session_id INTEGER NOT NULL,
    version_id INTEGER NOT NULL,
    arrival_id INTEGER NOT NULL,
    page_no INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    permit_tag TEXT NOT NULL,
    source_tag TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('RESERVED','DISPATCHED','SUCCEEDED','FAILED','UNKNOWN')),
    created_at INTEGER NOT NULL,
    dispatched_at INTEGER,
    UNIQUE(generation, operation, client_key),
    CHECK ((state='RESERVED' AND dispatched_at IS NULL) OR
           state='FAILED' OR (state IN ('DISPATCHED','SUCCEEDED','UNKNOWN') AND dispatched_at IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX draft_paid_one_active ON draft_device_paid_receipts(session_id)
    WHERE state IN ('RESERVED','DISPATCHED');
CREATE INDEX draft_paid_session ON draft_device_paid_receipts(session_id, operation, state);
CREATE INDEX draft_paid_family ON draft_device_paid_receipts(guardian_id, created_at, dispatched_at);
CREATE INDEX draft_paid_source ON draft_device_paid_receipts(session_id, operation, arrival_id, source_tag);
"""


@dataclass(frozen=True)
class Binding:
    # Server-resolved identifiers, not a device-supplied DTO. permit_tag is an
    # opaque synthetic stand-in for the applicable approval generations.
    generation: str
    guardian_id: int
    session_id: int
    version_id: int
    arrival_id: int
    page_no: int
    revision: int
    permit_tag: str
    source_tag: str

    def scope(self):
        return (self.guardian_id, self.session_id, self.version_id, self.arrival_id,
                self.page_no, self.permit_tag, self.source_tag)


def _transaction(db):
    if not db.in_transaction:
        raise sqlite3.OperationalError("draft paid operation requires caller BEGIN IMMEDIATE")


def _lookup(db, binding, op, key):
    row = db.execute("SELECT * FROM draft_device_paid_receipts WHERE generation=? AND operation=? AND client_key=?",
                     (binding.generation, op, key)).fetchone()
    if row is not None and tuple(row[k] for k in ("guardian_id", "session_id", "version_id", "arrival_id",
                                                  "page_no", "permit_tag", "source_tag")) != binding.scope():
        fail(404, "RESOURCE_NOT_FOUND")
    return row


def _count(db, where, params):
    return db.execute("SELECT count(*) FROM draft_device_paid_receipts WHERE " + where, params).fetchone()[0]


def reserve(db, binding, op, key, digest, now):
    """Prototype admission: returns (row, created). Existing keys NEVER acquire new execution.
    Serialize with BEGIN IMMEDIATE. No network and no provider send permission.
    """
    _transaction(db)
    request_key(key)
    if op not in LIMITS or type(now) is not int or now < 0:
        fail(422, "VALIDATION_ERROR")
    row = _lookup(db, binding, op, key)
    if row is not None:
        if row["digest"] != digest:
            fail(409, "IDEMPOTENCY_CONFLICT")
        return row, False
    source = (binding.session_id, op, binding.arrival_id, binding.source_tag)
    clause = "session_id=? AND operation=? AND arrival_id=? AND source_tag=?"
    if _count(db, clause + " AND state='UNKNOWN'", source):
        fail(409, "PAID_SOURCE_UNRESOLVED")
    if _count(db, "session_id=? AND state IN ('RESERVED','DISPATCHED')", (binding.session_id,)):
        fail(429, "RATE_LIMITED")
    charged = "(dispatched_at IS NOT NULL OR state='RESERVED')"
    if (_count(db, "session_id=? AND "+charged, (binding.session_id,)) >= SESSION_LIMIT
            or _count(db, "session_id=? AND operation=? AND "+charged, (binding.session_id, op)) >= LIMITS[op]):
        fail(429, "PAID_BUDGET_EXHAUSTED")
    hour = _count(db, "guardian_id=? AND ((dispatched_at>? ) OR state='RESERVED')",
                  (binding.guardian_id, now-3_600_000))
    minute = _count(db, "guardian_id=? AND created_at>?", (binding.guardian_id, now-60_000))
    # Earlier B1 unit fixtures have no privacy archive; the final isolated
    # migration always installs it. Count deleted sessions without retaining
    # their private receipts or double-counting live rows.
    if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='draft_device_deleted_usage'").fetchone():
        old = db.execute("""SELECT count(*) FILTER (WHERE dispatched_at>?),
            count(*) FILTER (WHERE created_at>?) FROM draft_device_deleted_usage WHERE guardian_id=?""",
            (now-3_600_000,now-60_000,binding.guardian_id)).fetchone()
        hour += old[0]
        minute += old[1]
    if (hour >= FAMILY_HOUR_LIMIT or minute >= FAMILY_MINUTE_LIMIT
            or _count(db, clause+" AND created_at>?", (*source, now-SOURCE_INTERVAL_MS))):
        fail(429, "RATE_LIMITED")
    execution = secrets.token_hex(16)
    db.execute("""INSERT INTO draft_device_paid_receipts
        (execution_id,generation,operation,client_key,digest,guardian_id,session_id,version_id,arrival_id,
         page_no,revision,permit_tag,source_tag,state,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'RESERVED',?)""",
        (execution,binding.generation,op,key,digest,binding.guardian_id,binding.session_id,binding.version_id,
         binding.arrival_id,binding.page_no,binding.revision,binding.permit_tag,binding.source_tag,now))
    return _lookup(db, binding, op, key), True


def simulate_dispatch(db, execution, now):
    """Model the durable sending boundary in a disposable DB; never call a provider."""
    _transaction(db)
    return db.execute("""UPDATE draft_device_paid_receipts SET state='DISPATCHED',dispatched_at=?
        WHERE execution_id=? AND state='RESERVED' AND created_at<=?""", (now,execution,now)).rowcount == 1


def finish_simulation(db, execution, state):
    _transaction(db)
    if state not in ("SUCCEEDED", "FAILED", "UNKNOWN"):
        raise ValueError("invalid terminal state")
    return db.execute("UPDATE draft_device_paid_receipts SET state=? WHERE execution_id=? AND state='DISPATCHED'",
                      (state,execution)).rowcount == 1


def recover_expired(db, cutoff):
    """Only caller-chosen expired candidates; no automatic takeover."""
    _transaction(db)
    db.execute("UPDATE draft_device_paid_receipts SET state='FAILED' WHERE state='RESERVED' AND created_at<=?", (cutoff,))
    db.execute("UPDATE draft_device_paid_receipts SET state='UNKNOWN' WHERE state='DISPATCHED' AND dispatched_at<=?", (cutoff,))


def receipt(db, binding, operation, key):
    """Read-only prototype. Never returns text/audio, key, digest or execution ID."""
    row = _lookup(db, binding, operation, request_key(key))
    if row is None:
        fail(404, "RESOURCE_NOT_FOUND")
    state = row["state"]
    if state in ("RESERVED","DISPATCHED"):
        fail(409, "REQUEST_IN_PROGRESS")
    if state == "UNKNOWN":
        fail(504, "REQUEST_OUTCOME_UNKNOWN")
    if state == "FAILED":
        return {"state": state, "error": {"code": "DEPENDENCY_UNAVAILABLE", "message": "请求未完成"}}
    return {"state": state, "result": None}
