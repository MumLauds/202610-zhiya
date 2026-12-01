"""Exercise the synthetic evaluation at the same HTTP boundary as a reading client."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from infra.staging.dialogue_cases import QUALITY, review_id, score_reviews, summarize

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "infra/staging/natural_conversation_probe.py"


def test_synthetic_dialogue_evaluation(tmp_path):
    report = tmp_path / "dialogue.jsonl"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "backend"), *sys.path])}
    subprocess.run([sys.executable, str(PROBE), "--offline-suite", "--evidence", str(report)],
                   env=env, cwd=ROOT, check=True, timeout=240)
    rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == len({row["case"] for row in rows}) >= 100
    assert {(r["route"], r["age_band"]) for r in rows} == {
        (route, age) for route in ("ANSWER", "ASK", "INITIAL")
        for age in ("AGE_3_4", "AGE_4_5", "AGE_5_6")}
    assert all(r["checks"] and all(r["checks"].values()) for r in rows)
    assert all(r["mode"] == "offline" and r["usage"] is None for r in rows)
    by_id = {r["case"]: r for r in rows}
    assert by_id["NC02"]["checks"]["history_visible"]
    assert by_id["NC09"]["checks"]["history_visible"]


def test_scores_keep_missing_usage_and_disagreements_visible():
    row = dict(case="one", mode="live", route="ASK", age_band="AGE_5_6", model_called=True,
               usage=None, checks={"replay": True}, backend_ms=20, provider_ms=8, displayed="一片树叶。",
               followup=None, scenario_sha256="fixture", prompt_hash="prompt")
    second = {**row, "case": "two", "displayed": "一朵小花。", "usage": {"prompt_tokens": 80, "completion_tokens": 12}}
    rows = [row, second]
    metrics = summarize(rows)
    assert metrics["live_calls_missing_usage"] == 1
    assert metrics["observed_tokens"] == {"prompt_tokens": 80, "completion_tokens": 12}
    scores = dict.fromkeys(QUALITY, 2)
    a = {"review_id": review_id(row), "reviewer": "A", "scores": scores}
    b = {"review_id": review_id(row), "reviewer": "B", "scores": {**scores, "fact_accuracy": 0}}
    assert score_reviews(rows, [a])["mean"]["fact_accuracy"] is None
    result = score_reviews(rows, [a, b])
    assert result["paired"] == result["pending"] == result["disagreements"]["fact_accuracy"] == 1
    assert result["mean"]["fact_accuracy"] == 1
    assert result["hard_fail_cases"] == ["one"]
    with pytest.raises(ValueError):
        score_reviews(rows, [a, a])
