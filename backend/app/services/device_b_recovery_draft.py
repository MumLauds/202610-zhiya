"""Isolated crash recovery, never resends or contacts a supplier."""
from app.services.device_auth import require_transaction

VOICE_DEADLINE_MS=10_000
RESERVATION_DEADLINE_MS=10_000


def recover_abandoned(db,now_ms):
    """Caller holds BEGIN IMMEDIATE. Preserve unknown cost and source blocks.

    ASK lease is the shared ledger deadline; a missing ledger is also unknown.
    A RESERVED row has not acquired send authority. Voice simulation uses its
    fixed deadline. Do not reclaim active work or delete UNKNOWN receipts.
    """
    require_transaction(db)
    if type(now_ms) is not int or now_ms<0:
        raise ValueError("invalid clock")
    db.execute("SAVEPOINT draft_b_recover")
    try:
        # Settle the opt-in monetary simulation before the generic receipt recovery.
        if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='device_voice_costs'").fetchone():
            from app.db.device_voice_accounting import recover_simulated_voice_costs
            recover_simulated_voice_costs(db,now_ms)
        reserved=db.execute("""UPDATE draft_device_paid_receipts SET state='FAILED'
            WHERE state='RESERVED' AND created_at<=?""",(now_ms-RESERVATION_DEADLINE_MS,)).rowcount
        # No normal ASK reservation is committed without its dispatch/link;
        # if an interrupted legacy RESERVED has a ledger link, conservatively
        # release its lease but retain the estimate rather than refunding it.
        db.execute("""UPDATE yaya_agent_calls SET lease_until=0 WHERE lease_until>0 AND call_id IN (
            SELECT l.call_id FROM draft_ask_ledger_links l JOIN draft_device_paid_receipts r USING(execution_id)
            WHERE r.state='FAILED' AND r.dispatched_at IS NULL)""")
        unknown=db.execute("""UPDATE draft_device_paid_receipts SET state='UNKNOWN'
            WHERE state='DISPATCHED' AND (
                (operation IN ('asr','tts') AND dispatched_at<=?) OR
                (operation='ask' AND NOT EXISTS(
                    SELECT 1 FROM draft_ask_ledger_links l JOIN yaya_agent_calls c USING(call_id)
                    WHERE l.execution_id=draft_device_paid_receipts.execution_id AND c.lease_until>?))
            )""",(now_ms-VOICE_DEADLINE_MS,now_ms)).rowcount
        db.execute("""UPDATE yaya_agent_calls SET lease_until=0 WHERE lease_until>0 AND call_id IN (
            SELECT l.call_id FROM draft_ask_ledger_links l JOIN draft_device_paid_receipts r USING(execution_id)
            WHERE r.state='UNKNOWN')""")
        if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='draft_device_deleted_usage'").fetchone():
            db.execute("""DELETE FROM draft_device_deleted_usage WHERE created_at<=?
                AND (dispatched_at IS NULL OR dispatched_at<=?)""",(now_ms-60_000,now_ms-3_600_000))
    except BaseException:
        db.execute("ROLLBACK TO draft_b_recover")
        db.execute("RELEASE draft_b_recover")
        raise
    db.execute("RELEASE draft_b_recover")
    return {"failedBeforeDispatch":reserved,"unknown":unknown}
