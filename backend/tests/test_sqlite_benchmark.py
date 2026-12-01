"""Keep the operator benchmarks runnable with the application schema and installed SQLite."""
import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "qa" / "performance"


def test_small_disk_benchmark_validates_history_media_and_restore():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(TOOLS / "reading_sqlite.py"), "--sessions", "1000",
         "--readers", "1", "--iterations", "2"],
        cwd=ROOT, capture_output=True, check=True,
    )
    report = json.loads(result.stdout)
    assert report["fixture"]["deepPage"] == 2
    assert report["history"]["deep"]["n"] == 2
    assert report["media"]["bytes"] > 0
    assert report["mixed"]["writer"]["lockThroughCommit"]["n"] == 2
    assert report["databaseRestore"]["restoredSessions"] == 1000


def test_inventory_explains_static_sql_and_locates_composed_queries(tmp_path):
    target = tmp_path / "inventory.csv"
    subprocess.run([sys.executable, str(TOOLS / "sql_inventory.py"), "--out", str(target)],
                   cwd=ROOT, check=True)
    with target.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert any(r["classification"] == "prepared" and r["operation"] == "SELECT"
               and r["plan_or_reason"] for r in rows)
    assert any(r["classification"] == "composed" and r["composed_expression"] for r in rows)
