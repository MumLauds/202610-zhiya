"""Build and run H12-PRE with the real LVGL 9.2 TJpgDec on the host."""
import argparse
import hashlib
import io
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIRMWARE = ROOT / "hardware/firmware"
sys.path.insert(0, str(ROOT / "hardware/tools"))
from pack_media_pre import checked_media_jpeg, pack


class PackCompatibilityTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="h12-pack-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "assets").mkdir()

    def check(self, jpeg):
        (self.root / "assets/demo.jpg").write_bytes(jpeg)
        asset = {
            "assetPath": "assets/demo.jpg", "assetRole": "PAGE", "devicePath": "demo.jpg",
            "format": "JPEG", "width": 40, "height": 30, "fileSize": len(jpeg),
            "sha256": hashlib.sha256(jpeg).hexdigest(),
        }
        return checked_media_jpeg(self.root, asset, asset, "assets")

    @staticmethod
    def jpeg(**options):
        data = io.BytesIO()
        Image.new("RGB", (40, 30), (24, 64, 128)).save(data, format="JPEG", **options)
        return data.getvalue()

    def test_supported_color_sampling(self):
        for sampling in (0, 1, 2):
            with self.subTest(sampling=sampling):
                jpeg = self.jpeg(subsampling=sampling)
                self.assertEqual(self.check(jpeg), (jpeg, 40, 30))

    def test_exact_and_oversize_compressed_bytes(self):
        jpeg = self.jpeg()
        for size in (64 * 1024, 64 * 1024 + 1):
            # Insert a legal comment before SOF; Pillow still decodes the image.
            length = size - len(jpeg) - 2
            padded = jpeg[:2] + b"\xff\xfe" + length.to_bytes(2, "big") + bytes(length - 2) + jpeg[2:]
            self.assertEqual(len(padded), size)
            if size == 64 * 1024:
                self.assertEqual(self.check(padded), (padded, 40, 30))
            else:
                with self.assertRaisesRegex(ValueError, "65536 bytes"):
                    self.check(padded)

    def test_rejects_rgb_component_ids_and_trailing_data(self):
        with self.assertRaisesRegex(ValueError, "SOF0 components or sampling"):
            self.check(self.jpeg(keep_rgb=True))
        with self.assertRaisesRegex(ValueError, "EOI at end"):
            self.check(self.jpeg() + b"extra bytes")

    def test_rejects_split_huffman_selectors(self):
        jpeg = bytearray(self.jpeg())
        pos = 2
        while jpeg[pos + 1] != 0xDA:
            if jpeg[pos + 1] == 0xC4 and jpeg[pos + 4] in (0x00, 0x01):
                jpeg[pos + 4] ^= 1  # Swap the DC table IDs without changing their symbols.
            pos += 2 + int.from_bytes(jpeg[pos + 2 : pos + 4], "big")
        for selector in (6, 8, 10):
            jpeg[pos + selector] ^= 0x10  # Point each component to the same DC table under its new ID.
        with self.assertRaisesRegex(ValueError, "scan components or table selectors"):
            self.check(bytes(jpeg))

    def test_rejects_repeated_tables_that_pillow_accepts(self):
        jpeg = self.jpeg()
        start = jpeg.index(b"\xff\xdb")
        length = int.from_bytes(jpeg[start + 2 : start + 4], "big")
        end = start + 2 + length
        with self.assertRaisesRegex(ValueError, "quantization table ID"):
            self.check(jpeg[:end] + jpeg[start:end] + jpeg[end:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--lvgl", type=Path, default=FIRMWARE / "managed_components/lvgl__lvgl")
    args = parser.parse_args()
    version_header = args.lvgl / "lv_version.h"
    if not version_header.is_file():
        parser.error("Pass the H06 LVGL 9.2.0 checkout with --lvgl or obtain it with an IDF build")
    version = dict(re.findall(r"#define\s+LVGL_VERSION_(MAJOR|MINOR|PATCH)\s+(\d+)",
                              version_header.read_text(encoding="utf-8")))
    if version != {"MAJOR": "9", "MINOR": "2", "PATCH": "0"}:
        parser.error("The host decoder must be from LVGL 9.2.0")

    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PackCompatibilityTest))
    if not result.wasSuccessful():
        return 1

    component = FIRMWARE / "media_player"
    tjpgd = args.lvgl / "src/libs/tjpgd"
    header, bundle, _ = pack(ROOT, across_versions=True)
    with tempfile.TemporaryDirectory(prefix="zhiya-h12-test-") as temporary:
        work = Path(temporary)
        (work / "h12_fixture.h").write_text(header, encoding="utf-8")
        (work / "h12_fixture.bin").write_bytes(bundle)
        decoder = work / "tjpgd.o"
        executable = work / "media_test.exe"
        flags = [args.cc, "-std=c11", "-O1", "-DLV_CONF_SKIP", "-DLV_USE_TJPGD=1"]
        subprocess.run([*flags, "-c", str(tjpgd / "tjpgd.c"), "-o", str(decoder)], check=True)
        subprocess.run([
            *flags, "-Wall", "-Wextra", "-Werror", "-I", str(tjpgd), "-I", str(work),
            "-I", str(component / "include"), str(component / "media_pre.c"),
            str(component / "media_jpeg.c"), str(HERE / "media_test.c"), str(decoder), "-o", str(executable),
        ], check=True)
        subprocess.run([str(executable), str(work / "h12_fixture.bin")], check=True)


if __name__ == "__main__":
    raise SystemExit(main())
