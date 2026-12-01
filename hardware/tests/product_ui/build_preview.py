"""Build, run, and capture the Windows LVGL 9.2.0 host prototype."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess

from PIL import Image

HERE = Path(__file__).resolve().parent
FIRMWARE = HERE.parents[1] / "firmware"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", required=True)
    parser.add_argument("--lvgl", type=Path, required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()

    lvgl = args.lvgl.resolve()
    version = (lvgl / "lv_version.h").read_text(encoding="utf-8")
    for key, number in (("MAJOR", 9), ("MINOR", 2), ("PATCH", 0)):
        if not re.search(rf"#define LVGL_VERSION_{key}\s+{number}\b", version):
            parser.error("Expected LVGL 9.2.0")

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    includes = out / "include"
    includes.mkdir(exist_ok=True)
    (includes / "esp_err.h").write_text(
        "#pragma once\ntypedef int esp_err_t;\n#define ESP_OK 0\n#define ESP_ERR_NO_MEM 257\n"
    )
    (includes / "board_4_3c.h").write_text(
        '#pragma once\n#include "esp_err.h"\n#include "lvgl.h"\nvoid board_4_3c_log_memory(void);\n'
    )
    (includes / "esp_log.h").write_text("#define ESP_LOGI(tag, ...) (void)(tag)\n")

    core = FIRMWARE / "components/reader_core"
    common = [args.cc, "-std=c11", "-O1", "-DLV_CONF_SKIP", "-D_WIN32_WINNT=0x0600",
              "-DZHIYA_PRODUCT_UI=1", "-DZHIYA_PRODUCT_HOST=1", "-finput-charset=UTF-8"]
    for folder in (lvgl, includes, core / "include", FIRMWARE / "main",
                   FIRMWARE / "components/board_audio/include"):
        common += ["-I", str(folder)]
    lv_sources = sorted((lvgl / "src").rglob("*.c"))
    shared = [core / "reader_core.c", FIRMWARE / "main/h06_reader_font.c"]
    assets = args.assets.resolve()
    application = [HERE / "preview.c", assets / "reader_demo.c", FIRMWARE / "main/product_ui_font.c",
                   FIRMWARE / "main/product_heading_font.c"]

    def compile_source(job):
        index, source = job
        obj = out / f"preview-{index}.o"
        subprocess.run(common + ["-c", str(source), "-o", str(obj)], check=True)
        return obj

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        objects = list(pool.map(compile_source, enumerate(lv_sources + shared + application)))
    response = out / "host-objects.rsp"
    response.write_text("\n".join(f'"{obj.as_posix()}"' for obj in objects), encoding="utf-8")
    executable = out / "zhiya-preview.exe"
    subprocess.run([args.cc, "@" + str(response), "-lgdi32", "-luser32", "-lm", "-o", str(executable)], check=True)

    if args.capture:
        directory = args.capture.resolve()
        directory.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(executable), str(assets), "--capture", str(directory)], check=True)
        for path in sorted(directory.glob("*.ppm")):
            with Image.open(path) as image:
                image.save(path.with_suffix(".png"))
            path.unlink()
    print(executable)


if __name__ == "__main__":
    main()
