"""Capture or restore a private SQLite and story-media snapshot in a new directory."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backup import read_only

DATABASE = "data.sqlite3"
PINS = "." + DATABASE + ".media_pins"
BLOB = re.compile(r"[a-f0-9]{64}\.(png|jpg|webp)")
FORMAT = "zhiya-private-backup-v1"
RETENTION = timedelta(days=30)


def now():
    return datetime.now(timezone.utc).isoformat()


def snapshot_age(manifest):
    captured = datetime.fromisoformat(manifest["capturedAt"])
    if captured.tzinfo is None:
        raise ValueError("Missing snapshot timezone")
    age = datetime.now(timezone.utc) - captured
    if age < timedelta(0):
        raise ValueError("Snapshot time is in the future")
    return age


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require_unlinked(path):
    # Check the supplied components, before resolving would hide a linked ancestor.
    path = Path.cwd() / path
    if any(part.is_symlink() or part.is_junction() for part in (*path.parents, path)):
        raise ValueError("A configured backup path contains a linked component")


def entries(root):
    if root.is_symlink() or root.is_junction() or not root.is_dir():
        raise ValueError("Expected an ordinary private directory")
    for path in root.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ValueError("A source or snapshot contains a linked path")
        if not (path.is_file() or path.is_dir()):
            raise ValueError("A snapshot contains a special file")
        yield path


def copy_tree(source, target):
    target.mkdir()
    for item in entries(source):
        dest = target / item.relative_to(source)
        if item.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, dest)


def verify_payload(payload):
    hashes = {p.relative_to(payload).as_posix(): digest(p) for p in entries(payload) if p.is_file()}
    if not (payload / "media").is_dir():
        raise ValueError("Missing original media directory")
    with closing(read_only((payload / DATABASE).absolute())) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity verification failed")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("SQLite foreign key verification failed")
        references = []
        approved_versions = set()
        if "approved_page_media_json" in {col[1] for col in db.execute("PRAGMA table_info(story_versions)")}:
            approved = db.execute("""SELECT id, approved_page_media_json FROM story_versions
                                     WHERE approved_page_media_json IS NOT NULL""")
            for version_id, pages in approved:
                approved_versions.add(version_id)
                references.extend(entry for entry in json.loads(pages).values() if entry is not None)
        read_versions = db.execute("""SELECT DISTINCT v.id FROM reading_sessions s
            JOIN story_versions v ON v.id=s.version_id
            JOIN story_pages p ON p.version_id=v.id WHERE p.image_ref NOT IN ('','none')""")
        for (version_id,) in read_versions:
            if version_id in approved_versions:
                continue
            if not any(f"{PINS}/versions/{version_id}{suffix}.json" in hashes for suffix in ("", ".released")):
                raise ValueError("A previously read version lacks its original media manifest")
    for binding in (payload / (PINS + ".bindings")).glob("*.sha256"):
        manifest = f"{PINS}/versions/{binding.stem}.json"
        if hashes.get(manifest) != binding.read_text(encoding="ascii"):
            raise ValueError("Stored version binding differs from its media manifest")
    for manifest in (payload / PINS / "versions").glob("*.json"):
        version = json.loads(manifest.read_text(encoding="utf-8"))
        references.extend(entry for entry in [version["cover"], *version["pages"].values()] if entry is not None)
    for entry in references:
        blob = entry["blob"]
        if not BLOB.fullmatch(blob) or hashes.get(f"{PINS}/blobs/{blob}") != blob.split(".")[0]:
            raise ValueError("A referenced story image is missing or has changed")
    if not isinstance(json.loads((payload / "cover_mapping.json").read_text(encoding="utf-8")), list):
        raise ValueError("Invalid cover mapping")
    return hashes


def capture(database, media, mapping, destination):
    for path in (database, media, mapping, destination):
        require_unlinked(path)
    for source in (database, mapping):
        if not source.is_file():
            raise ValueError("Expected a regular source file")
    pin_root = database.with_name(f".{database.name}.media_pins")
    trees = [(media, "media"), (pin_root, PINS), (pin_root.with_name(pin_root.name + ".bindings"), PINS + ".bindings")]
    if any(destination.resolve().is_relative_to(source.resolve()) for source, _ in trees):
        raise ValueError("Backup destination is inside a source tree")
    destination.mkdir(parents=True, exist_ok=True)
    snapshot_id = uuid.uuid4().hex
    captured_at = now()
    final = destination / snapshot_id
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=destination) as tmp:
        bundle = Path(tmp) / "snapshot"
        payload = bundle / "payload"
        payload.mkdir(parents=True)
        with closing(read_only(database.absolute())) as src:
            generation = src.execute("PRAGMA data_version").fetchone()
            with closing(sqlite3.connect(payload / DATABASE)) as db:
                src.backup(db)
                db.execute("PRAGMA journal_mode=DELETE")
            for source, name in trees:
                if source == media or source.exists():
                    copy_tree(source, payload / name)
            shutil.copyfile(mapping, payload / "cover_mapping.json")
            if src.execute("PRAGMA data_version").fetchone() != generation:
                raise RuntimeError("Database changed during capture; retry from a consistent snapshot")
        files = verify_payload(payload)
        manifest = {"format": FORMAT, "snapshotId": snapshot_id, "capturedAt": captured_at, "files": files}
        (bundle / "manifest.json").write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        bundle.rename(final)
    return final


def restore(bundle, destination):
    require_unlinked(bundle / "manifest.json")
    require_unlinked(destination)
    if destination.exists():
        raise FileExistsError("Restore requires a new destination")
    if destination.resolve().is_relative_to(bundle.resolve()):
        raise ValueError("Restore destination is inside the backup")
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("format") != FORMAT or not re.fullmatch(r"[a-f0-9]{32}", manifest["snapshotId"]):
        raise ValueError("Unrecognized backup format")
    if snapshot_age(manifest) >= RETENTION:
        raise ValueError("Snapshot is outside the 30-day recovery window")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=destination.parent) as tmp:
        recovered = Path(tmp) / "payload"
        copy_tree(bundle / "payload", recovered)
        files = verify_payload(recovered)
        if files != manifest["files"]:
            raise ValueError("Restored files differ from the backup manifest")
        destination.mkdir()
        try:
            recovered.rename(destination / "payload")
        except OSError:
            destination.rmdir()
            raise
    return {"format": "zhiya-backup-receipt-v1", "snapshotId": manifest["snapshotId"],
            "capturedAt": manifest["capturedAt"], "verifiedAt": now(), "status": "VERIFIED",
            "sqliteIntegrity": "OK", "foreignKeyViolations": 0,
            "mediaFiles": sum(name.startswith(("media/", PINS + "/blobs/")) for name in files)}


def verified_backup(database, media, mapping, destination, receipts):
    require_unlinked(receipts)
    bundle = capture(database, media, mapping, destination)
    with tempfile.TemporaryDirectory(prefix=".verify-", dir=destination) as tmp:
        receipt = restore(bundle, Path(tmp) / "restored")
    receipts.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".receipt-", dir=receipts) as tmp:
        record = Path(tmp) / "receipt.json"
        record.write_text(json.dumps(receipt, sort_keys=True), encoding="utf-8")
        record.rename(receipts / (receipt["snapshotId"] + ".json"))
    return receipt


def is_expired_bundle(directory, entry):
    if entry.parent != directory or not re.fullmatch(r"[a-f0-9]{32}", entry.name):
        return False
    marker = entry / "manifest.json"
    require_unlinked(marker)
    if not entry.is_dir() or not marker.is_file():
        return False
    manifest = json.loads(marker.read_text(encoding="utf-8"))
    return (manifest.get("format") == FORMAT and manifest.get("snapshotId") == entry.name
            and snapshot_age(manifest) >= RETENTION)


def expired_bundles(directory):
    require_unlinked(directory)
    for entry in directory.iterdir():
        if is_expired_bundle(directory, entry):
            yield entry


def remove_expired_bundle(directory, entry):
    require_unlinked(directory)
    if shutil.rmtree.avoids_symlink_attacks:
        # Anchor removal to the checked private directory on platforms supporting dir_fd.
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if not is_expired_bundle(directory, entry) or not os.path.samestat(os.fstat(fd), directory.lstat()):
                raise ValueError("Expired snapshot or backup directory changed")
            shutil.rmtree(entry.name, dir_fd=fd)
        finally:
            os.close(fd)
    else:
        if not is_expired_bundle(directory, entry):
            raise ValueError("Expired snapshot changed")
        shutil.rmtree(entry)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("capture", "verified-backup"):
        take = commands.add_parser(command)
        for flag in ("database", "media", "mapping", "destination"):
            take.add_argument("--" + flag, required=True, type=Path)
        if command == "verified-backup":
            take.add_argument("--receipts", required=True, type=Path)
    recover = commands.add_parser("restore")
    recover.add_argument("--bundle", required=True, type=Path)
    recover.add_argument("--destination", required=True, type=Path)
    expire = commands.add_parser("expire")
    expire.add_argument("--directory", required=True, type=Path)
    expire.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.command == "capture":
        print(capture(args.database, args.media, args.mapping, args.destination))
    elif args.command == "verified-backup":
        print(json.dumps(verified_backup(args.database, args.media, args.mapping,
                                         args.destination, args.receipts), sort_keys=True))
    elif args.command == "restore":
        print(json.dumps(restore(args.bundle, args.destination), sort_keys=True))
    else:
        for bundle in expired_bundles(args.directory):
            if args.apply:
                remove_expired_bundle(args.directory, bundle)
            print(json.dumps({"snapshotId": bundle.name, "action": "EXPIRED" if args.apply else "ELIGIBLE"}))
