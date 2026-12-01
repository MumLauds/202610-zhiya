"""Exercise the real history and controlled-media endpoints against a temporary SQLite database."""
import argparse
import json
import logging
import math
import os
import platform
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from PIL import Image
from starlette.testclient import TestClient


def milliseconds(start):
    return (time.perf_counter() - start) * 1000


def quantiles(values):
    ordered = sorted(values)
    return {
        "n": len(values),
        **{name: round(ordered[math.ceil(len(ordered) * p) - 1], 3)
           for name, p in (("p50Ms", .50), ("p95Ms", .95), ("p99Ms", .99))},
    }


def seed(path, session_count):
    from app.services.story_media import pin_database_versions
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executemany("INSERT INTO accounts VALUES(?,?,'unused','GUARDIAN',1)",
                       [(i, f"synthetic-{i}") for i in range(2, 11)])
        db.execute("INSERT INTO accounts VALUES(11,'synthetic-editor','unused','ADMIN',1)")
        # Guardian 1 was registered via the API before fixture insertion.
        db.executemany("""INSERT INTO child_profiles
            (id,guardian_id,age_band,preferred_minutes,created_at,updated_at)
            VALUES(?,?,'AGE_4_5',10,1,1)""", ((i, (i - 1) // 5 + 1) for i in range(1, 51)))
        for i in range(1, 21):
            db.execute("INSERT INTO storybooks VALUES(?,NULL,'LIBRARY',1)", (i,))
            db.execute("""INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,
                age_min,age_max,license_note,status,reviewed_by_id,reviewed_at,created_at,branching)
                VALUES(?,?,1,'合成绘本','[]',3,6,'合成素材','PUBLISHED',11,1,1,0)""", (i, i))
            db.execute("""INSERT INTO story_pages(version_id,page_no,body_text,image_ref,image_license_note)
                       VALUES(?,1,'合成页面','page.png','合成素材')""", (i,))
        db.executemany("""INSERT INTO reading_sessions(profile_id,version_id,current_page_no,mode,status,created_at)
            VALUES(?,?,1,'PARENT_CHILD','CREATED',?)""",
                       ((i % 50 + 1, (i // 50 + i % 50) % 20 + 1, i) for i in range(session_count)))
        pin_database_versions(db, db_path=path)
        db.execute("ANALYZE")


def history(client, page):
    response = client.get("/api/v1/reading-sessions", params={"page": page, "pageSize": 50})
    response.raise_for_status()
    rows = response.json()["data"]["items"]
    if len(rows) != 50:
        raise RuntimeError(f"Expected 50 synthetic sessions on page {page}, received {len(rows)}")
    return rows


def timed(operation, count):
    times = []
    for _ in range(count):
        start = time.perf_counter()
        operation()
        times.append(milliseconds(start))
    return quantiles(times)


def mixed(client, path, readers, iterations):
    barrier = Barrier(readers + 1, timeout=60)

    def read():
        barrier.wait()
        return timed(lambda: history(client, 1), iterations)

    def write():
        waits, holds = [], []
        with closing(sqlite3.connect(path, timeout=5)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            barrier.wait()
            for i in range(iterations):
                start = time.perf_counter()
                db.execute("BEGIN IMMEDIATE")
                acquired = time.perf_counter()
                waits.append((acquired - start) * 1000)
                db.execute("UPDATE child_profiles SET updated_at=? WHERE id=1", (i + 2,))
                db.commit()
                holds.append(milliseconds(acquired))
        return {"lockWait": quantiles(waits), "lockThroughCommit": quantiles(holds)}

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=readers + 1) as pool:
        reader_tasks = [pool.submit(read) for _ in range(readers)]
        writer = pool.submit(write)
        results = [task.result() for task in reader_tasks]
        writes = writer.result()
    elapsed = time.perf_counter() - start
    return {"readerSamples": results, "writer": writes,
            "operationsPerSecond": round((readers + 1) * iterations / elapsed, 2)}


def run(root, session_count, readers, iterations):
    database = root / "benchmark.sqlite3"
    media = root / "images"
    media.mkdir()
    image_path = media / "page.png"
    Image.new("RGB", (512, 512), "#aabb77").save(image_path)
    mapping = root / "cover-mapping.json"
    mapping.write_text("[]", encoding="utf-8")
    os.environ.update(ZHIYA_DB_PATH=str(database), ZHIYA_MEDIA_ROOT=str(media),
                      ZHIYA_COVER_MAPPING_PATH=str(mapping))
    from app.api.v1 import auth
    from app.config import Settings
    from app.main import create_app
    from app.services.yaya_agent_config import YayaSettings
    from app.speech_config import SpeechSettings
    from database.init_db import initialize
    from infra.hk.backup import create_backup, verify_history

    initialize(database)
    app = create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings())
    logging.getLogger("zhiya.http").setLevel(logging.WARNING)
    with TestClient(app, base_url="https://testserver") as client:
        identity = {"account": "synthetic-primary", "password": "benchmark-only-password"}
        client.post("/api/v1/auth/registrations", json=identity).raise_for_status()
        client.post("/api/v1/auth/sessions", json=identity).raise_for_status()
        seed(database, session_count)
        # Keep only the history SELECT. Auth SQL (including synthetic digests) is never retained.
        selects = []
        connect = auth.connect

        def trace_history():
            db = connect()
            db.set_trace_callback(lambda sql: selects.append(sql) if
                                  sql.lstrip().startswith("SELECT s.*, g.expires_at AS grant_expires_at") else None)
            return db

        deep = session_count // 500
        with patch.object(auth, "connect", trace_history):
            first = history(client, 1)
            last = history(client, deep)
        if first[-1]["readingSessionId"] <= last[0]["readingSessionId"] or len(selects) != 2:
            raise RuntimeError("Fixture pages overlapped or the actual history query was not captured")
        with closing(sqlite3.connect(database)) as db:
            plans = [[row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql)] for sql in selects]
            journal = db.execute("PRAGMA journal_mode").fetchone()[0]

        expected = image_path.read_bytes()

        def fetch_media():
            response = client.get("/api/v1/media/asset-1-page-1")
            response.raise_for_status()
            if response.content != expected:
                raise RuntimeError("Controlled media differs from the synthetic image")

        media_start = time.perf_counter()
        fetch_media()
        first_media = milliseconds(media_start)
        result = {
            "environment": {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                            "os": platform.system(), "journal": journal},
            "fixture": {"families": 10, "profiles": 50, "books": 20, "sessions": session_count,
                        "iterations": iterations, "pageSize": 50, "deepPage": deep},
            "history": {"first": timed(lambda: history(client, 1), iterations),
                        "deep": timed(lambda: history(client, deep), iterations), "plans": plans},
            "media": {"bytes": len(expected), "firstMs": round(first_media, 3),
                      "warm": timed(fetch_media, iterations)},
            "mixed": mixed(client, database, readers, iterations),
        }
    start = time.perf_counter()
    backup = create_backup(database)
    copy_ms = milliseconds(start)
    with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as src, \
            closing(sqlite3.connect(root / "restored.sqlite3")) as restored:
        src.backup(restored)
        if restored.execute("SELECT count(*) FROM reading_sessions").fetchone()[0] != session_count:
            raise RuntimeError("Restored session count differs")
    verify_history(root / "restored.sqlite3", database)
    result["databaseRestore"] = {"backupMs": round(copy_ms, 3), "totalVerifiedMs": round(milliseconds(start), 3),
                                 "restoredSessions": session_count}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", type=int, default=100000)
    parser.add_argument("--readers", type=int, default=3)
    parser.add_argument("--iterations", type=int, default=15)
    args = parser.parse_args()
    if args.sessions < 1000 or args.sessions % 500 or not 1 <= args.readers <= 32 or args.iterations < 1:
        parser.error("sessions must be a multiple of 500 >= 1000; readers 1..32; iterations >= 1")
    with TemporaryDirectory(prefix="zhiya-sqlite-benchmark-") as directory:
        print(json.dumps(run(Path(directory), args.sessions, args.readers, args.iterations),
                         ensure_ascii=False, indent=2))
