"""Product voice contract, exercising the #198 fixture protocol with fake providers."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "hardware/tools"))
from h13_product_backend import build_product_app, NATURAL_UNCERTAIN, valid_short_reply, speech_workspace_settings
from h13_product_books import approved_pages, online_pages
from test_h13_adult_demo import Model, Speech
from test_h13_adult_https import AUTH, FIELDS, TOKEN, upload, wait_state

PREFIX = "/h13-demo"
PAGES = approved_pages(online=True)
PAGE = PAGES[("online", 1, 1, 2)]
NATURAL = "妈妈让小狐狸带什么出门？"
NATURAL_REPLY = "妈妈让它带上红色的小伞。"


def page(client, turn, *, kind="ask", number=2, **overrides):
    text = PAGES[("online", 1, 1, number)]
    fields = {"source": "online", "kind": kind, "turnId": turn, "bookId": 1, "versionId": 1,
              "pageNumber": number, "textDigest": sha256(text.encode()).hexdigest()}
    return client.post(PREFIX + "/page", headers=AUTH, json=fields | overrides)


def reset(client, turn):
    return client.post(PREFIX + "/cancel", headers=AUTH, json={"turnId": turn})


def test_exact_page_and_separate_readout():
    speech, model = Speech(), Model()
    with TestClient(build_product_app(speech=speech, model=model, token=TOKEN, pages=PAGES)) as client:
        assert page(client, 1, textDigest="0" * 64).status_code == 403
        assert page(client, 1, kind="read", bookId=50).status_code == 403
        assert upload(client).status_code == 409
        assert not speech.calls and not model.calls
        assert page(client, 1, kind="read").status_code == 202
        audio_ready = wait_state(client, "AUDIO_READY")
        assert audio_ready["turnId"] == 1 and "answerText" not in audio_ready
        audio = client.get(PREFIX + "/audio", headers=AUTH)
        assert audio.status_code == 200 and len(audio.content) == 16044
        assert audio.headers["Content-Type"] == "audio/wav"
        assert audio.headers["X-Content-Type-Options"] == "nosniff"
        assert audio.headers["Cache-Control"] == "private, no-store"
        assert speech.calls == [("tts", PAGE)] and not model.calls
        assert reset(client, 1).status_code == 200
        assert client.get(PREFIX + "/audio", headers=AUTH).status_code == 404


class ChoiceModel:
    def __init__(self, choice="1", reply=NATURAL_REPLY, verdict="PASS"):
        self.choice = choice
        self.reply = reply
        self.verdict = verdict
        self.calls = []

    async def generate_detailed(self, **kwargs):
        from app.model_gateway import ModelReply
        self.calls.append(kwargs)
        if kwargs["json_schema"]["name"] == "device_page_verification":
            return ModelReply(json.dumps({"verdict": self.verdict}))
        return ModelReply(json.dumps({"choice": self.choice, "reply": self.reply if self.choice != "HANDOFF" else ""}, ensure_ascii=False))


def test_natural_question_uses_actual_page_and_requires_confirmation():
    from app.services.yaya_agent import clean_sentences
    quote = clean_sentences(PAGE)[0]
    speech, model = Speech(NATURAL), ChoiceModel()
    with TestClient(build_product_app(speech=speech, model=model, token=TOKEN, pages=PAGES)) as client:
        for turn in (1, 2):
            assert wait_state(client, "READY")["turnId"] == turn
            assert page(client, turn).status_code == 200
            fields = FIELDS | {"pageNumber": "2", "revision": str(turn)}
            assert upload(client, generation=turn, fields=fields).status_code == 202
            confirmation = wait_state(client, "CONFIRM")
            assert confirmation["transcript"] == NATURAL
            assert confirmation["turnId"] == turn
            assert len(model.calls) == (turn - 1) * 2
            assert upload(client, generation=turn, fields=fields).status_code == 409
            if turn == 2:
                result = client.post(PREFIX + "/confirm", headers=AUTH, json={"turnId": 1, "questionCode": 1})
                assert result.status_code == 409
            result = client.post(PREFIX + "/confirm", headers=AUTH, json={"turnId": turn, "questionCode": 1})
            assert result.status_code == 202
            ready = wait_state(client, "AUDIO_READY")
            assert "transcript" not in ready and ready["answerText"] == NATURAL_REPLY
            call = model.calls[-2]
            assert call["input_text"] == NATURAL
            assert json.loads(call["context_text"]) == {"currentPage": 2, "currentQuotes": [quote]}
            assert reset(client, turn).status_code == 200
            clean = wait_state(client, "READY")
            assert "transcript" not in clean and "answerText" not in clean
        assert speech.calls == ["asr", ("tts", NATURAL_REPLY)] * 2


def test_scope_and_expiry_prevent_old_audio_publication():
    clock = [10.0]
    speech, model = Speech(), Model()
    with TestClient(build_product_app(speech=speech, model=model, token=TOKEN, pages=PAGES,
                                      clock=lambda: clock[0])) as client:
        assert page(client, 1).status_code == 200
        assert upload(client).status_code == 422  # Upload points at page 1 while page 2 is bound.
        wait_state(client, "FAILED")
        assert not speech.calls and not model.calls
        assert reset(client, 1).status_code == 200
        assert page(client, 1, kind="read").status_code == 409
        assert page(client, 2, kind="read").status_code == 202
        wait_state(client, "AUDIO_READY")
        clock[0] += 121
        wait_state(client, "FAILED")
        assert client.get(PREFIX + "/audio", headers=AUTH).status_code == 404
        assert reset(client, 2).status_code == 200


def test_h11_book_uses_the_same_approved_pages_and_images(tmp_path, monkeypatch):
    import test_device_a2_a3_integration as fixtures
    from app.services import story_media
    from h11_loopback import install_product_lab_book

    fixtures.database.__wrapped__(tmp_path, monkeypatch)
    with closing(fixtures.connect()) as db, db:
        db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES (1,3,'seed','')")
    monkeypatch.setattr(story_media, "_pin_store_root", lambda: tmp_path / "pins")
    install_product_lab_book(fixtures)
    with closing(fixtures.connect()) as db:
        for row in db.execute("SELECT page_no,body_text FROM story_pages WHERE version_id=1 ORDER BY page_no"):
            assert row[1] == PAGES[("online", 1, 1, row[0])]
        image_map = json.loads(db.execute("SELECT approved_page_media_json FROM story_versions WHERE id=1").fetchone()[0])
    assert len(image_map) == len(online_pages()) == 3
    for value in image_map.values():
        assert (tmp_path / "pins/blobs" / value["blob"]).read_bytes().startswith(b"\xff\xd8")


def test_speech_workspace_endpoints():
    import pytest
    from app.speech_config import SpeechSettings
    original = SpeechSettings()
    actual = speech_workspace_settings(original, "ws-test123")
    assert actual.tts_api_url == "https://ws-test123.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
    assert actual.asr_api_url == "https://ws-test123.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"
    assert actual.tts_model == original.tts_model
    assert actual.tts_voice == original.tts_voice
    for invalid in ("", "ws-test.example.com", "ws-test/path", "https://ws-test"):
        with pytest.raises(ValueError):
            speech_workspace_settings(original, invalid)


def test_handoff_and_invalid_choice_are_distinct(capsys):
    for choice, expected_state, expected_log in (
        ("HANDOFF", "AUDIO_READY", "AGENT_HANDOFF"),
        ("99", "FAILED", "AGENT_FAILED code=AGENT_CHOICE_INVALID"),
    ):
        speech, model = Speech(NATURAL), ChoiceModel(choice)
        with TestClient(build_product_app(speech=speech, model=model, token=TOKEN, pages=PAGES)) as client:
            assert page(client, 1).status_code == 200
            assert upload(client, generation=1, fields=FIELDS | {"pageNumber": "2"}).status_code == 202
            wait_state(client, "CONFIRM")
            assert client.post(PREFIX + "/confirm", headers=AUTH,
                               json={"turnId": 1, "questionCode": 1}).status_code == 202
            wait_state(client, expected_state)
            assert expected_log in capsys.readouterr().out
            if choice == "HANDOFF":
                assert speech.calls == ["asr", ("tts", "这一页还找不到合适的答案，我们再看看绘本吧。")]
            else:
                assert speech.calls == ["asr"]


def test_answer_survives_tts_failure_until_turn_reset():
    from app.errors import ServiceError
    from app.services.yaya_agent import clean_sentences

    class BrokenTTS(Speech):
        async def synthesize(self, *, text):
            self.calls.append(("tts", text))
            raise ServiceError("TTS_UNAVAILABLE", "Synthetic failure")

    quote = clean_sentences(PAGE)[0]
    speech, model = BrokenTTS(NATURAL), ChoiceModel()
    with TestClient(build_product_app(speech=speech, model=model, token=TOKEN, pages=PAGES)) as client:
        assert page(client, 1).status_code == 200
        assert upload(client, generation=1, fields=FIELDS | {"pageNumber": "2"}).status_code == 202
        wait_state(client, "CONFIRM")
        assert client.post(PREFIX + "/confirm", headers=AUTH,
                           json={"turnId": 1, "questionCode": 1}).status_code == 202
        failed = wait_state(client, "FAILED")
        assert failed["answerText"] == NATURAL_REPLY and "transcript" not in failed
        assert client.get(PREFIX + "/audio", headers=AUTH).status_code == 404
        assert reset(client, 1).status_code == 200
        clean = wait_state(client, "READY")
        assert clean["turnId"] == 2 and "answerText" not in clean
        assert page(client, 2, kind="ask", number=1).status_code == 200
        assert "answerText" not in wait_state(client, "READY")


def test_leave_bound_page_and_reenter_without_new_token():
    speech, model = Speech(), ChoiceModel()
    with TestClient(build_product_app(speech=speech, model=model, token=TOKEN, pages=PAGES)) as client:
        assert page(client, 1, kind="ask", number=1).status_code == 200
        assert reset(client, 1).status_code == 200
        clean = wait_state(client, "READY")
        assert clean["turnId"] == 2 and "answerText" not in clean
        assert page(client, 2, kind="read", number=2).status_code == 202
        wait_state(client, "AUDIO_READY")
        assert reset(client, 2).status_code == 200
        assert not model.calls
        assert page(client, 3, kind="ask", number=1).status_code == 200


def test_model_authored_short_reply_reaches_display_and_tts(capsys):
    question = "小狐狸在哪里？"
    generated = "它正在门口望着外面的雨呢。"
    speech, model = Speech(question), ChoiceModel("2", generated)
    with TestClient(build_product_app(speech=speech, model=model, token=TOKEN, pages=PAGES)) as client:
        assert page(client, 1, number=1).status_code == 200
        assert upload(client, generation=1).status_code == 202
        assert wait_state(client, "CONFIRM")["transcript"] == question
        assert client.post(PREFIX + "/confirm", headers=AUTH,
                           json={"turnId": 1, "questionCode": 1}).status_code == 202
        ready = wait_state(client, "AUDIO_READY")
        assert ready["answerText"] == generated
        assert "transcript" not in ready
        assert len(model.calls) == 2
        assert json.loads(model.calls[1]["context_text"])["candidateReply"] == generated
        assert speech.calls == ["asr", ("tts", generated)]
        assert "AGENT_NATURAL" in capsys.readouterr().out
        assert reset(client, 1).status_code == 200
        assert "answerText" not in wait_state(client, "READY")


def test_natural_reply_guard_and_explicit_uncertainty(capsys):
    assert valid_short_reply("它正在门口望着外面的雨呢。")
    assert valid_short_reply("下雨啦，小狐狸在门口。")
    for invalid in ("小狐狸在门口吗？", "你叫什么名字？",
                    "小狐狸在门口。你呢？", "小狐狸在门口" * 10 + "。"):
        assert not valid_short_reply(invalid)
    cases = (
        ("小狐狸在森林里。", "REJECT", 2),
        ("小狐狸在门口吗？", "PASS", 1),
        ("你叫什么名字？", "PASS", 1),
        ("小狐狸在门口呢。", "INVALID", 2),
    )
    for candidate, verdict, calls in cases:
        speech, model = Speech("小狐狸在哪里？"), ChoiceModel("2", candidate, verdict)
        with TestClient(build_product_app(speech=speech, model=model, token=TOKEN, pages=PAGES)) as client:
            assert page(client, 1, number=1).status_code == 200
            assert upload(client, generation=1).status_code == 202
            wait_state(client, "CONFIRM")
            assert client.post(PREFIX + "/confirm", headers=AUTH,
                               json={"turnId": 1, "questionCode": 1}).status_code == 202
            assert wait_state(client, "AUDIO_READY")["answerText"] == NATURAL_UNCERTAIN
            assert speech.calls == ["asr", ("tts", NATURAL_UNCERTAIN)]
            assert "AGENT_NATURAL_UNAVAILABLE" in capsys.readouterr().out
            assert len(model.calls) == calls
