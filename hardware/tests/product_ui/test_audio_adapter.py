"""Test the firmware touch-audio adapter with a deterministic H07 worker stub."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FIRMWARE = HERE.parents[1] / "firmware"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="zhiya-product-audio-") as directory:
        work = Path(directory)
        (work / "freertos").mkdir()
        (work / "esp_err.h").write_text(
            "#pragma once\ntypedef int esp_err_t;\n#define ESP_OK 0\n#define ESP_ERR_INVALID_STATE 1\n"
        )
        (work / "esp_log.h").write_text("#define ESP_LOGW(tag, ...) ((void)(tag))\n")
        (work / "freertos/FreeRTOS.h").write_text(
            "typedef int portMUX_TYPE;\n#define portMUX_INITIALIZER_UNLOCKED 0\n"
            "#define taskENTER_CRITICAL(lock) ((void)(lock))\n"
            "#define taskEXIT_CRITICAL(lock) ((void)(lock))\n"
        )
        exe = work / "product_audio_test.exe"
        owner = (FIRMWARE / "main/demo_audio.c").read_text(encoding="utf-8")
        release = re.search(r"static esp_err_t release_audio\([^{}]+\)\n\{.*?\n\}", owner, re.S).group()
        (work / "release_audio.h").write_text(release, encoding="utf-8")
        for mode in ("ZHIYA_H11_ONLINE", "ZHIYA_H12_MOCK_MEDIA", None):
            subprocess.run([
                args.cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-DZHIYA_PRODUCT_UI=1",
                *([f"-D{mode}=1"] if mode else []),
                "-I", str(work), "-I", str(FIRMWARE / "main"),
                "-I", str(FIRMWARE / "components/board_audio/include"),
                str(FIRMWARE / "main/product_device.c"), str(FIRMWARE / "main/demo_resource_gate.c"),
                str(HERE / "audio_adapter_test.c"), "-o", str(exe),
            ], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
