"""The optional edition table can be added twice without rewriting existing stories."""
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest


def test_edition_migration_preserves_versions():
    database = Path(__file__).resolve().parents[1]
    migration = (database / "migrations/library_edition_reviews.sql").read_text(encoding="utf-8").strip()
    schema = (database / "schema.sql").read_text(encoding="utf-8")
    assert schema.count(migration) == 1
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(schema.replace(migration, ""))
        db.execute("INSERT INTO storybooks(id,source_type,created_at) VALUES(71,'LIBRARY',1)")
        db.execute("""INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,age_min,age_max,
                   license_note,status,created_at,branching) VALUES(87,71,1,'旧故事','[]',3,4,'课程','DRAFT',1,0)""")
        before = db.execute("SELECT * FROM story_versions").fetchall()
        db.executescript(migration)
        db.execute("INSERT INTO library_edition_reviews(version_id,quality_grade) VALUES(87,'B')")
        db.executescript(migration)
        assert db.execute("SELECT version_id,quality_grade FROM library_edition_reviews").fetchall() == [(87, "B")]
        assert db.execute("SELECT * FROM story_versions").fetchall() == before
        for statement in (
            "INSERT INTO library_edition_reviews(version_id) VALUES(88)",
            "UPDATE library_edition_reviews SET quality_grade='Z' WHERE version_id=87",
            "UPDATE library_edition_reviews SET work_stage='PUBLIC' WHERE version_id=87",
            "UPDATE library_edition_reviews SET previous_version_id=87, cover_ref='cover.png' WHERE version_id=87",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

DATABASE = Path(__file__).resolve().parents[1]
DDL = (DATABASE / "migrations/library_edition_reviews.sql").read_text(encoding="utf-8").strip()
SCHEMA = (DATABASE / "schema.sql").read_text(encoding="utf-8")
HISTORY = ("story_versions", "story_pages", "reading_sessions", "reading_reports")


def history(db):
    return [db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall() for table in HISTORY]


@pytest.fixture
def business_db(tmp_path, monkeypatch, request):
    path = tmp_path / "library.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA if getattr(request, "param", False) else SCHEMA.replace(DDL, ""))
        db.executescript("""
            PRAGMA foreign_keys=ON;
            INSERT INTO accounts(id,account,password_hash,role,created_at) VALUES(1,'fixture','unused','GUARDIAN',1);
            INSERT INTO child_profiles(id,guardian_id,age_band,preferred_minutes,created_at,updated_at)
                VALUES(1,1,'AGE_3_4',10,1,1);
        """)
        db.executescript((DATABASE / "tests/fixtures/library_edition_history.sql").read_text(encoding="utf-8"))
    return path


@pytest.mark.parametrize("business_db", [False, True], indirect=True, ids=["legacy", "current-schema"])
def test_real_lifespan_migrates_and_preserves_history(business_db):
    from app.main import create_app
    from fastapi.testclient import TestClient

    with closing(sqlite3.connect(business_db)) as db, db:
        before = history(db)
        assert list(map(len, before)) == [1, 2, 1, 1]
    pins = business_db.with_name(f".{business_db.name}.media_pins")
    snapshot = pins / "blobs" / "fixture.png"
    binding = pins.with_name(pins.name + ".bindings") / "87.sha256"
    for asset in (snapshot, binding):
        asset.parent.mkdir(parents=True)
        asset.write_bytes(b"isolated existing media")
    app = create_app()
    for attempt in range(2):
        with TestClient(app) as client:
            assert client.get("/api/v1/health").status_code == 200
        assert all(asset.read_bytes() == b"isolated existing media" for asset in (snapshot, binding))
        with closing(sqlite3.connect(business_db)) as db, db:
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            assert history(db) == before
            if attempt == 0:
                db.execute("INSERT INTO library_edition_reviews(version_id,quality_grade) VALUES(87,'B')")
                installed = db.execute("PRAGMA schema_version").fetchone()
            else:
                assert db.execute("PRAGMA schema_version").fetchone() == installed
                assert db.execute("SELECT * FROM library_edition_reviews").fetchall() == [
                    (87, None, None, "B", "ASSESSMENT", "")]


def test_transaction_rolls_back_create_on_existing_foreign_key_violation(business_db):
    from app.db.library_edition_migration import migrate
    with closing(sqlite3.connect(business_db)) as db, db:
        db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES(91,1,'fixture','none')")
        before = history(db)
    with pytest.raises(RuntimeError, match="foreign_key_check"):
        migrate()
    with closing(sqlite3.connect(business_db)) as db:
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='library_edition_reviews'").fetchall()
        assert history(db) == before


@pytest.mark.parametrize("before,after", [
    ("cover_ref TEXT", "cover_ref BLOB"), ("review_notes TEXT", "notes TEXT"),
    ("DEFAULT 'ASSESSMENT'", "DEFAULT 'ART'"), ("DEFAULT ''", "DEFAULT ' '"),
    ("'A','B','C'", "'a','B','C'"), ("'ART','REVIEW'", "'ART','OTHER'"),
    ("previous_version_id <> version_id", "previous_version_id = version_id"),
    ("(cover_ref IS NULL)", "(cover_ref IS NOT NULL)"),
    ("previous_version_id INTEGER REFERENCES story_versions(id)", "previous_version_id INTEGER REFERENCES storybooks(id)"),
    (") STRICT;", ");"),
])
def test_lifespan_rejects_schema_drift_without_repairing_it(business_db, before, after):
    from app.main import create_app
    from fastapi.testclient import TestClient
    with closing(sqlite3.connect(business_db)) as db, db:
        db.execute(DDL.replace(before, after))
        original = db.execute("SELECT sql FROM sqlite_schema WHERE name='library_edition_reviews'").fetchone()
    with pytest.raises(RuntimeError, match="incompatible"), TestClient(create_app()):
        pytest.fail("incompatible database reached serving state")
    with closing(sqlite3.connect(business_db)) as db:
        assert db.execute("SELECT sql FROM sqlite_schema WHERE name='library_edition_reviews'").fetchone() == original


def test_wrong_path_or_empty_file_cannot_be_initialized(tmp_path, monkeypatch):
    from app.db.library_edition_migration import migrate
    path = tmp_path / "wrong.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    with pytest.raises(RuntimeError, match="library_edition_reviews"):
        migrate()
    assert not path.exists()
    path.touch()
    with pytest.raises(RuntimeError, match="business schema"):
        migrate()
    assert path.read_bytes() == b""


def test_sqlite_renamed_foreign_key_identifier_survives_restart(business_db):
    from app.db.library_edition_migration import migrate
    migrate()
    with closing(sqlite3.connect(business_db)) as db, db:
        db.execute("INSERT INTO library_edition_reviews(version_id,quality_grade) VALUES(87,'B')")
        db.execute("ALTER TABLE story_versions RENAME TO renamed_story_versions")
        db.execute("ALTER TABLE renamed_story_versions RENAME TO story_versions")
        sql, = db.execute("SELECT sql FROM sqlite_schema WHERE name='library_edition_reviews'").fetchone()
        assert 'REFERENCES "story_versions"' in sql
    before = business_db.read_bytes()
    migrate()
    assert business_db.read_bytes() == before


@pytest.mark.parametrize("installed", [False, True])
def test_read_only_database_cannot_be_migrated(business_db, monkeypatch, installed):
    from app.db import library_edition_migration as migration
    def connect_readonly():
        db = sqlite3.connect(business_db.as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db
    if installed:
        migration.migrate()
    monkeypatch.setattr(migration, "connect", connect_readonly)
    before = business_db.read_bytes()
    with pytest.raises(RuntimeError, match="readonly"):
        migration.migrate()
    assert business_db.read_bytes() == before


def test_verified_schema_is_read_only_and_concurrent_start_is_idempotent(business_db):
    from concurrent.futures import ThreadPoolExecutor
    from app.db.library_edition_migration import migrate
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: migrate(), range(2)))
    before = business_db.read_bytes()
    migrate()
    assert business_db.read_bytes() == before

def test_busy_database_blocks_startup_until_the_migration_can_take_its_lock(business_db):
    from app.main import create_app
    from fastapi.testclient import TestClient

    app = create_app()
    with closing(sqlite3.connect(business_db)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises(RuntimeError, match="database is locked"), TestClient(app):
            pytest.fail("serving before migration acquired its lock")
        assert writer.execute("SELECT name FROM sqlite_schema WHERE name='library_edition_reviews'").fetchone() is None
        writer.rollback()
    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
