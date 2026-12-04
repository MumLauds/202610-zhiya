"""Device-only guardian consent records; release v1 never grants consent.

No migration from Web Agent or simulated voice records. The durable epoch
survives revocation and advances on every consent mutation. A policy or
notice approval must be independently implemented and reviewed before grants.
"""
import sqlite3

from app.services.device_auth import require_transaction

OPERATIONS=("ask","asr","tts")
DDL="""
CREATE TABLE IF NOT EXISTS device_guardian_consents (
    profile_id INTEGER NOT NULL REFERENCES child_profiles(id) ON DELETE CASCADE,
    operation TEXT NOT NULL CHECK(operation IN ('ask','asr','tts')),
    generation TEXT NOT NULL CHECK(length(generation)=32),
    notice_version TEXT NOT NULL CHECK(length(notice_version) BETWEEN 1 AND 64),
    policy_generation TEXT NOT NULL CHECK(length(policy_generation) BETWEEN 1 AND 64),
    granted_at INTEGER NOT NULL CHECK(granted_at>0),
    expires_at INTEGER NOT NULL CHECK(expires_at>granted_at),
    PRIMARY KEY(profile_id,operation)
) STRICT;
CREATE TABLE IF NOT EXISTS device_guardian_consent_epochs (
    profile_id INTEGER NOT NULL REFERENCES child_profiles(id) ON DELETE CASCADE,
    operation TEXT NOT NULL CHECK(operation IN ('ask','asr','tts')),
    epoch INTEGER NOT NULL CHECK(epoch BETWEEN 1 AND 9007199254740991),
    PRIMARY KEY(profile_id,operation)
) STRICT;
CREATE TRIGGER IF NOT EXISTS device_guardian_consent_identity
BEFORE UPDATE OF profile_id,operation ON device_guardian_consents
BEGIN SELECT RAISE(ABORT,'consent identity immutable'); END;
CREATE TRIGGER IF NOT EXISTS device_guardian_consent_insert
AFTER INSERT ON device_guardian_consents
BEGIN
    INSERT INTO device_guardian_consent_epochs VALUES (NEW.profile_id,NEW.operation,1)
    ON CONFLICT(profile_id,operation) DO UPDATE SET epoch=epoch+1;
END;
CREATE TRIGGER IF NOT EXISTS device_guardian_consent_update
AFTER UPDATE ON device_guardian_consents
BEGIN
    INSERT INTO device_guardian_consent_epochs VALUES (NEW.profile_id,NEW.operation,1)
    ON CONFLICT(profile_id,operation) DO UPDATE SET epoch=epoch+1;
END;
CREATE TRIGGER IF NOT EXISTS device_guardian_consent_delete
AFTER DELETE ON device_guardian_consents
WHEN EXISTS (SELECT 1 FROM child_profiles WHERE id=OLD.profile_id)
BEGIN
    INSERT INTO device_guardian_consent_epochs VALUES (OLD.profile_id,OLD.operation,1)
    ON CONFLICT(profile_id,operation) DO UPDATE SET epoch=epoch+1;
END;
"""


def install_guardian_consents(db):
    require_transaction(db)
    statement=""
    for line in DDL.splitlines(keepends=True):
        statement+=line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement=""
    if statement.strip():
        raise sqlite3.OperationalError("incomplete guardian consent schema")
    for table,expected in (
        ("device_guardian_consents",{"profile_id","operation","generation","notice_version",
                                      "policy_generation","granted_at","expires_at"}),
        ("device_guardian_consent_epochs",{"profile_id","operation","epoch"}),
    ):
        if {r[1] for r in db.execute("PRAGMA table_info("+table+")")}!=expected:
            raise sqlite3.OperationalError("incompatible guardian consent schema")


def status(db,profile_id,now_ms):
    require_transaction(db)
    rows={row[0]:row for row in db.execute(
        "SELECT operation,granted_at,expires_at FROM device_guardian_consents WHERE profile_id=?",
        (profile_id,))}
    # No approved notice/policy in this release. Never represent a legacy,
    # imported or synthetic grant as ACTIVE. Do not expose hidden generations.
    result={}
    for operation in OPERATIONS:
        row=rows.get(operation)
        state="NOT_GRANTED" if row is None else (
            "EXPIRED" if 0<row[2]<=now_ms else "REVIEW_REQUIRED")
        result[operation]={"status":state,"deploymentEligible":False,
                           "grantAvailable":False}
    return {"capabilities":result}


def revoke(db,profile_id,operation):
    require_transaction(db)
    if operation not in OPERATIONS:
        raise ValueError("unknown device consent operation")
    db.execute("DELETE FROM device_guardian_consents WHERE profile_id=? AND operation=?",
               (profile_id,operation))
