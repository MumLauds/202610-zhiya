"""Run inside the built, read-only API image with the reviewed media receipt on stdin."""
import hashlib
import json
import os
import sys
from pathlib import Path

from PIL import Image

from app.services.story_media import MEDIA_DIR_PREFIX, ensure_media_dependencies


def main():
    media_root, _ = ensure_media_dependencies()
    editions = Path("/app/data/seed/library_upgrades")
    receipt = json.load(sys.stdin)["books"]
    assert {file.stem for file in editions.glob("*.json")} == {book["key"] for book in receipt}
    count = 0
    size = 0
    for book in receipt:
        package = json.loads((editions / (book["key"] + ".json")).read_text("utf-8"))
        assert package["title"] == book["title"]
        references = [package["coverRef"], *[page["imageRef"] for page in package["pages"]]]
        for reference, expected in zip(references, book["mediaSha256"], strict=True):
            relative = Path(reference).relative_to(Path(*MEDIA_DIR_PREFIX))
            image = (media_root / relative).resolve(strict=True)
            assert image.is_relative_to(media_root) and not os.access(image, os.W_OK), reference
            with image.open("rb") as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == expected, reference
            with Image.open(image) as decoded:
                decoded.load()
                assert decoded.format == "PNG" and decoded.size == (1200, 900), reference
            count += 1
            size += image.stat().st_size
    print(f"Library image verified: uid={os.getuid()} root={media_root} editions={len(receipt)} images={count} bytes={size}")


if __name__ == "__main__":
    main()
