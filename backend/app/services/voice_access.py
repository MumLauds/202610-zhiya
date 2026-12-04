"""Read-only voice authorization against the existing schema; authentication is supplied by G07."""

import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from typing import Protocol

from fastapi import Request

from app.core.config import database_path
from app.errors import ServiceError


@dataclass(frozen=True)
class VoicePrincipal:
    guardian_id: int
    child_grant_id: int | None = None


class VoiceAuthenticator(Protocol):
    async def authenticate(self, request: Request, *, write: bool) -> VoicePrincipal:
        """Verify the live server cookie, expiry/revocation, role and CSRF on writes."""
        ...


class UnconfiguredVoiceAuthenticator:
    async def authenticate(self, request: Request, *, write: bool) -> VoicePrincipal:
        raise ServiceError("VOICE_AUTH_NOT_CONFIGURED", "语音业务认证尚未接入", 503)


@dataclass(frozen=True)
class VoiceSnapshot:
    session_id: int
    version_id: int
    page_number: int
    revision: int
    text: str
    event_id: int | None = None
    session_created_at: int | None = None
    read_reply: bool = False
    replay_event: bool = False


def _deny():
    return ServiceError("RESOURCE_NOT_FOUND", "请求的资源不存在", 404)


def read_voice_source(principal: VoicePrincipal, *, session_id: int | None = None,
                      page_number: int | None = None, revision: int | None = None,
                      event_id: int | None = None, visit_scoped: bool = False, read_reply: bool = False,
                      replay_event: bool = False) -> VoiceSnapshot:
    try:
        with closing(sqlite3.connect(f"{database_path().as_uri()}?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            event = None
            if event_id is not None:
                event = db.execute("""SELECT *, json_extract(response_json, '$.data.replyText') AS reply,
                    json_extract(response_json, '$.data.agentReceipt.action') AS action,
                    json_extract(response_json, '$.data.agentReceipt.reason') AS reason,
                    json_extract(response_json, '$.data.agentReceipt.version') AS agent_version
                    FROM interaction_events WHERE id=?""", (event_id,)).fetchone()
                if event is None:
                    raise _deny()
                if (db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='device_event_origins'").fetchone()
                        and db.execute("SELECT 1 FROM device_event_origins WHERE interaction_event_id=?", (event_id,)).fetchone()):
                    raise _deny()
                session_id = event["session_id"]
            row = db.execute("""SELECT s.*, p.guardian_id, v.status AS version_status,
                v.reviewed_by_id, v.reviewed_at, b.source_type, b.owner_guardian_id
                FROM reading_sessions s JOIN child_profiles p ON p.id=s.profile_id
                JOIN accounts a ON a.id=p.guardian_id AND a.role='GUARDIAN'
                JOIN story_versions v ON v.id=s.version_id JOIN storybooks b ON b.id=v.storybook_id
                WHERE s.id=? AND p.guardian_id=?""", (session_id, principal.guardian_id)).fetchone()
            if row is None:
                raise _deny()
            if principal.child_grant_id is not None and principal.child_grant_id != row["grant_id"]:
                raise _deny()
            if row["mode"] == "CHILD_SOLO":
                grant = db.execute("""SELECT g.* FROM child_grants g JOIN child_grant_books b
                    ON b.grant_id=g.id AND b.version_id=? WHERE g.id=? AND g.profile_id=?""",
                    (row["version_id"], row["grant_id"], row["profile_id"])).fetchone()
                now = int(time.time() * 1000)
                if grant is None or grant["revoked_at"] is not None or not grant["issued_at"] <= now < grant["expires_at"]:
                    raise _deny()
            elif principal.child_grant_id is not None:
                raise _deny()
            if row["version_status"] not in ("PUBLISHED", "APPROVED_PRIVATE", "RETIRED"):
                raise _deny()
            if row["source_type"] == "ORIGINAL":
                if (row["owner_guardian_id"] != principal.guardian_id or row["version_status"] == "PUBLISHED"
                        or row["reviewed_by_id"] is None or row["reviewed_at"] is None):
                    raise _deny()
            elif row["version_status"] not in ("PUBLISHED", "RETIRED"):
                raise _deny()
            if row["status"] != "IN_PROGRESS":
                raise ServiceError("SESSION_CONFLICT", "阅读会话已结束或尚未开始", 409)
            if event is not None:
                page_number, revision = event["page_no"], event["revision_after"]
                if read_reply and (row["mode"] != "PARENT_CHILD" or principal.child_grant_id is not None
                                   or event["event_type"] != "ANSWER" or event["agent_version"] != "2.0"
                                   or event["action"] not in ("RESPOND", "ASK_FOLLOWUP")):
                    raise _deny()
                text = event["reply"] if read_reply else event["output_text"]
                if (event["version_id"] != row["version_id"] or event["event_type"] not in ("ASK", "QUESTION", "ANSWER", "FEEDBACK")
                        or event["strategy_type"] in ("SAFETY_BLOCK", "SKIP") or event["reason"] == "SAFETY_BLOCK"
                        or event["result_status"] not in ("SUCCESS", "FALLBACK") or not isinstance(text, str) or not text.strip()):
                    raise _deny()
                # Replay is a guardian operation on a saved event, independent of today's page revision.
                if replay_event:
                    if principal.child_grant_id is not None or row["mode"] != "PARENT_CHILD":
                        raise _deny()
                    if page_number is None or revision is None or revision > row["revision"]:
                        raise _deny()
                    if not db.execute("SELECT 1 FROM story_pages WHERE version_id=? AND page_no=?",
                                      (row["version_id"], page_number)).fetchone():
                        raise _deny()
                    return VoiceSnapshot(session_id, row["version_id"], page_number, revision, text, event_id,
                                         row["created_at"], read_reply, True)
                visit_scoped = event["event_type"] == "ASK"
            if visit_scoped:
                visit_revision = db.execute(
                    """SELECT coalesce(max(revision_after), 0) FROM interaction_events WHERE session_id = ?
                       AND event_type IN ('STARTED', 'PAGE_CHANGED', 'BRANCH_CHOSEN')""", (session_id,),
                ).fetchone()[0]
                revision_matches = revision is None or visit_revision <= revision <= row["revision"]
            else:
                revision_matches = revision == row["revision"]
            if page_number != row["current_page_no"] or not revision_matches:
                raise ServiceError("SESSION_CONFLICT", "阅读进度已变化，请刷新后重试", 409)
            page = db.execute("SELECT body_text FROM story_pages WHERE version_id=? AND page_no=?",
                              (row["version_id"], page_number)).fetchone()
            if page is None:
                raise _deny()
            return VoiceSnapshot(session_id, row["version_id"], page_number,
                                 visit_revision if visit_scoped else revision,
                                 text if event is not None else page["body_text"], event_id,
                                 row["created_at"] if visit_scoped else None, read_reply)
    except sqlite3.Error:
        raise ServiceError("DEPENDENCY_UNAVAILABLE", "业务数据暂不可用", 503) from None


def recheck_source(principal: VoicePrincipal, snapshot: VoiceSnapshot) -> None:
    current = read_voice_source(principal, session_id=snapshot.session_id,
                               page_number=snapshot.page_number, revision=snapshot.revision,
                               event_id=snapshot.event_id, visit_scoped=snapshot.session_created_at is not None,
                               read_reply=snapshot.read_reply, replay_event=snapshot.replay_event)
    if current != snapshot:
        raise ServiceError("SESSION_CONFLICT", "朗读内容已变化，请刷新后重试", 409)
