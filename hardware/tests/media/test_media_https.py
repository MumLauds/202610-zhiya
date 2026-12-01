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

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FW = ROOT / "hardware/firmware"
sys.path.insert(0, str(ROOT / "hardware/tools"))
sys.path.insert(0, str(ROOT / "hardware/tests/network"))
from pack_media_https import PREFIX, catalog
from mock_lab import LabServer, issue_credentials


class MediaLabTest(unittest.TestCase):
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
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(MediaLabTest))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
