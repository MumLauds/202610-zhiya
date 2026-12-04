"""Additive, profile-scoped storage for explicitly authorized long-term memory."""

import sqlite3
import time
from contextlib import closing, contextmanager
from uuid import uuid4

from app.db import yaya_agent
from app.db.connection import connect

NOTICE_VERSION = "yaya-memory-v1"
DURATION_DAYS = 90
DAY_MS = 86_400_000
KINDS = ("INTEREST", "STORY_PREFERENCE", "INTERACTION_PREFERENCE", "SHARED_EXPERIENCE", "OPEN_TOPIC")
STATES = ("ACTIVE", "PENDING_REVIEW", "ARCHIVED", "REJECTED")

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS yaya_memory_consents (
        profile_id INTEGER PRIMARY KEY REFERENCES child_profiles(id) ON DELETE CASCADE,
        consent_generation TEXT NOT NULL,
        agent_generation TEXT NOT NULL,
        granted_at INTEGER NOT NULL,
        expires_at INTEGER NOT NULL CHECK (expires_at > granted_at),
        paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
        UNIQUE (profile_id, consent_generation)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS yaya_memory_event_consents (
        event_id INTEGER PRIMARY KEY REFERENCES interaction_events(id) ON DELETE CASCADE,
        profile_id INTEGER NOT NULL,
        consent_generation TEXT NOT NULL,
        UNIQUE (event_id, profile_id, consent_generation),
        FOREIGN KEY (profile_id, consent_generation)
            REFERENCES yaya_memory_consents(profile_id, consent_generation) ON DELETE CASCADE
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS yaya_memories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        profile_id INTEGER NOT NULL,
        consent_generation TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('INTEREST','STORY_PREFERENCE','INTERACTION_PREFERENCE','SHARED_EXPERIENCE','OPEN_TOPIC')),
        key TEXT NOT NULL CHECK (length(key) BETWEEN 1 AND 48),
        value TEXT NOT NULL CHECK (length(value) BETWEEN 1 AND 60),
        status TEXT NOT NULL CHECK (status IN ('ACTIVE','PENDING_REVIEW','ARCHIVED','REJECTED')),
        confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
        corrected INTEGER NOT NULL DEFAULT 0 CHECK (corrected IN (0, 1)),
        observed_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        revision INTEGER NOT NULL DEFAULT 0,
        UNIQUE (id, profile_id, consent_generation),
        FOREIGN KEY (profile_id, consent_generation)
            REFERENCES yaya_memory_consents(profile_id, consent_generation) ON DELETE CASCADE
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS yaya_memory_sources (
        memory_id INTEGER NOT NULL,
        event_id INTEGER NOT NULL,
        profile_id INTEGER NOT NULL,
        consent_generation TEXT NOT NULL,
        PRIMARY KEY (memory_id, event_id),
        FOREIGN KEY (memory_id, profile_id, consent_generation)
            REFERENCES yaya_memories(id, profile_id, consent_generation) ON DELETE CASCADE,
        FOREIGN KEY (event_id, profile_id, consent_generation)
            REFERENCES yaya_memory_event_consents(event_id, profile_id, consent_generation) ON DELETE CASCADE
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS yaya_memory_jobs (
        id INTEGER PRIMARY KEY,
        profile_id INTEGER NOT NULL REFERENCES child_profiles(id) ON DELETE CASCADE,
        consent_generation TEXT NOT NULL,
        session_id INTEGER REFERENCES reading_sessions(id) ON DELETE CASCADE,
        session_revision INTEGER NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')),
        attempts INTEGER NOT NULL DEFAULT 0,
        available_at INTEGER NOT NULL,
        worker_token TEXT,
        lease_until INTEGER,
        dispatched_at INTEGER,
        UNIQUE (session_id, session_revision)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS yaya_memory_events (
        id INTEGER PRIMARY KEY,
        profile_id INTEGER REFERENCES child_profiles(id) ON DELETE SET NULL,
        action TEXT NOT NULL CHECK (action IN ('GRANT','PAUSE','RESUME','REVOKE','EDIT','DELETE','MODEL_DISPATCH')),
        fingerprint TEXT,
        reserved_micros INTEGER NOT NULL DEFAULT 0 CHECK (reserved_micros >= 0),
        settled_micros INTEGER CHECK (settled_micros >= 0),
        created_at INTEGER NOT NULL
    ) STRICT""",
    """CREATE INDEX IF NOT EXISTS idx_yaya_memories_profile
        ON yaya_memories(profile_id, status, kind, updated_at DESC, id DESC)""",
    "CREATE INDEX IF NOT EXISTS idx_yaya_memory_sources_event ON yaya_memory_sources(event_id)",
    "CREATE INDEX IF NOT EXISTS idx_yaya_memory_event_generation ON yaya_memory_event_consents(profile_id, consent_generation)",
    "CREATE INDEX IF NOT EXISTS idx_yaya_memory_jobs_queue ON yaya_memory_jobs(state, available_at)",
    "CREATE INDEX IF NOT EXISTS idx_yaya_memory_events_profile ON yaya_memory_events(profile_id, fingerprint, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_yaya_memory_events_model ON yaya_memory_events(created_at) WHERE action='MODEL_DISPATCH'",
    """CREATE TRIGGER IF NOT EXISTS trg_yaya_memory_profile_deleted BEFORE DELETE ON child_profiles
        BEGIN DELETE FROM yaya_memory_events WHERE profile_id=OLD.id AND action<>'MODEL_DISPATCH'; END""",
    """CREATE TRIGGER IF NOT EXISTS trg_yaya_memory_source_deleted
        AFTER DELETE ON yaya_memory_sources
        WHEN NOT EXISTS (SELECT 1 FROM yaya_memory_sources WHERE memory_id=OLD.memory_id)
        BEGIN DELETE FROM yaya_memories WHERE id=OLD.memory_id; END""",
)


def now_ms():
    return time.time_ns() // 1_000_000


@contextmanager
def transaction(*, write=False, timeout=1.0):
    with closing(connect(timeout=timeout)) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def table_exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (name,)).fetchone() is not None


def install(*, enable_fts=True):
    with transaction(write=True) as db:
        for statement in SCHEMA:
            db.execute(statement)
        if "settled_micros" not in {r[1] for r in db.execute("PRAGMA table_info(yaya_memory_events)")}:
            db.execute("ALTER TABLE yaya_memory_events ADD COLUMN settled_micros INTEGER CHECK (settled_micros >= 0)")
        if not enable_fts or table_exists(db, "yaya_memory_search"):
            return
        try:
            db.execute("""CREATE VIRTUAL TABLE yaya_memory_search USING fts5(
                key, value, tokenize='trigram', content='yaya_memories', content_rowid='id')""")
        except sqlite3.OperationalError as exc:
            if not any(reason in str(exc).lower() for reason in ("no such module", "no such tokenizer")):
                raise
            return
        db.execute("""CREATE TRIGGER yaya_memory_search_insert AFTER INSERT ON yaya_memories BEGIN
            INSERT INTO yaya_memory_search(rowid,key,value) VALUES(NEW.id,NEW.key,NEW.value); END""")
        db.execute("""CREATE TRIGGER yaya_memory_search_delete AFTER DELETE ON yaya_memories BEGIN
            INSERT INTO yaya_memory_search(yaya_memory_search,rowid,key,value)
            VALUES('delete',OLD.id,OLD.key,OLD.value); END""")
        db.execute("""CREATE TRIGGER yaya_memory_search_update AFTER UPDATE OF key,value ON yaya_memories BEGIN
            INSERT INTO yaya_memory_search(yaya_memory_search,rowid,key,value)
            VALUES('delete',OLD.id,OLD.key,OLD.value);
            INSERT INTO yaya_memory_search(rowid,key,value) VALUES(NEW.id,NEW.key,NEW.value); END""")
        db.execute("INSERT INTO yaya_memory_search(yaya_memory_search) VALUES('rebuild')")


def consent(db, profile_id):
    return db.execute("SELECT * FROM yaya_memory_consents WHERE profile_id=?", (profile_id,)).fetchone()


def active_consent(db, profile_id, now, *, generation=None, agent_generation=None):
    saved = consent(db, profile_id)
    if (saved is None or saved["paused"] or saved["expires_at"] <= now
            or (generation is not None and generation != saved["consent_generation"])
            or (agent_generation is not None and agent_generation != saved["agent_generation"])):
        return None
    current = yaya_agent.input_consent(db, profile_id)
    if yaya_agent.check_consent(current, now, saved["agent_generation"]).failure is not None:
        return None
    return saved


def cancel(db, profile_id):
    db.execute("""UPDATE yaya_memory_jobs SET state='CANCELLED', worker_token=NULL, lease_until=NULL
                  WHERE profile_id=? AND state IN ('QUEUED','RUNNING')""", (profile_id,))


def log_action(db, profile_id, action, now, fingerprint=None):
    db.execute("""INSERT INTO yaya_memory_events(profile_id,action,created_at,fingerprint)
                  VALUES(?,?,?,?)""", (profile_id, action, now, fingerprint))


def revoke(db, profile_id):
    cancel(db, profile_id)
    db.execute("DELETE FROM yaya_memory_consents WHERE profile_id=?", (profile_id,))
    db.execute("DELETE FROM yaya_memory_events WHERE profile_id=? AND fingerprint IS NOT NULL", (profile_id,))
    # Retain only the job idempotency marker, detached from the old reading session.
    db.execute("UPDATE yaya_memory_jobs SET session_id=NULL WHERE profile_id=?", (profile_id,))


def grant(db, profile_id, current_agent, now):
    saved = consent(db, profile_id)
    if saved and saved["expires_at"] > now and saved["agent_generation"] == current_agent["consent_generation"]:
        return
    revoke(db, profile_id)
    # Both consents must remain current. Memory needs its own grant after the Agent generation changes.
    db.execute("""INSERT INTO yaya_memory_consents
                  (profile_id,consent_generation,agent_generation,granted_at,expires_at) VALUES(?,?,?,?,?)""",
               (profile_id, uuid4().hex, current_agent["consent_generation"], now,
                min(current_agent["expires_at"], now + DURATION_DAYS * DAY_MS)))
    log_action(db, profile_id, "GRANT", now)


def bind_event(db, event_id, profile_id, now, agent_generation=None, *, generation=None):
    saved = active_consent(db, profile_id, now, agent_generation=agent_generation, generation=generation)
    if saved is not None:
        db.execute("""INSERT INTO yaya_memory_event_consents(event_id,profile_id,consent_generation)
                      VALUES(?,?,?)""", (event_id, profile_id, saved["consent_generation"]))


def enqueue(db, session_id, revision, profile_id, now):
    saved = active_consent(db, profile_id, now)
    if saved is not None:
        db.execute("""INSERT INTO yaya_memory_jobs
                      (profile_id,consent_generation,session_id,session_revision,state,available_at)
                      SELECT ?,?,?,?,'QUEUED',?
                      WHERE EXISTS (
                        SELECT 1 FROM yaya_memory_event_consents c JOIN interaction_events e ON e.id=c.event_id
                        WHERE e.session_id=? AND c.profile_id=? AND c.consent_generation=?
                      ) ON CONFLICT(session_id,session_revision) DO NOTHING""",
                   (profile_id, saved["consent_generation"], session_id, revision, now, session_id,
                    profile_id, saved["consent_generation"]))


def capture_generation(db, profile_id, agent_generation, now):
    try:
        saved = active_consent(db, profile_id, now, agent_generation=agent_generation)
    except sqlite3.Error:
        return None
    return saved["consent_generation"] if saved else None


@contextmanager
def optional_write(db):
    """A memory failure must not roll back the caller's already saved reading event."""
    db.execute("SAVEPOINT yaya_memory_optional")
    try:
        yield
    except sqlite3.Error:
        db.execute("ROLLBACK TO yaya_memory_optional")
    finally:
        db.execute("RELEASE yaya_memory_optional")
