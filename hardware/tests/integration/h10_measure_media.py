"""Measure assignment and JPEG delivery on synthetic data through the in-process ASGI client."""
import hashlib
from io import BytesIO
import json
import logging
from pathlib import Path
from random import Random
from secrets import token_bytes
import statistics
import sys
import tempfile
from time import perf_counter
from contextlib import closing

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / name) for name in ("backend", "backend/tests")]
from PIL import Image
from pytest import MonkeyPatch
from test_device_a2_a3_integration import (
    ASSIGNMENT, MEDIA, claim_http, client, device_headers, seed_device_database,
)
from app.db.connection import connect
from app.services.device_auth import DeviceConfig, KEY_NAMES
from app.services.story_media import _pin_store_root


def main():
    with tempfile.TemporaryDirectory() as scratch, MonkeyPatch.context() as mp:
        config = DeviceConfig(True, tuple(token_bytes(32) for _ in KEY_NAMES))
        now = seed_device_database(Path(scratch), mp, config)
        pixels = Random(20).randbytes(3000 * 2000 * 3)
        source = BytesIO()
        Image.frombytes("RGB", (3000, 2000), pixels).save(source, "JPEG", quality=88)
        raw = source.getvalue()
        name = hashlib.sha256(raw).hexdigest() + ".jpg"
        path = _pin_store_root() / "blobs" / name
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        with closing(connect()) as db, db:
            db.execute("UPDATE story_versions SET approved_page_media_json=? WHERE id=1",
                       (json.dumps({"1": {"blob": name}}),))
        fixture = client.__wrapped__(now, mp)
        api = next(fixture)
        logging.getLogger("zhiya.http").setLevel(logging.WARNING)
        try:
            _, claimed = claim_http(api)
            headers = device_headers(claimed["accessToken"])
            first = api.get(ASSIGNMENT, headers=headers)
            assert first.status_code == 200
            key = first.json()["data"]["page"]["imageRef"]
            assert isinstance(key, str) and key
            timing = {}
            for label, url in (("assignment", ASSIGNMENT), ("media", MEDIA+key)):
                elapsed, bodies = [], []
                for _ in range(12):
                    start = perf_counter()
                    response = api.get(url, headers=headers)
                    elapsed.append(round((perf_counter()-start)*1000, 2))
                    assert response.status_code == 200
                    bodies.append(len(response.content))
                timing[label] = {"count": len(elapsed), "p50ms": round(statistics.median(elapsed), 2),
                                 "maxMs": max(elapsed), "bodyBytes": max(bodies)}
            assert response.headers["Content-Type"] == "image/jpeg"
            assert response.headers["Cache-Control"] == "private, no-store"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert 0 < len(response.content) <= 256 * 1024
            with Image.open(BytesIO(response.content)) as decoded:
                decoded.load()
                assert decoded.format == "JPEG" and decoded.mode == "RGB"
                assert decoded.size == (400, 267) and not decoded.info.get("progressive")
            print(json.dumps({"sourceBytes": len(raw), "sourceDimensions": [3000, 2000], **timing}))
        finally:
            try:
                next(fixture)
            except StopIteration:
                pass


if __name__ == '__main__':
    main()
