"""Reference-checked cleanup of erased versions while all media writers are stopped."""

import hashlib
import json
import re
from pathlib import Path

from app.services.story_media import BLOB_NAME_RE, _pin_store_root


def _assets(pages, cover=None):
    if not isinstance(pages, dict):
        raise ValueError("invalid saved page media")
    blobs = set()
    for entry in [cover, *pages.values()]:
        if entry is None:
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("blob"), str) or not BLOB_NAME_RE.fullmatch(entry["blob"]):
            raise ValueError("unrecognized saved media entry")
        blobs.add(entry["blob"])
    return blobs


def _job_assets(saved):
    items = json.loads(saved)
    if not isinstance(items, list):
        raise ValueError("invalid generation checkpoint")
    return _assets(dict(enumerate(items)))


def remember_version_media(db, versions):
    db.execute("CREATE TABLE IF NOT EXISTS erased_media_versions(version_id INTEGER PRIMARY KEY) STRICT")
    db.execute("CREATE TABLE IF NOT EXISTS erased_media_blobs(blob TEXT PRIMARY KEY) STRICT")
    for version, saved in versions:
        db.execute("INSERT OR IGNORE INTO erased_media_versions VALUES (?)", (version,))
        db.executemany("INSERT OR IGNORE INTO erased_media_blobs VALUES (?)",
                       ((name,) for name in _assets(json.loads(saved or "{}"))))
        for (ref,) in db.execute("SELECT image_ref FROM story_pages WHERE version_id=? AND image_ref LIKE 'generated:%'", (version,)):
            blob = ref.removeprefix("generated:")
            if not BLOB_NAME_RE.fullmatch(blob):
                raise ValueError("invalid generated media reference")
            db.execute("INSERT OR IGNORE INTO erased_media_blobs VALUES (?)", (blob,))


def _plain(path: Path):
    if path.is_symlink() or path.is_junction() or path.resolve() != path:
        raise ValueError("indirect media path")
    return path


def sweep(db, db_path):
    """Called before single-worker HTTP startup or during offline restore, after replay."""
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='erased_media_versions'").fetchone():
        return 0
    if not db.execute("SELECT media_pending FROM erasure_replay_state WHERE singleton=1").fetchone()[0]:
        return 0
    targets = {r[0] for r in db.execute("SELECT version_id FROM erased_media_versions")}
    candidates = {r[0] for r in db.execute("SELECT blob FROM erased_media_blobs")}
    store = _plain(_pin_store_root(db_path))
    metas, blobs = _plain(store / "versions"), _plain(store / "blobs")
    bindings = _plain(store.with_name(store.name + ".bindings"))
    live = set()
    for version, saved in db.execute("SELECT id, approved_page_media_json FROM story_versions"):
        if version in targets:
            raise ValueError("an erased version identifier was reused")
        live.update(_assets(json.loads(saved or "{}")))
    live.update(r[0][len("generated:"):] for r in db.execute(
        "SELECT image_ref FROM story_pages WHERE image_ref LIKE 'generated:%'"))
    if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workshop_generation_jobs'").fetchone():
        for saved, in db.execute("SELECT images_json FROM workshop_generation_jobs"):
            live.update(_job_assets(saved))
    removals = []
    for path in metas.glob("*.json"):
        _plain(path)
        match = re.fullmatch(r"([1-9]\d*)(?:\.(?:draft|released|draft-seed))?\.json", path.name)
        if not match:
            raise ValueError("unknown version manifest")
        raw = path.read_bytes()
        binding = _plain(bindings / (path.stem + ".sha256"))
        if binding.exists() and binding.read_bytes() != hashlib.sha256(raw).hexdigest().encode("ascii"):
            raise ValueError("version binding mismatch")
        manifest = json.loads(raw)
        names = _assets(manifest["pages"], manifest["cover"])
        if int(match[1]) in targets:
            candidates.update(names)
            removals.extend([binding, path])
        else:
            live.update(names)
    for binding in bindings.glob("*.sha256"):
        _plain(binding)
        if not (metas / (binding.stem + ".json")).is_file():
            raise ValueError("version binding lacks its manifest")
    for name in candidates:
        if not BLOB_NAME_RE.fullmatch(name):
            raise ValueError("invalid cleanup candidate")
    # A provider can finish after a job was erased, leaving a verified blob with
    # no checkpoint. Only collect content-addressed files at this offline gate.
    if blobs.is_dir():
        for path in blobs.iterdir():
            _plain(path)
            if not BLOB_NAME_RE.fullmatch(path.name) or not path.is_file() or path.name in live:
                continue
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != path.name.partition(".")[0]:
                    raise ValueError("unverified orphan blob")
            candidates.add(path.name)
    dead = [_plain(blobs / name) for name in candidates - live]
    # A crash after unlinking a legacy manifest must retain its blob candidates for retry.
    db.executemany("INSERT OR IGNORE INTO erased_media_blobs VALUES (?)", ((name,) for name in candidates))
    db.commit()
    for path in removals + dead:
        path.unlink(missing_ok=True)
    db.execute("DELETE FROM erased_media_versions")
    db.execute("DELETE FROM erased_media_blobs")
    db.execute("UPDATE erasure_replay_state SET media_pending=0")
    db.commit()
    return len(dead)
