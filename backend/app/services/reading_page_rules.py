"""Shared pure page-link rule; device adds a conservative no-revisit restriction.

Web's historical behavior remains unchanged. Device assignment and event writes
use the same rule (including no self-loop, no previously visited page).
"""
import json

from app.services.device_pairing import projectable_text, valid_id


def default_successor(db, version_id, current_page):
    row = db.execute("SELECT default_next_page_number FROM story_pages WHERE version_id=? AND page_no=?",
                     (version_id, current_page)).fetchone()
    return row[0] if row else None


def device_successor(db, version_id, current_page, visited_json):
    successor = default_successor(db, version_id, current_page)
    visited = json.loads(visited_json)
    if not isinstance(visited, list) or any(type(v) is not int or v < 1 for v in visited):
        raise ValueError("invalid visited-page state")
    if successor is None or successor == current_page or successor in visited:
        return None, False
    page = db.execute("SELECT body_text FROM story_pages WHERE version_id=? AND page_no=?",
                      (version_id, successor)).fetchone()
    return successor, valid_id(successor) and page is not None and projectable_text(page[0])
