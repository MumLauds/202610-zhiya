"""Compile and run the isolated C H11-PRE scenarios with the pinned IDF libraries."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
COMPONENTS = HERE.parents[1] / "firmware/components"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--idf", type=Path, default=os.environ.get("IDF_PATH"))
    parser.add_argument("--wire-library", type=Path, help="Build the H11-INT loopback decoder library")
    parser.add_argument("--lvgl", type=Path, help="Also compile the JPEG probe using the pinned LVGL checkout")
    args = parser.parse_args()
    if not args.idf:
        parser.error("Pass the ESP-IDF v5.5.5 directory")
    idf = args.idf / "components"
    cjson = idf / "json/cJSON"
    mbed = idf / "mbedtls/mbedtls"
    session = COMPONENTS / "device_session"
    api = COMPONENTS / "device_api"
    with tempfile.TemporaryDirectory(prefix="zhiya-h11-") as path:
        work = Path(path)
        (work / "sha_config.h").write_text("#define MBEDTLS_SHA256_C\n#define MBEDTLS_PLATFORM_C\n", encoding="ascii")
        exe = args.wire_library or work / "session_test.exe"
        driver = "session_wire_probe.c" if args.wire_library else "session_test.c"
        jpeg = []
        if args.lvgl:
            if not args.wire_library:
                parser.error("--lvgl requires --wire-library")
            tjpgd = args.lvgl / "src/libs/tjpgd"
            decoder = work / "tjpgd.o"
            flags = ["-DLV_CONF_SKIP", "-DLV_USE_TJPGD=1"]
            subprocess.run([args.cc, "-std=c11", *flags, "-c", str(tjpgd / "tjpgd.c"), "-o", str(decoder)],
                           check=True)
            media = COMPONENTS.parent / "media_player"
            jpeg = [*flags, "-DZHIYA_WIRE_JPEG=1", f"-I{tjpgd}", f"-I{media}", f"-I{media / 'include'}",
                    str(media / "media_jpeg.c"), str(decoder)]
        compile_session = [
            args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1", "-finput-charset=UTF-8",
            '-DMBEDTLS_CONFIG_FILE="sha_config.h"',
            *[f"-I{include}" for include in (work, cjson, mbed / "include", mbed / "library",
                                            session / "include", api / "include")],
            str(cjson / "cJSON.c"), str(mbed / "library/sha256.c"), str(mbed / "library/platform_util.c"),
            str(api / "dto.c"), str(session / "assignment.c"), str(session / "pairing.c"),
            str(session / "session.c"),
        ]
        subprocess.run([
            *compile_session, str(HERE / driver),
            *jpeg,
            *(["-shared"] if args.wire_library else []), "-o", str(exe),
        ], check=True)
        if not args.wire_library:
            subprocess.run([str(exe)], check=True)
            # Run the production coordinator with a deterministic scheduler and IO.
            headers = {
                "esp_err.h": "typedef int esp_err_t;",
                "esp_heap_caps.h": "#define MALLOC_CAP_SPIRAM 1\n#define MALLOC_CAP_INTERNAL 2\n"
                                   "#define MALLOC_CAP_8BIT 4\nvoid *heap_caps_malloc(size_t, unsigned);",
                "esp_random.h": "void esp_fill_random(void *, size_t);",
                "esp_timer.h": "int64_t esp_timer_get_time(void);",
                "freertos/FreeRTOS.h": "typedef int portMUX_TYPE;\n#define portMUX_INITIALIZER_UNLOCKED 0\n"
                                       "#define taskENTER_CRITICAL(lock) ((void)(lock))\n"
                                       "#define taskEXIT_CRITICAL(lock) ((void)(lock))\n"
                                       "#define pdMS_TO_TICKS(ms) (ms)\n#define pdPASS 1",
                "freertos/task.h": "int xTaskCreate(void (*)(void *), const char *, unsigned, void *, int, void *);\n"
                                   "void vTaskDelay(unsigned);\n#define uxTaskGetStackHighWaterMark(task) 0U",
            }
            (work / "freertos").mkdir()
            for name, content in headers.items():
                (work / name).write_text("#pragma once\n" + content + "\n", encoding="ascii")
            firmware = COMPONENTS.parent
            navigation = work / "online_navigation_test.exe"
            subprocess.run([
                *compile_session, "-std=gnu11", "-DZHIYA_H13_PRODUCT=1", '-DZHIYA_H11_LAB_ORIGIN="https://192.168.1.2"',
                f"-I{firmware / 'main'}", f"-I{firmware / 'media_player/include'}",
                str(HERE / "online_navigation_test.c"), "-o", str(navigation),
            ], check=True)
            subprocess.run([str(navigation)], check=True)


if __name__ == "__main__":
    main()
