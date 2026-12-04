"""Additive migration and durable, expiring model-call reservations."""

import hashlib
import hmac
import logging
import math
import os
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from sqlite3 import Error, Row
from uuid import uuid4

from app.db.connection import connect
from app.services.yaya_agent_config import AGENT_VERSION, DEFAULT_MODEL_TIMEOUT_SECONDS, YayaSettings

logger = logging.getLogger("zhiya.yaya_agent")
YAYA_CONSENT_NOTICE_VERSION = "yaya-parent-v2"
_ANY_CONSENT_GENERATION = object()

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS yaya_agent_input_consents (
       profile_id INTEGER PRIMARY KEY REFERENCES child_profiles(id) ON DELETE CASCADE,
       expires_at INTEGER NOT NULL CHECK (expires_at > 0),
       granted_at INTEGER,
       notice_version TEXT,
       consent_generation TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS yaya_agent_budget_warnings (day TEXT PRIMARY KEY)""",
    """CREATE TABLE IF NOT EXISTS yaya_agent_sessions (
       session_id INTEGER PRIMARY KEY REFERENCES reading_sessions(id) ON DELETE CASCADE,
       agent_version TEXT NOT NULL CHECK (agent_version = '2.0')
    )""",
    """CREATE TABLE IF NOT EXISTS yaya_agent_calls (
       call_id TEXT PRIMARY KEY, day TEXT NOT NULL, guardian_tag TEXT NOT NULL, session_tag TEXT NOT NULL,
       ceiling_micros INTEGER NOT NULL CHECK (ceiling_micros > 0), lease_until INTEGER NOT NULL,
       settled_micros INTEGER CHECK (settled_micros >= 0),
       priced INTEGER NOT NULL DEFAULT 0 CHECK (priced IN (0,1))
    )""",
    """CREATE TABLE IF NOT EXISTS yaya_agent_event_consents (
       event_id INTEGER PRIMARY KEY REFERENCES interaction_events(id) ON DELETE CASCADE,
       consent_generation TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_yaya_calls_day ON yaya_agent_calls(day)",
)


def install_input_consents(db):
    db.execute(SCHEMA[0])
    columns = {col[1] for col in db.execute("PRAGMA table_info(yaya_agent_input_consents)")}
    if "granted_at" not in columns:
        db.execute("ALTER TABLE yaya_agent_input_consents ADD COLUMN granted_at INTEGER")
    if "notice_version" not in columns:
        db.execute("ALTER TABLE yaya_agent_input_consents ADD COLUMN notice_version TEXT")
    if "consent_generation" not in columns:
        db.execute("ALTER TABLE yaya_agent_input_consents ADD COLUMN consent_generation TEXT")


def install():
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        install_input_consents(db)
        for statement in SCHEMA[1:]:
            db.execute(statement)
        columns = {col[1] for col in db.execute("PRAGMA table_info(yaya_agent_calls)")}
        if "settled_micros" not in columns:
            db.execute("ALTER TABLE yaya_agent_calls ADD COLUMN settled_micros INTEGER CHECK (settled_micros >= 0)")
        if "priced" not in columns:
            db.execute("ALTER TABLE yaya_agent_calls ADD COLUMN priced INTEGER NOT NULL DEFAULT 0 CHECK (priced IN (0,1))")


def bind_event_consent(db, event_id: int, generation: str | None):
    if generation is not None:
        db.execute("INSERT INTO yaya_agent_event_consents (event_id, consent_generation) VALUES (?, ?)",
                   (event_id, generation))


def pin_new_session(db, settings: YayaSettings, session_id: int, guardian_id: int):
    if settings.enrolls(guardian_id):
        db.execute("INSERT INTO yaya_agent_sessions (session_id, agent_version) VALUES (?, ?)", (session_id, AGENT_VERSION))


def pinned(db, session_id: int) -> bool:
    # Older databases can continue serving with the feature off before an approved migration.
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='yaya_agent_sessions'").fetchone():
        return False
    return db.execute("SELECT 1 FROM yaya_agent_sessions WHERE session_id=?", (session_id,)).fetchone() is not None


def input_consent(db, profile_id: int):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='yaya_agent_input_consents'").fetchone():
        return None
    cursor = db.execute("SELECT * FROM yaya_agent_input_consents WHERE profile_id=?", (profile_id,))
    cursor.row_factory = Row
    row = cursor.fetchone()
    return dict(row) if row is not None else None


@dataclass(frozen=True)
class ConsentCheck:
    failure: str | None
    generation_present: bool | None = None
    generation_match: bool | None = None
    notice_version_match: bool | None = None
    grant_time_valid: bool | None = None
    expiry_valid: bool | None = None


def check_consent(consent: dict | None, now_ms: int, expected_generation=_ANY_CONSENT_GENERATION) -> ConsentCheck:
    saved = consent or {}
    granted_at, expires_at = saved.get("granted_at"), saved.get("expires_at")
    generation = saved.get("consent_generation")
    expiry_valid = type(expires_at) is int and now_ms < expires_at
    grant_valid = type(granted_at) is int and 0 < granted_at <= now_ms
    notice_matches = saved.get("notice_version") == YAYA_CONSENT_NOTICE_VERSION
    generation_present = isinstance(generation, str) and bool(generation.strip())
    generation_matches = (None if expected_generation is _ANY_CONSENT_GENERATION else
                          generation_present and generation == expected_generation)
    failure = next((reason for invalid, reason in (
        (not consent, "CONSENT_RECORD_MISSING"),
        (type(expires_at) is not int or expires_at <= 0, "EXPIRY_INVALID"),
        (not expiry_valid, "CONSENT_EXPIRED"),
        (not grant_valid, "GRANTED_AT_INVALID"),
        (not notice_matches, "NOTICE_VERSION_MISMATCH"),
        (not generation_present, "GENERATION_MISSING"),
        (generation_matches is False, "GENERATION_MISMATCH"),
    ) if invalid), None)
    return ConsentCheck(failure, generation_present, generation_matches, notice_matches, grant_valid, expiry_valid)


def consent_is_current(consent: dict | None, now_ms: int) -> bool:
    return check_consent(consent, now_ms).failure is None


def database_instance_tag(db) -> str:
    try:
        path = next(row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main")
        info = os.stat(path)
    except (Error, OSError, StopIteration):
        return "unavailable"
    return hashlib.sha256(f"{info.st_dev}:{info.st_ino}".encode()).hexdigest()[:12]


@contextmanager
def _consent_transaction(connection):
    if connection is not None:
        yield connection
        return
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def grant_input_consent(guardian_id: int, profile_id: int, expires_at: int, *,
                        notice_version: str, connection=None, now_ms: int | None = None):
    """Register an already-approved, expiring consent on the owned profile."""
    now = int(time.time() * 1000) if now_ms is None else now_ms
    if now <= 0 or expires_at <= now or notice_version != YAYA_CONSENT_NOTICE_VERSION:
        raise ValueError("Input consent requires a current notice and a valid authorization period")
    with _consent_transaction(connection) as db:
        install_input_consents(db)
        updated = db.execute(
            """INSERT INTO yaya_agent_input_consents(profile_id, expires_at, granted_at, notice_version, consent_generation)
               SELECT id, ?, ?, ?, ? FROM child_profiles WHERE id=? AND guardian_id=?
               ON CONFLICT(profile_id) DO UPDATE SET expires_at=excluded.expires_at,
               granted_at=excluded.granted_at, notice_version=excluded.notice_version,
               consent_generation=excluded.consent_generation""",
            (expires_at, now, notice_version, uuid4().hex, profile_id, guardian_id),
        )
        if updated.rowcount != 1:
            raise ValueError("Input consent requires an owned profile")


def revoke_input_consent(guardian_id: int, profile_id: int, *, connection=None):
    with _consent_transaction(connection) as db:
        if input_consent(db, profile_id) is None:
            return
        db.execute(
            """DELETE FROM yaya_agent_input_consents WHERE profile_id IN
               (SELECT id FROM child_profiles WHERE id=? AND guardian_id=?)""",
            (profile_id, guardian_id),
        )


def input_consent_active(db, profile_id: int, generation=_ANY_CONSENT_GENERATION, audit=None) -> bool:
    check = check_consent(input_consent(db, profile_id), int(time.time() * 1000), generation)
    if audit:
        audit(check, database_instance_tag(db))
    return check.failure is None


def dispatch_consent_active(profile_id: int, generation: str | None, audit=None) -> bool:
    if not isinstance(generation, str) or not generation:
        if audit:
            audit(ConsentCheck("GENERATION_MISSING", generation_present=False), "unavailable")
        return False
    with closing(connect(timeout=0.2)) as db:
        return input_consent_active(db, profile_id, generation, audit)


def purge_expired(db, settings: YayaSettings, today: date):
    cutoff = (today - timedelta(days=settings.retention_days - 1)).isoformat()
    db.execute("DELETE FROM yaya_agent_calls WHERE day < ?", (cutoff,))
    db.execute("DELETE FROM yaya_agent_budget_warnings WHERE day < ?", (cutoff,))


def reserve_or_reason(settings: YayaSettings, call_id: str, guardian_id: int, session_id: int,
                      ceiling_micros: int, profile_id: int, consent_generation: str | None, audit=None) -> str | None:
    if not isinstance(consent_generation, str) or not consent_generation:
        if audit:
            audit(ConsentCheck("GENERATION_MISSING", generation_present=False), "unavailable")
        return "PROFILE_CONSENT_REQUIRED"
    return _reserve(settings, call_id, guardian_id, session_id, ceiling_micros, profile_id, consent_generation, audit)


def reserve_in_transaction(db, settings: YayaSettings, call_id: str, guardian_id: int, session_id: int,
                           ceiling_micros: int, profile_id: int, consent_generation, *, audit=None,
                           now_ms: int | None = None):
    """Shared accounting primitive. Caller owns BEGIN IMMEDIATE and commit/rollback.

    Returns (refusal reason, optional warning metadata). Never sends requests.
    A caller must not treat success before commit as permission to dispatch.
    """
    if not db.in_transaction:
        raise RuntimeError("ledger reservation requires an active write transaction")
    if ceiling_micros <= 0:
        return "BUDGET_LIMIT", None
    guardian = hmac.digest(settings.ledger_secret.encode(), f"guardian:{guardian_id}".encode(), "sha256").hex()
    session = hmac.digest(settings.ledger_secret.encode(), f"session:{session_id}".encode(), "sha256").hex()
    if now_ms is None:
        if not input_consent_active(db, profile_id, consent_generation, audit):
            return "PROFILE_CONSENT_REQUIRED", None
        now = time.time()
    else:
        check = check_consent(input_consent(db, profile_id), now_ms, consent_generation)
        if audit:
            audit(check, database_instance_tag(db))
        if check.failure is not None:
            return "PROFILE_CONSENT_REQUIRED", None
        now = now_ms / 1000
    today = datetime.fromtimestamp(now, timezone.utc).date()
    purge_expired(db, settings, today)
    usage = db.execute(
        """SELECT COALESCE(SUM(COALESCE(settled_micros, ceiling_micros)) FILTER (WHERE priced = 1), 0),
                  COUNT(*) FILTER (WHERE guardian_tag = ?),
                  COUNT(*) FILTER (WHERE session_tag = ?),
                  COUNT(*) FILTER (WHERE priced = 0)
           FROM yaya_agent_calls WHERE day = ?""",
        (guardian, session, today.isoformat()),
    ).fetchone()
    active, session_active = db.execute(
        "SELECT COUNT(*), COUNT(*) FILTER (WHERE session_tag = ?) FROM yaya_agent_calls WHERE lease_until > ?",
        (session, int(now * 1000)),
    ).fetchone()
    # Old ledger estimates used a different unit. Hold that UTC day without repricing them.
    if usage[3]:
        return "DEPENDENCY_UNAVAILABLE", None
    committed_micros = usage[0] + ceiling_micros
    if committed_micros > settings.daily_micros:
        return "BUDGET_LIMIT", None
    if usage[1] >= settings.guardian_calls:
        return "GUARDIAN_CALL_LIMIT", None
    if usage[2] >= settings.session_calls:
        return "SESSION_CALL_LIMIT", None
    if active >= settings.concurrency or session_active:
        return "AGENT_BUSY", None
    # Leave two seconds for cancellation and settlement after the total model deadline.
    timeout = settings.model.model_timeout_seconds if settings.model else DEFAULT_MODEL_TIMEOUT_SECONDS
    lease_ms = math.ceil((timeout + 2) * 1000)
    db.execute("""INSERT INTO yaya_agent_calls (call_id, day, guardian_tag, session_tag, ceiling_micros, lease_until, priced)
                  VALUES (?, ?, ?, ?, ?, ?, 1)""",
               (call_id, today.isoformat(), guardian, session, ceiling_micros, int(now * 1000) + lease_ms))
    warn = committed_micros * 5 >= settings.daily_micros * 4 and db.execute(
        "INSERT OR IGNORE INTO yaya_agent_budget_warnings(day) VALUES (?)", (today.isoformat(),),
    ).rowcount == 1
    return None, (today.isoformat(), committed_micros, settings.daily_micros) if warn else None


def _reserve(settings: YayaSettings, call_id: str, guardian_id: int, session_id: int,
             ceiling_micros: int, profile_id: int, consent_generation, audit=None) -> str | None:
    """Existing Web entry point; unchanged transaction and warning ownership."""
    if ceiling_micros <= 0:
        return "BUDGET_LIMIT"
    with closing(connect(timeout=0.2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        reason, warning = reserve_in_transaction(db, settings, call_id, guardian_id, session_id,
                                                ceiling_micros, profile_id, consent_generation, audit=audit)
    if warning:
        logger.warning("yaya outcome=BUDGET_NEAR_LIMIT day=%s committed_micros=%d daily_micros=%d", *warning)
    return reason


def reserve(settings: YayaSettings, call_id: str, guardian_id: int, session_id: int,
            ceiling_micros: int, profile_id: int) -> bool:
    return _reserve(settings, call_id, guardian_id, session_id, ceiling_micros, profile_id, _ANY_CONSENT_GENERATION) is None


def settle(call_id: str, actual_micros: int | None):
    # Missing usage retains the reservation, while every outcome releases the concurrency lease.
    with closing(connect(timeout=0.2)) as db, db:
        db.execute("""UPDATE yaya_agent_calls SET lease_until=0, settled_micros=?
                      WHERE call_id=? AND lease_until>0""", (actual_micros, call_id))


def expire(settings: YayaSettings):
    with closing(connect(timeout=0.2)) as db, db:
        if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='yaya_agent_calls'").fetchone():
            purge_expired(db, settings, datetime.now(timezone.utc).date())
