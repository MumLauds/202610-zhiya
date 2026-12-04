import unittest
from collections import deque
import threading
from h11_serial import SerialLab

class SerialParsingTests(unittest.TestCase):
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

if __name__=='__main__': unittest.main()
