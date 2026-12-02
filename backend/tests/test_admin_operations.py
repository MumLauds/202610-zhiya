from contextlib import closing
import json
import sqlite3
import asyncio
import time
import threading
from pathlib import Path
import httpx

from app.config import Settings
from app.db import operational_events as operations
from app.model_gateway import ModelGateway

from test_admin_content import ADMIN, auth, editorial


def test_illustration_probe_requires_consent_and_persists_a_single_reservation(editorial, monkeypatch):
    from app.services import illustration_probe

    admin, parent, path, _ = editorial
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-probe-key")
    monkeypatch.setenv("IMAGE_API_URL", "https://workspace.cn-beijing.maas.aliyuncs.com/image")
    probe = ADMIN + "/illustration-probe"
    health = "/api/v1/health?includeIllustration=true"
    calls = []
    async def synthetic_probe(settings):
        calls.append(settings.model)
        return "AVAILABLE" if len(calls) == 1 else "UNAVAILABLE"
    monkeypatch.setattr(illustration_probe, "run_probe", synthetic_probe)
    assert admin.get(health).json()["data"]["illustration"]["status"] == "CONFIGURED"
    assert parent.post(probe, headers=auth(parent), json={"confirmCharge": True}).status_code == 403
    assert admin.post(probe, json={"confirmCharge": True}).status_code == 403
    assert admin.post(probe, headers=auth(admin), json={"confirmCharge": False}).status_code == 422
    assert calls == []
    assert admin.post(probe, headers=auth(admin), json={"confirmCharge": True}).json()["data"]["status"] == "AVAILABLE"
    assert admin.get(health).json()["data"]["illustration"]["status"] == "AVAILABLE"
    monkeypatch.setenv("DASHSCOPE_API_KEY", "rotated-synthetic-key")
    assert admin.get(health).json()["data"]["illustration"]["status"] == "CONFIGURED"
    assert admin.post(probe, headers=auth(admin), json={"confirmCharge": True}).status_code == 429
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE illustration_probe SET started_at=0")
    assert admin.post(probe, headers=auth(admin), json={"confirmCharge": True}).json()["data"]["status"] == "UNAVAILABLE"
    assert admin.get(health).json()["data"]["illustration"]["status"] == "UNAVAILABLE"
    assert len(calls) == 2


def test_diagnostics_wait_for_a_short_worker_checkpoint(editorial):
    _, _, path, _ = editorial
    request_id = "c" * 32
    event = (int(time.time() * 1000), "TEXT_MODEL", "OK", None, 5, 8, 2, None, None, "qwen-test")
    with closing(sqlite3.connect(path, check_same_thread=False)) as db:
        db.execute("BEGIN IMMEDIATE")
        release = threading.Timer(0.3, db.commit)
        release.start()
        try:
            operations.persist(request_id, [event])
        finally:
            release.join()
        assert db.execute("SELECT COUNT(*) FROM operational_events WHERE request_id=?", (request_id,)).fetchone() == (1,)


def test_periodic_maintenance_installs_history_after_a_busy_startup(tmp_path, monkeypatch):
    path = tmp_path / "existing-family.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    schema = Path(__file__).resolve().parents[2] / "database" / "schema.sql"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(schema.read_text(encoding="utf-8"))
        db.execute("BEGIN IMMEDIATE")
        operations.maintain()
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='operational_events'").fetchone()
        db.commit()
        operations.maintain()
        operations.maintain()
        installed = db.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'idx_operations_%'").fetchall()
        assert set(installed) == {("idx_operations_request",), ("idx_operations_time",)}


def test_enqueued_workshop_worker_records_provider_events_under_original_request(editorial, monkeypatch):
    from app.adapters.model import ModelAdapter
    from app.main import app
    from test_admin_content import auth
    from test_image_generation import mock_provider

    admin, parent, _, _ = editorial
    monkeypatch.delenv("ZHIYA_MEDIA_ROOT")
    monkeypatch.setenv("IMAGE_API_URL", "https://images.example.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-image-key")
    attempts = []
    story = {"title": "海边的花", "pages": ["海鸟飞过。", "沙滩开花。", "雨点落下。", "天色暗了。"],
             "imageScenes": ["夕阳下的白鸟", "沙滩上的粉花", "叶子上的水珠", "夜空下的弯月"],
             "imageCharacters": {}, "imageCast": [[], [], [], []]}

    def text_provider(request):
        attempts.append("text")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": json.dumps(story, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 37, "completion_tokens": 11}})

    def image_provider(request):
        attempts.append("image")
        return httpx.Response(503)

    async def run():
        settings = Settings(model_api_key="synthetic-text-key", model_name="qwen-test")
        async with ModelGateway(settings, transport=httpx.MockTransport(text_provider)) as gateway:
            monkeypatch.setattr(app.state, "model_adapter", ModelAdapter(gateway))
            monkeypatch.setattr(app.state, "model_settings", settings)
            mock_provider(monkeypatch, image_provider)
            payload = {"creationMode": "FREE", "ageBand": "AGE_4_5", "creativeBrief": "想画海边的小花",
                       "branching": False, "generateIllustrations": True, "clientRequestId": "trace-job"}
            submit = parent.post("/api/v1/story-generation-jobs", headers=auth(parent), json=payload)
            assert submit.status_code == 202, submit.text
            job_id = submit.json()["data"]["jobId"]
            request_id = submit.headers["X-Request-ID"]
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                receipt = parent.get(f"/api/v1/story-generation-jobs/{job_id}").json()["data"]
                if receipt["status"] != "RUNNING":
                    break
                await asyncio.sleep(0.1)
            assert receipt["status"] == "SUCCEEDED"
            assert receipt["result"]["illustration"] == {"mode": "AI", "status": "INCOMPLETE",
                                                         "reason": "IMAGE_PROVIDER_ERROR", "missingPageNumbers": [1, 2, 3, 4]}
            assert (receipt["usage"]["textAttempts"], receipt["usage"]["imageAttempts"]) == (1, 4)
            replay = parent.post("/api/v1/story-generation-jobs", headers=auth(parent), json=payload)
            assert replay.json()["data"]["jobId"] == job_id and attempts == ["text", "image", "image", "image", "image"]
            return request_id, replay.headers["X-Request-ID"], receipt

    original, replay_id, receipt = asyncio.run(run())

    def trace(request_id):
        return admin.get(ADMIN + "/diagnostics", params={"requestId": request_id}).json()["data"]["items"]

    rows = trace(original)
    assert {(row["service"], row["outcome"]) for row in rows} == {
        ("HTTP", "OK"), ("TEXT_MODEL", "OK"), ("IMAGE_PAGE", "FAILED"), ("IMAGE_BATCH", "FAILED")}, rows
    text_event, = [row for row in rows if row["service"] == "TEXT_MODEL"]
    assert (text_event["promptTokens"], text_event["completionTokens"]) == (37, 11)
    assert all(row["requestId"] == original for row in rows)
    assert "想画海边的小花" not in json.dumps(rows, ensure_ascii=False)
    assert [row["service"] for row in trace(replay_id)] == ["HTTP"]
    assert parent.get(ADMIN + "/diagnostics", params={"requestId": original}).status_code == 403
    for params in ({"requestId": original}, {"jobId": receipt["jobId"]},
                   {"storybookId": receipt["result"]["storybookId"]},
                   {"storyVersionId": receipt["result"]["storyVersionId"]}):
        response = admin.get(ADMIN + "/workshop-diagnostics", params=params)
        assert response.status_code == 200, response.text
        job, = response.json()["data"]["items"]
        assert job["jobId"] == receipt["jobId"] and job["fallbackPages"] == 0 and job["failedPages"] == 4
        assert job["text"]["prompt_tokens"] == 37 and job["actualCost"] is None
        assert all(row["diagnostic"]["httpStatus"] == 503 for row in job["pages"])
        assert "想画海边的小花" not in response.text
        audit = admin.get(ADMIN + "/audit-events", params={"requestId": response.headers["X-Request-ID"]})
        assert [entry["action"] for entry in audit.json()["data"]["items"]] == ["READ_WORKSHOP_DIAGNOSTICS"]
    metrics = admin.get(ADMIN + "/operations/metrics").json()["data"]
    by_service = {item["service"]: item for item in metrics["items"]}
    assert by_service["TEXT_MODEL"]["succeeded"] == by_service["TEXT_MODEL"]["metered"] == 1
    assert by_service["IMAGE_PAGE"]["failed"] == by_service["IMAGE_BATCH"]["failed"] == 4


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
