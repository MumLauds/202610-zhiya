"""Integration tests use an isolated database and synthetic family accounts."""
import asyncio
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import time
import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.v1.auth import password_hash
from app.main import app
from test_continuations import cont_env


async def idle_worker(app):
    await asyncio.Event().wait()


@pytest.fixture
def manual_worker(monkeypatch):
    from app.services import workshop_jobs as jobs

    monkeypatch.setattr(jobs, "worker", idle_worker)


def test_existing_database_upgrades_on_start_and_accepts_jobs(tmp_path, monkeypatch):
    from app.api.v1 import story_generations as stories
    from app.services import workshop_jobs as jobs

    path = tmp_path / "existing.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    credentials = {"account": "existing-guardian", "password": "existing-pass-12"}
    digest = password_hash(credentials["password"])
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript((Path(__file__).resolve().parents[2] / "database" / "schema.sql").read_text("utf-8"))
        schema = db.execute("SELECT name,sql FROM sqlite_schema WHERE tbl_name='workshop_generation_jobs' ORDER BY name").fetchall()
        db.execute("DROP TABLE workshop_generation_jobs")
        db.execute("INSERT INTO accounts VALUES(31,?,?,'GUARDIAN',1)", (credentials["account"], digest))
        db.execute("INSERT INTO storybooks VALUES(71,31,'ORIGINAL',1)")
    # Hold the first process before its first claim. The next lifespan uses the real worker.
    with monkeypatch.context() as first_process:
        first_process.setattr(jobs, "worker", idle_worker)
        with TestClient(app, base_url="https://testserver") as client:
            assert client.get("/api/v1/health").status_code == 200
            assert client.post("/api/v1/auth/sessions", json=credentials).status_code == 201
            job = submit(client, "after-migration")
            assert submit(client, "after-migration") == job

    calls = []

    async def synthetic_text(*args, **kwargs):
        calls.append(1)
        return stories.GeneratedText(title="海边的风筝", pages=["小兔出门。", "风筝起飞。", "海风变小。", "小兔回家。"])

    monkeypatch.setattr(stories, "generate_text", synthetic_text)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/v1/health").status_code == 200
        assert client.post("/api/v1/auth/sessions", json=credentials).status_code == 201
        deadline = time.monotonic() + 15
        while True:
            receipt = client.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
            if receipt["status"] != "RUNNING" or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        assert receipt["status"] == "SUCCEEDED", receipt
        assert calls == [1]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT id,password_hash FROM accounts").fetchall() == [(31, digest)]
        assert db.execute("SELECT owner_guardian_id FROM storybooks WHERE id=71").fetchone() == (31,)
        assert db.execute("SELECT name,sql FROM sqlite_schema WHERE tbl_name='workshop_generation_jobs' ORDER BY name").fetchall() == schema
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT id FROM workshop_generation_jobs").fetchall() == [(job,)]


def test_failed_queue_upgrade_rolls_back_and_health_can_retry(tmp_path, monkeypatch):
    path = tmp_path / "upgrade-retry.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript((Path(__file__).resolve().parents[2] / "database" / "schema.sql").read_text("utf-8"))
        db.execute("DROP TABLE workshop_generation_jobs")
        db.execute("CREATE TABLE idx_workshop_jobs_ready(unrelated TEXT)")
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/v1/health").status_code == 503
        with closing(sqlite3.connect(path)) as db, db:
            assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='workshop_generation_jobs'").fetchone()
            db.execute("DROP TABLE idx_workshop_jobs_ready")
        assert client.get("/api/v1/health").status_code == 200
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT type FROM sqlite_schema WHERE name='idx_workshop_jobs_ready'").fetchone() == ("index",)


def test_job_resumes_at_saved_text_and_replays_one_draft(manual_worker, cont_env, monkeypatch):
    from app.api.v1 import story_generations as stories
    from app.services import workshop_jobs as jobs

    first, second, path, _ = cont_env
    spec = {"ageBand": "AGE_4_5", "topic": "友谊", "characters": ["小兔"], "scene": "森林",
            "branching": False, "clientRequestId": "job-recovery"}
    text_calls = []

    async def text(*args, **kwargs):
        text_calls.append(1)
        args[0].state.workshop_usage = {"prompt_tokens": 123, "completion_tokens": 58}
        return stories.GeneratedText(title="风筝", pages=["小兔出门。", "风筝起飞。", "风儿变小。", "小兔回家。"])

    monkeypatch.setattr(stories, "generate_text", text)
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    response = first.post("/api/v1/story-generation-jobs", headers=headers, json=spec)
    assert response.status_code == 202, response.text
    job = response.json()["data"]["jobId"]
    assert first.post("/api/v1/story-generation-jobs", headers=headers, json=spec).json()["data"]["jobId"] == job
    assert first.post("/api/v1/story-generation-jobs", headers=headers,
                      json={**spec, "topic": "海边"}).status_code == 409
    assert second.get(f"/api/v1/story-generation-jobs/{job}").status_code == 404
    assert first.get("/api/v1/story-generation-jobs").json()["data"]["items"][0]["jobId"] == job
    asyncio.run(jobs.run_one(app))
    assert first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]["phase"] == "FINALIZE"
    original_save = stories.save_draft

    def locked_media(*args, **kwargs):
        raise stories.MediaDependencyError("temporarily locked test image")

    monkeypatch.setattr(stories, "save_draft", locked_media)
    asyncio.run(jobs.run_one(app))
    assert first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]["status"] == "RUNNING"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE workshop_generation_jobs SET lease_until=0 WHERE id=?", (job,))
    monkeypatch.setattr(stories, "save_draft", original_save)
    asyncio.run(jobs.run_one(app))
    replay = first.post("/api/v1/story-generations", headers=headers, json=spec)
    assert replay.status_code == 200, replay.text
    final = first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    assert final["status"] == "SUCCEEDED"
    assert final["usage"]["promptTokens"] == 123 and final["usage"]["completionTokens"] == 58
    assert final["result"]["storyVersionId"] == replay.json()["data"]["storyVersionId"]
    assert len(text_calls) == 1
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM story_versions WHERE title='风筝'").fetchone() == (1,)
        assert db.execute("SELECT payload_json, draft_json FROM workshop_generation_jobs WHERE id=?", (job,)).fetchone() == (None, None)


def submit(first, key, *, illustrations=False):
    response = first.post("/api/v1/story-generation-jobs", headers={"X-CSRF-Token": first.cookies["zhiya_csrf"]},
                          json={"creationMode": "FREE", "ageBand": "AGE_4_5", "creativeBrief": "风筝在海边飞",
                                "branching": False, "generateIllustrations": illustrations, "clientRequestId": key})
    assert response.status_code == 202, response.text
    return response.json()["data"]["jobId"]


def test_partial_images_and_late_worker_never_repeat_charge(manual_worker, cont_env, monkeypatch):
    from app.api.v1 import story_generations as stories
    from app.services import workshop_jobs as jobs

    first, _, path, _ = cont_env
    monkeypatch.setattr(stories, "image_generation_settings", lambda: object())
    scenes = ["天空的风筝", "沙滩的脚印", "海边的木板", "山边的风车"]
    calls = []

    async def text(*args, **kwargs):
        return stories.GeneratedText(title="海边的风筝", pages=["早上。", "中午。", "下午。", "傍晚。"],
                                     imageScenes=scenes, imageCast=[[], [], [], []])

    async def images(_settings, one_scene, **kwargs):
        calls.extend(one_scene)
        if len(calls) == 2:
            # The old worker has dispatched page two. A new process wins the expired lease.
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE workshop_generation_jobs SET lease_until=0 WHERE id=?", (job,))
            await jobs.run_one(app)
        return stories.pin_generation_illustrations("AGE_4_5", "自然", 1, 0)

    monkeypatch.setattr(stories, "generate_text", text)
    monkeypatch.setattr(stories, "generate_story_illustrations", images)
    job = submit(first, "partial-image", illustrations=True)
    for _ in range(6):
        asyncio.run(jobs.run_one(app))
    receipt = first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    assert calls == scenes
    assert receipt["completedImages"] == 3
    assert receipt["usage"] == {"textAttempts": 1, "imageAttempts": 4, "unconfirmedCalls": 1,
                                "promptTokens": None, "completionTokens": None, "actualCost": None}
    assert receipt["result"]["illustration"] == {"status": "PARTIAL_FALLBACK", "reason": "IMAGE_OUTCOME_UNKNOWN",
                                                 "fallbackPageNumbers": [2]}


def test_dispatched_text_and_revoked_session_do_not_call_provider(manual_worker, cont_env):
    from app.services import workshop_jobs as jobs

    first, _, path, _ = cont_env
    uncertain = submit(first, "unknown-text")
    claim = jobs.claim()
    assert claim[0] == uncertain and jobs.claim() is None
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE workshop_generation_jobs SET dispatched=1,text_attempts=1,lease_until=0 WHERE id=?", (uncertain,))
    asyncio.run(jobs.run_one(app))
    receipt = first.get(f"/api/v1/story-generation-jobs/{uncertain}").json()["data"]
    assert receipt["status"] == "UNKNOWN" and receipt["error"]["code"] == "REQUEST_OUTCOME_UNKNOWN"
    assert receipt["usage"]["unconfirmedCalls"] == 1
    denied = submit(first, "revoked-before-start")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE auth_sessions SET revoked_at=1 WHERE id=(SELECT guardian_session_id FROM workshop_generation_jobs WHERE id=?)", (denied,))
    asyncio.run(jobs.run_one(app))
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT status FROM request_executions WHERE id=?", (denied,)).fetchone() == ("FAILED",)
        assert db.execute("SELECT text_attempts FROM workshop_generation_jobs WHERE id=?", (denied,)).fetchone() == (0,)


def test_cancelled_text_worker_emits_original_trace_without_resending(manual_worker, cont_env, monkeypatch):
    from app.adapters.model import ModelAdapter
    from app.config import Settings
    from app.model_gateway import ModelGateway
    from app.services import workshop_jobs as jobs

    parent, admin, path, _ = cont_env
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE accounts SET role='ADMIN' WHERE account='guardian-two'")
    job = submit(parent, "cancel-running-text")
    with closing(sqlite3.connect(path)) as db:
        request_id, = db.execute("SELECT request_id FROM workshop_generation_jobs WHERE id=?", (job,)).fetchone()
    attempts = []

    async def exercise():
        entered = asyncio.Event()

        async def interrupted(request):
            attempts.append(1)
            entered.set()
            await asyncio.Event().wait()

        settings = Settings(model_api_key="synthetic-key", model_name="qwen-test")
        async with ModelGateway(settings, transport=httpx.MockTransport(interrupted)) as gateway:
            monkeypatch.setattr(app.state, "model_adapter", ModelAdapter(gateway))
            task = asyncio.create_task(jobs.run_one(app))
            await asyncio.wait_for(entered.wait(), 10)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE workshop_generation_jobs SET lease_until=0 WHERE id=?", (job,))
            await jobs.run_one(app)

    asyncio.run(exercise())
    receipt = parent.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    assert attempts == [1] and receipt["status"] == "UNKNOWN"
    assert receipt["usage"]["unconfirmedCalls"] == 1 and receipt["usage"]["actualCost"] is None
    rows = admin.get("/api/v1/admin/diagnostics", params={"requestId": request_id}).json()["data"]["items"]
    model, = [row for row in rows if row["service"] == "TEXT_MODEL"]
    assert model["outcome"] == "CANCELLED" and model["promptTokens"] is None


def test_late_provider_result_does_not_recreate_erased_job_trace(manual_worker, cont_env, monkeypatch):
    from app.adapters.model import ModelAdapter
    from app.config import Settings
    from app.model_gateway import ModelGateway
    from app.services import workshop_jobs as jobs

    parent, admin, path, _ = cont_env
    job = submit(parent, "erased-job")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE accounts SET role='ADMIN' WHERE account='guardian-two'")
        request_id, = db.execute("SELECT request_id FROM workshop_generation_jobs WHERE id=?", (job,)).fetchone()
    attempts = []

    def late_provider(request):
        attempts.append(1)
        # The provider has received the request. Erasure commits while it is still processing.
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM operational_events WHERE request_id=?", (request_id,))
            db.execute("DELETE FROM request_executions WHERE id=?", (job,))
            assert not db.execute("SELECT 1 FROM workshop_generation_jobs WHERE id=?", (job,)).fetchone()
        assert submit(parent, "replacement-job") == job  # SQLite may reuse the numeric ID.
        story = {"title": "风筝", "pages": ["晨光来了。", "柳枝动了。", "风筝飞了。", "夜深了。"]}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": json.dumps(story, ensure_ascii=False)}}]})

    async def finish():
        settings = Settings(model_api_key="synthetic-key", model_name="qwen-test")
        async with ModelGateway(settings, transport=httpx.MockTransport(late_provider)) as gateway:
            monkeypatch.setattr(app.state, "model_adapter", ModelAdapter(gateway))
            await jobs.run_one(app)

    asyncio.run(finish())
    assert attempts == [1]
    assert admin.get("/api/v1/admin/diagnostics", params={"requestId": request_id}).json()["data"]["items"] == []
    replacement = parent.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    assert replacement["status"] == "RUNNING" and replacement["usage"]["textAttempts"] == 0


def test_restart_keeps_each_finished_illustration_and_pinned_media(manual_worker, cont_env, monkeypatch):
    from app.api.v1 import story_generations as stories
    from app.services import workshop_jobs as jobs
    from app.services.story_media import pin_generated_illustrations

    first, _, _, _ = cont_env
    monkeypatch.setattr(stories, "image_generation_settings", lambda: object())
    calls = []
    scenes = ["木桥", "沙滩", "浪花", "山坡"]

    async def text(*args, **kwargs):
        return stories.GeneratedText(title="小兔看海", pages=["小兔出门。", "小兔过桥。", "小兔看海。", "小兔回家。"],
                                     imageScenes=scenes, imageCharacters={"小兔": "白兔"}, imageCast=[["小兔"]] * 4)

    async def images(_settings, one_scene, *, page_casts, **kwargs):
        assert page_casts == [{"小兔": "白兔"}]
        calls.append(one_scene[0])
        buffer = BytesIO()
        Image.new("RGB", (8, 8), (len(calls)*32, 124, 65)).save(buffer, format="PNG")
        return pin_generated_illustrations([buffer.getvalue()])

    monkeypatch.setattr(stories, "generate_text", text)
    monkeypatch.setattr(stories, "generate_story_illustrations", images)
    job = submit(first, "all-pages", illustrations=True)
    asyncio.run(jobs.run_one(app))
    for completed in range(1, 5):
        asyncio.run(jobs.run_one(app))
        progress = first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
        assert progress["completedImages"] == completed and calls == scenes[:completed]
    asyncio.run(jobs.run_one(app))
    result = first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]["result"]
    assert result["illustration"] == {"status": "AI_GENERATED"}
    assert all(page["imageSource"] == "AI_GENERATED" for page in result["pages"])
    assert len({first.get("/api/v1/media/" + page["imageRef"]).content for page in result["pages"]}) == 4


@pytest.mark.parametrize("failures", [(), (3,), (3, 5), (1, 2, 3, 4, 5, 6)])
def test_six_page_draft_keeps_successes_and_only_retries_known_rejection(manual_worker, cont_env, monkeypatch, failures):
    import httpx
    from app.api.v1 import story_generations as stories
    from app.services import image_generation, workshop_jobs as jobs
    from app.schemas.agent import ModelGenerateResult

    first, other, path, _ = cont_env
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-image-key")
    scenes = ["霜落的山丘", "有脚印的路", "高处的风车", "树下的长椅", "桥上的落叶", "山边的夜灯"]
    pages = ["入秋了。", "有人经过。", "风开始吹。", "脚步停了下来。", "大家继续出发。", "夜色静悄悄。"]
    calls = []
    async def text(_):
        return ModelGenerateResult(success=True, text=json.dumps({
            "title": "秋日散步", "pages": pages, "imageScenes": scenes, "imageCast": [[] for _ in pages],
        }, ensure_ascii=False))

    def provider(request):
        if request.method == "POST":
            prompt = json.loads(request.content)["input"]["messages"][0]["content"][0]["text"]
            number = next(i for i, scene in enumerate(scenes, 1) if scene in prompt)
            calls.append(number)
            if number in failures and calls.count(number) == 1:
                if number == 5:
                    raise httpx.ReadTimeout("synthetic timeout", request=request)
                return httpx.Response(429, headers={"x-request-id": "abcdef1234567890"})
            return httpx.Response(200, json={"request_id": "abcdef1234567890", "usage": {"image_count": 1},
                "output": {"choices": [{"message": {"content": [{"image":
                    f"https://dashscope-result.oss-cn-beijing.aliyuncs.com/{number}?signature=private"}]}}]}})
        assert "Authorization" not in request.headers
        buffer = BytesIO()
        number = int(request.url.path.strip("/"))
        Image.new("RGB", (8, 8), (number * 30, 125, 80)).save(buffer, format="PNG")
        return httpx.Response(200, headers={"Content-Type": "image/png"}, content=buffer.getvalue())

    client_factory = httpx.AsyncClient
    monkeypatch.setattr(image_generation.httpx, "AsyncClient",
                        lambda **kwargs: client_factory(transport=httpx.MockTransport(provider), **kwargs))
    monkeypatch.setattr(first.app.state.model_adapter, "generate", text)
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    response = first.post("/api/v1/story-generation-jobs", headers=headers, json={
        "creationMode": "FREE", "ageBand": "AGE_4_5", "creativeBrief": "秋天的小路", "length": "STANDARD",
        "branching": False, "generateIllustrations": True, "clientRequestId": "six-partial",
    })
    assert response.status_code == 202, response.text
    job = response.json()["data"]["jobId"]
    base = f"/api/v1/story-generation-jobs/{job}"
    for _ in range(8):
        assert asyncio.run(jobs.run_one(app))
    receipt = first.get(base).json()["data"]
    result = receipt["result"]
    assert result["status"] == "PENDING_REVIEW"
    assert [page["text"] for page in result["pages"]] == pages
    assert receipt["completedImages"] == 6 - len(failures)
    assert receipt["usage"]["unconfirmedCalls"] == int(5 in failures)
    assert calls == [1, 2, 3, 4, 5, 6]
    for item, page in zip(receipt["pages"], result["pages"], strict=True):
        failed = item["pageNumber"] in failures
        assert item["status"] == ("FALLBACK" if failed else "SUCCEEDED")
        assert page["imageSource"] == ("TEMPLATE" if failed else "AI_GENERATED")
    assert other.get("/api/v1/media/" + result["pages"][0]["imageRef"]).status_code == 404
    assert first.get("/api/v1/admin/workshop-diagnostics").status_code == 403
    with closing(sqlite3.connect(path)) as db, db:
        envelope, diagnostics = db.execute(
            "SELECT text_diagnostics_json,page_results_json FROM workshop_generation_jobs WHERE id=?", (job,),
        ).fetchone()
        assert json.loads(envelope)["story_structure_valid"] is True
        assert "private" not in diagnostics and "synthetic-image-key" not in diagnostics
        assert all(scene not in diagnostics for scene in scenes)
    if not failures:
        return
    if 5 in failures:
        assert first.post(f"{base}/pages/5/retry", headers=headers).status_code == 409
    endpoint = f"{base}/pages/3/retry"
    assert other.post(endpoint, headers={"X-CSRF-Token": other.cookies["zhiya_csrf"]}).status_code == 404
    for _ in range(2):
        assert first.post(endpoint, headers=headers).status_code == 202
    approval = f'/api/v1/story-versions/{result["storyVersionId"]}/approvals'
    review = {"versionNumber": 1, "reviewedAllBranches": True}
    assert first.post(approval, headers=headers, json=review).status_code == 409
    assert asyncio.run(jobs.run_one(app))
    updated = first.get(base).json()["data"]["result"]
    assert calls == [1, 2, 3, 4, 5, 6, 3]
    assert updated["storyVersionId"] == result["storyVersionId"]
    assert updated["pages"][2]["imageSource"] == "AI_GENERATED"
    assert first.post(endpoint, headers=headers).status_code == 409
    assert first.post(approval, headers=headers, json=review).status_code == 409
    assert first.post(approval, headers=headers, json={**review, "illustrationReviewToken":
                                                      updated["illustrationReviewToken"]}).status_code == 200
    assert first.post(endpoint, headers=headers).status_code == 404


@pytest.mark.parametrize(("failure", "expected"), [
    ("timeout", "TEXT_MODEL_TIMEOUT"), ("provider", "TEXT_MODEL_PROVIDER_ERROR"),
    ("length", "TEXT_OUTPUT_TRUNCATED"), ("json", "TEXT_JSON_INVALID"),
])
def test_text_provider_failures_stop_before_illustrations(manual_worker, cont_env, monkeypatch, failure, expected):
    import httpx
    from app.adapters.model import ModelAdapter
    from app.config import Settings
    from app.model_gateway import ModelGateway
    from app.services import workshop_jobs as jobs

    first, _, _, _ = cont_env
    settings = Settings(model_api_key="synthetic-text-key")
    monkeypatch.setenv("IMAGE_API_URL", "https://images.test/generate")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-image-key")
    def provider(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        if failure == "provider":
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "length" if failure == "length" else "stop",
            "message": {"role": "assistant", "content": "{broken"},
        }]})
    job = submit(first, "text-failure", illustrations=True)
    async def run():
        async with ModelGateway(settings, transport=httpx.MockTransport(provider)) as gateway:
            monkeypatch.setattr(first.app.state, "model_adapter", ModelAdapter(gateway))
            monkeypatch.setattr(first.app.state, "model_settings", settings)
            assert await jobs.run_one(app)
    asyncio.run(run())
    receipt = first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    assert receipt["error"]["code"] == expected
    assert "result" not in receipt and receipt["usage"]["imageAttempts"] == 0
