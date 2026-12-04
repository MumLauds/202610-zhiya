"""Explicit offline migration foundation for H10-B.

Never invoked by ordinary startup, restore replay, HTTP or a provider.
This version is sealed: even a migrated database cannot authorize egress.
The shared Agent ledger must already have its reviewed schema.
"""
import sqlite3

from app.db.device_b_migration import install_device_b_capabilities_in_transaction
from app.db.device_b_receipt_migration import install_device_b_receipts_in_transaction
from app.db.device_guardian_consent import install_guardian_consents
from app.db.device_voice_accounting import install_voice_costs

RELEASE_SCHEMA_VERSION=1
SEAL_DDL="""
CREATE TABLE IF NOT EXISTS device_b_release_state (
    id INTEGER PRIMARY KEY CHECK(id=1),
    schema_version INTEGER NOT NULL CHECK(schema_version=1),
    outbound_enabled INTEGER NOT NULL DEFAULT 0 CHECK(outbound_enabled=0)
) STRICT
"""
REQUIRED_LEDGER={
    "yaya_agent_input_consents":{"profile_id","expires_at","granted_at","notice_version","consent_generation"},
    "yaya_agent_sessions":{"session_id","agent_version"},
    "yaya_agent_calls":{"call_id","day","guardian_tag","session_tag","ceiling_micros","lease_until","settled_micros","priced"},
    "yaya_agent_event_consents":{"event_id","consent_generation"},
    "yaya_agent_budget_warnings":{"day"},
}


def _validate_ledger(db):
    for table,columns in REQUIRED_LEDGER.items():
        actual={r[1] for r in db.execute("PRAGMA table_info("+table+")")}
        if not columns<=actual:
            raise sqlite3.OperationalError("reviewed Agent ledger migration required")


def install_sealed_device_b(db):
    """Offline, explicit, atomic additive migration; no grants or enablement.

    Do not run on a live database or promote synthetic receipts/permissions.
    The operator must stop workers and independently verify backups/restore.
    A and Agent migrations remain owned by their existing deployment path.
    """
    if db.in_transaction or db.execute("PRAGMA foreign_keys").fetchone()[0]!=1:
        raise sqlite3.OperationalError("offline migration requires idle FK-enabled connection")
    with db:
        db.execute("BEGIN IMMEDIATE")
        state=db.execute("SELECT enabled FROM device_auth_state WHERE id=1").fetchone()
        if state is None or state[0]!=0:
            raise sqlite3.OperationalError("A gate must be closed for offline migration")
        if db.execute("SELECT 1 FROM device_pairings WHERE status IN ('PENDING','ACTIVE')").fetchone():
            raise sqlite3.OperationalError("live device pairing prevents offline migration")
        _validate_ledger(db)
        # Existing draft data must never be silently imported as real authority.
        for table in ("draft_device_voice_consents","draft_device_paid_receipts",
                      "draft_device_deleted_usage","draft_device_capability_state",
                      "draft_device_voice_epochs","device_guardian_consents",
                      "device_guardian_consent_epochs","device_voice_costs"):
            if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",(table,)).fetchone():
                if db.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone():
                    raise sqlite3.OperationalError("nonempty simulation schema; explicit review required")
        install_device_b_capabilities_in_transaction(db)
        install_device_b_receipts_in_transaction(db)
        install_guardian_consents(db)
        install_voice_costs(db)
        gates=db.execute("SELECT operation,enabled,epoch FROM draft_device_b_gate ORDER BY operation").fetchall()
        if [tuple(row) for row in gates]!=[("ask",0,0),("asr",0,0),("tts",0,0)]:
            raise sqlite3.OperationalError("simulation policy history cannot become deployment authority")
        db.execute(SEAL_DDL)
        db.execute("INSERT OR IGNORE INTO device_b_release_state(id,schema_version,outbound_enabled) VALUES (1,?,0)",
                   (RELEASE_SCHEMA_VERSION,))
        if tuple(db.execute("SELECT schema_version,outbound_enabled FROM device_b_release_state WHERE id=1").fetchone())!=(RELEASE_SCHEMA_VERSION,0):
            raise sqlite3.OperationalError("unexpected B release schema state")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("release schema foreign key violation")
