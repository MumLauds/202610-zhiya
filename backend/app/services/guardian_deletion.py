"""Guardian erasure and replay from a journal outside business backups."""

import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from app.core.config import database_path
from app.db.connection import connect
from app.services.cleanup import delete_session_rows
from app.services.erased_media import remember_version_media, sweep

DAY = 86400
BACKUP_DAYS = 30
REPLAY_DAYS = 45
AUDIT_DAYS = 180
TABLES = {"accounts", "storybooks", "story_versions"}


class SharedHistoryError(Exception):
    """An older database contains a dependency owned by a different family."""


def _key():
    raw = os.environ.get("ZHIYA_DELETION_KEY", "")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", raw):
        raise sqlite3.OperationalError("missing deletion key")
    return bytes.fromhex(raw)


def _journal_path():
    raw = os.environ.get("ZHIYA_DELETION_LEDGER", "")
    if not raw or not Path(raw).is_absolute():
        raise sqlite3.OperationalError("missing deletion journal path")
    path = Path(raw).resolve()
    db_path = database_path().resolve()
    pins = db_path.with_name(f".{db_path.name}.media_pins")
    media = os.environ.get("ZHIYA_MEDIA_ROOT")
    if (path.parent == db_path.parent or path.is_relative_to(pins)
            or path.is_relative_to(pins.with_name(pins.name + ".bindings"))
            or (media and path.is_relative_to(Path(media).resolve()))):
        raise sqlite3.OperationalError("deletion journal requires an independent directory")
    return path


def initialize():
    """Explicit administration step. Never replaces or creates missing journals on startup."""
    path, key = _journal_path(), _key()
    identity = secrets.token_hex(16)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE binding (proof TEXT PRIMARY KEY) STRICT")
        db.execute("INSERT INTO binding VALUES (?)", (hmac.digest(key, identity.encode(), "sha256").hex(),))
        db.execute("CREATE TABLE markers (seq INTEGER PRIMARY KEY, tag TEXT UNIQUE NOT NULL, erased_at INTEGER NOT NULL) STRICT")
        db.execute("CREATE TABLE position (issued INTEGER NOT NULL, retired INTEGER NOT NULL) STRICT")
        db.execute("INSERT INTO position VALUES(0,0)")
        db.execute("CREATE TABLE audit (receipt TEXT PRIMARY KEY, day INTEGER NOT NULL) STRICT")
    return identity


def _attach(db):
    path, key = _journal_path(), _key()
    identity = os.environ.get("ZHIYA_DELETION_LEDGER_ID", "")
    if not re.fullmatch("[0-9a-f]{32}", identity) or not path.is_file():
        raise sqlite3.OperationalError("deletion journal unavailable")
    db.execute("ATTACH DATABASE ? AS erasures", (path.as_uri() + "?mode=rw",))
    proof = db.execute("SELECT proof FROM erasures.binding").fetchone()
    if not proof or not hmac.compare_digest(proof[0], hmac.digest(key, identity.encode(), "sha256").hex()):
        raise sqlite3.OperationalError("deletion journal binding mismatch")
    # SQLite super-journals atomically commit both local files in rollback mode.
    for schema in ("main", "erasures"):
        if (db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] != "delete"
                or db.execute(f"PRAGMA {schema}.synchronous").fetchone()[0] < 2):
            raise sqlite3.OperationalError("durable rollback journals required")
        db.execute(f"PRAGMA {schema}.secure_delete=ON")
    return key


def has_table(db, name):
    return db.execute("SELECT 1 FROM main.sqlite_schema WHERE type='table' AND name=?", (name,)).fetchone() is not None


def next_id(db, table):
    if table not in TABLES:
        raise ValueError("unsupported identifier")
    if not has_table(db, "erasure_id_floors"):
        return None
    return db.execute(f"""SELECT max((SELECT coalesce(max(id),0) FROM {table}),
                          coalesce((SELECT floor FROM erasure_id_floors WHERE kind=?),0))+1""", (table,)).fetchone()[0]


def _remember_floor(db, table, value):
    if value:
        db.execute("""INSERT INTO erasure_id_floors VALUES (?,?) ON CONFLICT(kind)
                      DO UPDATE SET floor=max(floor, excluded.floor)""", (table, value))


def _legacy_birth(row):
    salt = row["password_hash"].split("$")
    if len(salt) != 6 or not re.fullmatch("[0-9a-f]{32}", salt[4]):
        return None
    return bytes.fromhex(salt[4])


def _install_births(db):
    db.execute("""CREATE TABLE IF NOT EXISTS guardian_births(account_id INTEGER PRIMARY KEY
                  REFERENCES accounts(id) ON DELETE CASCADE, birth BLOB UNIQUE NOT NULL) STRICT""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS guardian_birth_on_register AFTER INSERT ON accounts
                  WHEN NEW.role='GUARDIAN' BEGIN
                  INSERT INTO guardian_births VALUES(NEW.id, randomblob(16)); END""")
    # Before this migration the password salt was fixed for the lifetime of an account.
    # A pre-migration backup therefore produces the same birth value during replay.
    for row in db.execute("""SELECT id,password_hash FROM accounts WHERE role='GUARDIAN'
                          AND id NOT IN (SELECT account_id FROM guardian_births)""").fetchall():
        birth = _legacy_birth(row)
        if birth:
            db.execute("INSERT INTO guardian_births VALUES (?,?)", (row["id"], birth))


def subject_tag(db, key, guardian):
    row = db.execute("SELECT birth FROM guardian_births WHERE account_id=?", (guardian,)).fetchone()
    return hmac.digest(key, b"guardian-birth:v1:" + row[0], "sha256").hex() if row else None


def _purge(db, guardian):
    sessions = [r[0] for r in db.execute("""SELECT s.id FROM reading_sessions s JOIN child_profiles p
                    ON p.id=s.profile_id WHERE p.guardian_id=?""", (guardian,))]
    owned = "SELECT id FROM storybooks WHERE owner_guardian_id=?"
    versions = f"SELECT id FROM story_versions WHERE storybook_id IN ({owned})"
    foreign_read = db.execute(f"""SELECT 1 FROM reading_sessions s JOIN child_profiles p ON p.id=s.profile_id
                        WHERE s.version_id IN ({versions}) AND p.guardian_id<>? LIMIT 1""", (guardian, guardian)).fetchone()
    foreign_grant = db.execute(f"""SELECT 1 FROM child_grant_books b JOIN child_grants g ON g.id=b.grant_id
                        JOIN child_profiles p ON p.id=g.profile_id WHERE b.version_id IN ({versions})
                        AND p.guardian_id<>? LIMIT 1""", (guardian, guardian)).fetchone()
    foreign_source = db.execute(f"""SELECT 1 FROM story_versions v WHERE v.source_version_id IN ({versions})
                          AND v.storybook_id NOT IN ({owned}) LIMIT 1""", (guardian, guardian)).fetchone()
    other_approval = db.execute(f"""SELECT 1 FROM story_versions WHERE reviewed_by_id=?
                      AND storybook_id NOT IN ({owned}) LIMIT 1""", (guardian, guardian)).fetchone()
    # Older databases can contain cross-family continuations, even for a shared library book.
    # Cover both explicit foreign keys and the session ID stored in a creation receipt.
    foreign_session_reference = db.execute("""
        WITH family_sessions AS (
            SELECT s.id FROM reading_sessions s JOIN child_profiles p ON p.id=s.profile_id
            WHERE p.guardian_id=:guardian
        )
        SELECT 1 FROM reading_sessions s JOIN child_profiles p ON p.id=s.profile_id
        WHERE p.guardian_id<>:guardian AND s.source_reading_session_id IN family_sessions
        UNION ALL
        SELECT 1 FROM story_versions v JOIN storybooks b ON b.id=v.storybook_id
        WHERE b.owner_guardian_id IS NOT :guardian AND v.source_session_id IN family_sessions
        UNION ALL
        SELECT 1 FROM request_executions WHERE owner_account_id<>:guardian AND (
            session_id IN family_sessions OR source_reading_session_id IN family_sessions OR
            (scope_type='SESSION_CREATE' AND json_extract(response_body,'$.data.readingSessionId') IN family_sessions)
        ) LIMIT 1
    """, {"guardian": guardian}).fetchone()
    if foreign_read or foreign_grant or foreign_source or other_approval or foreign_session_reference:
        raise SharedHistoryError()
    db.execute("UPDATE erasure_replay_state SET media_pending=1")
    remember_version_media(db, db.execute(f"""SELECT id,approved_page_media_json FROM story_versions
                             WHERE storybook_id IN ({owned})""", (guardian,)).fetchall())
    if has_table(db, "operational_events"):
        db.execute("""DELETE FROM operational_events WHERE request_id IN (
            SELECT json_extract(response_body,'$.requestId') FROM request_executions WHERE owner_account_id=?)""", (guardian,))
        if has_table(db, "workshop_generation_jobs"):
            db.execute("""DELETE FROM operational_events WHERE request_id IN (
                SELECT j.request_id FROM workshop_generation_jobs j JOIN request_executions e ON e.id=j.id
                WHERE e.owner_account_id=?)""", (guardian,))
    db.execute("CREATE TABLE IF NOT EXISTS erasure_id_floors(kind TEXT PRIMARY KEY, floor INTEGER NOT NULL) STRICT")
    _remember_floor(db, "accounts", guardian)
    _remember_floor(db, "storybooks", db.execute("SELECT max(id) FROM storybooks WHERE owner_guardian_id=?", (guardian,)).fetchone()[0])
    _remember_floor(db, "story_versions", db.execute(f"SELECT max(id) FROM story_versions WHERE id IN ({versions})", (guardian,)).fetchone()[0])
    for sid in sessions:
        delete_session_rows(db, sid)
    db.execute("DELETE FROM request_executions WHERE owner_account_id=?", (guardian,))
    grants = """SELECT g.id FROM child_grants g JOIN child_profiles p ON p.id=g.profile_id WHERE p.guardian_id=?"""
    db.execute(f"DELETE FROM child_grant_books WHERE grant_id IN ({grants})", (guardian,))
    db.execute("DELETE FROM child_grants WHERE profile_id IN (SELECT id FROM child_profiles WHERE guardian_id=?)", (guardian,))
    db.execute("DELETE FROM child_profiles WHERE guardian_id=?", (guardian,))
    for table in ("story_branches", "story_pages"):
        db.execute(f"DELETE FROM {table} WHERE version_id IN ({versions})", (guardian,))
    db.execute(f"DELETE FROM story_versions WHERE storybook_id IN ({owned})", (guardian,))
    db.execute("DELETE FROM storybooks WHERE owner_guardian_id=?", (guardian,))
    db.execute("DELETE FROM auth_sessions WHERE account_id=?", (guardian,))
    # Preserve global cost/leases while dropping per-family lookup keys.
    if has_table(db, "yaya_agent_calls"):
        budget_key = os.environ.get("YAYA_AGENT2_LEDGER_SECRET", "")
        if budget_key:
            tag = hmac.digest(budget_key.encode(), f"guardian:{guardian}".encode(), "sha256").hex()
            db.execute("""UPDATE yaya_agent_calls SET guardian_tag=lower(hex(randomblob(32))),
                          session_tag=lower(hex(randomblob(32))) WHERE guardian_tag=?""", (tag,))
    db.execute("DELETE FROM accounts WHERE id=? AND role='GUARDIAN'", (guardian,))
    return sessions


def _position(db):
    identity = os.environ["ZHIYA_DELETION_LEDGER_ID"]
    db.execute("""CREATE TABLE IF NOT EXISTS erasure_replay_state(
                  singleton INTEGER PRIMARY KEY CHECK(singleton=1), binding TEXT NOT NULL, applied INTEGER NOT NULL,
                  media_pending INTEGER NOT NULL DEFAULT 0) STRICT""")
    db.execute("INSERT OR IGNORE INTO erasure_replay_state(singleton,binding,applied) VALUES (1,?,0)", (identity,))
    binding, applied = db.execute("SELECT binding,applied FROM erasure_replay_state WHERE singleton=1").fetchone()
    issued, retired = db.execute("SELECT issued,retired FROM erasures.position").fetchone()
    if binding != identity or not retired <= applied <= issued:
        raise sqlite3.OperationalError("journal cannot prove complete replay for this database")
    return issued, applied


def erase(db, row):
    key = _attach(db)
    issued, applied = _position(db)
    if issued != applied:
        raise sqlite3.OperationalError("journal replay required")
    _install_births(db)
    tag = subject_tag(db, key, row["id"])
    if not tag:
        raise sqlite3.OperationalError("unsupported legacy identity")
    sessions = _purge(db, row["id"])
    now = int(time.time())
    db.execute("INSERT INTO erasures.markers VALUES (?,?,?)", (issued + 1, tag, now))
    db.execute("UPDATE erasures.position SET issued=?", (issued + 1,))
    db.execute("UPDATE erasure_replay_state SET applied=?", (issued + 1,))
    db.execute("INSERT INTO erasures.audit VALUES (?,?)", (secrets.token_hex(16), now // DAY))
    return sessions


def replay(db):
    key = _attach(db)
    issued, applied = _position(db)
    _install_births(db)
    if issued == applied:
        return 0
    removed = 0
    for row in db.execute("SELECT id,password_hash FROM accounts WHERE role='GUARDIAN'").fetchall():
        tag = subject_tag(db, key, row["id"])
        if tag and db.execute("SELECT 1 FROM erasures.markers WHERE tag=?", (tag,)).fetchone():
            _purge(db, row["id"])
            removed += 1
    db.execute("UPDATE erasure_replay_state SET applied=?", (issued,))
    return removed


def expire_journal(db, now):
    _attach(db)
    issued, applied = _position(db)
    if issued != applied:
        raise sqlite3.OperationalError("journal replay required")
    cutoff = now - REPLAY_DAYS * DAY
    first_needed = db.execute("SELECT min(seq) FROM erasures.markers WHERE erased_at>=?", (cutoff,)).fetchone()[0]
    last_expired = issued if first_needed is None else first_needed - 1
    db.execute("UPDATE erasures.position SET retired=max(retired,?)", (last_expired,))
    markers = db.execute("DELETE FROM erasures.markers WHERE seq<=?", (last_expired,)).rowcount
    audits = db.execute("DELETE FROM erasures.audit WHERE day<?", (now // DAY - AUDIT_DAYS,)).rowcount
    return markers, audits


def before_serving() -> bool:
    configured = any(os.environ.get(name) for name in (
        "ZHIYA_DELETION_LEDGER", "ZHIYA_DELETION_KEY", "ZHIYA_DELETION_LEDGER_ID"))
    if not configured and not database_path().is_file():
        return False
    with closing(connect()) as db, db:
        if not configured and not has_table(db, "guardian_births"):
            return False
        db.execute("BEGIN IMMEDIATE")
        replay(db)
        db.commit()
        sweep(db, database_path())
    return True
