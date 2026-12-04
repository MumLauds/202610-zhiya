"""Check the illustrated loading states on the isolated public desktop and mobile entries."""
from playwright.sync_api import expect


def check_profile_submit(page, origin):
    page.goto(origin + "/#account/children")
    page.get_by_role("button", name="编辑档案").first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("昵称").fill("合成小叶")
    held = []
    page.route("**/api/v1/child-profiles/*", lambda route: held.append(route))
    dialog.get_by_role("button", name="保存档案").click()
    expect(dialog.get_by_role("button", name="正在保存…")).to_be_disabled()
    expect(page.locator("dialog.yaya-loading[open]")).to_have_count(0)
    assert len(held) == 1
    held.pop().fulfill(status=422, json={"error": {"code": "VALIDATION_ERROR", "message": "请核对档案"}})
    expect(dialog.get_by_role("button", name="保存档案")).to_be_enabled()


def check_loading_states(desktop, phone, origin, version, title, screenshots=None):
    for mobile, context in ((False, desktop), (True, phone)):
        page = context.new_page()
        try:
            if mobile:
                page.set_viewport_size({"width": 390, "height": 844})
            held = []
            page.route(f"**/api/v1/story-versions/{version}", lambda route: held.append(route))
            route = f"/mobile.html#book/{version}" if mobile else f"/#detail/api/{version}"
            page.goto(origin + route)
            overlay = page.get_by_role("dialog", name="正在准备绘本……")
            expect(overlay).to_be_visible()
            expect(page.locator(".yaya-loading--overlay[open]")).to_have_count(1)
            assert overlay.evaluate("dialog => dialog.matches(':modal')")
            art = overlay.locator(".yaya-loading__art")
            # Decode the actual production asset before inspecting poses or taking a screenshot.
            asset = art.locator(".yaya-face--wait").evaluate("""async el => {
                const url = getComputedStyle(el).backgroundImage.match(/url\\(["']?(.*?)["']?\\)/)[1];
                const img = new Image(); img.src = url; await img.decode();
                return [img.naturalWidth, img.naturalHeight];
            }""")
            assert asset == [896, 1216]
            book_loaded = art.locator("image").evaluate("""async el => {
                const image = new Image(); image.src = el.href.baseVal; await image.decode();
                return [image.naturalWidth, image.naturalHeight];
            }""")
            assert book_loaded == [640, 160]
            poses = art.locator(".yaya-face")
            positions = poses.evaluate_all("els => els.map(el => getComputedStyle(el).backgroundPosition)")
            # Chrome can serialize zero offsets as either 0px or 0% after CSS minification.
            corners = [tuple("0%" if value == "0px" else value for value in pos.split()) for pos in positions]
            assert corners == [("0%", "0%"), ("100%", "0%"), ("0%", "100%"), ("100%", "100%")], positions
            page.emulate_media(reduced_motion="no-preference")
            for ms, expected in ((0, [1, 0, 0, 0]), (2010, [0, 1, 0, 0]), (3300, [0, 0, 1, 0]), (4980, [0, 0, 0, 1])):
                opacity = art.evaluate("""(el, ms) => Array.from(el.querySelectorAll('.yaya-face'), face => {
                    const animation = face.getAnimations()[0]; animation.pause(); animation.currentTime = ms;
                    return Number(getComputedStyle(face).opacity);
                })""", ms)
                assert opacity == expected, (ms, opacity)
                if screenshots:
                    screenshots.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=screenshots / f"loading-{'mobile' if mobile else 'desktop'}-{ms}.png")
            page.emulate_media(reduced_motion="reduce")
            assert art.evaluate("el => el.getAnimations({subtree:true}).length") == 0
            expect(art.locator(".yaya-face--wait")).to_have_css("opacity", "1")
            assert len(held) == 1
            if mobile:
                held.pop().fulfill(status=503, json={"error": {"code": "SERVICE_UNAVAILABLE", "message": "绘本服务暂不可用"}})
                expect(page.locator(".inline-error").first).to_be_visible()
            else:
                held.pop().continue_()
                expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
            expect(overlay).to_have_count(0)
            if not mobile:
                # Hold the actual submit at the browser boundary; no provider is invoked.
                page.goto(origin + "/#workshop")
                page.locator(".quick-entry").click()
                page.get_by_text("仅生成故事正文", exact=True).click()
                page.route("**/api/v1/story-generation-jobs", lambda route: held.append(route))
                page.locator(".workshop-submit").click()
                job = page.locator(".workshop-loading-state")
                expect(job.locator("dialog[open]")).to_be_visible()
                job.get_by_role("button", name="查看任务进度").click()
                expect(job.locator(".yaya-loading--book")).to_be_visible()
                expect(page.locator(".yaya-loading--overlay[open]")).to_have_count(0)
                assert len(held) == 1 and held[0].request.method == "POST"
                held.pop().fulfill(status=422, json={"error": {"code": "VALIDATION_ERROR", "message": "草稿条件无效"}})
                expect(page.get_by_role("button", name="调整条件后重试")).to_be_visible()
                expect(job).to_have_count(0)
                page.route("**/api/v1/reading-sessions?*", lambda route: held.append(route))
                page.evaluate("location.hash = 'account/shelf'")
                shelf = page.locator(".family-shelf-section .yaya-loading").first
                expect(shelf).to_be_visible()
                expect(page.locator(".family-shelf-toolbar")).to_be_visible()
                expect(page.locator("dialog.yaya-loading[open]")).to_have_count(0)
                assert len(held) == 1 and "childProfileId=" in held[0].request.url
                page.go_back()
                expect(shelf).to_have_count(0)
                for request in held:
                    request.continue_()
                expect(page.locator(".workshop-page")).to_be_visible()
                expect(page.locator("dialog.yaya-loading[open]")).to_have_count(0)
                check_profile_submit(page, origin)
        finally:
            page.close()
