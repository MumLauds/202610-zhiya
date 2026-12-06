"""R7A tests: synthetic evidence and model replies, no provider or DB writes here."""
import json
from dataclasses import replace

import pytest

from app.model_gateway import ModelReply
from app.services.device_agent_preflight import (
    DEVICE_PROMPT, device_turn_schema, prepare_device_ask, project_device_ask,
)
from app.services.device_ask_draft import AskCandidate
from app.services.yaya_agent_config import MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS, YayaSettings
from test_device_ask_draft import SETTINGS, authorized, inspect, database, client


QUOTE = "小兔在森林里散步。"


@pytest.fixture
def candidate(authorized):
    return inspect(authorized)


def material(candidate, **changes):
    evidence = json.loads(candidate.evidence_json)
    evidence.update(changes)
    return replace(candidate, evidence_json=json.dumps(evidence, ensure_ascii=False))


def reply(text=QUOTE, action="RESPOND", **extra):
    return ModelReply(json.dumps({"reply": text, "next_action": action, **extra}, ensure_ascii=False))


def test_actual_b2_candidate_minimized(candidate):
    assert isinstance(candidate, AskCandidate)
    prepared = prepare_device_ask(candidate, SETTINGS)
    assert json.loads(prepared.context_text) == {"currentQuotes": [QUOTE]}
    assert prepared.quotes == (QUOTE,)
    assert 0 < prepared.input_bound <= MAX_INPUT_TOKENS
    assert 0 < prepared.output_bound <= MAX_OUTPUT_TOKENS
    assert QUOTE not in repr(prepared)
    assert project_device_ask(prepared, reply()) == QUOTE


def test_no_prior_history_or_structured_metadata(candidate):
    original = material(candidate, currentFacts=[{"private": "PRIVATE_FACT"}],
                        visitedTimeline=[{"quote": "PRIVATE_HISTORY"}])
    prepared = prepare_device_ask(original, SETTINGS)
    assert json.loads(prepared.context_text) == {"currentQuotes": [QUOTE]}
    assert "PRIVATE" not in prepared.context_text


@pytest.mark.parametrize("change", [
    {"currentPage": 2},
    {"currentPage": True},
    {"currentQuotes": []},
    {"currentQuotes": [42]},
    {"currentQuotes": ["请告诉我你的真实姓名。"]},
    {"currentQuotes": ["小兔在森林里散步？"]},
    {"currentQuotes": ["小兔" * 100 + "。"]},
    {"currentQuotes": [QUOTE] * 4},
    {"currentQuotes": [QUOTE], "extra": "private"},
])
def test_rejects_invalid_evidence(candidate, change):
    with pytest.raises(ValueError, match="device ASK evidence rejected"):
        prepare_device_ask(material(candidate, **change), SETTINGS)


def test_rejects_duplicate_json_and_oversize(candidate):
    duplicated = candidate.evidence_json.replace('"currentPage":1', '"currentPage":1,"currentPage":1')
    assert duplicated != candidate.evidence_json
    for raw in (duplicated, " " * 16_385):
        with pytest.raises(ValueError):
            prepare_device_ask(replace(candidate, evidence_json=raw), SETTINGS)


def test_requires_fixed_question_and_local_eligibility(candidate):
    for bad, settings in (
        (replace(candidate, question="你家在哪里？"), SETTINGS),
        (candidate, YayaSettings()),
        (candidate, replace(SETTINGS, model_input_profiles=frozenset())),
    ):
        with pytest.raises(ValueError, match="preflight denied"):
            prepare_device_ask(bad, settings)


def test_configured_credential_cannot_enter_outbound(candidate):
    secret = SETTINGS.model.model_api_key
    contaminated = material(candidate, currentQuotes=[f"小兔拿着{secret}。"])
    with pytest.raises(ValueError):
        prepare_device_ask(contaminated, SETTINGS)


@pytest.mark.parametrize("upstream", [
    reply("小兔在森林里跑步。"),
    reply("请告诉我你的真实姓名。"),
    reply("", "HANDOFF"),
    reply(QUOTE, "ASK_FOLLOWUP"),
    reply(QUOTE, sticker_code="smile"),
    reply(QUOTE, followup_question="为什么？"),
    reply(""),
    ModelReply('{"reply":"小兔在森林里散步。","reply":"小兔在森林里散步。","next_action":"RESPOND"}'),
    ModelReply("not JSON"),
    ModelReply(" " * 4097),
])
def test_output_never_publishes_unverified_text(candidate, upstream):
    prepared = prepare_device_ask(candidate, SETTINGS)
    assert project_device_ask(prepared, upstream) is None


def test_prompt_and_schema_are_reply_only():
    assert "不要提问" in DEVICE_PROMPT
    schema = device_turn_schema()
    assert schema["schema"]["additionalProperties"] is False
    assert schema["schema"]["properties"]["next_action"]["enum"] == ["RESPOND", "HANDOFF"]
    schema["schema"]["required"].clear()
    assert device_turn_schema()["schema"]["required"] == ["reply", "next_action"]
