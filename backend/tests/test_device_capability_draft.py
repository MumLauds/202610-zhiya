"""B6b-1 persistent simulation gate/version and additive migration tests."""
from contextlib import closing
import sqlite3

import pytest

from app.db.connection import connect
from app.db.device_b_migration import migrate_device_b_capabilities
from app.db import yaya_agent as ledger
from app.services.device_auth import DeviceAuthError
from app.services.device_capability_draft import set_simulated_gate, project_simulated_capabilities
from app.services.device_voice_draft import VoicePolicy
from test_device_a2_a3_integration import database, client
from test_device_ask_draft import authorized, SETTINGS, CONFIG, POLICY

VOICE=VoicePolicy(frozenset({"asr","tts"}),"voice-policy-test")
OFF={"ask":"UNAVAILABLE","asr":"UNAVAILABLE","tts":"UNAVAILABLE"}


@pytest.fixture
def prepared(authorized):
    with closing(connect()) as db:
        migrate_device_b_capabilities(db)
    return authorized


def project(prepared,**changes):
    headers,now=prepared
    args=dict(authorization=headers,cookies=[],now_ms=now,ask_policy=POLICY,voice_policy=VOICE)|changes
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return project_simulated_capabilities(db,CONFIG,SETTINGS,**args)


def gate(operation,enabled):
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        set_simulated_gate(db,operation,enabled)


def grant(prepared,operation,generation="voice-one"):
    _,now=prepared
    with closing(connect()) as db,db:
        db.execute("""INSERT INTO draft_device_voice_consents VALUES (?,?,?,?,?,?)
            ON CONFLICT(profile_id,operation) DO UPDATE SET generation=excluded.generation,
            policy_generation=excluded.policy_generation,granted_at=excluded.granted_at,expires_at=excluded.expires_at""",
            (1,operation,generation,VOICE.generation,now,now+120_000))


def test_default_off_idempotent_migration_and_stable_version(prepared):
    first=project(prepared)
    assert first=={"capabilities":OFF,"capabilityRevision":0}
    with closing(connect()) as db:
        migrate_device_b_capabilities(db)
        assert db.execute("SELECT count(*) FROM draft_device_voice_consents").fetchone()[0]==0
        assert db.execute("SELECT revision FROM reading_sessions WHERE id=1").fetchone()[0]==1
        assert db.execute("PRAGMA foreign_key_check").fetchall()==[]
    assert project(prepared)==first


def test_independent_gate_and_hidden_gate_epoch(prepared):
    project(prepared)
    gate("ask",True)
    active=project(prepared)
    assert active["capabilities"]==OFF|{"ask":"AVAILABLE"}
    gate("ask",False)
    gate("ask",True)
    after=project(prepared)
    assert after["capabilities"]==active["capabilities"]
    assert after["capabilityRevision"]==active["capabilityRevision"]+1
    grant(prepared,"tts")
    gate("tts",True)
    current=project(prepared)
    assert current["capabilities"]==OFF|{"ask":"AVAILABLE","tts":"AVAILABLE"}
    with closing(connect()) as db:
        migrate_device_b_capabilities(db)
    assert project(prepared)==current


def test_revoke_regrant_between_polls_and_expiry(prepared):
    gate("ask",True)
    gate("asr",True)
    grant(prepared,"asr")
    before=project(prepared)
    _,now=prepared
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        ledger.revoke_input_consent(1,1,connection=db)
        ledger.grant_input_consent(1,1,now+60_000,notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION,
                                   connection=db,now_ms=now)
        db.execute("DELETE FROM draft_device_voice_consents WHERE profile_id=1 AND operation='asr'")
    grant(prepared,"asr")
    after=project(prepared)
    assert after["capabilities"]==before["capabilities"]
    assert after["capabilityRevision"]==before["capabilityRevision"]+1
    later=project(prepared,now_ms=now+120_000)
    assert later["capabilities"]==OFF
    assert later["capabilityRevision"]==after["capabilityRevision"]+1


def test_voice_same_metadata_regrant_is_detected(prepared):
    gate("asr",True)
    grant(prepared,"asr")
    first=project(prepared)
    with closing(connect()) as db,db:
        db.execute("DELETE FROM draft_device_voice_consents WHERE profile_id=1")
    grant(prepared,"asr")
    assert project(prepared)["capabilityRevision"]==first["capabilityRevision"]+1


def test_corrupt_state_and_no_fake_version(prepared):
    with closing(connect()) as db,db:
        db.execute("DELETE FROM draft_device_b_gate WHERE operation='ask'")
    with pytest.raises(DeviceAuthError) as e:
        project(prepared)
    assert (e.value.status,e.value.code)==(503,"DEPENDENCY_UNAVAILABLE")


def test_pairing_revocation_and_state_cascade(prepared):
    project(prepared)
    with closing(connect()) as db,db:
        db.execute("UPDATE auth_sessions SET revoked_at=1 WHERE id=1")
    with pytest.raises(DeviceAuthError) as e:
        project(prepared)
    assert e.value.status==401
    with closing(connect()) as db,db:
        db.execute("DELETE FROM device_pairings")
        assert db.execute("SELECT count(*) FROM draft_device_capability_state").fetchone()[0]==0
        assert db.execute("PRAGMA foreign_key_check").fetchall()==[]


def test_migration_failure_rolls_back(authorized):
    with closing(connect()) as db,db:
        db.execute("CREATE TABLE draft_device_capability_state(bad INTEGER)")
    with closing(connect()) as db:
        with pytest.raises(sqlite3.Error):
            migrate_device_b_capabilities(db)
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='draft_device_b_gate'").fetchone() is None
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='draft_device_voice_consents'").fetchone() is None
        assert db.execute("SELECT revision FROM reading_sessions WHERE id=1").fetchone()[0]==1
