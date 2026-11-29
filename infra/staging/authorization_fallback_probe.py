"""Check the Yaya authorization boundary against real Flash using disposable synthetic data."""

import argparse
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

import seed
from app.config import Settings
from app.db import yaya_agent as ledger
from app.services.yaya_agent import YayaAgent
from app.services.yaya_agent_config import MODEL, YayaSettings
from app.speech_config import SpeechSettings

ROOT = Path(__file__).resolve().parents[2]
EXPRESSION = "我觉得这片叶子是一床小被子。"


class ObservedAgent(YayaAgent):
    async def turn(self, context, **kwargs):
        self.last = await super().turn(context, **kwargs)
        return self.last


def probe(settings):
    with tempfile.TemporaryDirectory(prefix="yaya-synthetic-authorization-") as tmp:
        path = Path(tmp) / "authorization.sqlite3"
        os.environ["ZHIYA_DB_PATH"] = str(path)
        with closing(sqlite3.connect(path)) as db:
            db.executescript((ROOT / "database/schema.sql").read_text(encoding="utf-8"))
        seed.DB = path
        seed.seed()

        from app.main import create_app

        app = create_app(Settings(), SpeechSettings(), yaya_settings=settings)
        with TestClient(app, base_url="https://testserver") as client:
            def post(route, payload):
                response = client.post("/api/v1" + route, json=payload,
                                       headers={"X-CSRF-Token": client.cookies.get("zhiya_csrf", "")})
                response.raise_for_status()
                return response.json()

            account = {"account": "synthetic-yaya-authorization", "password": "synthetic-authorization-test"}
            post("/auth/registrations", account)
            guardian = post("/auth/sessions", account)["data"]["accountId"]
            child = post("/child-profiles", {"ageBand": "AGE_3_4", "preferredMinutes": 10})["data"]["childProfileId"]
            pending = replace(settings, guardians=frozenset({guardian}), model_input_profiles=frozenset())
            allowed = replace(pending, model_input_profiles=frozenset({(guardian, child)}))
            agent = ObservedAgent(pending, app.state.yaya_agent.gateway)
            app.state.yaya_agent = agent
            for expected in ("PROFILE_NOT_AUTHORIZED", "PROFILE_CONSENT_REQUIRED", None):
                agent.settings = pending if expected == "PROFILE_NOT_AUTHORIZED" else allowed
                if expected is None:
                    ledger.grant_input_consent(guardian, child, int(time.time() * 1000) + 600_000)
                session = post("/reading-sessions", {"childProfileId": child, "storyVersionId": seed.FIXTURE_ID,
                                                       "mode": "PARENT_CHILD"})["data"]["readingSessionId"]
                route = f"/reading-sessions/{session}"
                rev = post(route + "/events", {"eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0,
                                              "clientEventId": "start"})["data"]["revision"]
                payload = {"pageNumber": 1, "expectedRevision": rev, "inputText": EXPRESSION,
                           "clientEventId": "authorization-probe"}
                # Both reading entry points must expose the same reason in the shared receipt.
                if expected == "PROFILE_CONSENT_REQUIRED":
                    result = post(route + "/questions", payload)
                    assert result["data"]["strategyType"] == expected
                else:
                    result = post(route + "/events", {**payload, "eventType": "ANSWER"})
                data, upstream = result["data"], agent.last.upstream
                with closing(sqlite3.connect(path)) as db:
                    reserved = db.execute("SELECT settled_micros FROM yaya_agent_calls WHERE call_id=?",
                                          (result["requestId"],)).fetchone()
                    bound = ledger.pinned(db, session)
                receipt = data["agentReceipt"]
                assert bound and receipt["version"] == "2.0"
                record = json.dumps({
                    "request_id": result["requestId"], "mode": settings.mode, "receipt": receipt,
                    "model": MODEL if upstream and upstream.text else None,
                    "provider_request_id": upstream.request_id if upstream else None,
                    "reserved": reserved is not None, "settled": bool(reserved and reserved[0] is not None),
                    "display": data.get("replyText", data.get("outputText")),
                }, ensure_ascii=False)
                if settings.model.model_api_key in record:
                    raise RuntimeError("Credential cannot be included in evidence")
                print(record, flush=True)
                if expected:
                    assert receipt["reason"] == expected and receipt["decision"] == "FALLBACK"
                    assert upstream is None and reserved is None
                else:
                    assert receipt["decision"] in {"UNCHANGED", "REPLY_ONLY"}
                    assert upstream and upstream.text and upstream.request_id
                    assert reserved is not None and reserved[0] is not None, "Provider call was not settled"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-synthetic-staging", action="store_true")
    args = parser.parse_args()
    if (not args.approved_synthetic_staging or os.getenv("YAYA_AGENT2_STAGE") != "staging"
            or os.getenv("YAYA_AGENT2_MODE") != "allowlist"):
        parser.error("Run only in approved synthetic staging with its Beijing Flash configuration")
    probe(YayaSettings.from_env())
