"""Draft A2/A3 service tests against the actual repository schema, no network."""
import base64
import hashlib
import sqlite3
import time
import unittest
from pathlib import Path

from app.db.device_migration import migrate_devices
from app.services.device_auth import DeviceAuthError, DeviceConfig
from app.services.device_pairing import (
    enable_isolated_gate, issue_pairing, claim_pairing, pairing_status, cancel_pairing,
)
from app.services.device_reading import build_assignment

CONFIG=DeviceConfig(True,(b'a'*32,b'b'*32,b'c'*32))  # synthetic test-only keys
SECRET=bytes(range(32))
def b64(raw): return base64.urlsafe_b64encode(raw).decode().rstrip('=')
PROOF=b64(SECRET)
COMMITMENT=b64(hashlib.sha256(SECRET).digest())


class PairingDraftTests(unittest.TestCase):
    def setUp(self):
        self.now=int(time.time()*1000)
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript((Path(__file__).resolve().parents[2]/'database/schema.sql').read_text(encoding='utf-8'))
        migrate_devices(self.db)
        with self.db:
            self.db.execute("INSERT INTO accounts(id,account,password_hash,role,created_at) VALUES (1,'g','!','GUARDIAN',1),(2,'a','!','ADMIN',1),(3,'other','!','GUARDIAN',1)")
            self.db.execute("INSERT INTO auth_sessions(id,account_id,token_digest,expires_at,authenticated_at) VALUES (1,1,'w',?,?),(3,3,'other',?,?)",(self.now+2000000,self.now,self.now+2000000,self.now))
            self.db.execute("INSERT INTO child_profiles(id,guardian_id,age_band,preferred_minutes,created_at,updated_at) VALUES (1,1,'AGE_3_4',10,1,1)")
            self.db.execute("INSERT INTO storybooks(id,source_type,created_at) VALUES (1,'LIBRARY',1)")
            self.db.execute("""INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,age_min,age_max,license_note,status,reviewed_by_id,reviewed_at,created_at,branching)
                VALUES (1,1,1,'fixture','[]',3,4,'fixture','PUBLISHED',2,1,1,0)""")
            self.db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES (1,1,'fixture','fixture.jpg')")
            self.db.execute("INSERT INTO reading_sessions(id,profile_id,version_id,current_page_no,mode,status,revision,created_at,started_at) VALUES (1,1,1,1,'PARENT_CHILD','IN_PROGRESS',0,1,1)")
            self.db.execute("""INSERT INTO interaction_events(session_id,version_id,request_key,request_digest,response_json,page_no,event_type,result_status,revision_after,created_at)
                VALUES (1,1,NULL,'fixture','{}',1,'STARTED','SUCCESS',0,1)""")
        self.call(enable_isolated_gate,self.db,CONFIG)

    def call(self,fn,*args,**kwargs):
        # Model adapter's deliberate commit-on-expected-denial behavior.
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            try: return fn(*args,**kwargs)
            except DeviceAuthError as exc: result=exc
        raise result

    def issue(self,key='issue-1',device='installation-001',guardian=1,auth_session=1,now=None):
        return self.call(issue_pairing,self.db,CONFIG,guardian=guardian,auth_session=auth_session,now=self.now if now is None else now,
            body={'readingSessionId':1,'deviceId':device,'deviceCommitment':COMMITMENT,'clientRequestId':key})

    def claim(self,issued,proof=PROOF,device='installation-001',now=None,source='test-peer'):
        return self.call(claim_pairing,self.db,CONFIG,body={'deviceId':device,'pairingCode':issued['pairingCode'],'deviceProof':proof},
            source=source,now=self.now if now is None else now)

    def status(self):
        return self.call(pairing_status,self.db,CONFIG,guardian=1,session_id=1,now=self.now)['pairing']

    def expect(self,status,code,fn,*args,**kwargs):
        with self.assertRaises(DeviceAuthError) as exc: fn(*args,**kwargs)
        self.assertEqual((exc.exception.status,exc.exception.code),(status,code))

    def test_issue_claim_replay_and_no_raw_credentials(self):
        issued=self.issue()
        self.assertEqual(self.status()['status'],'PENDING')
        self.expect(409,'PAIRING_ALREADY_ISSUED',self.issue)
        self.expect(409,'IDEMPOTENCY_CONFLICT',self.issue,device='installation-002')
        claimed=self.claim(issued)
        self.assertEqual(self.status()['status'],'ACTIVE')
        self.expect(404,'RESOURCE_NOT_FOUND',self.claim,issued)
        row=self.db.execute('SELECT code_digest,token_digest FROM device_pairings').fetchone()
        self.assertIsNone(row[0])
        self.assertNotEqual(row[1],claimed['accessToken'])

    def test_scope_and_slot_conflict(self):
        self.expect(404,'RESOURCE_NOT_FOUND',self.issue,guardian=3,auth_session=3)
        issued=self.issue()
        self.expect(409,'PAIRING_CONFLICT',self.issue,key='another')
        self.expect(404,'RESOURCE_NOT_FOUND',self.call,cancel_pairing,self.db,CONFIG,guardian=3,auth_session=3,pairing_id=issued['pairingId'],now=self.now)
        self.call(cancel_pairing,self.db,CONFIG,guardian=1,auth_session=1,pairing_id=issued['pairingId'],now=self.now)
        self.call(cancel_pairing,self.db,CONFIG,guardian=1,auth_session=1,pairing_id=issued['pairingId'],now=self.now)
        self.expect(404,'RESOURCE_NOT_FOUND',self.claim,issued)
        self.assertNotEqual(self.issue(key='replacement')['pairingId'],issued['pairingId'])

    def test_bad_proof_counts_and_wrong_device_does_not_lock(self):
        issued=self.issue()
        wrong=b64(b'z'*32)
        self.expect(404,'RESOURCE_NOT_FOUND',self.claim,issued,proof=wrong,device='installation-002')
        self.assertEqual(self.db.execute('SELECT failed_attempts FROM device_pairings').fetchone()[0],0)
        for _ in range(5): self.expect(404,'RESOURCE_NOT_FOUND',self.claim,issued,proof=wrong)
        self.assertEqual(self.status()['status'],'REVOKED')
        self.expect(404,'RESOURCE_NOT_FOUND',self.claim,issued)
        self.issue(key='replacement')

    def test_rate_limit_commits_even_when_claim_denied(self):
        fake={'pairingCode':'00000000'}
        for _ in range(10): self.expect(404,'RESOURCE_NOT_FOUND',self.claim,fake)
        self.expect(429,'RATE_LIMITED',self.claim,fake)
        self.expect(404,'RESOURCE_NOT_FOUND',self.claim,fake,now=self.now+60000)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM device_pairing_rate_events').fetchone()[0],2)

    def test_zero_request_withdraw_restore(self):
        issued=self.issue(); self.claim(issued)
        with self.db:
            self.db.execute("UPDATE story_versions SET status='WITHDRAWN' WHERE id=1")
        with self.db:
            self.db.execute("UPDATE story_versions SET status='PUBLISHED' WHERE id=1")
        self.assertEqual(self.db.execute('SELECT status,token_digest FROM device_pairings').fetchone(),('REVOKED',None))
        self.assertEqual(self.status()['status'],'REVOKED')
        self.issue(key='replacement')

    def test_zero_request_logout(self):
        self.claim(self.issue())
        with self.db:
            self.db.execute('UPDATE auth_sessions SET revoked_at=? WHERE id=1',(self.now,))
        self.assertEqual(self.db.execute('SELECT status,token_digest FROM device_pairings').fetchone(),('REVOKED',None))

    def test_expired_pending_releases_slot(self):
        issued=self.issue()
        self.expect(404,'RESOURCE_NOT_FOUND',self.claim,issued,now=self.now+120000)
        self.assertEqual(self.db.execute('SELECT status FROM device_pairings').fetchone()[0],'EXPIRED')
        # Recent guardian authentication is still within the 5 minute bound.
        self.issue(key='replacement',now=self.now+120000)

    def test_assignment_narrow_projection(self):
        claimed=self.claim(self.issue())
        with self.db:
            self.db.execute('BEGIN')
            data=build_assignment(self.db, CONFIG, authorization=['Bearer '+claimed['accessToken']], cookies=[], now_ms=self.now)
        self.assertEqual(set(data),{'deviceId','readingSessionId','storybookId','storyVersionId','versionNumber','mode','status','expiresAt','currentPage','revision','page','capabilities','capabilityRevision','lastDeviceEvent'})
        self.assertEqual(data['capabilities'],{'ask':'UNAVAILABLE','asr':'UNAVAILABLE','tts':'UNAVAILABLE'})
        self.assertEqual(data['capabilityRevision'],0)
        self.assertIsNone(data['lastDeviceEvent'])


if __name__=='__main__': unittest.main()
