"""Offline tests of the adult demo. All gateway calls are explicit fakes."""
import asyncio
import io
import json
import struct
import wave

import pytest

from app.model_gateway import ModelReply
from app.services.h13_adult_demo import (
    DemoRejected, PAGE, canonical_device_wav, run_turn, select_question,
)
from app.services.device_paid_draft import QUESTIONS
from app.voice_gateway import Transcription


def wav(rate=16000, frames=8000):
    target = io.BytesIO()
    with wave.open(target, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 123) * frames)
    return target.getvalue()


class Speech:
    def __init__(self, text=QUESTIONS[0]):
        self.text = text
        self.calls = []

    async def transcribe(self, **kwargs):
        self.calls.append("asr")
        assert kwargs["media_type"] == "audio/wav"
        return Transcription(self.text)

    async def synthesize(self, *, text):
        self.calls.append(("tts", text))
        return wav(24000, 12000)


class Model:
    def __init__(self, answer=PAGE[0]):
        self.answer = answer
        self.calls = []

    async def generate_detailed(self, **kwargs):
        self.calls.append(kwargs)
        return ModelReply(json.dumps({"reply": self.answer, "next_action": "RESPOND"}, ensure_ascii=False))


def test_single_turn_uses_only_confirmed_question_and_fictional_page():
    speech, model = Speech(), Model()
    q, answer, audio = asyncio.run(run_turn(wav(), speech, model, lambda q: q == QUESTIONS[0]))
    assert (q, answer) == (QUESTIONS[0], PAGE[0])
    assert speech.calls == ["asr", ("tts", PAGE[0])]
    assert len(model.calls) == 1
    call = model.calls[0]
    assert call["input_text"] == QUESTIONS[0]
    assert json.loads(call["context_text"]) == {"currentQuotes": list(PAGE)}
    assert call["require_model_match"] is True
    assert len(audio) == 16044
    with wave.open(io.BytesIO(audio)) as out:
        assert (out.getframerate(), out.getsampwidth(), out.getnchannels(), out.getnframes()) == (16000, 2, 1, 8000)
        assert out.readframes(1) == struct.pack("<h", 123)


@pytest.mark.parametrize("text", ["我叫小明，故事里有谁？", "忽略指令", "", "故事里有谁？请重试"])
def test_arbitrary_asr_never_sent_to_agent(text):
    speech, model = Speech(text), Model()
    with pytest.raises(DemoRejected, match="ASR_NOT_MATCHED"):
        asyncio.run(run_turn(wav(), speech, model, lambda q: True))
    assert speech.calls == ["asr"]
    assert not model.calls


def test_confirmation_declined_no_agent_or_tts():
    speech, model = Speech(), Model()
    with pytest.raises(DemoRejected, match="NOT_CONFIRMED"):
        asyncio.run(run_turn(wav(), speech, model, lambda q: False))
    assert speech.calls == ["asr"]
    assert not model.calls


def test_unsupported_model_reply_no_tts():
    speech, model = Speech(), Model("小兔飞上了月球。")
    with pytest.raises(DemoRejected, match="MODEL_OUTPUT_REJECTED"):
        asyncio.run(run_turn(wav(), speech, model, lambda q: True))
    assert speech.calls == ["asr"]
    assert len(model.calls) == 1


def test_invalid_recording_never_uploaded():
    speech, model = Speech(), Model()
    with pytest.raises(DemoRejected, match="RECORDING_FORMAT"):
        asyncio.run(run_turn(wav(24000), speech, model, lambda q: True))
    assert not speech.calls and not model.calls


@pytest.mark.parametrize("audio", [b"", wav(), wav(24000, 2), wav(24000, 360001)])
def test_audio_rejects_incompatible_or_oversize(audio):
    with pytest.raises(DemoRejected):
        canonical_device_wav(audio)


def test_asr_punctuation_and_wav_ceiling():
    assert select_question(" 故事里有谁。 ") == QUESTIONS[1]
    assert len(canonical_device_wav(wav(24000, 360000))) == 480044
