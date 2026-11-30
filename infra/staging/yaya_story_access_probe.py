"""Exercise story admission through the API with synthetic books and profiles."""

import argparse
import json
import os
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import seed as staging_seed
from .gate1_live_probe import Capture

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = staging_seed.FIXTURE_ID
ORIGINAL, CONTINUATION = LIBRARY + 1, LIBRARY + 2
SOURCE_PAGES = (
    "小鹿把白石子放进木盒。", "没走的岔路上摆着紫色陶罐。", "小兔在桥栏上挂了橙色丝带。",
    "小獾把雨伞留在门边。", "小鹿把绿绳挂在窗边。", "旧版本结尾出现银色风筝。",
)
CONTINUATION_PAGE = "小兔把铜铃放进竹篮。"
UNREAD_CONTINUATION = "第二天，蓝瓷杯出现在厨房里。"


def seed_pages(db, version, pages):
    db.executemany("""INSERT INTO story_pages
        (version_id, page_no, body_text, image_ref, default_next_page_number)
        VALUES (?, ?, ?, '', ?)""",
                   [(version, number, text, number + 1 if number < len(pages) else None)
                    for number, text in enumerate(pages, 1)])


def call(client, method, route, status, **payload):
    headers = {"X-CSRF-Token": client.cookies.get("zhiya_csrf", "")}
    options = {"json": payload} if payload else {}
    response = client.request(method, "/api/v1" + route, headers=headers, **options)
    assert response.status_code == status, (method, route, response.status_code, response.text)
    body = response.json()
    return body["data"] if status < 400 else body["error"]["code"]


def register_profile(client, account):
    credentials = {"account": account, "password": "synthetic-story-access-password"}
    call(client, "POST", "/auth/registrations", 201, **credentials)
    guardian = call(client, "POST", "/auth/sessions", 201, **credentials)["accountId"]
    profile = call(client, "POST", "/child-profiles", 201, ageBand="AGE_3_4", preferredMinutes=10)["childProfileId"]
    return guardian, profile


def run(root, model, transport, calls, emit, *, interval=0):
    from app.config import Settings
    from app.db import yaya_agent as ledger
    from app.main import create_app
    from app.model_gateway import ModelGateway
    from app.services.yaya_agent import PROMPT_HASH, YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings
    from app.speech_config import SpeechSettings

    database = root / "story-access.sqlite3"
    media = root / "media"
    media.mkdir()
    cover_mapping = root / "cover-map.json"
    cover_mapping.write_text("[]", encoding="utf-8")
    with patch.dict(os.environ, {"ZHIYA_DB_PATH": str(database), "ZHIYA_MEDIA_ROOT": str(media),
                                "ZHIYA_COVER_MAPPING_PATH": str(cover_mapping), "YAYA_AGENT2_STAGE": "staging"}):
        with closing(sqlite3.connect(database)) as db, db:
            db.executescript((ROOT / "database/schema.sql").read_text(encoding="utf-8"))
        with patch.object(staging_seed, "DB", database):
            staging_seed.seed()
        ledger.install()
        app = create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings())
        gateway = ModelGateway(model, transport=transport)
        with TestClient(app, base_url="https://testserver") as owner, TestClient(app, base_url="https://testserver") as other:
            try:
                guardian, profile = register_profile(owner, "synthetic-story-owner")
                outsider, outsider_profile = register_profile(other, "synthetic-other-owner")
                sibling = call(owner, "POST", "/child-profiles", 201, ageBand="AGE_3_4",
                               preferredMinutes=12)["childProfileId"]
                app.state.yaya_agent = YayaAgent(YayaSettings(
                    mode="allowlist", guardians=frozenset({guardian, outsider}), model=model,
                    model_input_profiles=frozenset({(guardian, profile), (guardian, sibling), (outsider, outsider_profile)}),
                    ledger_secret="synthetic-story-access-ledger-key",
                ), gateway)
                for client, profile_id in ((owner, profile), (owner, sibling), (other, outsider_profile)):
                    result = call(client, "PUT", f"/child-profiles/{profile_id}/yaya-consent", 200, confirmed=True,
                                  noticeVersion=ledger.YAYA_CONSENT_NOTICE_VERSION)
                    assert result["status"] == "ACTIVE"

                def create(client, profile_id, version, status=201, **extra):
                    return call(client, "POST", "/reading-sessions", status, childProfileId=profile_id,
                                storyVersionId=version, mode="PARENT_CHILD", **extra)

                def open_book(version):
                    sid = create(owner, profile, version)["readingSessionId"]
                    call(owner, "POST", f"/reading-sessions/{sid}/events", 201,
                         eventType="STARTED", pageNumber=1, expectedRevision=0, clientEventId="start")
                    return sid

                def ask(case, sid, page, revision, prompt, expected=None, *, events=False):
                    if calls and interval:
                        time.sleep(interval)
                    size = len(calls)
                    path = "events" if events else "questions"
                    payload = {"eventType": "ANSWER"} if events else {}
                    with patch.object(app.state.yaya_agent, "turn", wraps=app.state.yaya_agent.turn) as turn:
                        result = call(owner, "POST", f"/reading-sessions/{sid}/{path}", 201, **payload,
                                      pageNumber=page, expectedRevision=revision, clientEventId=case, inputText=prompt)
                    if expected is None:
                        receipt = result["agentReceipt"]
                        assert len(calls) == size, case
                        assert receipt["decision"] == "FALLBACK" and receipt["reason"] == "BOOK_SOURCE_NOT_ALLOWED", case
                        emit({"case": case, "attempts": 0, "receipt": receipt})
                        return result["revision"], turn.await_args.args[0].material
                    wire = calls[-1] if len(calls) == size + 1 else {}
                    envelope = json.loads(wire.get("raw_response") or "{}")
                    receipt = result["agentReceipt"]
                    response = result.get("replyText") if events else result.get("outputText")
                    user = wire["messages"][-1]["content"] if wire else ""
                    context_text = user.partition("\n")[2].partition("\n\n用户输入：\n")[0]
                    context = json.loads(context_text) if context_text else {}
                    emit({"case": case, "attempts": len(calls) - size, "http_status": wire.get("http_status"),
                          "model": envelope.get("model"), "provider_request_id": wire.get("provider_request_id")
                          or envelope.get("id"), "prompt_hash": PROMPT_HASH, "reply": response, "receipt": receipt,
                          "usage": envelope.get("usage"), "evidence_level": context.get("currentEvidenceLevel"),
                          "current_page": context.get("currentPage"),
                          "visited_pages": list(dict.fromkeys(row["page"] for row in context.get("visitedTimeline", [])))})
                    assert len(calls) == size + 1 and wire.get("http_status") == 200, case
                    assert envelope.get("model") == MODEL and (wire.get("provider_request_id") or envelope.get("id")), case
                    assert receipt["version"] == "2.0" and receipt["reason"] is None and response and expected in response, (
                        case, receipt, response,
                    )
                    return result["revision"], context

                library_sid = open_book(LIBRARY)
                _, library_context = ask("library", library_sid, 1, 1, "小熊戴的帽子是什么颜色？", "蓝")
                assert library_context["currentEvidenceLevel"] == "reviewed_structured"
                assert library_context["currentFacts"] and library_context["visitedTimeline"] == []
                with closing(sqlite3.connect(database)) as db, db:
                    db.execute("PRAGMA foreign_keys=ON")
                    db.execute("INSERT INTO storybooks VALUES (?, ?, 'ORIGINAL', 1)", (ORIGINAL, guardian))
                    db.execute("""INSERT INTO story_versions
                        (id, storybook_id, version_no, title, topics_json, age_min, age_max,
                         license_note, status, created_at, branching)
                        VALUES (?, ?, 1, '小鹿的木盒', '[]', 3, 6, '合成素材', 'PENDING_REVIEW', 1, 1)""",
                               (ORIGINAL, ORIGINAL))
                    seed_pages(db, ORIGINAL, SOURCE_PAGES)
                    db.executemany("INSERT INTO story_branches VALUES (?, ?, 1, ?, ?, 'PENDING')",
                                   [(1, ORIGINAL, 2, "走岔路"), (2, ORIGINAL, 3, "走小桥")])
                assert create(owner, profile, ORIGINAL, 404) == "RESOURCE_NOT_FOUND"
                call(owner, "POST", f"/story-versions/{ORIGINAL}/approvals", 200, versionNumber=1, reviewedAllBranches=True)
                assert create(other, outsider_profile, ORIGINAL, 404) == "RESOURCE_NOT_FOUND"

                source_sid = open_book(ORIGINAL)
                history_sid = open_book(ORIGINAL)
                assert call(other, "POST", f"/reading-sessions/{source_sid}/questions", 404, pageNumber=1,
                            expectedRevision=1, clientEventId="foreign", inputText="小鹿放进了什么？") == "RESOURCE_NOT_FOUND"
                rev, original_context = ask("original", source_sid, 1, 1, "小鹿把什么放进了木盒？", events=True)
                assert original_context["currentQuotes"] == [SOURCE_PAGES[0]]
                assert original_context["currentEvidenceLevel"] == "sentence" and not original_context["currentFacts"]
                base = f"/reading-sessions/{source_sid}"
                rev = call(owner, "POST", base + "/branches", 201,
                           branchId=2, expectedRevision=rev, clientEventId="branch")["revision"]
                for page in (4, 5):
                    rev = call(owner, "POST", base + "/events", 201, eventType="PAGE_CHANGED",
                               pageNumber=page, expectedRevision=rev, clientEventId=f"page-{page}")["revision"]
                prior = call(owner, "POST", base + "/events", 201, eventType="ANSWER", pageNumber=5,
                             expectedRevision=rev, clientEventId="source-listen", inputText="你先别问，让我看看那根绿绳。")
                assert prior["agentReceipt"]["action"] == "LISTEN"
                rev = prior["revision"]
                with closing(sqlite3.connect(database)) as db, db:
                    db.execute("PRAGMA foreign_keys=ON")
                    db.execute("""INSERT INTO story_versions
                        (id, storybook_id, version_no, title, topics_json, age_min, age_max, license_note, status,
                         created_at, branching, source_version_id, source_session_id, source_revision,
                         source_page_no, resume_page_no, source_visited_pages_json)
                        VALUES (?, ?, 2, '小鹿的木盒续写', '[]', 3, 6, '合成素材', 'PENDING_REVIEW',
                                1, 0, ?, ?, ?, 5, 5, '[1,3,4,5]')""",
                               (CONTINUATION, ORIGINAL, ORIGINAL, source_sid, rev))
                    seed_pages(db, CONTINUATION, tuple(SOURCE_PAGES[i - 1] for i in (1, 3, 4, 5))
                               + (CONTINUATION_PAGE, UNREAD_CONTINUATION))
                switch = {"sourceReadingSessionId": source_sid, "expectedRevision": rev, "clientRequestId": "switch"}
                assert create(owner, profile, CONTINUATION, 409, **{**switch, "clientRequestId": "pending"}) == "SESSION_CONFLICT"
                approval = call(owner, "POST", f"/story-versions/{CONTINUATION}/approvals", 200,
                                versionNumber=2, reviewedAllBranches=True)
                assert approval["continuation"]["sourceVisitedPageNumbers"] == [1, 3, 4, 5]
                _, retired_context = ask("retired_original", history_sid, 1, 1, "木盒里放的是哪样东西？")
                assert retired_context["currentQuotes"] == [SOURCE_PAGES[0]]
                assert create(owner, sibling, CONTINUATION, 409, **{**switch, "clientRequestId": "other-profile"}) == "SESSION_CONFLICT"

                switched = create(owner, profile, CONTINUATION, **switch)
                assert switched["startPageNumber"] == 5 and switched["carriedPrefixPageCount"] == 4
                assert switched["visitedPageNumbers"] == [1, 2, 3, 4, 5]
                sid = switched["readingSessionId"]
                rev, context = ask("continuation", sid, 5, switched["revision"],
                                   "小兔把什么放进竹篮？", events=True)
                assert context["currentEvidenceLevel"] == "sentence" and context["currentQuotes"] == [CONTINUATION_PAGE]
                assert [(row["page"], row["quote"]) for row in context["visitedTimeline"]] == [
                    (index, SOURCE_PAGES[prior_page - 1]) for index, prior_page in enumerate((1, 3, 4, 5), 1)]
                assert context["recentActions"] == [] and "recentAssistantReplies" not in context
                assert all(marker not in json.dumps(context, ensure_ascii=False)
                           for marker in ("紫色陶罐", "银色风筝", "蓝瓷杯", "让我看看那根绿绳"))
                assert "recentAssistantReplies" not in retired_context

                before = len(calls)
                assert call(owner, "POST", f"/reading-sessions/{sid}/questions", 409, pageNumber=6,
                            expectedRevision=rev, clientEventId="unread", inputText="这一页发生了什么？") == "SESSION_CONFLICT"
                for blocked in ("DRAFT", "CHECK_FAILED", "PENDING_REVIEW", "WITHDRAWN"):
                    with closing(sqlite3.connect(database)) as db, db:
                        db.execute("UPDATE story_versions SET status = ? WHERE id = ?", (blocked, CONTINUATION))
                    assert create(owner, profile, CONTINUATION, 404) == "RESOURCE_NOT_FOUND"
                    assert call(owner, "POST", f"/reading-sessions/{sid}/questions", 404, pageNumber=5,
                                expectedRevision=rev, clientEventId=f"ask-{blocked}", inputText="这一页发生了什么？") == "RESOURCE_NOT_FOUND"
                    assert call(owner, "POST", f"/reading-sessions/{sid}/events", 404, eventType="ANSWER", pageNumber=5,
                                expectedRevision=rev, clientEventId=f"answer-{blocked}", inputText="这一页发生了什么？") == "RESOURCE_NOT_FOUND"
                assert len(calls) == before == 1
                emit({"case": "access_checks", "blocked_statuses": ["DRAFT", "CHECK_FAILED", "PENDING_REVIEW", "WITHDRAWN"],
                      "foreign_guardian": "blocked", "other_profile_switch": "blocked", "wrong_page": "blocked",
                      "source_dialogue": "excluded", "carried_target_pages": [1, 2, 3, 4], "total_attempts": len(calls)})
            finally:
                owner.portal.call(gateway.__aexit__, None, None, None)


def main():
    from app.model_gateway import MAX_RESPONSE_BYTES
    from app.services.yaya_agent_config import YayaSettings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-synthetic-staging", action="store_true")
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    if not args.approved_synthetic_staging or os.getenv("YAYA_AGENT2_STAGE") != "staging":
        parser.error("Use the approved Beijing synthetic staging workspace")
    os.environ.update(YAYA_AGENT2_MODE="allowlist", YAYA_AGENT2_ALLOWLIST="1",
                      YAYA_AGENT2_MODEL_TIMEOUT_SECONDS="8")
    model = YayaSettings.from_env().model
    transport = Capture(model.model_api_url, MAX_RESPONSE_BYTES, capture_rate_limit=True)
    git = ["git", "-c", f"safe.directory={ROOT.as_posix()}"]
    revision = subprocess.check_output([*git, "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if subprocess.check_output([*git, "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, text=True).strip():
        parser.error("Run the probe from a committed checkout")
    with args.evidence.open("x", encoding="utf-8") as output, tempfile.TemporaryDirectory(prefix="yaya-story-access-") as scratch:
        def emit(row):
            line = json.dumps(row, ensure_ascii=False)
            assert model.model_api_key not in line
            output.write(line + "\n")
            output.flush()

        emit({"scope": "real_beijing_provider_synthetic_story_access", "revision": revision})
        run(Path(scratch), model, transport, transport.calls, emit, interval=5)


if __name__ == "__main__":
    main()
