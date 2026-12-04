"""In-process virtual device end-to-end faults, no network or paid providers."""
from contextlib import closing

import httpx
import pytest

from app.db.connection import connect
from test_device_a2_a3_integration import database,client
from test_device_ask_draft import authorized
from test_device_b_http_simulation import simulation,change_gate
from test_device_asr_draft import wav
from virtual_esp32 import VirtualDevice,VirtualDeviceError,PREFIX


def test_full_wire_flow_explicit_ask_only(simulation):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        assert device.refresh()["revision"]==1
        transcript=device.transcribe(wav())
        assert transcript["reliable"] is False
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0]==0
        reply=device.ask(transcript["text"])
        assert reply["revision"]==2 and reply["status"]=="FALLBACK"
        assert device.snapshot is None
        assert device.refresh()["revision"]==2
        device.synthesize()
        assert len(device.read_audio())==16044
        ticks[0]+=8000
        device.expire()
        assert device.audio is None and device.snapshot is None
        with pytest.raises(VirtualDeviceError):
            device.read_audio()


def test_lost_ask_response_recovers_original_key_without_second_post(simulation,monkeypatch):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        device.refresh()
        real=http.request
        trace=[]
        def drop(method,path,**kwargs):
            response=real(method,path,**kwargs)
            trace.append((method,path,kwargs))
            if method=="POST" and path==PREFIX+"/questions":
                assert response.status_code==201
                raise httpx.ReadTimeout("synthetic lost response")
            return response
        monkeypatch.setattr(http,"request",drop)
        with pytest.raises(VirtualDeviceError,match="unknown"):
            device.ask("故事里有谁？")
        original=device.pending.key
        with pytest.raises(VirtualDeviceError):
            device.ask("故事里有谁？")
        result=device.recover()
        assert result["revision"]==2
        posts=[x for x in trace if x[0]=="POST"]
        assert len(posts)==1 and posts[0][2]["json"]["clientEventId"]==original
        assert trace[-1][2]["headers"]["Idempotency-Key"]==original
        with closing(connect()) as db:
            assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0]==1


def test_hidden_capability_transition_invalidates_pending_and_audio(simulation,monkeypatch):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        first=device.refresh()
        real=http.request
        def drop(method,path,**kwargs):
            response=real(method,path,**kwargs)
            if method=="POST" and path==PREFIX+"/voice/syntheses":
                assert response.status_code==201
                raise httpx.ReadTimeout("synthetic lost response")
            return response
        monkeypatch.setattr(http,"request",drop)
        with pytest.raises(VirtualDeviceError):
            device.synthesize()
        change_gate("tts",False)
        change_gate("tts",True)
        with pytest.raises(VirtualDeviceError,match="changed"):
            device.recover()
        assert device.blocked and device.audio is None
        assert device.snapshot["capabilityRevision"]>first["capabilityRevision"]
        with pytest.raises(VirtualDeviceError):
            device.synthesize()


def test_revoked_identity_clears_all_visible_data(simulation):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        device.refresh()
        device.synthesize()
        with closing(connect()) as db,db:
            db.execute("UPDATE auth_sessions SET revoked_at=1 WHERE id=1")
        with pytest.raises(VirtualDeviceError):
            device.read_audio()
        assert device.snapshot is None and device.audio is None and device.blocked
        with pytest.raises(VirtualDeviceError):
            device.refresh()


def test_network_client_is_not_supported():
    with httpx.Client() as network:
        with pytest.raises(ValueError,match="isolated"):
            VirtualDevice(network,"Bearer "+"a"*43,lambda:0)



def test_late_old_assignment_after_hard_deadline_is_not_restored(simulation,monkeypatch):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        device.refresh()
        old=http.get(PREFIX+"/assignment",headers=headers)
        change_gate("tts",False)
        latest=device.refresh()
        assert latest["capabilityRevision"]>old.json()["data"]["capabilityRevision"]
        ticks[0]+=8000
        device.expire()
        assert device.snapshot is None
        monkeypatch.setattr(http,"request",lambda *args,**kwargs:old)
        with pytest.raises(VirtualDeviceError,match="authority"):
            device.refresh()
        assert device.snapshot is None and device.blocked



def test_slow_assignment_never_revives_private_content(simulation,monkeypatch):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        device.refresh()
        real=http.request
        def late(method,path,**kwargs):
            response=real(method,path,**kwargs)
            ticks[0]+=8000
            return response
        monkeypatch.setattr(http,"request",late)
        with pytest.raises(VirtualDeviceError,match="hard deadline"):
            device.refresh()
        assert device.snapshot is None
        assert "page" not in device._highest_snapshot
        assert "currentPage" in device._highest_snapshot


def test_assignment_lease_is_measured_from_request_start(simulation,monkeypatch):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        real=http.request
        start=ticks[0]
        def delayed(method,path,**kwargs):
            response=real(method,path,**kwargs)
            ticks[0]+=2500
            return response
        monkeypatch.setattr(http,"request",delayed)
        device.refresh()
        assert device._last_snapshot==start
        ticks[0]=start+7999
        device.expire()
        assert device.snapshot is not None
        ticks[0]=start+8000
        device.expire()
        assert device.snapshot is None


@pytest.mark.parametrize("delay,advance,message",[
    (3000,0,"request deadline"),
    (1000,7500,"hard deadline"),
])
def test_assignment_cannot_extend_expired_or_late_lease(simulation,monkeypatch,delay,advance,message):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        device.refresh()
        ticks[0]+=advance
        real=http.request
        def delayed(method,path,**kwargs):
            response=real(method,path,**kwargs)
            ticks[0]+=delay
            return response
        monkeypatch.setattr(http,"request",delayed)
        with pytest.raises(VirtualDeviceError,match=message):
            device.refresh()
        assert device.snapshot is None
        assert device._last_snapshot is None
        monkeypatch.setattr(http,"request",real)
        assert device.refresh()["revision"]==1


@pytest.mark.parametrize("fault",[
    503,422,403,404,"timeout","connect","json","envelope","capabilities","wrong-page","cache",
])
def test_assignment_failure_clears_private_state_preserves_original_key(simulation,monkeypatch,fault):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        device.refresh()
        device.transcribe(wav())
        device.synthesize()
        assert device.audio and device.transcript
        original=device._begin("ask")
        highest=device._highest_snapshot.copy()
        real=http.request
        def fail(method,path,**kwargs):
            assert method=="GET" and path==PREFIX+"/assignment"
            if fault=="timeout":
                raise httpx.ReadTimeout("synthetic timeout")
            if fault=="connect":
                raise httpx.ConnectError("synthetic disconnect")
            good=real(method,path,**kwargs)
            private=dict(good.headers)
            # Let HTTPX calculate the length for the injected body.
            private.pop("content-length",None)
            if isinstance(fault,int):
                return httpx.Response(fault,headers=private,json={"error":{}})
            if fault=="json":
                return httpx.Response(200,headers=private,content=b"{")
            if fault=="envelope":
                return httpx.Response(200,headers=private,json=None,content=b"null")
            doc=good.json()
            if fault=="capabilities":
                doc["data"]["capabilities"]=None
            elif fault=="wrong-page":
                doc["data"]["currentPage"]+=1
            elif fault=="cache":
                private["cache-control"]="public"
            return httpx.Response(200,headers=private,json=doc)
        monkeypatch.setattr(http,"request",fail)
        with pytest.raises(VirtualDeviceError):
            device.refresh()
        assert device.snapshot is None and device.audio is None and device.transcript is None
        assert device._last_snapshot is None and device._audio_expires_at is None
        assert device.pending==original and device._highest_snapshot==highest
        assert device._authorization==headers["Authorization"]
        with pytest.raises(VirtualDeviceError):
            device.synthesize()
        if fault!="wrong-page":
            monkeypatch.setattr(http,"request",real)
            device.refresh()
            assert device.pending==original and not device.blocked
            assert device.audio is None and device.transcript is None


def test_assignment_401_discards_credentials_and_pending(simulation,monkeypatch):
    create,headers,ticks=simulation
    with create() as http:
        device=VirtualDevice(http,headers["Authorization"],lambda:ticks[0])
        device.refresh()
        device._begin("ask")
        monkeypatch.setattr(http,"request",lambda *args,**kwargs:
            httpx.Response(401,headers={"cache-control":"private, no-store"}))
        with pytest.raises(VirtualDeviceError):
            device.refresh()
        assert device.snapshot is None and device.pending is None
        assert device._authorization is None and device._highest_snapshot is None
        assert device.blocked
