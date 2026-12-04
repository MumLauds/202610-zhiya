"""H10-A1 additive SQLite migration. No device routes or paid operations."""
import sqlite3

# Keep this exact DDL in database/schema.sql for fresh databases (see integration script).
DEVICE_DDL = """
CREATE TABLE IF NOT EXISTS device_auth_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0,1)),
    auth_epoch INTEGER NOT NULL DEFAULT 0 CHECK (auth_epoch >= 0),
    key_version TEXT CHECK (key_version IS NULL OR length(key_version) = 64),
    CHECK (enabled = 0 OR key_version IS NOT NULL)
) STRICT;
INSERT OR IGNORE INTO device_auth_state(id) VALUES (1);
CREATE TABLE IF NOT EXISTS device_pairings (
    pairing_id TEXT PRIMARY KEY NOT NULL CHECK (length(pairing_id) BETWEEN 16 AND 64),
    generation TEXT NOT NULL UNIQUE CHECK (length(generation) BETWEEN 16 AND 64),
    guardian_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    issued_by_session_id INTEGER NOT NULL REFERENCES auth_sessions(id) ON DELETE CASCADE,
    profile_id INTEGER NOT NULL REFERENCES child_profiles(id) ON DELETE CASCADE,
    session_id INTEGER NOT NULL REFERENCES reading_sessions(id) ON DELETE CASCADE,
    version_id INTEGER NOT NULL REFERENCES story_versions(id) ON DELETE CASCADE,
    device_id TEXT NOT NULL CHECK (length(device_id) BETWEEN 16 AND 64),
    commitment TEXT NOT NULL CHECK (length(commitment) = 43),
    code_digest TEXT CHECK (code_digest IS NULL OR length(code_digest) = 64),
    token_digest TEXT CHECK (token_digest IS NULL OR length(token_digest) = 64),
    status TEXT NOT NULL CHECK (status IN ('PENDING','ACTIVE','EXPIRED','REVOKED')),
    auth_epoch INTEGER NOT NULL CHECK (auth_epoch >= 0),
    created_at INTEGER NOT NULL,
    code_expires_at INTEGER NOT NULL CHECK (code_expires_at > created_at AND code_expires_at-created_at <= 120000),
    claimed_at INTEGER,
    token_expires_at INTEGER,
    terminal_at INTEGER,
    terminal_reason TEXT CHECK (terminal_reason IN ('EXPIRED','CANCELLED','UPSTREAM','DISABLED','KEY_ROTATED','RESTORED','ATTEMPTS_EXHAUSTED')),
    failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts BETWEEN 0 AND 5),
    CHECK ((claimed_at IS NULL AND token_expires_at IS NULL) OR
           (claimed_at IS NOT NULL AND token_expires_at IS NOT NULL AND claimed_at >= created_at AND
            claimed_at < code_expires_at AND token_expires_at > claimed_at AND token_expires_at-claimed_at <= 900000)),
    CHECK ((status = 'PENDING' AND code_digest IS NOT NULL AND token_digest IS NULL AND claimed_at IS NULL AND terminal_at IS NULL AND terminal_reason IS NULL)
        OR (status = 'ACTIVE' AND code_digest IS NULL AND token_digest IS NOT NULL AND claimed_at IS NOT NULL AND terminal_at IS NULL AND terminal_reason IS NULL)
        OR (status IN ('EXPIRED','REVOKED') AND code_digest IS NULL AND token_digest IS NULL AND terminal_at IS NOT NULL AND terminal_reason IS NOT NULL)),
    FOREIGN KEY (session_id,version_id) REFERENCES reading_sessions(id,version_id) ON DELETE CASCADE
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_live_session ON device_pairings(session_id) WHERE status IN ('PENDING','ACTIVE');
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_live_installation ON device_pairings(device_id) WHERE status IN ('PENDING','ACTIVE');
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_pending_code ON device_pairings(code_digest) WHERE code_digest IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_token ON device_pairings(token_digest) WHERE token_digest IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_device_pairing_auth_session ON device_pairings(issued_by_session_id);
CREATE INDEX IF NOT EXISTS idx_device_pairing_profile ON device_pairings(profile_id);
CREATE INDEX IF NOT EXISTS idx_device_pairing_version ON device_pairings(version_id);
CREATE INDEX IF NOT EXISTS idx_device_pairing_terminal ON device_pairings(terminal_at);
CREATE TABLE IF NOT EXISTS device_pairing_issue_receipts (
    guardian_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    client_request_id TEXT NOT NULL CHECK (length(client_request_id) BETWEEN 1 AND 64),
    request_digest TEXT NOT NULL CHECK (length(request_digest) = 64),
    pairing_id TEXT NOT NULL REFERENCES device_pairings(pairing_id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (guardian_id,client_request_id)
) STRICT;
CREATE TABLE IF NOT EXISTS device_event_receipts (
    pairing_id TEXT NOT NULL REFERENCES device_pairings(pairing_id) ON DELETE CASCADE,
    client_event_id TEXT NOT NULL CHECK (length(client_event_id) BETWEEN 1 AND 64),
    request_digest TEXT NOT NULL CHECK (length(request_digest) = 64),
    outcome TEXT NOT NULL CHECK (outcome IN ('SUCCEEDED','FAILED')),
    interaction_event_id INTEGER REFERENCES interaction_events(id) ON DELETE CASCADE,
    revision INTEGER CHECK (revision BETWEEN 0 AND 9007199254740991),
    response_status INTEGER NOT NULL,
    error_code TEXT CHECK (error_code IS NULL OR length(error_code) BETWEEN 1 AND 64),
    created_at INTEGER NOT NULL,
    PRIMARY KEY (pairing_id,client_event_id),
    CHECK ((outcome = 'SUCCEEDED' AND interaction_event_id IS NOT NULL AND revision IS NOT NULL AND response_status = 201 AND error_code IS NULL)
        OR (outcome = 'FAILED' AND interaction_event_id IS NULL AND revision IS NULL AND response_status IN (409,422) AND error_code IS NOT NULL))
) STRICT;
CREATE TABLE IF NOT EXISTS device_event_origins (
    interaction_event_id INTEGER PRIMARY KEY REFERENCES interaction_events(id) ON DELETE CASCADE,
    pairing_generation TEXT NOT NULL CHECK (length(pairing_generation) BETWEEN 16 AND 64),
    source TEXT NOT NULL DEFAULT 'DEVICE' CHECK (source = 'DEVICE')
) STRICT;
CREATE TRIGGER IF NOT EXISTS device_pairing_initial_state
BEFORE INSERT ON device_pairings WHEN NEW.status <> 'PENDING'
BEGIN SELECT RAISE(ABORT, 'device pairing must begin pending'); END;
CREATE TRIGGER IF NOT EXISTS device_pairing_transition
BEFORE UPDATE OF status ON device_pairings
WHEN NEW.status <> OLD.status AND NOT ((OLD.status = 'PENDING' AND NEW.status IN ('ACTIVE','EXPIRED','REVOKED')) OR
    (OLD.status = 'ACTIVE' AND NEW.status IN ('EXPIRED','REVOKED')))
BEGIN SELECT RAISE(ABORT, 'invalid device pairing transition'); END;
CREATE TRIGGER IF NOT EXISTS device_pairing_identity_immutable
BEFORE UPDATE OF pairing_id,generation,guardian_id,issued_by_session_id,profile_id,session_id,version_id,device_id,commitment,auth_epoch,created_at,code_expires_at ON device_pairings
BEGIN SELECT RAISE(ABORT, 'device pairing identity immutable'); END;
CREATE TRIGGER IF NOT EXISTS device_pairing_active_credentials_immutable
BEFORE UPDATE OF token_digest,claimed_at,token_expires_at ON device_pairings
WHEN OLD.status='ACTIVE' AND NEW.status='ACTIVE'
BEGIN SELECT RAISE(ABORT, 'active device credential immutable'); END;
CREATE TRIGGER IF NOT EXISTS device_pairing_terminal_immutable
BEFORE UPDATE ON device_pairings WHEN OLD.status IN ('EXPIRED','REVOKED')
BEGIN SELECT RAISE(ABORT, 'terminal device pairing immutable'); END;

CREATE TABLE IF NOT EXISTS device_pairing_rate_events (
    id INTEGER PRIMARY KEY,
    bucket TEXT NOT NULL CHECK (length(bucket) BETWEEN 1 AND 96),
    occurred_at INTEGER NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS idx_device_pairing_rate_bucket_time ON device_pairing_rate_events(bucket,occurred_at);
CREATE INDEX IF NOT EXISTS idx_device_pairing_rate_time ON device_pairing_rate_events(occurred_at);
CREATE TRIGGER IF NOT EXISTS device_a2_auth_session_revoked
AFTER UPDATE OF revoked_at,expires_at,account_id,token_digest ON auth_sessions
WHEN NEW.revoked_at IS NOT NULL OR NEW.expires_at < OLD.expires_at OR NEW.account_id <> OLD.account_id OR NEW.token_digest <> OLD.token_digest
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE issued_by_session_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_reading_ended
AFTER UPDATE OF status,mode,grant_id,profile_id,version_id ON reading_sessions
WHEN NEW.status <> 'IN_PROGRESS' OR NEW.mode <> 'PARENT_CHILD' OR NEW.grant_id IS NOT NULL OR NEW.profile_id <> OLD.profile_id OR NEW.version_id <> OLD.version_id
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE session_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_version_invalid
AFTER UPDATE OF status,reviewed_by_id,reviewed_at,storybook_id ON story_versions
WHEN NEW.status NOT IN ('PUBLISHED','APPROVED_PRIVATE','RETIRED') OR NEW.reviewed_by_id IS NULL OR NEW.reviewed_at IS NULL OR NEW.storybook_id <> OLD.storybook_id
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE version_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_version_source_status
AFTER UPDATE OF status ON story_versions
WHEN EXISTS (SELECT 1 FROM storybooks b WHERE b.id=NEW.storybook_id AND
    ((b.source_type='LIBRARY' AND NEW.status='APPROVED_PRIVATE') OR
     (b.source_type='ORIGINAL' AND NEW.status='PUBLISHED')))
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE version_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_guardian_role
AFTER UPDATE OF role ON accounts
WHEN NEW.role <> 'GUARDIAN'
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE guardian_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_profile_owner
AFTER UPDATE OF guardian_id ON child_profiles
WHEN NEW.guardian_id <> OLD.guardian_id
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE profile_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_book_owner
AFTER UPDATE OF owner_guardian_id,source_type ON storybooks
WHEN NEW.owner_guardian_id IS NOT OLD.owner_guardian_id OR NEW.source_type <> OLD.source_type
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE version_id IN (SELECT id FROM story_versions WHERE storybook_id=OLD.id) AND status IN ('PENDING','ACTIVE');
END;
""".strip()


def execute_device_ddl(db: sqlite3.Connection) -> None:
    # executescript commits implicitly; execute complete statements individually instead.
    statement = ''
    for line in DEVICE_DDL.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ''
    if statement.strip():
        raise sqlite3.OperationalError('incomplete device DDL')


def migrate_devices(db: sqlite3.Connection) -> None:
    if db.in_transaction or db.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
        raise sqlite3.OperationalError('device migration requires idle FK-enabled connection')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not any(row[1] == 'authenticated_at' for row in db.execute('PRAGMA table_info(auth_sessions)')):
            db.execute('ALTER TABLE auth_sessions ADD COLUMN authenticated_at INTEGER')
        execute_device_ddl(db)
        if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise sqlite3.IntegrityError('foreign key violations during device migration')
