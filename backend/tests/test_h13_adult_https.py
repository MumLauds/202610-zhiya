"""Standalone adult-demo HTTP regressions; no real supplier or credentials."""
import io
import time

from fastapi.testclient import TestClient

from app.services.h13_adult_https import build_demo_app, private_bind, SESSION_SECONDS, MAX_TURNS, AUDIO_SECONDS
from app.services.device_paid_draft import QUESTIONS
from test_h13_adult_demo import Speech, Model, wav, PAGE

TOKEN = "A" * 43
AUTH = {"Authorization": "Bearer " + TOKEN}
FIELDS = {"readingSessionId": "1", "pageNumber": "1", "revision": "1"}


def upload(client, data=None, fields=None, headers=None, generation=1):
    # Existing ESP32 multipart subset, not general httpx multipart formatting.
    boundary = "FixtureBoundary"
    parts = []
    for key, value in ((FIELDS | {"revision": str(generation)}) if fields is None else fields).items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="recording.wav"\r\n'
                 'Content-Type: audio/wav\r\n\r\n'.encode() + (wav() if data is None else data) + b"\r\n")
    raw = b"".join(parts) + f"--{boundary}--\r\n".encode()
    return client.post("/h13-demo/recording", content=raw, headers={
        **(AUTH if headers is None else headers), "Content-Type": "multipart/form-data; boundary=" + boundary,
        "Idempotency-Key": f"adult-turn-{generation}",
    })


def wait_state(client, expected):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        response = client.get("/h13-demo/status", headers=AUTH)
        assert response.status_code == 200
        data = response.json()["data"]
        if data["state"] == expected:
            return data
        time.sleep(.01)
    raise AssertionError("expected state " + expected + ", got " + data["state"])


def test_real_chain_contract_with_fakes_and_no_replay():
    speech, model = Speech(), Model()
    with TestClient(build_demo_app(speech=speech, model=model, token=TOKEN)) as client:
        assert client.get("/h13-demo/status").status_code == 401
        assert upload(client, headers={}).status_code == 401
        assert upload(client).status_code == 202
        state = wait_state(client, "CONFIRM")
        assert state["questionCode"] == 1
        assert speech.calls == ["asr"] and not model.calls
        assert upload(client).status_code == 409
        assert client.post("/h13-demo/confirm", headers=AUTH, json={"questionCode": 2, "turnId": 1}).status_code == 409
        assert client.get("/h13-demo/audio", headers=AUTH).status_code == 404
        assert client.post("/h13-demo/confirm", headers=AUTH, json={"questionCode": 1, "turnId": 1}).status_code == 202
        wait_state(client, "AUDIO_READY")
        result = client.get("/h13-demo/audio", headers=AUTH)
        assert result.status_code == 200 and result.content.startswith(b"RIFF")
        assert result.headers["Cache-Control"] == "private, no-store"
        assert result.headers["Content-Type"] == "audio/wav"
        assert result.headers["X-Content-Type-Options"] == "nosniff"
        assert len(result.content) == 16044
        assert client.post("/h13-demo/confirm", headers=AUTH, json={"questionCode": 1, "turnId": 1}).status_code == 409
        assert speech.calls == ["asr", ("tts", PAGE[0])] and len(model.calls) == 1
        assert client.post("/h13-demo/cancel", headers=AUTH, json={"turnId": 1, "endSession": True}).status_code == 200
        assert client.get("/h13-demo/audio", headers=AUTH).status_code == 403


def test_bad_recording_consumes_one_turn_without_provider_call():
    speech, model = Speech(), Model()
    with TestClient(build_demo_app(speech=speech, model=model, token=TOKEN)) as client:
        assert upload(client, fields=FIELDS | {"readingSessionId": "2"}).status_code == 422
        assert wait_state(client, "FAILED")["questionCode"] == 0
        assert upload(client).status_code == 409
        assert not speech.calls and not model.calls


def test_nonmatching_asr_never_prompts_model():
    speech, model = Speech("我的名字是测试"), Model()
    with TestClient(build_demo_app(speech=speech, model=model, token=TOKEN)) as client:
        assert upload(client).status_code == 202
        wait_state(client, "FAILED")
        assert client.post("/h13-demo/confirm", headers=AUTH, json={"questionCode": 1, "turnId": 1}).status_code == 409
        assert speech.calls == ["asr"] and not model.calls


def test_expiration_and_demo_only_paths():
    now = [10.]
    speech, model = Speech(), Model()
    with TestClient(build_demo_app(speech=speech, model=model, token=TOKEN, clock=lambda: now[0])) as client:
        assert client.get("/api/v1/devices/me/assignment", headers=AUTH).status_code == 404
        assert client.get("/h13-demo/status", headers=AUTH | {"Cookie": "x=y"}).status_code == 401
        assert client.get("/h13-demo/status?unexpected=1", headers=AUTH).status_code == 401
        now[0] += SESSION_SECONDS + 1
        assert upload(client).status_code == 403
        assert not speech.calls and not model.calls
    assert private_bind("192.168.1.2") and private_bind("10.0.0.1")
    assert not private_bind("0.0.0.0") and not private_bind("127.0.0.1") and not private_bind("8.8.8.8")


def test_reuse_session_and_reject_stale_generation():
    speech, model = Speech(), Model()
    with TestClient(build_demo_app(speech=speech, model=model, token=TOKEN)) as client:
        for generation in (1, 2):
            assert wait_state(client, "READY")["turnId"] == generation
            if generation == 2:
                assert upload(client, generation=1).status_code == 409
                assert client.post("/h13-demo/cancel", headers=AUTH, json={"turnId": 1}).status_code == 409
            assert upload(client, generation=generation).status_code == 202
            wait_state(client, "CONFIRM")
            if generation == 2:
                assert client.post("/h13-demo/confirm", headers=AUTH,
                                   json={"questionCode": 1, "turnId": 1}).status_code == 409
            assert client.post("/h13-demo/confirm", headers=AUTH,
                               json={"questionCode": 1, "turnId": generation}).status_code == 202
            state = wait_state(client, "AUDIO_READY")
            assert state["sessionRemainingMs"] > state["remainingMs"]
            assert client.get("/h13-demo/audio", headers=AUTH).status_code == 200
            reset = client.post("/h13-demo/cancel", headers=AUTH, json={"turnId": generation})
            assert reset.status_code == 200 and reset.json()["data"]["state"] == "READY"
            assert client.get("/h13-demo/audio", headers=AUTH).status_code == 404
        assert speech.calls == ["asr", ("tts", PAGE[0])] * 2 and len(model.calls) == 2


def test_failed_turn_recovery_and_hard_limit():
    speech, model = Speech("不匹配"), Model()
    with TestClient(build_demo_app(speech=speech, model=model, token=TOKEN)) as client:
        assert upload(client).status_code == 202
        wait_state(client, "FAILED")
        assert MAX_TURNS == 50
        for generation in range(1, MAX_TURNS + 1):
            reset = client.post("/h13-demo/cancel", headers=AUTH, json={"turnId": generation})
            assert reset.status_code == 200
        assert reset.json()["data"]["state"] == "EXHAUSTED"
        assert upload(client, generation=MAX_TURNS).status_code == 403
        assert speech.calls == ["asr"] and not model.calls


def test_audio_expiry_only_expires_turn():
    now = [10.]
    speech, model = Speech(), Model()
    with TestClient(build_demo_app(speech=speech, model=model, token=TOKEN, clock=lambda: now[0])) as client:
        assert upload(client).status_code == 202
        wait_state(client, "CONFIRM")
        assert client.post("/h13-demo/confirm", headers=AUTH,
                           json={"questionCode": 1, "turnId": 1}).status_code == 202
        wait_state(client, "AUDIO_READY")
        now[0] += AUDIO_SECONDS + 1
        wait_state(client, "FAILED")
        assert client.get("/h13-demo/audio", headers=AUTH).status_code == 404
        assert client.post("/h13-demo/cancel", headers=AUTH, json={"turnId": 1}).status_code == 200
        assert wait_state(client, "READY")["turnId"] == 2
