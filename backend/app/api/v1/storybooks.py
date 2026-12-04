"""Read-only bookshelf for guardians and scoped child grants."""

import json
import sqlite3
import time
from functools import cache
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.v1.auth import Principal, authorized_db, error, no_store_response
from app.core.config import ROOT
from app.services.reading_agent import contains_sensitive_story_content
from app.services.story_media import (
    GENERATED_PAGE_LICENSE,
    SEED_COVER_SOURCE_REF,
    is_legacy_published_edition,
    is_team_original_book,
    MediaDependencyError,
    cover_ref_from_manifest,
    editorial_preview_ref,
    ensure_media_dependencies,
    freeze_approval_page_media,
    list_cover_ref,
    page_image_ref_for,
    page_image_ref_from_manifest,
    pin_version_media,
)

router = APIRouter(prefix="/api/v1")
MAX_ID = 9007199254740991
AgeBand = Literal["AGE_3_4", "AGE_4_5", "AGE_5_6"]
AGES = {"AGE_3_4": (3, 4), "AGE_4_5": (4, 5), "AGE_5_6": (5, 6)}
AGE_BANDS_BY_RANGE = {bounds: band for band, bounds in AGES.items()}
AGE_LABELS = {"AGE_3_4": "3～4 岁", "AGE_4_5": "4～5 岁", "AGE_5_6": "5～6 岁"}
SEED_AUTHORS = ROOT / "data" / "seed" / "story_authors.json"


@cache
def seed_authors() -> dict[str, str]:
    try:
        authors = json.loads(SEED_AUTHORS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return authors if isinstance(authors, dict) else {}


def page_object(db: sqlite3.Connection, page_row, *, manifest: dict | None = None) -> dict:
    image_ref = (
        page_image_ref_from_manifest(page_row["version_id"], page_row["page_no"], manifest)
        if manifest is not None
        else page_image_ref_for(db, page_row["version_id"], page_row["page_no"])
    )
    return {
        "pageNumber": page_row["page_no"],
        "text": page_row["body_text"],
        "imageRef": image_ref,
        "defaultNextPageNumber": page_row["default_next_page_number"],
    }


def version_object(db, row, principal: Principal, *, for_review: bool = False):
    pages = db.execute(
        "SELECT * FROM story_pages WHERE version_id = ? ORDER BY page_no", (row["id"],)
    ).fetchall()
    branches = db.execute(
        "SELECT * FROM story_branches WHERE version_id = ? AND (review_status = 'APPROVED' OR ?) ORDER BY id",
        (row["id"], for_review),
    ).fetchall()
    source_type = row["storybook_source_type"] if "storybook_source_type" in row.keys() else (
        db.execute("SELECT source_type FROM storybooks WHERE id = ?", (row["storybook_id"],)).fetchone()["source_type"]
    )
    manifest = pin_version_media(db, row, source_type=source_type, pages=pages)
    page_items = [page_object(db, p, manifest=manifest) for p in pages]
    if for_review:
        for page, item in zip(pages, page_items):
            if item["imageRef"] and page["image_license_note"] == GENERATED_PAGE_LICENSE:
                item["imageSource"] = "AI_GENERATED"
    cover = cover_ref_from_manifest(row["id"], manifest)
    if cover is None and source_type == "ORIGINAL":
        cover = next((page["imageRef"] for page in page_items if page["imageRef"]), None)
    author = (
        seed_authors().get(row["title"])
        if source_type == "LIBRARY" and row["source_ref"] == SEED_COVER_SOURCE_REF
        else None
    )
    data = {
        "storybookId": row["storybook_id"], "storyVersionId": row["id"],
        "versionNumber": row["version_no"], "title": row["title"], "status": row["status"],
        "author": f"{author}（笔名）" if author else None,
        "ageMin": row["age_min"], "ageMax": row["age_max"],
        "ageBand": AGE_BANDS_BY_RANGE.get((row["age_min"], row["age_max"])),
        "coverRef": cover,
        "pages": page_items,
        "branches": [{"branchId": b["id"], "fromPageNumber": b["from_page_no"],
                      "nextPageNumber": b["next_page_no"], "choiceLabel": b["choice_label"],
                      "reviewStatus": b["review_status"]} for b in branches],
    }
    if principal.role == "GUARDIAN" and row["source_session_id"] is not None:
        data["sourceStoryVersionId"] = row["source_version_id"]
        data["continuation"] = {
            "sourceReadingSessionId": row["source_session_id"],
            "sourceStoryVersionId": row["source_version_id"],
            "sourceRevision": row["source_revision"],
            "sourcePageNumber": row["source_page_no"],
            "sourceVisitedPageNumbers": json.loads(row["source_visited_pages_json"]),
            "resumePageNumber": row["resume_page_no"],
        }
    return data


def book_list_object(db, row):
    author = (
        seed_authors().get(row["title"])
        if row["storybook_source_type"] == "LIBRARY" and row["source_ref"] == SEED_COVER_SOURCE_REF
        else None
    )
    return {
        "storybookId": row["storybook_id"], "storyVersionId": row["id"],
        "versionNumber": row["version_no"], "title": row["title"], "status": row["status"],
        "author": f"{author}（笔名）" if author else None,
        "ageMin": row["age_min"], "ageMax": row["age_max"],
        "ageBand": AGE_BANDS_BY_RANGE.get((row["age_min"], row["age_max"])),
        "topics": json.loads(row["topics_json"]),
        "pageCount": row["list_page_count"], "summary": row["list_summary"],
        "coverRef": list_cover_ref(db, row),
    }


class VersionApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    versionNumber: int = Field(ge=1, le=MAX_ID, strict=True)
    reviewedAllBranches: bool = Field(strict=True)
    reviewedPageNumbers: list[Annotated[int, Field(strict=True, ge=1, le=6)]] | None = Field(default=None, max_length=6)
    illustrationReviewToken: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


def workshop_illustration_review(db, owner, version_id):
    return db.execute("""SELECT j.id,j.retry_page,j.page_results_json,e.completed_at,1 AS pending_review,
                         json_extract(e.response_body,'$.data.illustrationReviewToken') AS review_token,
                         json_extract(e.response_body,'$.data.illustration') AS illustration
                         FROM request_executions e LEFT JOIN workshop_generation_jobs j ON e.id=j.id
                         WHERE e.owner_account_id=? AND e.status='SUCCEEDED' AND e.scope_type='STORY_GENERATION'
                         AND json_extract(e.response_body,'$.data.storyVersionId')=?""",
                      (owner, version_id)).fetchone()


class RecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    childProfileId: int = Field(ge=1, le=MAX_ID, strict=True)
    topic: str | None = Field(default=None, min_length=1, max_length=100)
    minutes: int | None = Field(default=None, ge=1, le=30, strict=True)

    @field_validator("topic", mode="before")
    @classmethod
    def clean_topic(cls, value):
        return value.strip() if isinstance(value, str) else value


# PUBLISHED is public to authenticated guardians; private versions require ownership.
# Retired versions are available only as reviewed private originals belonging to the guardian.
VISIBLE = """(v.status = 'PUBLISHED' OR
    (v.status = 'APPROVED_PRIVATE' AND b.owner_guardian_id = ?) OR
    (? AND v.status = 'RETIRED' AND b.source_type = 'ORIGINAL'
       AND b.owner_guardian_id = ? AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL))"""


def admin_story_object(db, version, *, page_details=False, inspect_media=False):
    team_original = is_team_original_book(db, version["storybook_id"])
    pages = []
    manifest = None
    cover_unavailable = False
    legacy = team_original and is_legacy_published_edition(version)
    if version["status"] == "PUBLISHED" or (inspect_media and version["status"] in ("DRAFT", "PENDING_REVIEW", "RETIRED")
                                             and (version["source_ref"] == SEED_COVER_SOURCE_REF or legacy)):
        try:
            manifest = pin_version_media(db, version, source_type="LIBRARY")
        except MediaDependencyError:
            if page_details:
                raise
            cover_unavailable = True
    for row in db.execute("""SELECT page_no,body_text,image_ref,default_next_page_number FROM story_pages
                             WHERE version_id=? ORDER BY page_no""", (version["id"],)):
        page = {"pageNumber": row["page_no"], "text": row["body_text"]}
        if page_details:
            page["defaultNextPageNumber"] = row["default_next_page_number"]
            page["imageRef"] = page_image_ref_from_manifest(version["id"], row["page_no"], manifest) if manifest else None
        if version["status"] in ("DRAFT", "PENDING_REVIEW"):
            page["imageRef"] = editorial_preview_ref(version["id"], row["page_no"], row["image_ref"])
        if inspect_media and team_original and version["status"] in ("PUBLISHED", "WITHDRAWN"):
            page["sourceImageRef"] = row["image_ref"] if editorial_preview_ref(version["id"], row["page_no"], row["image_ref"]) else None
        pages.append(page)
    branches = db.execute("""SELECT id AS branchId, from_page_no AS fromPageNumber, next_page_no AS nextPageNumber,
                            choice_label AS choiceLabel, review_status AS reviewStatus
                            FROM story_branches WHERE version_id=? ORDER BY id""", (version["id"],))
    age = (version["age_min"], version["age_max"])
    return {"isTeamOriginal": team_original,
            **({"isLegacyPublishedEdition": True} if legacy else {}),
            "storybookId": version["storybook_id"], "storyVersionId": version["id"], "versionNumber": version["version_no"],
            "title": version["title"], "status": version["status"], "licenseNote": version["license_note"],
            "ageBand": AGE_BANDS_BY_RANGE.get(age),
            "topics": json.loads(version["topics_json"]), "pages": pages, "branches": [dict(row) for row in branches],
            "pageCount": len(pages), "createdAt": version["created_at"], "reviewedAt": version["reviewed_at"],
            **({"coverUnavailable": True} if cover_unavailable else {}),
            "coverRef": (cover_ref_from_manifest(version["id"], manifest) if manifest else None)
                        or (pages[0].get("imageRef") if pages else None)}


@router.get("/admin/story-versions")
def list_admin_story_versions(request: Request, page: int = Query(default=1, ge=1, le=MAX_ID),
                              page_size: int = Query(default=20, ge=1, le=50, alias="pageSize"),
                              query: str = Query("", max_length=200), topic: str = Query("", max_length=120),
                              age_band: AgeBand | None = Query(None, alias="ageBand"),
                              status: Literal["DRAFT", "PENDING_REVIEW", "PUBLISHED", "RETIRED", "WITHDRAWN", "CHECK_FAILED"] | None = None,
                              version_number: int | None = Query(None, ge=1, le=MAX_ID, alias="versionNumber")):
    """List library versions for editorial review, including drafts and withdrawn versions."""
    try:
        with authorized_db(request, allow_admin=True) as (db, principal, failure):
            if failure:
                return failure
            if principal.role != "ADMIN":
                return error(request, 403, "FORBIDDEN", "仅限内容管理员")
            age_min, age_max = AGES[age_band] if age_band else (None, None)
            versions = db.execute(
                """SELECT v.* FROM story_versions v JOIN storybooks b ON b.id = v.storybook_id
                   WHERE b.source_type = 'LIBRARY' AND instr(lower(v.title),lower(?))
                   AND (? = '' OR EXISTS (SELECT 1 FROM json_each(v.topics_json) WHERE value=?))
                   AND (? IS NULL OR (v.age_min=? AND v.age_max=?)) AND (? IS NULL OR v.status=?)
                   AND (? IS NULL OR v.version_no=?)
                   ORDER BY v.storybook_id, v.version_no DESC LIMIT ? OFFSET ?""",
                (query, topic, topic, age_min, age_min, age_max, status, status, version_number, version_number,
                 page_size, (page - 1) * page_size),
            )
            items = [admin_story_object(db, version) for version in versions]
            return no_store_response(request, {"items": items, "page": page, "pageSize": page_size})
    except (sqlite3.Error, MediaDependencyError):
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "暂时无法读取绘本版本", retryable=True)


@router.get("/storybooks")
def list_storybooks(request: Request, age_band: AgeBand | None = Query(default=None, alias="ageBand"),
                    topic: str | None = Query(default=None, min_length=1, max_length=100),
                    scope: Literal["mine"] | None = None,
                    view: Literal["summary", "full"] | None = None,
                    page: int = Query(default=1, ge=1, le=9007199254740991),
                    page_size: int = Query(default=20, ge=1, le=50, alias="pageSize")):
    try:
        with authorized_db(request) as (db, principal, failure):
            if failure:
                return failure
            if principal.role == "CHILD" and scope == "mine":
                return error(request, 403, "FORBIDDEN", "儿童模式不支持查看个人历史书架")
            conditions = [VISIBLE]
            params = [principal.guardian_id, scope == "mine", principal.guardian_id]
            if principal.role == "CHILD":
                conditions.append("EXISTS (SELECT 1 FROM child_grant_books gb WHERE gb.grant_id = ? AND gb.version_id = v.id)")
                params.append(principal.grant_id)
            if age_band:
                low, high = AGES[age_band]
                conditions.append("v.age_min <= ? AND v.age_max >= ?")
                params.extend((high, low))
            if topic is not None:
                conditions.append("EXISTS (SELECT 1 FROM json_each(v.topics_json) WHERE value = ?)")
                params.append(topic)
            # Avoid exceeding SQLite's signed 64-bit integer range for very large pages.
            offset = min((page - 1) * page_size, 9223372036854775807)
            summary_columns = (
                ", (SELECT count(*) FROM story_pages WHERE version_id = v.id) AS list_page_count"
                ", (SELECT substr(body_text, 1, 120) FROM story_pages WHERE version_id = v.id"
                " ORDER BY page_no LIMIT 1) AS list_summary"
            ) if view == "summary" else ""
            query_started = time.perf_counter()
            rows = db.execute(
                "SELECT v.*, b.source_type AS storybook_source_type" + summary_columns +
                " FROM story_versions v JOIN storybooks b ON b.id = v.storybook_id WHERE "
                + " AND ".join(conditions) + " ORDER BY v.storybook_id, v.version_no DESC LIMIT ? OFFSET ?",
                (*params, page_size, offset),
            ).fetchall()
            query_ms = (time.perf_counter() - query_started) * 1000
            build_started = time.perf_counter()
            ensure_media_dependencies()
            if view == "summary":
                items = [book_list_object(db, row) for row in rows]
            else:
                items = [version_object(db, row, principal) for row in rows]
            request.state.performance = {"sqlite_ms": round(query_ms, 2),
                                         "list_build_ms": round((time.perf_counter() - build_started) * 1000, 2)}
            payload = {"items": items, "page": page, "pageSize": page_size}
            if view == "summary":
                return no_store_response(request, payload)
            return {"data": payload, "requestId": request.state.request_id}
    except (sqlite3.Error, MediaDependencyError):
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "服务暂不可用", retryable=True)


def owned_generation_version(db, guardian_id: int, version_id: int):
    """Versions whose generated content this guardian may still review or replay."""
    return db.execute(
        """SELECT v.*, b.source_type AS storybook_source_type FROM story_versions v
           JOIN storybooks b ON b.id = v.storybook_id
           WHERE v.id = ? AND b.owner_guardian_id = ? AND b.source_type = 'ORIGINAL'
             AND (v.status = 'APPROVED_PRIVATE'
                  OR (v.status = 'RETIRED' AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL)
                  OR (v.status = 'PENDING_REVIEW' AND (v.source_version_id IS NULL OR EXISTS (
                      SELECT 1 FROM story_versions src WHERE src.id = v.source_version_id
                        AND src.storybook_id = v.storybook_id AND src.status <> 'WITHDRAWN'))))""",
        (version_id, guardian_id),
    ).fetchone()


def readable_story_version(db, principal: Principal, version_id: int):
    """Apply the same live content permissions to detail, media, and cached page responses."""
    guardian = principal.guardian_id
    child = principal.role == "CHILD"
    grant_filter = (
        "AND EXISTS (SELECT 1 FROM child_grant_books gb WHERE gb.grant_id = ? AND gb.version_id = v.id) "
        if child else ""
    )
    active_session_filter = (
        "EXISTS (SELECT 1 FROM reading_sessions s WHERE s.version_id = v.id AND s.grant_id = ? "
        "AND s.profile_id = ? AND s.status IN ('CREATED', 'IN_PROGRESS'))"
        if child else
        "EXISTS (SELECT 1 FROM reading_sessions s JOIN child_profiles p ON p.id = s.profile_id "
        "WHERE s.version_id = v.id AND p.guardian_id = ? AND s.status IN ('CREATED', 'IN_PROGRESS'))"
    )
    params = ((version_id, principal.grant_id, guardian, True, guardian, principal.grant_id, principal.profile_id)
              if child else (version_id, guardian, True, guardian, guardian))
    return db.execute(
        "SELECT v.*, b.source_type AS storybook_source_type FROM story_versions v "
        "JOIN storybooks b ON b.id = v.storybook_id "
        f"WHERE v.id = ? {grant_filter}AND (" + VISIBLE +
        " OR (v.status = 'RETIRED' AND v.reviewed_by_id IS NOT NULL AND v.reviewed_at IS NOT NULL "
        f"AND b.source_type = 'LIBRARY' AND {active_session_filter}))",
        params,
    ).fetchone()


@router.get("/story-versions/{version_id}")
def get_story_version(request: Request, version_id: int = Path(ge=1, le=9007199254740991)):
    try:
        with authorized_db(request) as (db, principal, failure):
            if failure:
                return failure
            row = readable_story_version(db, principal, version_id)
            if not row:
                return error(request, 404, "RESOURCE_NOT_FOUND", "绘本不可用")
            return {"data": version_object(db, row, principal), "requestId": request.state.request_id}
    except (sqlite3.Error, MediaDependencyError):
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "服务暂不可用", retryable=True)


@router.post("/recommendations")
def recommend_storybooks(payload: RecommendationRequest, request: Request):
    """API-010: age-band and topic recommendations across accessible current PUBLISHED/APPROVED_PRIVATE versions."""
    try:
        with authorized_db(request, csrf=True, guardian_only=True) as (db, principal, failure):
            if failure:
                return failure
            owner = principal.guardian_id
            profile = db.execute(
                "SELECT id, age_band, interests_json FROM child_profiles WHERE id = ? AND guardian_id = ?",
                (payload.childProfileId, owner),
            ).fetchone()
            if not profile:
                return error(request, 404, "RESOURCE_NOT_FOUND", "儿童档案不可用")
            low, high = AGES[profile["age_band"]]
            conditions = [
                VISIBLE,
                "v.age_min <= ? AND v.age_max >= ?",
                "EXISTS (SELECT 1 FROM story_pages p WHERE p.version_id = v.id AND p.page_no = 1)",
            ]
            params: list[object] = [owner, False, owner, high, low]
            if payload.topic is not None:
                conditions.append("EXISTS (SELECT 1 FROM json_each(v.topics_json) WHERE value = ?)")
                params.append(payload.topic)
            rows = db.execute(
                """SELECT v.id,
                          (SELECT topic.value FROM json_each(v.topics_json) AS topic
                           WHERE topic.value IN (SELECT value FROM json_each(?))
                           ORDER BY topic.key LIMIT 1) AS matched_interest
                   FROM story_versions v JOIN storybooks b ON b.id = v.storybook_id WHERE """
                + " AND ".join(conditions)
                + " ORDER BY matched_interest IS NULL, v.storybook_id, v.version_no DESC LIMIT 10",
                (profile["interests_json"], *params),
            ).fetchall()
            age_label = AGE_LABELS[profile["age_band"]]
            items = []
            for row in rows:
                if payload.topic is not None:
                    reason = f"符合 {age_label} 与主题「{payload.topic}」"
                elif row["matched_interest"] is not None:
                    reason = f"符合 {age_label} 与兴趣「{row['matched_interest']}」"
                else:
                    reason = f"适合 {age_label} 共读"
                items.append({"storyVersionId": row["id"], "reason": reason, "sources": []})
            return {"data": {"items": items}, "requestId": request.state.request_id}
    except sqlite3.Error:
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "服务暂不可用", retryable=True)


def _source_path_matches(db, session, revision: int, prefix: list[int]) -> bool:
    if revision > session["revision"]:
        return False
    if revision == session["revision"]:
        return (session["status"] == "IN_PROGRESS" and session["current_page_no"] == prefix[-1]
                and json.loads(session["visited_pages_json"]) == prefix)

    # Branch choices and continuation starts save the effective path. Ordinary page turns save the new page.
    pages = []
    for event in db.execute(
        """SELECT COALESCE(b.next_page_no, e.page_no) AS page_no,
                  json_extract(e.response_json, '$.data.visitedPageNumbers') AS visited
           FROM interaction_events e LEFT JOIN story_branches b ON b.id = e.branch_id
           WHERE e.session_id = ? AND e.revision_after <= ?
             AND e.event_type IN ('STARTED', 'PAGE_CHANGED', 'BRANCH_CHOSEN')
           ORDER BY e.revision_after, e.id""",
        (session["id"], revision),
    ):
        if event["visited"] is None:
            pages.append(event["page_no"])
        else:
            pages = json.loads(event["visited"])
    return pages == prefix


def _verify_version_for_approval(db, version_row, owner: int) -> str | None:
    """Re-verify structure, safety, license, DAG path bounds (4-6 pages), branch rules and continuation snapshot."""
    title = (version_row["title"] or "").strip()
    if not title or not (version_row["license_note"] or "").strip():
        return "绘本标题或授权说明为空"
    if contains_sensitive_story_content(title):
        return "绘本标题未通过安全检查"
    pages = db.execute(
        "SELECT * FROM story_pages WHERE version_id = ? ORDER BY page_no", (version_row["id"],)
    ).fetchall()
    if not 4 <= len(pages) <= 6:
        return "绘本页数须为 4 至 6 页"
    page_map = {p["page_no"]: p for p in pages}
    if 1 not in page_map:
        return "缺少第 1 页"
    for p in pages:
        body = (p["body_text"] or "").strip()
        if not body:
            return "存在空白正文页面"
        if contains_sensitive_story_content(body):
            return "存在未通过安全检查的页面正文"
        nxt = p["default_next_page_number"]
        if nxt is not None and nxt not in page_map:
            return "存在指向不存在页面的默认下一页"

    branches = db.execute(
        "SELECT * FROM story_branches WHERE version_id = ? ORDER BY id", (version_row["id"],)
    ).fetchall()
    by_from: dict[int, list] = {}
    for b in branches:
        if b["review_status"] == "REJECTED":
            return "存在已驳回的分支选项"
        label = (b["choice_label"] or "").strip()
        if not label or contains_sensitive_story_content(label):
            return "存在空白或未通过安全检查的分支选项"
        by_from.setdefault(b["from_page_no"], []).append(b)
    if version_row["branching"] == 0:
        if branches:
            return "非分支版本不得包含故事分支"
    else:
        if not 1 <= len(by_from) <= 2 or any(
            len({b["next_page_no"] for b in options}) < 2 for options in by_from.values()
        ):
            return "分支版本须包含 1 至 2 个决策节点，每个节点至少有两个不同的后续页"

    reachable: set[int] = set()
    stack: list[tuple[int, set[int], int]] = [(1, {1}, 1)]
    while stack:
        node, path_seen, length = stack.pop()
        reachable.add(node)
        nexts: list[int] = []
        default_next = page_map[node]["default_next_page_number"]
        if default_next is not None:
            nexts.append(default_next)
        for b in by_from.get(node, ()):
            if b["next_page_no"] not in nexts:
                nexts.append(b["next_page_no"])
        if not nexts:
            if not 4 <= length <= 6:
                return "存在不符合 4 至 6 页长度的阅读路径"
            continue
        for nxt in nexts:
            if nxt in path_seen or nxt not in page_map:
                return "绘本阅读路径存在环路或无效跳转"
            stack.append((nxt, path_seen | {nxt}, length + 1))
    if reachable != set(page_map):
        return "存在不可达页面"

    if version_row["source_session_id"] is not None:
        if (version_row["source_version_id"] is None or version_row["source_revision"] is None
                or version_row["source_page_no"] is None or version_row["resume_page_no"] is None
                or version_row["source_visited_pages_json"] is None):
            return "续写版本缺少源会话快照"
        prefix = json.loads(version_row["source_visited_pages_json"])
        if (not isinstance(prefix, list) or not prefix
                or not all(isinstance(pno, int) and not isinstance(pno, bool) and pno >= 1 for pno in prefix)
                or prefix[0] != 1 or prefix[-1] != version_row["source_page_no"]
                or version_row["resume_page_no"] != len(prefix) + 1):
            return "续写前缀或继续页码不合法"
        src = db.execute(
            """SELECT s.id, s.status, s.revision, s.current_page_no, s.visited_pages_json FROM reading_sessions s
               JOIN child_profiles p ON p.id = s.profile_id
               JOIN story_versions sv ON sv.id = s.version_id
               WHERE s.id = ? AND p.guardian_id = ? AND s.version_id = ? AND sv.storybook_id = ?
                 AND s.mode = 'PARENT_CHILD' AND sv.status <> 'WITHDRAWN'""",
            (version_row["source_session_id"], owner, version_row["source_version_id"], version_row["storybook_id"]),
        ).fetchone()
        if not src:
            return "续写源会话与绘本不匹配或不可用"
        source_pages = {p["page_no"]: p for p in db.execute(
            "SELECT page_no, body_text, image_ref, default_next_page_number FROM story_pages WHERE version_id = ?",
            (version_row["source_version_id"],),
        )}
        for carried_page, source_page in enumerate(prefix, start=1):
            if source_page not in source_pages:
                return "续写源版本页面不存在"
            if carried_page not in page_map:
                return "续写前文页码不完整"
            if page_map[carried_page]["body_text"] != source_pages[source_page]["body_text"]:
                return "续写前文正文与源版本不一致"
            if page_map[carried_page]["image_ref"] != source_pages[source_page]["image_ref"]:
                return "续写前文配图与源版本不一致"
        source_branches = {
            (branch["from_page_no"], branch["next_page_no"]) for branch in db.execute(
                "SELECT from_page_no, next_page_no FROM story_branches WHERE version_id = ? AND review_status = 'APPROVED'",
                (version_row["source_version_id"],),
            )
        }
        for start, end in zip(prefix, prefix[1:]):
            if source_pages[start]["default_next_page_number"] != end and (start, end) not in source_branches:
                return "续写前文包含源版本中不可读的跳转"
        if not _source_path_matches(db, src, version_row["source_revision"], prefix):
            return "续写快照与源会话进度不一致"
        for pno in range(1, len(prefix)):
            if page_map[pno]["default_next_page_number"] != pno + 1:
                return "续写前文阅读路径不连续"
        resume_no = version_row["resume_page_no"]
        k = len(prefix)
        k_targets = {b["next_page_no"] for b in by_from.get(k, ())}
        if page_map[k]["default_next_page_number"] is not None:
            k_targets.add(page_map[k]["default_next_page_number"])
        if resume_no not in page_map or resume_no not in k_targets:
            return "续写继续页码不可达"
    return None


@router.post("/story-versions/{version_id}/approvals")
def approve_story_version(payload: VersionApproval, request: Request,
                          version_id: int = Path(ge=1, le=MAX_ID)):
    """API-026: re-verify and privately approve an owned ORIGINAL story version (retiring prior active version)."""
    try:
        with authorized_db(request, write=True, guardian_only=True) as (db, principal, failure):
            if failure:
                return failure
            owner = principal.guardian_id
            row = db.execute(
                """SELECT v.*, b.source_type AS storybook_source_type FROM story_versions v
                   JOIN storybooks b ON b.id = v.storybook_id
                   WHERE v.id = ? AND b.owner_guardian_id = ? AND b.source_type = 'ORIGINAL'""",
                (version_id, owner),
            ).fetchone()
            if not row or row["status"] == "WITHDRAWN":
                return error(request, 404, "RESOURCE_NOT_FOUND", "绘本草稿不可用")
            if not payload.reviewedAllBranches:
                return error(request, 422, "VALIDATION_ERROR", "请先完成全部页面与分支审核")
            if row["status"] != "PENDING_REVIEW" or row["version_no"] != payload.versionNumber:
                return error(request, 409, "SESSION_CONFLICT", "版本状态或版本号已变化")
            workshop = workshop_illustration_review(db, owner, version_id)
            if workshop and workshop["retry_page"]:
                return error(request, 409, "SESSION_CONFLICT", "插画正在更新，请等完成后重新核对")
            if workshop and workshop["illustration"]:
                illustration = json.loads(workshop["illustration"])
                if illustration.get("mode") == "AI" and illustration["status"] != "AI_GENERATED":
                    return error(request, 409, "ILLUSTRATIONS_INCOMPLETE", "还有 AI 插画未完成，请补齐后再审核")
            if workshop and workshop["review_token"] != payload.illustrationReviewToken:
                return error(request, 409, "SESSION_CONFLICT", "插画已更新，请重新打开草稿核对")
            page_receipts = json.loads(workshop["page_results_json"] or "[]") if workshop else []
            if payload.reviewedPageNumbers is not None or any("metadataChecks" in page for page in page_receipts):
                expected = [p[0] for p in db.execute("SELECT page_no FROM story_pages WHERE version_id=? ORDER BY page_no",
                                                      (version_id,))]
                if sorted(payload.reviewedPageNumbers or []) != expected:
                    return error(request, 422, "VALIDATION_ERROR", "请逐页确认本版绘本的全部正文和配图")
            reason = _verify_version_for_approval(db, row, owner)
            if reason is not None:
                return error(request, 422, "VALIDATION_ERROR", reason)
            freeze_approval_page_media(db, row)
            now = int(time.time() * 1000)
            db.execute(
                """UPDATE story_versions SET status = 'RETIRED'
                   WHERE storybook_id = ? AND status IN ('PUBLISHED', 'APPROVED_PRIVATE') AND id <> ?""",
                (row["storybook_id"], version_id),
            )
            db.execute(
                "UPDATE story_branches SET review_status = 'APPROVED' WHERE version_id = ? AND review_status = 'PENDING'",
                (version_id,),
            )
            db.execute(
                """UPDATE story_versions SET status = 'APPROVED_PRIVATE', reviewed_by_id = ?, reviewed_at = ?
                   WHERE id = ? AND status = 'PENDING_REVIEW'""",
                (owner, now, version_id),
            )
            if workshop:
                db.execute("UPDATE workshop_generation_jobs SET retry_specs_json=NULL WHERE id=?", (workshop["id"],))
            updated = db.execute(
                """SELECT v.*, b.source_type AS storybook_source_type FROM story_versions v
                   JOIN storybooks b ON b.id = v.storybook_id WHERE v.id = ?""",
                (version_id,),
            ).fetchone()
            return {"data": version_object(db, updated, principal), "requestId": request.state.request_id}
    except MediaDependencyError:
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "服务暂不可用", retryable=True)
    except sqlite3.Error:
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "服务暂不可用")
