"""Merge only verified evidence, preserving guardian corrections and history."""

import hashlib
import re

from app.db import yaya_memory as store
from app.services.yaya_memory.validator import normalize

NEGATIVE = re.compile(r"(?:我)?(?:不再喜欢|不喜欢|不想读|不想看)")
POSITIVE = re.compile(r"(?:我)?(?:最喜欢|很喜欢|喜欢|更想读|想看)")


def same_preference(row, memory):
    if memory.kind == "OPEN_TOPIC" and row["status"] == memory.status:
        # The caller already scoped this row to the same kind and verified topic key.
        return True
    if normalize(row["value"]) == normalize(memory.value):
        return True
    if (memory.kind not in {"INTEREST", "STORY_PREFERENCE"} or memory.status != "ACTIVE"
            or row["status"] != "ACTIVE"):
        return False
    return bool((NEGATIVE.match(row["value"]) and NEGATIVE.match(memory.value))
                or (POSITIVE.match(row["value"]) and POSITIVE.match(memory.value)))


def fingerprint(kind, key, generation):
    return hashlib.sha256(f"{generation}\0{kind}\0{key}".encode()).hexdigest()


def archive_old(db, profile_id, now):
    db.execute("""UPDATE yaya_memories SET status='ARCHIVED', updated_at=?, revision=revision+1
                  WHERE profile_id=? AND kind='OPEN_TOPIC' AND status='ACTIVE' AND observed_at<?""",
               (now, profile_id, now - 30 * store.DAY_MS))


def merge(db, profile_id, generation, memory, evidence, now):
    observed_at = max(evidence[i]["created_at"] for i in memory.event_ids)
    if db.execute("""SELECT 1 FROM yaya_memory_events WHERE profile_id=? AND action='DELETE'
                     AND fingerprint=? AND created_at>=?""",
                  (profile_id, fingerprint(memory.kind, memory.key, generation), observed_at)).fetchone():
        return
    existing = db.execute("""SELECT * FROM yaya_memories WHERE profile_id=? AND consent_generation=? AND kind=? AND key=?
                             ORDER BY observed_at DESC, id DESC""", (profile_id, generation, memory.kind, memory.key)).fetchall()
    if any(row["corrected"] for row in existing):
        return
    identical = next((row for row in existing if same_preference(row, memory)
                      and row["status"] in {"ACTIVE", "PENDING_REVIEW"}), None)
    status = memory.status
    if identical is not None and identical["status"] == "ACTIVE":
        status = "ACTIVE"
    elif status == "ACTIVE" and any(row["status"] == "ACTIVE" and row["observed_at"] >= observed_at
                                    for row in existing):
        status = "PENDING_REVIEW"
    if identical is not None:
        memory_id = identical["id"]
        db.execute("""UPDATE yaya_memories SET status=?, confidence=max(confidence,?), updated_at=?,
                      observed_at=max(observed_at,?), revision=revision+1 WHERE id=?""",
                   (status, memory.confidence, now, observed_at, memory_id))
    else:
        memory_id = db.execute("""INSERT INTO yaya_memories
            (profile_id,consent_generation,kind,key,value,status,confidence,observed_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?) RETURNING id""",
            (profile_id, generation, memory.kind, memory.key, memory.value, status, memory.confidence,
             observed_at, now)).fetchone()[0]
    if status == "ACTIVE":
        db.execute("""UPDATE yaya_memories SET status='ARCHIVED', updated_at=?, revision=revision+1
                      WHERE profile_id=? AND consent_generation=? AND kind=? AND key=? AND status='ACTIVE' AND id<>? AND observed_at<?""",
                   (now, profile_id, generation, memory.kind, memory.key, memory_id, observed_at))
    db.executemany("""INSERT INTO yaya_memory_sources(memory_id,event_id,profile_id,consent_generation)
                      VALUES(?,?,?,?) ON CONFLICT(memory_id,event_id) DO NOTHING""",
                   [(memory_id, event_id, profile_id, generation) for event_id in memory.event_ids])


def delete(db, profile_id, row, now):
    store.log_action(db, profile_id, "DELETE", now,
                     fingerprint(row["kind"], row["key"], row["consent_generation"]))
    db.execute("DELETE FROM yaya_memories WHERE id=? AND profile_id=?", (row["id"], profile_id))
