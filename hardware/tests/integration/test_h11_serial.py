import unittest
from collections import deque
import threading
from h11_serial import SerialLab

class SerialParsingTests(unittest.TestCase):
    def test_join_wire_and_stop(self):
        lab=SerialLab.__new__(SerialLab)
        calls=[]
        stopped=['STOPPED', '0','0','0','ESP_OK','UNSYNCED']
        ready=['IP','-56','0','0','ESP_OK','SYNCED']
        def query(command,key,timeout=3):
            calls.append((command,key))
            return 'ESP_OK'
        lab.query=query
        lab.status=lambda:stopped
        lab.wait_wifi=lambda seconds:ready
        self.assertEqual(lab.join('test','password',ready),ready)
        self.assertEqual(calls,[('leave','leave'),('join\ntest\npassword','join')])
        with self.assertRaises(ValueError):
            lab.join('test\nclaim 12345678','password',ready)

    def test_allowlisted_samples(self):
        lab=SerialLab.__new__(SerialLab)
        lab.cv=threading.Condition()
        lab.reply={}
        lab.samples=deque(maxlen=100)
        lab._line('[H11] public_pair=ZYPAIR/1:example')
        lab._line('[H11] claim queued')
        lab._line('[H11 media] state=2 error=0 net_stack_free=1760 B')
        lab._line('secret 12345678')
        lab._line('I (1) reader_ui: H11 image attached width=314 height=236')
        self.assertEqual(lab.reply['pair'],'ZYPAIR/1:example')
        self.assertTrue(lab.reply['claim'])
        self.assertEqual([x['kind'] for x in lab.evidence()],['media','attach'])
        self.assertNotIn('12345678',str(lab.evidence()))
        self.assertNotIn('ZYPAIR',str(lab.evidence()))

    def test_timing_includes_assignment_ticket(self):
        lab=SerialLab.__new__(SerialLab)
        lab.cv=threading.Condition()
        lab.reply={}
        lab.samples=deque(maxlen=100)
        lab._line('[H11] assignment_started_ms=100 visible_until_ms=8100 lvgl_detached_ms=0 now_ms=200 assignment_ticket=7')
        self.assertEqual(lab.reply['timing'],['100','8100','0','200','7'])

    def test_first_join_does_not_leave_uninitialized_wifi(self):
        lab=SerialLab.__new__(SerialLab)
        calls=[]
        ready=['IP','-56','0','0','ESP_OK','SYNCED']
        def query(command,key,timeout=3):
            calls.append((command,key))
            return 'ESP_OK'
        lab.query=query
        lab.wait_wifi=lambda seconds:ready
        current=['UNCONFIGURED','0','0','0','ESP_OK','UNSYNCED']
        self.assertEqual(lab.join('test','password',current),ready)
        self.assertEqual(calls,[('join\ntest\npassword','join')])

if __name__=='__main__': unittest.main()
