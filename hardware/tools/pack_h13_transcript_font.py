"""Generate a common-Chinese LVGL transcript subset from an operator-supplied licensed font.

Never downloads or copies a font into Git. Use a licensed Noto Sans SC source
and an installed lv_font_conv executable; generated output goes in the build
staging directory, not a tracked path. Review the source font's license.
"""
import argparse
from pathlib import Path
import subprocess


def symbols():
    # GB2312 first-level ideographs, plus punctuation for ASR transcripts.
    chars = set("，。？！；：、（）《》“”‘’…—·")
    for hi in range(0xB0, 0xD8):
        for lo in range(0xA1, 0xFF):
            try:
                chars.add(bytes((hi, lo)).decode("gb2312"))
            except UnicodeDecodeError:
                continue
    return "".join(sorted(chars))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--converter", nargs="+", default=["lv_font_conv"],
                        help="Converter executable, or node followed by its CLI JS path")
    args = parser.parse_args()
    font, out = args.font.resolve(), args.out.resolve()
    if not font.is_file() or out.name != "h13_transcript_font.c":
        parser.error("An existing licensed source font and h13_transcript_font.c output are required")
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([*args.converter, "--font", str(font), "--range", "0x20-0x7e",
                    "--symbols", symbols(), "--size", "24", "--bpp", "2",
                    "--format", "lvgl", "--lv-include", "lvgl.h", "--no-compress",
                    "--no-prefilter", "-o", str(out)], check=True)
    if not out.is_file() or "lv_font_t h13_transcript_font" not in out.read_text(encoding="utf-8"):
        raise RuntimeError("Generated font does not declare h13_transcript_font")
    print("Generated local transcript font:", out)


if __name__ == "__main__":
    main()
