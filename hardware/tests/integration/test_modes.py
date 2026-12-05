"""Reject incompatible CMake inputs before IDF changes a project or sdkconfig."""

import argparse
from pathlib import Path
import subprocess
import tempfile
import unittest


FIRMWARE = Path(__file__).resolve().parents[2] / "firmware"


class ModeTest(unittest.TestCase):
    cmake = "cmake"

    def rejects(self, message, *defines, project=FIRMWARE):
        with tempfile.TemporaryDirectory(prefix="zhiya-mode-") as build:
            result = subprocess.run(
                [self.cmake, "-S", str(project), "-B", build, *defines],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            )
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn(message, result.stdout)

    def test_product_ui_requires_combined(self):
        self.rejects("ZHIYA_PRODUCT_UI requires DEMO_COMBINED", "-DZHIYA_PRODUCT_UI=ON")

    def test_product_ui_toggle_requires_fresh_build(self):
        self.rejects("Product UI option changed", "-DZHIYA_MODE=DEMO_COMBINED",
                     "-DZHIYA_PRODUCT_UI=ON", "-DZHIYA_CONFIGURED_PRODUCT_UI=OFF")

    def test_h12_mock_requires_product_and_ca(self):
        for defines in (("-DZHIYA_H12_MOCK_MEDIA=ON",),
                        ("-DZHIYA_H12_MOCK_MEDIA=ON", "-DZHIYA_PRODUCT_UI=ON",
                         "-DZHIYA_MODE=DEMO_COMBINED")):
            with self.subTest(defines=defines):
                self.rejects("ZHIYA_H12_MOCK_MEDIA requires product UI and a public test CA", *defines)

    def test_h12_mock_requires_fresh_build(self):
        self.rejects("H12 Mock media option changed", "-DZHIYA_MODE=DEMO_COMBINED",
                     "-DZHIYA_PRODUCT_UI=ON", "-DZHIYA_H12_MOCK_MEDIA=ON",
                     "-DZHIYA_H08_DEMO_CA=test.pem", "-DZHIYA_CONFIGURED_H12_MOCK_MEDIA=OFF")

    def test_h11_requires_explicit_isolated_configuration(self):
        option = ("-DZHIYA_H11_ONLINE=ON",)
        product = ("-DZHIYA_MODE=DEMO_COMBINED", "-DZHIYA_PRODUCT_UI=ON", "-DZHIYA_H08_DEMO_CA=test.pem")
        self.rejects("H11 requires product UI and a public test CA", *option)
        self.rejects("H11 requires product UI and a public test CA",
                     *option, *product, "-DZHIYA_H12_MOCK_MEDIA=ON")
        for url in ("http://192.168.1.2", "https://203.0.113.2", "https://192.168.1.2/extra"):
            with self.subTest(url=url):
                self.rejects("H11 requires a fixed private IPv4 HTTPS origin",
                             *option, *product, f"-DZHIYA_H11_LAB_ORIGIN={url}")

    def test_unknown_mode(self):
        self.rejects("Unknown ZHIYA_MODE", "-DZHIYA_MODE=H99")

    def test_h13_product_requires_explicit_integrated_mode(self):
        self.rejects("H13 product integration requires adult demo, product UI and isolated H11 online",
                     "-DZHIYA_H13_PRODUCT=ON", "-DZHIYA_H13_ADULT_DEMO=ON", "-DZHIYA_PRODUCT_UI=ON")

    def test_h13_product_requires_fresh_build(self):
        self.rejects("H13 mode or origin changed", "-DZHIYA_H13_PRODUCT=ON", "-DZHIYA_H13_ADULT_DEMO=ON",
                     "-DZHIYA_PRODUCT_UI=ON", "-DZHIYA_H11_ONLINE=ON", "-DZHIYA_MODE=DEMO_COMBINED",
                     "-DZHIYA_H08_DEMO_CA=test.pem", "-DZHIYA_H13_DEMO_ORIGIN=https://192.168.1.2:8444",
                     "-DZHIYA_CONFIGURED_H13=ON;https://192.168.1.2:8444;OFF")

    def test_invalid_legacy_boolean(self):
        self.rejects("must be a boolean", "-DZHIYA_H06=maybe")

    def test_invalid_book_selection(self):
        self.rejects("must be 1 or 3", "-DZHIYA_H06=ON", "-DZHIYA_H06_BOOKS=2")

    def test_reader_and_audio_conflict(self):
        self.rejects("H06 and H07 legacy options conflict", "-DZHIYA_H06=ON",
                     "-DSDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.h07")

    def test_explicit_and_legacy_conflict(self):
        self.rejects("conflicts with the legacy", "-DZHIYA_MODE=H07", "-DZHIYA_H06=ON")

    def test_mode_change_requires_fresh_build(self):
        self.rejects("use fresh build and sdkconfig paths", "-DZHIYA_MODE=H06_SINGLE",
                     "-DZHIYA_CONFIGURED_MODE=H02")

    def test_ca_only_in_network_mode(self):
        self.rejects("requires DEMO_COMBINED", "-DZHIYA_H08_DEMO_CA=test.pem")

    def test_combined_cannot_inherit_legacy_h07_mode(self):
        self.rejects("conflicts with the legacy", "-DZHIYA_MODE=DEMO_COMBINED",
                     "-DSDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.h07")

    def test_h08_stays_standalone(self):
        self.rejects("only supports H08_DIAG", "-DZHIYA_MODE=H07",
                     project=FIRMWARE / "diagnostics/h08")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cmake", default="cmake")
    ModeTest.cmake = parser.parse_args().cmake
    unittest.main(argv=[__file__, "-v"])
