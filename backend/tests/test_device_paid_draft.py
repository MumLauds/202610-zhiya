"""H10-B1 candidate-only tests. No network, no production database."""
import sqlite3
import struct
from dataclasses import replace

import pytest

from app.services import device_paid_draft as b
from app.services.device_auth import DeviceAuthError


@pytest.fixture
def db(tmp_path):
    conn = sqlite3.connect(tmp_path / "draft.sqlite3")
    conn.row_factory = sqlite3.Row
    conn.executescript(b.DDL)
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def scope():
    return b.Binding("generation-one", 1, 2, 3, 4, 1, 0, "permit-one", "page-question")


def reserve(db, scope, key="key", op="ask", now=100_000, digest="digest"):
    with db:
        db.execute("BEGIN IMMEDIATE")
        return b.reserve(db, scope, op, key, digest, now)


def transition(db, row, state, now=100_000):
    with db:
        db.execute("BEGIN IMMEDIATE")
        assert b.simulate_dispatch(db, row["execution_id"], now)
        assert b.finish_simulation(db, row["execution_id"], state)


def rejected(code, call, *args, **kwargs):
    with pytest.raises(DeviceAuthError) as exc:
        call(*args, **kwargs)
    assert exc.value.code == code


@pytest.mark.parametrize("question", b.QUESTIONS)
def test_exact_question(question):
    body = {"pageNumber": 1, "expectedRevision": 0, "clientEventId": "x", "inputText": question}
    assert len(b.question_request(body)) == 64
    assert b.question_request(dict(reversed(list(body.items())))) == b.question_request(body)


@pytest.mark.parametrize("change", [
    {"inputText": "任意问题"}, {"pageNumber": True}, {"expectedRevision": -1},
    {"expectedRevision": True}, {"clientEventId": "x y"}, {"extra": 1}, {"inputText": ["故事里有谁？"]},
])
def test_reject_question(change):
    body = {"pageNumber": 1, "expectedRevision": 0, "clientEventId": "x", "inputText": b.QUESTIONS[0]}
    rejected("VALIDATION_ERROR", b.question_request, body | change)


@pytest.mark.parametrize("body", [
    {"text": "任意文字"}, {"interactionEventId": True}, {"interactionEventId": 1, "preload": True},
    {"readingSessionId": 1, "pageNumber": 2, "revision": -1},
    {"readingSessionId": 1, "pageNumber": 2, "revision": 0, "readReply": True},
])
def test_reject_tts(body):
    rejected("VALIDATION_ERROR", b.synthesis_request, body)


def wav(count, rate=16000):
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36+count, b"WAVE", b"fmt ",16,1,1,
                       rate,rate*2,2,16,b"data",count) + b"\0"*count


@pytest.mark.parametrize("count", [16000, 320000])
def test_wav_bounds(count):
    assert len(b.transcription_request(wav(count),1,1,0)) == 64


@pytest.mark.parametrize("count", [15998, 320002, 16001])
def test_wav_invalid_duration(count):
    rejected("VALIDATION_ERROR", b.transcription_request, wav(count),1,1,0)


def test_wav_format():
    rejected("UNSUPPORTED_MEDIA_TYPE", b.transcription_request, wav(16000, 8000),1,1,0)
    rejected("VALIDATION_ERROR", b.transcription_request, wav(16000)[:-2],1,1,0)
    rejected("REQUEST_TOO_LARGE", b.transcription_request, b"x"*(384*1024+1),1,1,0)


def test_replay_and_scope(db, scope):
    row, created = reserve(db,scope)
    assert created
    replay, created = reserve(db,scope)
    assert not created and replay["execution_id"] == row["execution_id"]
    rejected("IDEMPOTENCY_CONFLICT",reserve,db,scope,digest="other")
    rejected("REQUEST_IN_PROGRESS",b.receipt,db,scope,"ask","key")
    transition(db,row,"SUCCEEDED")
    assert b.receipt(db,replace(scope, revision=1),"ask","key") == {"state":"SUCCEEDED","result":None}
    for changed in (replace(scope, arrival_id=5),replace(scope, permit_tag="new"),replace(scope,generation="new")):
        rejected("RESOURCE_NOT_FOUND",b.receipt,db,changed,"ask","key")


def test_crash_recovery_and_unknown(db,scope):
    row,_=reserve(db,scope)
    with db:
        db.execute("BEGIN IMMEDIATE")
        assert b.simulate_dispatch(db,row["execution_id"],100_000)
        assert not b.simulate_dispatch(db,row["execution_id"],100_001)
    with db:
        db.execute("BEGIN IMMEDIATE")
        b.recover_expired(db,100_000)
        assert not b.finish_simulation(db,row["execution_id"],"SUCCEEDED")
    rejected("REQUEST_OUTCOME_UNKNOWN",b.receipt,db,scope,"ask","key")
    rejected("PAID_SOURCE_UNRESOLVED",reserve,db,replace(scope,generation="new"),key="new",now=200_000)
    assert not reserve(db,scope)[1]


def test_reserved_expiry_no_send(db,scope):
    row,_=reserve(db,scope)
    with db:
        db.execute("BEGIN IMMEDIATE")
        b.recover_expired(db,100_000)
        assert not b.simulate_dispatch(db,row["execution_id"],200_000)
    assert b.receipt(db,scope,"ask","key")["state"]=="FAILED"
    assert reserve(db,scope,key="new",now=200_000)[1]


def test_budget_survives_repairing(db,scope):
    for i in range(4):
        current=replace(scope,generation="gen-"+str(i))
        now=100_000+i*60_000
        row,_=reserve(db,current,now=now)
        transition(db,row,"FAILED",now)
    rejected("PAID_BUDGET_EXHAUSTED",reserve,db,replace(scope,generation="gen-5"),now=400_000)


def test_session_concurrency_and_source_interval(db,scope):
    row,_=reserve(db,scope)
    rejected("RATE_LIMITED",reserve,db,scope,key="other",op="tts")
    transition(db,row,"SUCCEEDED")
    rejected("RATE_LIMITED",reserve,db,scope,key="other",now=109_999)
    assert reserve(db,scope,key="other",now=110_000)[1]


def test_transaction_and_rollback(db,scope):
    with pytest.raises(sqlite3.OperationalError):
        b.reserve(db,scope,"ask","key","digest",100_000)
    with pytest.raises(RuntimeError):
        with db:
            db.execute("BEGIN IMMEDIATE")
            b.reserve(db,scope,"ask","key","digest",100_000)
            raise RuntimeError("rollback")
    assert reserve(db,scope)[1]
