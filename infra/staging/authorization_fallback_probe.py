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
from app.api.v1.profiles import YAYA_CONSENT_NOTICE_VERSION
from app.db import yaya_agent as ledger
from app.services.yaya_agent import YayaAgent
from app.services.yaya_agent_config import MODEL, YayaSettings
from app.speech_config import SpeechSettings

ROOT = Path(__file__).resolve().parents[2]
EXPRESSION = "我觉得这片叶子是一床小被子。"


class ObservedAgent(YayaAgent):
    turns = 0

    async def turn(self, context, **kwargs):
        self.turns += 1
        self.last = await super().turn(context, **kwargs)
        return self.last


def probe(settings, *, self_service=False):
    if self_service:
        # Exercise production eligibility in this disposable app only. The staging service still uses allowlist.
        settings = replace(settings, mode="default", guardians=frozenset(), model_input_profiles=frozenset())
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
            def request(method, route, payload=None):
                response = client.request(method, "/api/v1" + route, json=payload,
                                          headers={"X-CSRF-Token": client.cookies.get("zhiya_csrf", "")})
                response.raise_for_status()
                return response.json()

            def post(route, payload):
                return request("POST", route, payload)

            def start(child_id):
                session_id = post("/reading-sessions", {
                    "childProfileId": child_id, "storyVersionId": seed.FIXTURE_ID, "mode": "PARENT_CHILD",
                })["data"]["readingSessionId"]
                route = f"/reading-sessions/{session_id}"
                rev = post(route + "/events", {"eventType": "STARTED", "pageNumber": 1,
                                               "expectedRevision": 0, "clientEventId": "start"})["data"]["revision"]
                return session_id, route, rev

            account = {"account": "synthetic-yaya-authorization", "password": "synthetic-authorization-test"}
            post("/auth/registrations", account)
            guardian = post("/auth/sessions", account)["data"]["accountId"]
            child = post("/child-profiles", {"ageBand": "AGE_3_4", "preferredMinutes": 10})["data"]["childProfileId"]
            allowed = settings
            if not self_service:
                allowed = replace(settings, guardians=frozenset({guardian}),
                                  model_input_profiles=frozenset({(guardian, child)}))
            agent = ObservedAgent(allowed, app.state.yaya_agent.gateway)
            app.state.yaya_agent = agent
            consent_route = f"/child-profiles/{child}/yaya-consent"
            confirmation = {"confirmed": True, "noticeVersion": YAYA_CONSENT_NOTICE_VERSION}
            stages = [
                ("ungranted", "PROFILE_CONSENT_REQUIRED"), ("granted", None),
                ("revoked", "PROFILE_CONSENT_REQUIRED"), ("expired", "PROFILE_CONSENT_REQUIRED"),
            ]
            if not self_service:
                agent.settings = replace(allowed, model_input_profiles=frozenset())
                stages.insert(0, ("unlisted", "PROFILE_NOT_AUTHORIZED"))
            initial = request("GET", consent_route)["data"]
            assert initial["status"] == "NOT_GRANTED"
            assert initial["deploymentEligible"] is self_service
            session, route, rev = start(child)
            for stage, expected in stages:
                if stage != "unlisted":
                    agent.settings = allowed
                if stage == "granted":
                    consent = request("PUT", consent_route, confirmation)["data"]
                    assert consent["status"] == "ACTIVE" and consent["deploymentEligible"]
                    assert consent["expiresAt"] > int(time.time() * 1000)
                    session, route, rev = start(child)
                elif stage == "revoked":
                    assert request("DELETE", consent_route)["data"]["status"] == "NOT_GRANTED"
                elif stage == "expired":
                    assert request("PUT", consent_route, confirmation)["data"]["status"] == "ACTIVE"
                    with closing(sqlite3.connect(path)) as db, db:
                        db.execute("UPDATE yaya_agent_input_consents SET expires_at=1 WHERE profile_id=?", (child,))
                    assert request("GET", consent_route)["data"]["status"] == "EXPIRED"
                payload = {"pageNumber": 1, "expectedRevision": rev, "inputText": EXPRESSION,
                           "clientEventId": f"authorization-{stage}"}
                # Both reading entry points must expose the same reason in the shared receipt.
                if stage == "ungranted":
                    result = post(route + "/questions", payload)
                    assert result["data"]["strategyType"] == expected
                else:
                    result = post(route + "/events", {**payload, "eventType": "ANSWER"})
                data, upstream = result["data"], agent.last.upstream
                rev = data["revision"]
                replay_verified = None
                if stage == "granted":
                    turns = agent.turns
                    replay = post(route + "/events", {**payload, "eventType": "ANSWER"})
                    assert replay["data"] == data and agent.turns == turns
                    replay_verified = True
                with closing(sqlite3.connect(path)) as db:
                    reserved = db.execute("SELECT settled_micros FROM yaya_agent_calls WHERE call_id=?",
                                          (result["requestId"],)).fetchall()
                    if stage == "granted":
                        assert db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (session,)
                                          ).fetchone() == (child,)
                        assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone() == (1,)
                    bound = ledger.pinned(db, session)
                receipt = data["agentReceipt"]
                assert bound and receipt["version"] == "2.0"
                record = json.dumps({
                    "stage": stage, "request_id": result["requestId"], "mode": settings.mode, "receipt": receipt,
                    "deployment_lists_empty": not (agent.settings.guardians or agent.settings.model_input_profiles),
                    "model": MODEL if upstream and upstream.text else None,
                    "provider_request_id": upstream.request_id if upstream else None,
                    "reserved": bool(reserved), "settled": bool(reserved and reserved[0][0] is not None),
                    "idempotent_replay": replay_verified,
                    "display": data.get("replyText", data.get("outputText")),
                }, ensure_ascii=False)
                if settings.model.model_api_key in record:
                    raise RuntimeError("Credential cannot be included in evidence")
                print(record, flush=True)
                if expected:
                    assert receipt["reason"] == expected and receipt["decision"] == "FALLBACK"
                    assert upstream is None and not reserved
                else:
                    assert receipt["decision"] in {"UNCHANGED", "REPLY_ONLY"}
                    assert upstream and upstream.text and upstream.request_id
                    assert len(reserved) == 1 and reserved[0][0] is not None, "Provider call was not settled"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-synthetic-staging", action="store_true")
    parser.add_argument("--self-service", action="store_true",
                        help="Exercise default eligibility in the disposable app with empty deployment lists")
    args = parser.parse_args()
    if (not args.approved_synthetic_staging or os.getenv("YAYA_AGENT2_STAGE") != "staging"
            or os.getenv("YAYA_AGENT2_MODE") != "allowlist"):
        parser.error("Run only in approved synthetic staging with its Beijing Flash configuration")
    probe(YayaSettings.from_env(), self_service=args.self_service)
