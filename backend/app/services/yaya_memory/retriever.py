"""Relevance ranking within the current child's active, authorized records."""

import re
import sqlite3

from app.db import yaya_memory as store
from app.services.yaya_memory.validator import normalize, safe_text

BOOK_REQUEST = re.compile(r"(?:今天|接下来|下次|现在)?\s*(?:我们)?(?:一起)?(?:读|看)(?:什么|哪(?:一)?本)|推荐.{0,6}(?:书|绘本)|想读什么")
RECALL_REQUEST = re.compile(r"记得.{0,8}(?:喜欢|想聊|兴趣)|我(?:以前|之前)?喜欢什么")
TOPIC_RECALL = re.compile(r"(?:上次|之前|下次|说好).{0,10}(?:聊|讲|讨论|接着读)(?:的(?:话题|故事))?(?:什么|哪)|(?:之前|上次|说好).{0,8}什么话题")
TERMS = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+")
LIMIT = 4


def stable_terms(text):
    tokens = TERMS.findall(normalize(text))
    words = (token[index:index+width] for token in tokens if len(token) >= 2
             for width in (3, 2) for index in range(len(token) - width + 1))
    return tuple(dict.fromkeys(words))[:80]


def retrieve(db, profile_id, agent_generation, text, now):
    if not agent_generation or not safe_text(text):
        return ()
    consent = store.active_consent(db, profile_id, now, agent_generation=agent_generation)
    if not consent:
        return ()
    args = (profile_id, consent["consent_generation"], now - 30 * store.DAY_MS)
    source_status = "v.status='PUBLISHED'"
    if store.table_exists(db, "library_edition_reviews"):
        # Only traverse documented successor links on this library book. UNION
        # terminates even if damaged edition metadata contains a cycle.
        source_status += """ OR (v.status='RETIRED' AND m.kind!='SHARED_EXPERIENCE'
            AND EXISTS (WITH RECURSIVE successors(id,status) AS (
                SELECT v.id,v.status UNION
                SELECT n.id,n.status FROM successors prev
                JOIN library_edition_reviews link ON link.previous_version_id=prev.id
                JOIN story_versions n ON n.id=link.version_id AND n.storybook_id=v.storybook_id
                WHERE prev.status='RETIRED' AND n.status IN ('PUBLISHED','RETIRED')
                AND n.reviewed_at IS NOT NULL AND n.reviewed_by_id IS NOT NULL
            ) SELECT 1 FROM successors WHERE status='PUBLISHED'))"""
    scoped = f"""WHERE m.profile_id=? AND m.consent_generation=? AND m.status='ACTIVE'
                AND (m.kind!='OPEN_TOPIC' OR m.observed_at>=?)
                AND EXISTS (SELECT 1 FROM yaya_memory_sources s JOIN interaction_events e ON e.id=s.event_id
                    JOIN story_versions v ON v.id=e.version_id JOIN storybooks b ON b.id=v.storybook_id AND b.source_type='LIBRARY'
                    WHERE s.memory_id=m.id AND ({source_status}))"""
    terms = stable_terms(text)
    fts_terms = [word for word in terms if len(word) == 3][:30]
    candidates = {row["id"]: row for row in db.execute(
        f"SELECT m.* FROM yaya_memories m {scoped} ORDER BY m.observed_at DESC, m.id DESC LIMIT 250", args)}
    fts_matches = {}
    if fts_terms and store.table_exists(db, "yaya_memory_search"):
        query = " OR ".join(f'"{term}"' for term in fts_terms)
        fts_matches = {row["id"]: row for row in db.execute(f"""SELECT m.* FROM yaya_memory_search
                   JOIN yaya_memories m ON m.id=yaya_memory_search.rowid
                   {scoped} AND yaya_memory_search MATCH ? ORDER BY rank LIMIT 100""", (*args, query))}
        candidates.update(fts_matches)
    reading_request = bool(BOOK_REQUEST.search(text) or RECALL_REQUEST.search(text))
    topic_request = bool(TOPIC_RECALL.search(text))
    scores = []
    input_text = normalize(text)
    for row in candidates.values():
        if topic_request and row["kind"] != "OPEN_TOPIC":
            continue
        if not safe_text(row["value"]):
            continue
        subject = row["key"]
        if row["kind"] == "SHARED_EXPERIENCE":
            subject = normalize(row["value"].removeprefix("一起读过《").removesuffix("》"))
        elif row["corrected"]:
            subject = normalize(row["value"])
        score = 8 if subject in input_text else 0
        # Prefer a literal subject match. Two-character Chinese terms still work without FTS5.
        score += sum(len(term) - 1 for term in terms if term in subject)
        if row["id"] in fts_matches and score:
            score += 1
        if topic_request:
            score += 1
        if reading_request and row["kind"] in {"STORY_PREFERENCE", "INTEREST", "OPEN_TOPIC"}:
            score += 1
        if score:
            preference = reading_request and row["kind"] in {"INTEREST", "STORY_PREFERENCE"}
            scores.append((score, preference, preference and row["corrected"], row["observed_at"], row["id"], row))
    selected = {}
    for *_, row in sorted(scores, key=lambda item: item[:-1], reverse=True):
        selected.setdefault(normalize(row["value"]) if row["corrected"] else row["key"],
                            (row["id"], row["revision"], row["kind"], row["value"]))
        if len(selected) == LIMIT:
            break
    return tuple(selected.values())


def for_turn(profile_id, agent_generation, text):
    try:
        with store.transaction(timeout=0.1) as db:
            return retrieve(db, profile_id, agent_generation, text, store.now_ms())
    except sqlite3.Error:
        return ()


def current_snapshot(db, profile_id, text, now, snapshot):
    generation, memories = snapshot
    try:
        return retrieve(db, profile_id, generation, text, now) == memories
    except sqlite3.Error:
        return False
