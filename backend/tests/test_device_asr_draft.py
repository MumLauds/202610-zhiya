"""Synthetic ASR; actual A pairing plus independent disposable consent."""
from contextlib import closing
from dataclasses import replace
import struct

import pytest

from app.db.connection import connect
from app.services import device_paid_draft as paid
from app.services.device_asr_draft import TranscriptCache, begin_asr, finish_asr, recover_asr
from app.services.device_auth import DeviceAuthError
from app.services.device_voice_draft import VOICE_DDL, VoicePolicy, parse_upload, BODY_MAX
from test_device_a2_a3_integration import database, client
from test_device_ask_draft import authorized, CONFIG

POLICY=VoicePolicy(frozenset({"asr"}),"voice-policy-test")


def wav():
    data=b"\0"*16000
    return struct.pack("<4sI4s4sIHHIIHH4sI",b"RIFF",36+len(data),b"WAVE",b"fmt ",16,1,1,16000,32000,2,16,b"data",len(data))+data


def multipart():
    boundary=b"test_boundary"
    parts=[b'Content-Disposition: form-data; name="file"; filename="record.wav"\r\nContent-Type: audio/wav\r\n\r\n'+wav()]
    for name,value in ((b"readingSessionId",b"1"),(b"pageNumber",b"1"),(b"revision",b"1")):
        parts.append(b'Content-Disposition: form-data; name="'+name+b'"\r\n\r\n'+value)
    return "multipart/form-data; boundary=test_boundary",b"--"+boundary+b"\r\n"+(b"\r\n--"+boundary+b"\r\n").join(parts)+b"\r\n--"+boundary+b"--\r\n"


def test_upload_framing():
    mime,body=multipart()
    result=parse_upload(mime,body)
    assert result=={"file":wav(),"readingSessionId":1,"pageNumber":1,"revision":1}
    for invalid in (body[:-1],body.replace(b'name="revision"',b'name="pageNumber"'),
                    body.replace(b'Content-Type: audio/wav',b'Content-Type: audio/mpeg')):
        with pytest.raises(DeviceAuthError):
            parse_upload(mime,invalid)
    with pytest.raises(DeviceAuthError) as e:
        parse_upload(mime,b"x"*(BODY_MAX+1))
    assert e.value.status==413


@pytest.fixture
def voice_db(authorized):
    with closing(connect()) as db,db:
        db.executescript(paid.DDL+VOICE_DDL)
    return authorized


def grant(voice_db,operation="asr",generation="voice-1"):
    _,now=voice_db
    with closing(connect()) as db,db:
        db.execute("INSERT OR REPLACE INTO draft_device_voice_consents VALUES (?,?,?,?,?,?)",
                   (1,operation,generation,POLICY.generation,now,now+120_000))


def scope(voice_db,**changes):
    headers,now=voice_db
    return {"authorization":headers,"cookies":[],"session":1,"page":1,"revision":1,
            "now_ms":now,"policy":POLICY}|changes


def start(voice_db,**changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return begin_asr(db,CONFIG,key="asr-1",audio=wav(),**scope(voice_db,**changes))


def finish(voice_db,marker,**changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return finish_asr(db,marker,CONFIG,**scope(voice_db,**changes))


def recover(voice_db,cache,**changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN")
        return recover_asr(db,CONFIG,cache,key="asr-1",**scope(voice_db,**changes))


def test_agent_consent_and_tts_consent_do_not_grant_asr(voice_db):
    for op in (None,"tts"):
        if op:
            grant(voice_db,op)
        with pytest.raises(DeviceAuthError) as e:
            start(voice_db)
        assert e.value.code=="FORBIDDEN"
    grant(voice_db)
    with pytest.raises(DeviceAuthError):
        start(voice_db,policy=VoicePolicy())
    assert start(voice_db)


def test_ram_only_and_no_ask_auto_dispatch(voice_db):
    grant(voice_db)
    marker=start(voice_db)
    cache=TranscriptCache()
    entry=finish(voice_db,marker)
    cache.publish_after_commit(entry)
    assert recover(voice_db,cache)["result"]=={"text":"故事里有谁？","status":"RECOGNIZED","reliable":False}
    assert recover(voice_db,TranscriptCache())=={"state":"SUCCEEDED","result":None}
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM draft_device_paid_receipts").fetchone()[0]==1
        assert db.execute("SELECT COUNT(*) FROM yaya_agent_calls").fetchone()[0]==0
        assert db.execute("SELECT COUNT(*) FROM interaction_events WHERE event_type='ASK'").fetchone()[0]==0
        assert "故事里有谁" not in str(tuple(db.execute("SELECT * FROM draft_device_paid_receipts").fetchone()))
    with pytest.raises(DeviceAuthError) as e:
        start(voice_db)
    assert e.value.code=="PAID_RESULT_UNAVAILABLE"
    assert recover(voice_db,cache,now_ms=voice_db[1]+60_000)["result"] is None


def test_regrant_invalidates_pending_result(voice_db):
    grant(voice_db)
    marker=start(voice_db)
    grant(voice_db,generation="voice-2")
    assert finish(voice_db,marker) is None
    with pytest.raises(DeviceAuthError) as e:
        recover(voice_db,TranscriptCache())
    assert e.value.code=="RESOURCE_NOT_FOUND"


def test_unknown_does_not_dispatch_again(voice_db):
    grant(voice_db)
    marker=start(voice_db)
    assert finish(voice_db,marker,now_ms=voice_db[1]+10_000) is None
    with pytest.raises(DeviceAuthError) as e:
        start(voice_db)
    assert e.value.code=="REQUEST_OUTCOME_UNKNOWN"
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        with pytest.raises(DeviceAuthError) as e:
            begin_asr(db,CONFIG,key="different",audio=wav(),**scope(voice_db))
        assert e.value.code=="PAID_SOURCE_UNRESOLVED"
