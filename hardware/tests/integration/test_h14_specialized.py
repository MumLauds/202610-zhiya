import unittest
from h14_specialized import FaultControl, privacy_result, physical_result

class H14Tests(unittest.TestCase):
    def test_fault_control(self):
        f=FaultControl()
        self.assertFalse(f.assignment_blocked())
        f.set_assignment(True)
        self.assertTrue(f.assignment_blocked())
        self.assertEqual(f.denied_count(),1)
        f.arm_slow()
        self.assertTrue(f.consume_slow())
        self.assertFalse(f.consume_slow())
        self.assertTrue(f.started.is_set())
        f.finish_slow()
        self.assertTrue(f.finished.is_set())
        f.disarm()
        self.assertFalse(f.assignment_blocked())

    def test_privacy(self):
        b=(100,8100,0,200)
        self.assertEqual(privacy_result(b,(100,8100,8000,9200),2),'PASS')
        self.assertEqual(privacy_result(b,(100,8100,8101,9200),2),'FAIL')
        self.assertEqual(privacy_result(b,(100,8100,0,9200),2),'FAIL')
        self.assertEqual(privacy_result(b,(200,8200,8000,9200),2),'BLOCKED')
        self.assertEqual(privacy_result(b,(100,8100,8000,9200),0),'BLOCKED')
        self.assertEqual(privacy_result(b,(100,8200,8000,9200),2),'BLOCKED')

    def test_physical_bound(self):
        self.assertEqual(physical_result(7900,50,8000),'PASS')
        self.assertEqual(physical_result(7990,50,8000),'BLOCKED')
        self.assertEqual(physical_result(8100,50,8000),'FAIL')
        self.assertEqual(physical_result(float('nan'),50,8000),'BLOCKED')

if __name__=='__main__': unittest.main()
