"""Exercise Chrome caret browsing against the public bundles and the isolated Gate 1 family."""
import argparse
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from functools import partial
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

import gate1_local_browser as gate
from app.api.v1.auth import password_hash

SIZES = ((1440, 900), (1920, 1080), (390, 844), (375, 812))
CLEAR = "rgba(0, 0, 0, 0)"
ADMIN = {"account": "caret-staging-editor", "password": "synthetic-editor-login"}


def edit(page, control):
    """Exercise the browser's editing/IME pipeline without submitting a form."""
    original = control.input_value()
    if page.viewport_size["width"] < 600:
        control.tap()
    else:
        control.click()
    expect(control).to_be_focused()
    expect(control).not_to_have_css("caret-color", CLEAR)
    control.fill("abc")
    control.press("Home")
    control.press("Shift+ArrowRight")
    assert control.evaluate("e => e.value.slice(e.selectionStart, e.selectionEnd)") == "a"
    page.keyboard.insert_text("Z")
    control.press("End")
    control.evaluate("""e => e.addEventListener('compositionupdate', event => {
        e.dataset.composition = event.data
    }, {once:true})""")
    cdp = page.context.new_cdp_session(page)
    try:
        cdp.send("Input.imeSetComposition", {"text": "知", "selectionStart": 1, "selectionEnd": 1})
        expect(control).to_have_attribute("data-composition", "知")
        cdp.send("Input.insertText", {"text": "知芽"})
    finally:
        cdp.detach()
    expect(control).to_have_value("Zbc知芽")
    control.fill(original)
    control.press("Tab")
    expect(control).not_to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(control).to_be_focused()
    assert control.evaluate("e => e.matches(':focus-visible')")
    return control.evaluate("""e => {
        const s = getComputedStyle(e)
        return {caret:s.caretColor, cursor:s.cursor, outline:s.outline, userSelect:s.userSelect}
    }""")


def capture(page, name, target, directory, reference):
    """Click an actual glyph, move the browsing caret and exercise keyboard selection."""
    expect(target).to_be_visible()
    # A heading can intersect the viewport while the fixed mobile navigation still covers it.
    target.evaluate("e => e.scrollIntoView({block: 'center', behavior: 'instant'})")
    point = target.evaluate(r"""e => {
        const bounds = e.getBoundingClientRect()
        const walker = document.createTreeWalker(e, NodeFilter.SHOW_TEXT)
        for (let t; (t = walker.nextNode());) {
            const first = t.textContent.search(/\S/)
            if (first < 0) continue
            const range = new Range()
            range.setStart(t, first); range.setEnd(t, first + 1)
            const r = range.getBoundingClientRect()
            if (r.width && r.height) return {x: r.left - bounds.left + r.width * .2,
                                             y: r.top - bounds.top + r.height / 2}
        }
    }""")
    assert point, name
    target.click(position=point)
    caret = target.evaluate("e => getComputedStyle(e).caretColor")
    assert (caret == CLEAR) == (not reference or name == "home"), (name, caret)
    # Some story text is also a native narration button. Preserve its normal activation.
    if not target.evaluate("e => !!(e.closest('button') || e.querySelector('button'))"):
        inside = "e => e.contains(getSelection().focusNode)"
        assert target.evaluate(inside), (name, "click did not place caret")
        start = page.evaluate("getSelection().focusOffset")
        page.keyboard.press("ArrowRight")
        assert page.evaluate("getSelection().focusOffset") != start, (name, "caret did not move")
        page.keyboard.press("Shift+ArrowRight")
        assert target.evaluate(inside) and page.evaluate("getSelection().toString().length > 0"), (name, "keyboard selection")
        page.keyboard.press("ArrowLeft")
    if directory:
        page.screenshot(path=directory / f"{name}.png", caret="initial", animations="disabled")
    return caret


def check_editing_hosts(page, reference):
    # Production currently uses native controls. Exercise HTML editing inheritance
    # in the same real document, including static islands in rich-text editors.
    page.evaluate("""() => document.body.insertAdjacentHTML('beforeend',
      '<section id="caret-fixture"><div contenteditable><b>编辑文字</b><i contenteditable="false">只读</i></div>'
      + '<div contenteditable="true">编辑</div><div contenteditable="plaintext-only">纯文本</div>'
      + '<input readonly><div role="textbox" aria-readonly="true">只读角色</div></section>')""")
    fixture = page.locator("#caret-fixture")
    try:
        for editor in fixture.locator("div[contenteditable]").all():
            expect(editor).not_to_have_css("caret-color", CLEAR)
            editor.press("End")
            page.keyboard.insert_text("芽")
            expect(editor).to_contain_text("芽")
        expect(fixture.locator("b")).not_to_have_css("caret-color", CLEAR)
        if not reference:
            for static in fixture.locator('i, input, [role="textbox"]').all():
                expect(static).to_have_css("caret-color", CLEAR)
    finally:
        fixture.evaluate("e => e.remove()")


def exercises(page, origin, client, profile, directory, reference):
    results = {"editors": {}}
    phone = page.viewport_size["width"] < 600

    def visit(route):
        page.goto(origin + route)

    def check(name, selector):
        results[name] = capture(page, name, page.locator(selector).first, directory, reference)

    def check_input(name, control):
        results["editors"][name] = edit(page, control)
        if directory:
            page.screenshot(path=directory / f"{name}.png", caret="initial", animations="disabled")

    def login(credentials):
        assert page.context.request.post(origin + "/api/v1/auth/sessions", data=credentials).status == 201
        page.goto("about:blank")

    visit("/#auth")
    check("login", ".auth-card h2")
    check_input("login-input", page.get_by_placeholder("3–64 个字符"))
    page.get_by_role("button", name="注册", exact=True).click()
    check("register", ".auth-card h2")
    check_input("register-input", page.locator('input[autocomplete="new-password"]'))
    check_editing_hosts(page, reference)
    login(gate.ACCOUNT)
    visit("/#home")
    check("home", "#home-title span")
    if not phone:
        check("navigation", ".top-nav [aria-current='page'] span")
    visit("/#library")
    check("library", "#library-title")
    visit(f"/#detail/api/{gate.VERSION}")
    check("detail", ".detail-summary")
    if phone:
        visit("/mobile.html#home")
        check("mobile-home", ".inner-page-head h1")
        visit("/mobile.html#library")
        check("mobile-library", ".inner-page-head h1")
        check_input("mobile-search", page.get_by_placeholder("搜索已加载的书名"))
        visit(f"/mobile.html#book/{gate.VERSION}")
        check("mobile-detail", ".profile-card p")
        sid = gate.post(client, "/reading-sessions", {"childProfileId": profile, "storyVersionId": gate.VERSION,
                                                     "mode": "PARENT_CHILD"})["readingSessionId"]
        visit(f"/mobile.html#reader/{sid}")
        check("reader", ".reading-text")
    else:
        page.get_by_role("button", name="开始阅读", exact=True).click()
        check("reader", ".page-quote:visible")
    check_input("reader-input", page.get_by_label("输入孩子的回答"))
    if phone:
        for _ in range(2):
            with page.expect_response(gate.is_write(f"/reading-sessions/{sid}/events", "PAGE_CHANGED")):
                page.get_by_role("button", name="下一页", exact=False).click()
        page.get_by_role("button", name="完成阅读").click()
        check("summary", ".summary-title h1")
    else:
        page.get_by_role("button", name="结束本次阅读").click()
        check("summary", "#reader-summary-title")
    visit("/mobile.html#original" if phone else "/#workshop")
    check("workshop", ".studio-home-intro p")
    page.locator(".free-entry").click()
    check_input("workshop-input", page.locator("#workshop-free-brief"))
    for section in ("overview", "profile", "children", "shelf", "growth", "plan"):
        visit(f"/#account/{section}")
        check(f"account-{section}", f'[data-account-section="{section}"] .account-hero h1')
        if section == "children":
            page.get_by_role("button", name="编辑档案").first.click()
            check("child-dialog", "#edit-child-title")
            check_input("child-input", page.get_by_role("dialog").get_by_label("昵称"))
            page.keyboard.press("Escape")
        if section == "shelf" and not phone:
            check_input("shelf-search", page.get_by_placeholder("搜索已加载的绘本"))

    # Verify the independently bootstrapped mobile entry and the Teleport outside #app.
    if phone:
        visit("/mobile.html#profile")
        page.locator('.yaya-consent [aria-haspopup="dialog"]').click()
        check("mobile-consent", ".consent-notice p")
        assert page.get_by_role("dialog").evaluate("e => !e.closest('#app')")
        page.keyboard.press("Escape")
    login(ADMIN)
    visit("/#admin/knowledge")
    check("admin", ".management-main h1")
    if phone:
        opener = page.get_by_role("button", name="打开管理导航")
        opener.click()
        expect(page.get_by_role("navigation", name="管理中心导航")).to_be_visible()
        page.keyboard.press("Escape")
        expect(opener).to_be_focused()
    page.get_by_text("＋ 新建知识条目", exact=True).click()
    check_input("admin-editor", page.get_by_label("知识正文"))
    return results


def verify(origin, client, profile, voice, wires, screenshots, *, reference):
    # This DB belongs to gate.launch's temporary directory for this run.
    with closing(sqlite3.connect(os.environ["ZHIYA_DB_PATH"])) as db, db:
        db.execute("INSERT INTO accounts(account,password_hash,role,created_at) VALUES(?,?,'ADMIN',1)",
                   (ADMIN["account"], password_hash(ADMIN["password"])))
    result = {"viewports": {}}
    with sync_playwright() as playwright:
        for width, height in SIZES:
            size = f"{width}x{height}"
            directory = screenshots / size if screenshots else None
            if directory:
                directory.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="zhiya-caret-") as profile_dir:
                default = Path(profile_dir) / "Default"
                default.mkdir()
                (default / "Preferences").write_text(json.dumps({"settings": {"a11y": {
                    "caretbrowsing": {"enabled": True, "show_dialog": False}}}}), encoding="utf-8")
                context = playwright.chromium.launch_persistent_context(
                    profile_dir, channel="chrome", ignore_https_errors=True, locale="zh-CN", reduced_motion="reduce",
                    viewport={"width": width, "height": height}, is_mobile=width < 600, has_touch=width < 600)
                try:
                    page = context.pages[0]
                    page.set_default_timeout(10000)
                    result["chrome"] = context.browser.version
                    result["viewports"][size] = exercises(page, origin, client, profile, directory, reference)
                except Exception as error:
                    error.add_note(f"Viewport {size}, route {page.url}, headings {page.locator('h1:visible,h2:visible').all_text_contents()}")
                    raise
                finally:
                    context.close()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openssl", default="openssl")
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--reference", action="store_true", help="Compare against an unmodified PR #156 build")
    args = parser.parse_args()
    measured = gate.launch(args.openssl, args.screenshots, checks=partial(verify, reference=args.reference))
    print(json.dumps(measured, ensure_ascii=False))
