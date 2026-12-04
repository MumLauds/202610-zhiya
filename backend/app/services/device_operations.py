"""A7 isolated operational primitives. No auto-enable, no provider or raw credentials."""
import hashlib
import hmac
import logging
import sqlite3
import time
from contextlib import closing

from app.db.connection import connect
from app.services.device_auth import DeviceAuthError, DeviceConfig, authenticate_device, reconcile_device_gate
from app.services.device_pairing import settle, WINDOW_MS

logger = logging.getLogger("zhiya.devices")
# Candidate capacity for isolated demo only, pending load test and approval.
LIMITS = {"assignment":60, "media":30, "event":20}
SCOPES = {"assignment":"assignment:read","media":"media:image","event":"reading:page-change"}
GLOBAL_LIMIT = 1200


def reserve_request(config, authorization, cookies, operation):
    """A durable per-generation + global rate reservation before expensive work.
    Auth again in the authoritative event/reading transaction afterwards.
    """
    if operation not in LIMITS:
        raise ValueError("unknown device operation")
    with closing(connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        now=int(time.time()*1000)
        principal=authenticate_device(db,config,authorization=authorization,cookies=cookies,
                                      required_scope=SCOPES[operation],now_ms=now)
        digest=hmac.new(config.keys[0],("zhiya-device-usage-v1\0"+operation+"\0"+principal.generation).encode(),
                        hashlib.sha256).hexdigest()
        buckets=[("usage:global",GLOBAL_LIMIT),("usage:"+operation+":"+digest,LIMITS[operation])]
        db.execute("DELETE FROM device_pairing_rate_events WHERE occurred_at<=?",(now-WINDOW_MS,))
        for bucket,limit in buckets:
            if db.execute("SELECT COUNT(*) FROM device_pairing_rate_events WHERE bucket=?",(bucket,)).fetchone()[0]>=limit:
                raise DeviceAuthError(429,"RATE_LIMITED")
        db.executemany("INSERT INTO device_pairing_rate_events(bucket,occurred_at) VALUES (?,?)",
                       [(bucket,now) for bucket,_ in buckets])


def maintain_devices():
    """Idempotent cleanup, including disabled service. Never reopens the gate."""
    try:
        with closing(connect(timeout=0.2)) as db,db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='device_pairing_rate_events'").fetchone():
                return False
            now=int(time.time()*1000)
            reconcile_device_gate(db,DeviceConfig.from_env(),now)
            settle(db,now)
        return True
    except sqlite3.Error:
        logger.warning("device_maintenance_unavailable")
        return False
