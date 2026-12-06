"""One-turn, operator-run H13 adult demo. NOT a device API or production path.

No DB, Web session, device bearer, background server, automatic retries,
or simulated billing receipts. Only a hard-coded fictional page is sent
to the text model; raw adult recording goes solely to the speech gateway.
Run explicitly with a dedicated test budget and adult consent.
"""
import argparse
import asyncio
import io
import json
import os
import struct
import sys
import wave
from pathlib import Path

from app.config import Settings
from app.errors import ServiceError
from app.model_gateway import ModelGateway, format_user_content
from app.services.device_agent_preflight import (
    DEVICE_PROMPT, PreparedDeviceAsk, device_turn_schema, project_device_ask,
)
from app.services.device_paid_draft import QUESTIONS, WAV_MAX, transcription_request
from app.services.device_auth import DeviceAuthError
from app.services.yaya_agent_config import MODEL, WORKSPACE, MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS
from app.speech_config import SpeechSettings
from app.voice_gateway import VoiceGateway

PAGE = ("小兔在森林里散步。", "小熊在树下等它。")
MAX_DEVICE_WAV = 480_044
SPEECH_ASR_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
SPEECH_TTS_URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"


class DemoRejected(Exception):
    """Safe local error; do not include provider response, audio or transcript."""


def select_question(text):
    if type(text) is not str:
        raise DemoRejected("ASR_NOT_MATCHED")
    key = text.strip().rstrip("。？！.?!").strip()
    for question in QUESTIONS:
        if key == question.rstrip("？"):
            return question
    raise DemoRejected("ASR_NOT_MATCHED")


def prepared_demo(question):
    if question not in QUESTIONS:
        raise DemoRejected("QUESTION_NOT_ALLOWED")
    context = json.dumps({"currentQuotes": PAGE}, ensure_ascii=False, separators=(",", ":"))
    bound = len(DEVICE_PROMPT.encode()) + len(format_user_content(question, context).encode()) + 256
    if bound > MAX_INPUT_TOKENS:
        raise DemoRejected("CONTEXT_LIMIT")
    return PreparedDeviceAsk(question, context, PAGE, bound, MAX_OUTPUT_TOKENS)


def canonical_device_wav(raw):
    """Convert trusted gateway's bounded 24k PCM WAV to canonical 16k mono.

    Pairwise fractional interpolation (3 input frames -> 2 output frames);
    no unbounded allocation or audio dependency. Max 15 seconds after conversion.
    """
    if type(raw) is not bytes or not 44 <= len(raw) <= 24_000 * 2 * 15 + 4096:
        raise DemoRejected("TTS_AUDIO_LIMIT")
    try:
        with wave.open(io.BytesIO(raw), "rb") as src:
            n = src.getnframes()
            if (src.getnchannels(), src.getsampwidth(), src.getframerate(), src.getcomptype()) != (1, 2, 24000, "NONE"):
                raise DemoRejected("TTS_AUDIO_FORMAT")
            if not 3 <= n <= 360_000:
                raise DemoRejected("TTS_AUDIO_LIMIT")
            pcm = src.readframes(n)
            if len(pcm) != n * 2:
                raise DemoRejected("TTS_AUDIO_FORMAT")
        samples = struct.unpack("<" + str(n) + "h", pcm)
        output = bytearray()
        for i in range(0, n - 2, 3):
            a, b, c = samples[i:i+3]
            # Low-pass weighted interpolation for 24 -> 16 kHz.
            output.extend(struct.pack("<hh", (2*a+b)//3, (b+2*c)//3))
        result = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36+len(output), b"WAVE",
                             b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", len(output)) + output
        if len(result) > MAX_DEVICE_WAV:
            raise DemoRejected("TTS_AUDIO_LIMIT")
        return result
    except (wave.Error, EOFError, RuntimeError, struct.error, OverflowError):
        raise DemoRejected("TTS_AUDIO_FORMAT") from None


async def run_turn(recording, speech, model, confirm):
    """Exactly one ASR, one model, one TTS call at most; no auto retry.

    The caller must already have the adult's explicit consent to send audio.
    ASR content cannot become a model prompt: only a locally matched fixed
    question is forwarded, after explicit operator confirmation.
    """
    try:
        transcription_request(recording, 1, 1, 1)
    except DeviceAuthError:
        raise DemoRejected("RECORDING_FORMAT") from None
    recognized = await speech.transcribe(audio=recording, media_type="audio/wav")
    question = select_question(recognized.text)
    if confirm(question) is not True:
        raise DemoRejected("NOT_CONFIRMED")
    request = prepared_demo(question)
    upstream = await model.generate_detailed(
        input_text=request.question, context_text=request.context_text,
        system_prompt=DEVICE_PROMPT, json_schema=device_turn_schema(),
        require_model_match=True, max_output_token_budget=request.output_bound,
    )
    answer = project_device_ask(request, upstream)
    if answer is None:
        raise DemoRejected("MODEL_OUTPUT_REJECTED")
    audio = await speech.synthesize(text=answer)
    return question, answer, canonical_device_wav(audio)


def load_demo_settings():
    # No production model enablement, profile allowlist or ledger override.
    # Use separate explicitly provisioned demo credentials.
    speech = SpeechSettings(
        api_key=os.environ.get("ZHIYA_DEMO_SPEECH_KEY", ""),
        asr_api_url=SPEECH_ASR_URL,
        tts_api_url=SPEECH_TTS_URL,
    )
    model = Settings(
        model_api_url=os.environ.get("ZHIYA_DEMO_AGENT_URL", ""),
        model_api_key=os.environ.get("ZHIYA_DEMO_AGENT_KEY", ""),
        model_name=MODEL, model_timeout_seconds=8, model_max_tokens=MAX_OUTPUT_TOKENS,
    )
    if (not speech.asr_configured or not speech.tts_configured or not model.model_configured
            or not WORKSPACE.fullmatch(model.model_api_url)
            or model.model_api_key == speech.api_key
            or any(k and k in (speech.api_key, model.model_api_key) for k in
                   (os.getenv("DASHSCOPE_API_KEY"), os.getenv("YAYA_AGENT2_API_KEY"), os.getenv("MODEL_API_KEY")))):
        raise DemoRejected("DEMO_CONFIG_REQUIRED")
    return speech, model


async def _run(args):
    if not args.adult_consent:
        raise DemoRejected("ADULT_CONSENT_REQUIRED")
    if args.output.exists():
        raise DemoRejected("OUTPUT_EXISTS")
    with args.recording.open("rb") as source:
        recording = source.read(WAV_MAX + 1)
    speech_settings, model_settings = load_demo_settings()
    def confirm(question):
        print("识别到固定问题：" + question)
        return input("确认发送固定问题和虚构绘本页给模型？输入 YES：").strip() == "YES"
    async with VoiceGateway(speech_settings) as speech, ModelGateway(model_settings) as model:
        question, answer, audio = await run_turn(recording, speech, model, confirm)
    # Explicit user-owned output; exclusive creation, never overwrite an old
    # successful demo WAV with a partial response.
    with args.output.open("xb") as target:
        target.write(audio)
    print("回答：" + answer)
    print("已生成 16kHz PCM16 mono WAV：" + str(args.output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--adult-consent", action="store_true",
                        help="Only consenting adult's own non-sensitive recording; authorizes paid demo ASR.")
    args = parser.parse_args()
    try:
        asyncio.run(_run(args))
    except (DemoRejected, ServiceError, OSError, ValueError, EOFError) as exc:
        # ServiceError includes a safe code, but never echo arbitrary errors.
        code = str(exc) if isinstance(exc, DemoRejected) else "DEMO_FAILED"
        print(code + "；没有自动重试。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
