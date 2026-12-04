"""Integer-micros simulation tests; no provider, credentials or real prices."""
import asyncio
from contextlib import closing

import pytest

from app.db.connection import connect
from app.db.device_voice_accounting import (
    SimulationLimits,reserve_simulated_voice_cost,simulate_voice_dispatch,
    settle_simulated_voice_cost,recover_simulated_voice_costs,
)
from app.services.device_provider_port import SealedDeviceProvider,AskInput,AsrInput,TtsInput
from app.services.device_auth import DeviceAuthError
from app.services import device_paid_draft as paid
from app.services.cleanup import delete_session_rows
from test_device_a2_a3_integration import database,client
from test_device_paid_release_boundary import sealed

LIMITS=SimulationLimits(100,80)


def reserve(db,now,key="first",operation="asr",ceiling=50,limits=LIMITS):
    binding=paid.Binding("synthetic-generation",1,1,1,1,1,1,"permit",key)
    row,created=paid.reserve(db,binding,operation,key,"digest",now)
    assert created
    return reserve_simulated_voice_cost(db,row["execution_id"],ceiling,now,limits)


def test_default_provider_rejects_every_method():
    provider=SealedDeviceProvider()
    for fn,payload in ((provider.ask,AskInput("call","question","{}")),
                       (provider.transcribe,AsrInput("call",b"fake")),
                       (provider.synthesize,TtsInput("call","text"))):
        with pytest.raises(DeviceAuthError) as exc:
            asyncio.run(fn(payload))
        assert (exc.value.status,exc.value.code)==(403,"CAPABILITY_UNAVAILABLE")


def test_fee_reserve_dispatch_settle_and_actual_over_ceiling(sealed,database):
    now=database
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        call=reserve(db,now)
        assert simulate_voice_dispatch(db,call,now)
        assert not simulate_voice_dispatch(db,call,now)
        assert settle_simulated_voice_cost(db,call,now+1,"SUCCEEDED",65)
        assert not settle_simulated_voice_cost(db,call,now+2,"SUCCEEDED",0)
        assert tuple(db.execute("SELECT state,actual_micros FROM device_voice_costs").fetchone())==("SUCCEEDED",65)
        assert db.execute("SELECT state FROM draft_device_paid_receipts").fetchone()[0]=="SUCCEEDED"
    with closing(connect()) as db:
        with pytest.raises(DeviceAuthError) as exc:
            with db:
                db.execute("BEGIN IMMEDIATE")
                reserve(db,now+11_000,"second",ceiling=20)
        assert exc.value.code=="PAID_BUDGET_EXHAUSTED"
        assert db.execute("SELECT count(*) FROM draft_device_paid_receipts").fetchone()[0]==1


def test_unknown_keeps_estimate_and_no_late_override(sealed,database):
    now=database
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        call=reserve(db,now)
        assert simulate_voice_dispatch(db,call,now)
        assert recover_simulated_voice_costs(db,now+9999)==0
        assert recover_simulated_voice_costs(db,now+10_000)==1
        assert recover_simulated_voice_costs(db,now+10_001)==0
        assert not settle_simulated_voice_cost(db,call,now+10_001,"SUCCEEDED",0)
        assert tuple(db.execute("SELECT state,actual_micros,ceiling_micros FROM device_voice_costs").fetchone())==("UNKNOWN",None,50)
        assert db.execute("SELECT state FROM draft_device_paid_receipts").fetchone()[0]=="UNKNOWN"


def test_unsent_release_and_no_default_budget(sealed,database):
    now=database
    with closing(connect()) as db:
        with pytest.raises(DeviceAuthError) as exc:
            with db:
                db.execute("BEGIN IMMEDIATE")
                reserve(db,now,limits=SimulationLimits())
        assert exc.value.status==503
        with db:
            db.execute("BEGIN IMMEDIATE")
            call=reserve(db,now)
            assert recover_simulated_voice_costs(db,now+10_000)==1
            assert not simulate_voice_dispatch(db,call,now+10_000)
            assert tuple(db.execute("SELECT state,actual_micros FROM device_voice_costs").fetchone())==("FAILED",0)
            assert reserve(db,now+11_000,"second",ceiling=80)


def test_session_delete_preserves_cost_without_session_or_receipt_id(sealed,database):
    now=database
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        call=reserve(db,now)
        assert simulate_voice_dispatch(db,call,now)
        delete_session_rows(db,1)
        assert recover_simulated_voice_costs(db,now+1)==1
        row=db.execute("SELECT execution_id,guardian_id,session_id,state,ceiling_micros,actual_micros FROM device_voice_costs").fetchone()
        assert tuple(row)==(None,1,None,"UNKNOWN",50,None)
        assert db.execute("PRAGMA foreign_key_check").fetchall()==[]



def test_cost_marker_cannot_settle_other_execution(sealed,database):
    from app.db.device_voice_accounting import finish_costed_simulation
    now=database
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        call=reserve(db,now)
        assert simulate_voice_dispatch(db,call,now)
        execution=db.execute("SELECT execution_id FROM device_voice_costs").fetchone()[0]
        for wrong_execution,wrong_op,wrong_call in ((execution,"tts",call),("other","asr",call),(execution,"asr",None)):
            with pytest.raises(DeviceAuthError):
                finish_costed_simulation(db,wrong_execution,wrong_op,wrong_call,now+1,"SUCCEEDED")
        assert db.execute("SELECT state FROM device_voice_costs").fetchone()[0]=="DISPATCHED"
        assert finish_costed_simulation(db,execution,"asr",call,now+1,"SUCCEEDED")
