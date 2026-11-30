"""Measure two Flash settings through local ASGI using only the synthetic Gate 2 fixtures."""

import argparse
import getpass
import json
import logging
import math
import os
import re
import sqlite3
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from gate2_live_fixtures import BOOKS
from gate2_live_probe import git, seed

from app.config import Settings
from app.db import yaya_agent as ledger
from app.main import create_app
from app.model_gateway import MAX_RESPONSE_BYTES, ModelGateway
from app.services.yaya_agent import YayaAgent
from app.services.yaya_agent_config import MAX_OUTPUT_TOKENS, MODEL, WORKSPACE, YayaSettings
from app.speech_config import SpeechSettings

CASES = tuple((version, text) for version, (_, _, _, cases) in enumerate(BOOKS, 901_001)
              for page, _, text, _ in cases if page == 1)[:20]


class MeasuredStream(httpx.AsyncByteStream):
    def __init__(self, stream, row, started):
        self.stream, self.row, self.started = stream, row, started

    async def __aiter__(self):
        body = bytearray()
        try:
            async for chunk in self.stream:
                body.extend(chunk[:max(0, MAX_RESPONSE_BYTES - len(body))])
                yield chunk
        finally:
            self.row["model_ms"] = round((time.perf_counter() - self.started) * 1000, 2)
            try:
                response = json.loads(body)
            except (ValueError, UnicodeError):
                response = None
            if isinstance(response, dict):
                self.row.update(returned_model=response.get("model"), usage=response.get("usage"))
                self.row.setdefault("provider_request_id", response.get("request_id") or response.get("id"))
                choices = response.get("choices") or [{}]
                if isinstance(choices, list) and isinstance(choices[0], dict):
                    self.row["finish_reason"] = choices[0].get("finish_reason")

    async def aclose(self):
        await self.stream.aclose()


class MeasuredTransport(httpx.AsyncHTTPTransport):
    def __init__(self, endpoint, thinking):
        super().__init__(retries=0, trust_env=False)
        self.endpoint, self.thinking, self.calls = endpoint, thinking, []

    async def handle_async_request(self, request):
        payload = json.loads(request.content)
        if (str(request.url) != self.endpoint or request.method != "POST" or payload["model"] != MODEL
                or payload.get("max_completion_tokens") != MAX_OUTPUT_TOKENS
                or payload.get("enable_thinking") is not False):
            raise RuntimeError("Unexpected live request settings")
        if self.thinking:
            # Change only this benchmark arm. The application always sends false.
            payload["enable_thinking"] = True
            headers = {k: v for k, v in request.headers.items() if k.lower() != "content-length"}
            request = httpx.Request("POST", request.url, headers=headers, json=payload, extensions=request.extensions)
        started = time.perf_counter()
        row = {}
        self.calls.append(row)
        try:
            response = await super().handle_async_request(request)
        finally:
            row["model_ms"] = round((time.perf_counter() - started) * 1000, 2)
        row["provider_http"] = response.status_code
        provider_id = response.headers.get("x-request-id") or response.headers.get("x-dashscope-request-id")
        if provider_id:
            row["provider_request_id"] = provider_id
        if response.status_code == 200:
            response.stream = MeasuredStream(response.stream, row, started)
        return response


def percentiles(samples):
    ordered = sorted(samples)
    return {f"p{p}": ordered[math.ceil(len(ordered) * p / 100) - 1] for p in (50, 90, 95)} if ordered else {}


def measure(output, *, compare):
    with tempfile.TemporaryDirectory(prefix="yaya-latency-synthetic-") as directory:
        db_path = Path(directory) / "synthetic.sqlite3"
        os.environ.update(ZHIYA_DB_PATH=str(db_path), YAYA_AGENT2_STAGE="staging", YAYA_AGENT2_MODE="allowlist")
        with closing(sqlite3.connect(db_path)) as db, db:
            seed(db)
        ledger.install()
        app = create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings())
        with TestClient(app, base_url="https://testserver") as client:
            def write(row):
                item = json.dumps(row, ensure_ascii=False)
                if os.environ["YAYA_AGENT2_API_KEY"] in item:
                    raise RuntimeError("Unexpected credential in benchmark evidence")
                output.write(item + "\n")
                output.flush()

            def post(route, payload):
                response = client.post("/api/v1" + route, json=payload,
                                       headers={"X-CSRF-Token": client.cookies.get("zhiya_csrf", "")})
                if response.status_code != 201:
                    raise RuntimeError(f"Synthetic backend {route} returned HTTP {response.status_code}")
                return response.json()

            write({"revision": git("rev-parse", "HEAD"), "model": MODEL, "scope": "local_asgi_synthetic_beijing"})
            for thinking in (False, True) if compare else (False,):
                account = {"account": f"synthetic-latency-{int(thinking)}", "password": "synthetic-latency-local-only"}
                post("/auth/registrations", account)
                guardian = post("/auth/sessions", account)["data"]["accountId"]
                profile = post("/child-profiles", {"ageBand": "AGE_3_4", "preferredMinutes": 10})["data"]["childProfileId"]
                ledger.grant_input_consent(guardian, profile, time.time_ns() // 1_000_000 + 3_600_000,
                                           notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION)
                os.environ.update(YAYA_AGENT2_ALLOWLIST=str(guardian),
                                  YAYA_AGENT2_INPUT_ALLOWLIST=f"{guardian}:{profile}")
                settings = YayaSettings.from_env()
                transport = MeasuredTransport(settings.model.model_api_url, thinking)
                gateway = ModelGateway(settings.model, transport=transport)
                app.state.yaya_agent = YayaAgent(settings, gateway)
                rows = []
                try:
                    for i, (version, text) in enumerate(CASES, 1):
                        session = post("/reading-sessions", {"childProfileId": profile, "storyVersionId": version,
                                                              "mode": "PARENT_CHILD"})["data"]["readingSessionId"]
                        route = f"/reading-sessions/{session}/events"
                        post(route, {"eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0,
                                     "clientEventId": "start"})
                        before, started = len(transport.calls), time.perf_counter()
                        response = post(route, {"eventType": "ANSWER", "pageNumber": 1, "expectedRevision": 1,
                                                "clientEventId": "answer", "inputText": text})
                        backend_ms = round((time.perf_counter() - started) * 1000, 2)
                        calls = transport.calls[before:]
                        receipt = response["data"]["agentReceipt"]
                        if len(calls) != 1:
                            raise RuntimeError(f"Case {i} made {len(calls)} requests ({receipt['reason']})")
                        call = calls[0]
                        with closing(sqlite3.connect(db_path)) as db:
                            cost = db.execute(
                                "SELECT ceiling_micros, settled_micros, lease_until FROM yaya_agent_calls WHERE call_id=?",
                                (response["requestId"],),
                            ).fetchone()
                        if cost is None or cost[2] != 0:
                            raise RuntimeError(f"Case {i} did not settle its concurrency lease")
                        row = {"thinking": thinking, "case": i, "backend_ms": backend_ms, "receipt": receipt,
                               **call, "reserved_micros": cost[0], "settled_micros": cost[1]}
                        rows.append(row)
                        write(row)
                        print(f"Thinking={thinking} {i:02}/{len(CASES)} {backend_ms:.0f}ms "
                              f"{receipt['decision']} {receipt.get('reason') or ''}", flush=True)
                        if call.get("provider_http") in {400, 401, 403, 404, 429}:
                            raise RuntimeError(f"Provider returned HTTP {call['provider_http']}; stopped without retry")
                finally:
                    client.portal.call(gateway.__aexit__, None, None, None)
                write({"thinking": thinking, "attempts": len(rows), "timeout_s": settings.model.model_timeout_seconds,
                       "timeouts": sum(row["receipt"]["reason"] == "API_TIMEOUT" for row in rows),
                       "model_ms": percentiles([row["model_ms"] for row in rows]),
                       "backend_ms": percentiles([row["backend_ms"] for row in rows])})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--approved-synthetic-staging", required=True, action="store_true")
    parser.add_argument("--compare-thinking", action="store_true")
    args = parser.parse_args()
    workspace = args.workspace.strip()
    endpoint = f"https://{workspace}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"
    if not WORKSPACE.fullmatch(endpoint):
        parser.error("Specify a dedicated Beijing workspace ID starting with ws- or llm-")
    if git("status", "--porcelain", "--", "backend/app", "database"):
        parser.error("Commit the candidate backend before collecting live evidence")
    key = (os.getenv("YAYA_AGENT2_API_KEY") or
           getpass.getpass("Approved Beijing synthetic-test API key (hidden): ")).strip()
    if (not re.fullmatch(r"[!-~]{12,}", key) or key.startswith("synthetic-")
            or key in (os.getenv("MODEL_API_KEY"), os.getenv("DASHSCOPE_API_KEY"))):
        parser.error("Use the dedicated synthetic-test key")
    os.environ.update(YAYA_AGENT2_API_KEY=key, YAYA_AGENT2_API_URL=endpoint,
                      YAYA_AGENT2_LEDGER_SECRET=uuid.uuid4().hex + uuid.uuid4().hex,
                      YAYA_AGENT2_GUARDIAN_CALLS="40", YAYA_AGENT2_SESSION_CALLS="20",
                      YAYA_AGENT2_DAILY_MICROS="1000000", YAYA_AGENT2_MODEL_TIMEOUT_SECONDS="8")
    logging.getLogger("zhiya").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with args.evidence.open("x", encoding="utf-8") as output:
        measure(output, compare=args.compare_thinking)


if __name__ == "__main__":
    main()
