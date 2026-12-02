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
        for index, (parts, reply, code) in enumerate(CASES):
            if index == 2:
                phone = browser.new_context(ignore_https_errors=True, viewport={"width": 390, "height": 844},
                                            is_mobile=True, has_touch=True, storage_state=desktop.storage_state())
                page = phone.new_page()
                page.goto(f"{origin}/mobile.html#reader/{sid}")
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
            expect(last.locator("img")).to_have_count(int(code is not None))
            if code:
                art = last.locator("img")
                expect(art).to_have_js_property("complete", True)
                assert art.evaluate("img => img.naturalWidth > 0")
            if screenshots and index in (1, 3):
                page.locator(".reader-conversation").screenshot(path=screenshots / f"sticker-turn-{index}.png")
        page.reload()
        expect(page.locator(".reader-conversation li").last).to_contain_text(CASES[-1][1])
        expect(page.locator(".reader-conversation-child img").last).to_have_attribute("alt", "抱抱")
        history = client.get(f"{origin}/api/v1{route}").json()["data"]["events"]
        assert [e["segments"] for e in history if e["eventType"] == "ANSWER"] == [c[0] for c in CASES]
        browser.close()
    return {"cases": ["A 角色感受", "B 连续原因", "C 纯表情", "D 自述和抱抱"]}
