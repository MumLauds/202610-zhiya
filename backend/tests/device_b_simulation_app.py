"""Test-only HTTP harness. Never imported by app.main or production startup.

The harness uses the caller's disposable SQLite fixture, explicit synthetic
policies and clock. No supplier gateway, provider callback, environment
credential lookup, background worker or production network listener.
"""
import asyncio
import hashlib
import sqlite3
from contextlib import asynccontextmanager, contextmanager, suppress
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import Response

from app.api.v1.devices import read_body, failure, success, NO_STORE
from app.services import device_paid_draft as paid
from app.services import device_ask_execution_draft as ask
from app.services import device_ask_result_draft as results
from app.services import device_asr_draft as asr
from app.services import device_tts_draft as tts
from app.services.device_auth import DeviceAuthError, authenticate_device
from app.services.device_voice_draft import read_asr_request
from app.services.device_reading import build_assignment
from app.services.device_capability_draft import project_simulated_capabilities
from app.services.device_execution_capability_draft import bind_execution, check_execution, check_original_key
from app.services.device_b_recovery_draft import recover_abandoned


def build_simulation_app(*, db_path, config, settings, ask_policy, voice_policy, clock, simulation_cost_limits=None):
    transcripts=asr.TranscriptCache()
    audio=tts.AudioCache()

    @contextmanager
    def transaction(write=False):
        db=sqlite3.connect(db_path.as_uri()+"?mode=rw",uri=True)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                # Refuse databases which have not been explicitly prepared by
                # the disposable fixture. No migrations or automatic grants.
                if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='draft_ask_results' AND type='table'").fetchone():
                    raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
                yield db
        finally:
            db.close()

    # This bounded test-process maintenance does not run on every HTTP read.
    # Changes in authority conservatively evict all optional RAM artifacts.
    # Store only the digest, not a second copy of consent records or tokens.
    authority_stamp=None

    def maintain():
        nonlocal authority_stamp
        now=clock()
        transcripts.expire(now)
        audio.expire(now)
        try:
            with transaction(True) as db:
                recover_abandoned(db,now)
                digest=hashlib.sha256()
                for query in (
                    "SELECT * FROM draft_device_b_gate ORDER BY operation",
                    "SELECT * FROM draft_device_voice_epochs ORDER BY profile_id",
                    "SELECT profile_id,operation,generation,policy_generation,granted_at,expires_at FROM draft_device_voice_consents ORDER BY profile_id,operation",
                    "SELECT profile_id,consent_generation,granted_at,expires_at,notice_version FROM yaya_agent_input_consents ORDER BY profile_id",
                    "SELECT generation,status,auth_epoch,token_expires_at FROM device_pairings ORDER BY generation",
                    "SELECT id,status,current_page_no,revision FROM reading_sessions ORDER BY id",
                ):
                    for row in db.execute(query):
                        digest.update(repr(tuple(row)).encode())
                    digest.update(b"\0")
                stamp=digest.digest()
            if authority_stamp is not None and stamp!=authority_stamp:
                transcripts.clear()
                audio.clear()
            authority_stamp=stamp
        except (sqlite3.Error,DeviceAuthError):
            transcripts.clear()
            audio.clear()
            raise

    async def maintenance_loop():
        while True:
            await asyncio.sleep(1)
            try:
                maintain()
            except (sqlite3.Error,DeviceAuthError):
                # Fail closed for RAM delivery; later tick can retry cleanup.
                continue

    @asynccontextmanager
    async def lifespan(_app):
        maintain()
        worker=asyncio.create_task(maintenance_loop())
        try:
            yield
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
            transcripts.clear()
            audio.clear()

    app=FastAPI(lifespan=lifespan)
    app.state.maintain=maintain
    app.state.audio_cache=audio
    app.state.transcript_cache=transcripts

    @app.middleware("http")
    async def context(request,call_next):
        request.state.request_id=uuid4().hex
        try:
            response=await call_next(request)
        except DeviceAuthError as exc:
            response=failure(request,exc)
        except sqlite3.Error:
            response=failure(request,DeviceAuthError(503 if request.method=="GET" else 504,
                             "DEPENDENCY_UNAVAILABLE" if request.method=="GET" else "REQUEST_OUTCOME_UNKNOWN"))
        response.headers.update(NO_STORE)
        response.headers["X-Request-ID"]=request.state.request_id
        if request.url.path.startswith("/api/v1/devices/me/media/"):
            response.headers["X-Content-Type-Options"]="nosniff"
        return response

    def headers(request):
        if request.query_params.multi_items():
            raise DeviceAuthError(422,"VALIDATION_ERROR")
        return dict(authorization=request.headers.getlist("authorization"),
                    cookies=request.headers.getlist("cookie"),now_ms=clock())

    def key(request):
        values=request.headers.getlist("idempotency-key")
        if len(values)!=1:
            raise DeviceAuthError(422,"VALIDATION_ERROR")
        return paid.request_key(values[0])

    def voice_scope(fields,h):
        return dict(h,session=fields["readingSessionId"],page=fields["pageNumber"],
                    revision=fields["revision"],policy=voice_policy)

    def snapshot(db,h,operation=None):
        value=project_simulated_capabilities(db,config,settings,ask_policy=ask_policy,
                                             voice_policy=voice_policy,**h)
        if operation is not None and value["capabilities"].get(operation)!="AVAILABLE":
            raise DeviceAuthError(403,"FORBIDDEN")
        return value

    def original(db,h,operation,original_key):
        value=snapshot(db,h,operation)
        principal=authenticate_device(db,config,required_scope="assignment:read",**h)
        check_original_key(db,principal.generation,operation,original_key,value)

    def finish_guard(db,h,operation,marker):
        try:
            check_execution(db,marker.execution_id,snapshot(db,h,operation))
            return True
        except DeviceAuthError:
            # No delivery under a changed capability. The caller still closes
            # the already committed simulated execution and ledger.
            return False

    prefix="/api/v1/devices/me"

    @app.get(prefix+"/assignment")
    async def assignment(request:Request):
        await read_body(request,False)
        h=headers(request)
        with transaction(True) as db:
            value=build_assignment(db,config,**h)
            value.update(snapshot(db,h))
        return success(request,value,200)

    @app.post(prefix+"/questions")
    async def question(request:Request):
        h=headers(request)
        body=await read_body(request,True)
        h=headers(request)
        with transaction(True) as db:
            cap=snapshot(db,h,"ask")
            digest=paid.question_request(body)
            principal=authenticate_device(db,config,required_scope="assignment:read",**h)
            existing=db.execute("""SELECT execution_id FROM draft_device_paid_receipts
                WHERE generation=? AND operation='ask' AND client_key=?""",
                (principal.generation,body["clientEventId"])).fetchone()
            if existing:
                check_execution(db,existing[0],cap)
                replay=results.read_simulated_receipt(db,config,settings,key=body["clientEventId"],
                    policy=ask_policy,expected_digest=digest,**h)
                if replay["state"]=="SUCCEEDED" and replay["result"] is not None:
                    return success(request,replay["result"],201)
                if replay["state"]=="SUCCEEDED":
                    raise DeviceAuthError(409,"PAID_RESULT_UNAVAILABLE")
                raise DeviceAuthError(409,"SESSION_CONFLICT")
            marker=ask.admit_simulation(db,config,settings,body=body,policy=ask_policy,**h)
            bind_execution(db,marker.execution_id,cap)
        # Separate committed dispatch and result transactions. No actual call.
        with transaction(True) as db:
            h=headers(request)
            if finish_guard(db,h,"ask",marker):
                saved=results.commit_simulated_result(db,marker,config,settings,
                                                       body=body,policy=ask_policy,**h)
            else:
                ask.finish_simulated_ask(db,marker,config,settings,outcome="FAILED",
                                        actual_micros=0,body=body,policy=ask_policy,**h)
                saved=None
        if saved is None:
            raise DeviceAuthError(504,"REQUEST_OUTCOME_UNKNOWN")
        with transaction(True) as db:
            h=headers(request)
            original(db,h,"ask",body["clientEventId"])
            receipt=results.read_simulated_receipt(db,config,settings,key=body["clientEventId"],
                                                     policy=ask_policy,**h)
        if receipt["state"]!="SUCCEEDED" or receipt["result"] is None:
            raise DeviceAuthError(409,"SESSION_CONFLICT")
        return success(request,receipt["result"],201)

    @app.post(prefix+"/voice/transcriptions")
    async def transcription(request:Request):
        h=headers(request)
        # Authenticate before reading the bounded recording.
        with transaction() as db:
            authenticate_device(db,config,required_scope="assignment:read",**h)
        original,fields=await read_asr_request(request)
        h=headers(request)
        scope=voice_scope(fields,h)
        with transaction(True) as db:
            cap=snapshot(db,h,"asr")
            marker=asr.begin_asr(db,config,key=original,audio=fields["file"],
                                 simulation_cost_limits=simulation_cost_limits,**scope)
            bind_execution(db,marker.execution_id,cap)
        with transaction(True) as db:
            h=headers(request)
            allowed=finish_guard(db,h,"asr",marker)
            entry=asr.finish_asr(db,marker,config,outcome="SUCCEEDED" if allowed else "FAILED",
                                 **voice_scope(fields,h))
        if entry is None:
            raise DeviceAuthError(504,"REQUEST_OUTCOME_UNKNOWN")
        maintain()
        transcripts.publish_after_commit(entry)
        with transaction(True) as db:
            h=headers(request)
            check_execution(db,marker.execution_id,snapshot(db,h,"asr"))
            receipt=asr.recover_asr(db,config,transcripts,key=original,**voice_scope(fields,h))
        if receipt["result"] is None:
            raise DeviceAuthError(409,"SESSION_CONFLICT")
        return success(request,receipt["result"],200)

    @app.post(prefix+"/voice/syntheses")
    async def synthesis(request:Request):
        h=headers(request)
        original=key(request)
        body=await read_body(request,True)
        h=headers(request)
        with transaction(True) as db:
            cap=snapshot(db,h,"tts")
            marker=tts.begin_tts(db,config,key=original,body=body,policy=voice_policy,
                                 simulation_cost_limits=simulation_cost_limits,**h)
            bind_execution(db,marker.execution_id,cap)
        with transaction(True) as db:
            h=headers(request)
            allowed=finish_guard(db,h,"tts",marker)
            entry=tts.finish_tts(db,marker,config,policy=voice_policy,
                                 outcome="SUCCEEDED" if allowed else "FAILED",**h)
        if entry is None:
            raise DeviceAuthError(504,"REQUEST_OUTCOME_UNKNOWN")
        maintain()
        audio.publish_after_commit(entry)
        with transaction(True) as db:
            h=headers(request)
            check_execution(db,marker.execution_id,snapshot(db,h,"tts"))
            receipt=tts.recover_tts(db,config,audio,key=original,body=body,
                                    policy=voice_policy,**h)
        if receipt["result"] is None:
            raise DeviceAuthError(409,"SESSION_CONFLICT")
        return success(request,receipt["result"],201)

    @app.get(prefix+"/paid-operations/{operation}")
    async def receipt(request:Request,operation:str):
        h=headers(request)
        original=key(request)
        await read_body(request,False)
        with transaction(True) as db:
            principal=authenticate_device(db,config,required_scope="assignment:read",**h)
            if operation not in ("ask","asr","tts"):
                raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
            cap=snapshot(db,h,operation)
            check_original_key(db,principal.generation,operation,original,cap)
            if operation=="ask":
                data=results.read_simulated_receipt(db,config,settings,key=original,policy=ask_policy,**h)
            elif operation in ("asr","tts"):
                row=db.execute("SELECT current_page_no,revision FROM reading_sessions WHERE id=?",
                               (principal.session_id,)).fetchone()
                if not row:
                    raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
                fields=dict(readingSessionId=principal.session_id,pageNumber=row[0],revision=row[1])
                if operation=="asr":
                    data=asr.recover_asr(db,config,transcripts,key=original,**voice_scope(fields,h))
                else:
                    data=tts.recover_tts(db,config,audio,key=original,body=fields,policy=voice_policy,**h)
            else:
                raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
        return success(request,data,200)

    @app.get(prefix+"/media/{resource_key}")
    async def media(request:Request,resource_key:str):
        h=headers(request)
        await read_body(request,False)
        def checked_audio():
            with transaction(True) as db:
                h=headers(request)
                authenticate_device(db,config,required_scope="assignment:read",**h)
                try:
                    cap=snapshot(db,h,"tts")
                    entry=audio.get(resource_key,h["now_ms"])
                    if entry is None:
                        raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
                    check_execution(db,entry.marker.execution_id,cap)
                    return tts.read_audio(db,config,audio,resource_key=resource_key,policy=voice_policy,**h)
                except DeviceAuthError as exc:
                    if exc.status in (401,503):
                        raise
                    raise DeviceAuthError(404,"RESOURCE_NOT_FOUND") from None
        wav=checked_audio()

        class CheckedAudioResponse(Response):
            async def __call__(self,scope,receive,send):
                try:
                    if checked_audio()!=wav:
                        raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
                except DeviceAuthError as exc:
                    denied=failure(request,exc)
                    denied.headers["X-Content-Type-Options"]="nosniff"
                    return await denied(scope,receive,send)
                await super().__call__(scope,receive,send)

        return CheckedAudioResponse(wav,media_type="audio/wav",headers=NO_STORE)

    return app
