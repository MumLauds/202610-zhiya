from contextlib import closing
import json
import sqlite3
import asyncio
import time
import httpx

from app.config import Settings
from app.db import operational_events as operations
from app.model_gateway import ModelGateway

from test_admin_content import ADMIN, editorial


def test_traces_are_admin_only_and_contain_no_query_or_raw_identity(editorial):
    admin, parent, path, _ = editorial
    denied = parent.get(ADMIN + "/diagnostics", params={"requestId": "secret-family-name"})
    assert denied.status_code == 403
    rid = denied.headers["X-Request-ID"]
    result = admin.get(ADMIN + "/diagnostics", params={"requestId": rid})
    assert result.status_code == 200
    body = result.json()["data"]
    assert any(row["service"] == "HTTP" and row["outcome"] == "DENIED" for row in body["items"])
    assert "secret-family-name" not in result.text
    assert result.headers["Cache-Control"] == "no-store"
    with closing(sqlite3.connect(path)) as db:
        assert not any("secret-family-name" in str(row) for row in db.execute("SELECT * FROM operational_events"))
    assert parent.get(ADMIN + "/operations/metrics").status_code == 403


def test_receipts_only_expose_verified_metadata(editorial, tmp_path, monkeypatch):
    admin, _, _, _ = editorial
    assert admin.get(ADMIN + "/system/receipts").json()["data"]["backups"]["status"] == "NOT_CONNECTED"
    folder = tmp_path / "receipts"
    folder.mkdir()
    monkeypatch.setenv("ZHIYA_ADMIN_BACKUP_RECEIPTS_DIR", str(folder))
    good = {"format":"zhiya-backup-receipt-v1","snapshotId":"snapshot-001","capturedAt":"2026-11-30T02:00:00Z",
            "verifiedAt":"2026-11-30T02:02:00Z","status":"VERIFIED","sqliteIntegrity":"OK",
            "foreignKeyViolations":0,"mediaFiles":8,"comment":"private-secret","path":str(folder)}
    (folder / "ok.json").write_text(json.dumps(good))
    (folder / "bad.json").write_text(json.dumps(dict(good,sqliteIntegrity="FAILED")))
    body = admin.get(ADMIN + "/system/receipts").json()["data"]["backups"]
    assert body["status"] == "AVAILABLE" and body["invalid"] == 1
    assert len(body["items"]) == 1 and body["items"][0]["mediaFiles"] == 8
    assert "private-secret" not in str(body) and str(folder) not in str(body)

    releases = tmp_path / "releases"
    revision = "a" * 40
    release_folder = releases / revision
    release_folder.mkdir(parents=True)
    receipt = {"revision": revision, "previous": "b" * 40, "run": "100-1",
               "backend": "sha256:" + "1" * 64, "web": "sha256:" + "2" * 64}
    (release_folder / "current.json").write_text(json.dumps(receipt))
    (releases / "broken.json").write_text(json.dumps(dict(receipt, web="unknown")))
    monkeypatch.setenv("ZHIYA_ADMIN_DEPLOYMENT_RECEIPTS_DIR", str(releases))
    history = admin.get(ADMIN + "/system/receipts").json()["data"]["deployments"]
    assert history["status"] == "AVAILABLE" and history["invalid"] == 1
    assert len(history["items"]) == 1 and history["items"][0]["revision"] == revision
    assert history["items"][0]["run"] == "100-1" and "sha256:" not in str(history)


def test_model_metering_missing_usage_and_retention(editorial):
    admin, _, path, _ = editorial
    rid = "a" * 32
    def response(request):
        payload = {"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"private-output"}}]}
        if "metered" in request.content.decode():
            payload["usage"] = {"prompt_tokens":6,"completion_tokens":3}
        return httpx.Response(200,json=payload)

    async def exercise():
        settings = Settings(model_api_key="private-test-key",model_name="qwen-test")
        async with ModelGateway(settings,transport=httpx.MockTransport(response)) as gateway:
            for label in ("metered","usage-missing"):
                await gateway.generate_detailed(input_text=label,system_prompt="private-system")

    events = []
    token = operations.capture.set(events)
    try:
        asyncio.run(exercise())
    finally:
        operations.capture.reset(token)
    operations.persist(rid,events)
    observed = admin.get(ADMIN + "/diagnostics",params={"requestId":rid}).json()["data"]["items"]
    assert len(observed) == 2 and all(row["service"]=="TEXT_MODEL" and row["outcome"]=="OK" for row in observed)
    assert "private" not in json.dumps(observed)
    metrics = admin.get(ADMIN + "/operations/metrics").json()["data"]["items"]
    model, = [row for row in metrics if row["service"] == "TEXT_MODEL"]
    assert (model["attempts"],model["succeeded"],model["metered"],model["promptTokens"],model["completionTokens"]) == (2,2,1,6,3)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE operational_events SET occurred_at=? WHERE request_id=?",(int(time.time()*1000)-31*86400000,rid))
    assert admin.get(ADMIN + "/diagnostics",params={"requestId":rid}).json()["data"]["items"] == []
    operations.maintain()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM operational_events WHERE request_id=?",(rid,)).fetchone()[0] == 0
