"""Guardian reading history grouped across editions, in the same authorization snapshot."""
import sqlite3
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.api.v1.auth import authorized_db, error, iso_utc
from app.api.v1.reading_sessions import MAX_ID, SESSION_ACCESS
from app.services.story_media import (
    MediaDependencyError, cover_ref_from_manifest, page_image_ref_from_manifest, pin_version_media,
)

router = APIRouter(prefix="/api/v1/reading-history")
Status = Literal["CREATED", "IN_PROGRESS", "FINISHED", "INTERRUPTED"]


class HistoryFilters:
    def __init__(self, childProfileId: int | None = Query(None, ge=1, le=MAX_ID),
                 status: Status | None = None, page: int = Query(1, ge=1, le=MAX_ID),
                 pageSize: int = Query(12, ge=1, le=50)):
        self.profile = childProfileId
        self.status = status
        self.page = page
        self.size = pageSize


# Keep session membership, activity timestamps and continuation page counting identical in all projections.
VISIBLE = """WITH visible AS (
    SELECT s.id, s.version_id, s.profile_id, s.mode, s.status, s.created_at, s.started_at, s.ended_at,
           v.storybook_id, v.version_no, v.title, v.topics_json, p.preferred_minutes,
           MAX(COALESCE(s.ended_at, s.created_at), COALESCE(s.started_at, s.created_at),
               COALESCE((SELECT MAX(e.created_at) FROM interaction_events e WHERE e.session_id=s.id),
                        s.created_at)) AS last_at,
           (SELECT COUNT(*) FROM json_each(s.visited_pages_json) j
            WHERE j.value >= s.start_page_number) AS page_count,
           r.status AS report_status, r.summary
    FROM reading_sessions s JOIN child_profiles p ON p.id=s.profile_id
    JOIN story_versions v ON v.id=s.version_id JOIN storybooks b ON b.id=v.storybook_id
    LEFT JOIN reading_reports r ON r.session_id=s.id
    WHERE p.guardian_id=:owner AND """ + SESSION_ACCESS.replace("?", ":owner") + """
      AND (:profile IS NULL OR s.profile_id=:profile) AND (:status IS NULL OR s.status=:status)
      AND (:book IS NULL OR v.storybook_id=:book) AND instr(lower(v.title),lower(:query))>0
)"""


def summary(db, params):
    totals = dict(db.execute(VISIBLE + """
        SELECT COUNT(*) sessions, COUNT(DISTINCT storybook_id) books, COALESCE(SUM(page_count),0) pages,
               COUNT(*) FILTER (WHERE status='FINISHED') finished,
               COUNT(*) FILTER (WHERE report_status='READY') reports FROM visible""", params).fetchone())
    totals["topics"] = [dict(row) for row in db.execute(VISIBLE + """
        SELECT j.value topic, COUNT(DISTINCT id_session) sessions FROM
          (SELECT id id_session,topics_json FROM visible) JOIN json_each(topics_json) j
        WHERE j.type='text' GROUP BY j.value ORDER BY sessions DESC,j.value""", params)]
    days = db.execute(VISIBLE + """
        SELECT COUNT(*) days, COUNT(*) FILTER (WHERE elapsed >= target*60000) met FROM (
            SELECT SUM(ended_at-started_at) elapsed, preferred_minutes target
            FROM visible WHERE started_at IS NOT NULL AND ended_at>=started_at
            GROUP BY profile_id,date(started_at/1000,'unixepoch','+8 hours'),preferred_minutes
        )""", params).fetchone()
    totals.update(measuredGoalDays=days["days"], goalDaysMet=days["met"])
    return totals


def growth_summary(db, params):
    now = int(time.time() * 1000)
    activity = dict(db.execute(VISIBLE + """
        SELECT COUNT(DISTINCT storybook_id) FILTER (WHERE page_count>0) AS readBooks,
               COUNT(*) FILTER (WHERE status='FINISHED' AND ended_at BETWEEN :week AND :now) AS finishedLast7Days,
               COUNT(*) FILTER (WHERE COALESCE(started_at,last_at) BETWEEN :month AND :now) AS readingLast30Days,
               MAX(last_at) AS lastReadAt
        FROM visible WHERE status<>'CREATED' AND (page_count>0 OR started_at IS NOT NULL)
        """, params | {"now": now, "week": now-7*86400000, "month": now-30*86400000}).fetchone())
    if activity["lastReadAt"] is not None:
        activity["lastReadAt"] = iso_utc(activity["lastReadAt"])
    hour = db.execute(VISIBLE + """
        SELECT CAST(strftime('%H',started_at/1000,'unixepoch','+8 hours') AS INTEGER)/2*2 AS hour
        FROM visible WHERE started_at IS NOT NULL AND status<>'CREATED'
        GROUP BY hour HAVING COUNT(*)>=2 ORDER BY COUNT(*) DESC,hour LIMIT 1
        """, params).fetchone()
    activity["commonStartHour"] = hour["hour"] if hour else None
    activity["statusCounts"] = {row["status"]: row["count"] for row in db.execute(
        VISIBLE + " SELECT status,COUNT(*) AS count FROM visible GROUP BY status", params
    )}
    top = list_books(db, params | {"limit": 3, "offset": 0}, ranking=True)
    add_covers(db, top)
    activity["topBooks"] = top
    return activity


def list_books(db, params, *, ranking=False):
    order = "read_count DESC," if ranking else ""
    eligible = " AND read_count>0" if ranking else ""
    rows = db.execute(VISIBLE + """, ranked AS (
        SELECT *, COUNT(*) OVER (PARTITION BY storybook_id) session_count,
               SUM(page_count) OVER (PARTITION BY storybook_id) total_pages,
               COUNT(*) FILTER (WHERE status='FINISHED') OVER (PARTITION BY storybook_id) finished_count,
               COUNT(*) FILTER (WHERE status='IN_PROGRESS') OVER (PARTITION BY storybook_id) in_progress_count,
               COUNT(*) FILTER (WHERE status<>'CREATED' AND (page_count>0 OR started_at IS NOT NULL))
                   OVER (PARTITION BY storybook_id) read_count,
               ROW_NUMBER() OVER (PARTITION BY storybook_id ORDER BY last_at DESC,id DESC) recent
        FROM visible)
        SELECT * FROM ranked WHERE recent=1""" + eligible + " ORDER BY " + order +
        "last_at DESC,storybook_id DESC LIMIT :limit OFFSET :offset", params)
    return [book_identity(row) | {"sessionCount": row["session_count"], "pageCount": row["total_pages"],
                                 "finishedCount": row["finished_count"], "inProgressCount": row["in_progress_count"],
                                 "readCount": row["read_count"]}
            for row in rows]


def book_identity(row):
    return {"storybookId": row["storybook_id"], "storyVersionId": row["version_id"], "title": row["title"],
            "versionNumber": row["version_no"], "lastReadAt": iso_utc(row["last_at"])}


def add_covers(db, items):
    versions = {item["storyVersionId"] for item in items}
    if not versions:
        return
    placeholders = ",".join("?" for _ in versions)
    rows = db.execute(f"""SELECT v.*, b.source_type FROM story_versions v JOIN storybooks b ON b.id=v.storybook_id
                          WHERE v.id IN ({placeholders})""", tuple(versions))
    covers = {}
    for row in rows:
        version = row["id"]
        try:
            manifest = pin_version_media(db, row, source_type=row["source_type"])
            cover = cover_ref_from_manifest(version, manifest)
            if cover is None and row["source_type"] == "ORIGINAL":
                for number in sorted(map(int, manifest["pages"])):
                    cover = page_image_ref_from_manifest(version, number, manifest)
                    if cover:
                        break
            covers[version] = cover
        except MediaDependencyError:
            # A missing optional cover must not hide the family's persisted reading history.
            covers[version] = None
    for item in items:
        item["coverRef"] = covers[item["storyVersionId"]]


def list_sessions(db, params, *, oldest_first=False):
    direction = "ASC" if oldest_first else "DESC"
    rows = db.execute(VISIBLE + f""" SELECT * FROM visible
        ORDER BY last_at {direction},id {direction} LIMIT :limit OFFSET :offset""", params)
    return [book_identity(row) | {"readingSessionId": row["id"], "childProfileId": row["profile_id"],
            "mode": row["mode"], "status": row["status"], "pageCount": row["page_count"],
            "reportStatus": row["report_status"], "summary": row["summary"],
            "startedAt": iso_utc(row["started_at"]) if row["started_at"] is not None else None,
            "endedAt": iso_utc(row["ended_at"]) if row["ended_at"] is not None else None} for row in rows]


def history(request, response, filters, book=None, *, timeline=False, query="", oldest_first=False, growth=False):
    try:
        with authorized_db(request, guardian_only=True) as (db, principal, failure):
            if failure:
                return failure
            owner = principal.guardian_id
            if filters.profile is not None and not db.execute(
                "SELECT 1 FROM child_profiles WHERE id=? AND guardian_id=?", (filters.profile, owner)
            ).fetchone():
                return error(request, 404, "RESOURCE_NOT_FOUND", "档案不可用")
            params = {"owner": owner, "profile": filters.profile, "status": filters.status, "book": book, "query": query,
                      "limit": filters.size+1, "offset": (filters.page-1)*filters.size}
            is_book_list = book is None and not timeline
            rows = list_books(db, params) if is_book_list else list_sessions(db, params, oldest_first=oldest_first)
            data = {"items": rows[:filters.size], "hasMore": len(rows)>filters.size,
                    "page": filters.page, "pageSize": filters.size}
            add_covers(db, data["items"])
            if is_book_list and filters.page == 1:
                data["summary"] = summary(db, params)
                if growth:
                    data["summary"].update(growth_summary(db, params))
            response.headers["Cache-Control"] = "private, no-store"
            return {"data": data, "requestId": request.state.request_id}
    except sqlite3.Error:
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "阅读历史暂不可用", retryable=True)


@router.get("/books")
def grouped_books(request: Request, response: Response, filters: Annotated[HistoryFilters, Depends()], growth: bool = False):
    return history(request, response, filters, growth=growth)


@router.get("/sessions")
def chronologic_sessions(request: Request, response: Response, filters: Annotated[HistoryFilters, Depends()],
                         query: str = Query("", max_length=120), order: Literal["asc", "desc"] = "desc"):
    return history(request, response, filters, timeline=True, query=query.strip(), oldest_first=order == "asc")


@router.get("/books/{storybook_id}/sessions")
def grouped_sessions(request: Request, response: Response, filters: Annotated[HistoryFilters, Depends()],
                     storybook_id: int = Path(ge=1, le=MAX_ID)):
    return history(request, response, filters, storybook_id)
