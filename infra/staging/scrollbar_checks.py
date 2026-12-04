"""Verify native scrolling with the styles served by both application entries."""

from playwright.sync_api import expect


def load_scroll_fixture(page, url):
    page.goto(url)
    page.wait_for_function("getComputedStyle(document.documentElement).scrollbarWidth === 'none'")
    page.evaluate("""() => {
        document.body.insertAdjacentHTML('afterbegin', `
            <div id="scroll-check" style="position:absolute;inset:0 0 auto;height:2400px;z-index:10000;background:white">
                <div id="scroll-check-inner" tabindex="0" style="width:280px;height:150px;overflow:auto">
                    <div style="height:900px">Reading history</div>
                </div>
                <div id="scroll-check-books" tabindex="0" style="width:280px;height:100px;overflow-x:auto">
                    <div style="width:900px;height:60px">Picture books</div>
                </div>
                <section id="scroll-check-modal" class="modal-card" role="dialog" aria-label="Reading summary"
                    hidden style="position:fixed;inset:70px auto auto 16px;width:260px;height:160px;overflow:auto">
                    <div style="height:700px">Reading summary</div>
                </section>
                <dialog id="scroll-check-drawer" aria-label="Navigation drawer" style="height:160px;overflow:auto">
                    <div style="height:700px">Navigation</div>
                </dialog>
            </div>`);
    }""")


def assert_scrollbar_hidden(element):
    assert element.evaluate("""el => {
        const style = getComputedStyle(el);
        return style.scrollbarWidth === 'none' &&
            getComputedStyle(el, '::-webkit-scrollbar').display === 'none';
    }""")


def check_native_scrolling(browser, origin, storage_state):
    desktop = browser.new_page(ignore_https_errors=True, viewport={"width": 1440, "height": 900})
    load_scroll_fixture(desktop, origin + "/#auth")
    inner = desktop.locator("#scroll-check-inner")
    books = desktop.locator("#scroll-check-books")
    for element in (desktop.locator("html"), desktop.locator("body"), inner, books):
        assert_scrollbar_hidden(element)
    assert desktop.evaluate("document.documentElement.clientWidth === innerWidth")

    desktop.mouse.move(500, 300)
    desktop.mouse.wheel(0, 180)
    desktop.wait_for_function("scrollY > 0")
    desktop.evaluate("scrollTo({ top: 0, behavior: 'instant' })")
    inner.hover()
    desktop.mouse.wheel(0, 110)
    desktop.wait_for_function("document.getElementById('scroll-check-inner').scrollTop > 0")
    assert desktop.evaluate("scrollY") == 0

    inner.press("End")
    expect(inner).to_have_js_property("scrollTop", 750)
    inner.press("Home")
    expect(inner).to_have_js_property("scrollTop", 0)
    inner.press("ArrowDown")
    desktop.wait_for_function("document.getElementById('scroll-check-inner').scrollTop > 0")
    inner.press("PageDown")
    desktop.wait_for_function("document.getElementById('scroll-check-inner').scrollTop >= 100")
    inner.press("PageUp")
    desktop.wait_for_function("document.getElementById('scroll-check-inner').scrollTop < 100")
    books.hover()
    desktop.mouse.wheel(160, 0)
    desktop.wait_for_function("document.getElementById('scroll-check-books').scrollLeft > 0")

    modal = desktop.locator("#scroll-check-modal")
    fixture = desktop.locator("#scroll-check")
    before = fixture.bounding_box()["width"]
    modal.evaluate("el => { el.hidden = false; el.setAttribute('aria-modal', 'true'); }")
    assert_scrollbar_hidden(modal)
    expect(desktop.locator("html")).to_have_css("overflow-y", "hidden")
    assert fixture.bounding_box()["width"] == before
    desktop.mouse.move(500, 300)
    desktop.mouse.wheel(0, 180)
    modal.hover()
    desktop.mouse.wheel(0, 140)
    desktop.wait_for_function("document.getElementById('scroll-check-modal').scrollTop > 0")
    assert desktop.evaluate("scrollY") == 0
    modal.evaluate("el => { el.hidden = true; el.removeAttribute('aria-modal'); }")
    assert fixture.bounding_box()["width"] == before
    desktop.mouse.move(500, 300)
    desktop.mouse.wheel(0, 180)
    desktop.wait_for_function("scrollY > 0")

    drawer = desktop.locator("#scroll-check-drawer")
    drawer.evaluate("el => el.showModal()")
    assert_scrollbar_hidden(drawer)
    expect(desktop.locator("html")).to_have_css("overflow-y", "hidden")
    drawer.hover()
    desktop.mouse.wheel(0, 130)
    desktop.wait_for_function("document.getElementById('scroll-check-drawer').scrollTop > 0")
    drawer.evaluate("el => el.close()")
    assert fixture.bounding_box()["width"] == before
    desktop.close()

    phone = browser.new_page(ignore_https_errors=True, viewport={"width": 390, "height": 844},
                             is_mobile=True, has_touch=True, storage_state=storage_state)
    load_scroll_fixture(phone, origin + "/mobile.html#library")
    expect(phone.locator(".library-shell")).to_be_attached()
    for selector in ("html", "body", "#scroll-check-inner", "#scroll-check-books"):
        assert_scrollbar_hidden(phone.locator(selector))
    touch = phone.context.new_cdp_session(phone)

    def swipe(start, end):
        x, y = start
        touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        for step in range(1, 9):
            point = {"x": x + (end[0] - x) * step / 8, "y": y + (end[1] - y) * step / 8}
            touch.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [point]})
        touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    swipe((100, 125), (100, 28))
    phone.wait_for_function("document.getElementById('scroll-check-inner').scrollTop > 0")
    swipe((240, 200), (45, 200))
    phone.wait_for_function("document.getElementById('scroll-check-books').scrollLeft > 0")
    modal = phone.locator("#scroll-check-modal")
    modal.evaluate("el => { el.hidden = false; el.setAttribute('aria-modal', 'true'); }")
    assert_scrollbar_hidden(modal)
    swipe((135, 201), (135, 110))
    phone.wait_for_function("document.getElementById('scroll-check-modal').scrollTop > 0")
    assert phone.evaluate("scrollY") == 0
    phone.close()
