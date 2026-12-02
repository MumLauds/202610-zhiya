"""Compile PRE-03 and verify the generated multipart and WAV with Python parsers."""
import argparse
from email import policy
from email.parser import BytesParser
import io
from pathlib import Path
import subprocess
import tempfile
import wave


def check_multipart(body):
    message = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: multipart/form-data; boundary=Zhiya_PRE-03\r\n\r\n" + body
    )
    assert not message.defects and message.is_multipart()
    parts = list(message.iter_parts())
    assert all(not part.defects and part.get_content_disposition() == "form-data" for part in parts)
    assert [part.get_param("name", header="content-disposition") for part in parts] == [
        "readingSessionId", "pageNumber", "revision", "file"
    ]
    assert [part.get_payload(decode=True) for part in parts[:3]] == [b"9007199254740991", b"2", b"0"]
    audio = parts[3]
    assert audio.get_filename() == "recording.wav" and audio.get_content_type() == "audio/wav"
    wav = audio.get_payload(decode=True)
    assert len(wav) == 320044 and len(body) < 400 * 1024
    with wave.open(io.BytesIO(wav), "rb") as reader:
        assert (reader.getnchannels(), reader.getsampwidth(), reader.getframerate(),
                reader.getnframes(), reader.getcomptype()) == (1, 2, 16000, 160000, "NONE")
        assert reader.readframes(160001) == bytes(range(256)) * 1250
    print("PASS Python multipart and WAV parsers, exact PCM payload")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    firmware = here.parents[1] / "firmware"
    components = firmware / "components"
    voice = components / "voice_session"
    audio = components / "board_audio"
    with tempfile.TemporaryDirectory(prefix="zhiya-voice-audio-") as work:
        build = Path(work)
        (build / "esp_err.h").write_text("typedef int esp_err_t;\n", encoding="ascii")
        exe = build / "voice_audio_test.exe"
        flags = ["-O2"]
        if args.sanitize:
            flags = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        includes = (build, voice / "include", audio, audio / "include", firmware / "main")
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", *flags,
                        *(f"-I{path}" for path in includes),
                        str(voice / "voice_audio_buffer.c"), str(voice / "voice_multipart.c"),
                        str(voice / "voice_session.c"), str(firmware / "main/demo_resource_gate.c"),
                        str(audio / "audio_pcm.c"), str(here / "voice_audio_test.c"),
                        "-o", str(exe), "-lm"], check=True)
        subprocess.run([str(exe)], check=True)
        check_multipart(subprocess.run([str(exe), "--emit"], check=True, capture_output=True).stdout)


if __name__ == "__main__":
    main()
