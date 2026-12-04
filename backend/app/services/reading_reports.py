"""Reading report lifecycle: fact summary, out-of-transaction generation and startup recovery.

Rules follow common.reportLifecycle in docs/design/api-contract-v0.4.json:
- the first finish stores a PENDING report with facts and any local answer summary;
- generation runs after commit and only moves a report that is still PENDING;
- startup keeps valid local fallback reports and settles other leftover reports as FAILED;
- the service stays unready until startup recovery completes against the active database.
"""

import asyncio
import json
import logging
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from app.core.config import database_path
from app.db.connection import STARTUP_TABLES, connect, database_ready
from app.db.continuation_migration import migrate_continuations
from app.db.device_migration import migrate_devices
from app.db.workshop_migration import migrate_workshop_jobs
from app.services.device_auth import DeviceConfig, reconcile_device_gate
from app.services.reading_agent import answer_is_unsafe, matching_answer_excerpt, page_clauses
from app.services.reading_report_content import ReportContext, SUMMARY_SELECTION_PROMPT, report_context, selected_content

logger = logging.getLogger("zhiya.reports")
MAX_SUMMARY_CHARS = 500
REPORT_SUGGESTIONS = {
    "NONE": "",
    "REVISIT_PAGE": "可以和孩子再看一页已读内容，由孩子自愿选择是否聊一聊。",
    "TALK_ABOUT_STORY": "可以邀请孩子聊聊故事中喜欢的部分，不必要求回答正确。",
    "DRAW_PICTURE": "可以请孩子画一画今天最喜欢的一页，不用要求画得像。",
    "FIND_IN_HOME": "可以和孩子在家里找一找和故事里一样的东西。",
}
_recovery_lock = threading.Lock()
_recovered_paths: set[Path] = set()


def session_read_pages(session) -> list[int]:
    return [page for page in json.loads(session["visited_pages_json"]) if page >= session["start_page_number"]]


def fact_summary(visited_pages: list[int]) -> str:
    pages = list(dict.fromkeys(visited_pages))
    if not pages:
        return "本次共读尚未阅读页面。"
    return "本次共读阅读了第 " + "、".join(str(page) for page in pages) + " 页。"


def answer_based_report(db: sqlite3.Connection, session, visited_pages: list[int]) -> tuple[str, list[dict]] | None:
    """Use one saved answer from this co-reading session. No model receives the answer."""
    pages = list(dict.fromkeys(visited_pages))
    if session["mode"] != "PARENT_CHILD" or not pages:
        return None
    placeholders = ",".join("?" for _ in pages)
    answer = db.execute(
        f"""SELECT e.page_no, e.input_text, p.body_text
            FROM interaction_events e
            JOIN story_pages p ON p.version_id = e.version_id AND p.page_no = e.page_no
            WHERE e.session_id = ? AND e.version_id = ? AND e.page_no IN ({placeholders})
              AND e.event_type = 'ANSWER' AND e.result_status = 'SUCCESS' AND trim(e.input_text) <> ''
            ORDER BY e.id DESC LIMIT 1""",
        (session["id"], session["version_id"], *pages),
    ).fetchone()
    if answer is None or answer_is_unsafe(answer["input_text"]):
        return None

    page = answer["page_no"]
    text = answer["input_text"]
    quote = f"孩子在第 {page} 页的回答：“{text}”。"
    facts = fact_summary(pages)
    if len(facts) + len(quote) > MAX_SUMMARY_CHARS:
        facts = f"本次共读阅读了 {len(pages)} 页。"
    body = answer["body_text"]
    if not body.strip():
        return facts + quote, []
    excerpt = matching_answer_excerpt(body, text)
    prompt = (
        f"一起找到“{excerpt}”对应的画面，请孩子说说哪个细节让自己这么想。"
        if excerpt else "请孩子用自己的话再说说刚才的回答，一起找找画面中的线索。"
    )
    return facts + quote, [{
        "name": "顺着孩子的回答聊一聊",
        "materials": ["本次共读的绘本"],
        "steps": [f"翻回孩子回答过的第 {page} 页。", prompt],
    }]


def report_object(session_id: int, row) -> dict | None:
    if row is None:
        return None
    activities = json.loads(row["activities_json"] or "[]") if row["status"] == "READY" else []
    data = {"readingSessionId": session_id, "summary": row["summary"],
            "activities": activities, "status": row["status"]}
    if row["details_json"]:
        data["details"] = json.loads(row["details_json"])
    return data


def validated_summary(text: str, facts: str, page_texts: list[str]) -> tuple[str, str] | None:
    if not text or len(text) > MAX_SUMMARY_CHARS:
        return None
    try:
        selection = json.loads(text)
    except ValueError:
        return None
    if not isinstance(selection, dict) or set(selection) not in ({"suggestionId"}, {"suggestionId", "storyMoment"}):
        return None
    suggestion_id = selection["suggestionId"]
    if not isinstance(suggestion_id, str) or suggestion_id not in REPORT_SUGGESTIONS:
        return None
    if not any(page.strip() for page in page_texts) and suggestion_id != "NONE":
        return None
    moment = selection.get("storyMoment", "")
    if "storyMoment" in selection and (not isinstance(moment, str) or not 4 <= len(moment) <= 60
            or not any(moment in clause for page in page_texts for clause in page_clauses(page))):
        moment = ""
    summary = facts + (f"我们读到了“{moment}”这一幕。" if moment else "") + REPORT_SUGGESTIONS[suggestion_id]
    return (summary, suggestion_id) if len(summary) <= MAX_SUMMARY_CHARS else None


def report_activity(suggestion_id: str, facts: str) -> dict:
    choose_page = f"{facts}和孩子从刚读过的页面中选一页，翻到那里。"
    if suggestion_id == "DRAW_PICTURE":
        return {"name": "画出故事中的一幕", "materials": ["纸", "彩笔"],
                "steps": [choose_page, "请孩子选一个喜欢的角色或场景，一起把它画下来。",
                          "把画放在绘本旁，请孩子指出自己画的是哪一处。"]}
    if suggestion_id == "FIND_IN_HOME":
        return {"name": "找找故事里的物品", "materials": ["本次共读的绘本", "家中安全的小物品"],
                "steps": [choose_page, "请孩子指一指画面里的物品，一起在家中找形状或颜色相似的东西。",
                          "把找到的物品放在绘本旁，一起看看哪里相似。"]}
    return {"name": "一起演一演", "materials": ["本次共读的绘本"],
            "steps": [choose_page, "各选一个角色，用动作一起演出这一页的情景。",
                      "回到画面，请孩子指出刚才演的是哪一幕。"]}


def _settle(session_id: int, status: str, summary: str | None = None, activities: list[dict] | None = None,
            *, generation_token: str | None = None, details: dict | None = None) -> bool:
    now = int(time.time() * 1000)
    token_clause = (
        " AND EXISTS (SELECT 1 FROM request_executions WHERE session_id = ? AND execution_token = ?)"
        if generation_token is not None else ""
    )
    token_params = (session_id, generation_token) if generation_token is not None else ()
    with closing(connect()) as db, db:
        if status == "READY":
            cursor = db.execute(
                f"""UPDATE reading_reports SET status = 'READY', summary = ?, activities_json = ?,
                   details_json = COALESCE(?, details_json), updated_at = ?
                   WHERE session_id = ? AND status = 'PENDING'{token_clause}""",
                (summary, json.dumps(activities or [], ensure_ascii=False),
                 json.dumps(details, ensure_ascii=False) if details else None, now, session_id, *token_params))
        else:
            cursor = db.execute(
                f"""UPDATE reading_reports SET status = 'FAILED', activities_json = '[]', updated_at = ?
                   WHERE session_id = ? AND status = 'PENDING'{token_clause}""",
                (now, session_id, *token_params))
        return cursor.rowcount == 1


async def generate_report(session_id: int, facts: str, adapter,
                          *, generation_token: str, content: ReportContext,
                          answer_report: tuple[str, list[dict]] | None = None) -> None:
    """Runs after the finish transaction commits. One model attempt at most, no retries."""
    text = ""
    if adapter is not None:
        try:
            from app.schemas.agent import ModelGenerateRequest
            result = await asyncio.wait_for(adapter.generate(ModelGenerateRequest(
                system_prompt=SUMMARY_SELECTION_PROMPT,
                context_text=content.prompt_context(),
                user_input=facts,
                json_object=True,
                timeout_seconds=18,
                max_output_token_budget=256,
            )), timeout=18)
            if result.success:
                text = (result.text or "").strip()
        except Exception:  # model or adapter failure is a definite generation failure
            logger.warning("report_generation_failed session_id=%s", session_id)
            text = ""
    try:
        details = selected_content(text, content)
        if details:
            old_summary, old_activities = answer_report or (facts, [])
            activity = details["familyActivity"]
            activities = list(old_activities)
            if activity:
                activities.append({"name": activity["title"], "materials": activity["materials"], "steps": [activity["description"], *activity["steps"]]})
            _settle(session_id, "READY", old_summary, activities, generation_token=generation_token, details=details)
            return
        has_text = any(page.strip() for page in content.page_texts)
        summary_result = validated_summary(text, answer_report[0] if answer_report else facts, content.page_texts)
        if summary_result is not None:
            summary, suggestion_id = summary_result
            activities = list(answer_report[1]) if answer_report else []
            if has_text and (suggestion_id != "NONE" or not activities):
                activities.append(report_activity(suggestion_id, facts))
            _settle(session_id, "READY", summary, activities, generation_token=generation_token)
        elif answer_report:
            _settle(session_id, "READY", *answer_report, generation_token=generation_token)
        else:
            _settle(session_id, "FAILED", generation_token=generation_token)
    except sqlite3.Error:
        # Left PENDING; startup recovery will settle it to FAILED.
        logger.warning("report_settle_failed session_id=%s", session_id)


def reset_recovery_state() -> None:
    with _recovery_lock:
        _recovered_paths.clear()


def ensure_startup_recovered() -> bool:
    """Settle interrupted reports once per startup without calling the model."""
    target = database_path().resolve()
    with _recovery_lock:
        if target in _recovered_paths:
            return True
        if not database_ready(target, required_tables=STARTUP_TABLES):
            return False
        try:
            with closing(connect(timeout=0.3)) as db, db:
                migrate_continuations(db)
                migrate_devices(db)
                db.execute("BEGIN IMMEDIATE")
                migrate_workshop_jobs(db)
                if not any(row[1] == "details_json" for row in db.execute("PRAGMA table_info(reading_reports)")):
                    db.execute("""ALTER TABLE reading_reports ADD COLUMN details_json TEXT
                        CHECK (details_json IS NULL OR (json_valid(details_json) AND json_type(details_json) = 'object'))""")
                reconcile_device_gate(db, DeviceConfig.from_env(), int(time.time() * 1000))
                db.execute("""CREATE TABLE IF NOT EXISTS admin_write_receipts (
                    admin_id INTEGER NOT NULL REFERENCES accounts(id),
                    request_key TEXT NOT NULL CHECK (length(request_key) BETWEEN 1 AND 64),
                    digest TEXT NOT NULL,
                    response_json TEXT NOT NULL CHECK (json_valid(response_json)),
                    PRIMARY KEY (admin_id, request_key)
                ) STRICT""")
                db.execute("""CREATE TABLE IF NOT EXISTS admin_audit_events (
                    id INTEGER PRIMARY KEY,
                    admin_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    resource_id INTEGER NOT NULL,
                    request_id TEXT NOT NULL,
                    occurred_at INTEGER NOT NULL,
                    outcome TEXT NOT NULL CHECK (outcome = 'SUCCESS')
                ) STRICT""")
                db.execute("CREATE INDEX IF NOT EXISTS idx_admin_audit_request ON admin_audit_events(request_id)")
                now = int(time.time() * 1000)
                db.execute(
                    """UPDATE reading_reports SET status = 'READY', updated_at = ? WHERE status = 'PENDING'
                       AND json_type(activities_json, '$[0].name') = 'text'
                       AND json_type(activities_json, '$[0].materials') = 'array'
                       AND json_type(activities_json, '$[0].steps') = 'array'""", (now,))
                db.execute(
                    """UPDATE reading_reports SET status = 'FAILED', activities_json = '[]', updated_at = ?
                       WHERE status = 'PENDING'""", (now,))
        except sqlite3.Error:
            logger.warning("report_recovery_failed database_unavailable")
            return False
        _recovered_paths.add(target)
        return True


def recover_pending_reports() -> bool:
    """Single-worker startup recovery called by lifespan before readiness."""
    reset_recovery_state()
    return ensure_startup_recovered()


def unsettled_sessions(db, guardian_id: int, grant_id: int | None, now: int):
    """Only inspect sessions in the authenticated family or the narrower child grant."""
    sql = """SELECT s.*, g.expires_at,
                    v.status AS version_status
             FROM child_profiles p
             JOIN reading_sessions s ON s.profile_id = p.id
             JOIN child_grants g ON g.id = s.grant_id
             JOIN story_versions v ON v.id = s.version_id
             WHERE p.guardian_id = ? AND g.revoked_at IS NULL
               AND s.status IN ('CREATED', 'IN_PROGRESS')
               AND (g.expires_at <= ? OR v.status = 'WITHDRAWN')"""
    params = [guardian_id, now]
    if grant_id is not None:
        sql += " AND g.id = ?"
        params.append(grant_id)
    return db.execute(sql, params)


def settle_grant_sessions(db, guardian_id: int, grant_id: int | None, now: int):
    """Called with the write lock held. The caller dispatches jobs only after commit."""
    pending = []
    for row in unsettled_sessions(db, guardian_id, grant_id, now).fetchall():
        sid = row["id"]
        if row["version_status"] == "WITHDRAWN" or row["status"] == "CREATED":
            reason = "CONTENT_WITHDRAWN" if row["version_status"] == "WITHDRAWN" else "GRANT_REVOKED"
            db.execute(
                """UPDATE reading_sessions SET status = 'INTERRUPTED', end_reason = ?,
                   ended_at = ?, revision = revision + 1 WHERE id = ?""",
                (reason, min(now, row["expires_at"]), sid),
            )
            continue
        db.execute(
            """UPDATE reading_sessions
               SET status = 'FINISHED', end_reason = 'TIME_LIMIT', ended_at = ?, revision = revision + 1
               WHERE id = ?""",
            (row["expires_at"], sid),
        )
        visited = session_read_pages(row)
        facts = fact_summary(visited)
        content = report_context(db, row, visited, row["expires_at"])
        inserted = db.execute(
            """INSERT OR IGNORE INTO reading_reports (session_id, status, summary, activities_json, updated_at, details_json)
               VALUES (?, 'PENDING', ?, '[]', ?, ?)""",
            (sid, facts, now, json.dumps(content.fallback(), ensure_ascii=False)),
        )
        if inserted.rowcount != 1:
            continue
        generation_token = str(uuid4())
        db.execute(
            """INSERT INTO request_executions
               (owner_account_id, session_id, scope_type, scope_id, client_request_id, request_digest,
                status, execution_token, started_at, deadline_at, completed_at, response_status, response_body)
               VALUES (?, ?, 'SESSION_EVENT', ?, ?, '__time_limit__', 'SUCCEEDED', ?, ?, ?, ?, 200, '{}')""",
            (
                guardian_id,
                sid,
                sid,
                f"__time_limit__:{sid}:{generation_token[:16]}",
                generation_token,
                now,
                now + 25000,
                now,
            ),
        )
        pending.append((sid, facts, generation_token, content))
    return pending


def queue_deferred_reports(request, pending: list[tuple[int, str, str, ReportContext]]) -> None:
    if request is None or not pending:
        return
    queue = getattr(request.state, "deferred_reports", None)
    if queue is None:
        queue = []
        request.state.deferred_reports = queue
    adapter = getattr(request.app.state, "model_adapter", None)
    for sid, facts, gen_token, content in pending:
        queue.append((generate_report, (sid, facts, adapter), {"generation_token": gen_token, "content": content}))
