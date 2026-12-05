"""API-016/017: claim an event, generate outside the write transaction, then commit its result."""

import asyncio
import json
import logging
import sqlite3
import time
from base64 import b64encode
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from app.api.v1.auth import authorized_db, error
from app.api.v1.reading_sessions import (
    CHILD_SHORT_ANSWERS, MAX_ID, current_page_arrival_id, current_parent_question, current_question, fail_session_event,
    owned_session, parent_visit_questions, parent_visit_turns, record_session_event, replay_session_event, request_digest,
)
from app.schemas.agent import AgentResult
from app.schemas.reading_turn import ReadingInput
from app.db import yaya_agent as yaya_db
from app.services import yaya_agent as yaya
from app.services.reading_agent import (
    ANSWER_PAGE_LOOKAHEAD, CHILD_QUESTIONS, GUIDANCE_EARLIER_PAGE_CHARS, answer_question, run_agent,
)
from app.services.story_media import MediaDependencyError, delivery_image, read_pinned_asset_bytes

router = APIRouter(prefix="/api/v1/reading-sessions")
logger = logging.getLogger("zhiya.guidance")
MAX_MODEL_IMAGE_BYTES = 512 * 1024


class PageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pageNumber: int = Field(ge=1, le=MAX_ID, strict=True)
    expectedRevision: int = Field(ge=0, le=MAX_ID, strict=True)
    clientEventId: str = Field(min_length=1, max_length=64)


class GuidanceRequest(PageRequest):
    feedback: Literal["INITIAL", "UNDERSTOOD", "NOT_UNDERSTOOD", "SKIPPED"]


class QuestionRequest(PageRequest, ReadingInput):
    @model_validator(mode="after")
    def confirmed_question(self):
        if not self.turn_text:
            raise ValueError("请提交已确认的问题")
        return self


def matches_page(session, payload: PageRequest) -> bool:
    return (session["status"] == "IN_PROGRESS"
            and session["current_page_no"] == payload.pageNumber
            and session["revision"] == payload.expectedRevision)


def save_event(db, request, session, payload, digest, result: AgentResult, now, receipt=None, sticker_code=None,
               *, emotion=None, memory_used=False):
    revision = session["revision"] + 1
    ask = isinstance(payload, QuestionRequest)
    feedback = None if ask or payload.feedback == "INITIAL" else payload.feedback
    event_type = "ASK" if ask else "FEEDBACK" if feedback else "QUESTION"
    status = {"GENERATED": "SUCCESS", "FALLBACK": "FALLBACK", "BLOCKED": "FAILED"}[result.status]
    cursor = db.execute(
        """INSERT INTO interaction_events
           (session_id, version_id, request_key, request_digest, response_json, page_no, event_type,
            feedback, input_text, output_text, strategy_type, result_status, revision_after, created_at)
           VALUES (?, ?, ?, ?, '{}', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (session["id"], session["version_id"], payload.clientEventId, digest, payload.pageNumber,
         event_type, feedback, payload.turn_text if ask and result.status != "BLOCKED"
         and not (receipt or {}).get("inputRedacted")
         and not (payload.segments and yaya.segments_redacted(payload, receipt)) else None,
         result.outputText, result.strategyType, status, revision, now),
    )
    event_id = cursor.lastrowid
    response = {"data": {**result.model_dump(), "interactionEventId": event_id, "revision": revision},
                "requestId": request.state.request_id}
    if receipt is not None:
        response["data"]["agentReceipt"] = receipt
    if ask and payload.segments and result.status != "BLOCKED" and not yaya.segments_redacted(payload, receipt):
        response["data"]["segments"] = [s.model_dump(exclude_none=True) for s in payload.segments]
    if sticker_code:
        response["data"]["sticker_code"] = sticker_code
    if emotion is not None and result.outputText:
        response["data"].update(yaya.reply_presentation(emotion))
    if not ask and session["mode"] == "CHILD_SOLO" and result.status != "BLOCKED" and result.outputText:
        response["data"]["answerOptions"] = list(CHILD_SHORT_ANSWERS)
    db.execute("UPDATE interaction_events SET response_json = ? WHERE id = ?",
               (json.dumps({**response, "_memoryUsed": True} if memory_used else response, ensure_ascii=False), event_id))
    db.executemany("INSERT INTO event_evidence (event_id, knowledge_item_id, rank_no) VALUES (?, ?, ?)",
                   [(event_id, source.knowledgeItemId, rank) for rank, source in enumerate(result.sources, 1)])
    db.execute("UPDATE reading_sessions SET revision = ? WHERE id = ?", (revision, session["id"]))
    return response


def finish_guidance(request, session_id, payload, digest, token, result: AgentResult | None, receipt=None,
                    consent_generation=None, sticker_code=None, memory_generation=None, memory_outcome=None,
                    emotion=None):
    with authorized_db(request, write=True) as (db, principal, failure):
        session = None if failure else owned_session(db, session_id, principal)
        if not failure:
            if session is None:
                failure = error(request, 404, "RESOURCE_NOT_FOUND", "会话不可用")
            elif not matches_page(session, payload):
                failure = error(request, 409, "SESSION_CONFLICT", "当前状态或页面不允许此操作")
            elif result is None:
                failure = error(request, 503, "DEPENDENCY_UNAVAILABLE", "引导服务暂不可用，可以继续阅读或跳过本页")

        # Only this attempt may finish. Its response, event, evidence and revision commit together.
        now = int(time.time() * 1000)
        execution = db.execute(
            """UPDATE request_executions SET status = ?, completed_at = ?, response_status = ?, response_body = ?
               WHERE scope_type = 'SESSION_EVENT' AND scope_id = ? AND client_request_id = ?
               AND execution_token = ? AND status = 'RUNNING' AND deadline_at > ? RETURNING id""",
            ("FAILED" if failure else "SUCCEEDED", now, failure.status_code if failure else 201,
             failure.body.decode() if failure else "{}", session_id, payload.clientEventId, token, now),
        ).fetchone()
        if execution is None:
            if session is None:
                return failure
            # A deleted session/key can be reused. Never replay a replacement attempt to the old caller.
            same_attempt = db.execute(
                """SELECT 1 FROM request_executions WHERE scope_type = 'SESSION_EVENT'
                   AND scope_id = ? AND client_request_id = ? AND execution_token = ?""",
                (session_id, payload.clientEventId, token),
            ).fetchone()
            if same_attempt:
                return replay_session_event(db, request, session_id, payload.clientEventId, digest, principal)
            return error(request, 504, "REQUEST_OUTCOME_UNKNOWN", "请求结果未知，请先查询会话")
        if failure:
            return failure

        memory_used = False
        if memory_outcome is not None:
            checked = yaya.finalize_memory_turn(db, session["profile_id"], payload.turn_text, now, memory_outcome)
            result, receipt, sticker_code = yaya.question_result(checked), checked.public(), checked.sticker_code
            emotion = checked.emotion
            memory_used = checked.memory_snapshot is not None
        response = save_event(db, request, session, payload, digest, result, now, receipt, sticker_code,
                              emotion=emotion, memory_used=memory_used)
        yaya_db.bind_event_consent(db, response["data"]["interactionEventId"], consent_generation)
        if (memory_generation and request.app.state.yaya_memory_enabled and result.status != "BLOCKED"
                and not (receipt or {}).get("inputRedacted")):
            from app.db import yaya_memory

            with yaya_memory.optional_write(db):
                yaya_memory.bind_event(db, response["data"]["interactionEventId"], session["profile_id"],
                                       now, consent_generation, generation=memory_generation)
        db.execute("UPDATE request_executions SET response_body = ? WHERE id = ?",
                   (json.dumps(response, ensure_ascii=False), execution["id"]))
        return JSONResponse(status_code=201, content=response)


@router.post("/{session_id}/guidance", status_code=201)
async def get_guidance(payload: GuidanceRequest, request: Request, session_id: int = Path(ge=1, le=MAX_ID)):
    return await process_question_or_guidance(payload, request, session_id)


@router.post("/{session_id}/questions", status_code=201)
async def ask_question(payload: QuestionRequest, request: Request, session_id: int = Path(ge=1, le=MAX_ID)):
    return await process_question_or_guidance(payload, request, session_id)


async def process_question_or_guidance(payload: GuidanceRequest | QuestionRequest, request: Request, session_id: int):
    ask = isinstance(payload, QuestionRequest)
    endpoint = "questions" if ask else "guidance"
    digest = request_digest(f"/api/v1/reading-sessions/{session_id}/{endpoint}", payload.model_dump(exclude_none=True))
    key = payload.clientEventId
    model = getattr(request.app.state, "model_adapter", None)
    page_image = None
    new_context = None
    memory_generation = None
    memory_outcome = None
    sticker_code = None
    emotion = None
    receipt = None
    try:
        with authorized_db(request, write=True) as (db, principal, failure):
            if failure:
                return failure
            session = owned_session(db, session_id, principal)
            if session is None:
                return error(request, 404, "RESOURCE_NOT_FOUND", "会话不可用")
            if ask and session["mode"] == "CHILD_SOLO" and principal.role != "CHILD":
                return error(request, 403, "FORBIDDEN", "请使用当前儿童阅读授权")
            if ask and payload.segments and (principal.role != "GUARDIAN" or session["mode"] != "PARENT_CHILD"):
                return error(request, 422, "VALIDATION_ERROR", "请使用当前共读模式的问题选项")
            if ask and principal.role == "CHILD" and payload.turn_text not in CHILD_QUESTIONS:
                return error(request, 422, "VALIDATION_ERROR", "请使用本页提供的短问题")
            replay = replay_session_event(db, request, session_id, key, digest, principal)
            if replay is not None:
                return replay
            owner = principal.guardian_id
            if not matches_page(session, payload):
                return fail_session_event(db, request, owner, session_id, key, digest, 409,
                                          "SESSION_CONFLICT", "当前状态或页面不允许此操作")
            new_agent = yaya_db.pinned(db, session_id)
            if ask and payload.segments and not new_agent and yaya.segments_redacted(payload, None):
                return error(request, 422, "VALIDATION_ERROR", "请换一种说法，只聊绘本里的内容")
            previous_question = confirmed_answer = ""
            parent_guidance = not ask and principal.role == "GUARDIAN" and session["mode"] == "PARENT_CHILD"
            arrival_id = current_page_arrival_id(db, session) if parent_guidance else 0
            if not ask and payload.feedback in ("UNDERSTOOD", "NOT_UNDERSTOOD"):
                question = (current_parent_question(db, session, arrival_id=arrival_id) if parent_guidance
                            else current_question(db, session))
                if question is None:
                    return fail_session_event(db, request, owner, session_id, key, digest, 409,
                                              "PROMPT_REQUIRED", "当前页尚未有引导问题")
                previous_question = question["output_text"]
                if parent_guidance:
                    # For an ANSWER-produced question, that event's input answered the previous question.
                    answer = db.execute(
                        """SELECT input_text FROM interaction_events
                           WHERE session_id = ? AND version_id = ? AND page_no = ? AND id > ?
                             AND event_type = 'ANSWER' AND result_status = 'SUCCESS'
                           ORDER BY id DESC LIMIT 1""",
                        (session_id, session["version_id"], session["current_page_no"], max(question["id"], arrival_id)),
                    ).fetchone()
                    if answer:
                        confirmed_answer = answer["input_text"] or ""

            now = int(time.time() * 1000)
            if not ask and payload.feedback == "SKIPPED":
                skipped = AgentResult(status="FALLBACK", strategyType="SKIP", outputText="")
                response = save_event(db, request, session, payload, digest, skipped, now)
                record_session_event(db, owner, session_id, key, digest, now, 201, response)
                return JSONResponse(status_code=201, content=response)

            seen_questions = parent_visit_questions(db, session, arrival_id) if parent_guidance else ()
            recent_turns = parent_visit_turns(db, session, arrival_id) if parent_guidance else ()
            context = db.execute(
                """SELECT p.age_band, v.topics_json, page.body_text, page.image_ref FROM reading_sessions s
                   JOIN child_profiles p ON p.id = s.profile_id JOIN story_versions v ON v.id = s.version_id
                   JOIN story_pages page ON page.version_id = v.id AND page.page_no = s.current_page_no
                   WHERE s.id = ?""", (session_id,),
            ).fetchone()
            if context is None:
                return fail_session_event(db, request, owner, session_id, key, digest, 404,
                                          "RESOURCE_NOT_FOUND", "当前页不可用")
            if new_agent and not ask:
                recent_openings = ()
                if parent_guidance and payload.feedback == "INITIAL":
                    recent_openings = tuple(row["output_text"] for row in db.execute(
                        """SELECT output_text FROM interaction_events
                           WHERE session_id = ? AND version_id = ? AND id < ?
                             AND event_type = 'QUESTION' AND result_status = 'SUCCESS' AND output_text IS NOT NULL
                           ORDER BY id DESC LIMIT 3""",
                        (session_id, session["version_id"], arrival_id),
                    ))
                result = request.app.state.yaya_agent.guidance(
                    payload.feedback, child_mode=session["mode"] == "CHILD_SOLO",
                    page_text=context["body_text"], age_band=context["age_band"],
                    used=seen_questions, recent_openings=recent_openings)
                opening_emotion = "curious" if parent_guidance and payload.feedback == "INITIAL" and result.status == "GENERATED" else None
                response = save_event(db, request, session, payload, digest, result, now, emotion=opening_emotion)
                record_session_event(db, owner, session_id, key, digest, now, 201, response)
                return JSONResponse(status_code=201, content=response)
            if new_agent:
                visit = current_page_arrival_id(db, session)
                question = current_parent_question(db, session, arrival_id=visit) if payload.segments else None
                new_context = request.app.state.yaya_agent.reading_context(
                    db, session, payload.turn_text, visit, (), active_question=question, segments=payload.segments)
                new_guardian = principal.role == "GUARDIAN"
                if (request.app.state.yaya_memory_enabled and new_guardian and new_context.allow_provider
                        and session["mode"] == "PARENT_CHILD" and new_context.consent_generation
                        and not new_context.input_projection.redacted
                        and request.app.state.yaya_agent.settings.authorizes_model_input(owner, session["profile_id"])):
                    from app.db import yaya_memory

                    memory_generation = yaya_memory.capture_generation(
                        db, session["profile_id"], new_context.consent_generation, now)
            if (not new_agent and principal.role == "GUARDIAN" and session["mode"] == "PARENT_CHILD"
                    and getattr(model, "supports_page_images", False) is True
                    and context["image_ref"] not in (None, "", "none", "/assets/placeholder.png")):
                version = db.execute("SELECT * FROM story_versions WHERE id = ?", (session["version_id"],)).fetchone()
                try:
                    page_image = read_pinned_asset_bytes(db, version, payload.pageNumber)
                except MediaDependencyError:
                    # Guidance can still use the already authorized page text.
                    pass
            earlier_pages = []
            if not ask:
                path = json.loads(session["visited_pages_json"])
                earlier = [number for number in path if number != payload.pageNumber][-3:]
                if earlier:
                    texts = dict(db.execute(
                        "SELECT page_no, body_text FROM story_pages WHERE version_id = ? AND page_no IN (%s)"
                        % ",".join("?" * len(earlier)), (session["version_id"], *earlier),
                    ))
                    # Privacy screening needs the tail to detect identifiers across the cap.
                    earlier_limit = GUIDANCE_EARLIER_PAGE_CHARS + ANSWER_PAGE_LOOKAHEAD
                    earlier_pages = [texts[number][:earlier_limit] for number in earlier if number in texts]
            token = str(uuid4())
            db.execute(
                """INSERT INTO request_executions
                   (owner_account_id, session_id, scope_type, scope_id, client_request_id, request_digest,
                    status, execution_token, started_at, deadline_at)
                   VALUES (?, ?, 'SESSION_EVENT', ?, ?, ?, 'RUNNING', ?, ?, ?)""",
                (owner, session_id, session_id, key, digest, token, now, now + 25_000),
            )
    except sqlite3.Error as exc:
        logger.warning("guidance database failure request_id=%s phase=prepare error=%s",
                       request.state.request_id, type(exc).__name__)
        return error(request, 503, "DEPENDENCY_UNAVAILABLE", "服务暂不可用", retryable=True)

    try:
        if new_context is not None:
            if new_guardian and session["mode"] == "PARENT_CHILD":
                outcome = await request.app.state.yaya_agent.turn(
                    new_context, request_id=request.state.request_id, guardian=owner, session=session_id,
                    disconnected=request.is_disconnected, allow_followup=False)
            else:
                quotes = new_context.material["currentQuotes"]
                outcome = yaya.local_turn(new_context) or (
                    yaya.Outcome(quotes[0], decision="LOCAL") if quotes else yaya.fallback("DEPENDENCY_UNAVAILABLE"))
            if new_guardian:
                receipt = outcome.public(input_redacted=new_context.input_projection.redacted)
                sticker_code = outcome.sticker_code
                emotion = outcome.emotion
            result = yaya.question_result(outcome)
            if outcome.memory_snapshot or outcome.book_request:
                memory_outcome = outcome
        else:
            result = await legacy_guidance(model, ask, payload, context, page_image, session, previous_question,
                                           confirmed_answer, earlier_pages, seen_questions, recent_turns)
    except asyncio.CancelledError:
        if new_context is not None:
            outcome = yaya.fallback("CLIENT_DISCONNECTED")
            await asyncio.shield(run_in_threadpool(finish_guidance, request, session_id, payload, digest, token,
                                                   yaya.question_result(outcome),
                                                   outcome.public(input_redacted=new_context.input_projection.redacted)
                                                   if new_guardian else None))
        raise
    except Exception as exc:
        # Keep private prompts and provider messages out of logs; record a definite failure for this key.
        logger.warning("guidance generation failed request_id=%s error=%s", request.state.request_id, type(exc).__name__)
        result = None

    consent_generation = new_context.consent_generation if new_context is not None and new_guardian else None
    # Retry only the short save transaction. The already obtained model result stays in memory.
    for _ in range(2):
        try:
            return await run_in_threadpool(finish_guidance, request, session_id, payload, digest, token,
                                           result, receipt, consent_generation, sticker_code,
                                           memory_generation, memory_outcome, emotion)
        except sqlite3.Error as exc:
            logger.warning("guidance database failure request_id=%s phase=save error=%s",
                           request.state.request_id, type(exc).__name__)
    return error(request, 503, "DEPENDENCY_UNAVAILABLE", "暂时无法保存引导结果，请先查询会话", retryable=True)


async def legacy_guidance(model, ask, payload, context, page_image, session, previous_question,
                          confirmed_answer, earlier_pages, seen_questions, recent_turns):
    context_args = dict(age_band=context["age_band"], topics=json.loads(context["topics_json"]),
                        page_text=context["body_text"])
    if page_image is not None:
        try:
            data, media_type = await run_in_threadpool(delivery_image, *page_image, "thumbnail")
        except (OSError, ValueError):
            pass
        else:
            if len(data) <= MAX_MODEL_IMAGE_BYTES and media_type in ("image/png", "image/jpeg", "image/webp"):
                context_args["page_image_url"] = f"data:{media_type};base64,{b64encode(data).decode('ascii')}"
    if ask:
        return await answer_question(model, input_text=payload.turn_text, **context_args)
    return await run_agent(model, feedback=payload.feedback,
                                 previous_question=previous_question, child_mode=session["mode"] == "CHILD_SOLO",
                                 confirmed_answer=confirmed_answer, earlier_pages=earlier_pages,
                                 seen_questions=seen_questions, recent_turns=recent_turns,
                                 **context_args)
