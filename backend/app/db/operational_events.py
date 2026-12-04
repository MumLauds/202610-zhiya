"""Bounded, metadata-only diagnostics collected within one application request."""
from contextlib import asynccontextmanager, closing
from contextvars import ContextVar
from functools import wraps
import asyncio
import logging
import re
import sqlite3
import time

from app.core.config import database_path
from app.db.connection import connect, database_ready

logger = logging.getLogger("zhiya.operations")
capture = ContextVar("operational_events", default=None)
DAYS = 30
MAX_EVENTS = 100_000
SERVICES = {"HTTP", "TEXT_MODEL", "YAYA_TURN", "IMAGE_PAGE", "IMAGE_BATCH"}
OUTCOMES = {"OK", "FAILED", "DENIED", "CANCELLED", "LOCAL", "FALLBACK", "REPLY_ONLY", "UNCHANGED"}
REASONS = {
    "MODEL_TIMEOUT", "MODEL_INVALID_RESPONSE", "MODEL_UNAVAILABLE", "MODEL_AUTH_FAILED",
    "MODEL_PROVIDER_ERROR", "MODEL_RATE_LIMITED", "MODEL_CONNECTION_ERROR", "MODEL_NOT_CONFIGURED",
    "MODEL_INTERNAL_ERROR",
    "GUARDIAN_NOT_ENROLLED", "PROFILE_NOT_AUTHORIZED", "PROFILE_CONSENT_REQUIRED", "SAFETY_BLOCK",
    "BUDGET_LEDGER_UNAVAILABLE", "BUDGET_EXCEEDED", "DEPENDENCY_UNAVAILABLE", "CLIENT_DISCONNECTED",
    "CONTEXT_LIMIT", "QUESTION_FORMAT", "BOOK_EVIDENCE_UNAVAILABLE", "MODEL_GATEWAY_UNAVAILABLE",
    "CAST_MISMATCH", "PROVIDER_UNAVAILABLE", "NOT_CONFIGURED", "OUTPUT_TRUNCATED",
}
DDL = (
    """CREATE TABLE IF NOT EXISTS operational_events (
      id INTEGER PRIMARY KEY, request_id TEXT NOT NULL, occurred_at INTEGER NOT NULL, service TEXT NOT NULL,
      outcome TEXT NOT NULL, reason TEXT, duration_ms INTEGER, prompt_tokens INTEGER, completion_tokens INTEGER,
      http_status INTEGER, route TEXT, model TEXT) STRICT""",
    "CREATE INDEX IF NOT EXISTS idx_operations_request ON operational_events(request_id,id)",
    "CREATE INDEX IF NOT EXISTS idx_operations_time ON operational_events(occurred_at)",
)


def maintain():
    if not database_ready(database_path()):
        return
    try:
        with closing(connect(timeout=0.2)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for statement in DDL:
                db.execute(statement)
            db.execute("DELETE FROM operational_events WHERE occurred_at < ?", (cutoff(),))
            db.execute("DELETE FROM operational_events WHERE id <= (SELECT max(id) FROM operational_events)-?",
                       (MAX_EVENTS,))
    except sqlite3.Error:
        logger.warning("operational_history_unavailable")


def cutoff(days=DAYS):
    return int(time.time() * 1000) - days * 86_400_000


def integer(value, ceiling):
    return value if type(value) is int and 0 <= value <= ceiling else None


def record(service, outcome, *, reason=None, duration=None, prompt=None, completion=None, status=None, route=None,
           model=None):
    events = capture.get()
    if events is None or (len(events) >= 64 and service != "HTTP") or service not in SERVICES:
        return
    if route is not None and (service != "HTTP" or not re.fullmatch(r"/api/v1/[a-z0-9_/{}/-]{1,120}", route)):
        route = None
    safe_model = model if isinstance(model, str) and re.fullmatch(r"(?:qwen|deepseek)[a-z0-9.-]{1,60}", model) else None
    safe_reason = reason if reason in REASONS else "OTHER" if reason else None
    events.append((int(time.time() * 1000), service, outcome if outcome in OUTCOMES else "FAILED",
                   safe_reason, integer(duration, 86_400_000), integer(prompt, 1_000_000),
                   integer(completion, 1_000_000), integer(status, 599), route, safe_model))


def persist(request_id, events, *, job_id=None):
    if not events or not re.fullmatch(r"[a-f0-9]{32}", request_id):
        return
    try:
        # Background writes may briefly coincide with the workshop's SQLite checkpoint.
        with closing(connect(timeout=1.0)) as db, db:
            if job_id is not None:
                # Serialize with account erasure. A late reply may see a reused numeric job ID.
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM workshop_generation_jobs WHERE id=? AND request_id=?",
                                  (job_id, request_id)).fetchone():
                    return
            db.executemany("""INSERT INTO operational_events (request_id, occurred_at, service, outcome, reason,
                duration_ms, prompt_tokens, completion_tokens, http_status, route, model) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                [(request_id, *event) for event in events])
    except sqlite3.Error:
        # Liveness of the business request does not depend on telemetry availability.
        logger.warning("operational_history_write_unavailable")


@asynccontextmanager
async def capture_job_step(job_id, request_id):
    """A worker has no HTTP context; link actual provider attempts to the original submission."""
    events = []
    token = capture.set(events)
    try:
        yield
    finally:
        capture.reset(token)
        if events:
            await asyncio.to_thread(persist, request_id, events, job_id=job_id)


def observe_image(service):
    def decorate(function):
        @wraps(function)
        async def observed(*args, **kwargs):
            start = time.monotonic()
            outcome = "FAILED"
            try:
                result = await function(*args, **kwargs)
                outcome = "OK"
                return result
            except asyncio.CancelledError:
                outcome = "CANCELLED"
                raise
            finally:
                record(service, outcome, duration=int((time.monotonic() - start) * 1000))
        return observed
    return decorate
