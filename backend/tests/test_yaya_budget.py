import asyncio
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from threading import Barrier, Event
from types import SimpleNamespace

import httpx
import pytest

from app.config import Settings
from app.db import yaya_agent as ledger
from app.model_gateway import ModelGateway
from app.services.yaya_agent import Context, YayaAgent, question_result
from app.services.yaya_agent_config import MODEL, YayaSettings, rate_micros


@pytest.fixture
def usage_db(tmp_path, monkeypatch, seed_yaya_consents):
    path = tmp_path / "usage.sqlite3"
    path.touch()
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    ledger.install()
    seed_yaya_consents(path, (1, 3), (2, 4), (3, 5), (4, 6))
    return path


def authorized_context(text, material):
    with closing(ledger.connect()) as db:
        generation = ledger.input_consent(db, 3)["consent_generation"]
    return Context(text, (), material, allow_provider=True, child_profile_id=3, consent_generation=generation)


@pytest.mark.parametrize(("value", "micros"), [("0.8", 800_000), ("2.7", 2_700_000), ("1.250001", 1_250_001)])
def test_rate_unit_and_rounding(value, micros):
    assert rate_micros(value) == micros
    assert YayaSettings().cost_micros(1, 1) == 4


@pytest.mark.parametrize("value", ["", "0", "-1", "NaN", "0.0000001", "1001", "1e-3"])
def test_invalid_rates_are_rejected(value):
    with pytest.raises(ValueError):
        rate_micros(value)


@pytest.mark.parametrize(("fault", "expected_reason", "expected_actual"), [
    ("ok", None, 116),
    ("timeout", "API_TIMEOUT", None),
    ("connection", "API_CONNECTION_ERROR", None),
    (401, "API_HTTP_ERROR", None),
    (429, "API_HTTP_ERROR", None),
    (500, "API_HTTP_ERROR", None),
    ("empty", "MODEL_OUTPUT_INVALID", 116),
    ("invalid_json", "MODEL_OUTPUT_INVALID", 116),
    ("no_usage", None, None),
    ("partial_usage", None, None),
    ("bad_body", "MODEL_OUTPUT_INVALID", 116),
    ("wrong_model", "MODEL_OUTPUT_INVALID", None),
    ("overrun", None, 25_000),
])
def test_provider_reserves_then_settles_from_usage(usage_db, fault, expected_reason, expected_actual):
    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-key", model_name=MODEL, model_max_tokens=512)
    settings = YayaSettings(
        mode="allowlist", guardians=frozenset({1}), model=model, ledger_secret="x" * 32,
        model_input_profiles=frozenset({(1, 3)}), daily_micros=15_000,
        guardian_calls=1 if fault == "timeout" else 40,
        session_calls=1 if fault == "timeout" else 20,
        input_micros_per_million=1_250_000, output_micros_per_million=3_500_000,
    )
    reservations = []
    child_expression = "松鼠把信放在哪儿啦？"

    def provider(request):
        wire = json.loads(request.content)
        assert model.model_api_key not in request.content.decode("utf-8")
        assert wire["messages"][-1]["content"].endswith(child_expression)
        assert wire["model"] == MODEL
        response_format = wire["response_format"]
        assert response_format["type"] == "json_schema"
        assert response_format["json_schema"]["strict"] is True
        schema = response_format["json_schema"]["schema"]
        assert schema["additionalProperties"] is False
        assert set(schema["properties"]) == {"reply", "next_action", "followup_question", "sticker_code", "emotion"}
        assert schema["properties"]["emotion"]["type"] == "string"
        assert set(schema["properties"]["emotion"]["enum"]) == {
            "neutral", "happy", "curious", "thinking", "surprised", "encouraging", "empathetic", "excited",
        }
        assert set(schema["properties"]["sticker_code"]["enum"]) == {
            None, "neutral_gentle", "happy_smile", "laugh_happy", "wink_playful", "encourage_smile",
            "thinking_soft", "surprised_soft", "comfort_gentle", "worried_soft", "sad_soft",
            "excited_shine", "hug_comfort",
        }
        assert set(schema["required"]) == {"reply", "next_action"}
        assert schema["if"]["properties"]["next_action"] == {"const": "ASK_FOLLOWUP"}
        assert schema["then"] == {"required": ["followup_question"]}
        assert schema["else"] == {"not": {"required": ["followup_question"]}}
        bound = sum(len(message["content"].encode("utf-8")) for message in wire["messages"]) + 256
        assert wire["max_completion_tokens"] == 256
        with closing(sqlite3.connect(usage_db)) as db:
            ceiling, settled, lease = db.execute(
                "SELECT ceiling_micros, settled_micros, lease_until FROM yaya_agent_calls WHERE call_id='call'"
            ).fetchone()
        expected = (bound * 1_250_000 + 256 * 3_500_000 + 999_999) // 1_000_000
        assert (ceiling, settled) == (expected, None) and lease > 0
        reservations.append(ceiling)
        if fault == "timeout":
            raise httpx.ReadTimeout("synthetic deadline", request=request)
        if fault == "connection":
            raise httpx.ConnectError("synthetic connection failure", request=request)
        if isinstance(fault, int):
            return httpx.Response(fault)
        content = json.dumps({"reply": "松鼠把信放进信箱。", "next_action": "RESPOND"})
        content = {"empty": "", "invalid_json": "{"}.get(fault, content)
        result = {"model": "another-model" if fault == "wrong_model" else MODEL, "choices": [{
            "finish_reason": "length" if fault == "bad_body" else "stop",
            "message": {"role": "assistant", "content": content},
        }]}
        if fault != "no_usage":
            result["usage"] = {"prompt_tokens": 20_000 if fault == "overrun" else 56}
            if fault != "partial_usage":
                result["usage"]["completion_tokens"] = 0 if fault == "overrun" else 13
        return httpx.Response(200, json=result)

    async def connected():
        return False

    async def run():
        async with ModelGateway(model, transport=httpx.MockTransport(provider)) as gateway:
            agent = YayaAgent(settings, gateway)
            context = authorized_context(child_expression, {"currentQuotes": ["松鼠把信放进信箱。"]})
            result = await agent.turn(context, request_id="call", guardian=1, session=2, disconnected=connected)
            if fault in {"timeout", "overrun"}:
                denied = await agent.turn(context, request_id="next", guardian=1, session=2, disconnected=connected)
                assert denied.reason == ("GUARDIAN_CALL_LIMIT" if fault == "timeout" else "BUDGET_LIMIT")
            return result

    outcome = asyncio.run(run())
    assert outcome.reason == expected_reason
    if fault == "ok":
        assert outcome.reply == "松鼠把信放进信箱。"
        assert (outcome.upstream.prompt_tokens, outcome.upstream.completion_tokens) == (56, 13)
    assert len(reservations) == 1
    with closing(sqlite3.connect(usage_db)) as db:
        (call_id, guardian_tag, ceiling, settled, lease_until), = db.execute(
            "SELECT call_id, guardian_tag, ceiling_micros, settled_micros, lease_until FROM yaya_agent_calls"
        ).fetchall()
    assert call_id == "call" and len(guardian_tag) == 64
    assert (ceiling, settled, lease_until) == (reservations[0], expected_actual, 0)


@pytest.mark.parametrize(("reason", "prior_call"), [
    ("BUDGET_LIMIT", None),
    ("CONTEXT_LIMIT", None),
    ("SESSION_CALL_LIMIT", "session"),
    ("GUARDIAN_CALL_LIMIT", "guardian"),
    ("AGENT_BUSY", "session-in-flight"),
    ("AGENT_BUSY", "other-in-flight"),
])
def test_denied_reservations_keep_their_reason_and_do_not_dispatch(usage_db, reason, prior_call):
    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-key", model_name=MODEL)
    settings = YayaSettings(
        mode="allowlist", guardians=frozenset({1}), model=model, ledger_secret="x" * 32,
        model_input_profiles=frozenset({(1, 3)}), daily_micros=1 if reason == "BUDGET_LIMIT" else 1_000_000,
        guardian_calls=1 if prior_call == "guardian" else 40,
        session_calls=1 if prior_call in {"session", "guardian"} else 20,
        concurrency=1 if prior_call == "other-in-flight" else 6,
    )
    if prior_call:
        guardian, session = {
            "session": (1, 2), "guardian": (1, 3),
            "session-in-flight": (1, 2), "other-in-flight": (2, 3),
        }[prior_call]
        assert ledger.reserve(settings, "prior", guardian, session, 1, profile_id=guardian + 2)
        if prior_call in {"session", "guardian"}:
            ledger.settle("prior", 1)

    async def connected():
        return False

    async def run():
        async with ModelGateway(model, transport=httpx.MockTransport(
            lambda _: pytest.fail("provider dispatched without an approved reservation")
        )) as gateway:
            material = {"currentQuotes": ["字" * 9000 if reason == "CONTEXT_LIMIT" else "小熊戴着蓝色帽子。"]}
            return await YayaAgent(settings, gateway).turn(
                authorized_context("帽子是什么颜色？", material),
                request_id="denied", guardian=1, session=2, disconnected=connected,
            )

    outcome = asyncio.run(run())
    assert outcome.public()["reason"] == question_result(outcome).strategyType == reason
    with closing(sqlite3.connect(usage_db)) as db:
        assert db.execute("SELECT call_id FROM yaya_agent_calls").fetchall() == ([("prior",)] if prior_call else [])


@pytest.mark.parametrize(("change", "stage", "failure"), [
    ("revoked", "reserve", "CONSENT_RECORD_MISSING"),
    ("expired", "reserve", "CONSENT_EXPIRED"),
    ("regranted", "reserve", "GENERATION_MISMATCH"),
    ("regranted-after-reservation", "dispatch", "GENERATION_MISMATCH"),
    ("database-unavailable-at-dispatch", "dispatch", "DATABASE_UNAVAILABLE"),
])
def test_stale_context_cannot_dispatch_with_changed_consent(usage_db, monkeypatch, caplog, change, stage, failure):
    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-key", model_name=MODEL)
    settings = YayaSettings(mode="allowlist", guardians=frozenset({1}), model=model, ledger_secret="x" * 32,
                            model_input_profiles=frozenset({(1, 3)}))
    with closing(ledger.connect()) as db:
        assert ledger.input_consent_active(db, 3)
        granted_at = ledger.input_consent(db, 3)["granted_at"]
    context = authorized_context("帽子是什么颜色？", {
        "currentQuotes": ["小熊戴着蓝色帽子。"], "recentAssistantReplies": ["刚才我们在看小熊。"],
    })

    def regrant():
        ledger.revoke_input_consent(1, 3)
        # Even grants in the same clock tick must have distinct identities.
        ledger.grant_input_consent(1, 3, 4_102_444_800_000,
                                   notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION, now_ms=granted_at)

    if change == "regranted-after-reservation":
        original_reserve = ledger.reserve_or_reason

        def reserve_then_regrant(*args):
            result = original_reserve(*args)
            assert result is None
            regrant()
            return result

        monkeypatch.setattr(ledger, "reserve_or_reason", reserve_then_regrant)
    elif change == "regranted":
        regrant()
    elif change == "revoked":
        ledger.revoke_input_consent(1, 3)
    elif change == "expired":
        with closing(sqlite3.connect(usage_db)) as db, db:
            db.execute("UPDATE yaya_agent_input_consents SET expires_at=1 WHERE profile_id=3")
    else:
        def unavailable(*args):
            raise sqlite3.OperationalError("synthetic error")

        monkeypatch.setattr(ledger, "dispatch_consent_active", unavailable)

    async def connected():
        return False

    async def run():
        async with ModelGateway(model, transport=httpx.MockTransport(
            lambda _: pytest.fail("stale consent reached the provider")
        )) as gateway:
            return await YayaAgent(settings, gateway).turn(
                context, request_id="stale", guardian=1, session=2, disconnected=connected)

    caplog.set_level("INFO", logger="zhiya.yaya_agent")
    outcome = asyncio.run(run())
    reason = "BUDGET_LEDGER_UNAVAILABLE" if failure == "DATABASE_UNAVAILABLE" else "PROFILE_CONSENT_REQUIRED"
    assert (outcome.decision, outcome.reason) == ("FALLBACK", reason)
    checks = [json.loads(message.removeprefix("yaya_consent ")) for message in caplog.messages
              if message.startswith("yaya_consent ")]
    assert checks[-1]["consent_stage"] == stage and checks[-1]["failure"] == failure
    assert not checks[-1]["consent_valid"]
    with closing(sqlite3.connect(usage_db)) as db:
        rows = db.execute("SELECT settled_micros, lease_until FROM yaya_agent_calls").fetchall()
    assert rows == ([(0, 0)] if stage == "dispatch" else [])


@pytest.mark.parametrize("invalid", ["unversioned", "old-notice", "future", "no-generation", "missing-snapshot"])
def test_reservation_and_dispatch_require_current_consent_metadata(usage_db, invalid):
    with closing(ledger.connect()) as db, db:
        generation = ledger.input_consent(db, 3)["consent_generation"]
        if invalid == "unversioned":
            db.execute("UPDATE yaya_agent_input_consents SET granted_at=NULL, notice_version=NULL WHERE profile_id=3")
        elif invalid == "old-notice":
            db.execute("UPDATE yaya_agent_input_consents SET notice_version='yaya-parent-v1' WHERE profile_id=3")
        elif invalid == "future":
            db.execute("UPDATE yaya_agent_input_consents SET granted_at=expires_at-1 WHERE profile_id=3")
        elif invalid == "no-generation":
            db.execute("UPDATE yaya_agent_input_consents SET consent_generation=NULL WHERE profile_id=3")
            generation = None
        else:
            generation = None
        assert ledger.input_consent_active(db, 3) is (invalid == "missing-snapshot")
    assert ledger.reserve_or_reason(YayaSettings(), "bad-consent", 1, 2, 100, 3,
                                    generation) == "PROFILE_CONSENT_REQUIRED"
    assert not ledger.dispatch_consent_active(3, generation)
    with closing(sqlite3.connect(usage_db)) as db:
        assert db.execute("SELECT COUNT(*) FROM yaya_agent_calls").fetchone() == (0,)


@pytest.mark.parametrize(("daily", "concurrency"), [(100, 6), (1000, 1)])
def test_parallel_reservation_is_atomic(usage_db, daily, concurrency):
    settings = YayaSettings(daily_micros=daily, concurrency=concurrency)
    barrier = Barrier(4)

    def book(i):
        barrier.wait(timeout=3)
        return ledger.reserve(settings, f"call-{i}", i, i, 60, profile_id=i + 2)

    with ThreadPoolExecutor(max_workers=4) as executor:
        assert sum(executor.map(book, range(1, 5))) == 1
    with closing(sqlite3.connect(usage_db)) as db:
        assert db.execute("SELECT COUNT(*), SUM(ceiling_micros) FROM yaya_agent_calls").fetchone() == (1, 60)


def test_configured_deadline_keeps_the_session_lease_until_settled(usage_db, monkeypatch):
    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-key", model_name=MODEL, model_timeout_seconds=8)
    settings = YayaSettings(mode="default", model=model, ledger_secret="x" * 32)
    now = [datetime.now(timezone.utc).timestamp()]
    monkeypatch.setattr(ledger, "time", SimpleNamespace(time=lambda: now[0]))
    assert ledger.reserve(settings, "first", 1, 2, 100, profile_id=3)
    now[0] += 7.5
    with closing(ledger.connect()) as db:
        generation = ledger.input_consent(db, 3)["consent_generation"]
    assert ledger.reserve_or_reason(settings, "overlap", 1, 2, 100, 3, generation) == "AGENT_BUSY"
    with closing(sqlite3.connect(usage_db)) as db:
        assert db.execute("SELECT COUNT(*) FROM yaya_agent_calls").fetchone() == (1,)
    ledger.settle("first", None)
    assert ledger.reserve(settings, "manual-retry", 1, 2, 100, profile_id=3)


@pytest.mark.parametrize("cancel_method", ["deadline", "disconnect"])
def test_incomplete_body_keeps_provider_id_and_releases_budget_lease(usage_db, cancel_method):
    timeout = 0.2 if cancel_method == "deadline" else 8
    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-key", model_name=MODEL, model_timeout_seconds=timeout)
    settings = YayaSettings(mode="default", model=model, ledger_secret="x" * 32)
    calls = []
    body_started = False
    closed = False

    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            nonlocal body_started
            body_started = True
            yield b'{"choices":'
            await asyncio.sleep(10)

        async def aclose(self):
            nonlocal closed
            closed = True

    def provider(request):
        calls.append(request)
        assert request.extensions["timeout"]["read"] == timeout
        assert json.loads(request.content)["max_completion_tokens"] == 256
        return httpx.Response(200, headers={"x-request-id": "provider-slow"}, stream=SlowBody())

    async def disconnected():
        return cancel_method == "disconnect" and body_started

    async def run():
        async with ModelGateway(model, transport=httpx.MockTransport(provider)) as gateway:
            context = authorized_context("松鼠做了什么？", {"currentQuotes": ["松鼠把信放进信箱。"]})
            return await YayaAgent(settings, gateway).turn(
                context, request_id="slow", guardian=1, session=2, disconnected=disconnected,
            )

    outcome = asyncio.run(run())
    assert outcome.reason == ("API_TIMEOUT" if cancel_method == "deadline" else "CLIENT_DISCONNECTED")
    assert outcome.upstream.request_id == "provider-slow"
    assert closed and len(calls) == 1
    with closing(sqlite3.connect(usage_db)) as db:
        ceiling, actual, lease = db.execute(
            "SELECT ceiling_micros, settled_micros, lease_until FROM yaya_agent_calls WHERE call_id='slow'"
        ).fetchone()
    assert ceiling > 0 and actual is None and lease == 0


def test_cancellation_waits_for_reservation_then_releases_lease(usage_db, monkeypatch):
    model = Settings(model_api_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                     model_api_key="synthetic-key", model_name=MODEL, model_timeout_seconds=8)
    settings = YayaSettings(mode="default", model=model, ledger_secret="x" * 32)
    original_reserve = ledger.reserve_or_reason
    reserved = Event()
    release = Event()

    def reserve(*args):
        result = original_reserve(*args)
        reserved.set()
        assert release.wait(3)
        return result

    async def connected():
        return False

    monkeypatch.setattr(ledger, "reserve_or_reason", reserve)

    async def run():
        async with ModelGateway(model, transport=httpx.MockTransport(
            lambda _: pytest.fail("Cancelled reservation reached the provider")
        )) as gateway:
            context = authorized_context("松鼠做了什么？", {"currentQuotes": ["松鼠把信放进信箱。"]})
            task = asyncio.create_task(YayaAgent(settings, gateway).turn(
                context, request_id="cancel-reserve", guardian=1, session=2, disconnected=connected,
            ))
            try:
                assert await asyncio.to_thread(reserved.wait, 3)
                task.cancel()
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(run())
    with closing(sqlite3.connect(usage_db)) as db:
        assert db.execute("SELECT lease_until, settled_micros FROM yaya_agent_calls WHERE call_id='cancel-reserve'").fetchone() == (0, 0)


def test_settlement_changes_available_budget_but_keeps_call_counts(usage_db):
    settings = YayaSettings(daily_micros=100, guardian_calls=2, session_calls=1)
    assert ledger.reserve(settings, "first", 1, 1, 80, profile_id=3)
    assert not ledger.reserve(settings, "before", 2, 2, 70, profile_id=4)
    ledger.settle("first", 20)
    ledger.settle("first", 90)
    assert not ledger.reserve(settings, "same-session", 1, 1, 70, profile_id=3)
    assert ledger.reserve(settings, "after", 1, 2, 70, profile_id=3)
    ledger.settle("after", None)
    assert not ledger.reserve(settings, "over-guardian-calls", 1, 3, 1, profile_id=3)
    with closing(sqlite3.connect(usage_db)) as db:
        assert db.execute("SELECT settled_micros FROM yaya_agent_calls WHERE call_id='first'").fetchone() == (20,)


def test_utc_budget_resets_and_late_usage_stays_on_original_day(usage_db, monkeypatch):
    settings = YayaSettings(daily_micros=100, guardian_calls=1, session_calls=1)
    now = [datetime(2026, 11, 27, 23, 59, 58, tzinfo=timezone.utc).timestamp()]
    monkeypatch.setattr(ledger, "time", SimpleNamespace(time=lambda: now[0]))
    assert ledger.reserve(settings, "previous", 1, 1, 100, profile_id=3)
    assert not ledger.reserve(settings, "same-day", 2, 2, 1, profile_id=4)
    now[0] += 3
    assert ledger.reserve(settings, "new", 2, 2, 90, profile_id=4)
    ledger.settle("previous", 50)
    assert ledger.reserve(settings, "remaining", 1, 1, 10, profile_id=3)
    with closing(sqlite3.connect(usage_db)) as db:
        assert db.execute("SELECT day, settled_micros FROM yaya_agent_calls WHERE call_id='previous'").fetchone() == (
            "2026-11-27", 50,
        )


def test_budget_warning_reaches_log_receiver_once_per_utc_day(usage_db, monkeypatch, caplog):
    settings = YayaSettings(daily_micros=100)
    now = [datetime(2026, 11, 27, 10, tzinfo=timezone.utc).timestamp()]
    monkeypatch.setattr(ledger, "time", SimpleNamespace(time=lambda: now[0]))
    assert ledger.reserve(settings, "below", 1, 1, 79, profile_id=3)
    ledger.settle("below", 79)
    assert not caplog.records
    assert ledger.reserve(settings, "threshold", 1, 1, 1, profile_id=3)
    ledger.settle("threshold", None)
    assert ledger.reserve(settings, "cap", 1, 1, 20, profile_id=3)
    assert not ledger.reserve(settings, "blocked", 2, 2, 1, profile_id=4)
    now[0] += 86400
    assert ledger.reserve(settings, "new-day", 2, 2, 80, profile_id=4)
    assert [record.message for record in caplog.records] == [
        "yaya outcome=BUDGET_NEAR_LIMIT day=2026-11-27 committed_micros=80 daily_micros=100",
        "yaya outcome=BUDGET_NEAR_LIMIT day=2026-11-28 committed_micros=80 daily_micros=100",
    ]


def test_old_ledger_migration_preserves_unsettled_reservations(tmp_path, monkeypatch, seed_yaya_consents):
    path = tmp_path / "old.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE yaya_agent_calls (
            call_id TEXT PRIMARY KEY, day TEXT, guardian_tag TEXT, session_tag TEXT, ceiling_micros INTEGER,
            lease_until INTEGER)""")
        db.execute("INSERT INTO yaya_agent_calls VALUES ('old','2026-11-27','g','s',75,0)")
    ledger.install()
    seed_yaya_consents(path, (2, 4))
    ledger.install()
    now = [datetime(2026, 11, 27, tzinfo=timezone.utc).timestamp()]
    monkeypatch.setattr(ledger, "time", SimpleNamespace(time=lambda: now[0]))
    assert not ledger.reserve(YayaSettings(daily_micros=100), "new", 2, 2, 1, profile_id=4)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT ceiling_micros, settled_micros, priced FROM yaya_agent_calls").fetchone() == (75, None, 0)
    now[0] += 86400
    assert ledger.reserve(YayaSettings(daily_micros=100), "next-day", 2, 2, 100, profile_id=4)


def test_group_admission_serializes_two_business_databases(usage_db, tmp_path, monkeypatch):
    peer = tmp_path / "peer.sqlite3"
    with closing(sqlite3.connect(usage_db)) as src, closing(sqlite3.connect(peer)) as dst:
        src.backup(dst)
    manifest = tmp_path / "group.json"
    manifest.write_text(json.dumps({"daily_micros": 100, "ledgers": [str(usage_db), str(peer)]}))
    monkeypatch.setenv("YAYA_BUDGET_GROUP_FILE", str(manifest))
    barrier = Barrier(2)
    settings = YayaSettings(daily_micros=1000)

    def contender(path):
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=3)) as db, db:
            generation = ledger.input_consent(db, 3)["consent_generation"]
            barrier.wait(timeout=5)
            db.execute("BEGIN IMMEDIATE")
            reason, _ = ledger.reserve_in_transaction(db, settings, path.stem, 1, 1, 100, 3, generation)
            return reason

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(contender, [usage_db, peer]))
    assert results.count(None) == results.count("BUDGET_LIMIT") == 1
    winner, other = (usage_db, peer) if results[0] is None else (peer, usage_db)
    monkeypatch.setenv("ZHIYA_DB_PATH", str(winner))
    ledger.settle(winner.stem, None)
    monkeypatch.setenv("ZHIYA_DB_PATH", str(other))
    assert not ledger.reserve(settings, "blocked", 2, 2, 1, 4)
    with closing(sqlite3.connect(other)) as db:
        assert db.execute("SELECT count(*) FROM yaya_agent_calls").fetchone()[0] == 0


def test_group_counts_historical_worker_and_known_release(usage_db, tmp_path, monkeypatch):
    peer = tmp_path / "historical.sqlite3"
    with closing(sqlite3.connect(usage_db)) as src, closing(sqlite3.connect(peer)) as dst, dst:
        src.backup(dst)
        dst.execute("CREATE TABLE yaya_memory_events(action TEXT, reserved_micros INTEGER, created_at INTEGER)")
        dst.execute("INSERT INTO yaya_memory_events VALUES ('MODEL_DISPATCH',40,unixepoch()*1000)")
    manifest = tmp_path / "group.json"
    manifest.write_text(json.dumps({"daily_micros": 100, "ledgers": [str(usage_db), str(peer)]}))
    monkeypatch.setenv("YAYA_BUDGET_GROUP_FILE", str(manifest))
    settings = YayaSettings(daily_micros=100)
    assert not ledger.reserve(settings, "too-much", 1, 1, 61, 3)
    assert ledger.reserve(settings, "exact", 1, 1, 60, 3)
    ledger.settle("exact", 0)
    assert ledger.reserve(settings, "reuse", 2, 2, 60, 4)
    peer.rename(tmp_path / "moved.sqlite3")
    with pytest.raises(sqlite3.OperationalError):
        ledger.reserve(settings, "missing", 1, 3, 1, 3)
    assert not peer.exists()
