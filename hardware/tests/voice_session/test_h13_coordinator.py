"""Build the firmware coordinator with deterministic host owners and clock."""

import argparse
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FIRMWARE = HERE.parents[1] / "firmware"
COMPONENTS = FIRMWARE / "components"

SHIMS = {
    "esp_err.h": "#pragma once\ntypedef int esp_err_t;\n#define ESP_OK 0\n#define ESP_ERR_INVALID_STATE 1\n",
    "esp_heap_caps.h": ("#include <stddef.h>\n#define MALLOC_CAP_SPIRAM 1\n#define MALLOC_CAP_8BIT 2\n"
                        "void *heap_caps_malloc(size_t bytes, unsigned caps);\n"),
    "esp_timer.h": "#include <stdint.h>\nint64_t esp_timer_get_time(void);\n",
    "esp_random.h": "#include <stdint.h>\nuint32_t esp_random(void);\n",
    "board_4_3c_io.h": "#include <stdbool.h>\n#include \"esp_err.h\"\nesp_err_t board_4_3c_set_audio_amp(bool on);\n",
    "device_wifi.h": "#include <stdbool.h>\nbool device_wifi_clock_ready(void);\n",
    "freertos/FreeRTOS.h": ("typedef int portMUX_TYPE;\n#define portMUX_INITIALIZER_UNLOCKED 0\n"
                            "#define pdMS_TO_TICKS(ms) (ms)\n"),
    "freertos/task.h": ("#define taskENTER_CRITICAL(lock) ((void)(lock))\n"
                       "#define taskEXIT_CRITICAL(lock) ((void)(lock))\nvoid vTaskDelay(int ticks);\n"),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--idf", type=Path, required=True)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zhiya-h13-owners-") as directory:
        work = Path(directory)
        for name, content in SHIMS.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="ascii")
        json = args.idf / "components/json/cJSON"
        components = ("voice_session", "device_session", "device_api", "board_audio")
        sources = {
            "voice_session": ("voice_session", "voice_audio_buffer", "voice_bridge", "voice_multipart",
                              "voice_wire_plan", "voice_wire_send", "voice_wire_decode", "voice_wire_request"),
            "device_session": ("session", "pairing", "assignment"),
            "device_api": ("dto",),
            "board_audio": ("audio_pcm",),
        }
        target = work / "h13_coordinator.exe"
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O1", "-finput-charset=UTF-8",
                        f"-I{work}", f"-I{json}", f"-I{FIRMWARE / 'main'}",
                        *(f"-I{COMPONENTS / c / 'include'}" for c in components),
                        str(json / "cJSON.c"),
                        *(str(COMPONENTS / c / (name + ".c")) for c, names in sources.items() for name in names),
                        str(FIRMWARE / "main/demo_resource_gate.c"), str(FIRMWARE / "main/h13_voice.c"),
                        str(HERE / "h13_coordinator_test.c"), "-lm", "-o", str(target)], check=True)
        subprocess.run([str(target)], check=True)


if __name__ == "__main__":
    main()
