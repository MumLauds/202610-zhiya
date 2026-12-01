"""Initialize the independent journal or prepare an isolated verified restore for service."""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.db.connection import connect
from app.services import guardian_deletion as gd


def prepare_restore(candidate, manifest, receipt):
    candidate = candidate.absolute()
    manifest = json.loads(manifest.read_text("utf-8"))
    receipt = json.loads(receipt.read_text("utf-8"))
    sid = manifest.get("snapshotId", "")
    if (not re.fullmatch("[0-9a-f]{32}", sid) or manifest.get("format") != "zhiya-private-backup-v1"
            or receipt.get("format") != "zhiya-backup-receipt-v1" or receipt.get("snapshotId") != sid
            or receipt.get("status") != "VERIFIED" or receipt.get("sqliteIntegrity") != "OK"
            or receipt.get("foreignKeyViolations") != 0 or manifest.get("capturedAt") != receipt.get("capturedAt")):
        raise ValueError("a matching verified restore receipt is required")
    captured = datetime.fromisoformat(manifest["capturedAt"])
    if not captured.tzinfo or not 0 <= (datetime.now(timezone.utc) - captured).total_seconds() < gd.BACKUP_DAYS * gd.DAY:
        raise ValueError("backup outside project recovery window")
    if candidate != candidate.resolve() or candidate.name != "data.sqlite3" or not candidate.is_file():
        raise ValueError("expected a fresh restored data.sqlite3")
    with candidate.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != manifest["files"]["data.sqlite3"]:
            raise ValueError("candidate database differs from verified backup")
    if any(candidate.with_name(candidate.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("candidate has an active or unverified sidecar")
    os.environ["ZHIYA_DB_PATH"] = str(candidate)
    # Require a valid separate ledger even for a pre-enrollment backup.
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        count = gd.replay(db)
        db.commit()
        from app.services.erased_media import sweep
        sweep(db, candidate)
        if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("post-replay integrity failure")
    return {"snapshotId": sid, "status": "ERASURES_APPLIED", "removedFamilies": count}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("init-journal")
    restore = subs.add_parser("prepare-restore")
    for name in ("candidate", "manifest", "receipt"):
        restore.add_argument("--" + name, type=Path, required=True)
    expire = subs.add_parser("maintenance")
    expire.add_argument("--database", type=Path, required=True)
    expire.add_argument("--service-stopped", action="store_true", required=True)
    args = parser.parse_args()
    if args.action == "init-journal":
        print("ZHIYA_DELETION_LEDGER_ID=" + gd.initialize())
    elif args.action == "prepare-restore":
        print(json.dumps(prepare_restore(args.candidate, args.manifest, args.receipt)))
    else:
        os.environ["ZHIYA_DB_PATH"] = str(args.database.resolve(strict=True))
        gd.before_serving()
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            markers, audits = gd.expire_journal(db, int(time.time()))
        print(json.dumps({"expiredMarkers": markers, "expiredAuditReceipts": audits}))


if __name__ == "__main__":
    main()
