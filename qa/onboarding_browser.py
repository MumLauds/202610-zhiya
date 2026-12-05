"""Desktop and mobile onboarding against a public build, HTTPS, FastAPI, and disposable SQLite."""
import argparse
import json
from functools import partial
import httpx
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
from verify import local_app, seed_fixture
from app.adapters.model import ModelAdapter
from app.config import Settings
from app.main import create_app
from app.model_gateway import ModelGateway
from app.schemas.agent import ModelGenerateResult
from app.services.reading_report_content import SUMMARY_SELECTION_PROMPT
from app.services.story_media import SEED_COVER_SOURCE_REF
from app.services.yaya_agent_config import MODEL, YayaSettings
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
    return page.get_by_role("complementary", name="欢迎来到知芽！")


def verify_fullscreen_tip(page):
    toggle = page.locator("[data-guide=header-fullscreen]")
    expect(toggle).to_have_attribute("data-guide-active", "")
    expect(welcome(page).get_by_text(re.compile("点右上角头像旁亮起的全屏按钮"))).to_be_visible()
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(welcome(page)).to_be_visible()
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "false")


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
    page.locator(".site-header [data-guide=header-help]").click()
    expect(page.get_by_role("dialog", name="使用指南")).to_be_visible()

def show_home(page):
    button(page, "首页").click()
    expect(page.get_by_role("button", name="首页", exact=True)).to_have_attribute("aria-current", "page")
    expect(page.locator(".home-page")).to_be_visible()


def add_profile(page, nickname):
    if not page.url.endswith("#account/children"):
        button(page, "个人中心").click()
        button(page, "儿童档案").click()
    page.locator("[data-guide=profile-add]").click()
    page.get_by_label("昵称", exact=True).fill(nickname)
    with page.expect_response(response_for(PROFILES, "POST")) as result:
        button(page, "保存档案").click()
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
            expect(avatar).to_be_visible()
            for width, height in ((1024, 600), (390, 800), (370, 800), (360, 800), (320, 800), (270, 800)):
                mobile.set_viewport_size({"width": width, "height": height})
                assert avatar.evaluate("""el => {
                    const box = el.getBoundingClientRect(), header = el.closest('header').getBoundingClientRect();
                    return box.left >= header.left && box.right <= header.right &&
                        el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
                }"""), f"Mobile profile button clipped at {width}px"
        button(page, "个人中心").click()
        button(page, "个人资料").click()
        page.evaluate("Object.defineProperty(document, 'fullscreenEnabled', { value: false, configurable: true })")
        button(page, "进入全屏").click()
        expect(button(page, "退出视口模式")).to_be_visible()
        button(page, "退出登录").click()
        expect(button(page, "登录知芽")).to_be_visible()
        button(page.locator(".standalone-fullscreen-exit"), "退出视口模式").click()
        expect(page.locator("html")).not_to_have_attribute("data-zhiya-fullscreen", "viewport")
        expect(button(page, "进入全屏")).to_have_count(0)
        print("PASS fullscreen exit after sign-out and mobile top bar at 270–1024px", flush=True)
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


def bubble(page, title):
    return page.get_by_role("complementary", name=title, exact=True)


def shot(page, target, path):
    expect(target).to_be_visible(timeout=20000)
    target.scroll_into_view_if_needed()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert target.evaluate("""card => {
        const { left, width, bottom } = card.getBoundingClientRect()
        return card.contains(document.elementFromPoint(left + width / 2, bottom - 8))
    }"""), f"Guide card is covered or clipped: {path.name}"
    page.screenshot(path=path, animations="disabled")


def arrow_points_at(page, guide, target, direction):
    expect(target).to_have_attribute("data-guide-active", "")
    expect(guide).to_have_attribute("data-arrow", direction)
    page.wait_for_function("""([guide, target]) => {
        const tip = guide.getBoundingClientRect()
        const control = target.getBoundingClientRect()
        const arrow = getComputedStyle(guide, '::after')
        if (guide.dataset.arrow === 'left') {
            return guide.getAnimations().every(animation => animation.playState !== 'running')
                && parseFloat(arrow.left) < 0
                && Math.abs(tip.top + guide.clientTop + parseFloat(arrow.top) - (control.top + control.height / 2)) < 3
        }
        return Math.abs(tip.left + guide.clientLeft + parseFloat(arrow.left) - (control.left + control.width / 2)) < 3
    }""", arg=[guide.element_handle(), target.element_handle()], timeout=5000)


def desktop_reading(page, screenshots):
    page.locator("[data-guide=library-start-reading]").click()
    expect(page).to_have_url(re.compile(r"#reader/\d+$"))
    question = bubble(page, "听听芽芽的提问")
    shot(page, question, screenshots / "05-desktop-question.png")
    assert question.locator("..").locator("[data-guide=reader-yaya-question]").count() == 1
    button(question, "下一条").click()
    share = bubble(page, "轮到宝贝分享啦")
    arrow_points_at(page, share, page.locator("[data-guide=reader-answer-input]"), "down")
    shot(page, share, screenshots / "06-desktop-compose.png")
    expect(page.locator("[data-guide=reader-answer-input]")).to_be_enabled()
    assert page.locator("[data-guide-active][data-guide=reader-mic]").count() == 1
    assert page.locator("[data-guide-active][data-guide=reader-sticker]").count() == 1
    button(share, "下一条").click()
    finish = bubble(page, "完成本次共读")
    arrow_points_at(page, finish, button(page, "结束本次阅读"), "left")
    shot(page, finish, screenshots / "07-desktop-finish.png")
    expect(page.locator("[data-guide-active][data-guide=reader-complete]")).to_be_enabled()
    button(finish, "知道了").click()
    button(page, "下一页").click()
    button(page, "完成阅读并生成小结").click()
    summary = bubble(page, "太棒啦！你和宝贝完成了一次温暖的共读。")
    shot(page, summary, screenshots / "08-desktop-ready.png")
    return summary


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
        assert pending_profiles == [(0, "#auth")] and events.count(("GET", IDENTITY, 200)) == 1
        assert record(page, account_id) == WELCOME
        verify_fullscreen_tip(page)
        assert welcome(page).evaluate("""card => {
            const copy = card.closest('.home-copy')
            const artwork = copy.parentElement.querySelector('.hero-book-stage')
            return Number(getComputedStyle(copy).zIndex) > Number(getComputedStyle(artwork).zIndex)
        }"""), "The welcome card must paint above the homepage book artwork"
        shot(page, welcome(page), screenshots / "01-desktop-welcome.png")
        help_entry = page.locator(".site-header [data-guide=header-help]")
        assert welcome(page).locator("img").first.evaluate("image => image.decode().then(() => image.naturalWidth > 0)")
        help_entry.click()
        expect(page.get_by_role("dialog", name="使用指南")).to_be_visible()
        expect(page).to_have_url(re.compile(r"#home$"))
        page.screenshot(path=screenshots / "02-desktop-usage-guide.png", animations="disabled")
        button(page, "关闭使用指南").click()
        button(welcome(page), "暂时看看").click()
        with page.expect_response(response_for(PROFILES, "GET")):
            page.reload()
        expect(page.locator(".home-page")).to_be_visible()
        expect(welcome(page)).to_have_count(0)
        assert record(page, account_id)["status"] == "PAUSED"
        show_guide(page)
        button(page, "继续新手引导 →").click()
        expect(welcome(page)).to_be_visible()
        print("PASS registration, window focus, global guide, pause, refresh and resume", flush=True)

        button(welcome(page), "开始探索").click()
        expect(page).to_have_url(re.compile(r"#account/children$"))
        profile_guide = bubble(page, "先为孩子准备一个阅读档案")
        arrow_points_at(page, profile_guide, button(page, "新增档案"), "up")
        shot(page, profile_guide, screenshots / "03a-desktop-add-profile.png")
        first_id = add_profile(page, "小纸船")
        permission = page.locator(".child-card").filter(has_text="小纸船").get_by_role("region", name="芽芽智能共读授权")
        guide = bubble(permission, "和芽芽聊聊故事")
        shot(page, guide, screenshots / "03-desktop-consent.png")
        assert record(page, account_id, first_id)["step"] == "consent"
        expect(permission.get_by_role("status")).to_contain_text("未授权")
        memory = page.locator(".child-card").filter(has_text="小纸船").get_by_role("region", name="芽芽长期记忆")
        expect(memory.get_by_role("status")).to_contain_text("不在试运行范围")
        memory_state = page.evaluate("async path => (await (await fetch(path)).json()).data",
                                     f"{PROFILES}/{first_id}/memory-settings")
        assert memory_state["enabled"] is True and memory_state["hasConsent"] is False
        button(permission, "管理授权").click()
        button(permission, "了解并授权").click()
        notice = page.get_by_role("dialog", name="芽芽智能共读授权说明")
        notice.get_by_role("checkbox").check()
        consent_path = f"{PROFILES}/{first_id}/yaya-consent"
        with page.expect_response(response_for(consent_path, "GET")) as checked:
            button(notice, "确认授权").click()
        assert checked.value.json()["data"]["status"] == "ACTIVE"
        expect(permission.get_by_role("status")).to_contain_text("授权已完成")
        expect(memory.get_by_role("status")).not_to_contain_text("记忆已开启")
        with page.expect_response(response_for(consent_path, "GET")) as checked:
            button(permission, "撤回授权").click()
        assert checked.value.json()["data"]["status"] == "NOT_GRANTED"
        expect(permission.get_by_role("status")).to_contain_text("未授权")
        button(guide, "暂时跳过").click()

        cover = bubble(page, "来选一本喜欢的绘本")
        carousel = page.get_by_role("region", name="绘本轮播")
        center = carousel.locator('.wheel-book[aria-current="true"]')
        arrow_points_at(page, cover, center, "down")
        first_book = center.get_attribute("aria-label")
        button(carousel, "切换到下一本").click()
        expect(center).not_to_have_attribute("aria-label", first_book)
        arrow_points_at(page, cover, center, "down")
        shot(page, cover, screenshots / "04-desktop-book-cover.png")
        button(cover, "先看详情").click()
        shot(page, bubble(page, "看看这本绘本"), screenshots / "04b-desktop-book-detail-tip.png")
        expect(page.locator("[data-guide-active][data-guide=library-book-detail]")).to_be_enabled()
        button(page, "查看详情").click()
        expect(bubble(page, "芽芽陪你一起读")).to_be_visible()
        expect(page).to_have_url(re.compile(r"#detail/(?:api/)?\d+$"))
        summary = desktop_reading(page, screenshots)
        assert record(page, account_id, first_id)["step"] == "summary"
        button(summary, "去成长记录看看").click()
        expect(page).to_have_url(re.compile(r"#account/growth$"))
        assert record(page, account_id, first_id) == COMPLETED
        sidebar = page.locator(".account-sidebar")
        expect(button(sidebar, "使用指南")).to_have_count(0)
        show_guide(page)
        button(page, "关闭使用指南").click()
        page.screenshot(path=screenshots / "08b-desktop-growth-sidebar.png", animations="disabled")

        second_id = add_profile(page, "小树叶")
        page.locator(".child-switch select").select_option(str(second_id))
        assert record(page, account_id, second_id) is None
        show_guide(page)
        button(page, "重新体验新手引导").click()
        button(welcome(page), "开始探索").click()
        second = page.locator(".child-card").filter(has_text="小树叶")
        button(second, "用这个档案继续").click()
        expect(bubble(second, "和芽芽聊聊故事")).to_be_visible()
        assert record(page, account_id, first_id) == COMPLETED
        assert record(page, account_id, second_id)["step"] == "consent"
        expect(second.locator("[data-consent-state]")).to_have_attribute("data-consent-state", "NOT_GRANTED")
        print("PASS desktop authorization reread and revoke, independent memory, sibling isolation, covers, reading and READY", flush=True)


def mobile_flow(browser, origin, screenshots):
    with browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN", is_mobile=True, has_touch=True, service_workers="block") as ctx:
        ctx.route("**/*", lambda req: req.continue_() if req.request.url.startswith(origin + "/") else req.abort())
        page = ctx.new_page()
        page.set_default_timeout(12000)
        page.goto(origin + "/mobile.html")
        expect(button(page, "登录知芽")).to_be_visible()
        account_id = register(page, credentials("mobile"))
        expect(page).to_have_url(re.compile(r"/mobile\.html"))
        verify_fullscreen_tip(page)
        shot(page, welcome(page), screenshots / "09a-mobile-welcome.png")
        page.locator("[data-guide=header-help]").click()
        expect(page.get_by_role("dialog", name="使用指南")).to_be_visible()
        button(page, "关闭使用指南").click()
        button(welcome(page), "开始探索").click()
        expect(page).to_have_url(re.compile(r"#profile$"))
        page.get_by_label("昵称", exact=True).fill("手机小纸船")
        with page.expect_response(response_for(PROFILES, "POST")) as created:
            button(page, "创建档案").click()
        profile_id = created.value.json()["data"]["childProfileId"]
        permission = bubble(page, "和芽芽聊聊故事")
        shot(page, permission, screenshots / "09b-mobile-consent.png")
        button(permission, "暂时跳过").click()
        cover = bubble(page, "来选一本喜欢的绘本")
        shot(page, cover, screenshots / "09c-mobile-books.png")
        page.locator("[data-guide-active][data-guide=mobile-book-detail]").click()
        expect(bubble(page, "芽芽陪你一起读")).to_be_visible()
        button(page, "开始阅读").click()
        question = bubble(page, "听听芽芽的提问")
        expect(question).to_have_count(0)
        button(page, "请芽芽起个头").click()
        shot(page, question, screenshots / "09d-mobile-question.png")
        button(question, "下一条").click()
        share = bubble(page, "轮到宝贝分享啦")
        arrow_points_at(page, share, page.locator("[data-guide=reader-answer-input]"), "down")
        shot(page, share, screenshots / "09e-mobile-compose.png")
        button(share, "下一条").click()
        button(page, "下一页 →").click()
        finish = bubble(page, "完成本次共读")
        shot(page, finish, screenshots / "09f-mobile-finish.png")
        button(page, "完成阅读").click()
        expect(page.get_by_role("heading", name="阅读小结", exact=True)).to_be_visible()
        if button(page, "刷新小结").is_visible():
            session_path = API + "reading-sessions/" + page.url.rsplit("/", 1)[-1]
            page.wait_for_function("""async path => {
                const response = await fetch(path, {cache: 'no-store'})
                return response.ok && (await response.json()).data.report?.status === 'READY'
            }""", arg=session_path, timeout=20000)
            button(page, "刷新小结").click()
        summary = bubble(page, "太棒啦！你和宝贝完成了一次温暖的共读。")
        shot(page, summary, screenshots / "09g-mobile-ready.png")
        button(summary, "完成引导").click()
        assert record(page, account_id, profile_id) == COMPLETED
        print("PASS mobile public registration through consent skip, book, chat, finish and READY", flush=True)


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


def guide_application(directory, env, *, all_families=False):
    database = directory / "onboarding.sqlite3"
    seed_fixture(database)
    with closing(connect(database)) as db, db:
        db.execute("""INSERT INTO story_pages (version_id, page_no, body_text, image_ref)
                      VALUES (11, 2, '纸船停在一片荷叶旁。', 'fixture-no-image')""")
        db.execute("UPDATE story_pages SET default_next_page_number=2 WHERE version_id=11 AND page_no=1")
        db.execute("INSERT INTO storybooks VALUES (12,NULL,'LIBRARY',1)")
        db.execute("""INSERT INTO story_versions (id,storybook_id,version_no,title,topics_json,
                      age_min,age_max,license_note,status,reviewed_by_id,reviewed_at,created_at,branching)
                      SELECT 12,12,version_no,'纸船去旅行',topics_json,age_min,age_max,license_note,status,
                      reviewed_by_id,reviewed_at,created_at,branching FROM story_versions WHERE id=11""")
        db.execute("""INSERT INTO story_pages (version_id,page_no,body_text,image_ref,default_next_page_number)
                    SELECT 12,page_no,body_text,image_ref,default_next_page_number FROM story_pages WHERE version_id=11 ORDER BY page_no DESC""")
        fixtures = [
            (11, "PIC-B01_小狐狸的雨伞", ("小狐狸站在门口，看着外面的雨。", "小狐狸拿着红伞走进雨里。")),
            (12, "PIC-B02_青蛙的音乐会", ("青蛙坐在荷叶上听雨。", "大家听见池塘里响起音乐。")),
        ]
        for version, image, passages in fixtures:
            db.execute("UPDATE story_versions SET source_ref=?, title=? WHERE id=?",
                       (SEED_COVER_SOURCE_REF, image.split("_", 1)[1], version))
            db.executemany("UPDATE story_pages SET body_text=?, image_ref=? WHERE version_id=? AND page_no=?",
                           [(text, f"内页/{image}/{image}-P{number}.png", version, number)
                            for number, text in enumerate(passages, start=1)])
    mapping = directory / "guide-cover-map.json"
    mapping.write_text(json.dumps([{"storybook_id": version, "cover_path": f"{image}.png"}
                                   for version, image, _ in fixtures], ensure_ascii=False), encoding="utf-8")
    env.setenv("ZHIYA_COVER_MAPPING_PATH", str(mapping))
    env.setenv("ZHIYA_DB_PATH", str(database))
    env.setenv("YAYA_MEMORY_ENABLED", "true")
    # Only the provider is synthetic. Report generation, validation and storage are real.
    async def generate(_adapter, request):
        if request.system_prompt == SUMMARY_SELECTION_PROMPT:
            return ModelGenerateResult(success=True, text='{"suggestionId":"NONE"}')
        if "候选问句" in request.context_text:
            return ModelGenerateResult(success=True, text="1")
        return ModelGenerateResult(success=False, error_code="API_ERROR")

    env.setattr(ModelAdapter, "generate", generate)
    gateway = Settings(model_api_url="https://ws-guide-fixture.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                       model_api_key="synthetic-provider-placeholder", model_name=MODEL)
    def fake_gateway(request):
        assert request.url.host.endswith(".invalid") or request.url.host == "ws-guide-fixture.cn-beijing.maas.aliyuncs.com"
        return httpx.Response(200, json={"model": MODEL, "choices": [{"finish_reason": "stop",
            "message": {"role": "assistant", "content": json.dumps({"reply": "我们再看看故事里的小线索吧。", "next_action": "RESPOND"}, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10}})

    env.setattr("app.main.ModelGateway", partial(ModelGateway, transport=httpx.MockTransport(fake_gateway)))
    # Browser regression guardians use the legacy adapter. The local preview can exercise authorized Agent 2.0.
    ai = YayaSettings(mode="default" if all_families else "allowlist", guardians=frozenset({9000}),
                      model=gateway, ledger_secret="isolated-guide-" * 3)
    return create_app(Settings(model_api_url="https://fixture.invalid/model", model_api_key="isolated"),
                             SpeechSettings(), yaya_settings=ai)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "frontend/dist")
    parser.add_argument("--screenshots", type=Path, required=True)
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory() as scratch, MonkeyPatch.context() as env:
        directory = Path(scratch)
        application = guide_application(directory, env)
        with local_app(directory, application=application, static_directory=args.dist) as (origin, pin), sync_playwright() as driver:
            with driver.chromium.launch(channel="chrome", args=["--ignore-certificate-errors-spki-list=" + pin]) as browser:
                print(f"Chrome {browser.version}; desktop and mobile public build over loopback HTTPS", flush=True)
                ordinary_login_and_cache_conflict(browser, origin, args.screenshots)
                full_flow(browser, origin, args.screenshots)
                mobile_flow(browser, origin, args.screenshots)
                registration_failures(browser, origin)


if __name__ == "__main__":
    main()
