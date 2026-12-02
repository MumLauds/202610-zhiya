"""Build an identical Mock-only allowlist for firmware and the opt-in TLS lab.

No image paths or production references are accepted from HTTP callers.
The existing two-page H12-PRE diagnostic pack remains unchanged.
"""
import argparse
from pathlib import Path

from pack_media_pre import checked_media_jpeg
from pack_reader_demo import ROOT, book_key, indexed, prepare, write_if_changed

PREFIX = "/__h12_mock/v1/assets/"
ROLES = {"PAGE": (0, "PAGE"), "DETAIL": (1, "COVER_DETAIL"), "THUMBNAIL": (2, "COVER_THUMB")}


def catalog(root):
    selected, books, covers, pages, _ = prepare(root, 1)
    book = books[book_key(selected[0])]
    identity = book_key(book)
    entries = []
    for number, page in sorted(indexed(book["pages"], lambda item: item["pageNumber"]).items()):
        entries.append((number, "PAGE", page["localPageAsset"], pages.get((*identity, number)),
                        "hardware/assets/generated-pages"))
    for role, field in (("DETAIL", "detail"), ("THUMBNAIL", "thumbnail")):
        entries.append((0, role, book["localCover"][field], covers.get((*identity, role)),
                        "hardware/assets/generated"))

    rows, routes, inputs = [], {}, set()
    for number, role, ref, manifest, directory in entries:
        if ref is None and manifest is None:
            continue  # A missing image remains a local placeholder, not a URL.
        if ref is None or manifest is None or manifest["assetRole"] != role or \
                book_key(manifest) != identity or (role == "PAGE" and manifest["pageNumber"] != number):
            raise ValueError("H12 HTTPS asset identity mismatch")
        data, width, height = checked_media_jpeg(root, ref, manifest, directory)
        asset_id = len(rows) + 1
        role_id, role_name = ROLES[role]
        version = identity[1]
        path = f"{PREFIX}{version}/{number}/{asset_id}/{role_id}"
        rows.append(f"    {{{{{version}ULL, {number}, {asset_id}, MEDIA_PRE_{role_name}}}, {width}, {height}}},")
        routes[path] = data
        inputs.add((root / ref["assetPath"]).resolve())
    if not rows or len(rows) > 144:
        raise ValueError("Invalid H12 HTTPS catalog size")
    header = "\n".join([
        '#pragma once', '#include "media_pre.h"', '',
        'static const media_pre_asset_t demo_media_assets[] = {', *rows, '};', '',
    ])
    return header, routes, sorted(inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    header, routes, inputs = catalog(args.root.resolve())
    args.out.mkdir(parents=True, exist_ok=True)
    write_if_changed(args.out / "h12_https_assets.h", header.encode("utf-8"))
    write_if_changed(args.out / "h12_https_inputs.txt", "\n".join(p.as_posix() for p in inputs).encode("utf-8"))
    print(f"H12 HTTPS Mock catalog: {len(routes)} approved assets")


if __name__ == "__main__":
    main()
