"""Select a tiny Mock-only JPEG fixture from the existing H03/H05 catalog."""
import argparse
import re
from pathlib import Path

from pack_reader_demo import ROOT, book_key, checked_jpeg, indexed, prepare, write_if_changed


JPEG_LIMIT = 64 * 1024
TJPGD_SEGMENT_LIMIT = 512
SCAN_MARKER = re.compile(rb"\xff+([^\xff])")


def _check_tjpgd(data, width, height):
    """Check the baseline subset consumed by the firmware and ROM TJpgDec."""
    pos = 2  # checked_jpeg has already verified SOI and fully decoded with Pillow.
    quantizers, huffman = set(), set()
    quantizer_ids = None
    while pos + 4 <= len(data):
        marker = data[pos + 1]
        length = int.from_bytes(data[pos + 2 : pos + 4], "big")
        end = pos + 2 + length
        if data[pos] != 0xFF or length <= 2 or end > len(data):
            raise ValueError("invalid header segment")
        segment = data[pos + 4 : end]
        pos = end
        if marker == 0xC0:  # SOF0
            if (quantizer_ids is not None or len(segment) != 15 or segment[0] != 8 or
                int.from_bytes(segment[1:3], "big") != height or int.from_bytes(segment[3:5], "big") != width or
                segment[5] != 3 or
                segment[6::3] != b"\x01\x02\x03" or segment[7] not in (0x11, 0x21, 0x22) or
                segment[10::3] != b"\x11\x11"):
                raise ValueError("unsupported SOF0 components or sampling")
            quantizer_ids = set(segment[8::3])
        elif marker == 0xDB:  # DQT
            if len(segment) > TJPGD_SEGMENT_LIMIT or len(segment) % 65:
                raise ValueError("unsupported quantization table size")
            for table in segment[::65]:
                if table > 3 or table in quantizers:
                    raise ValueError("unsupported quantization table ID or precision")
                quantizers.add(table)
        elif marker == 0xC4:  # DHT
            if len(segment) > TJPGD_SEGMENT_LIMIT:
                raise ValueError("oversize Huffman segment")
            offset = 0
            while offset < len(segment):
                table = segment[offset]
                if len(segment) - offset < 17 or table not in (0x00, 0x01, 0x10, 0x11) or table in huffman:
                    raise ValueError("unsupported Huffman table")
                count = sum(segment[offset + 1 : offset + 17])
                offset += 17 + count
                if not 0 < count <= (256 if table & 0x10 else 12) or offset > len(segment):
                    raise ValueError("invalid Huffman table size")
                huffman.add(table)
        elif marker == 0xDA:  # SOS
            if (quantizer_ids is None or not quantizer_ids <= quantizers or len(huffman) != 4 or
                segment != b"\x03\x01\x00\x02\x11\x03\x11\x00\x3f\x00"):
                raise ValueError("unsupported scan components or table selectors")
            for match in SCAN_MARKER.finditer(data, pos):
                code = match[1][0]
                if code == 0xD9 and match.end() == len(data):
                    return
                if code != 0 and not 0xD0 <= code <= 0xD7:
                    break
            raise ValueError("expected one scan and EOI at end of file")
        elif marker == 0xDD:  # DRI
            if len(segment) != 2:
                raise ValueError("invalid restart interval")
        elif marker != 0xFE and not 0xE0 <= marker <= 0xEF:  # COM and APPn
            raise ValueError(f"unsupported JPEG marker 0x{marker:02x}")
    raise ValueError("missing complete JPEG scan")


def checked_media_jpeg(root, ref, manifest, directory):
    data, width, height = checked_jpeg(root, ref, manifest, directory, max_bytes=JPEG_LIMIT)
    try:
        _check_tjpgd(data, width, height)
    except ValueError as exc:
        raise ValueError(f"TJpgDec incompatible JPEG {ref['assetPath']}: {exc}") from exc
    return data, width, height


def pack(root, *, across_versions=False):
    selected, books, covers, pages, _ = prepare(root, 2)
    featured, other = (books[book_key(entry)] for entry in selected)
    inputs, entries = set(), []

    def page(book, number):
        asset = indexed(book["pages"], lambda item: item["pageNumber"])[number]
        entries.append((book, number, "PAGE", asset["localPageAsset"], pages[(*book_key(book), number)],
                        "hardware/assets/generated-pages"))

    def cover(role, name):
        entries.append((featured, 0, role, featured["localCover"][name], covers[(*book_key(featured), role)],
                        "hardware/assets/generated"))

    page(featured, 1)
    page(featured, 2)
    cover("DETAIL", "detail")
    cover("THUMBNAIL", "thumbnail")
    if across_versions:
        page(other, 1)

    catalog, slices = [], []
    bundle = bytearray()
    roles = {"PAGE": "PAGE", "DETAIL": "COVER_DETAIL", "THUMBNAIL": "COVER_THUMB"}
    for asset_id, (book, number, role, ref, manifest, directory) in enumerate(entries, start=1):
        version = book["storyVersionId"]
        if manifest["assetRole"] != role or manifest["storyVersionId"] != version or (
            role == "PAGE" and manifest["pageNumber"] != number
        ):
            raise ValueError(f"Selected Mock asset identity mismatch for version {version}, page {number}")
        jpeg, width, height = checked_media_jpeg(root, ref, manifest, directory)
        catalog.append(f"    {{{{{version}ULL, {number}, {asset_id}, MEDIA_PRE_{roles[role]}}}, {width}, {height}}},")
        slices.append(f"    {{{len(bundle)}, {len(jpeg)}}},")
        inputs.add((root / ref["assetPath"]).resolve())
        bundle.extend(jpeg)

    header = "\n".join([
        '#pragma once', '#include "media_pre.h"', '', 'static const media_pre_asset_t fixture_assets[] = {',
        *catalog, '};', 'static const struct { size_t offset, length; } fixture_slices[] = {',
        *slices, '};', '',
    ])
    return header, bytes(bundle), sorted(inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--across-versions", action="store_true")
    args = parser.parse_args()
    header, bundle, inputs = pack(args.root.resolve(), across_versions=args.across_versions)
    args.out.mkdir(parents=True, exist_ok=True)
    write_if_changed(args.out / "h12_fixture.h", header.encode())
    write_if_changed(args.out / "h12_fixture.bin", bundle)
    write_if_changed(args.out / "h12_inputs.txt", "\n".join(path.as_posix() for path in inputs).encode())
    print(f"H12-PRE fixture: {len(inputs)} approved JPEGs, {len(bundle)} B")


if __name__ == "__main__":
    main()
