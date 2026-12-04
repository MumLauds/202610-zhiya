"""Guardian-only sealed consent model, ownership, CSRF and revocation."""
from contextlib import closing

import pytest

from app.db.connection import connect
from app.db import yaya_agent as ledger
from app.services.device_auth import disable_device_gate
from app.db.device_release_migration import install_sealed_device_b
from test_device_a2_a3_integration import database, client, guardian_headers, OTHER, ADMIN, assert_error, assert_data
from test_device_paid_release_boundary import factory
from fastapi.testclient import TestClient

PATH="/api/v1/child-profiles/1/device-consents"
OFF={op:{"status":"NOT_GRANTED","deploymentEligible":False,"grantAvailable":False}
     for op in ("ask","asr","tts")}


@pytest.fixture
def consent_http(client,database):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        for ddl in ledger.SCHEMA:
            db.execute(ddl)
        disable_device_gate(db,database)
    with closing(connect()) as db:
        install_sealed_device_b(db)
    app=factory(isolated_device_routes=True,sealed_device_b_routes=True)
    return TestClient(app,base_url="https://testserver")


def test_default_routes_absent():
    for app in (factory(),factory(isolated_device_routes=True)):
        assert "/api/v1/child-profiles/{profile_id}/device-consents" not in app.openapi()["paths"]


def test_independent_status_and_no_grant(consent_http):
    http=consent_http
    h=guardian_headers()
    assert assert_data(http.get(PATH,headers=h),200)=={"capabilities":OFF}
    for op in OFF:
        assert_error(http.put(PATH+"/"+op,headers=h,json={"confirmed":True,"noticeVersion":"fake"}),
                     403,"CAPABILITY_UNAVAILABLE")
    with closing(connect()) as db:
        assert db.execute("SELECT count(*) FROM device_guardian_consents").fetchone()[0]==0
        assert db.execute("SELECT count(*) FROM device_guardian_consent_epochs").fetchone()[0]==0
        assert db.execute("SELECT count(*) FROM draft_device_voice_consents").fetchone()[0]==0
        assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0]==0


def test_family_boundary_and_csrf(consent_http):
    http=consent_http
    assert_error(http.get(PATH),401,"AUTH_REQUIRED")
    assert_error(http.get(PATH,headers=guardian_headers(OTHER)),404,"RESOURCE_NOT_FOUND")
    assert_error(http.get(PATH,headers=guardian_headers(ADMIN)),403,"FORBIDDEN")
    assert_error(http.get(PATH,headers=guardian_headers()|{"Authorization":"Bearer fake"}),401,"AUTH_REQUIRED")
    assert_error(http.delete(PATH+"/ask",headers={"Cookie":guardian_headers()["Cookie"]}),
                 403,"CSRF_INVALID")
    assert_error(http.delete(PATH+"/other",headers=guardian_headers()),404,"RESOURCE_NOT_FOUND")
    assert_error(http.get(PATH+"?profileId=2",headers=guardian_headers()),422,"VALIDATION_ERROR")


def test_revoke_independent_and_epoch_retained(consent_http,database):
    http=consent_http
    with closing(connect()) as db,db:
        # Historical unapproved records are deliberately not ACTIVE.
        for op in ("ask","asr"):
            db.execute("INSERT INTO device_guardian_consents VALUES (?,?,?,?,?,?,?)",
                       (1,op,"a"*32,"unapproved","unapproved",database,database+60_000))
    current=assert_data(http.get(PATH,headers=guardian_headers()),200)["capabilities"]
    assert current["ask"]["status"]=="REVIEW_REQUIRED"
    assert current["asr"]["status"]=="REVIEW_REQUIRED"
    for _ in range(2):
        result=assert_data(http.delete(PATH+"/ask",headers=guardian_headers()),200)["capabilities"]
        assert result["ask"]==OFF["ask"] and result["asr"]==current["asr"]
    with closing(connect()) as db,db:
        assert db.execute("SELECT epoch FROM device_guardian_consent_epochs WHERE profile_id=1 AND operation='ask'").fetchone()[0]==2
        db.execute("INSERT INTO device_guardian_consents VALUES (?,?,?,?,?,?,?)",
                   (1,"ask","b"*32,"unapproved","unapproved",database,database+60_000))
        assert db.execute("SELECT epoch FROM device_guardian_consent_epochs WHERE profile_id=1 AND operation='ask'").fetchone()[0]==3
        assert db.execute("PRAGMA foreign_key_check").fetchall()==[]


def test_missing_seal_is_dependency_failure(consent_http):
    with closing(connect()) as db,db:
        db.execute("DELETE FROM device_b_release_state")
    assert_error(consent_http.get(PATH,headers=guardian_headers()),503,"DEPENDENCY_UNAVAILABLE",retryable=True)
