"""Release boundary tests: fake keys, disposable SQLite, no supplier sends."""
from contextlib import closing
import sqlite3

import pytest

from app.config import Settings
from app.speech_config import SpeechSettings
from app.main import create_app
from app.services.yaya_agent_config import YayaSettings
from app.services.device_auth import KEY_NAMES, DeviceConfig, disable_device_gate
from app.services.device_pairing import canonical32
from app.db.connection import connect
from app.db.device_release_migration import install_sealed_device_b
from test_device_a2_a3_integration import database, client
from test_device_ask_draft import authorized

PREFIX="/api/v1/devices"


def factory():
    return create_app(Settings(),SpeechSettings(),yaya_settings=YayaSettings())


def test_a_registration_requires_independent_approval(monkeypatch):
    monkeypatch.delenv("ZHIYA_DEVICE_A_RELEASE_APPROVED",raising=False)
    monkeypatch.setenv("ZHIYA_DEVICE_API_ENABLED","true")
    for i,name in enumerate(KEY_NAMES,1):
        monkeypatch.setenv(name,canonical32(bytes([i])*32))
    assert DeviceConfig.from_env().usable
    assert PREFIX+"/me/assignment" not in factory().openapi()["paths"]
    monkeypatch.setenv("ZHIYA_DEVICE_A_RELEASE_APPROVED","TRUE")
    assert PREFIX+"/me/assignment" not in factory().openapi()["paths"]
    monkeypatch.setenv("ZHIYA_DEVICE_A_RELEASE_APPROVED","true")
    app=factory()
    paths=app.openapi()["paths"]
    assert PREFIX+"/me/assignment" in paths
    for suffix in ("/me/questions","/me/voice/transcriptions","/me/voice/syntheses","/me/paid-operations/{operation}"):
        assert PREFIX+suffix not in paths
    monkeypatch.delenv(KEY_NAMES[0])
    assert PREFIX+"/me/assignment" not in factory().openapi()["paths"]


@pytest.fixture
def closed_database(authorized):
    _,now=authorized
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        disable_device_gate(db,now)
    return authorized


def test_sealed_migration_is_atomic_idempotent_and_no_grants(closed_database):
    with closing(connect()) as db:
        for _ in range(2):
            install_sealed_device_b(db)
            assert tuple(db.execute("SELECT schema_version,outbound_enabled FROM device_b_release_state").fetchone())==(1,0)
            assert [tuple(row) for row in db.execute("SELECT operation,enabled,epoch FROM draft_device_b_gate ORDER BY operation")]==[
                ("ask",0,0),("asr",0,0),("tts",0,0)]
            assert db.execute("SELECT count(*) FROM draft_device_voice_consents").fetchone()[0]==0
            assert db.execute("SELECT count(*) FROM draft_device_paid_receipts").fetchone()[0]==0
            assert db.execute("PRAGMA foreign_key_check").fetchall()==[]
        with pytest.raises(sqlite3.IntegrityError):
            with db:
                db.execute("UPDATE device_b_release_state SET outbound_enabled=1")
        assert db.execute("SELECT enabled FROM device_auth_state").fetchone()[0]==0
        assert db.execute("SELECT revision FROM reading_sessions WHERE id=1").fetchone()[0]==1


def test_refuse_open_gate(authorized):
    with closing(connect()) as db:
        with pytest.raises(sqlite3.Error):
            install_sealed_device_b(db)
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='device_b_release_state'").fetchone() is None


def test_receipt_failure_rolls_back_capability_install(closed_database):
    with closing(connect()) as db,db:
        db.execute("CREATE TABLE draft_device_paid_receipts(bad INTEGER)")
    with closing(connect()) as db:
        with pytest.raises(sqlite3.Error):
            install_sealed_device_b(db)
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='draft_device_b_gate'").fetchone() is None
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='device_b_release_state'").fetchone() is None


def test_refuse_simulated_grants(closed_database):
    from app.db.device_b_migration import migrate_device_b_capabilities
    from app.services.device_capability_draft import set_simulated_gate
    with closing(connect()) as db:
        migrate_device_b_capabilities(db)
        with db:
            db.execute("BEGIN IMMEDIATE")
            set_simulated_gate(db,"asr",True)
            set_simulated_gate(db,"asr",False)
        with pytest.raises(sqlite3.Error):
            install_sealed_device_b(db)
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='device_b_release_state'").fetchone() is None
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='draft_device_paid_receipts'").fetchone() is None
