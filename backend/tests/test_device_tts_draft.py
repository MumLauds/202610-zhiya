"""B5 synthetic WAV tests; no network, no real speech provider."""
from contextlib import closing
from io import BytesIO
import wave

import pytest

from app.db.connection import connect
from app.services import device_tts_draft as tts
from app.services.device_auth import DeviceAuthError
from app.services.device_voice_draft import VoicePolicy
from test_device_a2_a3_integration import database, client
from test_device_ask_draft import authorized, CONFIG
from test_device_asr_draft import voice_db, grant

BODY={"readingSessionId":1,"pageNumber":1,"revision":1}
POLICY=VoicePolicy(frozenset({"tts"}),"voice-policy-test")


def scope(voice_db,**changes):
    headers,now=voice_db
    return {"authorization":headers,"cookies":[],"now_ms":now,"policy":POLICY}|changes


def start(voice_db,key="tts-1",body=BODY,**changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return tts.begin_tts(db,CONFIG,key=key,body=body,**scope(voice_db,**changes))


def finish(voice_db,marker,**changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return tts.finish_tts(db,marker,CONFIG,**scope(voice_db,**changes))


def recover(voice_db,cache,**changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN")
        return tts.recover_tts(db,CONFIG,cache,key="tts-1",body=BODY,**scope(voice_db,**changes))


def read(voice_db,cache,key,**changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN")
        return tts.read_audio(db,CONFIG,cache,resource_key=key,**scope(voice_db,**changes))


def denied(code,fn,*args,**kwargs):
    with pytest.raises(DeviceAuthError) as e:
        fn(*args,**kwargs)
    assert e.value.code==code


def test_independent_consent_and_source(voice_db):
    grant(voice_db,"asr")
    denied("FORBIDDEN",start,voice_db)
    grant(voice_db,"tts")
    denied("FORBIDDEN",start,voice_db,policy=VoicePolicy())
    denied("VALIDATION_ERROR",start,voice_db,body=BODY|{"text":"arbitrary"})
    denied("VALIDATION_ERROR",start,voice_db,body=BODY|{"preload":True})
    denied("RESOURCE_NOT_FOUND",start,voice_db,body={"interactionEventId":1})
    denied("RESOURCE_NOT_FOUND",start,voice_db,body=BODY|{"readingSessionId":2})
    assert start(voice_db)


def test_audio_receipt_and_readonly_media(voice_db):
    grant(voice_db,"tts")
    marker=start(voice_db)
    denied("REQUEST_IN_PROGRESS",start,voice_db)
    entry=finish(voice_db,marker)
    cache=tts.AudioCache()
    cache.publish_after_commit(entry)
    result=recover(voice_db,cache)
    assert result["state"]=="SUCCEEDED"
    assert result["result"]["audioUrl"]==tts.MEDIA_PREFIX+entry.resource_key
    wav=read(voice_db,cache,entry.resource_key)
    with wave.open(BytesIO(wav),"rb") as audio:
        assert (audio.getnchannels(),audio.getsampwidth(),audio.getframerate(),audio.getnframes())==(1,2,16000,8000)
        assert any(audio.readframes(8000))
    assert len(wav)==16044
    assert recover(voice_db,tts.AudioCache())=={"state":"SUCCEEDED","result":None}
    denied("PAID_RESULT_UNAVAILABLE",start,voice_db)
    assert finish(voice_db,marker) is None
    with closing(connect()) as db:
        assert db.execute("SELECT count(*) FROM draft_device_paid_receipts").fetchone()[0]==1
        assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0]==0
        assert db.execute("SELECT count(*) FROM interaction_events WHERE event_type='ASK'").fetchone()[0]==0


def test_expiry_and_revocation(voice_db):
    grant(voice_db,"tts")
    entry=finish(voice_db,start(voice_db))
    cache=tts.AudioCache()
    cache.publish_after_commit(entry)
    denied("RESOURCE_NOT_FOUND",read,voice_db,cache,entry.resource_key,now_ms=entry.expires_at)
    cache.publish_after_commit(entry)
    grant(voice_db,"tts",generation="changed")
    denied("RESOURCE_NOT_FOUND",read,voice_db,cache,entry.resource_key)
    denied("RESOURCE_NOT_FOUND",recover,voice_db,cache)
    with closing(connect()) as db,db:
        db.execute("UPDATE auth_sessions SET revoked_at=1 WHERE id=1")
    denied("AUTH_REQUIRED",read,voice_db,cache,entry.resource_key)


def test_revision_and_source_changes_deny_old_media(voice_db):
    grant(voice_db,"tts")
    entry=finish(voice_db,start(voice_db))
    cache=tts.AudioCache()
    cache.publish_after_commit(entry)
    with closing(connect()) as db,db:
        db.execute("UPDATE story_pages SET body_text='Changed.' WHERE version_id=1 AND page_no=1")
    denied("RESOURCE_NOT_FOUND",read,voice_db,cache,entry.resource_key)
    with closing(connect()) as db,db:
        db.execute("UPDATE reading_sessions SET revision=2 WHERE id=1")
    denied("RESOURCE_NOT_FOUND",read,voice_db,cache,entry.resource_key)


def test_unknown_and_late_finish(voice_db):
    grant(voice_db,"tts")
    marker=start(voice_db)
    assert finish(voice_db,marker,now_ms=voice_db[1]+10_000) is None
    assert finish(voice_db,marker) is None
    denied("REQUEST_OUTCOME_UNKNOWN",start,voice_db)
    denied("PAID_SOURCE_UNRESOLVED",start,voice_db,key="tts-new")
    denied("REQUEST_OUTCOME_UNKNOWN",recover,voice_db,tts.AudioCache())


def test_cache_bounded_and_clear(voice_db):
    from dataclasses import replace
    grant(voice_db,"tts")
    entry=finish(voice_db,start(voice_db))
    cache=tts.AudioCache()
    for i in range(tts.MAX_ENTRIES+1):
        cache.publish_after_commit(replace(entry,resource_key="audio-"+str(i)))
    assert cache.get("audio-0",voice_db[1]) is None
    assert cache.get("audio-8",voice_db[1]) is not None
    cache.clear()
    assert cache.get("audio-8",voice_db[1]) is None
