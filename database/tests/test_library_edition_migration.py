"""The optional edition table can be added twice without rewriting existing stories."""
import sqlite3
from contextlib import closing
from pathlib import Path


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
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
