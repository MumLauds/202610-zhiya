import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.speech_config import SpeechSettings
from app.main import app, create_app
from app.services.voice_access import UnconfiguredVoiceAuthenticator

SCHEMA = Path(__file__).resolve().parents[2] / "database" / "schema.sql"
client = TestClient(app)


def test_health_checks_database_readiness(tmp_path, monkeypatch):
    path = tmp_path / "missing.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    unavailable = client.get("/api/v1/health")
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["retryable"] is True
    assert unavailable.json()["requestId"]
    assert unavailable.json()["requestId"] == unavailable.headers["X-Request-ID"]
    assert path.name not in unavailable.text
    assert not path.exists()

    with closing(sqlite3.connect(path)) as db:
        assert client.get("/api/v1/health").status_code == 503
        db.executescript(SCHEMA.read_text(encoding="utf-8"))

    ready = client.get("/api/v1/health")
    assert ready.status_code == 200
    assert ready.json() == {"data": {"status": "ok"}, "requestId": ready.json()["requestId"]}
    assert ready.json()["requestId"] != unavailable.json()["requestId"]
    assert ready.json()["requestId"] == ready.headers["X-Request-ID"]


@pytest.mark.parametrize("configured", [False, True])
def test_illustration_capability_reports_configuration_only(monkeypatch, tmp_path, configured):
    path = tmp_path / "health.sqlite3"
    monkeypatch.setenv("ZHIYA_DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
    monkeypatch.setenv("IMAGE_MODEL", "qwen-image-2.1-turbo")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "isolated-test-key" if configured else "")
    monkeypatch.setenv("IMAGE_API_URL", "")
    monkeypatch.setenv("TTS_API_URL", "https://workspace.cn-beijing.maas.aliyuncs.com/voice")
    response = client.get("/api/v1/health?includeIllustration=true")
    assert response.status_code == 200
    expected = {"status": "CONFIGURED", "model": "qwen-image-2.1-turbo"} if configured else {"status": "NOT_CONFIGURED"}
    assert response.json()["data"] == {"status": "ok", "illustration": expected}
    assert response.headers["Cache-Control"] == "no-store"
    assert "isolated-test-key" not in response.text and "maas.aliyuncs.com" not in response.text


def test_voice_routes_fail_closed_without_business_authentication():
    client = TestClient(create_app(Settings(), SpeechSettings(), voice_auth=UnconfiguredVoiceAuthenticator()))
    assert set(client.get("/openapi.json").json()["paths"]) == {
        "/api/v1/health", "/api/v1/voice/transcriptions", "/api/v1/voice/syntheses", "/api/v1/media/{resource_key}",
        "/api/v1/auth/registrations", "/api/v1/auth/sessions", "/api/v1/auth/sessions/current",
        "/api/v1/auth/parent-unlocks", "/api/v1/auth/account-deletion",
        "/api/v1/child-profiles", "/api/v1/child-profiles/{profile_id}",
        "/api/v1/child-profiles/{profile_id}/yaya-consent",
        "/api/v1/child-profiles/{profile_id}/memory-settings",
        "/api/v1/child-profiles/{profile_id}/memory-consent",
        "/api/v1/child-profiles/{profile_id}/memories",
        "/api/v1/child-profiles/{profile_id}/memories/{memory_id}",
        "/api/v1/admin/story-versions", "/api/v1/storybooks", "/api/v1/story-versions/{version_id}",
        "/api/v1/admin/storybooks", "/api/v1/admin/story-versions/{version_id}",
        "/api/v1/admin/original-editions", "/api/v1/admin/original-editions/{version_id}/review",
        "/api/v1/admin/knowledge-items", "/api/v1/admin/knowledge-items/{knowledge_id}",
        "/api/v1/admin/overview", "/api/v1/admin/users", "/api/v1/admin/child-profiles",
        "/api/v1/admin/consents", "/api/v1/admin/consents/{profile_id}",
        "/api/v1/admin/agents", "/api/v1/admin/agents/usage", "/api/v1/admin/system/health", "/api/v1/admin/audit-events",
        "/api/v1/admin/diagnostics", "/api/v1/admin/operations/metrics", "/api/v1/admin/system/receipts",
        "/api/v1/admin/workshop-diagnostics", "/api/v1/admin/illustration-probe",
        "/api/v1/story-versions/{version_id}/approvals", "/api/v1/recommendations",
        "/api/v1/story-generations", "/api/v1/story-generations/{version_id}",
        "/api/v1/story-generation-jobs", "/api/v1/story-generation-jobs/{job_id}",
        "/api/v1/story-generation-jobs/{job_id}/pages/{page_no}/retry",
        "/api/v1/reading-sessions", "/api/v1/reading-sessions/{session_id}",
        "/api/v1/reading-history/books", "/api/v1/reading-history/books/{storybook_id}/sessions", "/api/v1/reading-history/sessions",
        "/api/v1/reading-sessions/{session_id}/mode-settings",
        "/api/v1/reading-sessions/{session_id}/events",
        "/api/v1/reading-sessions/{session_id}/branches",
        "/api/v1/reading-sessions/{session_id}/completions",
        "/api/v1/reading-sessions/{session_id}/guidance", "/api/v1/reading-sessions/{session_id}/questions"
    }
    for method, path in (("POST", "/api/v1/voice/transcriptions"), ("POST", "/api/v1/voice/syntheses"),
                         ("GET", "/api/v1/media/audio-unknown")):
        response = client.request(method, path)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "VOICE_AUTH_NOT_CONFIGURED"


def test_app_manages_model_gateway_lifecycle(startup_database):
    with patch("app.main.ModelGateway", autospec=True) as gateway_type, patch("app.main.VoiceGateway", autospec=True) as voice_type:
        gateway = gateway_type.return_value
        gateway.__aenter__.return_value = gateway
        voice = voice_type.return_value
        voice.__aenter__.return_value = voice
        application = create_app(Settings(), SpeechSettings())
        with TestClient(application):
            assert application.state.model_gateway is gateway
            assert application.state.voice_gateway is voice
            gateway.__aenter__.assert_awaited_once()
            voice.__aenter__.assert_awaited_once()
            gateway.__aexit__.assert_not_awaited()
            voice.__aexit__.assert_not_awaited()
        gateway.__aexit__.assert_awaited_once()
        voice.__aexit__.assert_awaited_once()
