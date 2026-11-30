"""Additive migration and durable, expiring model-call reservations."""

import hmac
import logging
import math
import time
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from sqlite3 import Row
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


def consent_is_current(consent: dict | None, now_ms: int) -> bool:
    if not consent:
        return False
    granted_at, expires_at = consent.get("granted_at"), consent.get("expires_at")
    generation = consent.get("consent_generation")
    return (type(granted_at) is int and type(expires_at) is int and 0 < granted_at <= now_ms < expires_at
            and consent.get("notice_version") == YAYA_CONSENT_NOTICE_VERSION
            and isinstance(generation, str) and bool(generation.strip()))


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


def input_consent_active(db, profile_id: int, generation=_ANY_CONSENT_GENERATION) -> bool:
    consent = input_consent(db, profile_id)
    return (consent_is_current(consent, int(time.time() * 1000))
            and (generation is _ANY_CONSENT_GENERATION or generation == consent["consent_generation"]))


def dispatch_consent_active(profile_id: int, generation: str | None) -> bool:
    if not isinstance(generation, str) or not generation:
        return False
    with closing(connect(timeout=0.2)) as db:
        return input_consent_active(db, profile_id, generation)


def purge_expired(db, settings: YayaSettings, today: date):
    cutoff = (today - timedelta(days=settings.retention_days - 1)).isoformat()
    db.execute("DELETE FROM yaya_agent_calls WHERE day < ?", (cutoff,))
    db.execute("DELETE FROM yaya_agent_budget_warnings WHERE day < ?", (cutoff,))


def reserve_or_reason(settings: YayaSettings, call_id: str, guardian_id: int, session_id: int,
                      ceiling_micros: int, profile_id: int, consent_generation: str | None) -> str | None:
    if not isinstance(consent_generation, str) or not consent_generation:
        return "PROFILE_CONSENT_REQUIRED"
    return _reserve(settings, call_id, guardian_id, session_id, ceiling_micros, profile_id, consent_generation)


def _reserve(settings: YayaSettings, call_id: str, guardian_id: int, session_id: int,
             ceiling_micros: int, profile_id: int, consent_generation) -> str | None:
    """Return a refusal reason, or None after atomically recording a reservation."""
    if ceiling_micros <= 0:
        return "BUDGET_LIMIT"
    guardian = hmac.digest(settings.ledger_secret.encode(), f"guardian:{guardian_id}".encode(), "sha256").hex()
    session = hmac.digest(settings.ledger_secret.encode(), f"session:{session_id}".encode(), "sha256").hex()
    with closing(connect(timeout=0.2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        # Serialize admission with revocation; the earlier reading context can be stale.
        if not input_consent_active(db, profile_id, consent_generation):
            return "PROFILE_CONSENT_REQUIRED"
        now = time.time()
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
            return "DEPENDENCY_UNAVAILABLE"
        committed_micros = usage[0] + ceiling_micros
        if committed_micros > settings.daily_micros:
            return "BUDGET_LIMIT"
        if usage[1] >= settings.guardian_calls:
            return "GUARDIAN_CALL_LIMIT"
        if usage[2] >= settings.session_calls:
            return "SESSION_CALL_LIMIT"
        if active >= settings.concurrency or session_active:
            return "AGENT_BUSY"
        # Leave two seconds for cancellation and settlement after the total model deadline.
        timeout = settings.model.model_timeout_seconds if settings.model else DEFAULT_MODEL_TIMEOUT_SECONDS
        lease_ms = math.ceil((timeout + 2) * 1000)
        db.execute("""INSERT INTO yaya_agent_calls (call_id, day, guardian_tag, session_tag, ceiling_micros, lease_until, priced)
                      VALUES (?, ?, ?, ?, ?, ?, 1)""",
                   (call_id, today.isoformat(), guardian, session, ceiling_micros, int(now * 1000) + lease_ms))
        warn = committed_micros * 5 >= settings.daily_micros * 4 and db.execute(
            "INSERT OR IGNORE INTO yaya_agent_budget_warnings(day) VALUES (?)", (today.isoformat(),),
        ).rowcount == 1
    if warn:
        logger.warning("yaya outcome=BUDGET_NEAR_LIMIT day=%s committed_micros=%d daily_micros=%d",
                       today.isoformat(), committed_micros, settings.daily_micros)
    return None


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
