"""One explicit provider probe per database per hour, including interrupted attempts."""
import asyncio
import hashlib
import json
import time

import httpx

from app.services.image_generation import IMAGE_GENERATION_SECONDS, ImageGenerationError, _generate_page
from app.services.story_media import GeneratedImageDecodeError, generated_image_type

PROBE_INTERVAL = 3600


def config_hash(settings):
    return hashlib.sha256(json.dumps([settings.endpoint, settings.model, settings.api_key]).encode()).hexdigest()


def latest_status(db, settings):
    if settings is None:
        return "NOT_CONFIGURED"
    row = db.execute("SELECT status FROM illustration_probe WHERE id=1 AND config_hash=? AND started_at>?",
                     (config_hash(settings), int(time.time()) - PROBE_INTERVAL)).fetchone()
    return row[0] if row else "CONFIGURED"


def reserve(db, settings, now):
    return db.execute("""INSERT INTO illustration_probe VALUES(1,?,?,'CONFIGURED')
        ON CONFLICT(id) DO UPDATE SET config_hash=excluded.config_hash,started_at=excluded.started_at,status='CONFIGURED'
        WHERE illustration_probe.started_at<=?""", (config_hash(settings), now, now - PROBE_INTERVAL)).rowcount == 1


async def run_probe(settings):
    try:
        async with asyncio.timeout(IMAGE_GENERATION_SECONDS):
            async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=IMAGE_GENERATION_SECONDS) as client:
                image = await _generate_page(client, settings, "儿童水彩画。", "晨光下草地中央放着一只蓝篮子", {}, {})
            await asyncio.to_thread(generated_image_type, image)
        return "AVAILABLE"
    except (ImageGenerationError, GeneratedImageDecodeError, TimeoutError):
        return "UNAVAILABLE"
