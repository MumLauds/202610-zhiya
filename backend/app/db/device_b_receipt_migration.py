"""Final isolated B receipt schema candidate; never called by production startup.

Install only into a disposable A database. Receipt lifetime is independent of
terminal pairing retention, so re-pairing cannot reset session budgets.
Legacy draft receipt layouts are refused, not silently promoted.
"""
import sqlite3

from app.services.device_paid_draft import DDL
from app.services.device_ask_execution_draft import LINK_DDL
from app.services.device_ask_result_draft import RESULT_DDL
from app.services.device_execution_capability_draft import EXECUTION_CAPABILITY_DDL

RECEIPT_DDL=DDL.replace(
    "    guardian_id INTEGER NOT NULL,\n    session_id INTEGER NOT NULL,\n    version_id INTEGER NOT NULL,\n    arrival_id INTEGER NOT NULL,",
    """    guardian_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    session_id INTEGER NOT NULL REFERENCES reading_sessions(id) ON DELETE CASCADE,
    version_id INTEGER NOT NULL REFERENCES story_versions(id) ON DELETE CASCADE,
    arrival_id INTEGER NOT NULL REFERENCES interaction_events(id) ON DELETE CASCADE,"""
).replace(
    "    UNIQUE(generation, operation, client_key),",
    """    FOREIGN KEY(session_id,version_id) REFERENCES reading_sessions(id,version_id) ON DELETE CASCADE,
    FOREIGN KEY(version_id,page_no) REFERENCES story_pages(version_id,page_no) ON DELETE CASCADE,
    UNIQUE(generation, operation, client_key),"""
)
PRIVACY_DDL="""
-- Only minimal family rate history survives ordinary session deletion.
-- No request key, receipt ID, source, version, text, audio or session ID.
CREATE TABLE IF NOT EXISTS draft_device_deleted_usage (
    id INTEGER PRIMARY KEY,
    guardian_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    dispatched_at INTEGER
) STRICT;
CREATE INDEX IF NOT EXISTS draft_deleted_usage_family ON draft_device_deleted_usage(guardian_id,created_at,dispatched_at);
CREATE TRIGGER IF NOT EXISTS draft_paid_privacy_delete
BEFORE DELETE ON draft_device_paid_receipts
BEGIN
    INSERT INTO draft_device_deleted_usage(guardian_id,created_at,dispatched_at)
        SELECT OLD.guardian_id,OLD.created_at,OLD.dispatched_at
        WHERE EXISTS (SELECT 1 FROM accounts WHERE id=OLD.guardian_id);
    -- Keep the family budget tag until actual account erasure. Removing a
    -- session is not account erasure; discard only its session lookup tag.
    UPDATE yaya_agent_calls SET session_tag=lower(hex(randomblob(32)))
    WHERE OLD.operation='ask' AND call_id IN
        (SELECT call_id FROM draft_ask_ledger_links WHERE execution_id=OLD.execution_id);
END;
"""
TABLES=("draft_device_paid_receipts","draft_ask_ledger_links","draft_ask_results",
        "draft_device_execution_capabilities")


def migrate_device_b_receipts(db):
    if db.in_transaction or db.execute("PRAGMA foreign_keys").fetchone()[0]!=1:
        raise sqlite3.OperationalError("B receipt migration requires idle FK-enabled connection")
    with db:
        db.execute("BEGIN IMMEDIATE")
        install_device_b_receipts_in_transaction(db)


def install_device_b_receipts_in_transaction(db):
    """Internal schema installer; caller owns the atomic migration transaction."""
    if not db.in_transaction or db.execute("PRAGMA foreign_keys").fetchone()[0]!=1:
        raise sqlite3.OperationalError("B schema installer requires FK-enabled transaction")
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='yaya_agent_calls' AND type='table'").fetchone():
        raise sqlite3.OperationalError("Agent ledger schema required")
    # Replace the earlier isolated trigger atomically on repeated migration.
    db.execute('DROP TRIGGER IF EXISTS draft_paid_privacy_delete')
    ddl=RECEIPT_DDL+LINK_DDL+RESULT_DDL+EXECUTION_CAPABILITY_DDL+PRIVACY_DDL
    if "REFERENCES accounts(id)" not in RECEIPT_DDL or "FOREIGN KEY(session_id,version_id)" not in RECEIPT_DDL:
        raise sqlite3.OperationalError("receipt DDL anchors changed")
    ddl=ddl.replace("CREATE TABLE draft_","CREATE TABLE IF NOT EXISTS draft_")
    ddl=ddl.replace("CREATE UNIQUE INDEX draft_","CREATE UNIQUE INDEX IF NOT EXISTS draft_")
    ddl=ddl.replace("CREATE INDEX draft_","CREATE INDEX IF NOT EXISTS draft_")
    statement=""
    for line in ddl.splitlines(keepends=True):
        statement+=line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement=""
    if statement.strip():
        raise sqlite3.OperationalError("incomplete receipt DDL")
    parents={r[2] for r in db.execute("PRAGMA foreign_key_list(draft_device_paid_receipts)")}
    if parents!={"accounts","reading_sessions","story_versions","story_pages","interaction_events"}:
        raise sqlite3.OperationalError("legacy draft receipt layout; refuse promotion")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.IntegrityError("receipt migration foreign key violation")
