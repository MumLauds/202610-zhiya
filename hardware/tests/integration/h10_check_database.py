"""Exercise startup migrations on the historical pre-H10 schema and synthetic rows."""
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
LEGACY_SCHEMA_COMMIT = "a32c103762ddfcad5f7957d88d8149800dd6f50e"
sys.path.insert(0, str(ROOT / "backend"))
from app.services.reading_reports import recover_pending_reports

FIXTURE = """
    INSERT INTO accounts(id,account,password_hash,role,created_at)
        VALUES (1,'migration-fixture','!','GUARDIAN',1),(2,'fixture-reviewer','!','ADMIN',1);
    INSERT INTO auth_sessions(id,account_id,token_digest,expires_at) VALUES (1,1,'fixture',10000);
    INSERT INTO child_profiles(id,guardian_id,age_band,preferred_minutes,created_at,updated_at)
        VALUES (1,1,'AGE_3_4',10,1,1);
    INSERT INTO storybooks(id,source_type,created_at) VALUES (1,'LIBRARY',1);
    INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,age_min,age_max,
        license_note,status,reviewed_by_id,reviewed_at,created_at,branching)
        VALUES (1,1,1,'fixture','[]',3,4,'fixture','PUBLISHED',2,1,1,0);
    INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES (1,1,'fixture','');
    INSERT INTO reading_sessions(id,profile_id,version_id,current_page_no,mode,status,end_reason,revision,
        visited_pages_json,created_at,started_at,ended_at)
        VALUES (1,1,1,1,'PARENT_CHILD','FINISHED','USER_FINISH',2,'[1]',1,1,2);
    INSERT INTO reading_reports(session_id,status,summary,activities_json,updated_at)
        VALUES (1,'READY','fixture report','[]',2);
    INSERT INTO request_executions(id,owner_account_id,scope_type,scope_id,client_request_id,
        request_digest,status,execution_token,started_at,deadline_at)
        VALUES (1,1,'STORY_GENERATION',1,'migration-fixture','fixture','RUNNING','fixture',1,10000);
    INSERT INTO workshop_generation_jobs(id,guardian_session_id,request_id,phase,art_mode,
        draft_json,total_pages,new_page_count,completed_images)
        VALUES (1,1,'migration-fixture','IMAGE','AI','{}',2,2,1);
"""


def main():
    schema = subprocess.check_output(
        ["git", "show", f"{LEGACY_SCHEMA_COMMIT}:database/schema.sql"], cwd=ROOT,
    ).decode("utf-8")
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "legacy.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("PRAGMA foreign_keys=ON;" + schema + FIXTURE)
            assert "retry_page" not in {row[1] for row in db.execute("PRAGMA table_info(workshop_generation_jobs)")}
            assert "details_json" not in {row[1] for row in db.execute("PRAGMA table_info(reading_reports)")}
            assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='device_auth_state'").fetchone()

        with patch.dict(os.environ, {"ZHIYA_DB_PATH": str(path), "ZHIYA_DEVICE_API_ENABLED": "false"}):
            for _ in range(2):
                assert recover_pending_reports(), "combined startup migration did not finish"

        with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(":memory:")) as fresh:
            fresh.executescript((ROOT / "database/schema.sql").read_text(encoding="utf-8"))
            for table in ("workshop_generation_jobs", "reading_reports", "auth_sessions", "device_auth_state"):
                statement = f"PRAGMA table_info({table})"
                assert db.execute(statement).fetchall() == fresh.execute(statement).fetchall(), table
            index = "SELECT sql FROM sqlite_schema WHERE name='idx_workshop_jobs_retry'"
            assert db.execute(index).fetchone() == fresh.execute(index).fetchone()
            assert db.execute("""SELECT phase,art_mode,draft_json,completed_images,text_diagnostics_json,
                page_results_json,retry_specs_json,retry_page FROM workshop_generation_jobs""").fetchone() == (
                    "IMAGE", "AI", "{}", 1, None, "[]", None, None
                )
            assert db.execute("SELECT status,summary,details_json FROM reading_reports").fetchone() == (
                "READY", "fixture report", None
            )
            assert db.execute("SELECT authenticated_at FROM auth_sessions").fetchone() == (None,)
            assert db.execute("SELECT enabled FROM device_auth_state").fetchone() == (0,)
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    print("1 combined migration scenario passed: two recoveries, historical workshop and report retained, "
          "fresh columns/index matched, device gate closed, foreign keys clean.")


if __name__ == "__main__":
    main()
