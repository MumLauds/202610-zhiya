"""Run from the repo root with Vite --mode public at localhost:5285 and backend/tests on PYTHONPATH.

Uses Chrome, the real FastAPI routes and a temporary SQLite database. Only model
responses are synthetic. Regenerates the four consent screenshots for review.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from reading_fixtures import env
from test_yaya_memory import event, finish, memory_env, new_profile, session, worker


URL = "http://127.0.0.1:5285"
OUTPUT = Path("docs/testing/yaya-memory")


def verify(browser, name, width, height, actual, patch):
    client, _, _, agent, _ = memory_env.__wrapped__(actual, patch)
    headers, profile, base = new_profile(client)
    _, sibling, _ = new_profile(client)
    client.patch(base, headers=headers, json={"nickname": "小禾", "ageBand": "AGE_4_5", "preferredMinutes": 10})
    context = browser.new_context(viewport={"width": width, "height": height}, locale="zh-CN",
                                  is_mobile=name == "mobile", has_touch=name == "mobile")

    def api(route):
        req = route.request
        target = urlsplit(req.url)
        response = client.request(req.method, target.path + ("?" + target.query if target.query else ""),
                                  content=req.post_data_buffer, headers={k: v for k, v in req.headers.items()
                                                                        if k in {"content-type", "x-csrf-token"}})
        route.fulfill(status=response.status_code, content_type=response.headers.get("content-type"),
                      body=response.content, headers={"cache-control": "private, no-store"})

    context.route("**/api/v1/**", api)
    context.add_cookies([{"url": URL, "name": "zhiya_csrf", "value": client.cookies["zhiya_csrf"]}])
    context.add_init_script("localStorage.setItem('zhiya.account', 'guardian-one')")
    page = context.new_page()
    if name == "mobile":
        page.goto(URL + "/mobile.html")
        page.get_by_role("button", name="家长中心").click()
        page.get_by_role("link", name="记忆小屋", exact=True).click()
    else:
        page.goto(URL + "/#account")
        page.get_by_role("button", name="记忆小屋", exact=True).click()
    switch = page.locator(".child-switch select")
    switch.select_option(str(profile))
    entry = page.get_by_role("heading", name="让芽芽记住孩子的阅读小发现")
    expect(entry).to_be_visible()
    illustration = page.locator('.memory-intro img')
    assert illustration.evaluate("image => image.decode().then(() => image.naturalWidth > 0)")
    page.locator(".memory-intro").evaluate("card => card.scrollIntoView({block: 'center', behavior: 'instant'})")
    page.screenshot(path=str(OUTPUT / f"ga-{name}-entry.png"), animations="disabled")
    dialog = page.get_by_role("dialog")
    for opener in ("了解并授权", "查看授权说明并开启"):
        page.get_by_role("button", name=opener, exact=True).click()
        expect(dialog.get_by_role("checkbox")).not_to_be_checked()
        submit = dialog.get_by_role("button", name="确认授权")
        expect(submit).to_be_disabled()
        if opener == "查看授权说明并开启":
            expect(dialog.get_by_role("heading")).to_be_focused()
            page.screenshot(path=str(OUTPUT / f"ga-{name}-consent.png"), animations="disabled")
        dialog.get_by_role("checkbox").check()
        submit.click()
        expect(dialog).not_to_be_visible()
    expect(page.get_by_text("记忆已开启", exact=True)).to_be_visible()
    first = session(client, profile, headers)
    event(client, headers, first, 1, "我最喜欢小兔子，我喜欢森林冒险")
    finish(client, headers, first, 2)
    with ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(asyncio.run, worker.run_once(agent)).result(timeout=15)
    page.reload()
    card = page.locator(".memory-card").filter(has_text="我最喜欢小兔子")
    expect(card).to_be_visible()
    card.locator("summary").click()
    expect(card.get_by_text("《小兔子的森林》", exact=False)).to_be_visible()
    card.get_by_role("button", name="修改或审核").click()
    dialog.get_by_role("textbox").fill("我喜欢鲸鱼")
    dialog.get_by_role("combobox").select_option("PENDING_REVIEW")
    dialog.get_by_role("button", name="确认保存").click()
    card = page.locator(".memory-card").filter(has_text="我喜欢鲸鱼")
    expect(card.get_by_text("等待确认")).to_be_visible()
    card.get_by_role("button", name="修改或审核").click()
    dialog.get_by_role("combobox").select_option("ACTIVE")
    dialog.get_by_role("button", name="确认保存").click()
    expect(card.get_by_text("芽芽记住了")).to_be_visible()
    page.get_by_role("button", name="暂停记忆").click()
    expect(page.get_by_text("记忆已暂停", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_text("记忆已暂停", exact=True)).to_be_visible()
    page.get_by_role("button", name="恢复记忆").click()
    expect(page.get_by_text("记忆已开启", exact=True)).to_be_visible()
    switch.select_option(str(sibling))
    expect(entry).to_be_visible()
    expect(card).to_have_count(0)
    switch.select_option(str(profile))
    expect(card).to_be_visible()
    card.get_by_role("button", name="删除", exact=True).click()
    dialog.get_by_role("button", name="确认删除").click()
    expect(card).to_have_count(0)
    page.get_by_role("button", name="撤销并删除全部").click()
    dialog.get_by_role("button", name="确认撤销").click()
    expect(entry).to_be_visible()
    page.reload()
    expect(entry).to_be_visible()
    expect(page.locator(".memory-card")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    context.close()
    print(f"{name} {width}x{height}: consent, edit, review, pause, resume, switch, delete, revoke and reload passed")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        for name, width, height in (("desktop", 1440, 900), ("mobile", 390, 844)):
            with TemporaryDirectory() as temp, pytest.MonkeyPatch.context() as patch:
                fixture = env.__wrapped__(Path(temp), patch)
                try:
                    verify(browser, name, width, height, next(fixture), patch)
                finally:
                    fixture.close()
        browser.close()
