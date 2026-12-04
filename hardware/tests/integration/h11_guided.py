"""Guided H11/H12 isolated board acceptance, using the existing loopback lab.
Place alongside hardware/tests/integration/h11_loopback.py. Python 3.10+.
"""
import argparse
import hashlib
import importlib
import ipaddress
import json
import logging
import getpass
from pathlib import Path
import re
import secrets
import sys
import time
from datetime import datetime, timezone

PAIR = re.compile(r"ZYPAIR/1:([A-Za-z0-9_-]{16,64}):([A-Za-z0-9_-]{42}[AEIMQUYcgkosw048])(?::([0-9a-f]{4}-[0-9a-f]{4}))?")
CASES = ('pairing', 'initial_state', 'media404', 'device_to_web', 'mediaslow', 'web_to_device', 'revoke')

class Lab:
    def __init__(self, scenario, ask=input, say=print, clock=time.monotonic, sleep=time.sleep, serial=None):
        self.scenario, self.ask, self.say = scenario, ask, say
        self.serial = serial
        self.clock, self.sleep = clock, sleep
        self.results = {k: {'status':'NOT_RUN','evidence':{}} for k in CASES}
        self.results['normal_image'] = {'status':'NOT_RUN','evidence':{}}
        self.results['normal_image_page2'] = {'status':'NOT_RUN','evidence':{}}
        self.results['resume'] = {'status':'NOT_RUN','evidence':{}}
        self.results['harness'] = {'status':'NOT_RUN','evidence':{}}
        self.results['privacy_internal'] = {'status':'NOT_RUN','evidence':{}}
        self.results['privacy_physical'] = {'status':'NOT_RUN','evidence':{}}
        self.results['privacy_recovery'] = {'status':'NOT_RUN','evidence':{}}
        self.results['slow_touch_internal'] = {'status':'NOT_RUN','evidence':{}}
        self.results['slow_touch_response'] = {'status':'NOT_RUN','evidence':{'reason':'Requires separate physical interaction test; no automated proof.'}}

    def mark(self, key, status, **evidence):
        self.results[key] = {'status':status, 'evidence':evidence}
        self.say(f'[{status}] {key}')

    def confirm(self, prompt):
        while True:
            x = self.ask(prompt + ' [y=是 / n=否 / s=跳过]: ').strip().lower()
            if x in ('y','n','s'):
                return {'y':'PASS','n':'FAIL','s':'BLOCKED'}[x]

    def snapshot(self, browser, f):
        r = browser.get('/api/v1/reading-sessions/1', headers=f.guardian_headers())
        r.raise_for_status()
        s = r.json()['data']['session']
        return int(s['currentPage']), int(s['revision'])

    def wait_state(self, browser, f, expected, seconds=15):
        end = self.clock() + seconds
        while True:
            actual = self.snapshot(browser, f)
            if actual == expected or self.clock() >= end:
                return actual
            self.sleep(0.5)

    def fault(self, key, queue, prompt):
        observed = self.confirm(prompt)
        # The existing middleware pops only on an authorized GET with original 200.
        # Pop proves activation, not delivery or device receipt.
        consumed = not queue
        status = observed if consumed else 'BLOCKED'
        self.mark(key, status, injection_consumed=consumed, operator=observed,
                  note='Consumption is not proof of HTTP delivery; operator verifies screen.')
        return consumed

    def run(self, browser, f, media_fault):
        if self.serial:
            status = self.serial.status()
            if status[0] == 'IP' and status[-1] != 'SYNCED':
                status = self.serial.wait_wifi()
            if status[0] != 'IP' or status[-1] != 'SYNCED':
                self.say(f'Wi-Fi={status[0]}, reason={status[3]}, clock={status[-1]}')
                if self.confirm('是否允许脚本连接或重连 Wi-Fi（仅 RAM）') != 'PASS':
                    self.mark('pairing','BLOCKED',reason='Wi-Fi/IP or clock not ready',wifi=status)
                    return
                ssid = self.ask('热点名称: ')
                password = getpass.getpass('热点密码（隐藏，开放热点留空）: ')
                try:
                    status = self.serial.join(ssid, password, status)
                finally:
                    del ssid, password
                if status[0] != 'IP' or status[-1] != 'SYNCED':
                    self.mark('pairing','BLOCKED',reason='Wi-Fi/IP or clock not ready after join',wifi=status)
                    return
            self.say('在板上进入在线阅读（必要时点重试），脚本将自动读取配对串。')
            public = self.serial.public_pair()
        else:
            public = self.ask('在板上进入在线阅读，输入公开配对串（不保存）: ').strip()
        m = PAIR.fullmatch(public)
        if not m:
            raise ValueError('Invalid public pairing format')
        device_id, commitment, supplied = m.groups()
        digest = hashlib.sha256(commitment.encode('ascii')).hexdigest()
        short = digest[:4] + '-' + digest[4:8]
        if supplied and supplied != short:
            raise ValueError('Pairing fingerprint mismatch')
        if self.confirm(f'确认板上短纹 {short} 一致') != 'PASS':
            self.mark('pairing','BLOCKED',reason='fingerprint not confirmed')
            return
        if hasattr(f, 'refresh_lab_guardian'):
            f.refresh_lab_guardian()
        issued = browser.post(f.PAIRINGS, headers=f.guardian_headers(),
                              json={**f.issue_body(device=device_id),'deviceCommitment':commitment})
        if issued.status_code != 201:
            self.mark('pairing','FAIL',http=issued.status_code)
            return
        issue = issued.json()['data']
        try:
            # Arm 404 BEFORE claim so page 1 is an eligible authorized image.
            if self.scenario == 'faults':
                media_fault[:] = ['media404']
            if self.serial:
                self.serial.claim(issue['pairingCode'])
            else:
                self.say(f"在私有串口输入 claim {issue['pairingCode']}（不要录屏或保存该码）。")
            observed = self.confirm('设备是否完成绑定并进入第1页')
            self.mark('pairing',observed,issue_http=201,operator=observed)
            if observed != 'PASS':
                return
            start = self.snapshot(browser,f)
            early = start == (2,2) and self.scenario == 'normal'
            self.mark('initial_state','PASS' if start == (1,1) else 'BLOCKED' if early else 'FAIL',
                      web_page=start[0],web_revision=start[1],operator_page1=observed,
                      note='Early page turn; initial snapshot missed' if early else 'Assignment HTTP itself is not intercepted.')
            if start != (1,1) and not early:
                return
            if self.scenario in ('privacy','touch'):
                from h14_specialized import run_privacy, run_touch
                (run_privacy if self.scenario == 'privacy' else run_touch)(self,browser,f)
                return
            if self.scenario == 'faults':
                if not self.fault('media404', media_fault, '第1页是否出现图片占位且正文仍在'):
                    return
                media_fault[:] = ['mediaslow']
            else:
                self.mark('normal_image','BLOCKED' if early else self.confirm('第1页是否显示蓝底白色单圆图案'))
            # Page 2 has an image. Keep page 3 for web-to-device sync.
            self.say('慢图场景：点击下一页后观察加载与占位；不要返回首页或再次翻页。' if self.scenario == 'faults' else '正常场景：保持在线阅读。')
            if not early and self.scenario == 'normal' and self.snapshot(browser,f) == (2,2):
                early = True
            if not early:
                self.ask('在板上点击一次下一页（第2页），然后按 Enter: ')
            actual = self.wait_state(browser,f,(2,2))
            self.mark('device_to_web','BLOCKED' if early else 'PASS' if actual == (2,2) else 'FAIL',
                      expected=[2,2],actual=list(actual))
            if actual != (2,2):
                return
            if self.scenario == 'faults':
                if not self.fault('mediaslow', media_fault, '刚才第2页慢加载是否最终正常占位且正文保留'):
                    return
            if self.scenario == 'normal':
                self.mark('normal_image_page2',self.confirm('第2页是否显示橙底白色双圆图案'))
                self.mark('resume',self.confirm('返回首页再进入在线阅读，是否免配对恢复第2页'))
            r = browser.post('/api/v1/reading-sessions/1/events', headers=f.guardian_headers(),
                             json=f.turn_body(key='guided-'+secrets.token_hex(8),revision=2,page=3))
            actual = self.wait_state(browser,f,(3,3)) if r.status_code == 201 else self.snapshot(browser,f)
            seen = self.confirm('不碰板上翻页键，设备是否自动同步第3页（此页原本无图片）') if actual == (3,3) else 'FAIL'
            status = seen if r.status_code == 201 and actual == (3,3) else 'FAIL'
            self.mark('web_to_device',status,http=r.status_code,actual=list(actual),operator=seen)
        finally:
            media_fault.clear()
            # Always revoke this isolated pairing; do not keep credential material in report.
            r = browser.delete(f"{f.PAIRINGS}/{issue['pairingId']}",headers=f.guardian_headers())
            def error_code(response):
                try:
                    code = response.json()['error']['code']
                    return code if re.fullmatch(r'[A-Z_]{1,64}', code) else 'UNKNOWN'
                except (ValueError, KeyError, TypeError):
                    return 'UNKNOWN'
            refreshed = False
            if r.status_code == 403 and error_code(r) == 'REAUTH_REQUIRED' and hasattr(f, 'refresh_lab_guardian'):
                f.refresh_lab_guardian()
                refreshed = True
                r = browser.delete(f"{f.PAIRINGS}/{issue['pairingId']}",headers=f.guardian_headers())
            if r.status_code != 204:
                self.mark('revoke','FAIL',http=r.status_code,error_code=error_code(r),reauth_retry=refreshed)
            elif self.results['pairing']['status'] == 'PASS':
                seen = self.confirm('授权撤销后，设备私人正文与图片是否清除')
                self.mark('revoke',seen,http=204,operator=seen,reauth_retry=refreshed,
                          note='Physical observation only; no timing or audio claim.')
            else:
                self.mark('revoke','BLOCKED',http=204,reason='no confirmed board view')

    def save(self, path):
        report = {'schema':1,'scenario':self.scenario,'utc':datetime.now(timezone.utc).isoformat(),
                  'scope':'isolated test; human screen observations; no credentials/raw logs',
                  'results':self.results, 'serial_samples':self.serial.evidence() if self.serial else []}
        with path.open('x',encoding='utf-8') as fp:
            json.dump(report,fp,ensure_ascii=False,indent=2)
            fp.write('\n')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend',required=True,type=Path)
    p.add_argument('--lab-ca-dir',required=True,type=Path)
    p.add_argument('--lan',required=True,type=ipaddress.IPv4Address)
    p.add_argument('--port',type=int,default=8443)
    p.add_argument('--scenario',choices=('faults','normal','privacy','touch'),default='faults')
    p.add_argument('--report',required=True,type=Path)
    p.add_argument('--serial-port',help='Exclusive USB serial port, e.g. COM5; omit for manual mode')
    a=p.parse_args()
    if a.scenario in ('privacy','touch') and not a.serial_port:
        p.error('H14 specialized scenarios require exclusive serial port')
    if a.report.exists() or not a.report.parent.is_dir():
        p.error('report must be a new file in an existing directory')
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        p.error('Use a private interactive terminal without recording')
    from contextlib import nullcontext
    from h11_serial import SerialLab
    loop=importlib.import_module('h11_loopback')
    lab=Lab(a.scenario)
    quiet=loop.QuietAssignment()
    logger=logging.getLogger('zhiya.http')
    logger.addFilter(quiet)
    original=loop.pair_at_console
    old_argv=sys.argv[:]
    try:
        loop.pair_at_console=lab.run
        sys.argv=[str(Path(loop.__file__)), '--backend',str(a.backend), '--lab-ca-dir',str(a.lab_ca_dir),
                  '--serve','--console','--guided','--lan',str(a.lan),'--port',str(a.port)]
        with (SerialLab(a.serial_port) if a.serial_port else nullcontext(None)) as serial:
            lab.serial=serial
            loop.main()
        lab.mark('harness','PASS')
    except (OSError, RuntimeError, ValueError, TimeoutError, ImportError) as exc:
        # Exception text can contain credentials, paths or arbitrary serial bytes.
        lab.mark('harness','FAIL',error_type=type(exc).__name__)
    finally:
        logger.removeFilter(quiet)
        loop.pair_at_console=original
        sys.argv=old_argv
        lab.save(a.report)
        print('Report saved:',a.report)
    required={'harness'} | (set(CASES)-({'media404','mediaslow'} if a.scenario=='normal' else set()))
    if a.scenario=='normal': required.update(('normal_image','normal_image_page2','resume'))
    if a.scenario in ('privacy','touch'):
        required={'harness','pairing','initial_state','revoke'}
        required.update(('privacy_internal','privacy_physical','privacy_recovery') if a.scenario=='privacy' else ('slow_touch_internal','slow_touch_response'))
    return 0 if all(lab.results[k]['status']=='PASS' for k in required) else 1

if __name__=='__main__':
    raise SystemExit(main())
