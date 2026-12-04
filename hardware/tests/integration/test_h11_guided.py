import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from h11_guided import Lab, CASES

class Response:
    def __init__(self, code, data=None): self.status_code=code; self.data=data
    def json(self): return {'data':self.data}
    def raise_for_status(self):
        if self.status_code >= 400: raise RuntimeError('HTTP failure')

class Browser:
    def __init__(self): self.page=1; self.deleted=0; self.turns=0
    def post(self,url,**kwargs):
        if url.endswith('/events'):
            self.turns+=1; self.page=3; return Response(201)
        return Response(201,{'pairingCode':'12345678','pairingId':'secret-id'})
    def get(self,*a,**k): return Response(200,{'session':{'currentPage':self.page,'revision':self.page}})
    def delete(self,*a,**k): self.deleted+=1; return Response(204)

F=SimpleNamespace(PAIRINGS='/pairings',guardian_headers=lambda:{},issue_body=lambda **k:k,turn_body=lambda **k:k)
PUBLIC='ZYPAIR/1:'+'a'*16+':'+'A'*43

class Tests(unittest.TestCase):
    def run_lab(self,scenario='faults',consume=True,turn=True):
        browser=Browser(); queue=[]
        def ask(prompt):
            if '公开配对串' in prompt: return PUBLIC
            if '点击一次' in prompt:
                if turn: browser.page=2
                if consume: queue.clear()
                return ''
            if '完成绑定' in prompt and consume: queue.clear()
            return 'y'
        now=[0]
        lab=Lab(scenario,ask=ask,say=lambda x:None,clock=lambda:now[0],sleep=lambda x:now.__setitem__(0,now[0]+x))
        lab.run(browser,F,queue)
        return lab,browser
    def test_faults(self):
        lab,b=self.run_lab(); self.assertTrue(all(lab.results[k]['status']=='PASS' for k in CASES)); self.assertEqual(b.deleted,1)
    def test_unconsumed(self):
        lab,b=self.run_lab(consume=False); self.assertEqual(lab.results['media404']['status'],'BLOCKED'); self.assertEqual(b.turns,0); self.assertEqual(b.deleted,1)
    def test_no_device_turn(self):
        lab,b=self.run_lab(turn=False); self.assertEqual(lab.results['device_to_web']['status'],'FAIL'); self.assertEqual(b.turns,0); self.assertEqual(b.deleted,1)
    def test_normal_and_report(self):
        lab,b=self.run_lab('normal'); self.assertEqual(lab.results['normal_image']['status'],'PASS'); self.assertEqual(lab.results['media404']['status'],'NOT_RUN')
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'report.json'; lab.save(p); data=p.read_text(); self.assertNotIn('12345678',data); self.assertNotIn('secret-id',data)
            with self.assertRaises(FileExistsError): lab.save(p)
    def test_early_turn_continues(self):
        b=Browser()
        def ask(prompt):
            if '公开配对串' in prompt: return PUBLIC
            if '完成绑定' in prompt: b.page=2
            if '点击一次' in prompt: self.fail('Must not turn again')
            return 'y'
        lab=Lab('normal',ask=ask,say=lambda _:None)
        lab.run(b,F,[])
        self.assertEqual(lab.results['initial_state']['status'],'BLOCKED')
        self.assertEqual(lab.results['normal_image']['status'],'BLOCKED')
        self.assertEqual(lab.results['web_to_device']['status'],'PASS')
        self.assertEqual(b.deleted,1)

    def test_reauth_retry(self):
        b=Browser()
        refreshed=[]
        def delete(*a,**k):
            b.deleted+=1
            if b.deleted==1:
                return SimpleNamespace(status_code=403,json=lambda:{'error':{'code':'REAUTH_REQUIRED'}})
            return Response(204)
        b.delete=delete
        f=SimpleNamespace(**vars(F),refresh_lab_guardian=lambda:refreshed.append(True))
        def ask(prompt):
            if '公开配对串' in prompt: return PUBLIC
            if '点击一次' in prompt: b.page=2
            return 'y'
        lab=Lab('normal',ask=ask,say=lambda _:None)
        lab.run(b,f,[])
        self.assertEqual(len(refreshed),2)
        self.assertTrue(lab.results['revoke']['evidence']['reauth_retry'])

    def test_auto_pair_does_not_display_claim(self):
        b=Browser()
        sent=[]
        output=[]
        serial=SimpleNamespace(status=lambda:['IP','-56','0','0','ESP_OK','SYNCED'],
                               public_pair=lambda:PUBLIC,claim=sent.append)
        def ask(prompt):
            if '公开配对串' in prompt: self.fail('Automatic mode requested manual string')
            if '点击一次' in prompt: b.page=2
            return 'y'
        lab=Lab('normal',ask=ask,say=output.append,serial=serial)
        lab.run(b,F,[])
        self.assertEqual(sent,['12345678'])
        self.assertNotIn('12345678',str(output))
        self.assertEqual(lab.results['resume']['status'],'PASS')

    def test_invalid_pair(self):
        b=Browser(); lab=Lab('normal',ask=lambda _: 'invalid',say=lambda _:None)
        with self.assertRaises(ValueError): lab.run(b,F,[])
        self.assertEqual(b.deleted,0)

if __name__=='__main__': unittest.main()
