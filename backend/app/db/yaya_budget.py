"""UTC-day admission across reading and extraction, under the caller's write transaction."""

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def group_schemas(db):
    manifest = os.getenv("YAYA_BUDGET_GROUP_FILE")
    if manifest is None:
        return ["main"], None
    # All active writers mount the same manifest and first ledger. Historical peers
    # can be mounted read-only. Never open a missing budget database in create mode.
    try:
        config = json.loads(Path(manifest).read_text(encoding="utf-8"))
        members = config["ledgers"]
        cap = config["daily_micros"]
        if type(cap) is not int or cap <= 0 or not isinstance(members, list) or not members:
            raise ValueError
        paths = [Path(name) for name in members]
        attached = {Path(row[2]).resolve(): row[1] for row in db.execute("PRAGMA database_list") if row[2]}
        main = next(path for path, alias in attached.items() if alias == "main")
        identities = [(p.stat().st_dev, p.stat().st_ino) for p in paths]
        if (not all(p.is_absolute() for p in paths) or len(set(identities)) != len(paths)
                or not any(p.samefile(main) for p in paths)):
            raise ValueError
        schemas = []
        for index, path in enumerate(paths):
            alias = "main" if path.samefile(main) else f"budget_peer_{index}"
            if alias != "main" and attached.get(path.resolve()) != alias:
                mode = "rw" if index == 0 else "ro"
                db.execute(f"ATTACH DATABASE ? AS {alias}", (path.as_uri() + "?mode=" + mode,))
            schemas.append(alias)
            if index == 0:
                # Obtain the common writer lock before observing ANY peer's usage.
                # The no-op UPDATE changes no rows. Commit/rollback releases the lock.
                db.execute(f"UPDATE {alias}.yaya_agent_calls SET lease_until=lease_until WHERE 0")
        return schemas, cap
    except (OSError, TypeError, KeyError, ValueError, StopIteration) as exc:
        raise sqlite3.OperationalError("shared Yaya budget unavailable") from exc


def admission(db, daily_micros, now_ms, ceiling):
    if not db.in_transaction:
        raise RuntimeError("budget admission requires a write transaction")
    schemas, cap = group_schemas(db)
    limit = min(daily_micros, cap) if cap is not None else daily_micros
    day = datetime.fromtimestamp(now_ms / 1000, timezone.utc).date().isoformat()
    start = now_ms - now_ms % 86_400_000
    total = ceiling
    for schema in schemas:
        reading, unknown_price = db.execute(f"""
            SELECT coalesce(sum(coalesce(settled_micros, ceiling_micros)),0), count(*) FILTER (WHERE priced=0)
            FROM {schema}.yaya_agent_calls WHERE day=?""", (day,)).fetchone()
        if unknown_price:
            return "DEPENDENCY_UNAVAILABLE", total, limit
        total += reading
        if db.execute(f"SELECT 1 FROM {schema}.sqlite_schema WHERE type='table' AND name='yaya_memory_events'").fetchone():
            columns = db.execute(f"PRAGMA {schema}.table_info(yaya_memory_events)").fetchall()
            amount = "coalesce(settled_micros,reserved_micros)" if any(c[1] == "settled_micros" for c in columns) else "reserved_micros"
            total += db.execute(f"""SELECT coalesce(sum({amount}),0) FROM {schema}.yaya_memory_events
                WHERE action='MODEL_DISPATCH' AND created_at>=? AND created_at<?""", (start, start+86_400_000)).fetchone()[0]
    return ("BUDGET_LIMIT" if total > limit else None), total, limit
