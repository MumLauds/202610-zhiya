"""A1 pure SQLite tests; no network, real credentials, provider or production DB."""
import base64
import os
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from app.db.device_migration import migrate_devices
from app.services.device_auth import (
    DeviceAuthError, DeviceConfig, authenticate_device, decode32, device_code_digest,
    device_token_digest, disable_device_gate, recent_authentication, reconcile_device_gate,
    reset_after_restore, revoke_pairings, settle_expired_pairings,
)

NOW = 1000000
TOKEN = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip('=')
CONFIG = DeviceConfig(True, (b'a'*32,b'b'*32,b'c'*32))  # synthetic test keys only
ROTATED = DeviceConfig(True, (b'd'*32,b'e'*32,b'f'*32))


class DeviceA1Tests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        # Default is the real repository schema. Explicit override only for standalone draft check.
        path = Path(os.environ.get('ZHIYA_A1_TEST_SCHEMA', Path(__file__).resolve().parents[2] / 'database/schema.sql'))
        self.db.executescript(path.read_text(encoding='utf-8'))
        with self.db:
            self.db.execute("INSERT INTO accounts(id,account,password_hash,role,created_at) VALUES (1,'g','!', 'GUARDIAN',1),(2,'admin','!','ADMIN',1)")
            self.db.execute("INSERT INTO auth_sessions(id,account_id,token_digest,expires_at) VALUES (1,1,'web-digest',?)",(NOW+2000000,))
            self.db.execute("INSERT INTO child_profiles(id,guardian_id,age_band,preferred_minutes,created_at,updated_at) VALUES (1,1,'AGE_3_4',10,1,1)")
            self.db.execute("INSERT INTO storybooks(id,source_type,created_at) VALUES (1,'LIBRARY',1)")
            self.db.execute("""INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,age_min,age_max,license_note,status,reviewed_by_id,reviewed_at,created_at,branching)
                VALUES (1,1,1,'synthetic','[]',3,4,'fixture','PUBLISHED',2,1,1,0)""")
            self.db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES (1,1,'fixture','fixture.jpg')")
            self.db.execute("""INSERT INTO reading_sessions(id,profile_id,version_id,current_page_no,mode,status,revision,created_at,started_at)
                VALUES (1,1,1,1,'PARENT_CHILD','IN_PROGRESS',0,1,1)""")
        migrate_devices(self.db)

    def activate_fixture(self):
        # Test fixture ONLY: A1 has no public enable/claim path.
        with self.db:
            self.db.execute('UPDATE device_auth_state SET enabled=1,key_version=? WHERE id=1',(CONFIG.key_version,))
            self.db.execute("""INSERT INTO device_pairings(pairing_id,generation,guardian_id,issued_by_session_id,profile_id,session_id,version_id,device_id,commitment,code_digest,status,auth_epoch,created_at,code_expires_at)
                VALUES ('pairing-fixture-01','generation-fixture-01',1,1,1,1,1,'installation-001',?,?,'PENDING',0,?,?)""",(TOKEN,device_code_digest(CONFIG,'00001234'),NOW-1000,NOW+119000))
            self.db.execute("""UPDATE device_pairings SET status='ACTIVE',code_digest=NULL,token_digest=?,claimed_at=?,token_expires_at=?""",(device_token_digest(CONFIG,TOKEN),NOW,NOW+900000))

    def auth(self, config=CONFIG, now=NOW, authorization=None, cookies=(), scope='assignment:read'):
        self.db.execute('BEGIN')
        try:
            return authenticate_device(self.db,config,authorization=[f'Bearer {TOKEN}'] if authorization is None else authorization,cookies=cookies,required_scope=scope,now_ms=now)
        finally:
            self.db.rollback()

    def deny(self, **kwargs):
        with self.assertRaises(DeviceAuthError) as exc:
            self.auth(**kwargs)
        self.assertEqual(exc.exception.status,401)

    def test_migration_repeat_and_legacy_null(self):
        migrate_devices(self.db)
        self.assertEqual(self.db.execute('SELECT authenticated_at FROM auth_sessions WHERE id=1').fetchone(),(None,))
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.assertEqual(self.db.execute('SELECT enabled,auth_epoch FROM device_auth_state').fetchone(),(0,0))

    def test_recent_boundaries(self):
        for delta in (0,299999,300000): self.assertTrue(recent_authentication(NOW-delta,NOW))
        for val in (None,NOW+1,NOW-300001,True): self.assertFalse(recent_authentication(val,NOW))

    def test_canonical_encoding(self):
        self.assertEqual(decode32(TOKEN),bytes(range(32)))
        for val in (TOKEN+'=',TOKEN[:-1],TOKEN[:-1]+'9'):
            with self.assertRaises(ValueError): decode32(val)
        self.assertNotEqual(device_code_digest(CONFIG,'00001234'),device_code_digest(CONFIG,'00001235'))

    def test_default_disabled_and_missing_keys(self):
        self.deny(); self.activate_fixture(); self.deny(config=DeviceConfig())
        with patch.dict(os.environ,{'ZHIYA_DEVICE_API_ENABLED':'true'},clear=True):
            self.assertFalse(DeviceConfig.from_env().usable)
        self.assertNotIn(repr(CONFIG.keys[0]),repr(CONFIG))

    def test_auth_and_scope(self):
        self.activate_fixture(); self.assertEqual(self.auth().session_id,1)
        self.deny(cookies=['zhiya_session=x']); self.deny(authorization=[])
        self.deny(authorization=[f'Bearer {TOKEN}',f'Bearer {TOKEN}']); self.deny(authorization=['Bearer web-digest'])
        self.deny(now=NOW+900000); self.deny(now=NOW-1)
        with self.assertRaises(DeviceAuthError) as exc: self.auth(scope='reading:ask')
        self.assertEqual(exc.exception.status,403)

    def test_upstream_visibility(self):
        self.activate_fixture()
        with self.db: self.db.execute("UPDATE story_versions SET status='RETIRED'")
        self.assertEqual(self.auth().version_id,1)
        with self.db: self.db.execute("UPDATE story_versions SET status='WITHDRAWN'")
        self.deny()
        with self.db: self.db.execute("UPDATE auth_sessions SET revoked_at=?",(NOW,))
        self.deny()

    def test_terminal_and_no_reissue(self):
        self.activate_fixture()
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute('UPDATE device_pairings SET token_expires_at=token_expires_at-1')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE'); revoke_pairings(self.db,field='session_id',value=1,now_ms=NOW)
        self.deny()
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("UPDATE device_pairings SET status='PENDING'")

    def test_gate_disable_and_rotation(self):
        self.activate_fixture()
        with self.db:
            self.db.execute('BEGIN IMMEDIATE'); reconcile_device_gate(self.db,ROTATED,NOW)
        self.deny(); self.deny(config=ROTATED)
        self.assertEqual(self.db.execute('SELECT enabled,auth_epoch FROM device_auth_state').fetchone(),(0,1))
        with self.db:
            self.db.execute('BEGIN IMMEDIATE'); disable_device_gate(self.db,NOW)
        self.assertEqual(self.db.execute('SELECT auth_epoch FROM device_auth_state').fetchone(),(1,))

    def test_closed_gate_reconciles_stray_live_rows_even_with_usable_config(self):
        self.activate_fixture()
        with self.db:
            self.db.execute("UPDATE device_auth_state SET enabled=0 WHERE id=1")
        self.deny()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            reconcile_device_gate(self.db, CONFIG, NOW)
        self.assertEqual(self.db.execute("SELECT status,token_digest FROM device_pairings").fetchone(),
                         ("REVOKED", None))
        self.assertEqual(self.db.execute("SELECT enabled,auth_epoch FROM device_auth_state").fetchone(), (0, 1))
        with self.db:
            self.db.execute("UPDATE device_auth_state SET enabled=1 WHERE id=1")
        self.deny()

    def test_auth_rejects_changed_family_and_epoch(self):
        self.activate_fixture()
        with self.db:
            self.db.execute("INSERT INTO accounts(id,account,password_hash,role,created_at) "
                            "VALUES (3,'other-guardian','fixture','GUARDIAN',1)")
            self.db.execute("UPDATE auth_sessions SET account_id=3 WHERE id=1")
        self.deny()
        with self.db:
            self.db.execute("UPDATE auth_sessions SET account_id=1 WHERE id=1")
            self.db.execute("UPDATE device_auth_state SET auth_epoch=1 WHERE id=1")
        self.deny()

    def test_slots_serialize_across_two_connections(self):
        for slot in ("session", "installation"):
            with self.subTest(slot=slot), TemporaryDirectory() as folder:
                path = Path(folder) / "competition.sqlite3"
                with closing(sqlite3.connect(path)) as target:
                    self.db.backup(target)
                    with target:
                        target.execute("INSERT INTO reading_sessions "
                                       "(id,profile_id,version_id,current_page_no,mode,status,revision,created_at,started_at) "
                                       "VALUES (2,1,1,1,'PARENT_CHILD','IN_PROGRESS',0,1,1)")
                barrier = Barrier(2, timeout=10)

                def insert(index):
                    with closing(sqlite3.connect(path, timeout=5)) as connection:
                        connection.execute("PRAGMA foreign_keys=ON")
                        barrier.wait()
                        try:
                            with connection:
                                connection.execute("BEGIN IMMEDIATE")
                                connection.execute(
                                    """INSERT INTO device_pairings
                                       (pairing_id,generation,guardian_id,issued_by_session_id,profile_id,session_id,
                                        version_id,device_id,commitment,code_digest,status,auth_epoch,created_at,code_expires_at)
                                       VALUES (?,?,1,1,1,?,1,?,?,?,'PENDING',0,?,?)""",
                                    (f"pairing-fixture-{index}", f"generation-fixture-{index}",
                                     1 if slot == "session" else index, f"installation-{index if slot == 'session' else 1:03}",
                                     TOKEN, device_code_digest(CONFIG, f"{index:08}"), NOW, NOW + 120_000),
                                )
                        except sqlite3.IntegrityError as error:
                            return str(error)
                    return "committed"

                with ThreadPoolExecutor(max_workers=2) as workers:
                    results = list(workers.map(insert, (1, 2)))
                column = "session_id" if slot == "session" else "device_id"
                self.assertCountEqual(results, ["committed", f"UNIQUE constraint failed: device_pairings.{column}"])
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM device_pairings").fetchone(), (1,))

    def test_restore_rejects_old_keys_and_never_enables(self):
        self.activate_fixture()
        with closing(sqlite3.connect(":memory:")) as restored:
            self.db.backup(restored)
            restored.execute("PRAGMA foreign_keys=ON")
            with self.assertRaises(DeviceAuthError), restored:
                restored.execute("BEGIN IMMEDIATE")
                reset_after_restore(restored, CONFIG, NOW)
            with restored:
                restored.execute("BEGIN IMMEDIATE")
                reset_after_restore(restored, ROTATED, NOW)
            with restored:
                restored.execute("BEGIN")
                for config in (CONFIG, ROTATED):
                    with self.assertRaises(DeviceAuthError) as failure:
                        authenticate_device(restored, config, authorization=[f"Bearer {TOKEN}"], cookies=[],
                                            required_scope="assignment:read", now_ms=NOW)
                    self.assertEqual(failure.exception.status, 401)
            self.assertEqual(restored.execute(
                "SELECT enabled,auth_epoch,key_version FROM device_auth_state").fetchone(),
                (0, 1, ROTATED.key_version))
            self.assertEqual(restored.execute(
                "SELECT status,terminal_reason FROM device_pairings").fetchone(), ("REVOKED", "RESTORED"))
            self.assertEqual(restored.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.auth().session_id, 1)

    def test_expiry_releases_slot_and_delete_cascades(self):
        self.activate_fixture()
        with self.db:
            self.db.execute('BEGIN IMMEDIATE'); self.assertEqual(settle_expired_pairings(self.db,NOW+900000),1)
        self.assertEqual(self.db.execute('SELECT status,token_digest FROM device_pairings').fetchone(),('EXPIRED',None))
        with self.db: self.db.execute('DELETE FROM reading_sessions WHERE id=1')
        self.assertEqual(self.db.execute('SELECT count(*) FROM device_pairings').fetchone(),(0,))

    def test_migration_rollback(self):
        other=sqlite3.connect(':memory:'); self.addCleanup(other.close)
        other.execute('PRAGMA foreign_keys=ON')
        other.executescript('CREATE TABLE auth_sessions(id INTEGER PRIMARY KEY); CREATE TABLE device_pairings(bad INTEGER);')
        with self.assertRaises(sqlite3.Error): migrate_devices(other)
        self.assertEqual([r[1] for r in other.execute('PRAGMA table_info(auth_sessions)')],['id'])
        self.assertIsNone(other.execute("SELECT name FROM sqlite_schema WHERE name='device_auth_state'").fetchone())


if __name__ == '__main__': unittest.main()
