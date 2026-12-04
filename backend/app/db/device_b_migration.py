"""B6b-1 additive capability schema candidate, explicit isolated migration only.

No startup integration, production toggle, consent grant or provider. The
simulation gate cannot confer real dispatch authority. Paid receipt schema
promotion and its retention/deletion review are deliberately separate.
"""
import sqlite3

from app.services.device_voice_draft import VOICE_DDL

CAPABILITY_DDL = """
CREATE TABLE IF NOT EXISTS draft_device_b_gate (
    operation TEXT PRIMARY KEY CHECK(operation IN ('ask','asr','tts')),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    epoch INTEGER NOT NULL DEFAULT 0 CHECK(epoch BETWEEN 0 AND 9007199254740991)
) STRICT;
INSERT OR IGNORE INTO draft_device_b_gate(operation) VALUES ('ask'),('asr'),('tts');
CREATE TRIGGER IF NOT EXISTS draft_device_b_gate_transition
BEFORE UPDATE ON draft_device_b_gate
WHEN NEW.operation<>OLD.operation OR NEW.epoch<>OLD.epoch+1
BEGIN SELECT RAISE(ABORT,'simulation policy must advance epoch'); END;
CREATE TABLE IF NOT EXISTS draft_device_capability_state (
    generation TEXT PRIMARY KEY REFERENCES device_pairings(generation) ON DELETE CASCADE,
    revision INTEGER NOT NULL CHECK(revision BETWEEN 0 AND 9007199254740991),
    dependency_tag TEXT NOT NULL CHECK(length(dependency_tag)=64)
) STRICT;
CREATE TRIGGER IF NOT EXISTS draft_device_capability_transition
BEFORE UPDATE ON draft_device_capability_state
WHEN NEW.generation<>OLD.generation OR NEW.revision<>OLD.revision+1
BEGIN SELECT RAISE(ABORT,'capability version must advance'); END;
CREATE TABLE IF NOT EXISTS draft_device_voice_epochs (
    profile_id INTEGER PRIMARY KEY REFERENCES child_profiles(id) ON DELETE CASCADE,
    epoch INTEGER NOT NULL CHECK(epoch BETWEEN 1 AND 9007199254740991)
) STRICT;
CREATE TRIGGER IF NOT EXISTS draft_device_voice_insert
AFTER INSERT ON draft_device_voice_consents
BEGIN
    INSERT INTO draft_device_voice_epochs(profile_id,epoch) VALUES (NEW.profile_id,1)
    ON CONFLICT(profile_id) DO UPDATE SET epoch=epoch+1;
END;
CREATE TRIGGER IF NOT EXISTS draft_device_voice_update
AFTER UPDATE ON draft_device_voice_consents
BEGIN
    INSERT INTO draft_device_voice_epochs(profile_id,epoch) VALUES (OLD.profile_id,1)
    ON CONFLICT(profile_id) DO UPDATE SET epoch=epoch+1;
    INSERT INTO draft_device_voice_epochs(profile_id,epoch)
    SELECT NEW.profile_id,1 WHERE NEW.profile_id<>OLD.profile_id
    ON CONFLICT(profile_id) DO UPDATE SET epoch=epoch+1;
END;
CREATE TRIGGER IF NOT EXISTS draft_device_voice_delete
AFTER DELETE ON draft_device_voice_consents
WHEN EXISTS (SELECT 1 FROM child_profiles WHERE id=OLD.profile_id)
BEGIN
    INSERT INTO draft_device_voice_epochs(profile_id,epoch) VALUES (OLD.profile_id,1)
    ON CONFLICT(profile_id) DO UPDATE SET epoch=epoch+1;
END;
""".strip()


def migrate_device_b_capabilities(db):
    """Explicit caller, idle FK-enabled A database, one rollback-safe transaction.

    No implicit executescript commit. Existing voice permissions are not copied
    from Web Agent consent. Repeating migration never changes gate state.
    """
    if db.in_transaction or db.execute("PRAGMA foreign_keys").fetchone()[0]!=1:
        raise sqlite3.OperationalError("B migration requires idle FK-enabled connection")
    with db:
        db.execute("BEGIN IMMEDIATE")
        install_device_b_capabilities_in_transaction(db)


def install_device_b_capabilities_in_transaction(db):
    """Internal schema installer; caller owns the atomic migration transaction."""
    if not db.in_transaction or db.execute("PRAGMA foreign_keys").fetchone()[0]!=1:
        raise sqlite3.OperationalError("B schema installer requires FK-enabled transaction")
    for required in ("device_pairings","child_profiles","reading_sessions"):
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",(required,)).fetchone():
            raise sqlite3.OperationalError("A schema required")
    statement=""
    ddl=VOICE_DDL.replace("CREATE TABLE draft_device_voice_consents",
                          "CREATE TABLE IF NOT EXISTS draft_device_voice_consents",1)
    for line in (ddl+"\n"+CAPABILITY_DDL+"\n").splitlines(keepends=True):
        statement+=line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement=""
    if statement.strip():
        raise sqlite3.OperationalError("incomplete B capability schema")
    expected={"draft_device_voice_consents":{"profile_id","operation","generation","policy_generation","granted_at","expires_at"},
              "draft_device_b_gate":{"operation","enabled","epoch"},
              "draft_device_capability_state":{"generation","revision","dependency_tag"},
              "draft_device_voice_epochs":{"profile_id","epoch"}}
    for table,columns in expected.items():
        if {row[1] for row in db.execute("PRAGMA table_info("+table+")")}!=columns:
            raise sqlite3.OperationalError("incompatible B capability schema")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.IntegrityError("B capability migration foreign key violation")
