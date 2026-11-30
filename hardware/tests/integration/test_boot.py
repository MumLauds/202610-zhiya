"""Run target-independent tests against the real board boot and mode entry point."""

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
    with tempfile.TemporaryDirectory(prefix="zhiya-boot-") as directory:
        work = Path(directory)
        for name in (
            "board_4_3c", "esp_chip_info", "esp_err", "esp_flash", "esp_log",
            "esp_psram", "esp_system", "lvgl",
        ):
            (work / f"{name}.h").write_text('#include "boot_stubs.h"\n', encoding="ascii")
        (work / "reader_core.h").write_text(
            "#include <stdint.h>\n"
            "typedef struct { uint32_t offset, size; uint16_t width, height; } reader_asset_t;\n",
            encoding="ascii",
        )
        for mode, ui, worker in (("H02", 2, 0), ("READER", 6, 6), ("AUDIO_DIAG", 7, 7), ("COMBINED", 6, 6)):
            output = work / f"boot-{mode}.exe"
            flags = [] if mode == "H02" else [f"-DZHIYA_{mode}_MODE=1"]
            if mode == "COMBINED":
                flags.append("-DZHIYA_READER_MODE=1")
            subprocess.run(
                [args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", *flags,
                 f"-DEXPECTED_UI={ui}", f"-DEXPECTED_WORKER={worker}",
                 "-I", str(work), "-I", str(HERE),
                 "-I", str(FIRMWARE / "components/board_audio/include"),
                 str(FIRMWARE / "main/board_boot.c"), str(FIRMWARE / "main/app_main.c"),
                 str(HERE / "boot_unit.c"), "-o", str(output)],
                check=True,
            )
            subprocess.run([str(output)], check=True)


if __name__ == "__main__":
    main()
