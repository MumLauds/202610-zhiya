import asyncio
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import yaya_agent, yaya_memory as store
from app.main import create_app
from app.model_gateway import ModelReply
from app.services.yaya_agent import YayaAgent
from app.services.yaya_agent_config import MODEL, YayaSettings
from app.services.yaya_memory import manager, retriever, validator, worker
from reading_fixtures import enter_child_mode, env


@pytest.fixture
def memory_env(env, monkeypatch):
    client, other, path = env
    yaya_agent.install()
    store.install()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE story_versions SET title='小兔子的森林' WHERE id=11")
        db.execute("UPDATE story_pages SET body_text='小兔打开雨伞，走到小熊身边。' WHERE version_id=11 AND page_no=1")
    calls = []

    async def model(**kwargs):
        calls.append(kwargs)
        if kwargs["json_schema"]["name"] == "yaya_memory_candidates":
            evidence = json.loads(kwargs["context_text"])
            rows = []
            for row in evidence:
                for value, key, kind in (
                    ("我最喜欢小兔子", "小兔子", "INTEREST"),
                    ("我很喜欢小兔子", "小兔子", "INTEREST"),
                    ("我喜欢森林冒险", "森林冒险", "STORY_PREFERENCE"),
                    ("下次继续聊雨伞", "雨伞", "OPEN_TOPIC"),
                    ("我不喜欢小兔子", "小兔子", "INTEREST"),
                ):
                    if value in row["text"]:
                        rows.append(dict(type=kind, value=value, key=key,
                                         evidence_event_ids=[row["eventId"]], confidence=.95, explicit=True))
            return ModelReply(json.dumps({"memories": rows[:5]}), "mock-memory", 21, 14)
        return ModelReply('{"reply":"一起看看小兔打开的雨伞吧。","next_action":"RESPOND","emotion":"curious"}')

    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic-test", model_name=MODEL)
    agent = YayaAgent(YayaSettings(mode="default", model=config, ledger_secret="x" * 32),
                      SimpleNamespace(generate_detailed=model))
    agent.memory_enabled = True
    monkeypatch.setitem(client.app.state._state, "yaya_agent", agent)
    monkeypatch.setitem(client.app.state._state, "yaya_memory_enabled", True)
    return client, other, path, agent, calls


def new_profile(client):
    headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
    profile = client.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_4_5", "preferredMinutes": 10,
    }).json()["data"]["childProfileId"]
    return headers, profile, f"/api/v1/child-profiles/{profile}"


def authorize(client, base, headers, *, memory=True):
    res = client.put(base + "/yaya-consent", headers=headers, json={"confirmed": True, "noticeVersion": "yaya-parent-v2"})
    assert res.status_code == 200, res.text
    if memory:
        res = client.put(base + "/memory-consent", headers=headers, json={
            "confirmed": True, "noticeVersion": store.NOTICE_VERSION,
        })
        assert res.status_code == 200 and res.json()["data"]["status"] == "ACTIVE", res.text


def session(client, profile, headers, version=11):
    response = client.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": version, "mode": "PARENT_CHILD",
    })
    assert response.status_code == 201, response.text
    sid = response.json()["data"]["readingSessionId"]
    url = f"/api/v1/reading-sessions/{sid}"
    assert event(client, headers, url, 0, event_type="STARTED")["revision"] == 1
    return url


def event(client, headers, url, revision, text=None, *, event_type="ANSWER", route="events"):
    fields = {"eventType": event_type} if route == "events" else {}
    if text is not None:
        fields["inputText"] = text
    response = client.post(f"{url}/{route}", headers=headers, json={
        "pageNumber": 1, "expectedRevision": revision, "clientEventId": f"event-{revision}", **fields,
    })
    assert response.status_code == 201, response.text
    return response.json()["data"]


def finish(client, headers, url, revision):
    response = client.post(url + "/completions", headers=headers,
                           json={"expectedRevision": revision, "clientEventId": "finish", "reason": "USER_FINISH"})
    assert response.status_code == 200, response.text


def memories(client, profile_path):
    response = client.get(profile_path + "/memories")
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    return response.json()["data"]["items"]


def test_migrations_are_additive_and_idempotent(env):
    _, _, path = env
    tables = ["yaya_memory_consents", "yaya_memories", "yaya_memory_sources", "yaya_memory_jobs",
              "yaya_memory_events", "yaya_memory_event_consents"]
    store.install(enable_fts=False)
    store.install(enable_fts=False)
    assert path.exists()
    with store.transaction() as db:
        assert all(store.table_exists(db, name) for name in tables)
        assert not store.table_exists(db, "yaya_memory_search")
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 2
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert not retriever.retrieve(db, 999, "invalid", "小兔子", store.now_ms())
    store.install()
    store.install()
    with store.transaction() as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_lifespan_defaults_memory_on_with_configured_agent_and_honors_kill_switch(env, monkeypatch):
    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic-lifespan", model_name=MODEL)
    yaya_settings = YayaSettings(mode="default", model=config, ledger_secret="x" * 32)
    monkeypatch.setenv("YAYA_MEMORY_ENABLED", "false")
    off = create_app(Settings(), yaya_settings=yaya_settings)
    with TestClient(off):
        assert not off.state.yaya_memory_enabled
        with store.transaction() as db:
            assert not store.table_exists(db, "yaya_memories")
    monkeypatch.delenv("YAYA_MEMORY_ENABLED")
    on = create_app(Settings(), yaya_settings=yaya_settings)
    with TestClient(on):
        assert on.state.yaya_memory_enabled and on.state.yaya_agent.memory_enabled
        with store.transaction() as db:
            assert store.table_exists(db, "yaya_memories")


def test_memory_cross_session_and_guardian_controls(memory_env):
    client, other, _, agent, calls = memory_env
    headers, profile, base = new_profile(client)
    assert other.get(base + "/memory-settings").status_code == 404
    assert client.put(base + "/memory-consent", json={"confirmed": True, "noticeVersion": store.NOTICE_VERSION}).status_code == 403
    assert client.put(base + "/memory-consent", headers=headers, json={
        "confirmed": True, "noticeVersion": store.NOTICE_VERSION}).status_code == 409
    authorize(client, base, headers, memory=False)
    first = session(client, profile, headers)
    event(client, headers, first, 1, "我喜欢鲸鱼")
    authorize(client, base, headers)
    event(client, headers, first, 2, "我最喜欢小兔子，我喜欢森林冒险")
    event(client, headers, first, 3, "我的地址是未来路12345号")
    event(client, headers, first, 4, "下次继续聊雨伞")
    finish(client, headers, first, 5)
    finish(client, headers, first, 5)
    assert asyncio.run(worker.run_once(agent))
    assert not asyncio.run(worker.run_once(agent))
    items = memories(client, base)
    assert {item["type"] for item in items} == {"INTEREST", "STORY_PREFERENCE", "OPEN_TOPIC"}
    assert all(item["status"] == "ACTIVE" and item["sources"] for item in items)
    extraction = [call for call in calls if call["json_schema"]["name"] == "yaya_memory_candidates"]
    assert len(extraction) == 1
    assert "鲸鱼" not in extraction[0]["context_text"] and "未来路" not in extraction[0]["context_text"]
    second = session(client, profile, headers)
    remembered = event(client, headers, second, 1, "今天我们读什么？")
    entries = json.loads(calls[-1]["context_text"])["孩子长期记忆"]["条目"]
    assert {item["类型"] for item in entries[:2]} == {"INTEREST", "STORY_PREFERENCE"}
    assert "_memoryUsed" not in remembered
    event(client, headers, second, 2, "天上是什么颜色？", route="questions")
    normal_context = json.loads(calls[-1]["context_text"])
    assert "孩子长期记忆" not in normal_context
    assert "recentAssistantReplies" not in normal_context
    response = client.patch(base + "/memory-settings", headers=headers, json={"paused": True})
    assert response.json()["data"]["status"] == "PAUSED"
    assert len(memories(client, base)) == 3
    event(client, headers, second, 3, "今天我们读什么？", route="questions")
    assert "孩子长期记忆" not in json.loads(calls[-1]["context_text"])
    assert client.patch(base + "/memory-settings", headers=headers, json={"paused": False}).status_code == 200
    row = next(item for item in items if item["type"] == "INTEREST")
    detail = base + "/memories/" + str(row["memoryId"])
    assert client.patch(detail, headers=headers, json={"value": "我喜欢鲸鱼", "expectedRevision": row["revision"]}).status_code == 200
    with store.transaction() as db:
        generation = yaya_agent.input_consent(db, profile)["consent_generation"]
        assert retriever.retrieve(db, profile, generation, "今天我们读什么？", store.now_ms())[0][-1] == "我喜欢鲸鱼"
        assert retriever.retrieve(db, profile, generation, "鲸鱼在哪里呀？", store.now_ms())[0][-1] == "我喜欢鲸鱼"
        assert not retriever.retrieve(db, profile, generation, "小兔子在哪里呀？", store.now_ms())
    assert client.patch(detail, headers=headers, json={"status": "ARCHIVED", "expectedRevision": row["revision"]}).status_code == 409
    assert client.delete(detail, headers=headers).status_code == 204
    assert client.delete(detail, headers=headers).status_code == 204
    assert client.delete(base + "/memory-consent", headers=headers).status_code == 200
    assert memories(client, base) == []
    authorize(client, base, headers)
    assert memories(client, base) == []
    assert client.delete(base, headers=headers).status_code == 204
    with store.transaction() as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert not db.execute("SELECT 1 FROM yaya_memory_jobs WHERE profile_id=?", (profile,)).fetchone()
        if store.table_exists(db, "yaya_memory_search"):
            assert db.execute("SELECT count(*) FROM yaya_memory_search WHERE yaya_memory_search MATCH '小兔子'").fetchone()[0] == 0


def test_private_original_never_supplies_long_term_memory(memory_env):
    client, _, _, agent, calls = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    first = session(client, profile, headers, version=21)
    event(client, headers, first, 1, "我最喜欢小兔子")
    finish(client, headers, first, 2)
    asyncio.run(worker.run_once(agent))
    assert calls == []
    assert memories(client, base) == []


def test_segmented_question_uses_verified_memory_once(memory_env):
    client, _, _, agent, calls = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    first = session(client, profile, headers)
    event(client, headers, first, 1, "我最喜欢小兔子")
    finish(client, headers, first, 2)
    assert asyncio.run(worker.run_once(agent))
    second = session(client, profile, headers)
    parts = [{"type": "text", "text": "今天我们读什么？"}, {"type": "sticker", "sticker_code": "happy"}]
    payload = {"pageNumber": 1, "expectedRevision": 1, "clientEventId": "segmented-memory", "segments": parts}
    response = client.post(second + "/questions", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    assert response.json()["data"]["segments"] == parts
    assert response.json()["data"]["emotion"] == "curious"
    assert response.json()["data"]["stickerId"] == "yaya_curious_01"
    assert "孩子长期记忆" in json.loads(calls[-1]["context_text"])
    with store.transaction() as db:
        stored = db.execute("SELECT response_json FROM interaction_events WHERE id=?",
                            (response.json()["data"]["interactionEventId"],)).fetchone()[0]
        assert json.loads(stored)["_memoryUsed"] is True
    count = len(calls)
    replay = client.post(second + "/questions", headers=headers, json=payload)
    assert replay.status_code == 200 and replay.json()["data"] == response.json()["data"]
    assert len(calls) == count


def test_experience_and_source_deletion(memory_env):
    client, _, _, agent, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    url = session(client, profile, headers)
    finish(client, headers, url, 1)
    assert asyncio.run(worker.run_once(agent))
    assert [(item["type"], item["value"]) for item in memories(client, base)] == [
        ("SHARED_EXPERIENCE", "一起读过《小兔子的森林》"),
    ]
    with store.transaction() as db:
        generation = yaya_agent.input_consent(db, profile)["consent_generation"]
        assert retriever.retrieve(db, profile, generation, "小兔子的森林", store.now_ms())[0][2] == "SHARED_EXPERIENCE"
    with store.transaction(write=True) as db:
        if store.table_exists(db, "yaya_memory_search"):
            for trigger in ("insert", "delete", "update"):
                db.execute(f"DROP TRIGGER yaya_memory_search_{trigger}")
            db.execute("DROP TABLE yaya_memory_search")
        assert retriever.retrieve(db, profile, generation, "小兔子的森林", store.now_ms())[0][2] == "SHARED_EXPERIENCE"
    assert client.delete(url, headers=headers).status_code == 204
    assert memories(client, base) == []


def test_worker_recovery_and_revoke_during_dispatch(memory_env):
    client, _, _, agent, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    url = session(client, profile, headers)
    event(client, headers, url, 1, "我最喜欢小兔子")
    finish(client, headers, url, 2)
    lost = worker.claim()
    with store.transaction(write=True) as db:
        db.execute("UPDATE yaya_memory_jobs SET lease_until=0 WHERE id=?", (lost.job_id,))
    recovered = worker.claim()
    assert recovered.worker_token != lost.worker_token
    assert worker.prepare(recovered, agent.settings)
    with store.transaction(write=True) as db:
        db.execute("UPDATE yaya_memory_jobs SET lease_until=0 WHERE id=?", (lost.job_id,))
    assert worker.claim() is None
    assert client.delete(base + "/memory-consent", headers=headers).status_code == 200
    assert not worker.can_dispatch(recovered, agent.settings)
    worker.finish(recovered, agent.settings, ())
    assert memories(client, base) == []


def test_candidate_fails_closed():
    evidence = {1: {"input_text": "也许我喜欢森林"}, 2: {"input_text": "我今天很开心"}}
    proposed = validator.Candidate(type="INTEREST", key="森林", value="我喜欢森林",
                                   evidence_event_ids=[1], confidence=.95, explicit=True)
    assert validator.validate(proposed, evidence).status == "PENDING_REVIEW"
    assert validator.validate(proposed.model_copy(update={"evidence_event_ids": [11]}), evidence) is None
    assert validator.validate(proposed.model_copy(update={"value": "我喜欢森林，我叫小李"}), evidence) is None
    assert validator.validate(proposed.model_copy(update={"key": "开心", "value": "我今天很开心",
                                                          "evidence_event_ids": [2]}), evidence) is None


def test_child_mode_never_reads_memory(memory_env):
    client, _, _, _, _ = memory_env
    _, profile, _ = enter_child_mode(client, 11)
    assert client.get(f"/api/v1/child-profiles/{profile}/memories").status_code == 403


def test_preference_merge_archive_and_generation_change(memory_env):
    client, _, _, agent, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    for phrase in ("我最喜欢小兔子", "我很喜欢小兔子", "我不喜欢小兔子"):
        url = session(client, profile, headers)
        event(client, headers, url, 1, phrase)
        finish(client, headers, url, 2)
        assert asyncio.run(worker.run_once(agent))
    rows = [item for item in memories(client, base) if item["type"] == "INTEREST"]
    assert [(row["status"], row["evidenceCount"]) for row in rows] == [("ACTIVE", 1), ("ARCHIVED", 2)]
    _, other_profile, other_base = new_profile(client)
    authorize(client, other_base, headers)
    assert memories(client, other_base) == []
    with store.transaction() as db:
        generation = yaya_agent.input_consent(db, profile)["consent_generation"]
        assert retriever.retrieve(db, profile, generation, "小兔子", store.now_ms())
        assert not retriever.retrieve(db, other_profile, generation, "小兔子", store.now_ms())
    assert client.delete(base + "/yaya-consent", headers=headers).status_code == 200
    authorize(client, base, headers, memory=False)
    with store.transaction() as db:
        new_generation = yaya_agent.input_consent(db, profile)["consent_generation"]
        assert new_generation != generation
        assert not retriever.retrieve(db, profile, new_generation, "小兔子", store.now_ms())
    authorize(client, base, headers)
    assert memories(client, base) == []


def test_retrieval_cap_status_expiry_and_dependency_failure(memory_env, monkeypatch):
    client, _, _, agent, calls = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    topics = ("鲸鱼", "兔子", "恐龙", "森林", "海洋", "太空")
    url = session(client, profile, headers)
    interaction = event(client, headers, url, 1, "，".join(f"我喜欢{topic}" for topic in topics))
    event_id = interaction["interactionEventId"]
    with store.transaction(write=True) as db:
        consent = store.consent(db, profile)
        event_row = db.execute("SELECT created_at FROM interaction_events WHERE id=?", (event_id,)).fetchone()
        for topic in topics:
            memory = validator.Memory("INTEREST", topic, f"我喜欢{topic}", (event_id,), .95,
                                      "PENDING_REVIEW" if topic == "太空" else "ACTIVE")
            manager.merge(db, profile, consent["consent_generation"], memory, {event_id: event_row}, store.now_ms())
        generation, now = consent["agent_generation"], store.now_ms()
        assert len(retriever.retrieve(db, profile, generation, "、".join(topics), now)) == retriever.LIMIT
        assert not retriever.retrieve(db, profile, generation, "想和你聊太空", now)
        assert not retriever.retrieve(db, profile, generation, "鲸鱼", consent["expires_at"])

    def unavailable(*_args, **_kwargs):
        raise sqlite3.OperationalError("synthetic")

    monkeypatch.setattr(retriever, "retrieve", unavailable)
    reply = event(client, headers, url, 2, "今天我们读什么？", route="questions")
    assert reply["agentReceipt"]["version"] == "2.0" and reply["outputText"]
    assert "孩子长期记忆" not in json.loads(calls[-1]["context_text"])
    assert not asyncio.run(worker.run_once(agent))


def test_finishing_without_memory_consent_does_not_queue(memory_env):
    client, _, _, agent, calls = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers, memory=False)
    url = session(client, profile, headers)
    event(client, headers, url, 1, "我最喜欢小兔子")
    finish(client, headers, url, 2)
    assert not asyncio.run(worker.run_once(agent))
    assert memories(client, base) == []
    assert all(call["json_schema"]["name"] == "yaya_reading_turn" for call in calls)


def test_guardian_can_revoke_while_memory_is_disabled(memory_env, monkeypatch):
    client, _, _, agent, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    url = session(client, profile, headers)
    finish(client, headers, url, 1)
    assert asyncio.run(worker.run_once(agent))
    assert memories(client, base)
    monkeypatch.setitem(client.app.state._state, "yaya_memory_enabled", False)
    settings = client.get(base + "/memory-settings").json()["data"]
    assert settings["enabled"] is False and settings["hasConsent"] is True
    assert client.patch(base + "/memory-settings", headers=headers, json={"paused": False}).status_code == 404
    assert client.put(base + "/memory-consent", headers=headers, json={
        "confirmed": True, "noticeVersion": store.NOTICE_VERSION}).status_code == 404
    for _ in range(2):
        revoked = client.delete(base + "/memory-consent", headers=headers)
        assert revoked.status_code == 200 and not revoked.json()["data"]["hasConsent"]
    monkeypatch.setitem(client.app.state._state, "yaya_memory_enabled", True)
    assert client.get(base + "/memory-settings").json()["data"]["status"] == "NOT_GRANTED"
    assert memories(client, base) == []


@pytest.mark.parametrize(("source", "value", "status"), [
    ("我不喜欢恐龙", "喜欢恐龙", "PENDING_REVIEW"),
    ("我喜欢恐龙吗？", "我喜欢恐龙", "PENDING_REVIEW"),
    ("我喜欢恐龙？", "我喜欢恐龙", "PENDING_REVIEW"),
    ("我喜欢恐龙吗", "我喜欢恐龙吗", "PENDING_REVIEW"),
    ("我不喜欢恐龙。", "我不喜欢恐龙", "ACTIVE"),
    ("我喜欢森林，我喜欢恐龙。", "我喜欢恐龙", "ACTIVE"),
])
def test_candidate_preserves_source_meaning(source, value, status):
    proposed = validator.Candidate(type="INTEREST", key="恐龙", value=value,
                                   evidence_event_ids=[1], confidence=.95, explicit=True)
    assert validator.validate(proposed, {1: {"input_text": source}}).status == status


def test_pending_match_respects_time_of_conflicting_preference(memory_env):
    client, _, _, _, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    url = session(client, profile, headers)
    negative, positive = "我不喜欢恐龙", "我喜欢恐龙"
    phrases = [negative, negative, positive, negative, negative]
    ids = [event(client, headers, url, rev, phrase)["interactionEventId"]
           for rev, phrase in enumerate(phrases, 1)]
    with store.transaction(write=True) as db:
        consent = store.consent(db, profile)
        now = store.now_ms()

        def merge(index, timestamp, status):
            candidate = validator.Memory("INTEREST", "恐龙", phrases[index], (ids[index],), .95, status)
            manager.merge(db, profile, consent["consent_generation"], candidate,
                          {ids[index]: {"created_at": timestamp}}, now)

        def statuses():
            return dict(db.execute("SELECT value,status FROM yaya_memories WHERE profile_id=?", (profile,)))

        merge(0, now - 3, "PENDING_REVIEW")
        merge(2, now - 1, "ACTIVE")
        for index, timestamp in [(1, now - 2), (3, now - 1)]:
            merge(index, timestamp, "ACTIVE")
            assert statuses() == {negative: "PENDING_REVIEW", positive: "ACTIVE"}
        merge(4, now, "ACTIVE")
        assert statuses() == {negative: "ACTIVE", positive: "ARCHIVED"}


def test_retrieval_includes_older_full_text_match(memory_env):
    client, _, _, _, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    url = session(client, profile, headers)
    source = event(client, headers, url, 1, "我喜欢三角龙")["interactionEventId"]
    with store.transaction(write=True) as db:
        if not store.table_exists(db, "yaya_memory_search"):
            pytest.skip("SQLite trigram FTS5 unavailable")
        consent = store.consent(db, profile)
        now = store.now_ms()
        topics = ["三角龙"] + [f"绘本{chr(0x4e00 + i)}" for i in range(250)]
        for index, topic in enumerate(topics):
            memory = validator.Memory("INTEREST", topic, f"我喜欢{topic}", (source,), .95, "ACTIVE")
            manager.merge(db, profile, consent["consent_generation"], memory,
                          {source: {"created_at": now - 250 + index}}, now)
        result = retriever.retrieve(db, profile, consent["agent_generation"], "三角龙", now)
        assert [item[3] for item in result] == ["我喜欢三角龙"]


@pytest.mark.parametrize(("text", "key", "kind", "expected"), [
    ("下次聊雨伞", "雨伞", "INTERACTION_PREFERENCE", "OPEN_TOPIC"),
    ("明天还想看小兔子的故事", "小兔子", "INTEREST", "OPEN_TOPIC"),
    ("以后我们再讲海洋动物", "海洋动物", "OPEN_TOPIC", "OPEN_TOPIC"),
    ("我希望芽芽慢一点说", "慢一点", "INTERACTION_PREFERENCE", "INTERACTION_PREFERENCE"),
    ("下次不要聊雨伞", "雨伞", "OPEN_TOPIC", None),
    ("如果下次聊雨伞就好了", "雨伞", "OPEN_TOPIC", None),
    ("我今天正在聊雨伞", "雨伞", "OPEN_TOPIC", None),
    ("下次聊这个话题", "话题", "OPEN_TOPIC", None),
])
def test_evidence_controls_topic_type(text, key, kind, expected):
    candidate = validator.Candidate(type=kind, key=key, value=text, evidence_event_ids=[12],
                                    confidence=.95, explicit=True)
    result = validator.validate(candidate, {12: {"input_text": text}})
    assert (result.kind if result else None) == expected
    if result:
        assert (result.status, result.event_ids) == ("ACTIVE", (12,))
    assert validator.validate(candidate, {12: {"input_text": "另一个话题"}}) is None


@pytest.mark.parametrize("subject", ["森林", "小兔子"])
def test_memory_does_not_supply_page_facts(subject):
    from app.services.yaya_memory.context_builder import grounded_reply

    entries = [{"类型": "INTEREST", "内容": "我喜欢" + subject}]
    claim = f"这里有{subject}。"
    question = "这页画了什么？"
    assert grounded_reply(claim, None, question, entries, [claim]) is None
    for page in ("小熊戴着帽子。", f"这里没有{subject}。"):
        repaired = grounded_reply(claim, None, question, entries, [page])
        assert repaired and subject not in repaired
    for prompt in ("今天我们读什么？", "还记得我喜欢什么吗？"):
        repaired = grounded_reply(claim, None, prompt, entries, ["小熊戴着帽子。"])
        assert "我喜欢" + subject in repaired and claim not in repaired


def test_successor_keeps_original_interest_source(memory_env):
    client, _, _, agent, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    first = session(client, profile, headers)
    original = event(client, headers, first, 1, "我最喜欢小兔子")
    finish(client, headers, first, 2)
    assert asyncio.run(worker.run_once(agent))
    with store.transaction(write=True) as db:
        generation = yaya_agent.input_consent(db, profile)["consent_generation"]
        def interests():
            return retriever.retrieve(db, profile, generation, "今天我们读什么？", store.now_ms())
        assert interests()
        db.execute("UPDATE story_versions SET status='RETIRED' WHERE id=11")
        assert not interests()
        assert store.table_exists(db, "library_edition_reviews")
        db.execute("""INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,age_min,age_max,
                   license_note,status,reviewed_by_id,reviewed_at,created_at,branching)
                   SELECT 99011,storybook_id,99,title,topics_json,age_min,age_max,license_note,'PUBLISHED',
                   reviewed_by_id,reviewed_at,created_at,branching FROM story_versions WHERE id=11""")
        assert not interests()
        db.execute("""INSERT INTO library_edition_reviews(version_id, previous_version_id, cover_ref)
                      VALUES(99011,11,'upgrade-cover.png')""")
        assert interests()
        assert db.execute("SELECT 1 FROM yaya_memory_sources WHERE event_id=?",
                          (original["interactionEventId"],)).fetchone()
        db.execute("UPDATE story_versions SET status='WITHDRAWN' WHERE id=11")
        assert not interests()


@pytest.mark.parametrize(("source", "topic"), [
    ("下次聊雨伞", "雨伞"), ("下次我们聊雨伞", "雨伞"), ("我想下次聊雨伞", "雨伞"),
    ("我们下次聊雨伞", "雨伞"), ("下次请聊雨伞", "雨伞"), ("下次我们继续聊雨伞", "雨伞"),
    ("明天还想看小兔子的故事", "小兔子的故事"), ("以后我们再聊海洋动物", "海洋动物"),
    ("下次一起讲讲恐龙", "恐龙"),
])
def test_topic_recovers_original_utterance(source, topic):
    candidate = validator.Candidate(type="INTERACTION_PREFERENCE", key=topic, value=topic,
                                    evidence_event_ids=[7], confidence=.95, explicit=True)
    memory, reason = validator.validate_with_reason(candidate, {7: {"input_text": source}})
    assert (memory.kind, memory.key, memory.value, memory.event_ids, memory.status, reason) == (
        "OPEN_TOPIC", topic, source, (7,), "ACTIVE", "ACCEPTED")


@pytest.mark.parametrize(("source", "reason"), [
    ("下次不要聊雨伞", "NEGATED_INTENT"), ("下次我们不聊雨伞", "NEGATED_INTENT"),
    ("下次聊雨伞吗？", "QUESTION"), ("如果下次聊雨伞就好了", "HYPOTHETICAL_INTENT"),
    ("假如下次聊雨伞", "HYPOTHETICAL_INTENT"), ("我今天正在聊雨伞", "FUTURE_INTENT_NOT_RECOGNIZED"),
    ("芽芽说：下次聊雨伞", "QUOTED_SPEAKER"), ("我不想再聊雨伞", "NEGATED_INTENT"),
    ("下次不要再问我问题", "NEGATED_INTENT"),
])
def test_topic_rejections_have_safe_reason_codes(source, reason):
    candidate = validator.Candidate(type="OPEN_TOPIC", key="雨伞", value="雨伞",
                                    evidence_event_ids=[7], confidence=1., explicit=True)
    assert validator.validate_with_reason(candidate, {7: {"input_text": source}}) == (None, reason)


def test_topic_sources_cannot_lend_each_other_intent():
    text = "下次请聊雨伞，下次讲恐龙"
    candidate = validator.Candidate(type="OPEN_TOPIC", key="雨伞", value=text,
                                    evidence_event_ids=[7], confidence=1., explicit=True)
    evidence = {7: {"input_text": text}, 9: {"input_text": "现在正在聊雨伞"}}
    assert validator.validate(candidate, evidence).value == "下次请聊雨伞"
    assert validator.validate(candidate.model_copy(update={"key": "恐龙"}), evidence).value == "下次讲恐龙"
    assert not validator.validate(candidate.model_copy(update={"evidence_event_ids": [7, 9]}), evidence)
    evidence[9]["input_text"] = "我想下次聊雨伞"
    abbreviated = candidate.model_copy(update={"value": "下次聊雨伞", "evidence_event_ids": [7, 9]})
    assert validator.validate(abbreviated, evidence).event_ids == (7, 9)


def test_topic_merge_recall_and_redacted_diagnostics(memory_env, caplog):
    client, _, _, agent, calls = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    for _ in range(2):
        first = session(client, profile, headers)
        event(client, headers, first, 1, "下次继续聊雨伞")
        finish(client, headers, first, 2)
        with caplog.at_level("INFO", logger="zhiya.yaya_memory"):
            assert asyncio.run(worker.run_once(agent))
    item, = [row for row in memories(client, base) if row["type"] == "OPEN_TOPIC"]
    assert len({src["eventId"] for src in item["sources"]}) == 2
    diagnostic = [rec.getMessage() for rec in caplog.records if "accepted_types=" in rec.getMessage()]
    assert len(diagnostic) == 2 and all("OPEN_TOPIC" in msg and "雨伞" not in msg for msg in diagnostic)
    new = session(client, profile, headers)
    reply = event(client, headers, new, 1, "芽芽，你还记得我们下次要聊什么吗？", route="questions")
    assert json.loads(calls[-1]["context_text"])["孩子长期记忆"]["条目"][0]["类型"] == "OPEN_TOPIC"
    assert "雨伞" in reply["outputText"]
    assert client.patch(base + "/memory-settings", headers=headers, json={"paused": True}).is_success
    event(client, headers, new, 2, "我们上次说好下次聊什么？", route="questions")
    assert "孩子长期记忆" not in json.loads(calls[-1]["context_text"])
    assert client.delete(base + "/memory-consent", headers=headers).is_success
    assert memories(client, base) == []


def test_future_intent_is_recovered_from_the_cited_clause():
    candidate = validator.Candidate(type="INTERACTION_PREFERENCE", key="雨伞", value="雨伞",
                                    evidence_event_ids=[5], confidence=.95, explicit=True)
    result = validator.validate(candidate, {5: {"input_text": "下次我们继续聊雨伞。"}})
    assert (result.kind, result.value, result.status) == ("OPEN_TOPIC", "下次我们继续聊雨伞", "ACTIVE")
    result = validator.validate(candidate, {5: {"input_text": "如果下次聊雨伞就好了。"}})
    assert result is None or result.status == "PENDING_REVIEW"


def test_memory_question_uses_matching_page_sentence_when_draft_adds_a_setting():
    from app.services.yaya_memory.context_builder import grounded_reply

    args = ("森林在山顶。", None, "森林在哪里？", [{"类型": "INTEREST", "内容": "我喜欢森林冒险"}])
    assert grounded_reply(*args, ["小兔走进森林。"]) == "这一页写着「小兔走进森林。」。"
    assert "森林" not in grounded_reply(*args, ["小兔拿着信。"])


def test_compound_interest_quote_requires_a_direct_matching_clause():
    source = "我最喜欢小兔子，我喜欢森林冒险。"
    for key, expected in [("小兔子", "我最喜欢小兔子"), ("森林冒险", "我喜欢森林冒险")]:
        candidate = validator.Candidate(type="INTEREST", key=key, value=source,
                                        evidence_event_ids=[45], confidence=.95, explicit=True)
        result = validator.validate(candidate, {45: {"input_text": source}})
        assert (result.key, result.value, result.status, result.event_ids) == (key, expected, "ACTIVE", (45,))
    candidate = candidate.model_copy(update={"value": "森林冒险"})
    for unsafe in ("如果我喜欢森林冒险。", "我喜欢森林冒险吗？", "我不喜欢森林冒险。", "小兔说：我喜欢森林冒险。"):
        result = validator.validate(candidate, {45: {"input_text": unsafe}})
        assert result is None or result.status == "PENDING_REVIEW"


def test_extraction_diagnostics_omit_private_values(caplog, monkeypatch):
    from app.services.yaya_memory import extractor

    async def generate(**kwargs):
        candidate = dict(type="OPEN_TOPIC", key="雨伞", value="下次聊雨伞", evidence_event_ids=[8],
                         confidence=1., explicit=True)
        return ModelReply(json.dumps({"memories": [candidate]}), "provider-test", 8, 11)

    gateway = SimpleNamespace(generate_detailed=generate)
    with caplog.at_level("INFO", logger="zhiya.yaya_memory"):
        _, result = asyncio.run(extractor.extract(gateway, {8: {"input_text": "假如下次聊雨伞"}}, "synthetic"))
    assert result == []
    message = caplog.records[-1].getMessage()
    assert "OPEN_TOPIC.HYPOTHETICAL_INTENT" in message and "rejected=1" in message
    assert "雨伞" not in message and "synthetic" not in message

    def unavailable(*args, **kwargs):
        raise RuntimeError("diagnostics unavailable")

    monkeypatch.setattr(extractor.logger, "info", unavailable)
    _, result = asyncio.run(extractor.extract(gateway, {8: {"input_text": "下次聊雨伞"}}, "synthetic"))
    assert len(result) == 1 and result[0].status == "ACTIVE"


def test_verified_catalog_and_corrected_interest_on_guardian_questions(memory_env):
    client, _, _, agent, calls = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    first = session(client, profile, headers)
    event(client, headers, first, 1, "我最喜欢小兔子，我喜欢森林冒险")
    finish(client, headers, first, 2)
    assert asyncio.run(worker.run_once(agent))
    with store.transaction(write=True) as db:
        db.execute("UPDATE story_versions SET topics_json=? WHERE id=11", ('["自然观察"]',))
        db.execute("UPDATE story_versions SET topics_json=? WHERE id<>11", ('["鲸鱼"]',))
        assert db.execute("SELECT settled_micros FROM yaya_memory_events WHERE action='MODEL_DISPATCH'").fetchone()[0] > 0
    second = session(client, profile, headers)
    answer = event(client, headers, second, 1, "今天我们读什么？", route="questions")
    book = answer["agentReceipt"]["recommendedBook"]
    assert book == {"storybookId": 1, "storyVersionId": 11, "title": "小兔子的森林"}
    assert book["title"] in answer["outputText"] and "森林冒险" in answer["outputText"]
    assert client.get(f"/api/v1/story-versions/{book['storyVersionId']}").json()["data"]["title"] == book["title"]
    card = next(x for x in memories(client, base) if x["type"] == "INTEREST")
    edited = client.patch(base + "/memories/" + str(card["memoryId"]), headers=headers,
                          json={"value": "我喜欢鲸鱼", "expectedRevision": card["revision"]})
    assert edited.status_code == 200
    with store.transaction(write=True) as db:
        db.execute("UPDATE story_versions SET status='PUBLISHED',title='鲸鱼游大海',topics_json=? WHERE id=42",
                   ('["自然观察"]',))
    third = session(client, profile, headers)
    answer = event(client, headers, third, 1, "今天我们读什么？", route="questions")
    entries = json.loads(calls[-1]["context_text"])["孩子长期记忆"]["条目"]
    assert any("鲸鱼" in x["内容"] for x in entries) and all("小兔子" not in x["内容"] for x in entries)
    assert "我喜欢鲸鱼" in answer["outputText"]
    whale = answer["agentReceipt"]["recommendedBook"]
    assert whale == {"storybookId": 4, "storyVersionId": 42, "title": "鲸鱼游大海"}
    assert whale["title"] in answer["outputText"] and "小兔子" not in answer["outputText"]
    assert client.get(f"/api/v1/story-versions/{whale['storyVersionId']}").json()["data"]["title"] == whale["title"]
    with store.transaction(write=True) as db:
        db.execute("UPDATE story_versions SET topics_json='[]' WHERE id IN (11,42)")
    missing = event(client, headers, third, 2, "今天我们读什么？")
    assert "没有找到" in missing["replyText"] and "recommendedBook" not in missing["agentReceipt"]


def test_reading_and_worker_refuse_before_dispatch_when_combined_cap_is_full(memory_env):
    from dataclasses import replace

    client, _, _, agent, calls = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    url = session(client, profile, headers)
    event(client, headers, url, 1, "我最喜欢小兔子")
    finish(client, headers, url, 2)
    with store.transaction(write=True) as db:
        spent = db.execute("SELECT sum(coalesce(settled_micros,ceiling_micros)) FROM yaya_agent_calls").fetchone()[0]
        db.execute("INSERT INTO yaya_memory_events(profile_id,action,reserved_micros,created_at) "
                   "VALUES(?,'MODEL_DISPATCH',100,?)", (profile, store.now_ms()))
    agent.settings = replace(agent.settings, daily_micros=spent + 100)
    before = len(calls)
    assert asyncio.run(worker.run_once(agent))
    next_session = session(client, profile, headers)
    blocked = event(client, headers, next_session, 1, "今天我们读什么？", route="questions")
    assert blocked["agentReceipt"]["reason"] == "BUDGET_LIMIT" and len(calls) == before
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0] == 1
        assert db.execute("SELECT dispatched_at FROM yaya_memory_jobs").fetchone()[0] is None
        assert db.execute("SELECT count(*) FROM yaya_memory_events WHERE action='MODEL_DISPATCH'").fetchone()[0] == 1


@pytest.mark.parametrize("scenario", ["unknown-timeout", "cancel-before-gateway", "invalid-billed-output"])
def test_worker_reservation_after_dispatch_failure(memory_env, monkeypatch, scenario):
    from app.errors import ServiceError

    client, _, _, agent, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers)
    url = session(client, profile, headers)
    event(client, headers, url, 1, "我最喜欢小兔子")
    finish(client, headers, url, 2)
    calls = []

    async def unsuccessful_model(**kwargs):
        calls.append(1)
        if scenario == "invalid-billed-output":
            return ModelReply("invalid", "synthetic-receipt", 20, 12)
        raise ServiceError("MODEL_TIMEOUT", "合成超时")

    monkeypatch.setattr(agent.gateway, "generate_detailed", unsuccessful_model)
    sent = scenario != "cancel-before-gateway"
    if not sent:
        monkeypatch.setattr(worker, "can_dispatch", lambda *_: False)
    assert asyncio.run(worker.run_once(agent))
    assert not asyncio.run(worker.run_once(agent))
    assert len(calls) == int(sent)
    assert all(row["type"] == "SHARED_EXPERIENCE" for row in memories(client, base))
    with store.transaction() as db:
        rows = db.execute("SELECT reserved_micros,settled_micros FROM yaya_memory_events "
                          "WHERE action='MODEL_DISPATCH'").fetchall()
        assert len(rows) == 1 and rows[0][0] > 0
        expected = {"unknown-timeout": None, "cancel-before-gateway": 0,
                    "invalid-billed-output": agent.settings.cost_micros(20, 12)}
        assert rows[0][1] == expected[scenario]


def test_enabled_memory_requires_agent_and_successful_migration(env, monkeypatch):
    with pytest.raises(ValueError, match="YAYA_AGENT2_MODE"):
        create_app(Settings(), yaya_settings=YayaSettings(), yaya_memory_enabled=True)
    config = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                      model_api_key="synthetic", model_name=MODEL)
    agent = YayaSettings(mode="default", model=config, ledger_secret="x" * 32)

    def unavailable():
        raise sqlite3.OperationalError("synthetic migration failure")

    monkeypatch.setattr(store, "install", unavailable)
    app = create_app(Settings(), yaya_settings=agent, yaya_memory_enabled=True)
    with pytest.raises(RuntimeError, match="memory migration failed"), TestClient(app):
        pytest.fail("startup must stop before serving")
    assert not app.state.yaya_memory_enabled


def test_memory_settings_safe_with_agent_off(env):
    client, other, _ = env
    headers, _, base = new_profile(client)
    response = client.get(base + "/memory-settings")
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    settings = response.json()["data"]
    assert not any(settings[key] for key in ("enabled", "deploymentEligible", "agentConsentReady", "hasConsent"))
    assert settings["status"] == "NOT_GRANTED"
    consent = {"confirmed": True, "noticeVersion": store.NOTICE_VERSION}
    assert client.put(base + "/memory-consent", headers=headers, json=consent).status_code == 404
    assert other.get(base + "/memory-settings").status_code == 404


def test_memory_consent_uses_staging_guardian_and_profile_allowlists(memory_env, monkeypatch):
    client, outsider, _, agent, _ = memory_env
    headers, profile, base = new_profile(client)
    _, _, sibling = new_profile(client)
    outsider_headers, _, outsider_profile = new_profile(outsider)
    guardian = client.get("/api/v1/auth/sessions/current").json()["data"]["accountId"]
    for name, value in {
        "YAYA_AGENT2_STAGE": "staging", "YAYA_AGENT2_MODE": "allowlist",
        "YAYA_AGENT2_ALLOWLIST": str(guardian), "YAYA_AGENT2_INPUT_ALLOWLIST": f"{guardian}:{profile}",
        "YAYA_AGENT2_API_URL": agent.settings.model.model_api_url,
        "YAYA_AGENT2_API_KEY": "synthetic-memory-staging-only", "YAYA_AGENT2_LEDGER_SECRET": "x" * 32,
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(agent, "settings", YayaSettings.from_env())
    consent = {"confirmed": True, "noticeVersion": store.NOTICE_VERSION}
    for owner, csrf, path in ((client, headers, sibling), (outsider, outsider_headers, outsider_profile)):
        state = owner.get(path + "/memory-settings").json()["data"]
        assert state["enabled"] and not state["deploymentEligible"] and not state["agentConsentReady"]
        assert owner.put(path + "/memory-consent", headers=csrf, json=consent).status_code == 409
    assert client.put(base + "/memory-consent", headers=headers, json=consent).status_code == 409
    authorize(client, base, headers, memory=False)
    state = client.get(base + "/memory-settings").json()["data"]
    assert state["deploymentEligible"] and state["agentConsentReady"] and not state["hasConsent"]
    first = client.put(base + "/memory-consent", headers=headers, json=consent)
    second = client.put(base + "/memory-consent", headers=headers, json=consent)
    assert first.status_code == second.status_code == 200
    assert first.json()["data"]["expiresAt"] == second.json()["data"]["expiresAt"]


def test_default_enrollment_isolated_by_family_and_profile(memory_env):
    client, other, _, agent, calls = memory_env
    profiles = [(owner, *new_profile(owner)) for owner in (client, client, other)]
    for owner, headers, profile, base in profiles:
        state = owner.get(base + "/memory-settings").json()["data"]
        assert state["deploymentEligible"] and state["status"] == "NOT_GRANTED"
        assert not state["agentConsentReady"] and not state["hasConsent"]
        authorize(owner, base, headers, memory=False)
        state = owner.get(base + "/memory-settings").json()["data"]
        assert state["agentConsentReady"] and not state["hasConsent"]
    _, headers, profile, base = profiles[0]
    authorize(client, base, headers)
    url = session(client, profile, headers)
    event(client, headers, url, 1, "我最喜欢小兔子")
    finish(client, headers, url, 2)
    assert asyncio.run(worker.run_once(agent))
    card = next(item for item in memories(client, base) if item["type"] == "INTEREST")
    assert other.get(base + "/memories").status_code == 404
    assert other.delete(f"{base}/memories/{card['memoryId']}", headers=profiles[2][1]).status_code == 404
    for owner, headers, profile, base in profiles[1:]:
        url = session(owner, profile, headers)
        before = len(calls)
        event(owner, headers, url, 1, "今天我们读什么？")
        assert len(calls) > before and "孩子长期记忆" not in json.loads(calls[-1]["context_text"])
        finish(owner, headers, url, 2)
        assert not asyncio.run(worker.run_once(agent))
        assert memories(owner, base) == []


def test_worker_continues_after_one_family_has_an_unknown_result(memory_env, monkeypatch):
    client, other, _, agent, _ = memory_env
    profiles = []
    for owner in (client, other):
        headers, profile, base = new_profile(owner)
        profiles.append(base)
        authorize(owner, base, headers)
        url = session(owner, profile, headers)
        event(owner, headers, url, 1, "我最喜欢小兔子")
        finish(owner, headers, url, 2)
    generate = agent.gateway.generate_detailed
    attempts = []

    async def fail_first(**kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("synthetic unknown result")
        return await generate(**kwargs)

    polls = 0

    async def stop_after_second(_):
        nonlocal polls
        polls += 1
        if polls == 2:
            raise asyncio.CancelledError()

    monkeypatch.setattr(agent.gateway, "generate_detailed", fail_first)
    monkeypatch.setattr(worker.asyncio, "sleep", stop_after_second)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker.worker(agent))
    assert len(attempts) == 2
    assert not any(item["type"] == "INTEREST" for item in memories(client, profiles[0]))
    assert any(item["type"] == "INTEREST" for item in memories(other, profiles[1]))
    with store.transaction() as db:
        rows = db.execute("SELECT settled_micros FROM yaya_memory_events WHERE action='MODEL_DISPATCH' ORDER BY id").fetchall()
        assert len(rows) == 2 and rows[0][0] is None and rows[1][0] > 0


def test_extraction_daily_quota_delays_only_the_exhausted_profile(memory_env):
    client, other, _, agent, calls = memory_env
    for owner in (client, other):
        headers, profile, base = new_profile(owner)
        authorize(owner, base, headers)
        if owner is client:
            with store.transaction(write=True) as db:
                db.executemany("""INSERT INTO yaya_memory_events
                    (profile_id,action,reserved_micros,settled_micros,created_at)
                    VALUES(?,'MODEL_DISPATCH',20,10,?)""", [(profile, store.now_ms())] * worker.PROFILE_DAILY_CALLS)
        url = session(owner, profile, headers)
        event(owner, headers, url, 1, "我最喜欢小兔子")
        finish(owner, headers, url, 2)
        before = len(calls)
        assert asyncio.run(worker.run_once(agent))
        assert len(calls) == before + int(owner is other)
        assert any(item["type"] == "INTEREST" for item in memories(owner, base)) is (owner is other)
        with store.transaction() as db:
            state, available = db.execute("SELECT state,available_at FROM yaya_memory_jobs WHERE profile_id=?",
                                          (profile,)).fetchone()
            if owner is client:
                assert state == "QUEUED" and available > store.now_ms()
            else:
                assert state == "SUCCEEDED"


@pytest.mark.parametrize("input_days", [7, 120])
def test_explicit_memory_grant_records_one_bounded_term(memory_env, monkeypatch, input_days):
    client, _, _, _, _ = memory_env
    headers, profile, base = new_profile(client)
    authorize(client, base, headers, memory=False)
    confirmed_at = store.now_ms()
    with store.transaction(write=True) as db:
        db.execute("UPDATE yaya_agent_input_consents SET expires_at=? WHERE profile_id=?",
                   (confirmed_at + input_days * store.DAY_MS, profile))
    clock = confirmed_at
    monkeypatch.setattr(store, "now_ms", lambda: clock)
    payload = {"confirmed": True, "noticeVersion": store.NOTICE_VERSION}
    expiry = confirmed_at + min(input_days, 90) * store.DAY_MS
    for clock in (confirmed_at, confirmed_at + store.DAY_MS):
        response = client.put(base + "/memory-consent", headers=headers, json=payload)
        assert response.status_code == 200
        assert response.json()["data"]["expiresAt"] == expiry
    with store.transaction() as db:
        assert store.consent(db, profile)["granted_at"] == confirmed_at
        assert db.execute("SELECT count(*) FROM yaya_memory_events WHERE profile_id=? AND action='GRANT'",
                          (profile,)).fetchone()[0] == 1
    clock = expiry
    assert client.get(base + "/memory-settings").json()["data"]["status"] == "EXPIRED"
    with store.transaction() as db:
        assert store.active_consent(db, profile, clock) is None
