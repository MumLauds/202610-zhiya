"""Standalone bounded multi-turn adult hardware demo, never registered in app.main.

Private TLS listener, operator-issued RAM-only session token, fictional page only.
No child records, device pairing tokens, production DB, formal B grants or
synthetic billing records. At most fifty explicit attempts per process, one ASR + model + TTS each.
A new turn requires generation-bound reset. No automatic paid retries.
"""
import argparse
import asyncio
import hmac
import ipaddress
import re
import secrets
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
import uvicorn

from app.api.v1.devices import read_body
from app.errors import ServiceError
from app.model_gateway import ModelGateway
from app.services.device_agent_preflight import DEVICE_PROMPT, device_turn_schema, project_device_ask
from app.services.device_auth import DeviceAuthError
from app.services.device_paid_draft import QUESTIONS
from app.services.device_voice_draft import read_asr_request
from app.services.h13_adult_demo import (
    DemoRejected, canonical_device_wav, load_demo_settings, prepared_demo, select_question,
)
from app.voice_gateway import VoiceGateway

SESSION_SECONDS = 24 * 60 * 60
TURN_SECONDS = 300
MAX_TURNS = 50
AUDIO_SECONDS = 120
PREFIX = "/h13-demo"
NO_STORE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
PRIVATE_NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def valid_token(token):
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]", token) is not None


def private_bind(value):
    try:
        address = ipaddress.IPv4Address(value)
        return any(address in net for net in PRIVATE_NETS)
    except ipaddress.AddressValueError:
        return False


class AdultTurn:
    """Owned exclusively by the one ASGI event loop. No thread/shared workers."""
    def __init__(self, speech, model, clock):
        self.speech, self.model, self.clock = speech, model, clock
        self.deadline = clock() + SESSION_SECONDS
        self.audio_until = 0.0
        self.turn_until = self.deadline
        self.generation = 1
        self.state = "READY"
        self.question = 0
        self.audio = None
        self.task = None

    def discard(self, state):
        self.state = state
        self.audio = None
        self.question = 0
        if self.task and not self.task.done() and self.task is not asyncio.current_task():
            self.task.cancel()

    def check(self):
        now = self.clock()
        if now >= self.deadline:
            self.discard("EXPIRED")
        elif self.state not in ("READY", "FAILED", "RESETTING", "EXHAUSTED", "EXPIRED", "CANCELLED") and (
            now >= self.turn_until or (self.state == "AUDIO_READY" and now >= self.audio_until)
        ):
            self.discard("FAILED")
        return self.state not in ("EXPIRED", "CANCELLED", "EXHAUSTED")

    def view(self):
        self.check()
        remaining = self.deadline if self.state in ("READY", "FAILED", "RESETTING", "EXHAUSTED") else min(self.deadline, self.turn_until)
        if self.state == "AUDIO_READY":
            remaining = min(remaining, self.audio_until)
        return {"state": self.state, "questionCode": self.question,
                "turnId": self.generation,
                "sessionRemainingMs": max(0, int((self.deadline - self.clock()) * 1000)),
                "remainingMs": max(0, int((remaining - self.clock()) * 1000))}

    async def reset(self, generation):
        if generation != self.generation or self.state == "RESETTING":
            raise DeviceAuthError(409, "SESSION_CONFLICT")
        self.discard("RESETTING")
        # Never start a new paid turn while the previous task is still alive.
        if self.task and not self.task.done():
            try:
                await asyncio.wait({self.task}, timeout=1)
            finally:
                if self.state == "RESETTING":
                    self.state = "FAILED"
            if not self.task.done():
                raise DeviceAuthError(409, "SESSION_CONFLICT")
        if not self.check():
            raise DeviceAuthError(403, "CAPABILITY_UNAVAILABLE")
        self.task = None
        self.audio_until = 0.0
        self.turn_until = self.deadline
        if self.generation >= MAX_TURNS:
            self.discard("EXHAUSTED")
        else:
            self.generation += 1
            self.state = "READY"

    async def recognize(self, recording):
        try:
            if not self.check() or self.state != "ASR_RUNNING":
                return
            print("H13 ASR_STARTED", flush=True)
            result = await self.speech.transcribe(audio=recording, media_type="audio/wav")
            question = select_question(result.text)
            if self.check() and self.state == "ASR_RUNNING":
                self.question = QUESTIONS.index(question) + 1
                self.state = "CONFIRM"
                print("H13 ASR_MATCHED", flush=True)
        except asyncio.CancelledError:
            raise
        except DemoRejected:
            if self.state == "ASR_RUNNING":
                print("H13 ASR_NOT_MATCHED", flush=True)
                self.discard("FAILED")
        except (ServiceError, ValueError):
            if self.state == "ASR_RUNNING":
                print("H13 ASR_FAILED", flush=True)
                self.discard("FAILED")
        except Exception:
            if self.state == "ASR_RUNNING":
                print("H13 ASR_FAILED", flush=True)
                self.discard("FAILED")

    async def answer(self, question):
        stage = "AGENT"
        try:
            if not self.check() or self.state != "ANSWER_RUNNING":
                return
            req = prepared_demo(QUESTIONS[question - 1])
            print("H13 AGENT_STARTED", flush=True)
            reply = await self.model.generate_detailed(
                input_text=req.question, context_text=req.context_text, system_prompt=DEVICE_PROMPT,
                json_schema=device_turn_schema(), require_model_match=True,
                max_output_token_budget=req.output_bound,
            )
            text = project_device_ask(req, reply)
            if text is None:
                raise DemoRejected("MODEL_OUTPUT_REJECTED")
            if not self.check() or self.state != "ANSWER_RUNNING":
                return
            stage = "TTS"
            print("H13 TTS_STARTED", flush=True)
            raw = await self.speech.synthesize(text=text)
            wav = canonical_device_wav(raw)
            if self.check() and self.state == "ANSWER_RUNNING":
                self.audio = wav
                self.audio_until = min(self.deadline, self.clock() + AUDIO_SECONDS)
                self.state = "AUDIO_READY"
                print("H13 AUDIO_READY", flush=True)
        except asyncio.CancelledError:
            raise
        except (DemoRejected, ServiceError, ValueError):
            if self.state == "ANSWER_RUNNING":
                print("H13 " + stage + "_FAILED", flush=True)
                self.discard("FAILED")
        except Exception:
            if self.state == "ANSWER_RUNNING":
                print("H13 " + stage + "_FAILED", flush=True)
                self.discard("FAILED")

    async def maintenance(self):
        while True:
            self.check()
            await asyncio.sleep(0.1)


def build_demo_app(*, speech, model, token, clock=time.monotonic):
    """Testable isolated factory. Never import into the production app."""
    if not valid_token(token):
        raise ValueError("invalid demo token")
    turn = AdultTurn(speech, model, clock)

    @asynccontextmanager
    async def lifespan(_):
        cleanup = asyncio.create_task(turn.maintenance())
        try:
            yield
        finally:
            cleanup.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup
            turn.discard("CANCELLED")
            if turn.task:
                with suppress(asyncio.CancelledError):
                    await turn.task

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def response(request, status=200):
        return JSONResponse({"data": turn.view(), "requestId": request.state.request_id},
                            status_code=status, headers=NO_STORE)

    def require(request):
        auth = request.headers.getlist("authorization")
        if (request.headers.getlist("cookie") or request.query_params.multi_items() or len(auth) != 1
                or not auth[0].isascii() or not hmac.compare_digest(auth[0], "Bearer " + token)):
            raise DeviceAuthError(401, "AUTH_REQUIRED")
        if not turn.check():
            raise DeviceAuthError(403, "CAPABILITY_UNAVAILABLE")

    @app.middleware("http")
    async def guard(request, call_next):
        request.state.request_id = secrets.token_hex(12)
        try:
            result = await call_next(request)
        except DeviceAuthError as exc:
            result = JSONResponse({"error": {"code": exc.code, "message": "Demo request rejected",
                                             "retryable": False},
                                   "requestId": request.state.request_id},
                                  status_code=exc.status)
        except Exception:
            result = JSONResponse({"error": {"code": "DEPENDENCY_UNAVAILABLE",
                                             "message": "Demo request failed", "retryable": False},
                                   "requestId": request.state.request_id}, status_code=503)
        result.headers.update(NO_STORE)
        return result

    @app.post(PREFIX + "/recording")
    async def recording(request: Request):
        require(request)
        generation = turn.generation
        if turn.state != "READY" or request.headers.getlist("idempotency-key") != [f"adult-turn-{generation}"]:
            # An old or duplicate POST cannot consume a new generation.
            raise DeviceAuthError(409, "SESSION_CONFLICT")
        turn.state = "READING"
        turn.turn_until = min(turn.deadline, turn.clock() + TURN_SECONDS)
        try:
            _, fields = await read_asr_request(request)
            if (fields["readingSessionId"], fields["pageNumber"], fields["revision"]) != (1, 1, generation):
                raise DeviceAuthError(422, "VALIDATION_ERROR")
            require(request)
            if turn.generation != generation or turn.state != "READING":
                raise DeviceAuthError(409, "SESSION_CONFLICT")
            turn.state = "ASR_RUNNING"
            turn.task = asyncio.create_task(turn.recognize(fields["file"]))
        except BaseException:
            if turn.generation == generation and turn.state == "READING":
                turn.discard("FAILED")
            raise
        return response(request, 202)

    @app.get(PREFIX + "/status")
    async def status(request: Request):
        require(request)
        async with asyncio.timeout(3):
            await read_body(request, False)
        require(request)
        return response(request)

    @app.post(PREFIX + "/confirm")
    async def confirm(request: Request):
        require(request)
        async with asyncio.timeout(3):
            body = await read_body(request, True)
        require(request)
        if (turn.state != "CONFIRM" or type(body) is not dict or set(body) != {"questionCode", "turnId"}
                or type(body["turnId"]) is not int or body["turnId"] != turn.generation
                or type(body["questionCode"]) is not int or body["questionCode"] != turn.question):
            raise DeviceAuthError(409, "SESSION_CONFLICT")
        turn.state = "ANSWER_RUNNING"
        turn.task = asyncio.create_task(turn.answer(turn.question))
        return response(request, 202)

    @app.get(PREFIX + "/audio")
    async def audio(request: Request):
        require(request)
        async with asyncio.timeout(3):
            await read_body(request, False)
        require(request)
        if turn.state != "AUDIO_READY" or turn.audio is None:
            raise DeviceAuthError(404, "RESOURCE_NOT_FOUND")

        class CheckedAudio(Response):
            async def __call__(self, scope, receive, send):
                # Authorization and expiry rechecked before ASGI response start.
                if not turn.check() or turn.state != "AUDIO_READY" or turn.audio is not self.body:
                    denied = Response(status_code=404, headers=NO_STORE)
                    return await denied(scope, receive, send)
                await super().__call__(scope, receive, send)

        return CheckedAudio(turn.audio, media_type="audio/wav", headers=NO_STORE)

    @app.post(PREFIX + "/cancel")
    async def cancel(request: Request):
        require(request)
        async with asyncio.timeout(3):
            body = await read_body(request, True)
        require(request)
        if (type(body) is not dict or set(body) not in ({"turnId"}, {"turnId", "endSession"})
                or type(body["turnId"]) is not int
                or ("endSession" in body and body["endSession"] is not True)):
            raise DeviceAuthError(422, "VALIDATION_ERROR")
        if body["turnId"] != turn.generation:
            raise DeviceAuthError(409, "SESSION_CONFLICT")
        if body.get("endSession") is True:
            turn.discard("CANCELLED")
        else:
            await turn.reset(body["turnId"])
        return response(request)

    return app


async def serve(args):
    speech_settings, model_settings = load_demo_settings()
    token = secrets.token_urlsafe(32)
    # Deliberate one-time provisioning on the operator's local console only.
    print("H13 成人测试会话令牌（24 小时内最多 50 轮，仅输入 ESP32 隐藏提示）：", token, flush=True)
    async with VoiceGateway(speech_settings) as speech, ModelGateway(model_settings) as model:
        app = build_demo_app(speech=speech, model=model, token=token)
        server = uvicorn.Server(uvicorn.Config(
            app, host=args.bind, port=args.port, ssl_certfile=str(args.cert), ssl_keyfile=str(args.key),
            workers=1, access_log=False, proxy_headers=False, limit_concurrency=6,
            timeout_keep_alive=2, log_level="warning",
        ))
        await server.serve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", required=True, help="Explicit RFC1918 private IPv4 address")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--cert", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--adult-consent", action="store_true")
    args = parser.parse_args()
    if (not args.adult_consent or not private_bind(args.bind) or not 1 <= args.port <= 65535
            or not args.cert.is_file() or not args.key.is_file()):
        parser.error("require adult consent, private IPv4 and explicit TLS certificate/key")
    print("仅成人自录非敏感固定问题。录音送语音供应商；确认后发送固定题与虚构书证至模型。"
          "每进程最多五十轮，每轮最多一次 ASR、Agent 和 TTS，可能产生测试费用。不得使用儿童数据或生产密钥。")
    if input("成人本人同意且专用测试额度已确认？输入 YES：").strip() != "YES":
        return 1
    try:
        asyncio.run(serve(args))
    except DemoRejected:
        print("DEMO_CONFIG_REQUIRED")
        return 1
    except ValueError:
        print("DEMO_STARTUP_CONFIG_INVALID")
        return 1
    except (OSError, ServiceError):
        print("DEMO_STARTUP_DEPENDENCY_FAILED")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
