"""Prepare bounded real H06 artwork and LVGL font inputs for the host preview."""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
from pack_reader_demo import pack, prepare


def rgb565(image):
    output = bytearray()
    for red, green, blue in image.convert("RGB").getdata():
        value = ((red >> 3) << 11) | ((green >> 2) << 5) | (blue >> 3)
        output.extend(value.to_bytes(2, "little"))
    return output


def write_media(build, bundle, source):
    assets = re.findall(r"\{(\d+), (\d+), (\d+), (\d+)\}", source)
    for offset, length, width, height in [tuple(map(int, asset)) for asset in assets]:
        with Image.open(io.BytesIO(bundle[offset:offset + length])) as image:
            if image.size != (width, height):
                raise ValueError(f"Unexpected H06 image size: {image.size}")
            (build / f"cover-{offset}.565").write_bytes(rgb565(image))

    path = ROOT / "frontend/public/assets/mascot/yaya-reader.webp"
    with Image.open(path) as image:
        art = image.convert("RGBA")
        art = art.crop(art.getbbox())
        art.thumbnail((212, 248), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (212, 248), "#DDE8D6")
        canvas.paste(art, ((212 - art.width) // 2, (248 - art.height) // 2), art)
    (build / "mascot.565").write_bytes(rgb565(canvas))


def write_font(output, symbols, size, converter, ttf):
    if ttf is None:
        query = urlencode({"family": "Noto Sans SC:wght@500", "text": symbols})
        request = Request("https://fonts.googleapis.com/css2?" + query, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(request, timeout=25) as response:
            css = response.read().decode()
        matches = re.findall(r"url\((https://fonts\.gstatic\.com/[^)]+)\)\s+format\('truetype'\)", css)
        if len(matches) != 1:
            raise ValueError("Expected one Noto Sans SC TrueType subset")
        ttf = output.with_suffix(".ttf")
        with urlopen(matches[0], timeout=25) as response:
            ttf.write_bytes(response.read())
    print(f"Font source {ttf.name} SHA-256 {hashlib.sha256(ttf.read_bytes()).hexdigest()}")
    subprocess.run(
        ["node", str(converter), "--font", str(ttf), "--symbols", symbols, "--size", str(size),
         "--bpp", "2", "--format", "lvgl", "--lv-include", "lvgl.h", "--no-compress",
         "--no-prefilter", "-o", str(output)],
        check=True,
    )
    generated = output.read_text(encoding="utf-8")
    generated = generated.replace(str(ttf), ttf.name).replace(str(output), output.name)
    output.write_text(generated.rstrip("\n") + "\n", encoding="utf-8", newline="\n")


def check_font(path, symbols):
    generated = path.read_text(encoding="utf-8")
    glyphs = set(int(item, 16) for item in re.findall(r"/\* U\+([0-9A-Fa-f]+)", generated))
    if missing := {ord(char) for char in symbols} - glyphs:
        raise ValueError(f"Font {path.name} lacks: {''.join(chr(code) for code in sorted(missing))}")
    print(f"{path.name}: {len(glyphs)} glyphs; all {len(symbols)} required characters covered")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--books", type=int, choices=(1, 3), required=True)
    parser.add_argument("--converter", type=Path, help="also regenerate the LVGL fonts")
    parser.add_argument("--ttf", type=Path, help="optional local Noto Sans SC 500 with full coverage")
    args = parser.parse_args()
    build = args.out.resolve()
    build.mkdir(parents=True, exist_ok=True)
    source, bundle, _, _ = pack(ROOT, args.books)
    (build / "reader_demo.c").write_text(source, encoding="utf-8", newline="\n")
    write_media(build, bundle, source)

    tracked_art = ROOT / "hardware/assets/product-ui/yaya_welcome.rgb565"
    if (build / "mascot.565").read_bytes() != tracked_art.read_bytes():
        raise ValueError("Welcome artwork differs from the tracked firmware asset")
    _, _, catalog_glyphs, _ = pack(ROOT, 3)
    selection, _, _, _, _ = prepare(ROOT, 3)
    names = "".join(book["title"] for book in selection)
    summaries = "".join(book.get("summary") or "" for book in selection)
    ui = ROOT / "hardware/firmware/main"
    presentation = (ui / "product_ui.inc").read_text(encoding="utf-8")
    reader = (ui / "reader_ui.c").read_text(encoding="utf-8")
    headings = "".join(re.findall(r'"([^"\n]*)"', "\n".join(
        line for line in presentation.splitlines() if "title(" in line
    )))
    ascii_chars = "".join(chr(code) for code in range(32, 127))
    simulated_voice = "故事里有谁？我们一起看看这一页吧。"
    body_glyphs = "".join(
        sorted(set(ascii_chars + catalog_glyphs + names + summaries +
                   "".join(char for char in presentation + reader + simulated_voice if ord(char) >= 128)))
    )
    heading_glyphs = "".join(sorted(set(ascii_chars + names + headings)))
    for name, symbols, size in (("product_ui_font.c", body_glyphs, 24),
                                ("product_heading_font.c", heading_glyphs, 36)):
        if args.converter:
            write_font(build / name, symbols, size, args.converter, args.ttf)
        check_font((build if args.converter else ui) / name, symbols)


if __name__ == "__main__":
    main()
