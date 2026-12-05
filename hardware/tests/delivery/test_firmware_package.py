"""Synthetic flash layout, copy integrity, and credential exclusion regressions."""
import hashlib
from pathlib import Path
import runpy
import shutil
import struct
import tempfile
from types import SimpleNamespace
import unittest

PACKAGE = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/firmware-package.py"))


class FirmwarePackageTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.build = self.root / "build"
        self.build.mkdir()
        for directory in ("bootloader", "partition_table"):
            (self.build / directory).mkdir()
        for name in ("bootloader/bootloader.bin", "zhiya_hardware.bin",
                     "zhiya_hardware.elf", "zhiya_hardware.map", "dependencies.lock"):
            (self.build / name).write_bytes(b"synthetic fixture")
        config = self.root / "sdkconfig"
        config.write_text('CONFIG_IDF_TARGET="esp32s3"\n', encoding="ascii")
        self.flash = self.build / "flash_args"
        self.flash.write_text("--flash_mode dio --flash_freq 80m --flash_size 16MB\n"
                              "0x0 bootloader/bootloader.bin\n0x10000 zhiya_hardware.bin\n"
                              "0x8000 partition_table/partition-table.bin\n", encoding="ascii")
        partition = struct.pack("<HBBII16sI", 0x50AA, 0, 0, 0x10000, 0x400000, b"factory", 0)
        checksum = b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(partition, usedforsecurity=False).digest()
        self.table = self.build / PACKAGE["TABLE"]
        self.table.write_bytes(partition + checksum)
        PACKAGE["write_metadata"](self.build / "project_description.json",
                                  dict(project_name="zhiya_hardware", target="esp32s3",
                                       git_revision="v5.5.5", config_file=str(config)))
        self.args = SimpleNamespace(build=self.build, mode="H02", commit="a" * 40,
                                    idf="ESP-IDF v5.5.5", ca=None)

    def test_copy_and_tamper(self):
        PACKAGE["record"](self.args)
        bundle = self.root / "bundle"
        PACKAGE["create"](self.build, bundle)
        copied = self.root / "copied"
        shutil.copytree(bundle, copied)
        self.assertEqual(PACKAGE["verify"](copied)["mode"], "H02")
        (copied / "zhiya_hardware.elf").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "integrity mismatch"):
            PACKAGE["verify"](copied)

    def test_reject_extra_files_and_mutated_build(self):
        PACKAGE["record"](self.args)
        bundle = self.root / "bundle"
        PACKAGE["create"](self.build, bundle)
        (bundle / "unapproved.log").touch()
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            PACKAGE["verify"](bundle)
        (self.build / "zhiya_hardware.map").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "changed since verification"):
            PACKAGE["create"](self.build, self.root / "new")

    def test_reject_overlap_missing_and_oversized(self):
        flash = self.flash.read_text(encoding="ascii")
        for changed in (flash.replace("0x10000", "0x8000"),
                        flash.replace("0x10000 zhiya_hardware.bin\n", ""),
                        flash.replace("zhiya_hardware.bin", "../zhiya_hardware.bin")):
            self.flash.write_text(changed, encoding="ascii")
            paths = {name: self.build / name for name in
                     ("flash_args", PACKAGE["BOOT"], PACKAGE["TABLE"], "zhiya_hardware.bin")}
            with self.assertRaises(ValueError):
                PACKAGE["check_flash"](paths, "zhiya_hardware.bin")
        self.flash.write_text(flash, encoding="ascii")
        with (self.build / "zhiya_hardware.bin").open("wb") as stream:
            stream.truncate(0x400001)
        with self.assertRaisesRegex(ValueError, "boundary"):
            PACKAGE["check_flash"](paths, "zhiya_hardware.bin")

    def test_reject_corrupt_partition_table(self):
        self.table.write_bytes(self.table.read_bytes()[:-1] + b"\0")
        with self.assertRaisesRegex(ValueError, "checksum"):
            PACKAGE["record"](self.args)

    def test_reject_credential_marker(self):
        config = self.root / "sdkconfig"
        config.write_bytes(b'CONFIG_ZHIYA_WIFI_PASSWORD="SYNTHETIC_VALUE"\n')
        with self.assertRaisesRegex(ValueError, "Sensitive content marker"):
            PACKAGE["record"](self.args)
        self.assertFalse((self.build / PACKAGE["RECEIPT"]).exists())
