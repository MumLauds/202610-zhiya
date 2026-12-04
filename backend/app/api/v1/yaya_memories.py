"""Guardian controls for a child's long-term reading memory."""

import sqlite3
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.auth import authorized_db, error, no_store_response
from app.db import yaya_agent, yaya_memory as store
from app.services.yaya_memory import manager
from app.services.yaya_memory.validator import safe_text

router = APIRouter(prefix="/api/v1/child-profiles/{profile_id}")
Id = Annotated[int, Path(ge=1, le=9007199254740991)]
Kind = Literal["INTEREST", "STORY_PREFERENCE", "INTERACTION_PREFERENCE", "SHARED_EXPERIENCE", "OPEN_TOPIC"]
Status = Literal["ACTIVE", "PENDING_REVIEW", "ARCHIVED", "REJECTED"]
HEADERS = {"Cache-Control": "private, no-store"}


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ConsentGrant(Payload):
    confirmed: Literal[True]
    noticeVersion: str = Field(max_length=40)


class SettingsChange(Payload):
    paused: bool


class MemoryChange(Payload):
    expectedRevision: int = Field(ge=0)
    value: str | None = Field(default=None, min_length=1, max_length=60)
    status: Status | None = None


@contextmanager
def owned_db(request, profile_id, *, write=False):
    with authorized_db(request, write=write, guardian_only=True, settle_guardian=False) as (db, principal, failure):
        if failure is not None:
            failure.headers.update(HEADERS)
        elif not db.execute("SELECT 1 FROM child_profiles WHERE id=? AND guardian_id=?",
                            (profile_id, principal.guardian_id)).fetchone():
            failure = error(request, 404, "RESOURCE_NOT_FOUND", "档案不可用", headers=HEADERS)
        yield db, principal, failure


def settings_data(request, db, principal, profile_id, now):
    enabled = request.app.state.yaya_memory_enabled
    agent = yaya_agent.input_consent(db, profile_id)
    eligible = request.app.state.yaya_agent.settings.authorizes_model_input(principal.guardian_id, profile_id)
    agent_ready = eligible and yaya_agent.consent_is_current(agent, now)
    consent = None
    if enabled or store.table_exists(db, "yaya_memory_consents"):
        consent = store.consent(db, profile_id)
    status = "NOT_GRANTED"
    if consent is not None:
        if consent["expires_at"] <= now:
            status = "EXPIRED"
        elif not agent_ready or consent["agent_generation"] != agent["consent_generation"]:
            status = "AGENT_CONSENT_REQUIRED"
        else:
            status = "PAUSED" if consent["paused"] else "ACTIVE"
    return {"enabled": enabled, "deploymentEligible": eligible, "agentConsentReady": agent_ready, "status": status,
            "hasConsent": consent is not None, "noticeVersion": store.NOTICE_VERSION,
            "durationDays": store.DURATION_DAYS, "expiresAt": consent["expires_at"] if consent else None}


def unavailable(request):
    return error(request, 503, "DEPENDENCY_UNAVAILABLE", "芽芽记忆暂不可用", retryable=True, headers=HEADERS)


def disabled(request):
    return error(request, 404, "RESOURCE_NOT_FOUND", "芽芽记忆暂未开放", headers=HEADERS)


def consent_change(request, profile_id, payload=None):
    method = request.method
    try:
        with owned_db(request, profile_id, write=method != "GET") as (db, principal, failure):
            if failure is not None:
                return failure
            now = store.now_ms()
            settings = settings_data(request, db, principal, profile_id, now)
            if method == "GET":
                return no_store_response(request, settings)
            if not settings["enabled"] and method != "DELETE":
                return disabled(request)
            if method == "DELETE" and settings["hasConsent"]:
                store.revoke(db, profile_id)
                store.log_action(db, profile_id, "REVOKE", now)
            if method == "PUT":
                if payload.noticeVersion != store.NOTICE_VERSION:
                    return error(request, 409, "CONSENT_NOTICE_CHANGED", "授权说明已更新", headers=HEADERS)
                if not settings["agentConsentReady"]:
                    return error(request, 409, "AGENT_CONSENT_REQUIRED", "请先确认芽芽智能共读授权", headers=HEADERS)
                store.grant(db, profile_id, yaya_agent.input_consent(db, profile_id), now)
            if method == "PATCH":
                if settings["status"] not in {"ACTIVE", "PAUSED"}:
                    return error(request, 409, "MEMORY_CONSENT_REQUIRED", "请先确认长期记忆授权", headers=HEADERS)
                if payload.paused != (settings["status"] == "PAUSED"):
                    db.execute("UPDATE yaya_memory_consents SET paused=? WHERE profile_id=?", (payload.paused, profile_id))
                    if payload.paused:
                        store.cancel(db, profile_id)
                    store.log_action(db, profile_id, "PAUSE" if payload.paused else "RESUME", now)
            return no_store_response(request, settings_data(request, db, principal, profile_id, now))
    except sqlite3.Error:
        return unavailable(request)


@router.get("/memory-settings")
def read_settings(request: Request, profile_id: Id):
    return consent_change(request, profile_id)


@router.patch("/memory-settings")
def change_settings(request: Request, profile_id: Id, payload: SettingsChange):
    return consent_change(request, profile_id, payload)


@router.put("/memory-consent")
def grant_consent(request: Request, profile_id: Id, payload: ConsentGrant):
    return consent_change(request, profile_id, payload)


@router.delete("/memory-consent")
def revoke_consent(request: Request, profile_id: Id):
    return consent_change(request, profile_id)


def serialize(db, row, now):
    sources = db.execute("""SELECT e.id,e.session_id,e.page_no,e.created_at,v.title FROM yaya_memory_sources c
                             JOIN interaction_events e ON e.id=c.event_id
                             JOIN story_versions v ON v.id=e.version_id
                             WHERE c.memory_id=? ORDER BY e.created_at DESC,e.id DESC LIMIT 6""", (row["id"],))
    status = row["status"]
    if status == "ACTIVE" and row["kind"] == "OPEN_TOPIC" and row["observed_at"] < now - 30 * store.DAY_MS:
        status = "ARCHIVED"
    count = db.execute("SELECT count(*) FROM yaya_memory_sources WHERE memory_id=?", (row["id"],)).fetchone()[0]
    return {"memoryId": row["id"], "type": row["kind"], "status": status, "value": row["value"],
            "revision": row["revision"], "updatedAt": row["updated_at"], "evidenceCount": count,
            "sources": [{"eventId": source["id"], "sessionId": source["session_id"], "pageNumber": source["page_no"],
                         "title": source["title"], "observedAt": source["created_at"]} for source in sources]}


@router.get("/memories")
def list_memories(request: Request, profile_id: Id, type: Kind | None = None,
                  page: int = Query(1, ge=1, le=100000), pageSize: int = Query(20, ge=1, le=50)):
    try:
        with owned_db(request, profile_id) as (db, _, failure):
            if failure is not None:
                return failure
            if not request.app.state.yaya_memory_enabled:
                return disabled(request)
            now = store.now_ms()
            rows = db.execute("""SELECT * FROM yaya_memories WHERE profile_id=? AND (? IS NULL OR kind=?)
                                 ORDER BY updated_at DESC,id DESC LIMIT ? OFFSET ?""",
                              (profile_id, type, type, pageSize + 1, (page-1) * pageSize)).fetchall()
            return no_store_response(request, {"items": [serialize(db, row, now) for row in rows[:pageSize]],
                                               "page": page, "pageSize": pageSize, "hasMore": len(rows) > pageSize})
    except sqlite3.Error:
        return unavailable(request)


@router.patch("/memories/{memory_id}")
def update_memory(request: Request, profile_id: Id, memory_id: Id, payload: MemoryChange):
    try:
        with owned_db(request, profile_id, write=True) as (db, _, failure):
            if failure is not None:
                return failure
            if not request.app.state.yaya_memory_enabled:
                return disabled(request)
            now = store.now_ms()
            row = db.execute("SELECT * FROM yaya_memories WHERE id=? AND profile_id=?", (memory_id, profile_id)).fetchone()
            if row is None:
                return error(request, 404, "RESOURCE_NOT_FOUND", "记忆不可用", headers=HEADERS)
            if payload.value is None and payload.status is None:
                return error(request, 422, "VALIDATION_ERROR", "请填写需要修改的内容或状态", headers=HEADERS)
            if payload.expectedRevision != row["revision"]:
                return error(request, 409, "MEMORY_CONFLICT", "记忆已更新，请刷新后再修改", headers=HEADERS)
            value = row["value"] if payload.value is None else payload.value.strip()
            if payload.value is not None and (row["kind"] == "SHARED_EXPERIENCE" or not safe_text(value)):
                return error(request, 422, "VALIDATION_ERROR", "请使用简短的阅读偏好，勿填写个人信息", headers=HEADERS)
            status = payload.status or row["status"]
            if status == "ACTIVE":
                db.execute("""UPDATE yaya_memories SET status='ARCHIVED', updated_at=?,revision=revision+1
                              WHERE profile_id=? AND kind=? AND key=? AND status='ACTIVE' AND id<>?""",
                           (now, profile_id, row["kind"], row["key"], memory_id))
            db.execute("""UPDATE yaya_memories SET value=?,status=?,corrected=1,updated_at=?,revision=revision+1
                          WHERE id=? AND profile_id=?""", (value, status, now, memory_id, profile_id))
            store.log_action(db, profile_id, "EDIT", now)
            row = db.execute("SELECT * FROM yaya_memories WHERE id=?", (memory_id,)).fetchone()
            return no_store_response(request, serialize(db, row, now))
    except sqlite3.Error:
        return unavailable(request)


@router.delete("/memories/{memory_id}", status_code=204)
def delete_memory(request: Request, profile_id: Id, memory_id: Id):
    try:
        with owned_db(request, profile_id, write=True) as (db, _, failure):
            if failure is not None:
                return failure
            if not request.app.state.yaya_memory_enabled:
                return disabled(request)
            row = db.execute("SELECT * FROM yaya_memories WHERE id=? AND profile_id=?", (memory_id, profile_id)).fetchone()
            if row is not None:
                manager.delete(db, profile_id, row, store.now_ms())
            return Response(status_code=204, headers=HEADERS)
    except sqlite3.Error:
        return unavailable(request)
