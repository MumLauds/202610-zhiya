"""B2 admission tests use the actual A pairing fixture and synthetic consent."""
import json
from contextlib import closing
from dataclasses import replace

import pytest

from app.config import Settings
from app.db import yaya_agent as ledger
from app.db.connection import connect
from app.services.device_ask_draft import SimulationPolicy, inspect_ask, recheck_ask
from app.services.device_auth import DeviceAuthError
from app.services.yaya_agent_config import MODEL, YayaSettings
from test_device_a2_a3_integration import CONFIG, database, client, claim_http


BODY = {"pageNumber":1,"expectedRevision":1,"clientEventId":"b2-test","inputText":"这一页发生了什么？"}
POLICY = SimulationPolicy(True,"test-policy-1")
# These are fabricated credentials, never read from env or passed to a gateway.
SETTINGS = YayaSettings(mode="allowlist",guardians=frozenset({1}),
                        model_input_profiles=frozenset({(1,1)}),
                        model=Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                                       model_api_key="synthetic-not-a-provider-key",model_name=MODEL),
                        ledger_secret="synthetic-ledger-secret-for-tests-only")


@pytest.fixture
def authorized(client, database):
    _, claimed = claim_http(client)
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        for ddl in ledger.SCHEMA:
            db.execute(ddl)
        ledger.pin_new_session(db, SETTINGS, 1, 1)
        now = db.execute("SELECT claimed_at FROM device_pairings WHERE session_id=1 AND status='ACTIVE'").fetchone()[0] + 1
        ledger.grant_input_consent(1,1,now+60_000,notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION,
                                   connection=db,now_ms=now)
        db.execute("UPDATE story_pages SET body_text='小兔在森林里散步。' WHERE version_id=1 AND page_no=1")
    return ["Bearer "+claimed["accessToken"]],now


def args(authorized, **changes):
    headers,now=authorized
    return {"authorization":headers,"cookies":[],"body":BODY,"now_ms":now,"policy":POLICY} | changes


def inspect(authorized, settings=SETTINGS, **changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN")
        return inspect_ask(db,CONFIG,settings,**args(authorized,**changes))


def denied(code, authorized, settings=SETTINGS, **changes):
    with pytest.raises(DeviceAuthError) as exc:
        inspect(authorized,settings,**changes)
    assert exc.value.code==code


def test_admitted_candidate_has_only_book_evidence(authorized):
    candidate=inspect(authorized)
    material=json.loads(candidate.evidence_json)
    assert set(material)=={"currentPage","currentQuotes","currentEvidenceLevel","currentFacts","visitedTimeline"}
    assert material["currentQuotes"]==["小兔在森林里散步。"]
    assert material["visitedTimeline"]==[]
    assert candidate.question==BODY["inputText"] and candidate.arrival_id==1
    assert "synthetic" not in repr(candidate)
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM yaya_agent_calls").fetchone()[0]==0


def test_default_off_and_deployment_denial(authorized):
    denied("FORBIDDEN",authorized,policy=SimulationPolicy())
    denied("FORBIDDEN",authorized,YayaSettings())
    denied("FORBIDDEN",authorized,replace(SETTINGS,model_input_profiles=frozenset()))
    denied("AUTH_REQUIRED",authorized,cookies=["zhiya_session=bad"])
    denied("AUTH_REQUIRED",authorized,authorization=[])


@pytest.mark.parametrize("body",[
    BODY | {"pageNumber":2},
    BODY | {"expectedRevision":0},
])
def test_current_visit_and_revision(authorized,body):
    denied("SESSION_CONFLICT",authorized,body=body)


def test_no_pin_no_admission(authorized):
    with closing(connect()) as db,db:
        db.execute("DELETE FROM yaya_agent_sessions WHERE session_id=1")
    denied("FORBIDDEN",authorized)


def test_consent_expiry_and_regrant(authorized):
    original=inspect(authorized)
    headers,now=authorized
    denied("FORBIDDEN",authorized,now_ms=now+60_000)
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        ledger.revoke_input_consent(1,1,connection=db)
    denied("FORBIDDEN",authorized)
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        ledger.grant_input_consent(1,1,now+60_000,notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION,
                                   connection=db,now_ms=now)
    with closing(connect()) as db,db:
        db.execute("BEGIN")
        with pytest.raises(DeviceAuthError) as exc:
            recheck_ask(db,original,CONFIG,SETTINGS,**args(authorized))
        assert exc.value.code=="SESSION_CONFLICT"


def test_recheck_policy_generation_and_revoked_pairing(authorized):
    original=inspect(authorized)
    with closing(connect()) as db,db:
        db.execute("BEGIN")
        with pytest.raises(DeviceAuthError) as exc:
            recheck_ask(db,original,CONFIG,SETTINGS,**args(authorized,policy=SimulationPolicy(True,"new")))
        assert exc.value.code=="SESSION_CONFLICT"
    with closing(connect()) as db,db:
        db.execute("UPDATE auth_sessions SET revoked_at=1 WHERE id=1")
    denied("AUTH_REQUIRED",authorized)


def test_history_is_not_context(authorized):
    with closing(connect()) as db,db:
        db.execute("""INSERT INTO interaction_events(session_id,version_id,request_key,request_digest,
            response_json,page_no,event_type,result_status,revision_after,created_at,input_text,output_text)
            VALUES (1,1,'private-history','fixture','{}',1,'ASK','SUCCESS',1,1,'PRIVATE_INPUT','PRIVATE_OUTPUT')""")
    candidate=inspect(authorized)
    assert "PRIVATE" not in candidate.evidence_json
    assert "other-page-text" not in candidate.evidence_json


def test_invalid_arrival_and_missing_evidence(authorized):
    with closing(connect()) as db,db:
        db.execute("UPDATE story_pages SET body_text='' WHERE version_id=1 AND page_no=1")
    denied("DEVICE_CONTENT_UNSUPPORTED",authorized)
    with closing(connect()) as db,db:
        db.execute("UPDATE interaction_events SET page_no=2 WHERE id=1")
    denied("SESSION_CONFLICT",authorized)
