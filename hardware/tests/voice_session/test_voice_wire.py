"""Compile the B6a host-only wire adapter using the existing pinned JSON parser."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
COMP = HERE.parents[1] / "firmware/components"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--idf", type=Path, default=os.environ.get("IDF_PATH"))
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if not args.idf:
        parser.error("Pass the ESP-IDF v5.5.5 checkout")
    cjson = args.idf / "components/json/cJSON"
    voice, audio, api = (COMP / name for name in ("voice_session", "board_audio", "device_api"))
    with tempfile.TemporaryDirectory(prefix="zhiya-voice-wire-") as tmp:
        work = Path(tmp)
        (work / "esp_err.h").write_text("typedef int esp_err_t;\n", encoding="ascii")
        exe = work / "voice_wire_test.exe"
        flags = ["-O2"]
        if args.sanitize:
            flags = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-finput-charset=UTF-8", *flags,
                        *(f"-I{p}" for p in (work, cjson, voice / "include", audio, audio / "include", api / "include")),
                        str(cjson / "cJSON.c"), str(api / "dto.c"), str(audio / "audio_pcm.c"),
                        *(str(voice / p) for p in ("voice_audio_buffer.c", "voice_multipart.c", "voice_wire_plan.c", "voice_wire_decode.c", "voice_wire_send.c", "voice_wire_request.c")),
                        str(HERE / "voice_wire_test.c"), "-o", str(exe), "-lm"], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
