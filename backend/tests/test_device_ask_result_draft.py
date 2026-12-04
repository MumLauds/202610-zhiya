"""B3b event/receipt and Web isolation; all fixtures are disposable."""
from contextlib import closing
import pytest

from app.db.connection import connect
from app.db import yaya_agent as ledger
from app.services import device_ask_result_draft as result
from app.services.device_auth import DeviceAuthError
from app.services.reading_report_content import report_context
from app.services.voice_access import VoicePrincipal, read_voice_source
from app.errors import ServiceError
from test_device_a2_a3_integration import database, client, guardian_headers
from test_device_ask_draft import authorized, args, SETTINGS, CONFIG, BODY, POLICY
from test_device_ask_execution_draft import execution_db, start, counts, states


@pytest.fixture
def prepared(execution_db):
    with closing(connect()) as db:
        db.executescript(result.RESULT_DDL)
    return execution_db


def complete(prepared,marker,**changes):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return result.commit_simulated_result(db,marker,CONFIG,SETTINGS,**args(prepared,**changes))


def recover(prepared,**changes):
    headers,now=prepared
    with closing(connect()) as db,db:
        db.execute("BEGIN")
        return result.read_simulated_receipt(db,CONFIG,SETTINGS,**(
            {"authorization":headers,"cookies":[],"key":BODY["clientEventId"],"now_ms":now,"policy":POLICY}|changes))


def test_atomic_result_and_readonly_recovery(prepared,client):
    marker=start(prepared)
    saved=complete(prepared,marker)
    assert saved["status"]=="FALLBACK" and saved["revision"]==2
    assert recover(prepared)=={"state":"SUCCEEDED","result":saved}
    assert complete(prepared,marker) is None and counts()==(1,1,1)
    with closing(connect()) as db:
        assert db.execute("SELECT revision FROM reading_sessions WHERE id=1").fetchone()[0]==2
        assert db.execute("SELECT COUNT(*) FROM interaction_events WHERE session_id=1 AND event_type='ASK'").fetchone()[0]==1
        assert db.execute("SELECT COUNT(*) FROM yaya_agent_event_consents").fetchone()[0]==0
    response=client.get("/api/v1/reading-sessions/1",headers=guardian_headers())
    assert response.status_code==200
    item=next(x for x in response.json()["data"]["events"] if x["interactionEventId"]==saved["interactionEventId"])
    assert item["source"]=="DEVICE" and item["inputText"]==BODY["inputText"]
    assert item["outputText"]==saved["outputText"] and "agentReceipt" not in item
    with pytest.raises(ServiceError):
        read_voice_source(VoicePrincipal(1),event_id=saved["interactionEventId"])


def test_rollback_on_result_link_failure(prepared):
    marker=start(prepared)
    with closing(connect()) as db,db:
        db.execute("CREATE TRIGGER fail_result BEFORE INSERT ON draft_ask_results BEGIN SELECT RAISE(ABORT,'fixture'); END")
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        import sqlite3
        with pytest.raises(sqlite3.Error):
            result.commit_simulated_result(db,marker,CONFIG,SETTINGS,**args(prepared))
    assert states(marker)[0]=="DISPATCHED"
    with closing(connect()) as db:
        assert db.execute("SELECT revision FROM reading_sessions WHERE id=1").fetchone()[0]==1
        assert db.execute("SELECT count(*) FROM interaction_events WHERE event_type='ASK'").fetchone()[0]==0


def test_revoke_prevents_write_and_recovery(prepared):
    marker=start(prepared)
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        ledger.revoke_input_consent(1,1,connection=db)
    assert complete(prepared,marker) is None
    assert states(marker)[0]=="FAILED"
    with pytest.raises(DeviceAuthError) as exc:
        recover(prepared)
    assert exc.value.code=="FORBIDDEN"


def test_new_visit_denies_receipt(prepared):
    marker=start(prepared)
    complete(prepared,marker)
    with closing(connect()) as db,db:
        db.execute("UPDATE reading_sessions SET current_page_no=2,revision=3 WHERE id=1")
    with pytest.raises(DeviceAuthError) as exc:
        recover(prepared)
    assert exc.value.code=="RESOURCE_NOT_FOUND"


def test_report_excludes_device_ask(prepared):
    marker=start(prepared)
    complete(prepared,marker)
    with closing(connect()) as db:
        row=db.execute("SELECT * FROM reading_sessions WHERE id=1").fetchone()
        context=report_context(db,row,[1],prepared[1])
        assert "我们一起看看这一页吧" not in repr(context)
        assert "提出了一个问题" not in repr(context)
