"""Select a tiny Mock-only JPEG fixture from the existing H03/H05 catalog."""
import argparse
from pathlib import Path

from pack_reader_demo import ROOT, book_key, checked_jpeg, indexed, prepare, write_if_changed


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
        jpeg, width, height = checked_jpeg(root, ref, manifest, directory)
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
