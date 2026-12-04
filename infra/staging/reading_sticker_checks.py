"""Browser contracts for ordered turns. Responses below are synthetic transport fixtures."""
import json
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def txt(text):
    return {"type": "text", "text": text}


def sticker(code, *, same=False):
    return {"type": "sticker", "sticker_code": code, **({"sameMessage": True} if same else {})}


CASES = [
    ([txt("我觉得小兔子有点害怕"), sticker("scared")], "你留意到了小兔的样子呀。", "comfort_gentle"),
    ([txt("我觉得小熊很难过"), txt("因为他找不到妈妈了")], "你想到小熊难过的原因了呀。", None),
    ([sticker("happy")], "收到你的笑脸啦。", "happy_smile"),
    ([txt("我也有点害怕黑黑的地方"), sticker("hug", same=True)], "我陪着你，我们可以慢慢看。", "hug_comfort"),
]


def fixture_reply(content):
    if '"childTurn":' not in content:
        return None
    context = json.loads(content.split("\n", 1)[1].split("\n\n用户输入：", 1)[0])
    turn = context["childTurn"]
    assert turn["role"] == "child" and context["currentQuotes"]
    for parts, reply, code in CASES:
        if parts == turn["segments"]:
            assert all(turn["labels"].get(s["sticker_code"]) for s in parts if s["type"] == "sticker")
            return {"reply": reply, "next_action": "RESPOND", **({"sticker_code": code} if code else {})}
    raise AssertionError("unexpected synthetic child turn")


def check_composer_layout(page, *, mobile):
    editor = page.get_by_label("输入孩子的回答")
    field = page.locator(".reader-composer-field").filter(has=editor)
    toggle = field.get_by_role("button", name="选择共读表情")
    row = field.locator("..")
    original_size = page.viewport_size
    if mobile:
        # Exercise the smaller available viewport while the multiline editor is focused.
        page.set_viewport_size({"width": 375, "height": 460})
    try:
        editor.fill("第一行")
        editor.press("End")
        editor.press("Enter")
        page.keyboard.insert_text("字")
        expect(editor).to_have_value("第一行\n字")
        editor.fill("")
        editor.press("Tab")
        expect(toggle).to_be_focused()
        assert not toggle.inner_text().strip()
        toggle.press("Space")
        panel = field.get_by_role("group", name="共读表情")
        expect(panel).to_be_visible()
        # Measure after scroll-to-focus has settled. The native textarea and icon have separate hit areas.
        mic, send = row.get_by_role("button").first, row.get_by_role("button", name="告诉芽芽")
        m, e, icon, f, s, popup = [el.bounding_box() for el in (mic, editor, toggle, field, send, panel)]
        assert min(m["width"], m["height"], icon["width"], icon["height"], s["width"], s["height"]) >= 44
        assert m["x"] + m["width"] <= f["x"] <= e["x"] and e["x"] + e["width"] <= icon["x"] + 1
        assert icon["x"] + icon["width"] <= f["x"] + f["width"] + 1 <= s["x"] + 1
        assert abs(icon["y"] + icon["height"]/2 - f["y"] - f["height"]/2) < 2
        assert popup["y"] + popup["height"] <= f["y"] and popup["x"] >= 0
        assert popup["x"] + popup["width"] <= page.viewport_size["width"]
        toggle.press("Escape")
        expect(panel).to_have_count(0)
        expect(toggle).to_be_focused()
    finally:
        if mobile:
            page.set_viewport_size(original_size)


def check_solo_turns(browser, origin, client, profile, wires, screenshots):
    from gate1_local_browser import VERSION, is_write, post

    sid = post(client, "/reading-sessions", {"mode": "PARENT_CHILD", "storyVersionId": VERSION,
                                             "childProfileId": profile})["readingSessionId"]
    route = f"/reading-sessions/{sid}"
    grant = client.put("/api/v1" + route + "/mode-settings", headers={"X-CSRF-Token": client.cookies["zhiya_csrf"]},
                       json={"mode": "CHILD_SOLO", "allowedStoryVersionIds": [VERSION], "timeLimitSeconds": 600})
    assert grant.status_code == 200, grant.text
    post(client, route + "/events", {"eventType": "STARTED", "pageNumber": 1, "expectedRevision": 0, "clientEventId": "start"})
    prompt = post(client, route + "/guidance", {"feedback": "INITIAL", "pageNumber": 1, "expectedRevision": 1,
                                                "clientEventId": "opening"})
    option = prompt["answerOptions"][0]
    calls = len(wires)
    for mobile in (False, True):
        device = "mobile" if mobile else "desktop"
        context = browser.new_context(ignore_https_errors=True, viewport={"width": 390 if mobile else 1440,
                                                                         "height": 844 if mobile else 900},
                                      is_mobile=mobile, has_touch=mobile)
        context.add_cookies([{"name": c.name, "value": c.value, "url": origin} for c in client.cookies.jar])
        page = context.new_page()
        if mobile:
            page.goto(f"{origin}/mobile.html#reader/{sid}")
        else:
            page.goto(f"{origin}/#child/{sid}")
            page.get_by_role("link", name="打开儿童阅读").click()
        card = page.locator(".interaction-card").filter(has=page.locator(".solo-answer-options"))
        expect(page.get_by_role("textbox")).to_have_count(0)
        expect(card.get_by_role("button", name=option, exact=True)).to_be_visible()
        for combined, label, code in ((False, "开心", "happy"), (True, "害怕", "scared")):
            card.get_by_role("button", name="选择共读表情").click()
            expect(card.get_by_role("group", name="共读表情").get_by_role("button")).to_have_count(10)
            card.get_by_role("button", name=f"选择{label}表情").click()
            bubbles = card.locator(".reader-conversation-child")
            before = bubbles.count()
            pending = []
            page.route(f"**/api/v1{route}/events", lambda intercepted: pending.append(intercepted), times=1)
            with page.expect_response(is_write(route + "/events", "ANSWER")) as response:
                target = card.get_by_role("button", name=option, exact=True) if combined else card.get_by_role("button", name="发送表情")
                target.click()
                expect(bubbles).to_have_count(before + 1)
                expect(bubbles.last.get_by_alt_text(label)).to_be_visible()
                assert len(pending) == 1
                pending[0].continue_()
            receipt = response.value.json()["data"]
            assert response.value.status == 201 and receipt["segments"][-1]["sticker_code"] == code
            if combined:
                assert receipt["segments"][0] == txt(option)
            expect(card.locator(".reader-conversation li").last).to_contain_text(receipt["replyText"])
            expect(bubbles).to_have_count(before + 1)
        page.reload()
        bubble = card.locator(".reader-conversation-child").last
        expect(bubble).to_contain_text(option)
        expect(bubble.get_by_alt_text("害怕")).to_be_visible()
        expect(card.locator(".reader-conversation li").last).to_contain_text("我们可以慢慢看，我陪着你。")
        if screenshots:
            card.locator(".solo-answer-options").evaluate("el => el.scrollIntoView({block: 'center'})")
            page.screenshot(path=screenshots / f"child-solo-{device}.png")
        context.close()
    assert len(wires) == calls


def check_turns(origin, client, profile, voice, wires, screenshots):
    from gate1_local_browser import ACCOUNT, TITLE, is_write

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--disable-background-networking"])
        desktop = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 900})
        page = desktop.new_page()
        page.goto(origin + "/#auth")
        page.get_by_placeholder("3–64 个字符").fill(ACCOUNT["account"])
        page.get_by_placeholder("至少 8 位").fill(ACCOUNT["password"])
        page.get_by_role("button", name=re.compile(r"登录(?:知芽|家长空间)")).click()
        expect(page.get_by_role("heading", name=TITLE, exact=True).first).to_be_visible()
        with page.expect_response(lambda r: r.request.method == "POST" and
                                  urlsplit(r.url).path == "/api/v1/reading-sessions") as created:
            page.get_by_role("button", name="开始阅读", exact=True).first.click()
        sid = created.value.json()["data"]["readingSessionId"]
        route = f"/reading-sessions/{sid}"
        expect(page.locator(".reader-conversation-opening")).to_be_visible()
        check_composer_layout(page, mobile=False)
        for index, (parts, reply, code) in enumerate(CASES):
            if index == 2:
                phone = browser.new_context(ignore_https_errors=True, viewport={"width": 390, "height": 844},
                                            is_mobile=True, has_touch=True, storage_state=desktop.storage_state())
                page = phone.new_page()
                page.goto(f"{origin}/mobile.html#reader/{sid}")
                check_composer_layout(page, mobile=True)
                picker = page.get_by_role("button", name="选择共读表情")
                picker.tap()
                expect(page.get_by_role("group", name="共读表情")).to_be_visible()
                picker.tap()
                expect(page.get_by_role("group", name="共读表情")).to_have_count(0)
            bubbles = page.locator(".reader-conversation-child")
            expect(page.get_by_label("输入孩子的回答")).to_be_enabled()
            before, calls = bubbles.count(), len(wires)
            with page.expect_response(is_write(route + "/events", "ANSWER")) as response:
                for i, segment in enumerate(parts):
                    if segment["type"] == "text":
                        page.get_by_label("输入孩子的回答").fill(segment["text"])
                        if i + 1 == len(parts) or not parts[i + 1].get("sameMessage"):
                            page.get_by_role("button", name="告诉芽芽", exact=True).click()
                    else:
                        page.get_by_role("button", name="选择共读表情").click()
                        label = {"scared": "害怕", "happy": "开心", "hug": "抱抱"}[segment["sticker_code"]]
                        page.get_by_role("button", name=f"发送{label}表情").click()
            data = response.value.json()["data"]
            assert response.value.status == 201 and data["segments"] == parts
            assert data["replyText"] == reply and data.get("sticker_code") == code
            assert len(wires) == calls + 1
            expect(bubbles).to_have_count(before + sum(not s.get("sameMessage") for s in parts))
            last = page.locator(".reader-conversation li").last
            expect(last).to_contain_text(reply)
            expect(last.locator("img.reader-message-avatar")).to_have_count(1)
            art = last.locator(".reader-message-body img")
            expect(art).to_have_count(int(code is not None))
            if code:
                expect(art).to_have_js_property("complete", True)
                assert art.evaluate("img => img.naturalWidth > 0")
            if screenshots and index in (1, 3):
                page.get_by_label("输入孩子的回答").scroll_into_view_if_needed()
                page.screenshot(path=screenshots / f"parent-child-{'desktop' if index == 1 else 'mobile'}.png")
        page.reload()
        expect(page.locator(".reader-conversation li").last).to_contain_text(CASES[-1][1])
        expect(page.locator(".reader-conversation-child img").last).to_have_attribute("alt", "抱抱")
        history = client.get(f"{origin}/api/v1{route}").json()["data"]["events"]
        assert [e["segments"] for e in history if e["eventType"] == "ANSWER"] == [c[0] for c in CASES]
        check_solo_turns(browser, origin, client, profile, wires, screenshots)
        browser.close()
    return {"cases": ["A 角色感受", "B 连续原因", "C 纯表情", "D 自述和抱抱"],
            "solo": {"viewports": ["desktop", "mobile"], "standalone": "happy", "with_option": "scared",
                     "restored_after_reload": True, "additional_model_calls": 0}}
