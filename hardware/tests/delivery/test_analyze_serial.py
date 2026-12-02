"""Synthetic serial text only; no board outcome is implied."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest

SERIAL = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/analyze-serial.py"))


class SerialEvidenceTest(unittest.TestCase):
    def test_boot_runtime_and_measurements(self):
        result = SERIAL["analyze"]([
            "ESP-ROM:esp32s3-20210327\n",
            "rst:0x1 (POWERON),boot:0x8\n",
            "I (29) boot: ESP-IDF v5.5.5 2nd stage bootloader\n",
            "I (455) app_init: ELF file SHA256: 39227257d...\n",
            "[H08] wifi=IP ip=192.168.2.4 RSSI=-22 clock=SYNCED\n",
            "\x1b[32mI (500) board: Internal heap bytes: free=82663 min=46408 largest=31744\x1b[0m\n",
            "I (501) board: PSRAM heap bytes: free=7374852 min=7374612 largest=7340032\n",
            "I (502) board: DMA heap bytes: free=74875 min=38620 largest=31744\n",
            "[H08] sys_evt_stack_low_water=1604 B\n",
            "I (510) reader_media: JPEG 400x300 33842 B decoded in 165000 us\n",
            "E (600) task_wdt: Task watchdog got triggered.\n",
            "Guru Meditation Error: Core 0 panic'ed\n",
            "Brownout detector was triggered\n",
            "Rebooting...\n",
            "ESP-ROM:esp32s3-20210327\n",
        ])
        for key, count in (("boot", 2), ("reset", 2), ("heap", 3), ("stack", 1), ("wifi", 1), ("sntp", 1),
                           ("jpeg", 1), ("idf", 1), ("elf_sha", 1), ("watchdog", 1),
                           ("guru_meditation", 1), ("brownout", 1)):
            self.assertEqual(result["observations"][key]["count"], count, key)
        self.assertEqual(result["business_acceptance"], "NOT_RUN")
        self.assertEqual(result["long_term_leak_test"], "NOT_RUN")
        self.assertEqual(result["events"][-1]["boot"], 2)

    def test_timeout_cancel_and_resource_are_distinct(self):
        result = SERIAL["analyze"]([
            "[H12 NET] version=1 page=6 status=0 cause=0 http=200 elapsed_ms=2043",
            "[H12 NET] version=1 page=6 status=11 cause=11 http=0 elapsed_ms=62 media_error=4",
            "[H12 NET] version=1 page=6 status=11 cause=11 http=200 elapsed_ms=2984 received=1024 media_error=3",
            "[H08] req=4 status=RESOURCE cause=RESOURCE http=0 elapsed_ms=0",
            "[H08] req=5 status=OUTCOME_UNKNOWN cause=CANCELED http=0 elapsed_ms=24",
            "I (510) panic: abort() was called",
        ])
        self.assertEqual(result["observations"]["cancel"]["count"], 2)
        self.assertEqual(result["observations"]["timeout"]["count"], 1)
        self.assertEqual(result["observations"]["resource"]["count"], 1)
        self.assertEqual(result["observations"]["panic"]["count"], 1)
        requests = [item for item in result["events"] if item["event"] == "request"]
        self.assertEqual([row["http"] for row in requests], [200, 0, 200, 0, 0])
        self.assertEqual(requests[0]["elapsed_ms"], 2043)
        self.assertEqual(requests[2]["status"], 11)
        self.assertEqual(requests[2]["media_error"], 3)

    def test_output_never_copies_unapproved_fields(self):
        source = [
            "join WiFiSecretExample\n",
            "claim 87261540\n",
            "Authorization: Bearer bearer-fixture-secret\n",
            "[H08] req=5 status=OK cause=OK http=200 elapsed_ms=24 request_id=private-id code=secret-code\n",
            "I (1) h11: state clear requested text=storybook-secret\n",
        ]
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "reports"
            result = SERIAL["analyze"](source)
            SERIAL["report"](out, result)
            self.assertEqual(json.loads((out / "serial-report.json").read_text(encoding="utf-8")), result)
            for report in out.iterdir():
                text = report.read_text(encoding="utf-8")
                for secret in ("87261540", "WiFiSecretExample", "bearer-fixture-secret",
                               "private-id", "secret-code", "storybook-secret"):
                    self.assertNotIn(secret, text)
        self.assertEqual(result["physical_screen"], "NOT_RUN")

    def test_empty_or_unrecognized_log(self):
        for stream in ([], ["status clear", "echo password"]):
            result = SERIAL["analyze"](stream)
            self.assertEqual(result["status"], "NOT_RUN")
            self.assertTrue(all(item["status"] == "NOT_RUN" for item in result["observations"].values()))
