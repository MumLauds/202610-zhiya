"""Process finished reading sessions outside the request and reply lifecycle."""

import asyncio
import logging
import sqlite3
from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

from pydantic import ValidationError

from app.db import yaya_budget, yaya_memory as store
from app.errors import ServiceError
from app.model_gateway import InvalidModelOutput
from app.services.yaya_memory import extractor, manager
from app.services.yaya_memory.validator import Memory, safe_text

logger = logging.getLogger("zhiya.yaya_memory")
LEASE_MS = 60_000
MAX_ATTEMPTS = 3
DAILY_MICROS = 100_000
PROFILE_DAILY_CALLS = 5


@dataclass(frozen=True)
class Work:
    job_id: int
    worker_token: str


def claim():
    now = store.now_ms()
    with store.transaction(write=True) as db:
        db.execute("""UPDATE yaya_memory_jobs SET
                      state=CASE WHEN dispatched_at IS NULL AND attempts<? THEN 'QUEUED' ELSE 'FAILED' END,
                      worker_token=NULL, lease_until=NULL WHERE state='RUNNING' AND lease_until<=?""",
                   (MAX_ATTEMPTS, now))
        db.execute("DELETE FROM yaya_memory_events WHERE action='MODEL_DISPATCH' AND created_at<?",
                   (now // store.DAY_MS * store.DAY_MS - 7 * store.DAY_MS,))
        token = uuid4().hex
        job = db.execute("""UPDATE yaya_memory_jobs SET state='RUNNING', attempts=attempts+1,
                             worker_token=?,lease_until=? WHERE id=(
                               SELECT id FROM yaya_memory_jobs WHERE state='QUEUED' AND available_at<=?
                               ORDER BY available_at,id LIMIT 1
                             ) RETURNING id""", (token, now + LEASE_MS, now)).fetchone()
    return Work(job["id"], token) if job else None


def current_job(db, work, now):
    return db.execute("""SELECT j.*,p.guardian_id,v.title FROM yaya_memory_jobs j
                          JOIN child_profiles p ON p.id=j.profile_id
                          JOIN reading_sessions s ON s.id=j.session_id AND s.profile_id=p.id
                          JOIN yaya_agent_sessions a ON a.session_id=s.id AND a.agent_version='2.0'
                          JOIN story_versions v ON v.id=s.version_id AND v.status='PUBLISHED'
                          JOIN storybooks b ON b.id=v.storybook_id AND b.source_type='LIBRARY'
                          WHERE j.id=? AND j.worker_token=? AND j.state='RUNNING' AND j.lease_until>?
                            AND s.revision=j.session_revision AND s.status='FINISHED' AND s.mode='PARENT_CHILD'""",
                      (work.job_id, work.worker_token, now)).fetchone()


def set_state(db, work, state, now):
    db.execute("""UPDATE yaya_memory_jobs SET state=?,worker_token=NULL,lease_until=NULL,available_at=?
                  WHERE id=? AND worker_token=?""", (state, now, work.job_id, work.worker_token))


def eligibility(db, work, settings, now):
    job = current_job(db, work, now)
    if job is None or not settings.authorizes_model_input(job["guardian_id"], job["profile_id"]):
        return None, None
    return job, store.active_consent(db, job["profile_id"], now, generation=job["consent_generation"])


def source_rows(db, job, consent, *, answers):
    event_filter = ("AND e.event_type IN ('ANSWER','ASK') AND e.result_status!='FAILED' "
                    "AND e.input_text IS NOT NULL AND a.consent_generation=?"
                    if answers else "AND e.event_type IN ('STARTED','PAGE_CHANGED') AND e.result_status='SUCCESS'")
    params = (job["session_id"], job["profile_id"], job["consent_generation"],
              consent["granted_at"], job["session_revision"])
    if answers:
        params += (consent["agent_generation"],)
    return db.execute(f"""SELECT e.id,e.created_at,e.page_no,e.version_id,
        CASE WHEN e.event_type IN ('ANSWER','ASK') THEN e.input_text END AS input_text
        FROM yaya_memory_event_consents c JOIN interaction_events e ON e.id=c.event_id
        LEFT JOIN yaya_agent_event_consents a ON a.event_id=e.id
        JOIN story_pages page ON page.version_id=e.version_id AND page.page_no=e.page_no
        WHERE e.session_id=? AND c.profile_id=? AND c.consent_generation=?
          AND e.created_at>=? AND e.revision_after<=?
          {event_filter} ORDER BY e.id DESC LIMIT 12""", params).fetchall()


def prepare(work, settings):
    now = store.now_ms()
    with store.transaction(write=True) as db:
        job, consent = eligibility(db, work, settings, now)
        if consent is None:
            set_state(db, work, "CANCELLED", now)
            return None
        if job["dispatched_at"] is not None:
            return None
        profile = job["profile_id"]
        generation = job["consent_generation"]
        credential = settings.model.model_api_key
        manager.archive_old(db, profile, now)
        book_title = job["title"]
        navigation = {row["id"]: row for row in source_rows(db, job, consent, answers=False)}
        if navigation and len(book_title) <= 52 and safe_text(book_title) and credential not in book_title:
            version = next(iter(navigation.values()))["version_id"]
            memory = Memory("SHARED_EXPERIENCE", f"book {version}", f"一起读过《{book_title}》",
                            tuple(navigation), 1, "ACTIVE")
            manager.merge(db, profile, generation, memory, navigation, now)
        evidence = {row["id"]: row for row in source_rows(db, job, consent, answers=True)
                    if safe_text(row["input_text"]) and credential not in row["input_text"]}
        if not evidence:
            set_state(db, work, "SUCCEEDED", now)
            return None
        context = extractor.material(evidence)
        maximum = settings.cost_micros(len(extractor.PROMPT.encode()) + len(context.encode()) + 512,
                                       extractor.MAX_OUTPUT_TOKENS)
        day = now // store.DAY_MS * store.DAY_MS
        used, profile_calls = db.execute("""SELECT coalesce(sum(coalesce(settled_micros,reserved_micros)),0),
                coalesce(sum(profile_id=?),0) FROM yaya_memory_events
                WHERE action='MODEL_DISPATCH' AND created_at>=?""",
                                         (profile, day)).fetchone()
        reason, _, _ = yaya_budget.admission(db, settings.daily_micros, now, maximum)
        if reason or used + maximum > DAILY_MICROS or profile_calls >= PROFILE_DAILY_CALLS:
            set_state(db, work, "FAILED" if job["attempts"] >= MAX_ATTEMPTS else "QUEUED", day + store.DAY_MS)
            return None
        # Persist intent before any provider call. An unknown outcome is never replayed.
        db.execute("UPDATE yaya_memory_jobs SET dispatched_at=? WHERE id=?", (now, work.job_id))
        dispatch = db.execute("""INSERT INTO yaya_memory_events(profile_id,action,reserved_micros,created_at)
                      VALUES(?,'MODEL_DISPATCH',?,?)""", (profile, maximum, now))
    return evidence, context, dispatch.lastrowid


def finish(work, settings, memories, *, failed=False, dispatch_id=None, actual=None):
    now = store.now_ms()
    with store.transaction(write=True) as db:
        if actual is not None:
            db.execute("""UPDATE yaya_memory_events SET settled_micros=? WHERE id=?
                          AND action='MODEL_DISPATCH' AND settled_micros IS NULL""", (actual, dispatch_id))
        job, consent = eligibility(db, work, settings, now)
        if consent is None:
            set_state(db, work, "CANCELLED", now)
            return
        evidence = {row["id"]: row for row in source_rows(db, job, consent, answers=True)}
        for memory in memories:
            if set(memory.event_ids) <= evidence.keys():
                manager.merge(db, job["profile_id"], job["consent_generation"], memory, evidence, now)
        set_state(db, work, "FAILED" if failed else "SUCCEEDED", now)


def can_dispatch(work, settings):
    with store.transaction() as db:
        return eligibility(db, work, settings, store.now_ms())[1] is not None


async def run_once(agent):
    work = await asyncio.to_thread(claim)
    if work is None:
        return False
    prepared = await asyncio.to_thread(prepare, work, agent.settings)
    if prepared is None:
        return True
    evidence, context, dispatch_id = prepared
    if not await asyncio.to_thread(can_dispatch, work, agent.settings):
        await asyncio.to_thread(finish, work, agent.settings, (), dispatch_id=dispatch_id, actual=0)
        return True
    started = perf_counter()
    failed = False
    try:
        reply, memories = await extractor.extract(agent.gateway, evidence, context)
    except (ServiceError, ValidationError) as exc:
        logger.info("memory extraction failed error=%s", type(exc).__name__)
        reply = exc.usage if isinstance(exc, InvalidModelOutput) else None
        failed, memories = True, ()
    else:
        logger.info("memory extraction model=%s provider_id=%s elapsed_ms=%d tokens_in=%s tokens_out=%s accepted=%d",
                    agent.settings.model.model_name, reply.request_id, int((perf_counter() - started) * 1000),
                    reply.prompt_tokens, reply.completion_tokens, len(memories))
    actual = (agent.settings.cost_micros(reply.prompt_tokens, reply.completion_tokens)
              if reply and reply.prompt_tokens is not None and reply.completion_tokens is not None else None)
    await asyncio.to_thread(finish, work, agent.settings, memories, failed=failed, dispatch_id=dispatch_id, actual=actual)
    return True


async def worker(agent):
    while True:
        try:
            await run_once(agent)
        except sqlite3.Error as exc:
            logger.warning("memory worker database failure error=%s", type(exc).__name__)
        except Exception as exc:
            # The lease recovers unsent jobs. A persisted dispatch must never be replayed.
            logger.error("memory worker job failed error=%s", type(exc).__name__)
        await asyncio.sleep(2)
