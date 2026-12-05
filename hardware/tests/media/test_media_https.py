"""Host checks for PRE2-02 adapter and private TLS fixture routes."""
import argparse
import http.client
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FW = ROOT / "hardware/firmware"
sys.path.insert(0, str(ROOT / "hardware/tools"))
sys.path.insert(0, str(ROOT / "hardware/tests/network"))
from pack_media_https import PREFIX, catalog
from mock_lab import H12_FAULT_DELAY_SECONDS, LabServer, issue_credentials


class MediaLabTest(unittest.TestCase):
    def test_targeted_partial_body(self):
        _, routes, _ = catalog(ROOT)
        first = next(path for path in routes if path.split("/")[-3] == "1")
        second = next(path for path in routes if path.split("/")[-3] == "2")
        with tempfile.TemporaryDirectory() as temp:
            ca, cert, key = issue_credentials(Path(temp) / "tls", "h12.test", "127.0.0.1")
            with self.assertRaises(ValueError):
                LabServer("127.0.0.1", 0, cert, key, h12_media=True, h12_fault_page=1)
            with self.assertRaises(ValueError):
                LabServer("127.0.0.1", 0, cert, key, h12_media=True,
                          h12_fault="H12_SLOW_BODY", h12_fault_page=2**32 - 1)
            with LabServer("127.0.0.1", 0, cert, key, h12_media=True,
                           h12_fault="H12_SLOW_BODY", h12_fault_page=1) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                context = ssl.create_default_context(cafile=str(ca))
                old = http.client.HTTPSConnection("127.0.0.1", server.server_port, context=context, timeout=5)
                new = http.client.HTTPSConnection("127.0.0.1", server.server_port, context=context, timeout=5)
                paused, resume = threading.Event(), threading.Event()

                def pause(_seconds):
                    paused.set()
                    resume.wait(10)

                # The next page must finish while page 1 remains paused.
                # Avoid a fragile wall-clock assertion based on TLS duration.
                with patch("mock_lab.sleep", side_effect=pause) as delay:
                    try:
                        old.request("GET", first)
                        response = old.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertEqual(int(response.getheader("Content-Length")), len(routes[first]))
                        split = min(1024, len(routes[first]) - 1)
                        self.assertEqual(response.read(split), routes[first][:split])
                        self.assertTrue(paused.wait(3))
                        response.close()
                        old.close()  # Abandon the old partially delivered request.
                        new.request("GET", second)
                        response = new.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.read(), routes[second])
                        self.assertEqual(H12_FAULT_DELAY_SECONDS, 4)
                        delay.assert_called_once_with(4)
                    finally:
                        resume.set()
                        old.close()
                        new.close()
                        server.shutdown()
                        thread.join()

    def test_catalog_and_tls_routes(self):
        header, routes, _ = catalog(ROOT)
        self.assertTrue(routes)
        self.assertEqual(header.count("MEDIA_PRE_"), len(routes))
        for path, image in routes.items():
            self.assertTrue(path.startswith(PREFIX))
            self.assertLessEqual(len(image), 65536)
            self.assertTrue(image.startswith(b"\xff\xd8"))
        with tempfile.TemporaryDirectory() as temp:
            ca, cert, key = issue_credentials(Path(temp) / "tls", "h12.test", "127.0.0.1")
            with LabServer("127.0.0.1", 0, cert, key, h12_media=True) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    context = ssl.create_default_context(cafile=str(ca))
                    def get(path, scenario=None):
                        conn = http.client.HTTPSConnection("127.0.0.1", server.server_port, context=context, timeout=5)
                        try:
                            conn.request("GET", path, headers={"X-Mock-Error": scenario} if scenario else {})
                            response = conn.getresponse()
                            return response.status, response.getheader("Content-Type"), response.read()
                        finally:
                            conn.close()
                    path = next(iter(routes))
                    for route, image in routes.items():
                        self.assertEqual(get(route), (200, "image/jpeg", image))
                    for invalid in (path + "?x=1", path + "/..", PREFIX + "2/999/1/0"):
                        self.assertEqual(get(invalid)[0], 404)
                    self.assertEqual(get(path, "H12_MISSING")[0], 404)
                    self.assertEqual(get(path, "H12_BAD_MIME")[1], "image/png")
                    with self.assertRaises(http.client.IncompleteRead):
                        get(path, "H12_TRUNCATED")
                finally:
                    server.shutdown()
                    thread.join()
            with self.assertRaises(ValueError):
                LabServer("127.0.0.1", 0, h12_media=True)
            with self.assertRaises(ValueError):
                LabServer("127.0.0.1", 0, h12_fault="H12_MISSING")


def check_owner_bridge(cc, temp):
    """Compile the actual product_media.c with small SDK/core test doubles."""
    temp = Path(temp)
    headers = {
        "esp_heap_caps.h": """
#pragma once
#include <stdlib.h>
#define MALLOC_CAP_SPIRAM 1U
#define MALLOC_CAP_INTERNAL 2U
#define MALLOC_CAP_8BIT 4U
static inline void *heap_caps_malloc(size_t n, unsigned caps) { (void)caps; return malloc(n); }
static inline void heap_caps_free(void *p) { free(p); }
""",
        "esp_log.h": "#pragma once\n#define ESP_LOGI(...) ((void)0)\n",
        "esp_timer.h": "#pragma once\n#include <stdint.h>\nstatic inline int64_t esp_timer_get_time(void) { return 0; }\n",
        "freertos/FreeRTOS.h": """
#pragma once
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(p) ((void)(p))
#define portEXIT_CRITICAL(p) ((void)(p))
""",
        "freertos/task.h": "#pragma once\n",
        "h12_https_assets.h": """
#pragma once
#include "media_pre.h"
static const media_pre_asset_t demo_media_assets[] = {
    {{2, 1, 1, MEDIA_PRE_PAGE}, 400, 300},
    {{2, 0, 2, MEDIA_PRE_COVER_DETAIL}, 400, 300},
};
""",
    }
    for name, content in headers.items():
        path = temp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    exe = temp / "product_media_owner.exe"
    subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-I", str(temp), "-I", str(FW / "main"),
                    "-I", str(FW / "media_player/include"),
                    str(FW / "main/product_media.c"), str(FW / "main/demo_mock.c"),
                    str(FW / "main/demo_resource_gate.c"),
                    str(HERE / "product_media_owner_test.c"), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        exe = Path(temp) / "media_https_adapter.exe"
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-I", str(FW / "main"), "-I", str(FW / "media_player/include"),
                        "-I", str(FW / "components/device_api/include"),
                        str(FW / "main/demo_media_https.c"), str(FW / "main/demo_mock.c"),
                        str(HERE / "media_https_adapter_test.c"), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
        online = Path(temp) / "h11_media.exe"
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-I", str(FW / "main"), "-I", str(FW / "media_player/include"),
                        "-I", str(FW / "components/device_api/include"),
                        "-I", str(FW / "components/device_session/include"),
                        str(FW / "main/h11_media.c"), str(FW / "main/demo_mock.c"),
                        str(HERE / "h11_media_test.c"), "-o", str(online)], check=True)
        subprocess.run([str(online)], check=True)
        check_owner_bridge(args.cc, temp)
        gate_exe = Path(temp) / "resource_gate.exe"
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-I", str(FW / "main"), str(FW / "main/demo_resource_gate.c"),
                        str(HERE / "resource_gate_test.c"), "-o", str(gate_exe)], check=True)
        subprocess.run([str(gate_exe)], check=True)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(MediaLabTest))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
