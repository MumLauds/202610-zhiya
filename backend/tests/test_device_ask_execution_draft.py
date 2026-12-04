"""B3a uses synthetic usage only, with actual SQLite shared ledger rules."""
from contextlib import closing
from dataclasses import replace

import pytest

from app.db import yaya_agent as ledger
from app.db.connection import connect
from app.services import device_paid_draft as paid
from app.services.device_ask_execution_draft import LINK_DDL, admit_simulation, finish_simulated_ask
from app.services.device_auth import DeviceAuthError
from test_device_a2_a3_integration import CONFIG, database, client
from test_device_ask_draft import authorized, args, SETTINGS


@pytest.fixture
def execution_db(authorized):
    with closing(connect()) as db:
        db.executescript(paid.DDL+LINK_DDL)
    return authorized


def start(authorized, settings=SETTINGS, **changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return admit_simulation(db,CONFIG,settings,**args(authorized,**changes))


def finish(authorized, marker, outcome="SUCCEEDED", **changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return finish_simulated_ask(db,marker,CONFIG,SETTINGS,outcome=outcome,
                                    actual_micros=3,**args(authorized,**changes))


def counts():
    with closing(connect()) as db:
        return tuple(db.execute("SELECT COUNT(*) FROM "+name).fetchone()[0]
                     for name in ("draft_device_paid_receipts","draft_ask_ledger_links","yaya_agent_calls"))


def states(marker):
    with closing(connect()) as db:
        return tuple(db.execute("""SELECT r.state,c.settled_micros,c.lease_until
             FROM draft_device_paid_receipts r JOIN draft_ask_ledger_links l USING(execution_id)
             JOIN yaya_agent_calls c ON c.call_id=l.call_id WHERE r.execution_id=?""",
             (marker.execution_id,)).fetchone())


def test_atomic_dispatch_and_no_repeat(execution_db):
    marker=start(execution_db)
    assert counts()==(1,1,1)
    assert states(marker)[0]=="DISPATCHED"
    with pytest.raises(DeviceAuthError) as exc:
        start(execution_db)
    assert exc.value.code=="REQUEST_IN_PROGRESS"
    assert finish(execution_db,marker)
    assert states(marker)==("SUCCEEDED",3,0)
    assert not finish(execution_db,marker)
    with pytest.raises(DeviceAuthError) as exc:
        start(execution_db)
    assert exc.value.code=="PAID_RESULT_UNAVAILABLE"
    assert counts()==(1,1,1)


def test_shared_budget_denial_rolls_back_even_if_caught(execution_db):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        with pytest.raises(DeviceAuthError) as exc:
            admit_simulation(db,CONFIG,replace(SETTINGS,daily_micros=1),**args(execution_db))
        assert exc.value.code=="PAID_BUDGET_EXHAUSTED"
    assert counts()==(0,0,0)


def test_shared_web_reservation_blocks_device(execution_db):
    _,now=execution_db
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        generation=ledger.input_consent(db,1)["consent_generation"]
        reason,_=ledger.reserve_in_transaction(db,SETTINGS,"web-synthetic",1,1,100,1,generation,now_ms=now)
        assert reason is None
    with pytest.raises(DeviceAuthError) as exc:
        start(execution_db)
    assert exc.value.code=="RATE_LIMITED"
    assert counts()==(0,0,1)


def test_worker_rollback(execution_db):
    with pytest.raises(RuntimeError):
        with closing(connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            admit_simulation(db,CONFIG,SETTINGS,**args(execution_db))
            raise RuntimeError("simulated commit failure")
    assert counts()==(0,0,0)


def test_revoke_before_result_still_settles(execution_db):
    marker=start(execution_db)
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        ledger.revoke_input_consent(1,1,connection=db)
    assert finish(execution_db,marker)
    assert states(marker)==("FAILED",3,0)


def test_unknown_retains_budget_and_no_late_commit(execution_db):
    marker=start(execution_db)
    _,now=execution_db
    assert finish(execution_db,marker,now_ms=now+60_000)
    assert states(marker)==("UNKNOWN",None,0)
    assert not finish(execution_db,marker)
    with pytest.raises(DeviceAuthError) as exc:
        start(execution_db)
    assert (exc.value.status,exc.value.code)==(504,"REQUEST_OUTCOME_UNKNOWN")
    with pytest.raises(DeviceAuthError) as exc:
        start(execution_db,body=args(execution_db)["body"]|{"clientEventId":"changed"})
    assert exc.value.code=="PAID_SOURCE_UNRESOLVED"
    assert counts()==(1,1,1)
