"""B3a simulated ASK execution against the shared real ledger algorithm.

No gateway import, network callback, production route or provider key lookup.
Only explicit test fixtures install the draft tables. No actual event writes
yet: the next stage must isolate device ASK history/reports and atomic results.
"""
import hashlib
import json
from dataclasses import dataclass, field

from app.db import yaya_agent as ledger
from app.services import device_paid_draft as paid
from app.services.device_ask_draft import inspect_ask, recheck_ask
from app.services.device_auth import DeviceAuthError
from app.services.yaya_agent_config import MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS

LINK_DDL = """
CREATE TABLE draft_ask_ledger_links (
    execution_id TEXT PRIMARY KEY REFERENCES draft_device_paid_receipts(execution_id) ON DELETE CASCADE,
    call_id TEXT NOT NULL UNIQUE
) STRICT;
"""


@dataclass(frozen=True)
class SimulatedDispatch:
    execution_id: str = field(repr=False)
    call_id: str = field(repr=False)
    candidate: object = field(repr=False)


def binding(candidate):
    permit = hashlib.sha256(json.dumps([candidate.consent_generation, candidate.policy_generation],
                                       separators=(",",":")).encode()).hexdigest()
    source = hashlib.sha256(candidate.question.encode()).hexdigest()
    return paid.Binding(candidate.generation,candidate.guardian_id,candidate.session_id,
                        candidate.version_id,candidate.arrival_id,candidate.page_no,candidate.revision,
                        permit,source)


def admit_simulation(db, config, settings, **kwargs):
    """One write transaction: recheck, device quota, shared ledger, link, DISPATCHED.

    The returned object is only a simulation marker, never a provider permit.
    Roll back ALL admission mutations on denial even if caller catches the error.
    """
    if not db.in_transaction:
        raise RuntimeError("simulation requires caller BEGIN IMMEDIATE")
    candidate = inspect_ask(db,config,settings,**kwargs)
    key = kwargs["body"]["clientEventId"]
    now = kwargs["now_ms"]
    digest = paid.question_request(kwargs["body"])
    db.execute("SAVEPOINT draft_ask_admit")
    try:
        row, created = paid.reserve(db,binding(candidate),"ask",key,digest,now)
        if not created:
            # The original worker alone may advance. This path is read-only.
            if row["state"]=="UNKNOWN":
                raise DeviceAuthError(504,"REQUEST_OUTCOME_UNKNOWN")
            raise DeviceAuthError(409,"PAID_RESULT_UNAVAILABLE" if row["state"]=="SUCCEEDED"
                                  else "REQUEST_IN_PROGRESS" if row["state"] in ("RESERVED","DISPATCHED")
                                  else "SESSION_CONFLICT")
        execution = row["execution_id"]
        call_id = "device-draft-"+execution
        ceiling = settings.cost_micros(MAX_INPUT_TOKENS,MAX_OUTPUT_TOKENS)
        reason, _warning = ledger.reserve_in_transaction(
            db,settings,call_id,candidate.guardian_id,candidate.session_id,ceiling,
            candidate.profile_id,candidate.consent_generation,now_ms=now)
        if reason:
            if reason == "PROFILE_CONSENT_REQUIRED":
                raise DeviceAuthError(403,"FORBIDDEN")
            if reason in ("BUDGET_LIMIT","GUARDIAN_CALL_LIMIT","SESSION_CALL_LIMIT"):
                raise DeviceAuthError(429,"PAID_BUDGET_EXHAUSTED")
            if reason == "AGENT_BUSY":
                raise DeviceAuthError(429,"RATE_LIMITED")
            raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
        db.execute("INSERT INTO draft_ask_ledger_links(execution_id,call_id) VALUES (?,?)",
                   (execution,call_id))
        if not paid.simulate_dispatch(db,execution,now):
            raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
    except BaseException:
        db.execute("ROLLBACK TO draft_ask_admit")
        db.execute("RELEASE draft_ask_admit")
        raise
    db.execute("RELEASE draft_ask_admit")
    return SimulatedDispatch(execution,call_id,candidate)


def finish_simulated_ask(db, marker, config, settings, *, outcome, actual_micros=None, **kwargs):
    """Settle one synthetic call and receipt. No network and no business result text.

    Revocation discards success but does not refund already simulated usage.
    UNKNOWN retains ceiling; an expired/missing worker may not overwrite it.
    """
    if not db.in_transaction:
        raise RuntimeError("simulation requires caller BEGIN IMMEDIATE")
    if outcome not in ("SUCCEEDED","FAILED","UNKNOWN"):
        raise ValueError("invalid simulated outcome")
    if actual_micros is not None and (type(actual_micros) is not int or actual_micros < 0):
        raise ValueError("invalid usage")
    row = db.execute("""SELECT r.state,l.call_id,c.ceiling_micros,c.lease_until
        FROM draft_device_paid_receipts r JOIN draft_ask_ledger_links l USING(execution_id)
        JOIN yaya_agent_calls c ON c.call_id=l.call_id
        WHERE r.execution_id=? AND l.call_id=?""",(marker.execution_id,marker.call_id)).fetchone()
    if row is None or row["state"]!="DISPATCHED" or row["lease_until"]<=0:
        return False
    if kwargs["now_ms"] >= row["lease_until"]:
        outcome = "UNKNOWN"
    if outcome=="SUCCEEDED":
        try:
            recheck_ask(db,marker.candidate,config,settings,**kwargs)
        except DeviceAuthError:
            outcome="FAILED"
    if outcome=="UNKNOWN":
        actual_micros=None
    # Treat over-ceiling usage conservatively: retain actual known bill; do not
    # silently cap the amount. The real provider adapter is not implemented.
    db.execute("SAVEPOINT draft_ask_finish")
    try:
        if db.execute("""UPDATE yaya_agent_calls SET lease_until=0,settled_micros=?
            WHERE call_id=? AND lease_until>0""",(actual_micros,marker.call_id)).rowcount!=1:
            raise RuntimeError("ledger settlement lost")
        if not paid.finish_simulation(db,marker.execution_id,outcome):
            raise RuntimeError("receipt settlement lost")
    except BaseException:
        db.execute("ROLLBACK TO draft_ask_finish")
        db.execute("RELEASE draft_ask_finish")
        raise
    db.execute("RELEASE draft_ask_finish")
    return True
