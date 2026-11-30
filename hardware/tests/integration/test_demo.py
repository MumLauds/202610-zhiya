"""Exercise the real combined serial audio owner and Mock origin policy."""

import argparse
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
FIRMWARE = HERE.parents[1] / "firmware"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zhiya-demo-") as directory:
        work = Path(directory)
        (work / "freertos").mkdir()
        for name in ("board_4_3c", "board_4_3c_io", "esp_err", "freertos/queue", "freertos/task"):
            (work / f"{name}.h").write_text('#include "demo_stubs.h"\n', encoding="ascii")
        program = work / "demo_unit.exe"
        subprocess.run(
            [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(work),
             "-I", str(HERE), "-I", str(FIRMWARE / "main"),
             "-I", str(FIRMWARE / "components/board_audio/include"),
             str(FIRMWARE / "main/demo_mock.c"), str(FIRMWARE / "main/demo_audio.c"),
             str(HERE / "demo_unit.c"), "-o", str(program)],
            check=True,
        )
        subprocess.run([str(program)], check=True)


if __name__ == "__main__":
    main()
