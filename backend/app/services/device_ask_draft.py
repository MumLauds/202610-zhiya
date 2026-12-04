"""B2 isolated ASK admission and evidence candidate.

No HTTP route, gateway, dispatch authority, consent mutation or production
configuration. Even an admitted candidate never sets assignment AVAILABLE.
A future adapter must use an independently approved live policy, persistent
capability revision, a fresh transaction and the shared billing ledger.
"""
import sqlite3
from dataclasses import dataclass, field

from app.db import yaya_agent as ledger
from app.services.device_auth import DeviceAuthError, authenticate_device
from app.services.device_paid_draft import QUESTIONS, question_request
from app.services.device_pairing import MAX_ID, valid_id
from app.services.yaya_agent import BookEvidenceIndex, project_input
from app.services.yaya_agent_config import AGENT_VERSION


@dataclass(frozen=True)
class SimulationPolicy:
    # Test-only policy, not derived from a user request, an environment switch,
    # a Web consent record or a real provider credential.
    approved: bool = False
    generation: str = ""


@dataclass(frozen=True)
class AskCandidate:
    generation: str = field(repr=False)
    pairing_id: str = field(repr=False)
    auth_epoch: int
    guardian_id: int = field(repr=False)
    profile_id: int = field(repr=False)
    session_id: int
    version_id: int
    arrival_id: int
    page_no: int
    revision: int
    consent_generation: str = field(repr=False)
    consent_granted_at: int
    consent_expires_at: int
    policy_generation: str = field(repr=False)
    question: str = field(repr=False)
    # JSON-free immutable snapshot: no Web dialogue, child profile, credentials,
    # consent metadata or prior device answers in the evidence material.
    evidence_json: str = field(repr=False)


def reject(status, code):
    raise DeviceAuthError(status, code)


def inspect_ask(db, config, settings, *, authorization, cookies, body, now_ms,
                policy=SimulationPolicy(), for_receipt=False):
    """Resolve a candidate in the caller's SQLite snapshot. Never send anything."""
    # A read scope only authenticates the existing device. It does NOT grant ASK.
    principal = authenticate_device(db, config, authorization=authorization, cookies=cookies,
                                    required_scope="assignment:read", now_ms=now_ms)
    question_request(body)
    if (policy.approved is not True or not isinstance(policy.generation, str) or not policy.generation
            or not settings.authorizes_model_input(principal.guardian_id, principal.profile_id)):
        reject(403, "FORBIDDEN")
    try:
        pin = db.execute("SELECT agent_version FROM yaya_agent_sessions WHERE session_id=?",
                         (principal.session_id,)).fetchone() if ledger.pinned(db, principal.session_id) else None
        if not pin or pin[0] != AGENT_VERSION:
            reject(403, "FORBIDDEN")
        consent = ledger.input_consent(db, principal.profile_id)
        if ledger.check_consent(consent, now_ms).failure is not None:
            reject(403, "FORBIDDEN")
        row = db.execute("""SELECT s.current_page_no,s.revision,b.source_type,v.source_ref
            FROM reading_sessions s JOIN story_versions v ON v.id=s.version_id
            JOIN storybooks b ON b.id=v.storybook_id
            WHERE s.id=? AND s.profile_id=? AND s.version_id=?""",
            (principal.session_id, principal.profile_id, principal.version_id)).fetchone()
        if not row or row["source_type"] != "LIBRARY":
            reject(403, "FORBIDDEN")
        page, rev = row["current_page_no"], row["revision"]
        if (not valid_id(page) or type(rev) is not int or not 0 <= rev <= (MAX_ID if for_receipt else MAX_ID-1)
                or page != body["pageNumber"] or rev != body["expectedRevision"]):
            reject(409, "SESSION_CONFLICT")
        visits = db.execute("""SELECT id,CASE WHEN event_type='BRANCH_CHOSEN'
            AND json_type(response_json,'$.data.currentPage')='integer'
            THEN json_extract(response_json,'$.data.currentPage') ELSE page_no END AS destination
            FROM interaction_events WHERE session_id=? AND version_id=?
            AND event_type IN ('STARTED','PAGE_CHANGED','BRANCH_CHOSEN') AND result_status='SUCCESS'
            ORDER BY id DESC LIMIT 128""", (principal.session_id, principal.version_id)).fetchall()
        if not visits or not valid_id(visits[0]["id"]) or visits[0]["destination"] != page:
            reject(409, "SESSION_CONFLICT")
        prior = []
        for visit in visits[1:]:
            n = visit["destination"]
            if valid_id(n) and n < page and n not in prior:
                prior.append(n)
                if len(prior) == 3:
                    break
        prior.reverse()
        pages = db.execute(
            "SELECT page_no,body_text FROM story_pages WHERE version_id=? AND page_no IN ("+
            ",".join("?" for _ in [page,*prior])+")",
            (principal.version_id,page,*prior)).fetchall()
        projection = project_input(body["inputText"])
        if projection.redacted or projection.text not in QUESTIONS:
            reject(422, "VALIDATION_ERROR")
        # Only the verified, fixed library version and actual arrival events
        # supply book evidence. Never call reading_context() with Web history.
        index = BookEvidenceIndex((n,text,row["source_ref"]) for n,text in pages)
        material = index.context(page, prior, projection.text)
        if not material["currentQuotes"]:
            reject(422, "DEVICE_CONTENT_UNSUPPORTED")
        import json
        evidence_json = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",",":"))
        if len(evidence_json.encode("utf-8")) > 16_384:
            reject(422, "DEVICE_CONTENT_UNSUPPORTED")
        return AskCandidate(principal.generation,principal.pairing_id,principal.auth_epoch,
                            principal.guardian_id,principal.profile_id,principal.session_id,
                            principal.version_id,visits[0]["id"],page,rev,
                            consent["consent_generation"],consent["granted_at"],consent["expires_at"],
                            policy.generation,projection.text,evidence_json)
    except sqlite3.Error:
        reject(503, "DEPENDENCY_UNAVAILABLE")


def recheck_ask(db, original, config, settings, **kwargs):
    """Reject changed visit/revision/approval/evidence before simulated use."""
    current = inspect_ask(db, config, settings, **kwargs)
    if current != original:
        reject(409, "SESSION_CONFLICT")
    return current
