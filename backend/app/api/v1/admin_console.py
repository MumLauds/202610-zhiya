"""Read-only administrator views over operational, identity and authorization metadata."""
import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import re
import sqlite3
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Request
from pydantic import StrictBool

from app.api.v1.admin import EditorialInput, admin_request, record_admin_event
from app.api.v1.auth import authorized_db, error, no_store_response
from app.db.connection import connect
from app.services import illustration_probe
from app.api.v1.storybooks import MAX_ID, AgeBand
from app.config import WORKSHOP_TEXT_TIMEOUT_SECONDS
from app.db import yaya_agent as ledger
from app.db import operational_events as operations
from app.services.operational_receipts import read_receipts
from app.errors import ServiceError
from app.services.image_generation import image_generation_settings
from app.services.story_media import MediaDependencyError, ensure_media_dependencies

router = APIRouter(prefix="/api/v1/admin")
Page = Annotated[int, Query(ge=1, le=MAX_ID)]
PageSize = Annotated[int, Query(ge=1, le=50, alias="pageSize")]
Identifier = Annotated[int, Path(ge=1, le=MAX_ID)]
Guardian = Annotated[int | None, Query(ge=1, le=MAX_ID, alias="guardianId")]
Millis = Annotated[int | None, Query(ge=0, le=MAX_ID)]


def table_exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (name,)).fetchone() is not None


def page_data(rows, page, page_size):
    return {"items": [dict(row) for row in rows], "page": page, "pageSize": page_size}


def offset(page, page_size):
    return (page - 1) * page_size


def model_label(name):
    return name if name and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", name) else None


def service_configuration(request, db):
    state = request.app.state
    model = getattr(state, "model_settings", None)
    yaya = state.yaya_agent.settings
    speech = state.speech_settings
    image = image_generation_settings()
    services = [
        {"name": "G09 知识检索", "type": "LOCAL", "configured": True, "availability": "NOT_CHECKED"},
        {"name": "G10 阅读引导", "type": "LOCAL_AND_TEXT", "configured": bool(model and model.model_configured),
         "mode": "LOCAL_FALLBACK", "availability": "NOT_CHECKED"},
        {"name": "芽芽 Agent 2.0", "type": "TEXT", "configured": bool(yaya.model and yaya.model.model_configured),
         "mode": yaya.mode, "model": model_label(yaya.model.model_name) if yaya.model else None,
         "maxTokens": yaya.model.model_max_tokens if yaya.model else None,
         "timeoutSeconds": yaya.model.model_timeout_seconds if yaya.model else None,
         "concurrency": yaya.concurrency, "availability": "NOT_CHECKED"},
        *[{"name": name, "type": "TEXT", "configured": bool(model and model.model_configured),
           "model": model_label(model.model_name) if model else None,
           "maxTokens": model.output_token_ceiling(use_workshop_illustration_budget=illustrated) if model else None,
           "timeoutSeconds": WORKSHOP_TEXT_TIMEOUT_SECONDS, "availability": "NOT_CHECKED"}
          for name, illustrated in (("原创绘本文本（纯文本）", False), ("原创绘本文本（含插画）", True))],
        {"name": "AI 插画 / Qwen Image", "type": "IMAGE", "configured": image is not None,
         "model": model_label(image.model) if image else None, "availability": illustration_probe.latest_status(db, image)},
        {"name": "语音识别 / ASR", "type": "ASR", "configured": speech.asr_configured,
         "model": model_label(speech.asr_model), "timeoutSeconds": speech.timeout_seconds, "availability": "NOT_CHECKED"},
        {"name": "语音合成 / TTS", "type": "TTS", "configured": speech.tts_configured,
         "model": model_label(speech.tts_model), "timeoutSeconds": speech.timeout_seconds, "availability": "NOT_CHECKED"},
    ]
    return services


AUDIT_FIELDS = """id,admin_id AS adminId,action,resource_type AS resourceType,resource_id AS resourceId,
                  request_id AS requestId,occurred_at AS occurredAt,outcome"""


class IllustrationProbeInput(EditorialInput):
    confirmCharge: StrictBool


@router.post("/illustration-probe")
def probe_illustration(request: Request, payload: IllustrationProbeInput):
    try:
        with authorized_db(request, write=True, allow_admin=True) as (db, principal, failure):
            if failure:
                return failure
            if principal.role != "ADMIN":
                return error(request, 403, "FORBIDDEN", "仅限内容管理员")
            if not payload.confirmCharge:
                return error(request, 422, "VALIDATION_ERROR", "请确认本次单张图片调用可能产生费用")
            settings = image_generation_settings()
            if settings is None:
                return no_store_response(request, {"status": "NOT_CONFIGURED"})
            started = int(time.time())
            if not illustration_probe.reserve(db, settings, started):
                return error(request, 429, "RATE_LIMITED", "每小时最多探测一次")
            record_admin_event(db, request, principal.guardian_id, "PROBE_ILLUSTRATION", "IMAGE_SERVICE", 0)
        status = asyncio.run(illustration_probe.run_probe(settings))
        with closing(connect()) as db, db:
            db.execute("UPDATE illustration_probe SET status=? WHERE id=1 AND started_at=? AND config_hash=?",
                       (status, started, illustration_probe.config_hash(settings)))
        return no_store_response(request, {"status": status})
    except sqlite3.Error:
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "图片探测回执暂不可用")


@router.get("/workshop-diagnostics")
def workshop_diagnostics(
    request: Request,
    request_id: Annotated[str | None, Query(alias="requestId", pattern=r"^[A-Za-z0-9_-]{1,80}$")] = None,
    job_id: Annotated[int | None, Query(alias="jobId", ge=1, le=MAX_ID)] = None,
    storybook_id: Annotated[int | None, Query(alias="storybookId", ge=1, le=MAX_ID)] = None,
    version_id: Annotated[int | None, Query(alias="storyVersionId", ge=1, le=MAX_ID)] = None,
    page: Page = 1, page_size: PageSize = 20,
):
    def read(db, admin_id):
        record_admin_event(db, request, admin_id, "READ_WORKSHOP_DIAGNOSTICS", "WORKSHOP_JOB", job_id or 0)
        rows = db.execute("""SELECT j.id,j.request_id,j.phase,e.status,j.total_pages,j.completed_images,
                             j.image_attempts,j.text_attempts,j.unconfirmed_calls,j.text_diagnostics_json,j.page_results_json,
                             json_extract(e.response_body,'$.data.storybookId') AS book_id,
                             json_extract(e.response_body,'$.data.storyVersionId') AS version_id,
                             json_extract(e.response_body,'$.data.illustration.status') AS illustration_status,
                             json_extract(e.response_body,'$.data.illustration.mode') AS illustration_mode
                             FROM workshop_generation_jobs j JOIN request_executions e ON e.id=j.id
                             WHERE (? IS NULL OR j.request_id=?) AND (? IS NULL OR j.id=?)
                             AND (? IS NULL OR json_extract(e.response_body,'$.data.storybookId')=?)
                             AND (? IS NULL OR json_extract(e.response_body,'$.data.storyVersionId')=?)
                             ORDER BY j.id DESC LIMIT ? OFFSET ?""",
                          (request_id, request_id, job_id, job_id, storybook_id, storybook_id, version_id, version_id,
                           page_size + 1, offset(page, page_size))).fetchall()
        items = []
        for row in rows[:page_size]:
            pages = json.loads(row["page_results_json"])
            usage = [attempt.get("providerImageCount") for item in pages
                     for attempt in (item.get("diagnostic", {}), item.get("retry", {}).get("diagnostic", {}))]
            items.append({"jobId": row["id"], "requestId": row["request_id"], "phase": row["phase"],
                          "status": row["status"], "storybookId": row["book_id"], "storyVersionId": row["version_id"],
                          "totalPages": row["total_pages"], "aiPages": row["completed_images"],
                          "illustrationStatus": row["illustration_status"], "illustrationMode": row["illustration_mode"],
                          "fallbackPages": sum(item["status"] == "FALLBACK" for item in pages) if pages else None,
                          "failedPages": sum(item["status"] in ("FAILED", "UNKNOWN", "FALLBACK") for item in pages) if pages else None,
                          "metadataRepairAttempts": sum(item.get("repairAttempts", 0) for item in pages),
                          "textAttempts": row["text_attempts"], "imageAttempts": row["image_attempts"],
                          "unconfirmedCalls": row["unconfirmed_calls"], "actualCost": None,
                          "confirmedProviderImages": sum(count for count in usage if count is not None)
                          if any(count is not None for count in usage) else None,
                          "text": json.loads(row["text_diagnostics_json"] or "null"), "pages": pages})
        return {"items": items, "page": page, "hasMore": len(rows) > page_size}
    return admin_request(request, read, audit_read=True)


@router.get("/overview")
def overview(request: Request, days: Literal["7", "30"] = "7"):
    def read(db, _admin_id):
        counts = db.execute("""SELECT
            (SELECT count(*) FROM accounts WHERE role='GUARDIAN') AS guardians,
            (SELECT count(*) FROM child_profiles) AS profiles,
            (SELECT count(*) FROM storybooks WHERE source_type='LIBRARY') AS libraryBooks,
            (SELECT count(*) FROM storybooks WHERE source_type='ORIGINAL') AS originalBooks,
            (SELECT count(*) FROM story_versions v JOIN storybooks b ON b.id=v.storybook_id
             WHERE b.source_type='LIBRARY' AND v.status='PENDING_REVIEW') AS pendingReview,
            (SELECT count(*) FROM reading_sessions) AS readingSessions""").fetchone()
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        first = today - timedelta(days=int(days) - 1)
        rows = db.execute("""SELECT strftime('%Y-%m-%d',created_at/1000,'unixepoch') AS day, count(*) AS sessions
                           FROM reading_sessions WHERE created_at>=? AND created_at<? GROUP BY day""",
                          (int(first.timestamp()*1000), int((today + timedelta(days=1)).timestamp()*1000)))
        sessions = {row["day"]: row["sessions"] for row in rows}
        trend = [{"day": day, "sessions": sessions.get(day, 0)}
                 for day in ((first + timedelta(days=i)).date().isoformat() for i in range(int(days)))]
        recent = [dict(row) for row in db.execute(
            f"SELECT {AUDIT_FIELDS} FROM admin_audit_events ORDER BY id DESC LIMIT 6"
        )] if table_exists(db, "admin_audit_events") else None
        return {"counts": dict(counts), "readingTrend": trend, "timezone": "UTC",
                "services": service_configuration(request, db), "recentActivity": recent}
    return admin_request(request, read)


@router.get("/users")
def list_guardians(request: Request, page: Page = 1, pageSize: PageSize = 20,
                   query: str = Query("", max_length=64), since: Millis = None, until: Millis = None):
    def read(db, _admin_id):
        if since is not None and until is not None and since > until:
            raise ServiceError("VALIDATION_ERROR", "注册时间范围无效", 422)
        rows = db.execute("""SELECT * FROM (
             SELECT a.id AS guardianId, substr(a.account,1,1)||'***' AS accountLabel, a.created_at AS createdAt,
             (SELECT count(*) FROM child_profiles WHERE guardian_id=a.id) AS profiles,
             (SELECT count(*) FROM reading_sessions r JOIN child_profiles p ON p.id=r.profile_id
              WHERE p.guardian_id=a.id) AS readingSessions
             FROM accounts a WHERE a.role='GUARDIAN'
           ) WHERE (?='' OR CAST(guardianId AS TEXT)=? OR lower(accountLabel)=lower(?))
           AND (? IS NULL OR createdAt>=?) AND (? IS NULL OR createdAt<?)
           ORDER BY createdAt DESC,guardianId DESC LIMIT ? OFFSET ?""",
                          (query, query, query, since, since, until, until, pageSize, offset(page, pageSize)))
        return page_data(rows, page, pageSize)
    return admin_request(request, read)


@router.get("/child-profiles")
def list_profiles(request: Request, page: Page = 1, pageSize: PageSize = 20, guardian_id: Guardian = None,
                  age_band: AgeBand | None = Query(None, alias="ageBand")):
    def read(db, _admin_id):
        rows = db.execute("""SELECT id AS profileId,guardian_id AS guardianId,age_band AS ageBand,
                             json_array_length(interests_json) AS interestCount,preferred_minutes AS minutes,
                             created_at AS createdAt FROM child_profiles
                             WHERE (? IS NULL OR guardian_id=?) AND (? IS NULL OR age_band=?)
                             ORDER BY id DESC LIMIT ? OFFSET ?""",
                          (guardian_id, guardian_id, age_band, age_band, pageSize, offset(page, pageSize)))
        return page_data(rows, page, pageSize)
    return admin_request(request, read)


def consent_summary(db, profile, settings, now, has_ledger):
    guardian, profile_id = profile["guardianId"], profile["profileId"]
    saved = ledger.input_consent(db, profile_id) if has_ledger else None
    check = ledger.check_consent(saved, now).failure if has_ledger else None
    status = ("UNKNOWN" if not has_ledger else "NOT_GRANTED" if not saved else "EXPIRED" if check == "CONSENT_EXPIRED"
              else "REVIEW_REQUIRED" if check else "ACTIVE")
    return {"guardianId": guardian, "profileId": profile_id, "status": status,
            "grantedAt": saved.get("granted_at") if saved else None, "expiresAt": saved.get("expires_at") if saved else None,
            "checkReason": check, "deploymentEligible": settings.authorizes_model_input(guardian, profile_id),
            "enrolled": settings.enrolls(guardian), "verifiedAt": now}


@router.get("/consents")
def list_consents(request: Request, page: Page = 1, pageSize: PageSize = 20, guardian_id: Guardian = None):
    def read(db, _admin_id):
        rows = db.execute("""SELECT id AS profileId,guardian_id AS guardianId FROM child_profiles
                             WHERE (? IS NULL OR guardian_id=?) ORDER BY id DESC LIMIT ? OFFSET ?""",
                          (guardian_id, guardian_id, pageSize, offset(page, pageSize)))
        now = int(time.time()*1000)
        has_ledger = table_exists(db, "yaya_agent_input_consents")
        settings = request.app.state.yaya_agent.settings
        return {"items": [consent_summary(db, row, settings, now, has_ledger) for row in rows],
                "page": page, "pageSize": pageSize}
    return admin_request(request, read)


@router.get("/consents/{profile_id}")
def inspect_consent(request: Request, profile_id: Identifier):
    def read(db, _admin_id):
        profile = db.execute("SELECT id AS profileId,guardian_id AS guardianId FROM child_profiles WHERE id=?",
                             (profile_id,)).fetchone()
        if profile is None:
            raise ServiceError("RESOURCE_NOT_FOUND", "档案不存在", 404)
        settings = request.app.state.yaya_agent.settings
        now = int(time.time()*1000)
        value = consent_summary(db, profile, settings, now, table_exists(db, "yaya_agent_input_consents"))
        grant = db.execute("""SELECT g.issued_at AS issuedAt,g.expires_at AS expiresAt,g.revoked_at AS revokedAt,
            (SELECT count(*) FROM child_grant_books b WHERE b.grant_id=g.id) AS books
            FROM child_grants g WHERE g.profile_id=? ORDER BY g.issued_at DESC,g.id DESC LIMIT 1""", (profile_id,)).fetchone()
        value["childReadingGrant"] = dict(grant) if grant else None
        value["diagnosis"] = (["GUARDIAN_NOT_ENROLLED"] if not value["enrolled"] else [])
        if not value["deploymentEligible"]:
            value["diagnosis"].append("PROFILE_NOT_AUTHORIZED")
        status = value["status"]
        if status == "REVIEW_REQUIRED":
            value["diagnosis"].append("REVIEW_REQUIRED")
        elif status in ("NOT_GRANTED", "EXPIRED"):
            value["diagnosis"].append("PROFILE_CONSENT_REQUIRED")
        return value
    return admin_request(request, read, audit=("VERIFY", "PROFILE_CONSENT", "profileId"), audit_read=True)


@router.get("/agents")
def agents(request: Request):
    return admin_request(request, lambda db, _admin_id: {"services": service_configuration(request, db),
                         "diagnostics": "AVAILABLE" if table_exists(_db, "operational_events") else "NOT_CONNECTED",
                         "providerUsage": "OBSERVED_ONLY"})


@router.get("/agents/usage")
def agent_usage(request: Request):
    def read(db, _admin_id):
        if not table_exists(db, "yaya_agent_calls"):
            return {"status": "NOT_CONNECTED", "items": []}
        rows = db.execute("""SELECT day,count(*) AS reservations,sum(priced) AS priced,
            sum(CASE WHEN priced=1 THEN ceiling_micros END) AS reservedMicros,
            sum(CASE WHEN priced=1 THEN settled_micros END) AS settledMicros,
            count(*) FILTER (WHERE priced=1 AND settled_micros IS NOT NULL) AS settledCount,
            sum(CASE WHEN priced=1 THEN coalesce(settled_micros, ceiling_micros) END) AS estimatedCostMicros
            FROM yaya_agent_calls GROUP BY day ORDER BY day DESC LIMIT 30""")
        return {"status": "AVAILABLE", "items": [dict(row) for row in rows]}
    return admin_request(request, read)


@router.get("/system/health")
def system_health(request: Request):
    def read(db, _admin_id):
        db.execute("SELECT 1").fetchone()
        media_status = "AVAILABLE"
        try:
            ensure_media_dependencies()
        except MediaDependencyError:
            media_status = "UNAVAILABLE"
        return {"api": "AVAILABLE", "database": "AVAILABLE", "media": media_status,
                "services": service_configuration(request, db),
                "events": "AVAILABLE" if table_exists(db, "operational_events") else "NOT_CONNECTED"}
    return admin_request(request, read)


@router.get("/diagnostics")
def diagnostics(request: Request, page: Page = 1, pageSize: PageSize = 20,
                request_id: str = Query("", max_length=64, alias="requestId"),
                since: Millis = None, until: Millis = None, failures: bool = False):
    def read(db, _admin_id):
        if since is not None and until is not None and since >= until:
            raise ServiceError("VALIDATION_ERROR", "查询结束时间须晚于起始时间", 422)
        params = {"since": max(since or 0, operations.cutoff()), "until": until if until is not None else MAX_ID,
                  "request": request_id, "limit": pageSize, "offset": offset(page, pageSize)}
        where = " WHERE occurred_at >= :since AND occurred_at < :until"
        if request_id:
            where += " AND request_id=:request"
        queries = []
        if table_exists(db, "operational_events"):
            queries.append("""SELECT 'event-' || id id,request_id requestId,occurred_at occurredAt,service,
                outcome,reason,duration_ms durationMs,prompt_tokens promptTokens,completion_tokens completionTokens,
                http_status httpStatus,route,model FROM operational_events""" + where +
                (" AND outcome IN ('FAILED','DENIED','FALLBACK','CANCELLED')" if failures else ""))
        if not failures and table_exists(db, "admin_audit_events"):
            queries.append("""SELECT 'audit-' || id,request_id,occurred_at,'ADMIN_AUDIT',outcome,action,
                NULL,NULL,NULL,NULL,NULL,NULL FROM admin_audit_events""" + where)
        if not queries:
            return {"status": "NOT_CONNECTED", "items": [], "page": page, "pageSize": pageSize}
        # Keep names stable when only the legacy admin audit table is available.
        sql = ("WITH history(id,requestId,occurredAt,service,outcome,reason,durationMs,promptTokens,"
               "completionTokens,httpStatus,route,model) AS (" + " UNION ALL ".join(queries) +
               ") SELECT * FROM history ORDER BY occurredAt DESC,id DESC LIMIT :limit OFFSET :offset")
        return page_data(db.execute(sql, params), page, pageSize)
    return admin_request(request, read)


@router.get("/operations/metrics")
def operational_metrics(request: Request, days: int = Query(7, ge=1, le=30)):
    def read(db, _admin_id):
        if not table_exists(db, "operational_events"):
            return {"status": "NOT_CONNECTED", "items": [], "authorization": [], "illustrations": []}
        since = operations.cutoff(days)
        rows = db.execute("""SELECT service, COUNT(*) attempts, COUNT(*) FILTER (WHERE outcome='OK') succeeded,
            COUNT(*) FILTER (WHERE outcome='FAILED') failed, COUNT(*) FILTER (WHERE outcome='CANCELLED') cancelled,
            COUNT(*) FILTER (WHERE outcome='FALLBACK') fallbacks, sum(prompt_tokens) promptTokens,
            sum(completion_tokens) completionTokens,
            COUNT(*) FILTER (WHERE prompt_tokens IS NOT NULL AND completion_tokens IS NOT NULL) metered,
            count(*) FILTER (WHERE outcome='LOCAL') localTurns
            FROM operational_events WHERE occurred_at>=? AND service<>'HTTP' GROUP BY service ORDER BY service""", (since,))
        auth = db.execute("""SELECT CASE WHEN service='HTTP' THEN 'HTTP_' || http_status ELSE reason END reason,
            COUNT(*) events FROM operational_events WHERE occurred_at>=? AND (outcome='DENIED' OR
            (service='YAYA_TURN' AND reason IN ('PROFILE_NOT_AUTHORIZED','PROFILE_CONSENT_REQUIRED','GUARDIAN_NOT_ENROLLED')))
            GROUP BY 1 ORDER BY events DESC,reason""", (since,))
        # Completed drafts carry a durable illustration receipt, including fallback before an image call.
        illustrations = db.execute("""
            WITH finished AS (
                SELECT json_extract(response_body,'$.data.illustration.status') status,
                       json_extract(response_body,'$.data.illustration.reason') reason
                FROM request_executions WHERE scope_type='STORY_GENERATION' AND status='SUCCEEDED' AND completed_at>=?
            ) SELECT CASE WHEN status IN ('TEMPLATE','NONE','INCOMPLETE','FALLBACK','PARTIAL_FALLBACK','AI_GENERATED') THEN status ELSE 'UNKNOWN' END outcome,
                     CASE WHEN reason IN ('PROVIDER_UNAVAILABLE','CAST_MISMATCH','NOT_CONFIGURED',
                       'ILLUSTRATION_METADATA_INVALID','ILLUSTRATION_SCENE_MISSING','ILLUSTRATION_CAST_MISMATCH',
                       'ILLUSTRATION_ROLE_MISSING','IMAGE_NOT_CONFIGURED','IMAGE_AUTH_FAILED','IMAGE_RATE_LIMITED',
                       'IMAGE_PROVIDER_TIMEOUT','IMAGE_PROVIDER_ERROR','IMAGE_RESULT_INVALID','IMAGE_DOWNLOAD_FAILED',
                       'IMAGE_DECODE_FAILED','IMAGE_STORAGE_FAILED','IMAGE_OUTCOME_UNKNOWN',
                       'ILLUSTRATION_RETRY_UNAVAILABLE') THEN reason END category,
                     COUNT(*) drafts FROM finished GROUP BY 1,2 ORDER BY drafts DESC,outcome,category
        """, (since,))
        return {"status": "AVAILABLE", "days": days, "items": [dict(row) for row in rows],
                "authorization": [dict(row) for row in auth], "illustrations": [dict(row) for row in illustrations]}
    return admin_request(request, read)


@router.get("/system/receipts")
def operational_receipts(request: Request):
    return admin_request(request, lambda _db, _admin: {
        "backups": read_receipts("ZHIYA_ADMIN_BACKUP_RECEIPTS_DIR", backups=True),
        "deployments": read_receipts("ZHIYA_ADMIN_DEPLOYMENT_RECEIPTS_DIR", backups=False),
    })


@router.get("/audit-events")
def audit_events(request: Request, page: Page = 1, pageSize: PageSize = 20,
                 request_id: str = Query("", max_length=64, alias="requestId")):
    def read(db, _admin_id):
        if not table_exists(db, "admin_audit_events"):
            return {"status": "NOT_CONNECTED", "items": [], "page": page, "pageSize": pageSize}
        where = "WHERE request_id=?" if request_id else ""
        filters = (request_id,) if request_id else ()
        rows = db.execute(f"""SELECT {AUDIT_FIELDS} FROM admin_audit_events {where}
                           ORDER BY id DESC LIMIT ? OFFSET ?""", (*filters, pageSize, offset(page, pageSize)))
        return page_data(rows, page, pageSize)
    return admin_request(request, read)
