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
        db.execute("DROP TABLE illustration_probe")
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
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("INSERT INTO illustration_probe VALUES(1,'fixture',1,'AVAILABLE')")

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
        assert db.execute("SELECT * FROM illustration_probe").fetchall() == [(1, "fixture", 1, "AVAILABLE")]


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
    listing = first.get("/api/v1/story-generation-jobs").json()["data"]
    assert listing["total"] == 1
    item = listing["items"][0]
    assert item["jobId"] == job and item["startedAt"] > 0 and item["completedAt"] is None
    assert second.get("/api/v1/story-generation-jobs").json()["data"]["total"] == 0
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


def submit(first, key, *, illustrations=False, expected_status=202):
    response = first.post("/api/v1/story-generation-jobs", headers={"X-CSRF-Token": first.cookies["zhiya_csrf"]},
                          json={"creationMode": "FREE", "ageBand": "AGE_4_5", "creativeBrief": "风筝在海边飞",
                                "branching": False, "generateIllustrations": illustrations, "clientRequestId": key})
    assert response.status_code == expected_status, response.text
    return response.json()["data"]["jobId"]


@pytest.mark.parametrize("valid", [True, False])
def test_missing_selected_role_keeps_pages_and_gets_one_additive_repair(manual_worker, cont_env, monkeypatch, valid):
    from app.api.v1 import story_generations as stories
    from app.schemas.agent import ModelGenerateResult
    from app.services import story_media, workshop_jobs as jobs

    parent, _, path, _ = cont_env
    pages = ["小兔提起篮子。", "小熊听到水声。", "小兔走过木桥。", "小熊找到蓝布。"]
    scenes = ["小兔在门边伸爪", "桥头小熊侧耳", "桥上小兔提灯", "石头边小熊挥爪"]
    book = {"title": "蓝篮子", "pages": pages, "imageCharacters": {"小兔": "白兔", "小熊": "棕熊"},
            "imageCast": [["小兔"], ["小熊"], ["小兔"], ["小熊"]], "imageScenes": scenes}
    calls = []
    async def text(req):
        calls.append(req.user_input)
        if len(calls) == 1:
            return ModelGenerateResult(success=True, text=json.dumps(book))
        assert json.loads(req.context_text)["missingRoles"] == ["小狐狸"]
        data = {"actions": {"小狐狸": "递来装蓝布的篮子" if valid else "在场"}, "newProfiles": {"小狐狸": "狐狸穿红衫"},
                "imageScene": "小熊与小狐狸在桥边蓝篮子的两侧伸手", "imageCast": ["小熊", "小狐狸"]}
        return ModelGenerateResult(success=True, text=json.dumps(data))

    drawings = []
    async def draw(_settings, descriptions, **kwargs):
        drawings.extend(descriptions)
        png = BytesIO()
        Image.new("RGB", (4, 4), "blue").save(png, format="PNG")
        return story_media.pin_generated_illustrations([png.getvalue()])

    monkeypatch.setattr(stories, "image_generation_settings", lambda: object())
    monkeypatch.setattr(parent.app.state.model_adapter, "generate", text)
    monkeypatch.setattr(stories, "generate_story_illustrations", draw)
    body = {"ageBand": "AGE_4_5", "topic": "友谊", "characters": ["小兔", "小熊", "小狐狸"], "scene": "森林",
            "branching": False, "illustrationMode": "AI", "clientRequestId": "missing-role"}
    response = parent.post("/api/v1/story-generation-jobs", json=body, headers={"X-CSRF-Token": parent.cookies["zhiya_csrf"]})
    assert response.status_code == 202
    job = response.json()["data"]["jobId"]
    while asyncio.run(jobs.run_one(app)):
        pass
    receipt = parent.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    with closing(sqlite3.connect(path)) as db:
        trace = json.loads(db.execute("SELECT page_results_json FROM workshop_generation_jobs WHERE id=?", (job,)).fetchone()[0])
    assert len(calls) == 2 and trace[-1]["repairAttempts"] == 1
    assert drawings[:3] == scenes[:3] and len(drawings) == (4 if valid else 3)
    assert [p["text"] for p in receipt["result"]["pages"]] == pages[:3] + [
        pages[-1] + "小狐狸递来装蓝布的篮子。" if valid else pages[-1]]
    assert receipt["result"]["illustration"]["status"] == ("AI_GENERATED" if valid else "INCOMPLETE")
    if not valid:
        assert not receipt["pages"][-1]["retryable"] and not trace[-1]["providerDispatched"]
        assert receipt["pages"][-1]["reason"] == "MISSING_STORY_ROLE"
        assert trace[-1]["repairReason"] == "ILLUSTRATION_METADATA_SCHEMA_INVALID"
        assert parent.post(f"/api/v1/story-generation-jobs/{job}/pages/4/retry",
                           headers={"X-CSRF-Token": parent.cookies["zhiya_csrf"]}).status_code == 409


@pytest.mark.parametrize("complete_actions", [True, False], ids=["both-roles", "one-action-missing"])
def test_branching_continuation_repairs_two_roles_only_at_the_shared_ending(
    manual_worker, cont_env, monkeypatch, tmp_path, complete_actions,
):
    from app.api.v1 import story_generations as stories
    from app.schemas.agent import ModelGenerateResult
    from app.services import story_media, workshop_jobs as jobs

    parent, _, path, profile = cont_env
    headers = {"X-CSRF-Token": parent.cookies["zhiya_csrf"]}
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path))
    prefix_images = []
    with closing(sqlite3.connect(path)) as db, db:
        for page, colour in enumerate(("green", "yellow"), 1):
            file = tmp_path / f"prefix-{page}.png"
            Image.new("RGB", (3, 3), colour).save(file)
            prefix_images.append(file.read_bytes())
            db.execute("UPDATE story_pages SET image_ref=? WHERE version_id=301 AND page_no=?", (file.name, page))
    session = parent.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    for page, event in enumerate(("STARTED", "PAGE_CHANGED"), 1):
        assert parent.post(f"/api/v1/reading-sessions/{session}/events", headers=headers, json={
            "eventType": event, "pageNumber": page, "expectedRevision": page - 1, "clientEventId": f"read-{page}",
        }).status_code == 201
    prefix_sql = "SELECT page_no,body_text,image_ref FROM story_pages WHERE version_id=? AND page_no<=2 ORDER BY page_no"
    for number, original in enumerate(prefix_images, 1):
        assert parent.get(f"/api/v1/media/asset-301-page-{number}").content == original
    with closing(sqlite3.connect(path)) as db:
        prefix = db.execute(prefix_sql, (301,)).fetchall()
        source_version = db.execute("SELECT * FROM story_versions WHERE id=301").fetchone()

    pages = ["小兔在桥头挑了一条小路。", "小兔绕过一片草丛。", "小兔把篮子放在门边。"]
    scenes = ["石桥右侧小兔举起前爪", "树荫下小兔跨过石头", "木门前小兔俯身"]
    ending_scene = "木门前小兔扶着篮子，小狐狸和小熊伸出前爪"
    actions = {"小熊": "扶住木门", "小狐狸": "递来蓝布"}
    calls, drawings = [], []
    async def text(req):
        context = json.loads(req.context_text)
        calls.append(context)
        if len(calls) == 1:
            assert context["previousPages"] == [p[1] for p in prefix]
            data = {"title": "木桥边的篮子", "pages": pages, "choices": ["绕过草丛", "直接回家"],
                    "imageScenes": scenes, "imageCast": [["小兔"]] * 3, "imageCharacters": {"小兔": "白兔"}}
        else:
            assert context["page"] == pages[-1] and set(context["missingRoles"]) == actions.keys()
            data = {"actions": actions if complete_actions else {"小狐狸": actions["小狐狸"]},
                    "newProfiles": {"小熊": "棕熊", "小狐狸": "狐狸穿红衫"},
                    "imageScene": ending_scene, "imageCast": ["小兔", "小熊", "小狐狸"]}
        return ModelGenerateResult(success=True, text=json.dumps(data))

    async def draw(settings, descriptions, **kwargs):
        drawings.extend(descriptions)
        image = BytesIO()
        Image.new("RGB", (3, 3), "blue").save(image, format="PNG")
        return story_media.pin_generated_illustrations([image.getvalue()])

    monkeypatch.setattr(stories, "image_generation_settings", lambda: object())
    monkeypatch.setattr(parent.app.state.model_adapter, "generate", text)
    monkeypatch.setattr(stories, "generate_story_illustrations", draw)
    response = parent.post("/api/v1/story-generation-jobs", headers=headers, json={
        "sourceReadingSessionId": session, "expectedRevision": 2, "topic": "互助", "scene": "森林",
        "characters": ["小兔", "小熊", "小狐狸"], "branching": True, "illustrationMode": "AI", "clientRequestId": "shared-end",
    })
    assert response.status_code == 202, response.text
    job_url = f"/api/v1/story-generation-jobs/{response.json()['data']['jobId']}"
    while asyncio.run(jobs.run_one(app)):
        pass
    receipt = parent.get(job_url).json()["data"]
    book = receipt["result"]
    version = book["storyVersionId"]
    assert version != 301 and len(calls) == 2
    assert [(b["fromPageNumber"], b["nextPageNumber"]) for b in book["branches"]] == [(3, 4), (3, 5)]
    assert [p["defaultNextPageNumber"] for p in book["pages"]] == [2, 3, None, 5, None]
    assert book["continuation"] == {"sourceReadingSessionId": session, "sourceStoryVersionId": 301, "sourceRevision": 2,
                                    "sourcePageNumber": 2, "sourceVisitedPageNumbers": [1, 2], "resumePageNumber": 3}
    assert [p["text"] for p in book["pages"][:-1]] == [p[1] for p in prefix] + pages[:-1]
    assert book["pages"][-1]["text"] == pages[-1] + ("小熊扶住木门。小狐狸递来蓝布。" if complete_actions else "")
    assert drawings == scenes[:-1] + ([ending_scene] if complete_actions else [])
    assert [p["status"] for p in receipt["pages"]] == ["SUCCEEDED", "SUCCEEDED", "SUCCEEDED" if complete_actions else "FAILED"]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT * FROM story_versions WHERE id=301").fetchone() == source_version
        assert db.execute(prefix_sql, (301,)).fetchall() == db.execute(prefix_sql, (version,)).fetchall() == prefix
    for number, original in enumerate(prefix_images, 1):
        assert book["pages"][number - 1]["imageRef"] == f"asset-301-page-{number}"
        for vid in (301, version):
            image = parent.get(f"/api/v1/media/asset-{vid}-page-{number}")
            assert image.status_code == 200 and image.content == original
    if not complete_actions:
        assert receipt["pages"][-1]["reason"] == "MISSING_STORY_ROLE" and not receipt["pages"][-1]["retryable"]
        restored = parent.get(f"/api/v1/story-generations/{version}").json()["data"]
        assert restored["illustrationPages"] == receipt["pages"]
        assert book["illustration"]["reason"] == "MISSING_STORY_ROLE"
        assert parent.post(job_url + "/pages/5/retry", headers=headers).status_code == 409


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
        from app.services.story_media import pin_generated_illustrations
        buffer = BytesIO()
        Image.new("RGB", (8, 8), "green").save(buffer, format="PNG")
        return pin_generated_illustrations([buffer.getvalue()])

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
    assert receipt["result"]["illustration"] == {"mode": "AI", "status": "INCOMPLETE", "reason": "IMAGE_OUTCOME_UNKNOWN",
                                                 "missingPageNumbers": [2]}
    assert receipt["pages"][1]["status"] == "UNKNOWN" and receipt["result"]["pages"][1]["imageRef"] is None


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


@pytest.mark.parametrize("during_repair", [False, True])
def test_cancelled_text_worker_emits_original_trace_without_resending(manual_worker, cont_env, monkeypatch, during_repair):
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
            if during_repair and len(attempts) == 1:
                draft = {"title": "小路", "pages": ["小兔出发。"] * 3}
                return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
                    "role": "assistant", "content": json.dumps(draft)}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 60}})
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
    assert len(attempts) == (2 if during_repair else 1) and receipt["status"] == "UNKNOWN"
    assert receipt["usage"]["unconfirmedCalls"] == 1 and receipt["usage"]["actualCost"] is None
    rows = admin.get("/api/v1/admin/diagnostics", params={"requestId": request_id}).json()["data"]["items"]
    model, = [row for row in rows if row["service"] == "TEXT_MODEL" and row["outcome"] == "CANCELLED"]
    assert model["outcome"] == "CANCELLED" and model["promptTokens"] is None
    if during_repair:
        diagnostic = admin.get("/api/v1/admin/workshop-diagnostics", params={"jobId": job}).json()["data"]["items"][0]["text"]
        assert diagnostic["actual_page_count"] == 3 and diagnostic["structure_issue"] == "PAGE_COUNT_MISMATCH"
        assert diagnostic["terminal_reason"] == "TEXT_OUTCOME_UNKNOWN"
        assert diagnostic["prompt_tokens"] == 50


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


@pytest.mark.parametrize("legacy_checkpoint", [False, True])
def test_restart_keeps_each_finished_illustration_and_pinned_media(manual_worker, cont_env, monkeypatch, legacy_checkpoint):
    from app.api.v1 import story_generations as stories
    from app.services import workshop_jobs as jobs
    from app.services.story_media import pin_generated_illustrations

    first, _, path, _ = cont_env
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
    if legacy_checkpoint:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE workshop_generation_jobs SET page_results_json='[]' WHERE id=?", (job,))
    asyncio.run(jobs.run_one(app))
    receipt = first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    assert len(receipt["pages"]) == 4
    assert all(item["status"] == "SUCCEEDED" and not item.get("reason") for item in receipt["pages"])
    result = receipt["result"]
    assert result["illustration"] == {"mode": "AI", "status": "AI_GENERATED"}
    assert all(page["imageSource"] == "AI_GENERATED" for page in result["pages"])
    assert len({first.get("/api/v1/media/" + page["imageRef"]).content for page in result["pages"]}) == 4


def test_failed_redraw_preserves_a_legacy_drafts_template(manual_worker, cont_env, monkeypatch):
    from app.api.v1 import story_generations as stories
    from app.services import workshop_jobs as jobs

    first, _, path, _ = cont_env
    async def text(*args, **kwargs):
        return stories.GeneratedText(title="风筝", pages=["出门。", "风起。", "抬头。", "回家。"])

    monkeypatch.setattr(stories, "generate_text", text)
    job = submit(first, "historical-fallback")
    while asyncio.run(jobs.run_one(app)):
        pass
    url = f"/api/v1/story-generation-jobs/{job}"
    with closing(sqlite3.connect(path)) as db, db:
        saved = json.loads(db.execute("SELECT response_body FROM request_executions WHERE id=?", (job,)).fetchone()[0])
        draft = saved["data"]
        fallback = {"status": "FALLBACK", "reason": "IMAGE_RATE_LIMITED", "fallbackPageNumbers": [1, 2, 3, 4]}
        draft["illustration"] = fallback
        pages = [{"pageNumber": n, "status": "FALLBACK", "reason": "IMAGE_RATE_LIMITED", "retryable": True}
                 for n in fallback["fallbackPageNumbers"]]
        db.execute("UPDATE request_executions SET response_body=? WHERE id=?", (json.dumps(saved), job))
        db.execute("UPDATE workshop_generation_jobs SET art_mode='AI',page_results_json=?,retry_specs_json=? WHERE id=?",
                   (json.dumps(pages), json.dumps({str(n): {} for n in range(1, 5)}), job))
    monkeypatch.setattr(stories, "image_generation_settings", lambda: None)
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    assert first.post(url + "/pages/1/retry", headers=headers).status_code == 202
    assert asyncio.run(jobs.run_one(app))
    receipt = first.get(url).json()["data"]
    page = receipt["pages"][0]
    assert page["status"] == "FALLBACK" and not page["retryable"]
    assert receipt["result"]["illustration"] == fallback
    assert receipt["result"]["pages"][0]["imageRef"] == draft["pages"][0]["imageRef"]
    assert first.get("/api/v1/media/" + draft["pages"][0]["imageRef"]).status_code == 200


@pytest.mark.parametrize("cause", ["imageScenes", "imageCast", "cast_reference", "provider"])
def test_page_metadata_and_image_errors_leave_only_their_page_empty(manual_worker, cont_env, monkeypatch, cause):
    from app.api.v1 import story_generations as stories
    from app.schemas.agent import ModelGenerateResult
    from app.services import story_media as media, workshop_jobs as jobs

    first, _, _, _ = cont_env
    scenes = ["草地上的露珠", "路旁的石头", "桥下的沙滩", "树梢的落叶"]
    model_data = {"title": "散步", "pages": ["出门了。", "经过山路。", "走到了河边。", "到家了。"],
                  "imageScenes": scenes.copy(), "imageCast": [[], [], [], []]}
    if cause == "imageScenes":
        model_data["imageScenes"][1] = ""
    elif cause == "imageCast":
        model_data["imageCast"][1] = [None]
    elif cause == "cast_reference":
        model_data["imageCast"][1] = ["未登记角色"]
    async def text(_):
        return ModelGenerateResult(success=True, text=json.dumps(model_data))

    buffer = BytesIO()
    Image.new("RGB", (8, 8), "blue").save(buffer, format="PNG")
    calls = []
    async def image(_settings, descriptions, **kwargs):
        calls.extend(descriptions)
        if cause == "provider" and descriptions == [scenes[1]]:
            raise stories.ImageGenerationError("IMAGE_RATE_LIMITED")
        return media.pin_generated_illustrations([buffer.getvalue()])

    monkeypatch.setattr(stories, "pin_generation_illustrations", lambda *args, **kwargs: pytest.fail("AI called templates"))
    monkeypatch.setattr(stories, "image_generation_settings", lambda: object())
    monkeypatch.setattr(first.app.state.model_adapter, "generate", text)
    monkeypatch.setattr(stories, "generate_story_illustrations", image)
    job = submit(first, "one-invalid-page", illustrations=True)
    while asyncio.run(jobs.run_one(app)):
        pass
    assert calls == (scenes if cause == "provider" else [scenes[0], *scenes[2:]])
    data = first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    assert data["result"]["illustration"]["missingPageNumbers"] == [2]
    assert [page.get("imageSource") for page in data["result"]["pages"]] == [
        "AI_GENERATED", None, "AI_GENERATED", "AI_GENERATED"]
    assert data["result"]["pages"][1]["imageRef"] is None


def test_retry_replaces_missing_image_in_both_review_entries(manual_worker, cont_env, monkeypatch, tmp_path):
    from app.api.v1 import story_generations as stories
    from app.services import story_media as media, workshop_jobs as jobs

    first, _, _, profile = cont_env
    monkeypatch.setenv("ZHIYA_MEDIA_ROOT", str(tmp_path))
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    session = first.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD"}).json()["data"]["readingSessionId"]
    assert first.post(f"/api/v1/reading-sessions/{session}/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start"}).status_code == 201
    async def text(_request, _spec, _source, carried, total, _decision, **kwargs):
        size = total - len(carried)
        return stories.GeneratedText(title="散步", pages=["小兔来了。"] * size,
                                     imageScenes=["小路"] * size, imageCast=[[] for _ in range(size)])

    buffer = BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
    attempts = 0
    async def image(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise stories.ImageGenerationError("IMAGE_RATE_LIMITED")
        return media.pin_generated_illustrations([buffer.getvalue()])

    monkeypatch.setattr(stories, "image_generation_settings", lambda: object())
    monkeypatch.setattr(stories, "generate_text", text)
    monkeypatch.setattr(stories, "generate_story_illustrations", image)
    reply = first.post("/api/v1/story-generation-jobs", headers=headers, json={
        "sourceReadingSessionId": session, "expectedRevision": 1, "characters": ["小兔"], "topic": "散步",
        "scene": "花园", "branching": False, "generateIllustrations": True, "clientRequestId": "redraw-missing"})
    base = f'/api/v1/story-generation-jobs/{reply.json()["data"]["jobId"]}'
    while asyncio.run(jobs.run_one(app)):
        pass
    original = first.get(base).json()["data"]["result"]
    assert original["pages"][1]["imageRef"] is None
    assert first.post(base + "/pages/2/retry", headers=headers).status_code == 202
    assert asyncio.run(jobs.run_one(app))
    updated = first.get(base).json()["data"]["result"]
    review = first.get(f'/api/v1/story-generations/{updated["storyVersionId"]}').json()["data"]
    assert updated["illustrationReviewToken"] == review["illustrationReviewToken"]
    assert updated["pages"][1] == review["pages"][1]
    assert updated["coverRef"] == review["coverRef"] == updated["pages"][1]["imageRef"]
    assert first.get("/api/v1/media/" + updated["coverRef"]).content == buffer.getvalue()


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
        assert item["status"] == ("UNKNOWN" if failed and item["pageNumber"] == 5 else "FAILED" if failed else "SUCCEEDED")
        assert page.get("imageSource") == (None if failed else "AI_GENERATED")
        assert (page["imageRef"] is None) is failed
    for page in result["pages"]:
        if page["imageRef"]:
            assert other.get("/api/v1/media/" + page["imageRef"]).status_code == 404
            assert first.get("/api/v1/media/" + page["imageRef"]).status_code == 200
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
    review["illustrationReviewToken"] = updated["illustrationReviewToken"]
    if len(failures) == 1:
        for incomplete in (None, [1, 2, 3], [1, 1, 2, 3, 4, 5]):
            assert first.post(approval, headers=headers, json={**review, "reviewedPageNumbers": incomplete}).status_code == 422
    accepted = first.post(approval, headers=headers, json={**review, "reviewedPageNumbers": [1, 2, 3, 4, 5, 6]})
    if len(failures) == 1:
        assert accepted.status_code == 200 and first.post(endpoint, headers=headers).status_code == 404
    else:
        assert accepted.status_code == 409 and accepted.json()["error"]["code"] == "ILLUSTRATIONS_INCOMPLETE"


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


@pytest.mark.parametrize(("mode", "expected", "used_templates"), [
    ("AI", "INCOMPLETE", False), ("TEMPLATE", "TEMPLATE", True), ("NONE", "NONE", False),
])
def test_illustration_mode_survives_unavailable_health(manual_worker, cont_env, monkeypatch, mode, expected, used_templates):
    from app.api.v1 import story_generations as stories
    from app.schemas.agent import ModelGenerateResult
    from app.services import workshop_jobs as jobs

    first, _, _, _ = cont_env
    template_calls = []
    pin = stories.pin_generation_illustrations
    def templates(*args):
        template_calls.append(True)
        return pin(*args)
    async def text(_):
        return ModelGenerateResult(success=True, text=json.dumps({
            "title": "小路", "pages": ["出发。", "看见山。", "站一会儿。", "回家。"],
        }))
    monkeypatch.setattr(first.app.state.model_adapter, "generate", text)
    monkeypatch.setattr(stories, "image_generation_settings", lambda: None)
    monkeypatch.setattr(stories, "pin_generation_illustrations", templates)
    monkeypatch.setattr(stories, "generate_story_illustrations", lambda *args, **kwargs: pytest.fail("unexpected image call"))
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    spec = {"creationMode": "FREE", "ageBand": "AGE_4_5", "creativeBrief": "秋日小路",
            "branching": False, "illustrationMode": mode, "clientRequestId": f"mode-{mode}"}
    accepted = first.post("/api/v1/story-generation-jobs", headers=headers, json=spec)
    assert accepted.status_code == 202, accepted.text
    while asyncio.run(jobs.run_one(app)):
        pass
    base = f'/api/v1/story-generation-jobs/{accepted.json()["data"]["jobId"]}'
    result = first.get(base).json()["data"]["result"]
    assert result["illustration"]["status"] == expected
    assert bool(template_calls) is used_templates
    assert all(bool(page["imageRef"]) == used_templates for page in result["pages"])
    approval = first.post(f'/api/v1/story-versions/{result["storyVersionId"]}/approvals', headers=headers,
                          json={"versionNumber": 1, "reviewedAllBranches": True})
    assert approval.status_code == (409 if mode == "AI" else 200)


@pytest.mark.parametrize(("branching", "length", "first_pages", "first_choices", "repair_ok", "issue"), [
    (False, "SHORT", 4, [], True, None),
    (True, "SHORT", 5, ["过桥", "看小河"], True, None),
    (False, "STANDARD", 6, [], True, None),
    (False, "SHORT", 3, [], True, "PAGE_COUNT_MISMATCH"),
    (False, "SHORT", 5, [], False, "PAGE_COUNT_MISMATCH"),
    (True, "SHORT", 5, [], True, "CHOICE_COUNT_MISMATCH"),
    (True, "SHORT", 5, ["过桥", "过桥"], False, "DUPLICATE_CHOICES"),
])
def test_structure_counts_and_single_repair(manual_worker, cont_env, monkeypatch,
                                            branching, length, first_pages, first_choices, repair_ok, issue):
    from app.adapters.model import ModelAdapter
    from app.config import Settings
    from app.model_gateway import ModelGateway
    from app.services import workshop_jobs as jobs

    first, _, path, _ = cont_env
    headers = {"X-CSRF-Token": first.cookies["zhiya_csrf"]}
    spec = {"creationMode": "FREE", "ageBand": "AGE_4_5", "creativeBrief": "松鼠过桥", "length": length,
            "branching": branching, "illustrationMode": "NONE", "clientRequestId": "structure"}
    accepted = first.post("/api/v1/story-generation-jobs", headers=headers, json=spec)
    assert accepted.status_code == 202
    job = accepted.json()["data"]["jobId"]
    outbound = []
    count = 6 if length == "STANDARD" else 5 if branching else 4
    def provider(request):
        body = json.loads(request.content)
        outbound.append(body)
        repaired = len(outbound) == 2 and repair_ok
        pages = ["沿着小路走。"] * (count if repaired else first_pages)
        choices = (["过桥", "看小河"] if branching else []) if repaired else first_choices
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": json.dumps({"title": "过桥", "pages": pages, "choices": choices})}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 60}})
    settings = Settings(model_api_key="fixture-only")

    async def worker():
        async with ModelGateway(settings, transport=httpx.MockTransport(provider)) as gateway:
            monkeypatch.setattr(first.app.state, "model_adapter", ModelAdapter(gateway))
            monkeypatch.setattr(first.app.state, "model_settings", settings)
            while await jobs.run_one(app):
                pass
    asyncio.run(worker())
    receipt = first.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    with closing(sqlite3.connect(path)) as db:
        raw, = db.execute("SELECT text_diagnostics_json FROM workshop_generation_jobs WHERE id=?", (job,)).fetchone()
        diagnostics = json.loads(raw)
        book_count, = db.execute("SELECT COUNT(*) FROM storybooks").fetchone()
    assert diagnostics["structure_issue"] == issue
    assert diagnostics["expected_page_count"] == count and diagnostics["actual_page_count"] == first_pages
    assert diagnostics["actual_choice_count"] == len(first_choices)
    assert receipt["usage"]["textAttempts"] == len(outbound) == (2 if issue else 1)
    if issue:
        assert diagnostics["repair"]["prompt_tokens"] == 50
        assert diagnostics["repair"]["completion_tokens"] == 60 and diagnostics["repair"]["actualCost"] is None
        assert receipt["usage"]["promptTokens"] == 100
        assert "上次结果" in outbound[1]["messages"][0]["content"]
    if repair_ok:
        assert receipt["status"] == "SUCCEEDED" and len(receipt["result"]["pages"]) == count
        assert book_count == 2
    else:
        assert receipt["status"] == "FAILED" and receipt["error"]["code"] == "STORY_STRUCTURE_INVALID"
        assert book_count == 1 and "result" not in receipt


@pytest.mark.parametrize("outcome", ["success", "invalid", "crash"])
def test_single_page_repair_survives_restart_and_manual_redraw(manual_worker, cont_env, monkeypatch, outcome):
    from app.api.v1 import story_generations as stories
    from app.schemas.agent import ModelGenerateResult
    from app.services import story_media, workshop_jobs as jobs

    parent, _, path, _ = cont_env
    pages = ["小兔看见了露珠。", "小兔走到桥边。", "小兔摘了一片落叶。", "小兔推开了门。"]
    scenes = ["草地上小兔弯腰", "", "路边小兔伸爪", "门前小兔举灯"]
    fixed = "河边小兔蹲在木桥左侧，旁边放着蓝篮子"
    book = {"title": "散步", "pages": pages, "imageScenes": scenes,
            "imageCharacters": {"小兔": "白兔穿绿背心"}, "imageCast": [["小兔"]] * 4}
    text_calls, image_calls = [], []
    valid_repair = outcome == "success"

    async def text(request):
        text_calls.append(request.user_input)
        if len(text_calls) == 1:
            data = book
        else:
            context = json.loads(request.context_text)
            assert context["page"] == pages[1] and pages[-1] not in request.context_text
            assert context["profiles"] == book["imageCharacters"]
            data = {"imageScene": fixed, "imageCast": ["小兔"] if valid_repair else ["陌生角色"]}
        return ModelGenerateResult(success=True, text=json.dumps(data))

    async def draw(settings, descriptions, *, page_casts, **kwargs):
        assert page_casts == [book["imageCharacters"]] and len(descriptions) == 1
        image_calls.extend(descriptions)
        buf = BytesIO()
        Image.new("RGB", (8, 8), (len(image_calls) * 30, 25, 190)).save(buf, format="PNG")
        return story_media.pin_generated_illustrations([buf.getvalue()])

    monkeypatch.setattr(stories, "image_generation_settings", lambda: object())
    monkeypatch.setattr(parent.app.state.model_adapter, "generate", text)
    monkeypatch.setattr(stories, "generate_story_illustrations", draw)
    job = submit(parent, "only-page-two", illustrations=True)
    base = f"/api/v1/story-generation-jobs/{job}"
    headers = {"X-CSRF-Token": parent.cookies["zhiya_csrf"]}
    assert asyncio.run(jobs.run_one(app)) and asyncio.run(jobs.run_one(app))
    if outcome == "crash":
        claimed = jobs.claim()
        prepared = jobs.prepare(app, *claimed)
        assert prepared[0].state.page_repair
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE workshop_generation_jobs SET lease_until=0 WHERE id=?", (job,))
    while asyncio.run(jobs.run_one(app)):
        pass
    receipt = parent.get(base).json()["data"]
    assert submit(parent, "only-page-two", illustrations=True, expected_status=200) == job
    assert [p["text"] for p in receipt["result"]["pages"]] == pages
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT page_results_json,retry_specs_json FROM workshop_generation_jobs WHERE id=?", (job,)).fetchone()
    trace = json.loads(row[0])[1]
    assert all(body not in json.dumps(trace, ensure_ascii=False) for body in pages)
    assert trace["initialMetadataIssue"] == "SCENE_EMPTY" and trace["repairAttempts"] == 1
    assert receipt["usage"]["textAttempts"] == 2
    if outcome == "success":
        assert trace["repairReason"] is None and trace["providerDispatched"]
        assert not row[1] and image_calls == [scenes[0], fixed, *scenes[2:]]
    else:
        reason = "METADATA_REPAIR_OUTCOME_UNKNOWN" if outcome == "crash" else "CAST_UNDEFINED_CHARACTER"
        assert trace["repairReason"] == reason and trace["providerDispatched"] is False
        assert receipt["pages"][1] == {"pageNumber": 2, "status": "FAILED", "reason": reason, "retryable": True}
        assert receipt["result"]["pages"][1]["imageRef"] is None
        assert image_calls == [scenes[0], *scenes[2:]] and len(text_calls) == (1 if outcome == "crash" else 2)
        valid_repair = True
        for _ in range(2):
            assert parent.post(base + "/pages/2/retry", headers=headers).status_code == 202
        while asyncio.run(jobs.run_one(app)):
            pass
        assert image_calls == [scenes[0], *scenes[2:], fixed]
        updated = parent.get(base).json()["data"]["result"]
        assert updated["illustration"]["status"] == "AI_GENERATED"
        assert updated["storyVersionId"] == receipt["result"]["storyVersionId"]
        for i, page in enumerate(updated["pages"]):
            assert page["text"] == pages[i]
            if i != 1:
                assert page == receipt["result"]["pages"][i]
        assert parent.post(base + "/pages/2/retry", headers=headers).status_code == 409


def test_page_repair_uses_continuation_offset_and_keeps_the_frozen_prefix(manual_worker, cont_env, monkeypatch):
    from app.api.v1 import story_generations as stories
    from app.schemas.agent import ModelGenerateResult
    from app.services import story_media, workshop_jobs as jobs

    parent, _, db_path, profile = cont_env
    headers = {"X-CSRF-Token": parent.cookies["zhiya_csrf"]}
    source = parent.post("/api/v1/reading-sessions", headers=headers, json={
        "childProfileId": profile, "storyVersionId": 301, "mode": "PARENT_CHILD",
    }).json()["data"]["readingSessionId"]
    assert parent.post(f"/api/v1/reading-sessions/{source}/events", headers=headers, json={
        "eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "read-1"}).status_code == 201
    with closing(sqlite3.connect(db_path)) as db:
        prefix = db.execute("SELECT body_text,image_ref FROM story_pages WHERE version_id=301 AND page_no=1").fetchone()
    scenes = ["林边小兔伸爪", "河岸小兔拾叶", "屋外小兔举灯"]
    bodies = ["小兔出门了。", "小兔看见落叶。", "小兔回到家里。"]
    async def text(req):
        context = json.loads(req.context_text)
        if "newPageCount" in context:
            assert context["newPageCount"] == 3 and context["previousPages"] == [prefix[0]]
            data = {"title": "接着散步", "pages": bodies, "imageScenes": [prefix[0], *scenes[1:]],
                    "imageCast": [["小兔"]] * 3, "imageCharacters": {"小兔": "白兔"}}
        else:
            assert context["page"] == bodies[0] and prefix[0] in context["adjacentPages"]
            data = {"imageScene": scenes[0], "imageCast": ["小兔"]}
        return ModelGenerateResult(success=True, text=json.dumps(data))

    drawn = []
    async def draw(settings, descriptions, **kwargs):
        drawn.extend(descriptions)
        buf = BytesIO()
        Image.new("RGB", (8, 8), "blue").save(buf, format="PNG")
        return story_media.pin_generated_illustrations([buf.getvalue()])

    monkeypatch.setattr(stories, "image_generation_settings", lambda: object())
    monkeypatch.setattr(parent.app.state.model_adapter, "generate", text)
    monkeypatch.setattr(stories, "generate_story_illustrations", draw)
    request = {"sourceReadingSessionId": source, "expectedRevision": 1, "topic": "互助", "scene": "森林",
               "characters": ["小兔"], "branching": False, "illustrationMode": "AI", "clientRequestId": "repair-cont"}
    submitted = parent.post("/api/v1/story-generation-jobs", headers=headers, json=request)
    assert submitted.status_code == 202, submitted.text
    job = submitted.json()["data"]["jobId"]
    while asyncio.run(jobs.run_one(app)):
        pass
    receipt = parent.get(f"/api/v1/story-generation-jobs/{job}").json()["data"]
    assert drawn == scenes and [p["pageNumber"] for p in receipt["pages"]] == [2, 3, 4]
    assert receipt["usage"]["textAttempts"] == 2 and receipt["result"]["illustration"]["status"] == "AI_GENERATED"
    version = receipt["result"]["storyVersionId"]
    with closing(sqlite3.connect(db_path)) as db:
        for v in (301, version):
            assert db.execute("SELECT body_text,image_ref FROM story_pages WHERE version_id=? AND page_no=1", (v,)).fetchone() == prefix
