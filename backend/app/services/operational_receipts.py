"""Project only verified fields from operator-selected, read-only receipt directories."""
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

LIMIT = 1000
SHA = re.compile(r"[0-9a-f]{40}")


def utc(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.utcoffset() != timedelta(0):
        raise ValueError
    return date


def backup_fields(item):
    if (item.get("format") != "zhiya-backup-receipt-v1" or item.get("status") != "VERIFIED"
            or item.get("sqliteIntegrity") != "OK" or type(item.get("foreignKeyViolations")) is not int
            or item["foreignKeyViolations"] != 0 or type(item.get("mediaFiles")) is not int
            or not 0 <= item["mediaFiles"] <= 10**9 or not isinstance(item.get("snapshotId"), str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", item["snapshotId"])
            or utc(item["verifiedAt"]) < utc(item["capturedAt"])):
        raise ValueError
    return {key: item[key] for key in ("snapshotId", "capturedAt", "verifiedAt", "status", "mediaFiles")}


def deployment_fields(item):
    if (not all(isinstance(item.get(key), str) and SHA.fullmatch(item[key]) for key in ("revision", "previous"))
            or not isinstance(item.get("run"), str) or not re.fullmatch(r"[0-9]{1,20}-[0-9]{1,8}", item["run"])
            or not all(isinstance(item.get(key), str) and re.fullmatch(r"sha256:[0-9a-f]{64}", item[key])
                       for key in ("backend", "web"))):
        raise ValueError
    return {key: item[key] for key in ("revision", "previous", "run")}


def read_receipts(variable, *, backups):
    directory = os.environ.get(variable, "").strip()
    if not directory:
        return {"status": "NOT_CONNECTED", "items": [], "invalid": 0}
    rows, invalid, truncated = [], 0, False
    try:
        root = Path(directory)
        if not root.is_absolute():
            raise OSError
        with os.scandir(root) as entries:
            for index, entry in enumerate(entries):
                if index >= LIMIT:
                    truncated = True
                    break
                path = Path(entry.path)
                if entry.is_symlink():
                    continue
                if not backups and entry.is_dir(follow_symlinks=False) and SHA.fullmatch(entry.name):
                    path = path / "current.json"
                elif not entry.is_file(follow_symlinks=False) or not entry.name.endswith(".json"):
                    continue
                try:
                    if path.is_symlink() or not path.is_file():
                        continue
                    with path.open("rb") as stream:
                        content = stream.read(8193)
                    if len(content) > 8192:
                        raise ValueError
                    item = json.loads(content)
                    if not isinstance(item, dict):
                        raise ValueError
                    row = backup_fields(item) if backups else deployment_fields(item)
                    if not backups and path.parent != root and path.parent.name != row["revision"]:
                        raise ValueError
                    row["recordedAt"] = int(path.stat().st_mtime * 1000)
                    rows.append(row)
                except (OSError, ValueError, KeyError, TypeError, RecursionError):
                    invalid += 1
    except OSError:
        return {"status": "UNAVAILABLE", "items": [], "invalid": invalid}
    rows.sort(key=lambda r: (utc(r["verifiedAt"]).timestamp() if backups else r["recordedAt"],
                             r.get("snapshotId", r.get("run"))), reverse=True)
    return {"status": "AVAILABLE", "items": rows[:50], "invalid": invalid, "truncated": truncated or len(rows) > 50}
