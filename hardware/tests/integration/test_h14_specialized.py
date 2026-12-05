import unittest
from types import SimpleNamespace
from unittest.mock import patch
from h14_specialized import FaultControl, privacy_result, physical_result, run_privacy, run_touch
from h14_video_evidence import privacy_video_result, evaluate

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
        b=(100,8100,0,200,7)
        self.assertEqual(privacy_result(b,(100,8100,8000,9200,7),2),'PASS')
        self.assertEqual(privacy_result(b,(100,8100,8101,9200,7),2),'FAIL')
        self.assertEqual(privacy_result(b,(100,8100,0,9200,7),2),'FAIL')
        self.assertEqual(privacy_result(b,(200,8200,8000,9200,7),2),'BLOCKED')
        self.assertEqual(privacy_result(b,(100,8100,8000,9200,7),0),'BLOCKED')
        self.assertEqual(privacy_result(b,(100,8200,8000,9200,7),2),'BLOCKED')
        self.assertEqual(privacy_result(b,(100,8100,8000,9200,8),2),'BLOCKED')
        self.assertEqual(privacy_result((100,8100,0,200,0),(100,8100,8000,9200,0),2),'BLOCKED')

    def test_physical_bound(self):
        self.assertEqual(physical_result(7900,50,8000),'PASS')
        self.assertEqual(physical_result(7990,50,8000),'BLOCKED')
        self.assertEqual(physical_result(8100,50,8000),'FAIL')
        self.assertEqual(physical_result(float('nan'),50,8000),'BLOCKED')

    def test_video_lower_bound(self):
        self.assertEqual(privacy_video_result(1000,900,50),'PASS')
        self.assertEqual(privacy_video_result(1000,1100,50),'BLOCKED')
        self.assertEqual(privacy_video_result(-100,-200,50),'PASS')
        self.assertEqual(physical_result(-1,10,200),'BLOCKED')

    def test_video_requires_review_and_matching_report(self):
        r={'scenario':'privacy','utc':'test','results':{
            'privacy_internal':{'status':'PASS'},
            'privacy_physical':{'status':'BLOCKED','evidence':{
                'visual_clear':'PASS','remaining_lower_bound_ms':1000}}}}
        a={'scenario':'privacy','report_utc':'test','continuous_video_reviewed':True,
           'first_ms':1000,'last_ms':1800,'uncertainty_ms':100,'uncertainty_basis':'reviewed timing bound'}
        self.assertEqual(evaluate(r,a)[0],'PASS')
        self.assertEqual(evaluate(r,{**a,'continuous_video_reviewed':False})[0],'BLOCKED')
        with self.assertRaises(ValueError):
            evaluate(r,{**a,'report_utc':'different'})

    def test_privacy_observation_is_not_physical_timing_pass(self):
        fault=FaultControl()
        samples=iter(((100,8100,0,200,7),(100,8100,8000,9200,7),(9300,17300,0,9400,8)))
        results={}
        def timing():
            if fault.block: fault.assignment_blocked()
            return next(samples)
        lab=SimpleNamespace(confirm=lambda _: 'PASS', say=lambda _: None, ask=lambda _: '',
                            serial=SimpleNamespace(timing=timing),
                            mark=lambda key,status,**evidence:results.update({key:(status,evidence)}))
        with patch('h14_specialized.time.sleep'):
            run_privacy(lab,None,SimpleNamespace(h14_fault=fault))
        self.assertEqual(results['privacy_internal'][0],'PASS')
        self.assertEqual(results['privacy_physical'][0],'BLOCKED')
        self.assertEqual(results['privacy_recovery'][0],'PASS')

    def test_touch_observation_is_not_physical_timing_pass(self):
        fault=FaultControl()
        results={}
        samples=[]
        def post(*args,**kwargs):
            self.assertTrue(fault.consume_slow())
            fault.finish_slow()
            samples.append({'kind':'back','values':['1','100']})
            return SimpleNamespace(status_code=201)
        lab=SimpleNamespace(confirm=lambda _: 'PASS', say=lambda _: None, ask=lambda _: '',
                            serial=SimpleNamespace(evidence=lambda:list(samples)),
                            mark=lambda key,status,**evidence:results.update({key:(status,evidence)}))
        f=SimpleNamespace(h14_fault=fault, guardian_headers=lambda:{}, turn_body=lambda **kw:kw)
        run_touch(lab,SimpleNamespace(post=post),f)
        self.assertEqual(results['slow_touch_internal'][0],'PASS')
        self.assertEqual(results['slow_touch_response'][0],'BLOCKED')

if __name__=='__main__': unittest.main()
