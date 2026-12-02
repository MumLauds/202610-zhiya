"""Standalone H13-PRE C tests. No ESP-IDF, hardware, network or provider."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    component = here.parents[1] / "firmware/components/voice_session"
    with tempfile.TemporaryDirectory(prefix="zhiya-voice-pre-") as work:
        exe = Path(work) / "voice_test.exe"
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2",
                        f"-I{component / 'include'}", str(component / "voice_session.c"),
                        str(here / "voice_test.c"), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
