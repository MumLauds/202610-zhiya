"""Recoverable SQLite workshop steps. Only the lease owner may checkpoint an outbound call."""

import asyncio
from contextlib import closing, contextmanager
import json
import logging
import time
from types import SimpleNamespace
from uuid import uuid4

from fastapi.responses import JSONResponse

from app.api.v1 import story_generations as stories
from app.api.v1.auth import error
from app.db.operational_events import capture_job_step
from app.db.connection import connect

POLL_SECONDS = 1
LEASE_MS = 120_000  # Each step makes at most one bounded text or image request.
logger = logging.getLogger("zhiya.workshop_jobs")
JOIN = """FROM workshop_generation_jobs j JOIN request_executions e ON e.id=j.id"""
PUBLIC = """j.id,j.phase,j.completed_images,j.new_page_count,j.text_attempts,j.image_attempts,j.unconfirmed_calls,
            j.prompt_tokens,j.completion_tokens,e.status,e.source_reading_session_id,e.owner_account_id,
            CASE WHEN e.status='SUCCEEDED' THEN EXISTS (
                SELECT 1 FROM story_versions v WHERE v.id=json_extract(e.response_body,'$.data.storyVersionId')
                AND v.status='PENDING_REVIEW') ELSE 0 END AS pending_review"""


def millis():
    return time.time_ns() // 1_000_000


@contextmanager
def transaction():
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def summary(row):
    return {"jobId": row["id"], "phase": row["phase"], "status": row["status"],
            "completedImages": row["completed_images"], "newPageCount": row["new_page_count"],
            "sourceReadingSessionId": row["source_reading_session_id"], "reviewable": bool(row["pending_review"]),
            "usage": {"textAttempts": row["text_attempts"], "imageAttempts": row["image_attempts"],
                      "unconfirmedCalls": row["unconfirmed_calls"], "promptTokens": row["prompt_tokens"],
                      "completionTokens": row["completion_tokens"], "actualCost": None}}


def job_receipt(db, request, row, status_code=200):
    data = summary(row)
    if row["status"] == "SUCCEEDED":
        result = json.loads(row["response_body"])["data"]
        version = stories.owned_generation_version(db, row["owner_account_id"], result["storyVersionId"])
        if version is None:
            return error(request, 404, "RESOURCE_NOT_FOUND", "生成的绘本不可用")
        result["status"] = version["status"]
        data["result"] = result
    elif row["status"] in {"FAILED", "UNKNOWN"}:
        data["error"] = json.loads(row["response_body"])["error"]
        data["httpStatus"] = row["response_status"]
    return JSONResponse(status_code=status_code, content={"data": data, "requestId": request.state.request_id})


def existing_receipt(db, request, owner, client_key, digest):
    row = db.execute(f"""SELECT {PUBLIC},e.request_digest,e.response_body,e.response_status {JOIN}
                     WHERE e.owner_account_id=? AND e.client_request_id=?""",
                     (owner, client_key)).fetchone()
    if row is None:
        return None
    if row["request_digest"] != digest:
        return error(request, 409, "IDEMPOTENCY_CONFLICT", "请求标识已用于其他操作")
    return job_receipt(db, request, row, 202 if row["status"] == "RUNNING" else 200)


def claim():
    now = millis()
    available = """SELECT id FROM workshop_generation_jobs WHERE phase<>'DONE' AND lease_until<=?
                   ORDER BY lease_until,id LIMIT 1"""
    with closing(connect()) as db, db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='workshop_generation_jobs'").fetchone():
            return None
        candidate = db.execute(available, (now,)).fetchone()
        if candidate is None:
            return None
        lease = uuid4().hex
        cur = db.execute("""UPDATE workshop_generation_jobs SET lease=?,lease_until=?
                            WHERE id=? AND phase<>'DONE' AND lease_until<=?""",
                         (lease, now + LEASE_MS, candidate["id"], now))
        return (candidate["id"], lease) if cur.rowcount else None


def authorization(db, row, spec, request):
    owner = row["owner_account_id"]
    active = db.execute("""SELECT 1 FROM auth_sessions s JOIN accounts a ON a.id=s.account_id
        WHERE s.id=? AND a.id=? AND a.role='GUARDIAN' AND s.revoked_at IS NULL AND s.expires_at>?""",
                        (row["guardian_session_id"], owner, millis())).fetchone()
    if not active:
        return None, [], error(request, 403, "FORBIDDEN", "本次创作的家长授权已失效")
    if spec.sourceReadingSessionId is None:
        return None, [], None
    source = stories.source_session(db, owner, spec.sourceReadingSessionId)
    if source is None:
        return None, [], error(request, 404, "RESOURCE_NOT_FOUND", "可续写的原创亲子会话不可用")
    if source["status"] != "IN_PROGRESS" or source["revision"] != spec.expectedRevision:
        return None, [], error(request, 409, "CONTINUATION_STALE", "源会话进度已更新")
    prefix = json.loads(source["visited_pages_json"])
    pages = {p["page_no"]: p for p in db.execute("SELECT * FROM story_pages WHERE version_id=?", (source["version_id"],))}
    if not prefix or any(n not in pages for n in prefix) or len(prefix) != row["total_pages"]-row["new_page_count"]:
        return None, [], error(request, 409, "CONTINUATION_STALE", "源会话进度不可用")
    return source, [pages[n] for n in prefix], None


def settle(db, row, response, status, *, unconfirmed=0):
    db.execute("""UPDATE request_executions SET status=?,completed_at=?,response_status=?,response_body=? WHERE id=?""",
               (status, millis(), response.status_code, response.body.decode(), row["id"]))
    db.execute("""UPDATE workshop_generation_jobs SET phase='DONE',payload_json=NULL,draft_json=NULL,
               images_json='[]',lease=NULL,lease_until=0,dispatched=0,unconfirmed_calls=unconfirmed_calls+?
               WHERE id=?""", (unconfirmed, row["id"]))


def finalize(db, row, request, spec, source, carried):
    draft = stories.GeneratedText.model_validate_json(row["draft_json"])
    mode = row["art_mode"]
    images = json.loads(row["images_json"])
    illustration = {"status": "AI_GENERATED" if mode == "AI" else "TEMPLATE"}
    if mode not in ("AI", "TEMPLATE"):
        illustration = {"status": "FALLBACK", "reason": mode}
    db.execute("SAVEPOINT workshop_draft")
    try:
        if mode in ("PROVIDER_UNAVAILABLE", "CAST_MISMATCH"):
            age_band = source["age_band"] if source else spec.ageBand
            images = stories.pin_generation_illustrations(age_band, spec.catalog_topic, row["new_page_count"], len(carried))
        response = stories.save_draft(db, request, spec, row["owner_account_id"], source, carried, row["total_pages"],
                                      row["decision_page"], draft, images, millis(), illustration)
    except stories.MediaDependencyError:
        if not row["finalize_retries"]:
            # Only the local transaction is retried; text and charged image checkpoints survive.
            db.execute("ROLLBACK TO workshop_draft")
            db.execute("RELEASE workshop_draft")
            db.execute("""UPDATE workshop_generation_jobs SET lease=NULL,lease_until=?,finalize_retries=1
                          WHERE id=?""", (millis() + 1000, row["id"]))
            return
        response = error(request, 503, "DEPENDENCY_UNAVAILABLE", "绘本媒体暂不可用")
    if response.status_code != 201:
        db.execute("ROLLBACK TO workshop_draft")
    db.execute("RELEASE workshop_draft")
    settle(db, row, response, "SUCCEEDED" if response.status_code == 201 else "FAILED")


def leased(db, job, lease):
    return db.execute(f"""SELECT j.*,e.owner_account_id {JOIN}
                    WHERE j.id=? AND j.lease=? AND e.status='RUNNING' AND j.lease_until>?""",
                      (job, lease, millis())).fetchone()


def template_fallback(db, job):
    db.execute("""UPDATE workshop_generation_jobs SET phase='FINALIZE',art_mode='PROVIDER_UNAVAILABLE',
               lease=NULL,lease_until=0,dispatched=0,unconfirmed_calls=unconfirmed_calls+1 WHERE id=?""", (job,))


def prepare(app, job, lease):
    with transaction() as db:
        row = leased(db, job, lease)
        if row is None:
            return None
        request = SimpleNamespace(app=app, state=SimpleNamespace(request_id=row["request_id"]))
        spec = stories.StoryCreationSpec.model_validate_json(row["payload_json"])
        source, carried, failure = authorization(db, row, spec, request)
        if failure is not None:
            settle(db, row, failure, "FAILED", unconfirmed=row["dispatched"])
            return None
        if row["dispatched"]:
            # A stopped worker may have been charged. Never send the same call a second time.
            if row["phase"] == "IMAGE":
                template_fallback(db, job)
            else:
                settle(db, row, error(request, 504, "REQUEST_OUTCOME_UNKNOWN", "文字生成结果未知"), "UNKNOWN", unconfirmed=1)
            return None
        if row["phase"] == "FINALIZE":
            finalize(db, row, request, spec, source, carried)
            return None
        text_step = row["phase"] == "TEXT"
        settings = stories.image_generation_settings() if not text_step else None
        if not text_step and settings is None:
            db.execute("""UPDATE workshop_generation_jobs SET phase='FINALIZE',art_mode='PROVIDER_UNAVAILABLE',
                       lease=NULL,lease_until=0 WHERE id=?""", (job,))
            return None
        db.execute("""UPDATE workshop_generation_jobs SET dispatched=1,text_attempts=text_attempts+?,
                      image_attempts=image_attempts+? WHERE id=?""", (int(text_step), int(not text_step), job))

    return request, spec, row, source, carried, settings


async def run_one(app):
    claimed = await asyncio.to_thread(claim)
    if claimed is None:
        return False
    prepared = await asyncio.to_thread(prepare, app, *claimed)
    if prepared is None:
        return True
    request, spec, row, source, carried, settings = prepared
    async with capture_job_step(row["id"], request.state.request_id):
        issue = draft = images = None
        try:
            if row["phase"] == "TEXT":
                draft = await stories.generate_text(request, spec, source, carried, row["total_pages"], row["decision_page"],
                                                   include_illustrations=row["art_mode"] == "AI")
            else:
                draft = stories.GeneratedText.model_validate_json(row["draft_json"])
                index = row["completed_images"]
                images = await stories.generate_story_illustrations(
                    settings, [draft.imageScenes[index]],
                    page_casts=[{name: draft.imageCharacters[name] for name in draft.imageCast[index]}],
                    topic=spec.catalog_topic, scene=spec.scene or "依照本页画面描述")
        except Exception as exc:
            issue = exc
            logger.warning("workshop step failed job=%d phase=%s error=%s", row["id"], row["phase"], type(exc).__name__)

        # Checkpoint a completed paid call before any best-effort diagnostic write.
        await asyncio.to_thread(checkpoint, *claimed, request, draft, images, issue)
    return True

def checkpoint(job, lease, request, draft, images, issue):
    with transaction() as db:
        row = leased(db, job, lease)
        if row is None:
            return
        text_step = row["phase"] == "TEXT"
        if text_step:
            usage = getattr(request.state, "workshop_usage", {})
            db.execute("UPDATE workshop_generation_jobs SET prompt_tokens=?,completion_tokens=? WHERE id=?",
                       (usage.get("prompt_tokens"), usage.get("completion_tokens"), job))
        if issue is not None and not text_step:
            template_fallback(db, job)
        elif isinstance(issue, ValueError):
            settle(db, row, error(request, 422, "VALIDATION_ERROR", "生成内容不符合绘本要求"), "FAILED")
        elif issue is not None:
            settle(db, row, error(request, 504, "REQUEST_OUTCOME_UNKNOWN", "文字生成结果未知"), "UNKNOWN", unconfirmed=1)
        elif text_step:
            mode = "CAST_MISMATCH" if draft._illustration_role_issue else row["art_mode"]
            db.execute("""UPDATE workshop_generation_jobs SET phase=?,art_mode=?,draft_json=?,lease=NULL,
                       lease_until=0,dispatched=0 WHERE id=?""",
                       ("IMAGE" if mode == "AI" else "FINALIZE", mode, draft.model_dump_json(), job))
        else:
            done = row["completed_images"] + 1
            checkpoint = json.loads(row["images_json"]) + images
            db.execute("""UPDATE workshop_generation_jobs SET phase=?,images_json=?,completed_images=?,
                       lease=NULL,lease_until=0,dispatched=0 WHERE id=?""",
                       ("FINALIZE" if done == row["new_page_count"] else "IMAGE", json.dumps(checkpoint), done, job))


async def worker(app):
    while True:
        try:
            if await run_one(app):
                await asyncio.sleep(0)
                continue
        except Exception as exc:
            logger.warning("workshop worker step unavailable error=%s", type(exc).__name__)
        await asyncio.sleep(POLL_SECONDS)
