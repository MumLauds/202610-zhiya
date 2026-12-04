"""Formal B deny-only HTTP boundary, zero real supplier calls."""
import asyncio
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.config import Settings
from app.speech_config import SpeechSettings
from app.services.yaya_agent_config import YayaSettings
from app.main import create_app
from app.db.connection import connect
from app.db import yaya_agent as ledger
from app.db.device_release_migration import install_sealed_device_b
from app.services.device_auth import disable_device_gate, SCOPES
from app.services.device_pairing import enable_isolated_gate
from app.services.device_paid_access import B_SCOPES
from app.api.v1.device_paid import asr
from test_device_a2_a3_integration import (
    database, client, claim_http, CONFIG, assert_error, guardian_headers
)

PREFIX="/api/v1/devices/me"
ROUTES=(("POST","/questions"),("POST","/voice/transcriptions"),
        ("POST","/voice/syntheses"),("GET","/paid-operations/ask"),
        ("GET","/paid-operations/asr"),("GET","/paid-operations/tts"),
        ("GET","/media/audio-"+"a"*32))


def factory(**kwargs):
    return create_app(Settings(),SpeechSettings(),yaya_settings=YayaSettings(),**kwargs)


@pytest.fixture
def sealed(client,database):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        for ddl in ledger.SCHEMA:
            db.execute(ddl)
        disable_device_gate(db,database)
    with closing(connect()) as db:
        install_sealed_device_b(db)
        with db:
            db.execute("BEGIN IMMEDIATE")
            enable_isolated_gate(db,CONFIG)
    _,claimed=claim_http(client)
    headers={"Authorization":"Bearer "+claimed["accessToken"]}
    # Existing fixture provides the real A gateway tripwires; this second
    # app is never started as a network service or given real credentials.
    app=factory(isolated_device_routes=True,sealed_device_b_routes=True)
    return TestClient(app,base_url="https://testserver"),headers


def test_no_ambient_b_registration(monkeypatch):
    monkeypatch.setenv("ZHIYA_DEVICE_B_API_ENABLED","true")
    monkeypatch.setenv("ZHIYA_DEVICE_B_RELEASE_APPROVED","true")
    for app in (factory(),factory(isolated_device_routes=True)):
        paths=app.openapi()["paths"]
        assert PREFIX+"/questions" not in paths
        assert PREFIX+"/voice/transcriptions" not in paths
        assert PREFIX+"/voice/syntheses" not in paths
        assert PREFIX+"/paid-operations/{operation}" not in paths
    with pytest.raises(ValueError):
        factory(sealed_device_b_routes=True)
    assert SCOPES.isdisjoint(B_SCOPES)


def test_sealed_scopes_and_no_business_mutations(sealed):
    http,headers=sealed
    for method,path in ROUTES:
        response=http.request(method,PREFIX+path,headers=headers)
        assert_error(response,403,"CAPABILITY_UNAVAILABLE")
        assert "Retry-After" not in response.headers
        if "/media/" in path:
            assert response.headers["X-Content-Type-Options"]=="nosniff"
        assert_error(http.request(method,PREFIX+path),401,"AUTH_REQUIRED")
        assert_error(http.request(method,PREFIX+path,headers=headers|{"Cookie":"zhiya_session=test"}),
                     401,"AUTH_REQUIRED")
    assert_error(http.get(PREFIX+"/paid-operations/other",headers=headers),404,"RESOURCE_NOT_FOUND")
    with closing(connect()) as db:
        assert db.execute("SELECT count(*) FROM draft_device_paid_receipts").fetchone()[0]==0
        assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0]==0
        assert db.execute("SELECT count(*) FROM draft_device_voice_consents").fetchone()[0]==0
        assert db.execute("SELECT revision FROM reading_sessions WHERE id=1").fetchone()[0]==1


def test_migration_missing_or_simulation_gate_cannot_open(sealed):
    http,headers=sealed
    from app.services.device_capability_draft import set_simulated_gate
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        for operation in ("ask","asr","tts"):
            set_simulated_gate(db,operation,True)
    assert_error(http.post(PREFIX+"/questions",headers=headers),403,"CAPABILITY_UNAVAILABLE")
    with closing(connect()) as db,db:
        db.execute("DELETE FROM device_b_release_state")
    assert_error(http.post(PREFIX+"/questions",headers=headers),503,"DEPENDENCY_UNAVAILABLE")
    assert_error(http.get(PREFIX+"/paid-operations/ask",headers=headers),503,
                 "DEPENDENCY_UNAVAILABLE",retryable=True)


def test_denied_upload_never_reads_asgi_body(sealed):
    http,headers=sealed
    async def receive():
        pytest.fail("sealed endpoint must not consume recording")
    request=Request({"type":"http","method":"POST","path":PREFIX+"/voice/transcriptions",
                     "headers":[(b"authorization",headers["Authorization"].encode())],
                     "app":http.app,"state":{"request_id":"synthetic-request"}},receive)
    response=asyncio.run(asr(request))
    assert response.status_code==403
    assert b"CAPABILITY_UNAVAILABLE" in response.body


def test_revoked_device_denied_before_seal_lookup(sealed):
    http,headers=sealed
    with closing(connect()) as db,db:
        db.execute("UPDATE auth_sessions SET revoked_at=1 WHERE id=1")
        db.execute("DELETE FROM device_b_release_state")
    assert_error(http.post(PREFIX+"/voice/transcriptions",headers=headers),401,"AUTH_REQUIRED")
