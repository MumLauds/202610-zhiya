"""Desktop onboarding against a public build, HTTPS, FastAPI, and disposable SQLite."""
import argparse
from contextlib import closing, contextmanager
from pathlib import Path
import re
from secrets import token_urlsafe
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from pytest import MonkeyPatch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs/testing/g13/round2"))
from verify import TITLE, local_app, seed_fixture
from app.adapters.model import ModelAdapter
from app.config import Settings
from app.main import create_app
from app.schemas.agent import ModelGenerateResult
from app.services.reading_report_content import SUMMARY_SELECTION_PROMPT
from app.speech_config import SpeechSettings
from init_db import connect

API = "/api/v1/"
REGISTRATION = API + "auth/registrations"
LOGIN = API + "auth/sessions"
IDENTITY = LOGIN + "/current"
PROFILES = API + "child-profiles"
PREFIX = "zhiya.onboarding.v1."
WELCOME = {"status": "IN_PROGRESS", "step": "welcome"}
COMPLETED = {"status": "COMPLETED"}


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def welcome(page):
    return page.get_by_role("dialog", name="欢迎来到知芽")


def credentials(label):
    return {"account": f"onboarding-{label}", "password": token_urlsafe(18)}


def submit(page, account, register=False):
    if register:
        button(page, "注册").click()
    page.get_by_label("账号", exact=True).fill(account["account"])
    page.get_by_label("密码", exact=True).fill(account["password"])
    button(page, "注册并登录" if register else "登录知芽").click()


def response_for(path, method):
    return lambda reply: reply.url.split("?")[0].endswith(path) and reply.request.method == method


def register(page, account):
    with page.expect_response(response_for(REGISTRATION, "POST")) as result:
        submit(page, account, register=True)
    assert result.value.status == 201
    return result.value.json()["data"]["accountId"]


def record(page, account_id, profile_id=None):
    key = PREFIX + str(account_id) + (f".{profile_id}" if profile_id is not None else "")
    return page.evaluate("key => JSON.parse(localStorage.getItem(key))", key)


@contextmanager
def desktop(browser, origin, route=""):
    with browser.new_context(viewport={"width": 1440, "height": 960}, locale="zh-CN", service_workers="block") as ctx:
        ctx.route("**/*", lambda req: req.continue_() if req.request.url.startswith(origin + "/") else req.abort())
        page = ctx.new_page()
        page.set_default_timeout(12_000)
        with page.expect_response(response_for(IDENTITY, "GET")) as identity:
            page.goto(origin + "/" + route)
        assert identity.value.status == 401
        expect(button(page, "登录知芽")).to_be_visible()
        yield page


def show_guide(page):
    button(page, "个人中心").click()
    button(page.get_by_role("complementary"), "使用指南").click()
    expect(page.get_by_role("dialog", name="使用指南")).to_be_visible()


def show_home(page):
    button(page, "首页").click()
    expect(page.get_by_role("button", name="首页", exact=True)).to_have_attribute("aria-current", "page")
    expect(page.locator(".home-page")).to_be_visible()


def add_profile(page, nickname, in_guide=False):
    if not in_guide:
        button(page, "个人中心").click()
        button(page, "儿童档案").click()
        button(page, "新增档案").click()
    page.get_by_label("昵称", exact=True).fill(nickname)
    with page.expect_response(response_for(PROFILES, "POST")) as result:
        button(page, "创建档案 →" if in_guide else "保存档案").click()
    assert result.value.status == 201
    return result.value.json()["data"]["childProfileId"]


def ordinary_login_and_cache_conflict(browser, origin, screenshots):
    with desktop(browser, origin) as page:
        existing = credentials("existing")
        existing_id = page.evaluate("""async ([url, account]) => {
            const response = await fetch(url, {
                method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(account),
            })
            if (response.status !== 201) throw new Error('Could not seed an existing account')
            return (await response.json()).data.accountId
        }""", [REGISTRATION, existing])
        submit(page, existing)
        expect(page).to_have_url(re.compile(r"#library$"))
        show_home(page)
        expect(welcome(page)).to_have_count(0)
        assert record(page, existing_id) is None
        print("PASS B ordinary login; home and profile-free account stay unprompted", flush=True)
        with page.context.new_page() as mobile:
            mobile.set_viewport_size({"width": 1024, "height": 600})
            mobile.goto(origin + "/mobile.html")
            expect(button(mobile, "使用指南")).to_be_visible()
            avatar = button(mobile, "家长中心")
            for width, height in [(1024, 600), (360, 800)]:
                mobile.set_viewport_size({"width": width, "height": height})
                assert avatar.evaluate("""el => {
                    const box = el.getBoundingClientRect(), header = el.closest('header').getBoundingClientRect();
                    return box.right <= header.right && box.left >= header.left &&
                        el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
                }"""), f"Mobile profile button clipped at {width}×{height}"
        button(page, "个人中心").click()
        button(page, "个人资料").click()
        # Cover touch devices whose browser only supports the viewport fallback.
        page.evaluate("Object.defineProperty(document, 'fullscreenEnabled', { value: false, configurable: true })")
        button(page, "进入全屏").click()
        expect(button(page, "退出视口模式")).to_be_visible()
        button(page, "退出登录").click()
        expect(button(page, "登录知芽")).to_be_visible()
        button(page, "退出视口模式").click()
        expect(page.locator("html")).not_to_have_attribute("data-zhiya-fullscreen", "viewport")
        expect(button(page, "进入全屏")).to_have_count(0)
        # With the disposable DB and no concurrent registration, the next ID is predictable.
        next_id = existing_id + 1
        page.evaluate("""([key, other, done]) => {
            for (const item of [key, key + '.123', other, other + '.456']) {
                localStorage.setItem(item, JSON.stringify(done))
            }
        }""", [PREFIX + str(next_id), PREFIX + str(existing_id), COMPLETED])
        new_id = register(page, credentials("cache"))
        assert new_id == next_id
        expect(page).to_have_url(re.compile(r"#home$"))
        expect(welcome(page)).to_be_visible()
        assert record(page, new_id) == WELCOME
        assert record(page, new_id, 123) is None
        assert record(page, existing_id) == record(page, existing_id, 456) == COMPLETED
        page.screenshot(path=screenshots / "cached-registration-welcome.png", animations="disabled")
        print("PASS C old account/child cache replaced; other account preserved", flush=True)


def full_flow(browser, origin, screenshots):
    with desktop(browser, origin) as page:
        events = []
        page.on("response", lambda reply: events.append((reply.request.method, reply.url.split("?")[0].removeprefix(origin), reply.status)))

        def check_pending_profiles(route):
            pending_profiles.append((welcome(page).count(), page.evaluate("location.hash")))
            route.continue_()

        def focus_during_identity_check(route):
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            route.continue_()

        pending_profiles = []
        page.route("**" + IDENTITY, focus_during_identity_check, times=1)
        page.route("**" + PROFILES, check_pending_profiles, times=1)
        account_id = register(page, credentials("full"))
        expect(page).to_have_url(re.compile(r"#home$"))
        expect(welcome(page)).to_be_visible()
        assert pending_profiles == [(0, "#auth")]
        assert events.count(("GET", IDENTITY, 200)) == 1
        assert events.index(("POST", REGISTRATION, 201)) < events.index(("POST", LOGIN, 201)) < \
            events.index(("GET", IDENTITY, 200)) < events.index(("GET", PROFILES, 200))
        assert record(page, account_id) == WELCOME
        assert welcome(page).locator("img").evaluate("image => image.decode().then(() => image.naturalWidth > 0)")
        page.screenshot(path=screenshots / "desktop-registration-welcome.png", animations="disabled")
        print("PASS A browser registration through welcome, including focus during identity check", flush=True)

        button(welcome(page), "关闭使用指南").click()
        with page.expect_response(response_for(PROFILES, "GET")):
            page.reload()
        expect(page.locator(".home-page")).to_be_visible()
        expect(welcome(page)).to_have_count(0)
        assert record(page, account_id)["status"] == "PAUSED"
        show_guide(page)
        button(page, "继续新手引导 →").click()
        expect(welcome(page)).to_be_visible()
        print("PASS D dismiss, reload and resume via Usage Guide", flush=True)

        button(page, "开始探索 →").click()
        expect(page.get_by_role("dialog", name="先为孩子建立一个阅读档案")).to_be_visible()
        first_id = add_profile(page, "小纸船", in_guide=True)
        button(page, "去选绘本 →").click()
        expect(page.get_by_role("heading", name=TITLE, exact=True)).to_be_visible()
        button(page, "开始阅读").click()
        expect(page).to_have_url(re.compile(r"#reader/\d+$"))
        expect(page.get_by_text("听听芽芽的提问", exact=True)).to_be_visible()
        button(page, "下一条").click()
        expect(page.get_by_text("说说孩子的想法", exact=True)).to_be_visible()
        button(page, "下一条").click()
        expect(page.get_by_text("结束这次共读", exact=True)).to_be_visible()
        button(page, "知道了").click()
        button(page, "下一页").click()
        button(page, "完成阅读并生成小结").click()
        expect(page.get_by_role("heading", name="阅读之后，发现孩子的成长")).to_be_visible(timeout=20_000)
        assert record(page, account_id, first_id)["step"] == "summary"
        page.screenshot(path=screenshots / "desktop-onboarding-ready.png", animations="disabled")
        button(page, "完成引导 ✓").click()
        assert record(page, account_id) == record(page, account_id, first_id) == COMPLETED
        button(page, "关闭阅读完成窗口").click()
        show_home(page)
        expect(welcome(page)).to_have_count(0)
        print("PASS E create child, select book, three co-reading tips, backend READY and complete", flush=True)

        second_id = add_profile(page, "小树叶")
        switch = page.locator(".child-switch select")
        switch.select_option(str(second_id))
        assert record(page, account_id, second_id) is None
        button(page.get_by_role("complementary"), "使用指南").click()
        button(page, "重新体验新手引导").click()
        expect(welcome(page)).to_be_visible()
        button(page, "开始探索 →").click()
        page.get_by_role("radio", name=re.compile("小树叶")).check()
        button(page, "使用已有档案").click()
        expect(page.get_by_role("dialog", name="选一本绘本，开始第一次共读")).to_be_visible()
        assert record(page, account_id, second_id)["step"] == "books"
        assert record(page, account_id, first_id) == COMPLETED
        print("PASS F sibling isolation and use existing profile; cross-account isolation in C", flush=True)


def fail_once(page, path, status):
    page.route("**" + path, lambda req: req.fulfill(status=status, json={
        "error": {"code": "DEPENDENCY_UNAVAILABLE", "message": "暂时不可用"},
    }), times=1)


def registration_failures(browser, origin):
    with desktop(browser, origin, "#auth") as page:
        fail_once(page, PROFILES, 503)
        account_id = register(page, credentials("profiles-retry"))
        expect(page).to_have_url(re.compile(r"#home$"))
        expect(page.locator(".home-page")).to_be_visible()
        expect(welcome(page)).to_have_count(0)
        assert record(page, account_id) == WELCOME
        # Restore the signed-in registration snapshot from before its home navigation.
        page.goto(origin + "/#auth")
        with page.expect_response(response_for(PROFILES, "GET")) as profiles:
            page.reload()
        assert profiles.value.status == 200
        expect(welcome(page)).to_be_visible()
        page.goto(origin + "/#library")
        expect(welcome(page)).to_have_count(0)
        show_home(page)
        expect(welcome(page)).to_be_visible()

    for path, name in [(IDENTITY, "identity-failure"), (LOGIN, "login-failure")]:
        with desktop(browser, origin, "#auth") as page:
            account = credentials(name)
            fail_once(page, path, 503)
            account_id = register(page, account)
            expect(page.get_by_role("status").filter(has_text="账号已创建，自动登录未完成")).to_be_visible()
            expect(button(page, "登录知芽")).to_be_visible()
            assert record(page, account_id) is None
            expect(welcome(page)).to_have_count(0)
            submit(page, account)
            expect(page).to_have_url(re.compile(r"#library$"))
            show_home(page)
            expect(welcome(page)).to_have_count(0)
            assert record(page, account_id) is None
    print("PASS G profiles failure/reload, route restoration, identity and auto-login failures", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "frontend/dist")
    parser.add_argument("--screenshots", type=Path, required=True)
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory() as scratch, MonkeyPatch.context() as env:
        directory = Path(scratch)
        database = directory / "onboarding.sqlite3"
        seed_fixture(database)
        with closing(connect(database)) as db, db:
            db.execute("""INSERT INTO story_pages (version_id, page_no, body_text, image_ref)
                          VALUES (11, 2, '纸船停在一片荷叶旁。', 'fixture-no-image')""")
            db.execute("UPDATE story_pages SET default_next_page_number=2 WHERE version_id=11 AND page_no=1")
        env.setenv("ZHIYA_DB_PATH", str(database))
        # Only the provider is synthetic. Report generation, validation and storage are real.
        async def generate(_adapter, request):
            if request.system_prompt == SUMMARY_SELECTION_PROMPT:
                return ModelGenerateResult(success=True, text='{"suggestionId":"NONE"}')
            return ModelGenerateResult(success=False, error_code="API_ERROR")

        env.setattr(ModelAdapter, "generate", generate)
        application = create_app(Settings(), SpeechSettings())
        with local_app(directory, application=application, static_directory=args.dist) as (origin, pin), sync_playwright() as driver:
            with driver.chromium.launch(channel="chrome", args=["--ignore-certificate-errors-spki-list=" + pin]) as browser:
                print(f"Chrome {browser.version}; desktop public build over loopback HTTPS", flush=True)
                ordinary_login_and_cache_conflict(browser, origin, args.screenshots)
                full_flow(browser, origin, args.screenshots)
                registration_failures(browser, origin)


if __name__ == "__main__":
    main()
