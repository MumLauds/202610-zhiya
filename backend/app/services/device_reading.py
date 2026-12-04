"""H10-A3 assignment projection for an authorized device, with no HTTP route."""

import re

from app.services.device_auth import DeviceAuthError, DeviceConfig, authenticate_device
from app.services.device_pairing import MAX_ID, projectable_text, utc, valid_id
from app.services.reading_page_rules import device_successor


def build_assignment(db, config: DeviceConfig, *, authorization, cookies, now_ms):
    """Authenticate and read from the caller's same SQLite snapshot."""
    principal = authenticate_device(db, config, authorization=authorization, cookies=cookies,
                                    required_scope="assignment:read", now_ms=now_ms)
    row = db.execute("""SELECT s.id,v.storybook_id,v.id,v.version_no,s.mode,s.status,
        s.current_page_no,s.revision,p.body_text,s.visited_pages_json
        FROM reading_sessions s JOIN story_versions v ON v.id=s.version_id
        JOIN story_pages p ON p.version_id=s.version_id AND p.page_no=s.current_page_no
        WHERE s.id=? AND s.profile_id=? AND s.version_id=?""",
        (principal.session_id, principal.profile_id, principal.version_id)).fetchone()
    if row is None:
        raise DeviceAuthError(404, "RESOURCE_NOT_FOUND")
    try:
        next_page, projectable = device_successor(db, principal.version_id, row[6], row[9])
    except (ValueError, TypeError, RecursionError):
        raise DeviceAuthError(503, "DEPENDENCY_UNAVAILABLE") from None
    if (not all(valid_id(row[i]) for i in (0, 1, 2, 3, 6))
            or type(row[7]) is not int or not 0 <= row[7] <= MAX_ID or not projectable_text(row[8])):
        raise DeviceAuthError(422, "DEVICE_CONTENT_UNSUPPORTED")

    receipt = db.execute("""SELECT r.client_event_id,r.interaction_event_id,r.revision
        FROM device_event_receipts r
        JOIN interaction_events e ON e.id=r.interaction_event_id AND e.revision_after=r.revision
        JOIN device_event_origins o ON o.interaction_event_id=e.id AND o.pairing_generation=?
        WHERE r.pairing_id=? AND r.outcome='SUCCEEDED' AND e.session_id=? AND e.version_id=?
          AND e.result_status='SUCCESS' AND e.event_type='PAGE_CHANGED'
        ORDER BY r.revision DESC,r.interaction_event_id DESC LIMIT 1""",
        (principal.generation, principal.pairing_id, principal.session_id, principal.version_id)).fetchone()
    last = None
    if receipt is not None:
        if (not isinstance(receipt[0], str) or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", receipt[0]) is None
                or not valid_id(receipt[1]) or type(receipt[2]) is not int or not 0 <= receipt[2] <= row[7]):
            raise DeviceAuthError(503, "DEPENDENCY_UNAVAILABLE")
        last = {"clientEventId": receipt[0], "interactionEventId": receipt[1], "revision": receipt[2]}

    # A5 will supply a verified and scoped image key. Never project the Web image_ref here.
    return {
        "deviceId": principal.device_id,
        "readingSessionId": row[0],
        "storybookId": row[1],
        "storyVersionId": row[2],
        "versionNumber": row[3],
        "mode": row[4],
        "status": row[5],
        "expiresAt": utc(principal.expires_at),
        "currentPage": row[6],
        "revision": row[7],
        "page": {"text": row[8], "imageRef": None,
                 "defaultNextPageNumber": next_page if projectable and row[7] < MAX_ID else None},
        "capabilities": {"ask": "UNAVAILABLE", "asr": "UNAVAILABLE", "tts": "UNAVAILABLE"},
        "capabilityRevision": 0,
        "lastDeviceEvent": last,
    }
