"""Private SQLite/media recovery on synthetic disks and the normal authorized media route."""
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.services.story_media import pin_database_versions

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra" / "hk"))
from media_backup import DATABASE, PINS, capture, expired_bundles, restore, verified_backup


@pytest.fixture
def source(tmp_path, monkeypatch):
    live = tmp_path / "live.sqlite3"
    media = tmp_path / "media"
    media.mkdir()
    Image.new("RGB", (8, 8), "#d0a14a").save(media / "page.png")
    mapping = tmp_path / "covers.json"
    mapping.write_text("[]", encoding="utf-8")
    configure(monkeypatch, live, media, mapping)
    with closing(sqlite3.connect(live)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript((ROOT / "database" / "schema.sql").read_text(encoding="utf-8"))
    with TestClient(app, base_url="https://testserver") as client:
        assert client.post("/api/v1/auth/registrations", json=LOGIN).status_code == 201
    with closing(sqlite3.connect(live)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO accounts VALUES(2,'test-editor','unused','ADMIN',1)")
        db.execute("""INSERT INTO child_profiles(id,guardian_id,age_band,preferred_minutes,created_at,updated_at)
                      VALUES(1,1,'AGE_4_5',10,1,1)""")
        db.execute("INSERT INTO storybooks VALUES(1,NULL,'LIBRARY',1)")
        db.execute("""INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,age_min,age_max,
            license_note,status,reviewed_by_id,reviewed_at,created_at,branching)
            VALUES(1,1,1,'合成小船','[]',3,6,'合成素材','PUBLISHED',2,1,1,0)""")
        db.execute("""INSERT INTO story_pages(version_id,page_no,body_text,image_ref,image_license_note)
            VALUES(1,1,'合成页面','page.png','合成素材')""")
        pin_database_versions(db, db_path=live)
        db.execute("""INSERT INTO reading_sessions(profile_id,version_id,current_page_no,mode,status,created_at)
            VALUES(1,1,1,'PARENT_CHILD','CREATED',1)""")
    return live, media, mapping


LOGIN = {"account": "backup-test-parent", "password": "test-only-password-2026"}


def configure(monkeypatch, db, media, mapping):
    monkeypatch.setenv("ZHIYA_DB_PATH", str(db))
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(media))
    monkeypatch.setenv("ZHIYA_COVER_MAPPING_PATH", str(mapping))


def test_verified_backup_restores_history_and_original_image(source, tmp_path, monkeypatch):
    destination, receipts = tmp_path / "snapshots", tmp_path / "receipts"
    receipt = verified_backup(*source, destination, receipts)
    assert receipt["status"] == "VERIFIED" and receipt["mediaFiles"] == 2
    assert list(receipts.glob("*.json")) == [receipts / (receipt["snapshotId"] + ".json")]
    assert json.loads(next(receipts.glob("*.json")).read_text()) == receipt
    assert str(tmp_path) not in json.dumps(receipt)
    bundle = destination / receipt["snapshotId"]
    restored = tmp_path / "fresh" / "copy"
    restore(bundle, restored)
    payload = restored / "payload"
    configure(monkeypatch, payload / DATABASE, payload / "media", payload / "cover_mapping.json")
    with TestClient(app, base_url="https://testserver") as client:
        assert client.post("/api/v1/auth/sessions", json=LOGIN).status_code == 201
        history = client.get("/api/v1/reading-sessions")
        assert [r["readingSessionId"] for r in history.json()["data"]["items"]] == [1]
        response = client.get("/api/v1/media/asset-1-page-1")
        assert response.status_code == 200 and response.content == (source[1] / "page.png").read_bytes()
    with pytest.raises(FileExistsError):
        restore(bundle, restored)


def test_changed_blob_blocks_restore_and_preserves_existing_destinations(source, tmp_path):
    bundle = capture(*source, tmp_path / "snapshots")
    blob = next((bundle / "payload" / PINS / "blobs").iterdir())
    blob.write_bytes(b"damaged")
    target = tmp_path / "restored"
    with pytest.raises(ValueError, match="image is missing or has changed"):
        restore(bundle, target)
    assert not target.exists()


def test_missing_legacy_manifest_prevents_verified_receipt(source, tmp_path):
    live = source[0]
    for file in (live.parent / f".{live.name}.media_pins" / "versions").glob("*.json"):
        file.unlink()
    receipts = tmp_path / "receipts"
    with pytest.raises(ValueError, match="original media manifest"):
        verified_backup(*source, tmp_path / "snapshots", receipts)
    assert not receipts.exists()


def test_expired_backup_stays_out_of_restore_and_cleanup_is_scoped(source, tmp_path):
    destination = tmp_path / "snapshots"
    bundle = capture(*source, destination)
    marker = bundle / "manifest.json"
    doc = json.loads(marker.read_text())
    doc["capturedAt"] = "2001-01-01T00:00:00+00:00"
    marker.write_text(json.dumps(doc))
    unrelated = destination / ("0" * 32)
    unrelated.mkdir()
    (unrelated / "manifest.json").write_text(json.dumps(doc))
    assert list(expired_bundles(destination)) == [bundle]
    assert bundle.is_dir() and unrelated.is_dir()
    with pytest.raises(ValueError, match="30-day recovery window"):
        restore(bundle, tmp_path / "outside-window")
