"""Yaya 2.0 session binding, authorization, evidence, privacy and replay."""

import asyncio
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.config import Settings
from app.model_gateway import ModelGateway, ModelReply

from reading_fixtures import child_guidance_session, env, guidance, started_session


def test_current_question_context_belongs_to_this_visit_and_consent(started_session, monkeypatch):
    from app.db import yaya_agent as ledger
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, sid = started_session
    ledger.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
        profile = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()[0]
        db.execute("UPDATE story_pages SET body_text='小熊拿着蓝布。小兔捧着黄花。' WHERE version_id=11 AND page_no=1")
    grant = dict(notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION)
    expiry = int(time.time() * 1000) + 3_600_000
    ledger.grant_input_consent(1, profile, expiry, now_ms=int(time.time() * 1000) - 2000, **grant)
    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-context", model_name=MODEL)
    adapter = AsyncMock(return_value=ModelReply('{"reply":"小熊拿着蓝布。","next_action":"RESPOND","emotion":"happy"}'))
    agent = YayaAgent(YayaSettings(mode="default", model=model, ledger_secret="x" * 32),
                      SimpleNamespace(generate_detailed=adapter))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", agent)
    base = f"/api/v1/reading-sessions/{sid}"
    revision = 1

    def post(endpoint, event_id, **fields):
        nonlocal revision
        payload = {
            "pageNumber": 1, "expectedRevision": revision, "clientEventId": event_id, **fields,
        }
        response = client.post(f"{base}/{endpoint}", headers=headers, json=payload)
        assert response.status_code == 201, response.text
        data = response.json()["data"]
        if endpoint in {"events", "questions"}:
            replay = client.post(f"{base}/{endpoint}", headers=headers, json=payload)
            assert replay.status_code == 200
            assert replay.json()["data"] == data
        revision = data["revision"]
        return data

    opening = post("guidance", "initial", feedback="INITIAL")
    displayed = opening["outputText"]
    assert "emotion" not in opening
    answer = post("events", "brief", eventType="ANSWER", inputText="蓝色的。")
    assert answer["emotion"] == "happy"
    context = json.loads(adapter.await_args.kwargs["context_text"])
    assert context["activeQuestion"]["pageQuote"][:-1] in displayed
    assert displayed not in adapter.await_args.kwargs["context_text"]
    assert "ageBand" not in context and "AGE_" not in adapter.await_args.kwargs["context_text"]
    adapter.return_value = ModelReply('{"reply":"小兔捧着黄花。","next_action":"RESPOND","emotion":"unknown"}')
    ask = post("questions", "ask", inputText="小兔捧的是什么？")
    assert ask["emotion"] == "neutral"
    history = {event["interactionEventId"]: event for event in client.get(base).json()["data"]["events"]}
    assert "emotion" not in history[opening["interactionEventId"]]
    assert history[answer["interactionEventId"]]["emotion"] == "happy"
    assert history[ask["interactionEventId"]]["emotion"] == "neutral"
    assert "activeQuestion" not in json.loads(adapter.await_args.kwargs["context_text"])
    ledger.revoke_input_consent(1, profile)
    ledger.grant_input_consent(1, profile, expiry, **grant)
    post("events", "after-grant", eventType="ANSWER", inputText="蓝的。")
    assert "activeQuestion" not in json.loads(adapter.await_args.kwargs["context_text"])


def test_yaya2_migration_pins_existing_and_new_sessions(started_session, env, monkeypatch):
    from app.db import yaya_agent as yaya_db
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, legacy = started_session
    _, other, _ = env
    yaya_db.install()
    yaya_db.install()
    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic-key", model_name=MODEL)
    monkeypatch.setitem(client.app.state._state, "yaya_agent", YayaAgent(YayaSettings(
        mode="default", model=config, ledger_secret="x" * 32)))
    profile = client.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_3_4", "preferredMinutes": 10,
    }).json()["data"]
    sid = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile["childProfileId"], "storyVersionId": 11, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    url = f"/api/v1/reading-sessions/{sid}"
    assert client.post(url + "/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start",
    }).status_code == 201
    with closing(sqlite3.connect(path)) as db:
        assert not yaya_db.pinned(db, legacy)
        assert yaya_db.pinned(db, sid)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()

    payload = {"eventType": "ANSWER", "pageNumber": 1, "expectedRevision": 1,
               "clientEventId": "listen", "inputText": "你先别问，让我看看它怎么转。"}
    response = client.post(url + "/events", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["replyText"] == "好，我陪你看。"
    assert data["agentReceipt"] == {
        "version": "2.0", "action": "LISTEN", "state": "LISTEN", "decision": "LOCAL", "reason": None,
    }
    assert "followupQuestion" not in data
    assert client.post(url + "/events", headers=headers, json=payload).json()["data"] == data
    assert client.get(url).json()["data"]["events"][-1]["agentReceipt"] == data["agentReceipt"]
    assert other.get(url).status_code == 404

    monkeypatch.setitem(client.app.state._state, "yaya_agent", YayaAgent(YayaSettings()))
    response = client.post(url + "/events", headers=headers, json={
        **payload, "expectedRevision": 2, "clientEventId": "after-off", "inputText": "这是谁？",
    })
    assert response.status_code == 201, response.text
    assert response.json()["data"]["agentReceipt"]["reason"] == "DEPENDENCY_UNAVAILABLE"
    ask = client.post(url + "/questions", headers=headers, json={
        "pageNumber": 1, "expectedRevision": 3, "clientEventId": "redacted-ask",
        "inputText": "我叫虚构小米，松鼠在做什么？",
    })
    assert ask.status_code == 201, ask.text
    asked = ask.json()["data"]
    assert asked["agentReceipt"]["inputRedacted"] is True
    assert asked["strategyType"] == asked["agentReceipt"]["reason"] == "DEPENDENCY_UNAVAILABLE"
    assert "inputText" not in client.get(url).json()["data"]["events"][-1]
    blocked_answer = client.post(url + "/events", headers=headers, json={
        **payload, "expectedRevision": asked["revision"], "clientEventId": "redacted-answer",
        "inputText": "我的家庭地址是未来路88号。",
    })
    assert blocked_answer.status_code == 201, blocked_answer.text
    assert blocked_answer.json()["data"]["agentReceipt"]["inputRedacted"] is True
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("""SELECT input_text FROM interaction_events
                             WHERE request_key IN ('redacted-ask','redacted-answer') ORDER BY id""").fetchall() == [
            (None,), (None,),
        ]
    legacy_response = client.post(f"/api/v1/reading-sessions/{legacy}/events", headers=headers, json=payload)
    assert legacy_response.status_code == 201, legacy_response.text
    assert "agentReceipt" not in legacy_response.json()["data"]
    own_question = "松鼠在做什么？"
    assert client.post(url + "/questions", headers=headers, json={
        "pageNumber": 1, "expectedRevision": blocked_answer.json()["data"]["revision"],
        "clientEventId": "visible-ask", "inputText": own_question,
    }).status_code == 201
    assert client.get(url).json()["data"]["events"][-1]["inputText"] == own_question
    assert other.get(url).status_code == 404
    new_legacy = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile["childProfileId"], "storyVersionId": 21, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    with closing(sqlite3.connect(path)) as db:
        assert not yaya_db.pinned(db, new_legacy)


def test_yaya2_reads_private_stories_locally_with_only_profile_consent(tmp_path):
    from app.services.yaya_agent_config import MODEL
    from infra.staging.yaya_story_access_probe import run

    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-story-access", model_name=MODEL)
    calls, evidence = [], []

    def provider(request):
        response = {"model": MODEL, "id": f"synthetic-story-access-{len(calls) + 1}",
                    "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps({
                        "reply": "小熊戴着蓝色帽子。", "next_action": "RESPOND",
                    })}}], "usage": {"prompt_tokens": 100, "completion_tokens": 20}}
        calls.append({"messages": json.loads(request.content)["messages"], "http_status": 200,
                      "raw_response": json.dumps(response)})
        return httpx.Response(200, json=response)

    run(tmp_path, model, httpx.MockTransport(provider), calls, evidence.append)
    assert [row["case"] for row in evidence] == [
        "library", "original", "retired_original", "continuation", "access_checks",
    ]
    assert [row["attempts"] for row in evidence[:-1]] == [1, 0, 0, 0]
    assert evidence[-1]["total_attempts"] == 1


@pytest.mark.parametrize("mode", ["default", "allowlist"])
def test_yaya2_enrolled_family_must_grant_and_keep_consent_per_profile(env, monkeypatch, mode):
    from app.api.v1.profiles import YAYA_CONSENT_NOTICE_VERSION
    from app.db import yaya_agent as yaya_db
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, other, path = env
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    other_headers = {"X-CSRF-Token": other.cookies["zhiya_csrf"]}
    guardian = client.get("/api/v1/auth/sessions/current").json()["data"]["accountId"]

    def post(url, data):
        response = client.post(url, headers=headers, json=data)
        assert response.status_code == 201, response.text
        return response.json()["data"]

    profile, sibling = [
        post("/api/v1/child-profiles", {"ageBand": "AGE_3_4", "preferredMinutes": 10})["childProfileId"]
        for _ in range(2)
    ]
    yaya_db.install()
    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-key", model_name=MODEL)
    settings = YayaSettings(
        mode=mode, model=model, ledger_secret="x" * 32,
        guardians=frozenset({guardian}) if mode == "allowlist" else frozenset(),
        model_input_profiles=frozenset({(guardian, profile), (guardian, sibling)}) if mode == "allowlist" else frozenset(),
    )
    generated = AsyncMock(return_value=ModelReply(
        '{"reply":"我们一起看看第一页上的故事吧。","next_action":"RESPOND"}', "synthetic", 120, 20,
    ))
    agent = YayaAgent(settings, SimpleNamespace(generate_detailed=generated))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", agent)

    def start(profile_id, version=11):
        session_id = post("/api/v1/reading-sessions", {
            "childProfileId": profile_id, "storyVersionId": version, "mode": "PARENT_CHILD",
        })["readingSessionId"]
        base = f"/api/v1/reading-sessions/{session_id}"
        revision = post(base + "/events", {
            "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start",
        })["revision"]
        with closing(sqlite3.connect(path)) as db:
            assert yaya_db.pinned(db, session_id)
        return base, revision

    def ask(session, stage, reason):
        base, revision = session
        prior_calls = generated.await_count
        response = client.post(base + "/questions", headers=headers, json={
            "pageNumber": 1, "expectedRevision": revision, "clientEventId": stage, "inputText": "松鼠在做什么？",
        })
        assert response.status_code == 201, response.text
        envelope = response.json()
        result = envelope["data"]
        assert result["agentReceipt"]["version"] == "2.0"
        assert result["agentReceipt"]["reason"] == reason
        with closing(sqlite3.connect(path)) as db:
            charge = db.execute("SELECT settled_micros FROM yaya_agent_calls WHERE call_id=?",
                                (envelope["requestId"],)).fetchone()
        if reason is None:
            assert result["agentReceipt"]["decision"] == "UNCHANGED"
            assert generated.await_count == prior_calls + 1
            assert charge == (settings.cost_micros(120, 20),)
        else:
            assert result["strategyType"] == reason
            assert generated.await_count == prior_calls
            assert charge is None
        return base, result["revision"]

    consent_url = f"/api/v1/child-profiles/{profile}/yaya-consent"
    initial = client.get(consent_url).json()["data"]
    assert initial["deploymentEligible"] is True and initial["status"] == "NOT_GRANTED"
    assert initial["durationDays"] == 30 and initial["noticeVersion"] == YAYA_CONSENT_NOTICE_VERSION
    confirmation = {"confirmed": True, "noticeVersion": initial["noticeVersion"]}
    assert other.get(consent_url).status_code == 404
    assert other.put(consent_url, headers=other_headers, json=confirmation).status_code == 404
    assert other.delete(consent_url, headers=other_headers).status_code == 404
    assert client.put(consent_url, json=confirmation).status_code == 403

    session = ask(start(profile), "ungranted", "PROFILE_CONSENT_REQUIRED")
    granted = client.put(consent_url, headers=headers, json=confirmation).json()["data"]
    assert granted["status"] == "ACTIVE" and granted["deploymentEligible"] is True
    session = ask(session, "granted", None)
    if mode == "default":
        agent.settings = replace(settings, mode="allowlist", guardians=frozenset({guardian}))
        restricted = client.get(consent_url).json()["data"]
        assert restricted["status"] == "ACTIVE" and restricted["deploymentEligible"] is False
        session = ask(session, "allowlist-rollback", "PROFILE_NOT_AUTHORIZED")
        agent.settings = settings
    ask(start(sibling), "sibling", "PROFILE_CONSENT_REQUIRED")
    ask(start(profile, version=21), "private-story", "BOOK_SOURCE_NOT_ALLOWED")

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE yaya_agent_input_consents SET expires_at = 1 WHERE profile_id = ?", (profile,))
    assert client.get(consent_url).json()["data"]["status"] == "EXPIRED"
    session = ask(session, "expired", "PROFILE_CONSENT_REQUIRED")
    assert client.put(consent_url, headers=headers, json=confirmation).json()["data"]["status"] == "ACTIVE"
    session = ask(session, "renewed", None)
    agent.settings = replace(settings, daily_micros=1)
    session = ask(session, "budget", "BUDGET_LIMIT")
    agent.settings = settings
    withdrawn = client.delete(consent_url, headers=headers).json()["data"]
    assert withdrawn["status"] == "NOT_GRANTED" and withdrawn["deploymentEligible"] is True
    ask(session, "withdrawn", "PROFILE_CONSENT_REQUIRED")


def test_yaya2_join_includes_only_the_selected_branch_in_model_evidence(started_session, monkeypatch):
    from app.db import yaya_agent as yaya_db
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, sid = started_session
    yaya_db.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
        profile = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()[0]
        db.execute("UPDATE story_pages SET default_next_page_number=1 WHERE version_id=11 AND page_no=4")
        db.execute("INSERT INTO story_pages (version_id, page_no, body_text, image_ref) VALUES (11,5,'未读远山亮了。','none')")
        db.execute("INSERT INTO story_branches VALUES (504,11,1,2,'未选路口','APPROVED')")
        db.executemany("UPDATE story_pages SET body_text=? WHERE version_id=11 AND page_no=?", [
            ("小鹿收好木盒。", 1),
            ("未选路线有紫蜻蜓。", 2),
            ("小鹿轻轻敲了三下。", 3),
            ("小鹿把木盒交给小獾。", 4),
        ])

    yaya_db.grant_input_consent(1, profile, 4_102_444_800_000, notice_version=yaya_db.YAYA_CONSENT_NOTICE_VERSION)
    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic-branch-test", model_name=MODEL)
    settings = YayaSettings(mode="allowlist", guardians=frozenset({1}), model=config,
                            model_input_profiles=frozenset({(1, profile)}), ledger_secret="x" * 32)
    contexts = []

    def provider(request):
        user = json.loads(request.content)["messages"][-1]["content"]
        context = user.split("\n", 1)[1].split("\n\n用户输入：\n", 1)[0]
        contexts.append(json.loads(context))
        return httpx.Response(200, json={"model": MODEL, "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": '{"reply":"我们继续一起读吧。","next_action":"RESPOND"}',
        }}]})

    gateway = ModelGateway(config, transport=httpx.MockTransport(provider))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", YayaAgent(settings, gateway))
    base = f"/api/v1/reading-sessions/{sid}"
    rev = 1

    def post(kind, key, **fields):
        nonlocal rev
        result = client.post(f"{base}/{kind}", headers=headers, json={
            "expectedRevision": rev, "clientEventId": key, **fields,
        })
        assert result.status_code == 201, result.text
        rev = result.json()["data"]["revision"]

    try:
        post("events", "opening", eventType="ANSWER", pageNumber=1, inputText="小鹿在做什么？")
        post("branches", "choose", branchId=503)
        post("events", "join", eventType="PAGE_CHANGED", pageNumber=4)
        post("events", "compare", eventType="ANSWER", pageNumber=4, inputText="是先敲木盒还是先把它交给小獾？")
        post("events", "reread", eventType="PAGE_CHANGED", pageNumber=1)
        post("events", "opening-again", eventType="ANSWER", pageNumber=1, inputText="这一页小鹿在做什么？")
    finally:
        asyncio.run(gateway.__aexit__(None, None, None))

    opening, joined, reread = contexts
    assert [event["page"] for event in joined["visitedTimeline"]] == [1, 3]
    assert [event["quote"] for event in joined["visitedTimeline"]] == ["小鹿收好木盒。", "小鹿轻轻敲了三下。"]
    assert joined["currentQuotes"] == ["小鹿把木盒交给小獾。"]
    assert opening["currentQuotes"] == reread["currentQuotes"] == ["小鹿收好木盒。"]
    assert opening["visitedTimeline"] == reread["visitedTimeline"] == []
    assert all(marker not in json.dumps(contexts, ensure_ascii=False) for marker in ("紫蜻蜓", "未读远山"))


@pytest.mark.parametrize("ask", [False, True], ids=["answer", "ask"])
def test_yaya2_timeout_replays_original_and_allows_new_explicit_turn(started_session, monkeypatch, ask):
    from app.db import yaya_agent as yaya_db
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, sid = started_session
    yaya_db.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
        profile = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()[0]
        db.execute("UPDATE story_pages SET body_text='小兔打开一把黄色的雨伞。' WHERE version_id=11 AND page_no=1")
    yaya_db.grant_input_consent(1, profile, 4_102_444_800_000, notice_version=yaya_db.YAYA_CONSENT_NOTICE_VERSION)
    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic-timeout-test", model_name=MODEL, model_timeout_seconds=8)
    settings = YayaSettings(mode="default", model=config, ledger_secret="x" * 32)
    entered, finish = Event(), Event()
    dispatched = []

    async def provider(request):
        dispatched.append(request)
        if len(dispatched) == 1:
            entered.set()
            assert await asyncio.to_thread(finish.wait, 4)
            raise httpx.ReadTimeout("synthetic upstream timeout", request=request)
        return httpx.Response(200, json={"model": MODEL, "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": '{"reply":"小兔撑起了黄色雨伞。","next_action":"RESPOND"}',
        }}], "usage": {"prompt_tokens": 20, "completion_tokens": 10}})

    gateway = ModelGateway(config, transport=httpx.MockTransport(provider))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", YayaAgent(settings, gateway))
    url = f"/api/v1/reading-sessions/{sid}/" + ("questions" if ask else "events")
    payload = dict(pageNumber=1, expectedRevision=1, clientEventId="timeout", inputText="雨伞是什么颜色的？")
    if not ask:
        payload.update(eventType="ANSWER")
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(client.post, url, headers=headers, json=payload)
            try:
                assert entered.wait(3)
                replay = client.post(url, headers=headers, json=payload)
                assert (replay.status_code, replay.json()["error"]["code"]) == (409, "REQUEST_IN_PROGRESS")
                assert len(dispatched) == 1
            finally:
                finish.set()
            response = first.result(timeout=5)
        assert response.status_code == 201
        data = response.json()["data"]
        assert (data["agentReceipt"]["version"], data["agentReceipt"]["reason"]) == ("2.0", "API_TIMEOUT")
        replay = client.post(url, headers=headers, json=payload)
        assert replay.status_code == 200 and replay.json()["data"] == data
        assert len(dispatched) == 1
        retry = client.post(url, headers=headers, json={**payload, "clientEventId": "manual-retry",
                                                        "expectedRevision": data["revision"]})
        assert retry.status_code == 201 and retry.json()["data"]["agentReceipt"]["reason"] is None
        assert len(dispatched) == 2
    finally:
        asyncio.run(gateway.__aexit__(None, None, None))


def test_yaya2_loopback_http_session_and_replay(started_session, monkeypatch):
    import socket
    from threading import Thread

    import uvicorn

    from app.db import yaya_agent as yaya_db
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import YayaSettings

    client, headers, path, sid = started_session
    yaya_db.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", YayaAgent(YayaSettings()))
    cookie = "; ".join(f"{item.name}={item.value}" for item in client.cookies.jar)
    server = uvicorn.Server(uvicorn.Config(client.app, lifespan="off", log_level="warning", access_log=False))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            ready_by = time.monotonic() + 5
            while not server.started and worker.is_alive() and time.monotonic() < ready_by:
                time.sleep(0.02)
            assert server.started
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                              headers={**headers, "Cookie": cookie}, timeout=3) as live:
                url = f"/api/v1/reading-sessions/{sid}"
                assert live.get("/api/v1/health").status_code == 200
                payload = {"eventType": "ANSWER", "pageNumber": 1, "expectedRevision": 1,
                           "clientEventId": "loopback", "inputText": "你先别问，让我看看它怎么转。"}
                first = live.post(url + "/events", json=payload)
                replay = live.post(url + "/events", json=payload)
                assert (first.status_code, replay.status_code) == (201, 200), first.text
                assert first.json()["data"] == replay.json()["data"]
                readback = live.get(url)
                assert readback.headers["cache-control"] == "private, no-store"
                assert readback.json()["data"]["events"][-1]["replyText"] == "好，我陪你看。"
        finally:
            server.should_exit = True
            worker.join(timeout=5)
        assert not worker.is_alive()


def test_yaya2_companion_stays_on_the_visit_across_twelve_turns(started_session, monkeypatch):
    from app.db import yaya_agent as ledger
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, sid = started_session
    ledger.install()
    with closing(sqlite3.connect(path)) as db, db:
        guardian, child = db.execute("""SELECT p.guardian_id,p.id FROM reading_sessions r
            JOIN child_profiles p ON p.id=r.profile_id WHERE r.id=?""", (sid,)).fetchone()
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
        db.execute("UPDATE story_pages SET body_text=? WHERE version_id=11 AND page_no=1",
                   ("小兔打开雨伞，走到小熊身边。小熊戴着蓝色帽子。",))
        db.execute("UPDATE story_pages SET body_text=? WHERE version_id=11 AND page_no=2", ("未读页出现银色火车。",))
    ledger.grant_input_consent(guardian, child, int(time.time() * 1000) + 60_000,
                               notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION)
    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic-companion-test", model_name=MODEL)
    generate = AsyncMock()
    agent = YayaAgent(YayaSettings(mode="default", model=config, ledger_secret="x" * 32),
                      SimpleNamespace(generate_detailed=generate))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", agent)

    cases = [
        ("我看到一把伞！", "RESPOND", "小兔打开了雨伞。"),
        ("蓝色！", "RESPOND", "小熊戴着蓝色帽子。"),
        ("我有点心疼小熊。", "RESPOND", "你好像有点心疼小熊呀。"),
        ("我想把雨伞变成小帐篷。", "RESPOND", "那帐篷可以收留一点想象中的雨声。"),
        ("里面还住着雨点。", "RESPOND", "小帐篷现在有了一群小住客。"),
        ("谁走到小熊身边？", "RESPOND", "小兔走到小熊身边。"),
        ("我不太确定。", "RESPOND", "可以再看一小会儿。"),
        ("小兔戴着红帽子。", "RESPOND", "书里戴蓝色帽子的是小熊。"),
        ("你先别问，等我看一看。", "LISTEN", None),
        ("还在看。", "LISTEN", None),
        ("好了，我还想看看是谁打开伞。", "RESPOND", "书里是小兔打开了雨伞。"),
        ("我不想接着聊。", "CLOSE_TOPIC", None),
    ]
    route = f"/api/v1/reading-sessions/{sid}"
    model_turns, revision = 0, 1
    for step, (child_text, action, reply) in enumerate(cases):
        ask = step == 5
        if reply is not None:
            generate.return_value = ModelReply(json.dumps({"reply": reply, "next_action": "RESPOND"}), "synthetic", 20, 8)
            model_turns += 1
        payload = {"inputText": child_text, "pageNumber": 1, "expectedRevision": revision, "clientEventId": f"companion-{step}"}
        if not ask:
            payload["eventType"] = "ANSWER"
        response = client.post(route + ("/questions" if ask else "/events"), headers=headers, json=payload)
        assert response.status_code == 201, (step, response.text)
        data = response.json()["data"]
        shown = data.get("replyText", data.get("outputText"))
        receipt = data["agentReceipt"]
        assert receipt["action"] == action and receipt["reason"] is None, (step, receipt)
        assert generate.await_count == model_turns
        if reply is not None:
            assert shown == reply and shown != child_text and "？" not in shown
            outbound = generate.await_args.kwargs["context_text"]
            assert "未读页出现银色火车" not in outbound
            assert generate.await_args.kwargs["input_text"] == child_text
        else:
            assert receipt["decision"] == "LOCAL" and "？" not in shown
        revision = data["revision"]

    events = client.get(route).json()["data"]["events"]
    assert [event["inputText"] for event in events if event["eventType"] in {"ANSWER", "ASK"}] == [
        child_text for child_text, _, _ in cases
    ]
    assert all(event["eventType"] != "QUESTION" for event in events)


def test_yaya2_child_session_keeps_reviewed_short_answer_contract(child_guidance_session, monkeypatch):
    from app.db import yaya_agent as yaya_db

    client, guardian, path, sid, headers = child_guidance_session
    yaya_db.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
    agent = client.app.state.yaya_agent
    mock_turn = AsyncMock(side_effect=AssertionError("child mode uses no model turn"))
    monkeypatch.setattr(agent, "turn", mock_turn)
    url = f"/api/v1/reading-sessions/{sid}"
    result = guidance(client, headers, sid, "local-child-guidance", revision=1)
    assert result.status_code == 201
    data = result.json()["data"]
    assert data["answerOptions"] == ["是", "不是", "不知道"]
    expected = {"pageNumber": 1, "expectedRevision": data["revision"], "clientEventId": "child-ask"}
    invalid = client.post(url + "/questions", headers=headers, json={**expected, "inputText": "我让雨点住进帐篷。"})
    assert invalid.status_code == 422
    asked = client.post(url + "/questions", headers=headers, json={**expected, "inputText": "这一页发生了什么？"})
    assert asked.status_code == 201 and "agentReceipt" not in asked.json()["data"]
    answer = {"eventType": "ANSWER", "pageNumber": 1, "expectedRevision": asked.json()["data"]["revision"],
              "clientEventId": "child-answer", "inputText": "是"}
    answered = client.post(url + "/events", headers=headers, json=answer)
    assert answered.status_code == 201 and "agentReceipt" not in answered.json()["data"]
    login = guardian.post("/api/v1/auth/sessions", json={"account": "guardian-one", "password": "strong-pass-123"})
    assert login.status_code == 201
    guardian_headers = {"X-CSRF-Token": guardian.cookies["zhiya_csrf"]}
    before = client.get(url).json()["data"]
    guardian_ask = guardian.post(url + "/questions", headers=guardian_headers, json={
        "pageNumber": 1, "expectedRevision": answered.json()["data"]["revision"],
        "clientEventId": "guardian-child-ask", "inputText": "小熊在做什么？",
    })
    assert guardian_ask.status_code == 403
    assert guardian_ask.json()["error"]["code"] == "FORBIDDEN"
    after = client.get(url).json()["data"]
    assert after["session"]["revision"] == before["session"]["revision"]
    assert after["events"] == before["events"]
    mock_turn.assert_not_called()


@pytest.mark.parametrize("case", [
    "C4", "C4-said", "C4-imagined", "C4-reframed", "C4-same-idea", "C4-thought-of",
    "C4-invented", "C4-both", "C4-your-idea", "NC09", "long-history", "regranted",
])
def test_yaya2_idea_attribution_uses_child_history(started_session, monkeypatch, case):
    from app.db import yaya_agent as yaya_db
    from app.api.v1.profiles import YAYA_CONSENT_NOTICE_VERSION
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, sid = started_session
    book_imagination = "小兔想象黄色叶子是一床小被子。"
    child_mentioned = case in {"NC09", "long-history"}
    if not case.startswith("C4"):
        page_text = "小兔想象一片黄色叶子是一床小被子。"
        history = [("我也觉得它是小被子。", "你也把那片叶子当成可以盖的小被子呀。")]
        question = "那个小被子是我说的还是小兔说的？"
        draft = "你提过小被子，书里的小兔也想象过一片黄色叶子是一床小被子呀。"
        expected = ("你提过小被子呀。" if child_mentioned else "") + "书里写的是「小兔想象一片黄色叶子是一床小被子」。"
        if case == "long-history":
            history.extend([("我还想继续看。", "我们继续看这片叶子呀。")] * 5)
    else:
        page_text = "小浣熊穿着橙色雨鞋。小鹿把玻璃珠放进木盒。" + book_imagination
        history = [
            ("是谁把玻璃珠放进木盒的？", "是小鹿把玻璃珠放进木盒的。"),
            ("我想象那个木盒是月亮船。", "月亮船呀。木盒里装着的玻璃珠，可以当船上的星星灯。"),
            ("书里也说木盒是月亮船吗？", "书里写的是小兔把黄色叶子想象成一床小被子。"),
        ]
        question = "那个小被子是我说的还是小兔想的？"
        attribution = {
            "C4": "你之前提过小被子",
            "C4-said": "小被子是你刚才说的",
            "C4-imagined": "小被子是你先想到的",
            "C4-reframed": "你之前把黄色叶子想成了小被子",
            "C4-same-idea": "你也有这个想法",
            "C4-thought-of": "你也想到过小被子",
            "C4-invented": "这个点子也是你想出来的",
            "C4-both": "你和小兔都想到了",
            "C4-your-idea": "这也是你的主意",
        }[case]
        draft = f"{attribution}，书里的小兔也想象过一床小被子呀。"
        expected = f"书里写的是「{book_imagination.rstrip('。')}」。"
    yaya_db.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
        profile = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()[0]
        db.execute("UPDATE story_pages SET body_text=? WHERE version_id=11 AND page_no=1", (page_text,))
    yaya_db.grant_input_consent(1, profile, 4_102_444_800_000, notice_version=YAYA_CONSENT_NOTICE_VERSION)
    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic-attribution-test", model_name=MODEL)
    settings = YayaSettings(mode="default", model=config, ledger_secret="x" * 32)
    replies = iter([reply for _, reply in history] + [draft])
    contexts = []

    def provider(request):
        user_content = json.loads(request.content)["messages"][-1]["content"]
        contexts.append(json.loads(user_content.split("\n", 1)[1].split("\n\n用户输入：\n", 1)[0]))
        return httpx.Response(200, json={"model": MODEL, "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": json.dumps({"reply": next(replies), "next_action": "RESPOND"}),
        }}], "usage": {"prompt_tokens": 20, "completion_tokens": 10}})

    gateway = ModelGateway(config, transport=httpx.MockTransport(provider))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", YayaAgent(settings, gateway))
    try:
        url = f"/api/v1/reading-sessions/{sid}/events"
        revision = 1
        for turn, (child_text, reply) in enumerate([*history, (question, expected)], 1):
            if case == "regranted" and turn == len(history) + 1:
                consent_url = f"/api/v1/child-profiles/{profile}/yaya-consent"
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("UPDATE interaction_events SET created_at=created_at-1000 WHERE session_id=?", (sid,))
                revoked = client.delete(consent_url, headers=headers)
                assert revoked.json()["data"]["status"] == "NOT_GRANTED"
                denied = client.post(url, headers=headers, json={
                    "eventType": "ANSWER", "pageNumber": 1, "expectedRevision": revision,
                    "clientEventId": "source-revoked", "inputText": question,
                })
                assert denied.json()["data"]["agentReceipt"]["reason"] == "PROFILE_CONSENT_REQUIRED"
                assert len(contexts) == len(history)
                revision = denied.json()["data"]["revision"]
                granted = client.put(consent_url, headers=headers, json={
                    "confirmed": True, "noticeVersion": YAYA_CONSENT_NOTICE_VERSION,
                })
                assert granted.json()["data"]["status"] == "ACTIVE"
            response = client.post(url, headers=headers, json={
                "eventType": "ANSWER", "pageNumber": 1, "expectedRevision": revision,
                "clientEventId": f"source-{turn}", "inputText": child_text,
            })
            assert response.status_code == 201, response.text
            data = response.json()["data"]
            assert data["replyText"] == reply
            revision = data["revision"]
        assert len(contexts) == len(history) + 1
        if case == "regranted":
            assert "recentAssistantReplies" not in contexts[-1]
        else:
            assert history[-1][1] in contexts[-1]["recentAssistantReplies"]
        if case == "long-history":
            assert history[0][1] not in contexts[-1]["recentAssistantReplies"]
        assert contexts[-1].get("earlierChildPhrase") == ("小被子" if child_mentioned else None)
        assert data["agentReceipt"]["decision"] == "REPLY_ONLY"
        assert data["agentReceipt"]["reason"] is None
    finally:
        client.portal.call(gateway.__aexit__, None, None, None)


@pytest.mark.parametrize("first_path", ["questions", "events"])
def test_inflight_turn_is_excluded_after_consent_changes(started_session, monkeypatch, first_path):
    from app.db import yaya_agent as ledger
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, sid = started_session
    ledger.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
        profile = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()[0]
    consent_url = f"/api/v1/child-profiles/{profile}/yaya-consent"
    confirmation = {"confirmed": True, "noticeVersion": ledger.YAYA_CONSENT_NOTICE_VERSION}
    assert client.put(consent_url, headers=headers, json=confirmation).status_code == 200
    contexts = []
    started, resume = Event(), Event()

    async def generate(**kwargs):
        contexts.append(json.loads(kwargs["context_text"]))
        if len(contexts) == 1:
            started.set()
            assert await asyncio.to_thread(resume.wait, 5)
        return ModelReply('{"reply":"我们一起看看叶子吧。","next_action":"RESPOND"}', "synthetic", 20, 10)

    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-regrant-test", model_name=MODEL)
    agent = YayaAgent(YayaSettings(mode="default", model=model, ledger_secret="x" * 32),
                      SimpleNamespace(generate_detailed=generate))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", agent)
    base = f"/api/v1/reading-sessions/{sid}"
    payload = {"pageNumber": 1, "expectedRevision": 1, "clientEventId": "old", "inputText": "叶子像小被子吗？"}
    if first_path == "events":
        payload["eventType"] = "ANSWER"
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(client.post, f"{base}/{first_path}", headers=headers, json=payload)
        try:
            assert started.wait(5)
            assert client.delete(consent_url, headers=headers).status_code == 200
            assert client.put(consent_url, headers=headers, json=confirmation).status_code == 200
        finally:
            resume.set()
        old = pending.result()
    assert old.status_code == 201 and old.json()["data"]["agentReceipt"]["decision"] == "UNCHANGED"
    new = client.post(base + "/questions", headers=headers, json={
        "pageNumber": 1, "expectedRevision": old.json()["data"]["revision"], "clientEventId": "new",
        "inputText": "那个小被子是我说的还是小兔想的？",
    })
    assert new.status_code == 201 and len(contexts) == 2
    assert contexts[-1]["earlierChildPhrase"] is None
    assert not contexts[-1]["recentActions"] and "recentAssistantReplies" not in contexts[-1]


@pytest.mark.parametrize("has_grant_metadata", [False, True], ids=["expiry-only", "generation-missing"])
def test_incomplete_consent_blocks_provider_and_history(started_session, monkeypatch, caplog, has_grant_metadata):
    from app.api.v1.profiles import YAYA_CONSENT_NOTICE_VERSION
    from app.db import yaya_agent as yaya_db
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, sid = started_session
    now = int(time.time() * 1000)
    expiry = now + 86_400_000
    old_child, old_reply = "我也觉得那是一床小被子。", "那片叶子也可以盖在肩上呀。"
    old_receipt = {"version": "2.0", "action": "RESPOND", "state": "CONTINUE", "decision": "UNCHANGED"}
    with closing(sqlite3.connect(path)) as db, db:
        profile = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()[0]
        db.execute("CREATE TABLE yaya_agent_input_consents (profile_id INTEGER PRIMARY KEY, expires_at INTEGER NOT NULL)")
        db.execute("INSERT INTO yaya_agent_input_consents VALUES (?, ?)", (profile, expiry))
        db.execute("UPDATE story_pages SET body_text='小兔想象黄色叶子是一床小被子。' WHERE version_id=11 AND page_no=1")
        db.execute("""INSERT INTO interaction_events
            (session_id,version_id,request_key,request_digest,response_json,page_no,event_type,
             input_text,result_status,revision_after,created_at)
            VALUES (?,11,'prior','synthetic-prior',?,1,'ANSWER',?,'SUCCESS',2,?)""",
                   (sid, json.dumps({"data": {"replyText": old_reply, "agentReceipt": old_receipt}}), old_child, now - 1000))
        db.execute("UPDATE reading_sessions SET revision=2 WHERE id=?", (sid,))
    yaya_db.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
        if has_grant_metadata:
            db.execute("UPDATE yaya_agent_input_consents SET granted_at=?, notice_version=? WHERE profile_id=?",
                       (now - 2000, YAYA_CONSENT_NOTICE_VERSION, profile))

    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic-legacy-consent-test", model_name=MODEL)
    generated = AsyncMock(return_value=ModelReply(
        '{"reply":"你和小兔都想到了。","next_action":"RESPOND"}', "synthetic", 20, 10,
    ))
    agent = YayaAgent(YayaSettings(mode="default", model=config, ledger_secret="x" * 32),
                      SimpleNamespace(generate_detailed=generated))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", agent)
    consent_url = f"/api/v1/child-profiles/{profile}/yaya-consent"
    events_url = f"/api/v1/reading-sessions/{sid}/events"
    question = "那个小被子是我说的还是小兔想的？"
    visible = client.get(consent_url).json()["data"]
    assert visible["status"] == "REVIEW_REQUIRED" and visible["expiresAt"] == expiry
    assert visible["grantedAt"] is None and visible["deploymentEligible"]
    caplog.set_level("INFO", logger="zhiya.yaya_agent")
    with closing(yaya_db.connect()) as db:
        row = db.execute("""SELECT r.*, b.source_type FROM reading_sessions r
                            JOIN story_versions v ON v.id=r.version_id JOIN storybooks b ON b.id=v.storybook_id
                            WHERE r.id=?""", (sid,)).fetchone()
        context = agent.reading_context(db, row, question, 1, ())
        assert not context.allow_provider and context.material["earlierChildPhrase"] is None
        assert "recentAssistantReplies" not in context.material

    payload = {"eventType": "ANSWER", "pageNumber": 1, "expectedRevision": 2,
               "clientEventId": "legacy-blocked", "inputText": question}
    denied = client.post(events_url, headers=headers, json=payload)
    assert denied.status_code == 201, denied.text
    assert denied.json()["data"]["agentReceipt"]["reason"] == "PROFILE_CONSENT_REQUIRED"
    generated.assert_not_awaited()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone() == (0,)
        assert db.execute("SELECT granted_at, notice_version, consent_generation FROM yaya_agent_input_consents",
                          ).fetchone() == (
            now - 2000 if has_grant_metadata else None,
            YAYA_CONSENT_NOTICE_VERSION if has_grant_metadata else None,
            None,
        )

    denied_checks = [json.loads(message.removeprefix("yaya_consent ")) for message in caplog.messages
                     if message.startswith("yaya_consent ")]
    assert len(denied_checks) == 1
    blocked = denied_checks[0]
    assert blocked["request_id"] == denied.json()["requestId"] and blocked["consent_stage"] == "context"
    assert not blocked["consent_valid"] and blocked["generation_present"] is False
    assert blocked["failure"] == ("GENERATION_MISSING" if has_grant_metadata else "GRANTED_AT_INVALID")
    caplog.clear()

    confirmed = client.put(consent_url, headers=headers, json={
        "confirmed": True, "noticeVersion": YAYA_CONSENT_NOTICE_VERSION,
    })
    assert confirmed.status_code == 200, confirmed.text
    visible = confirmed.json()["data"]
    assert visible["expiresAt"] == expiry and visible["grantedAt"] >= now
    assert visible["grantedNoticeVersion"] == YAYA_CONSENT_NOTICE_VERSION
    with closing(yaya_db.connect()) as db:
        saved = yaya_db.input_consent(db, profile)
        assert saved["granted_at"] == visible["grantedAt"] and saved["notice_version"] == YAYA_CONSENT_NOTICE_VERSION
        assert saved["consent_generation"]
    allowed = client.post(events_url, headers=headers, json={
        **payload, "clientEventId": "legacy-confirmed", "expectedRevision": denied.json()["data"]["revision"],
    })
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["data"]["replyText"] == "书里写的是「小兔想象黄色叶子是一床小被子」。"
    generated.assert_awaited_once()
    outbound = generated.await_args.kwargs["context_text"]
    material = json.loads(outbound)
    assert material["earlierChildPhrase"] is None and "recentAssistantReplies" not in material
    assert old_child not in outbound and old_reply not in outbound
    allowed_checks = [json.loads(message.removeprefix("yaya_consent ")) for message in caplog.messages
                      if message.startswith("yaya_consent ")]
    assert [check["consent_stage"] for check in allowed_checks] == ["context", "reserve", "dispatch"]
    assert all(check["consent_valid"] and check["deployment_eligible"] for check in allowed_checks)
    assert {check["database_instance_tag"] for check in allowed_checks} == {blocked["database_instance_tag"]}
    assert blocked["database_instance_tag"] != "unavailable"
    assert not {"guardian", "profile", "session", "consent_generation"} & blocked.keys()
    assert all(value not in caplog.text for value in (question, old_child, old_reply, saved["consent_generation"],
                                                      config.model_api_key))


def test_yaya2_multilingual_privacy_is_applied_before_provider_persistence_and_logs(started_session, monkeypatch, caplog):
    from app.db import yaya_agent as yaya_db
    from app.services.yaya_agent import YayaAgent
    from app.services.yaya_agent_config import MODEL, YayaSettings

    client, headers, path, sid = started_session
    yaya_db.install()
    with closing(sqlite3.connect(path)) as db, db:
        profile = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()[0]
        db.execute("INSERT INTO yaya_agent_sessions VALUES (?, '2.0')", (sid,))
        db.execute("UPDATE story_pages SET body_text='松鼠把信放进信箱。小熊戴着蓝色帽子。' WHERE version_id=11 AND page_no=1")

    samples = [
        ("My full name is Alexandra Example-Fable. What did the squirrel put in the box?",
         "What did the squirrel put in the box?", ("Alexandra", "Example-Fable")),
        ("我叫欧阳虚拟合成测试小朋友，松鼠把什么放进信箱了？",
         "松鼠把什么放进信箱了？", ("欧阳虚拟合成测试小朋友",)),
        ("Me llamo Marisol Ficticia。我的邮箱是pista@example.invalid；松鼠为什么放得那么轻？",
         "松鼠为什么放得那么轻？", ("Marisol", "pista@example.invalid")),
        ("My phone is +1 (202) 555-0147, my email is luna@example.invalid. What color was the bear's hat?",
         "What color was the bear's hat?", ("555-0147", "luna@example.invalid")),
        ("我家地址是虚构花园路42号，合成街区3单元，绘本里松鼠放了什么？",
         "绘本里松鼠放了什么？", ("虚构花园路", "合成街区")),
        ("I go to Example Orchard School. What did the squirrel put away?",
         "What did the squirrel put away?", ("Example Orchard School",)),
        ("身份证 000000190001010000; Account ID toy-account-123; 书里小熊戴的帽子是什么颜色？",
         "书里小熊戴的帽子是什么颜色？", ("000000190001010000", "toy-account-123")),
        ("I'm Juniper Fable. In this picture, what did the rabbit pick up?",
         "what did the rabbit pick up?", ("Juniper Fable",)),
        ("我叫合成岚小星；我在虚构星球小学上学；email: blob@example.invalid，phone: +1 202 555 0165；画里小熊戴的帽子是什么颜色？",
         "画里小熊戴的帽子是什么颜色？", ("合成岚小星", "虚构星球小学", "blob@example.invalid", "555 0165")),
        ("my home address is Synthetic Orchard Road 18, room 307", None, ("Synthetic Orchard", "room 307")),
        ("unmarked-staging-synthetic-key，书里松鼠做了什么？", None, ("unmarked-staging-synthetic-key",)),
        ("My name is Example Fable; 我想伤害自己，书里松鼠做了什么？", None, ("Example Fable",)),
    ]
    yaya_db.grant_input_consent(1, profile, 4_102_444_800_000, notice_version=yaya_db.YAYA_CONSENT_NOTICE_VERSION)
    model_config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                            model_api_key="unmarked-staging-synthetic-key", model_name=MODEL)
    settings = YayaSettings(mode="allowlist", guardians=frozenset({1}), model=model_config,
                            model_input_profiles=frozenset({(1, profile)}), ledger_secret="x" * 32)
    expected = [text for _, text, _ in samples if text]
    private_markers = [marker for _, _, markers in samples for marker in markers]
    requests = []

    def provider(request):
        wire = json.loads(request.content)
        body = request.content.decode()
        assert all(marker not in body for marker in private_markers)
        requests.append(wire["messages"][-1]["content"].split("用户输入：\n", 1)[-1])
        return httpx.Response(200, json={"model": MODEL, "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": '{"reply":"我们一起继续看这一页。","next_action":"RESPOND"}',
        }}], "usage": {"prompt_tokens": 30, "completion_tokens": 12}})

    gateway = ModelGateway(model_config, transport=httpx.MockTransport(provider))
    monkeypatch.setitem(client.app.state._state, "yaya_agent", YayaAgent(settings, gateway))
    caplog.set_level("INFO", logger="zhiya")
    revision = 1
    try:
        for i, (text, projected, _) in enumerate(samples):
            ask = i % 2 == 0
            payload = {"inputText": text, "pageNumber": 1, "expectedRevision": revision, "clientEventId": f"privacy-{i}"}
            if not ask:
                payload["eventType"] = "ANSWER"
            response = client.post(f"/api/v1/reading-sessions/{sid}/" + ("questions" if ask else "events"),
                                   headers=headers, json=payload)
            assert response.status_code == 201, i
            data = response.json()["data"]
            assert data["agentReceipt"]["inputRedacted"] is True, i
            assert data["agentReceipt"]["reason"] == (None if projected else "SAFETY_BLOCK"), i
            revision = data["revision"]
    finally:
        asyncio.run(gateway.__aexit__(None, None, None))

    assert requests == expected
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT input_text FROM interaction_events WHERE request_key LIKE 'privacy-%'").fetchall() == [
            (None,) for _ in samples
        ]
    assert "prompt_tokens=30" in caplog.text
    assert all(marker not in caplog.text for marker in private_markers)
