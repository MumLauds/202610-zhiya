"""B6b-2 durable execution/version binding for the test-only HTTP harness."""
from app.services.device_auth import DeviceAuthError, require_transaction

EXECUTION_CAPABILITY_DDL = """
CREATE TABLE IF NOT EXISTS draft_device_execution_capabilities (
    execution_id TEXT PRIMARY KEY REFERENCES draft_device_paid_receipts(execution_id) ON DELETE CASCADE,
    capability_revision INTEGER NOT NULL CHECK(capability_revision BETWEEN 0 AND 9007199254740991)
) STRICT;
CREATE TRIGGER IF NOT EXISTS draft_device_execution_capability_immutable
BEFORE UPDATE ON draft_device_execution_capabilities
BEGIN SELECT RAISE(ABORT,'execution capability is immutable'); END;
"""


def bind_execution(db,execution_id,snapshot):
    require_transaction(db)
    db.execute("INSERT INTO draft_device_execution_capabilities VALUES (?,?)",
               (execution_id,snapshot["capabilityRevision"]))


def check_execution(db,execution_id,snapshot):
    require_transaction(db)
    row=db.execute("SELECT capability_revision FROM draft_device_execution_capabilities WHERE execution_id=?",
                   (execution_id,)).fetchone()
    if row is None or row[0]!=snapshot["capabilityRevision"]:
        raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")


def check_original_key(db,generation,operation,key,snapshot):
    row=db.execute("""SELECT execution_id FROM draft_device_paid_receipts
        WHERE generation=? AND operation=? AND client_key=?""",
        (generation,operation,key)).fetchone()
    if not row:
        raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
    check_execution(db,row[0],snapshot)
