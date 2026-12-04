"""B6a HTTP integration tests with synthetic data and no network provider."""
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db.connection import connect
from app.config import Settings
from app.main import create_app
from app.speech_config import SpeechSettings
from app.services.yaya_agent_config import YayaSettings
from app.services.device_voice_draft import VOICE_DDL, VoicePolicy
from app.services.device_ask_result_draft import RESULT_DDL
from app.db.device_b_migration import migrate_device_b_capabilities
from app.db.device_b_receipt_migration import migrate_device_b_receipts
from app.db.device_voice_accounting import install_voice_costs,SimulationLimits
from app.services.device_capability_draft import set_simulated_gate
from app.services.device_execution_capability_draft import EXECUTION_CAPABILITY_DDL
from device_b_simulation_app import build_simulation_app
from test_device_a2_a3_integration import database, client
from test_device_ask_draft import authorized, CONFIG, SETTINGS, POLICY, BODY
from test_device_ask_execution_draft import execution_db
from test_device_asr_draft import multipart, grant

PREFIX="/api/v1/devices/me"
VOICE=VoicePolicy(frozenset({"asr","tts"}),"voice-policy-test")


@pytest.fixture
def simulation(authorized):
    execution_db=authorized
    headers,now=execution_db
    with closing(connect()) as db,db:
        path=Path(db.execute("PRAGMA database_list").fetchone()[2])
    with closing(connect()) as db:
        migrate_device_b_capabilities(db)
        migrate_device_b_receipts(db)
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        install_voice_costs(db)
        for operation in ("ask","asr","tts"):
            set_simulated_gate(db,operation,True)
    grant(execution_db,"asr")
    grant(execution_db,"tts")
    ticks=[now]
    def create(cost_limits=SimulationLimits(1000,1000)):
        return TestClient(build_simulation_app(db_path=path,config=CONFIG,settings=SETTINGS,
                          ask_policy=POLICY,voice_policy=VOICE,clock=lambda:ticks[0],simulation_cost_limits=cost_limits))
    return create,{"Authorization":headers[0]},ticks


def data(response,status):
    assert response.status_code==status, response.text[:200]
    assert response.headers["Cache-Control"]=="private, no-store"
    body=response.json()
    assert set(body)=={"data","requestId"}
    assert body["requestId"]==response.headers["X-Request-ID"]
    return body["data"]


def err(response,status,code):
    assert response.status_code==status, response.text[:200]
    assert response.json()["error"]["code"]==code
    assert response.headers["Cache-Control"]=="private, no-store"


def test_default_apps_have_no_b_routes():
    for isolated in (False,True):
        app=create_app(Settings(),SpeechSettings(),yaya_settings=YayaSettings(),isolated_device_routes=isolated)
        paths=app.openapi()["paths"]
        assert all(PREFIX+suffix not in paths for suffix in
                   ("/questions","/voice/transcriptions","/voice/syntheses","/paid-operations/{operation}"))


def test_complete_mock_flow_and_restart(simulation):
    create,headers,ticks=simulation
    mime,raw=multipart()
    with create() as http:
        asr_headers=headers|{"Content-Type":mime,"Idempotency-Key":"record1"}
        transcript=data(http.post(PREFIX+"/voice/transcriptions",headers=asr_headers,content=raw),200)
        assert transcript["reliable"] is False
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM interaction_events WHERE event_type='ASK'").fetchone()[0]==0
        # Explicit separate request, not automatic dispatch from ASR.
        question=BODY|{"inputText":transcript["text"]}
        reply=data(http.post(PREFIX+"/questions",headers=headers,json=question),201)
        assert reply["status"]=="FALLBACK" and reply["revision"]==2
        ask_receipt=data(http.get(PREFIX+"/paid-operations/ask",
                    headers=headers|{"Idempotency-Key":BODY["clientEventId"]}),200)
        assert ask_receipt=={"state":"SUCCEEDED","result":reply}
        tts_headers=headers|{"Idempotency-Key":"speech1"}
        err(http.post(PREFIX+"/voice/syntheses",headers=tts_headers,
                      json={"interactionEventId":reply["interactionEventId"]}),404,"RESOURCE_NOT_FOUND")
        audio=data(http.post(PREFIX+"/voice/syntheses",headers=tts_headers,
                    json={"readingSessionId":1,"pageNumber":1,"revision":2}),201)
        wav=http.get(audio["audioUrl"],headers=headers)
        assert wav.status_code==200 and wav.content[:4]==b"RIFF" and len(wav.content)==16044
        assert wav.headers["content-type"]=="audio/wav"
        assert wav.headers["X-Content-Type-Options"]=="nosniff"
        assert data(http.get(PREFIX+"/paid-operations/tts",headers=tts_headers),200)["result"]==audio
        err(http.post(PREFIX+"/voice/syntheses",headers=tts_headers,
                      json={"readingSessionId":1,"pageNumber":1,"revision":2}),409,"PAID_RESULT_UNAVAILABLE")
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM draft_device_paid_receipts").fetchone()[0]==3
            assert [tuple(row) for row in db.execute("SELECT operation,state,actual_micros FROM device_voice_costs ORDER BY operation")]==[("asr","SUCCEEDED",10),("tts","SUCCEEDED",15)]
            assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0]==1
            assert db.execute("SELECT count(*) FROM interaction_events WHERE event_type='ASK'").fetchone()[0]==1
    # New app instance means no RAM transcript or audio, but durable receipt remains.
    with create() as restarted:
        assert data(restarted.get(PREFIX+"/paid-operations/tts",headers=tts_headers),200)=={"state":"SUCCEEDED","result":None}
        err(restarted.get(audio["audioUrl"],headers=headers),404,"RESOURCE_NOT_FOUND")
        assert data(restarted.get(PREFIX+"/paid-operations/ask",
                    headers=headers|{"Idempotency-Key":BODY["clientEventId"]}),200)["result"]==reply


def test_duplicate_header_invalid_upload_and_revoke(simulation):
    create,headers,ticks=simulation
    mime,raw=multipart()
    with create() as http:
        duplicate=list((headers|{"Content-Type":mime,"Idempotency-Key":"one"}).items())+[("Idempotency-Key","two")]
        err(http.post(PREFIX+"/voice/transcriptions",headers=duplicate,content=raw),422,"VALIDATION_ERROR")
        err(http.post(PREFIX+"/voice/transcriptions",headers=headers|{"Content-Type":mime,"Idempotency-Key":"large"},
                      content=b"x"*(400*1024+1)),413,"REQUEST_TOO_LARGE")
        audio=data(http.post(PREFIX+"/voice/syntheses",headers=headers|{"Idempotency-Key":"tts"},
                    json={"readingSessionId":1,"pageNumber":1,"revision":1}),201)
        with closing(connect()) as db,db:
            db.execute("DELETE FROM draft_device_voice_consents WHERE operation='tts'")
        err(http.get(audio["audioUrl"],headers=headers),404,"RESOURCE_NOT_FOUND")
        err(http.get(PREFIX+"/paid-operations/tts",headers=headers|{"Idempotency-Key":"tts"}),403,"FORBIDDEN")
        with closing(connect()) as db,db:
            db.execute("UPDATE auth_sessions SET revoked_at=1 WHERE id=1")
        err(http.get(audio["audioUrl"],headers=headers),401,"AUTH_REQUIRED")
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM draft_device_paid_receipts").fetchone()[0]==1


def change_gate(operation,enabled):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        set_simulated_gate(db,operation,enabled)


def test_capability_gate_and_old_receipt_never_revives(simulation):
    create,headers,ticks=simulation
    key=headers|{"Idempotency-Key":"tts-old"}
    body={"readingSessionId":1,"pageNumber":1,"revision":1}
    with create() as http:
        first=data(http.get(PREFIX+"/assignment",headers=headers),200)
        assert first["capabilities"]=={"ask":"AVAILABLE","asr":"AVAILABLE","tts":"AVAILABLE"}
        result=data(http.post(PREFIX+"/voice/syntheses",headers=key,json=body),201)
        change_gate("tts",False)
        err(http.post(PREFIX+"/voice/syntheses",headers=headers|{"Idempotency-Key":"new"},json=body),403,"FORBIDDEN")
        err(http.get(result["audioUrl"],headers=headers),404,"RESOURCE_NOT_FOUND")
        change_gate("tts",True)
        second=data(http.get(PREFIX+"/assignment",headers=headers),200)
        assert second["capabilities"]==first["capabilities"]
        assert second["revision"]==first["revision"]
        assert second["capabilityRevision"]>first["capabilityRevision"]
        err(http.get(PREFIX+"/paid-operations/tts",headers=key),404,"RESOURCE_NOT_FOUND")
        err(http.get(result["audioUrl"],headers=headers),404,"RESOURCE_NOT_FOUND")
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM draft_device_paid_receipts").fetchone()[0]==1
    with create() as restarted:
        assert data(restarted.get(PREFIX+"/assignment",headers=headers),200)==second
        err(restarted.get(PREFIX+"/paid-operations/tts",headers=key),404,"RESOURCE_NOT_FOUND")


def test_regrant_same_voice_metadata_invalidates_old_ask_result(simulation):
    create,headers,ticks=simulation
    with create() as http:
        reply=data(http.post(PREFIX+"/questions",headers=headers,json=BODY),201)
        first=data(http.get(PREFIX+"/assignment",headers=headers),200)
        key=headers|{"Idempotency-Key":BODY["clientEventId"]}
        assert data(http.get(PREFIX+"/paid-operations/ask",headers=key),200)["result"]==reply
        with closing(connect()) as db,db:
            saved=tuple(db.execute("SELECT * FROM draft_device_voice_consents WHERE operation='tts'").fetchone())
            db.execute("DELETE FROM draft_device_voice_consents WHERE operation='tts'")
            db.execute("INSERT INTO draft_device_voice_consents VALUES (?,?,?,?,?,?)",saved)
        after=data(http.get(PREFIX+"/assignment",headers=headers),200)
        assert after["capabilities"]==first["capabilities"]
        assert after["capabilityRevision"]==first["capabilityRevision"]+1
        err(http.get(PREFIX+"/paid-operations/ask",headers=key),404,"RESOURCE_NOT_FOUND")
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0]==1


def test_ask_lost_response_replay_and_digest_conflict(simulation):
    create,headers,ticks=simulation
    with create() as http:
        first=data(http.post(PREFIX+"/questions",headers=headers,json=BODY),201)
        assert data(http.post(PREFIX+"/questions",headers=headers,json=BODY),201)==first
        err(http.post(PREFIX+"/questions",headers=headers,json=BODY|{"inputText":"故事里有谁？"}),
            409,"IDEMPOTENCY_CONFLICT")
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0]==1
            assert db.execute("SELECT count(*) FROM interaction_events WHERE event_type='ASK'").fetchone()[0]==1
        change_gate("ask",False)
        change_gate("ask",True)
        err(http.post(PREFIX+"/questions",headers=headers,json=BODY),404,"RESOURCE_NOT_FOUND")


def test_retry_semantics(simulation,monkeypatch):
    from app.services import device_paid_draft as paid
    from app.services import device_ask_execution_draft as ask
    from test_device_ask_draft import args
    create,headers,ticks=simulation
    with create() as http:
        monkeypatch.setattr(paid,"SESSION_LIMIT",0)
        exhausted=http.post(PREFIX+"/questions",headers=headers,json=BODY)
        err(exhausted,429,"PAID_BUDGET_EXHAUSTED")
        assert exhausted.json()["error"]["retryable"] is False
        assert "Retry-After" not in exhausted.headers
        monkeypatch.setattr(paid,"SESSION_LIMIT",12)
        cap=data(http.get(PREFIX+"/assignment",headers=headers),200)
        from app.services.device_execution_capability_draft import bind_execution
        with closing(connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            marker=ask.admit_simulation(db,CONFIG,SETTINGS,**args(([headers["Authorization"]],ticks[0])))
            bind_execution(db,marker.execution_id,cap)
        original=headers|{"Idempotency-Key":BODY["clientEventId"]}
        pending=http.get(PREFIX+"/paid-operations/ask",headers=original)
        err(pending,409,"REQUEST_IN_PROGRESS")
        assert pending.headers["Retry-After"]=="3" and pending.json()["error"]["retryable"] is True
        replay=http.post(PREFIX+"/questions",headers=headers,json=BODY)
        err(replay,409,"REQUEST_IN_PROGRESS")
        assert replay.json()["error"]["retryable"] is False


def test_maintenance_purges_revoked_audio_and_shutdown(simulation):
    create,headers,ticks=simulation
    with create() as http:
        saved=data(http.post(PREFIX+"/voice/syntheses",headers=headers|{"Idempotency-Key":"purge-audio"},
                    json={"readingSessionId":1,"pageNumber":1,"revision":1}),201)
        key=saved["audioUrl"].rsplit("/",1)[1]
        cache=http.app.state.audio_cache
        assert cache.get(key,ticks[0]) is not None
        with closing(connect()) as db,db:
            db.execute("DELETE FROM draft_device_voice_consents WHERE operation='tts'")
        http.app.state.maintain()
        assert cache.get(key,ticks[0]) is None
    assert cache.get(key,ticks[0]) is None


def test_voice_monetary_limit_rolls_back_new_receipt(simulation):
    create,headers,ticks=simulation
    mime,raw=multipart()
    with create(SimulationLimits(10,10)) as http:
        data(http.post(PREFIX+"/voice/transcriptions",headers=headers|{"Content-Type":mime,"Idempotency-Key":"cost-asr"},content=raw),200)
        response=http.post(PREFIX+"/voice/syntheses",headers=headers|{"Idempotency-Key":"cost-tts"},
                     json={"readingSessionId":1,"pageNumber":1,"revision":1})
        err(response,429,"PAID_BUDGET_EXHAUSTED")
        assert response.json()["error"]["retryable"] is False
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM draft_device_paid_receipts").fetchone()[0]==1
            assert tuple(db.execute("SELECT operation,state,actual_micros FROM device_voice_costs").fetchone())==("asr","SUCCEEDED",10)
