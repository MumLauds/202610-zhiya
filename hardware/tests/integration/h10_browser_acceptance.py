"""H10-A6 browser acceptance against the real loopback app and synthetic SQLite."""
import argparse
import hashlib
import json
from contextlib import ExitStack, closing
from pathlib import Path
from secrets import token_bytes
import ssl
import sys
import time
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / p) for p in ("backend", "backend/tests", "docs/testing/g13/round2")]
import httpx
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
from pytest import MonkeyPatch
from test_device_a2_a3_integration import (
    seed_device_database, GUARDIAN, OTHER, DEVICE, COMMITMENT, CLAIM, PAIRINGS,
    claim_body, device_headers, turn_body, EVENTS, ASSIGNMENT,
)
from verify import local_app
from app.api.v1.auth import csrf_for
from app.api.v1 import devices
from app.config import Settings
from app.db.connection import connect
from app.main import create_app
from app.model_gateway import ModelGateway
from app.services.device_auth import DeviceConfig, KEY_NAMES
from app.speech_config import SpeechSettings
from app.services.yaya_agent_config import YayaSettings
from app.voice_gateway import VoiceGateway

def exercise(driver, dist, variant, default_off, headed, browser_channel):
    destination = "/mobile.html" if variant == "mobile" else "/"
    with tempfile.TemporaryDirectory() as scratch, MonkeyPatch.context() as mp:
        path = Path(scratch)
        config = DeviceConfig(True, tuple(token_bytes(32) for _ in KEY_NAMES))
        seed_device_database(path, mp, config)
        with closing(connect()) as conn, conn:
            conn.execute("UPDATE story_versions SET approved_page_media_json='{}' WHERE id=1")
            conn.execute("UPDATE story_pages SET image_ref='' WHERE version_id=1")
        counts = {"model": 0, "voice": 0}
        async def model(*args, **kwargs):
            counts["model"] += 1
            raise AssertionError("unexpected model gateway")
        async def voice(*args, **kwargs):
            counts["voice"] += 1
            raise AssertionError("unexpected voice gateway")
        for cls, names, tripwire in [(ModelGateway, ("generate", "generate_detailed"), model),
                                     (VoiceGateway, ("synthesize", "transcribe"), voice)]:
            for name in names:
                mp.setattr(cls, name, tripwire)
        app = create_app(Settings(), SpeechSettings(), yaya_settings=YayaSettings(), isolated_device_routes=True)
        with local_app(path, application=app, static_directory=dist) as (origin, pin), ExitStack() as resources:
            browser = driver.chromium.launch(channel=browser_channel, headless=not headed,
                                             args=["--ignore-certificate-errors-spki-list=" + pin])
            resources.callback(browser.close)
            settings = driver.devices["iPhone 13"] if variant == "mobile" else {"viewport": {"width": 1440, "height": 980}}
            ctx = browser.new_context(**settings, locale="zh-CN", service_workers="block")
            resources.callback(ctx.close)
            trust = ssl.create_default_context(cafile=str(path / "cert.pem"))
            device = resources.enter_context(httpx.Client(base_url=origin, verify=trust, trust_env=False))
            page = ctx.new_page()
            page.set_default_timeout(12000)
            def identity(token):
                ctx.add_cookies([
                    {"name": "zhiya_session", "value": token, "url": origin, "secure": True, "httpOnly": True},
                    {"name": "zhiya_csrf", "value": csrf_for(token), "url": origin, "secure": True},
                ])
            identity(GUARDIAN)
            ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
            reqs = []
            page.on("request", lambda r: reqs.append((r.method, r.url.removeprefix(origin))) if r.url.startswith(origin + "/api/") else None)
            page.goto(origin + destination + "#reader/1")
            panel = page.get_by_role("region", name="知芽设备配对")
            if default_off:
                expect(page.get_by_text("current-page-text", exact=True).first).to_be_visible()
                expect(panel).to_have_count(0)
                assert not any(url.startswith(PAIRINGS) for _, url in reqs)
                return {"browser": browser.version, "variant": variant, "pass": True, "defaultPairingUi": False}
            field = panel.get_by_label("粘贴设备公开配对串")
            expect(field).to_be_visible()
            code_locator = panel.locator(".device-claim-code")
            def button(name):
                return panel.get_by_role("button", name=name, exact=True)
            def review():
                public = f"ZYPAIR/1:{DEVICE}:{COMMITMENT}"
                field.fill(public + ":0000-0000")
                button("核对短纹").click()
                expect(panel.get_by_role("alert")).to_contain_text("短纹不一致")
                field.fill(public)
                button("核对短纹").click()
                digest = hashlib.sha256(COMMITMENT.encode()).hexdigest()
                expect(panel.get_by_text(digest[:4] + "-" + digest[4:8], exact=True)).to_be_visible()
                panel.get_by_role("checkbox").check()
            def post_count():
                return sum(method == "POST" and url == PAIRINGS for method, url in reqs)

            def forward_issue(route):
                request = route.request
                headers = {name: request.header_value(name) for name in ("cookie", "x-csrf-token", "content-type")}
                assert all(headers.values())
                return device.post(PAIRINGS, headers=headers, content=request.post_data_buffer)

            lost = []
            def drop_issued(route):
                if route.request.method != "POST":
                    route.continue_()
                    return
                response = forward_issue(route)
                lost.append(response.status_code)
                route.abort()
            review()
            page.route("**/api/v1/devices/pairing-sessions", drop_issued)
            button("签发一次性领取码").click()
            expect(panel.get_by_text("状态未确认", exact=False)).to_be_visible()
            assert lost == [201] and post_count() == 1
            expect(code_locator).to_have_count(0)
            page.unroute("**/api/v1/devices/pairing-sessions", drop_issued)
            button("查询配对状态").click()
            expect(panel.get_by_text("配对状态：等待领取")).to_be_visible()
            assert post_count() == 1
            expect(code_locator).to_have_count(0)
            button("撤销此设备").click()
            expect(panel.get_by_text("配对状态：已撤销")).to_be_visible()
            review()
            button("签发一次性领取码").click()
            expect(code_locator).to_be_visible()
            first_code = code_locator.inner_text()
            # Advance only the device request clock. The fixture's schema guards stay active.
            with MonkeyPatch.context() as clock:
                clock.setattr(devices, "time", SimpleNamespace(time=lambda: time.time() + 121))
                button("查询配对状态").click()
                expect(panel.get_by_text("配对状态：已过期")).to_be_visible()
            expect(code_locator).to_have_count(0)
            review()
            button("签发一次性领取码").click()
            expect(code_locator).to_be_visible()
            code = code_locator.inner_text()
            assert code != first_code and post_count() == 3
            assert page.evaluate("""secrets => ![location.href, document.cookie,
                JSON.stringify(localStorage), JSON.stringify(sessionStorage)].some(value =>
                secrets.some(secret => value.includes(secret)))""", [code, first_code])
            before = dict(counts)
            req_start = len(reqs)
            claimed = device.post(CLAIM, json=claim_body(code))
            assert claimed.status_code == 201
            token = claimed.json()["data"]["accessToken"]
            expect(code_locator).to_have_count(0)
            expect(panel.get_by_text("配对状态：已连接")).to_be_visible()
            assignment = device.get(ASSIGNMENT, headers=device_headers(token))
            assert assignment.is_success
            revision = assignment.json()["data"]["revision"]
            # A polling response from before the device turn may arrive first.
            # Match the actual committed event/revision, not the first HTTP 200.
            sync_responses = []
            def collect_sync(res):
                if "view=device-sync" in res.url and res.status == 200:
                    sync_responses.append(res)
            page.on("response", collect_sync)
            try:
                turned = device.post(EVENTS, headers=device_headers(token), json=turn_body(revision=revision))
                assert turned.status_code == 201, turned.status_code
                committed = turned.json()["data"]
                expect(page.get_by_text("other-page-text", exact=True).first).to_be_visible()
                deadline = time.monotonic() + 5
                synced = None
                events = []
                examined = 0
                while time.monotonic() < deadline and synced is None:
                    for candidate in sync_responses[examined:]:
                        examined += 1
                        try:
                            received = candidate.json()["data"]["events"]
                        except PlaywrightError:
                            # A superseded polling request may have been aborted.
                            continue
                        if received and received[-1]["interactionEventId"] == committed["interactionEventId"]:
                            synced, events = candidate, received
                            break
                    if synced is None:
                        page.wait_for_timeout(25)
                assert synced is not None, "no passive response for committed device turn"
                assert synced.headers.get("cache-control") == "private, no-store"
                assert synced.json()["data"]["session"]["revision"] == committed["revision"]
                assert events[-1]["eventType"] == "PAGE_CHANGED"
                assert events[-1]["pageNumber"] == 2
                assert events[-1].get("source") == "DEVICE"
            finally:
                page.remove_listener("response", collect_sync)
            passive_requests = reqs[req_start:]
            assert all(method == "GET" for method, _ in passive_requests), passive_requests
            assert counts == before, (before, counts)
            assert not any(value in json.dumps(events) for value in (token, code, DEVICE, COMMITMENT))
            assert page.evaluate("""secrets => ![location.href, document.cookie,
                JSON.stringify(localStorage), JSON.stringify(sessionStorage)].some(v =>
                secrets.some(secret => v.includes(secret)))""", [code, token])
            finish_dialog = page.get_by_role("button", name="关闭阅读完成窗口")
            if variant == "desktop":
                expect(finish_dialog).to_be_visible()
                finish_dialog.click()
            button("撤销此设备").click()
            expect(panel.get_by_text("配对状态：已撤销")).to_be_visible()
            assert device.get(ASSIGNMENT, headers=device_headers(token)).status_code == 401
            review()
            button("签发一次性领取码").click()
            expect(code_locator).to_be_visible()
            second_tab = ctx.new_page()
            second_tab.bring_to_front()
            native_visibility = page.evaluate("document.hidden")
            if not native_visibility:
                page.evaluate("""() => {
                    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
                    document.dispatchEvent(new Event('visibilitychange'));
                }""")
            expect(code_locator).to_have_count(0)
            second_tab.close()
            page.bring_to_front()
            if not native_visibility:
                page.evaluate("""() => {
                    delete document.hidden;
                    document.dispatchEvent(new Event('visibilitychange'));
                }""")
            expect(panel.get_by_text("配对状态：等待领取")).to_be_visible()
            expect(code_locator).to_have_count(0)
            assert post_count() == 4
            button("撤销此设备").click()
            expect(panel.get_by_text("配对状态：已撤销")).to_be_visible()
            review()
            held_responses = []

            def hold_issued_response(route):
                if route.request.method != "POST":
                    route.continue_()
                    return
                held_responses.append((route, forward_issue(route)))

            page.route("**/api/v1/devices/pairing-sessions", hold_issued_response)
            # Deliver the final delayed response even if this transport ignores abort on unmount.
            page.evaluate("""endpoint => {
                const originalFetch = window.fetch;
                window.fetch = (input, options) => {
                    if (input === endpoint && options?.method === 'POST') {
                        const {signal, ...withoutSignal} = options;
                        return originalFetch(input, withoutSignal);
                    }
                    return originalFetch(input, options);
                };
                window.restoreTestFetch = () => {
                    window.fetch = originalFetch;
                    delete window.restoreTestFetch;
                };
            }""", PAIRINGS)
            button("签发一次性领取码").click()
            deadline = time.monotonic() + 5
            while not held_responses and time.monotonic() < deadline:
                page.wait_for_timeout(25)  # Let Playwright deliver the interception callback.
            assert len(held_responses) == 1
            held_route, held_response = held_responses[0]
            assert held_response.status_code == 201
            page.evaluate("location.hash = '#home'")
            expect(panel).to_have_count(0)
            with page.expect_response(lambda response: response.url == origin + PAIRINGS
                                      and response.request.method == "POST") as delivered:
                held_route.fulfill(status=held_response.status_code, headers=dict(held_response.headers),
                                   body=held_response.content)
            assert delivered.value.status == 201 and delivered.value.finished() is None
            page.evaluate("window.restoreTestFetch()")
            page.unroute("**/api/v1/devices/pairing-sessions", hold_issued_response)
            page.goto(origin + destination + "#reader/1")
            expect(panel.get_by_text("配对状态：等待领取")).to_be_visible()
            expect(code_locator).to_have_count(0)
            assert post_count() == 5
            page.goto(origin + destination + "#home")
            expect(panel).to_have_count(0)
            identity(OTHER)
            page.goto(origin + destination + "#reader/1")
            page.reload()
            page.wait_for_load_state("networkidle")
            expect(panel).to_have_count(0)
            return {"browser": browser.version, "variant": variant, "pass": True, "lostIssueHttp": lost[0], "explicitIssueWrites": post_count(),
                    "deviceClaimHttp": 201, "deviceTurnHttp": 201, "passiveReads": len(passive_requests),
                    "passiveWrites": 0, "modelCalls": counts["model"] - before["model"],
                    "voiceCalls": counts["voice"] - before["voice"], "nativeBackgroundVisibility": native_visibility,
                    "lateIssueHttp": held_response.status_code}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dist", type=Path)
    parser.add_argument("variant", choices=["desktop", "mobile"])
    parser.add_argument("--default-off", action="store_true")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--browser-channel", choices=["chrome", "chromium"], default="chrome")
    args = parser.parse_args()
    dist = args.dist.resolve()
    if not all((dist / entry).is_file() for entry in ("index.html", "mobile.html")):
        parser.error("dist must contain the built desktop and mobile entries")
    with sync_playwright() as driver:
        print(json.dumps(exercise(driver, dist, args.variant, args.default_off, args.headed,
                                  args.browser_channel), ensure_ascii=False))
