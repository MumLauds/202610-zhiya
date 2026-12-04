"""R4 voice cost lifecycle candidate; amounts are synthetic integer micros.

Only an explicitly prepared disposable simulation may exercise this ledger.
The migration in the sealed release installs empty tables; no real prices,
keys, provider send authority, deployment flags or provider calls.
Global day accounting survives receipt/session/account erasure, with personal
references removed by FK. UNKNOWN retains its ceiling until a separately
approved human reconciliation workflow (not implemented).
"""
import sqlite3
import secrets
from dataclasses import dataclass

from app.services.device_auth import DeviceAuthError,require_transaction
from app.services import device_paid_draft as paid

MAX_MICROS=10**12
DAY_MS=86_400_000
LEASE_MS=10_000

DDL="""
CREATE TABLE IF NOT EXISTS device_voice_costs (
    call_id TEXT PRIMARY KEY CHECK(length(call_id)=38),
    execution_id TEXT UNIQUE REFERENCES draft_device_paid_receipts(execution_id) ON DELETE SET NULL,
    guardian_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    session_id INTEGER REFERENCES reading_sessions(id) ON DELETE SET NULL,
    operation TEXT NOT NULL CHECK(operation IN ('asr','tts')),
    day INTEGER NOT NULL CHECK(day>=0),
    created_at INTEGER NOT NULL CHECK(created_at>=0),
    lease_until INTEGER NOT NULL CHECK(lease_until>created_at),
    ceiling_micros INTEGER NOT NULL CHECK(ceiling_micros BETWEEN 1 AND 1000000000000),
    actual_micros INTEGER CHECK(actual_micros BETWEEN 0 AND 1000000000000),
    state TEXT NOT NULL CHECK(state IN ('RESERVED','DISPATCHED','SUCCEEDED','FAILED','UNKNOWN')),
    CHECK((state IN ('RESERVED','DISPATCHED','UNKNOWN') AND actual_micros IS NULL)
       OR (state IN ('SUCCEEDED','FAILED') AND actual_micros IS NOT NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS idx_device_voice_cost_day ON device_voice_costs(day,guardian_id);
CREATE TRIGGER IF NOT EXISTS device_voice_cost_transition
BEFORE UPDATE OF state,actual_micros ON device_voice_costs
WHEN NOT ((OLD.state='RESERVED' AND NEW.state IN ('DISPATCHED','FAILED'))
 OR (OLD.state='DISPATCHED' AND NEW.state IN ('SUCCEEDED','FAILED','UNKNOWN')))
BEGIN SELECT RAISE(ABORT,'invalid voice cost transition'); END;
CREATE TRIGGER IF NOT EXISTS device_voice_cost_identity
BEFORE UPDATE OF call_id,operation,day,created_at,lease_until,ceiling_micros ON device_voice_costs
BEGIN SELECT RAISE(ABORT,'voice cost identity immutable'); END;
"""


def install_voice_costs(db):
    require_transaction(db)
    statement=""
    for line in DDL.splitlines(keepends=True):
        statement+=line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement=""
    if statement.strip():
        raise sqlite3.OperationalError("incomplete voice cost schema")
    expected={"call_id","execution_id","guardian_id","session_id","operation","day","created_at",
              "lease_until","ceiling_micros","actual_micros","state"}
    if {r[1] for r in db.execute("PRAGMA table_info(device_voice_costs)")}!=expected:
        raise sqlite3.OperationalError("incompatible voice cost schema")


def _micros(value,minimum=0):
    return type(value) is int and minimum<=value<=MAX_MICROS


@dataclass(frozen=True)
class SimulationLimits:
    global_day_micros: int = 0
    guardian_day_micros: int = 0

    @property
    def usable(self):
        return (_micros(self.global_day_micros,1) and _micros(self.guardian_day_micros,1)
                and self.guardian_day_micros<=self.global_day_micros)


def _clock(now_ms):
    if type(now_ms) is not int or not 0<=now_ms<=paid.MAX_ID-LEASE_MS:
        raise ValueError("invalid simulation clock")


def reserve_simulated_voice_cost(db,execution_id,ceiling_micros,now_ms,limits=SimulationLimits()):
    """Same write transaction as the existing new device receipt reservation.
    Return a server-generated stable supplier call ID, never a device key.
    No idempotent reacquisition: existing execution cannot reserve twice.
    """
    require_transaction(db)
    _clock(now_ms)
    if not limits.usable or not _micros(ceiling_micros,1):
        raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
    receipt=db.execute("""SELECT guardian_id,session_id,operation,state,created_at
       FROM draft_device_paid_receipts WHERE execution_id=?""",(execution_id,)).fetchone()
    if not receipt or receipt[2] not in ("asr","tts") or receipt[3]!="RESERVED" or receipt[4]!=now_ms:
        raise DeviceAuthError(409,"SESSION_CONFLICT")
    if db.execute("SELECT 1 FROM device_voice_costs WHERE execution_id=?",(execution_id,)).fetchone():
        raise DeviceAuthError(409,"REQUEST_IN_PROGRESS")
    day=now_ms//DAY_MS
    total,family=db.execute("""SELECT COALESCE(sum(COALESCE(actual_micros,ceiling_micros)),0),
       COALESCE(sum(CASE WHEN guardian_id=? THEN COALESCE(actual_micros,ceiling_micros) ELSE 0 END),0)
       FROM device_voice_costs WHERE day=?""",(receipt[0],day)).fetchone()
    if total+ceiling_micros>limits.global_day_micros or family+ceiling_micros>limits.guardian_day_micros:
        raise DeviceAuthError(429,"PAID_BUDGET_EXHAUSTED")
    call_id="voice-"+secrets.token_hex(16)
    db.execute("""INSERT INTO device_voice_costs(call_id,execution_id,guardian_id,session_id,operation,
       day,created_at,lease_until,ceiling_micros,state) VALUES (?,?,?,?,?,?,?,?,?,'RESERVED')""",
       (call_id,execution_id,receipt[0],receipt[1],receipt[2],day,now_ms,now_ms+LEASE_MS,ceiling_micros))
    return call_id


def _atomic(db,action):
    db.execute("SAVEPOINT device_voice_cost")
    try:
        result=action()
    except BaseException:
        db.execute("ROLLBACK TO device_voice_cost")
        db.execute("RELEASE device_voice_cost")
        raise
    db.execute("RELEASE device_voice_cost")
    return result


def simulate_voice_dispatch(db,call_id,now_ms):
    """Atomic dual DISPATCHED transition, expressly not real send authority."""
    require_transaction(db)
    _clock(now_ms)
    def action():
        row=db.execute("SELECT execution_id,state,created_at,lease_until FROM device_voice_costs WHERE call_id=?",
                       (call_id,)).fetchone()
        if (not row or row[1]!="RESERVED" or not row[2]<=now_ms<row[3]
                or row[2]//DAY_MS!=now_ms//DAY_MS):
            return False
        if not paid.simulate_dispatch(db,row[0],now_ms):
            raise DeviceAuthError(409,"SESSION_CONFLICT")
        db.execute("UPDATE device_voice_costs SET state='DISPATCHED' WHERE call_id=?",(call_id,))
        return True
    return _atomic(db,action)


def settle_simulated_voice_cost(db,call_id,now_ms,outcome,actual_micros=None):
    """Settle only DISPATCHED; actual over ceiling stays charged. Uncertainty
    never refunds a ceiling, late completion never overwrites UNKNOWN.
    Caller still checks live authorization before publishing any result.
    """
    require_transaction(db)
    _clock(now_ms)
    if outcome not in ("SUCCEEDED","FAILED","UNKNOWN"):
        raise ValueError("invalid voice outcome")
    if ((outcome=="UNKNOWN" and actual_micros is not None)
            or (outcome!="UNKNOWN" and not _micros(actual_micros))):
        raise ValueError("invalid voice usage")
    def action():
        row=db.execute("SELECT execution_id,state,created_at,lease_until FROM device_voice_costs WHERE call_id=?",
                       (call_id,)).fetchone()
        if not row or row[1]!="DISPATCHED" or now_ms<row[2]:
            return False
        state,amount=outcome,actual_micros
        if now_ms>=row[3] or row[0] is None:
            state,amount="UNKNOWN",None
        if row[0] is not None and not paid.finish_simulation(db,row[0],state):
            # Another recovery may already have marked the receipt UNKNOWN.
            receipt=db.execute("SELECT state FROM draft_device_paid_receipts WHERE execution_id=?",(row[0],)).fetchone()
            if not receipt or receipt[0]!="UNKNOWN":
                raise DeviceAuthError(409,"SESSION_CONFLICT")
            state,amount="UNKNOWN",None
        db.execute("UPDATE device_voice_costs SET state=?,actual_micros=? WHERE call_id=?",
                   (state,amount,call_id))
        return state==outcome
    return _atomic(db,action)


def recover_simulated_voice_costs(db,now_ms):
    """No external retry. Recover old leases and deleted source rows.
    Unsent reservations refund; uncertain dispatched work retains estimate.
    """
    require_transaction(db)
    _clock(now_ms)
    def action():
        rows=db.execute("""SELECT call_id,execution_id,state FROM device_voice_costs
           WHERE state IN ('RESERVED','DISPATCHED') AND (lease_until<=? OR execution_id IS NULL)""",
           (now_ms,)).fetchall()
        for call,execution,state in rows:
            final,amount=("FAILED",0) if state=="RESERVED" else ("UNKNOWN",None)
            if execution:
                receipt=db.execute("SELECT state,dispatched_at FROM draft_device_paid_receipts WHERE execution_id=?",(execution,)).fetchone()
                if receipt and receipt[0] in ("RESERVED","DISPATCHED"):
                    # Never refund when another worker has acquired dispatch.
                    if state=="DISPATCHED" or receipt[0]=="DISPATCHED" or receipt[1] is not None:
                        final,amount="UNKNOWN",None
                    if state=="RESERVED" and final=="UNKNOWN":
                        db.execute("UPDATE device_voice_costs SET state='DISPATCHED' WHERE call_id=?",(call,))
                    if final=="UNKNOWN":
                        # Inconsistent legacy simulation state must not refund or
                        # re-dispatch. Preserve a conservative assumed boundary.
                        db.execute("UPDATE draft_device_paid_receipts SET state=?,dispatched_at=COALESCE(dispatched_at,created_at) WHERE execution_id=?",
                                   (final,execution))
                    else:
                        db.execute("UPDATE draft_device_paid_receipts SET state=? WHERE execution_id=?",(final,execution))
                elif receipt and (receipt[0]!="FAILED" or receipt[1] is not None):
                    final,amount="UNKNOWN",None
                    if state=="RESERVED":
                        db.execute("UPDATE device_voice_costs SET state='DISPATCHED' WHERE call_id=?",(call,))
            db.execute("UPDATE device_voice_costs SET state=?,actual_micros=? WHERE call_id=?",(final,amount,call))
        return len(rows)
    return _atomic(db,action)


# Fixed fictitious amounts solely for opt-in B6 simulation accounting.
SIMULATION_CEILINGS={"asr":10,"tts":15}


def begin_costed_simulation(db,execution_id,operation,now_ms,limits):
    if limits is None:
        if not paid.simulate_dispatch(db,execution_id,now_ms):
            raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
        return None
    call_id=reserve_simulated_voice_cost(db,execution_id,SIMULATION_CEILINGS[operation],now_ms,limits)
    if not simulate_voice_dispatch(db,call_id,now_ms):
        raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
    return call_id


def finish_costed_simulation(db,execution_id,operation,call_id,now_ms,outcome):
    require_transaction(db)
    if call_id is None:
        # Compatibility for older isolated fixtures without the optional table.
        if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='device_voice_costs'").fetchone():
            if db.execute("SELECT 1 FROM device_voice_costs WHERE execution_id=?",(execution_id,)).fetchone():
                raise DeviceAuthError(409,"SESSION_CONFLICT")
        return paid.finish_simulation(db,execution_id,outcome)
    link=db.execute("SELECT execution_id,operation FROM device_voice_costs WHERE call_id=?",(call_id,)).fetchone()
    if link is None or tuple(link)!=(execution_id,operation):
        raise DeviceAuthError(409,"SESSION_CONFLICT")
    return settle_simulated_voice_cost(db,call_id,now_ms,outcome,
        None if outcome=="UNKNOWN" else SIMULATION_CEILINGS[operation])
