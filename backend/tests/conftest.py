import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from app.db import yaya_agent as ledger


@pytest.fixture
def startup_database(tmp_path, monkeypatch):
    path = tmp_path / "startup.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as db:
        db.executescript((Path(__file__).resolve().parents[2] / "database/schema.sql").read_text(encoding="utf-8"))
    return path


@pytest.fixture
def lock_for_business_startup(monkeypatch):
    """Hold the test writer from the first legacy startup hook through the caller's rollback."""
    from app.services import guardian_deletion
    before_serving = guardian_deletion.before_serving

    def arrange(writer):
        def locked_startup():
            writer.execute("BEGIN IMMEDIATE")
            return before_serving()
        monkeypatch.setattr(guardian_deletion, "before_serving", locked_startup)
    return arrange


@pytest.fixture
def seed_yaya_consents():
    """Give synthetic profiles owned, unexpired consents in ledger-only test databases."""
    def seed(path, *guardian_profiles):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE child_profiles (id INTEGER PRIMARY KEY, guardian_id INTEGER NOT NULL)")
            db.executemany("INSERT INTO child_profiles (guardian_id, id) VALUES (?, ?)", guardian_profiles)
        for guardian, profile in guardian_profiles:
            ledger.grant_input_consent(guardian, profile, 4_102_444_800_000,
                                       notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION, now_ms=1)

    return seed
