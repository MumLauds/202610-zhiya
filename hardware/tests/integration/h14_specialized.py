"""H14 isolated fault scenarios. Physical evidence is separate from UI diagnostics."""
import math
import threading
import time

class FaultControl:
    def __init__(self):
        self.lock = threading.Lock()
        self.block = False
        self.denied = 0
        self.armed = False
        self.started = threading.Event()
        self.finished = threading.Event()

    def set_assignment(self, blocked):
        with self.lock:
            if blocked:
                self.denied = 0
            self.block = blocked

    def assignment_blocked(self):
        with self.lock:
            if self.block:
                self.denied += 1
            return self.block

    def denied_count(self):
        with self.lock:
            return self.denied

    def arm_slow(self):
        with self.lock:
            self.started.clear()
            self.finished.clear()
            self.armed = True

    def consume_slow(self):
        with self.lock:
            if not self.armed:
                return False
            self.armed = False
            self.started.set()
            return True

    def finish_slow(self):
        self.finished.set()

    def disarm(self):
        with self.lock:
            self.armed = False
            self.block = False


def privacy_result(before, after, denied):
    start, until, detached, now, ticket = after
    if not denied or before[:2] != after[:2] or not ticket or before[4] != ticket or not start or not until or before[2]:
        return 'BLOCKED'
    if not start <= until <= start + 8000 or not start <= now:
        return 'FAIL'
    if not detached:
        return 'FAIL' if now >= until else 'BLOCKED'
    return 'PASS' if start <= detached <= until and detached <= now else 'FAIL'


def physical_result(elapsed_ms, uncertainty_ms, limit_ms):
    if not all(math.isfinite(v) for v in (elapsed_ms, uncertainty_ms, limit_ms)):
        return 'BLOCKED'
    if elapsed_ms < 0 or uncertainty_ms < 0 or limit_ms <= 0:
        return 'BLOCKED'
    if elapsed_ms + uncertainty_ms <= limit_ms:
        return 'PASS'
    if elapsed_ms - uncertainty_ms > limit_ms:
        return 'FAIL'
    return 'BLOCKED'


def run_privacy(lab, browser, f):
    fault = f.h14_fault
    if lab.confirm('确认第1页蓝色图片与正文均可见，保持在线阅读，不触屏') != 'PASS':
        lab.mark('privacy_internal','BLOCKED',reason='private baseline not confirmed')
        return
    lab.say('可用手机录像同时拍摄屏幕与电脑终端。不要拍配对串或凭据。')
    lab.ask('准备好后按 Enter；脚本将阻断后续 Assignment，勿操作板子: ')
    try:
        fault.set_assignment(True)
        host_before = time.monotonic()
        before = lab.serial.timing()
        # Bound is conservative against UART query/response duration. Terminal
        # display latency and video resolution must be covered separately.
        remaining = before[1] - before[3] - math.ceil((time.monotonic()-host_before)*1000)
        lab.say(f'H14 PRIVACY MARK remaining_lower_bound_ms={remaining}')
        time.sleep(9)
        after = lab.serial.timing()
        denied = fault.denied_count()
        status = privacy_result(before, after, denied)
        lab.mark('privacy_internal',status,before=list(before),after=list(after),denied=denied,
                 detached_from_request_ms=after[2]-after[0] if after[2] else None,
                 fault='authorized_assignment_response_replaced_503',
                 note='Explicit recover may hide early; not independent hard-guard branch coverage')
        seen = lab.confirm('在不操作开发板的情况下，私人正文与图片是否均消失')
        if status == 'PASS' and seen == 'PASS':
            lab.mark('privacy_physical','BLOCKED',visual_clear=seen,remaining_lower_bound_ms=remaining,
                     reason='Review video and quantify terminal/video uncertainty separately')
        else:
            lab.mark('privacy_physical','FAIL' if seen=='FAIL' else 'BLOCKED',visual_clear=seen)
    finally:
        fault.disarm()
    # Confirm a later successful Assignment rather than accepting cached content.
    recovered = lab.confirm('恢复网络响应后，是否自动恢复第1页正文与蓝色图片（不要重配对）')
    fresh = lab.serial.timing()
    lab.mark('privacy_recovery', recovered if fresh[0] > after[0] else 'BLOCKED',
             fresh_assignment=fresh[0]>after[0])


def run_touch(lab, browser, f):
    fault=f.h14_fault
    if lab.confirm('确认第1页正文与蓝色图片均可见') != 'PASS':
        lab.mark('slow_touch_internal','BLOCKED',reason='baseline not confirmed')
        return
    lab.say('准备手机录像，拍屏幕及手指，脚本将自动翻到第2页。看到 TOUCH NOW 后立即点返回首页。')
    lab.ask('准备好后按 Enter: ')
    prior = sum(s['kind']=='back' for s in lab.serial.evidence())
    try:
        fault.arm_slow()
        import secrets
        response=browser.post('/api/v1/reading-sessions/1/events',headers=f.guardian_headers(),
                              json=f.turn_body(key='h14-'+secrets.token_hex(8),revision=1,page=2))
        if response.status_code != 201 or not fault.started.wait(15):
            lab.mark('slow_touch_internal','BLOCKED',reason='slow image not activated',http=response.status_code)
            return
        lab.say('H14 TOUCH NOW：立即点击返回首页')
        fault.finished.wait(6)
        seen=lab.confirm('是否返回首页，且等待慢请求结束后没有旧图覆盖')
        samples=[s for s in lab.serial.evidence() if s['kind']=='back']
        sample=samples[-1] if len(samples)>prior else None
        if sample:
            state, elapsed=map(int,sample['values'])
            # Candidate local UI budget, not an approved product SLA.
            status='BLOCKED' if state!=1 else 'PASS' if elapsed<=200 else 'FAIL'
        else:
            state=elapsed=None
            status='BLOCKED'
        if seen == 'FAIL':
            status = 'FAIL'
        lab.mark('slow_touch_internal',status,media_state=state,release_to_render_ms=elapsed,
                 candidate_budget_ms=200,visual_home=seen)
        lab.mark('slow_touch_response','FAIL' if seen=='FAIL' else 'BLOCKED',visual_home=seen,
                 reason='Physical contact-to-visible response requires video measurement')
    finally:
        fault.disarm()
    # Restore the authorized view before the standard revoke observation.
    reopened=lab.confirm('重新进入在线阅读，确认恢复第2页，随后执行撤销')
    if reopened != 'PASS':
        lab.mark('slow_touch_response','FAIL' if reopened=='FAIL' else 'BLOCKED',
                 visual_home=seen,reason='Authorized view not restored before revoke')
