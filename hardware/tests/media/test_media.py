"""Build and run H12-PRE with the real LVGL 9.2 TJpgDec on the host."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIRMWARE = ROOT / "hardware/firmware"
sys.path.insert(0, str(ROOT / "hardware/tools"))
from pack_media_pre import pack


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
    main()
