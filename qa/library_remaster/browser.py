"""Exercise the public desktop and mobile readers using a disposable copy of a seeded QA database.

Build frontend with `vite build --mode public` first. Install backend requirements,
Playwright, Chrome and OpenSSL, then run this script with --db and --output.
The source database is opened read-only. All accounts, sessions and cache writes
are confined to a temporary directory. No model credentials are required.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from urllib.parse import parse_qs, urlsplit

import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def snapshot(source, target):
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
    for suffix in (".media_pins", ".media_pins.bindings"):
        path = source.parent / ("." + source.name + suffix)
        if path.exists():
            destination = target.parent / ("." + target.name + suffix)
            if path.is_dir():
                shutil.copytree(path, destination)
            else:
                shutil.copyfile(path, destination)


def editions(db, book_ids):
    rows = db.execute("""SELECT v.title,v.id,v.storybook_id,v.version_no,r.cover_ref
        FROM story_versions v JOIN storybooks b ON b.id=v.storybook_id
        JOIN library_edition_reviews r ON r.version_id=v.id
        WHERE b.source_type='LIBRARY' AND v.status='PUBLISHED' AND v.version_no>1
        ORDER BY v.storybook_id""")
    books = []
    for title, version, book_id, number, cover in rows:
        if book_ids and book_id not in book_ids:
            continue
        pages = list(db.execute("SELECT page_no,body_text,image_ref FROM story_pages WHERE version_id=? ORDER BY page_no",
                                (version,)))
        assert [p[0] for p in pages] == list(range(1, len(pages) + 1)) and pages
        books.append((title, version, book_id, number, cover, pages))
    if book_ids:
        assert {book[2] for book in books} == set(book_ids), "expected editions missing from QA database"
    assert books
    return books


def sha(data):
    return hashlib.sha256(data).hexdigest()


def image_receipt(page, locator, source, asset_key):
    from app.services.story_media import delivery_image
    locator.scroll_into_view_if_needed()
    expect(locator).to_be_visible()
    image = locator.evaluate("""async el => {
      await el.decode()
      return {url: el.currentSrc, width: el.naturalWidth, height: el.naturalHeight}
    }""")
    url = urlsplit(image["url"])
    assert url.path.rsplit("/", 1)[-1] == asset_key, (asset_key, url.path)
    source_bytes = (ROOT / source).read_bytes()
    raw = page.request.get(url._replace(query="").geturl())
    assert raw.ok and raw.body() == source_bytes, asset_key
    variant = parse_qs(url.query).get("variant", [None])[0]
    expected, _ = delivery_image(source_bytes, raw.headers["content-type"].split(";")[0], variant)
    actual = page.request.get(image["url"])
    assert actual.ok and actual.body() == expected and image["width"] > 0 and image["height"] > 0, asset_key
    return {"asset": asset_key, "sourceSha256": sha(source_bytes), "deliveredSha256": sha(actual.body()),
            "variant": variant, "width": image["width"], "height": image["height"]}


def select_from_library(page, origin, mobile, title):
    page.goto(origin + ("/mobile.html#library" if mobile else "/#library"), wait_until="domcontentloaded")
    link = page.get_by_role("link" if mobile else "button", name=f"查看《{title}》详情" if mobile else f"切换到《{title}》",
                            exact=True)
    if not mobile:
        page.get_by_role("button", name="全部", exact=True).first.click()
    page.locator(".library-phone-card" if mobile else ".wheel-book").first.wait_for(state="attached", timeout=45000)
    for _ in range(8):
        if link.count():
            break
        more = page.get_by_role("button", name="加载更多绘本", exact=True)
        previous = page.locator(".library-phone-card, .wheel-book").count()
        more.click()
        page.wait_for_function("n => document.querySelectorAll('.library-phone-card, .wheel-book').length > n", arg=previous)
        expect(page.get_by_role("button", name="正在加载…", exact=True)).to_have_count(0)
        if not link.count() and not more.count():
            link.wait_for(timeout=4000)
    if mobile:
        image = link.locator("..").get_by_role("img", name=title, exact=True)
    else:
        link.click()
        expect(page.locator(".library-feature-copy h2")).to_have_text(title)
        image = page.locator(".library-feature-cover img")
    return link, image


def run_book(page, origin, mobile, book, screenshots):
    title, version, book_id, number, cover, pages = book
    link, art = select_from_library(page, origin, mobile, title)
    record = {"bookId": book_id, "versionId": version, "versionNumber": number, "title": title}
    record["shelfCover"] = image_receipt(page, art, cover, f"asset-{version}-cover")
    (link if mobile else page.get_by_role("button", name="查看详情")).click()
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
    detail_art = page.locator(".profile-card img" if mobile else ".detail-cover img")
    record["detailCover"] = image_receipt(page, detail_art, cover, f"asset-{version}-cover")
    with page.expect_response(lambda res: res.request.method == "POST" and urlsplit(res.url).path == "/api/v1/reading-sessions") as created:
        page.get_by_role("button", name="开始阅读", exact=True).click()
    receipt = created.value
    assert receipt.status == 201, (title, receipt.status)
    sid = receipt.json()["data"]["readingSessionId"]
    record["sessionId"] = sid
    reader = origin + ("/mobile.html#reader/" if mobile else "/#reader/") + str(sid)
    quote = page.locator(".reading-text:visible" if mobile else ".page-quote:visible").first
    record["pages"] = []
    for index, body, ref in pages:
        expect(quote).to_contain_text(body, timeout=18000)
        key = f"asset-{version}-page-{index}"
        art = page.locator(f'img[src$="{key}"]:visible,img[src*="{key}?"]:visible').first
        visual = image_receipt(page, art, ref, key)
        visual["page"] = index
        visual["textSha256"] = sha(body.encode())
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        if index in (1, len(pages)):
            art.scroll_into_view_if_needed()
            page.screenshot(path=screenshots / f'{"mobile" if mobile else "desktop"}-B{book_id:03}-P{index}.png')
        if index == 2:
            (page.locator(".topbar-back") if mobile else page.get_by_role("button", name="← 返回绘本详情")).click()
            expect(quote).to_have_count(0)
            page.goto(reader, wait_until="domcontentloaded")
            expect(quote).to_contain_text(body)
            progress = page.request.get(f"{origin}/api/v1/reading-sessions/{sid}").json()["data"]
            assert progress["session"]["currentPage"] == index and progress["session"]["storyVersionId"] == version, progress
            record["resumedAt"] = index
        record["pages"].append(visual)
        if index < len(pages):
            (page.get_by_role("button", name="下一页 →") if mobile else page.locator(".reader-edge--next")).click()
    if not mobile and not page.get_by_role("button", name="完成阅读并生成小结", exact=True).is_visible():
        page.get_by_role("button", name="完成本次共读", exact=True).click()
    with page.expect_response(lambda res: res.request.method == "POST" and res.url.endswith(f"/{sid}/completions")) as saved:
        page.get_by_role("button", name="完成阅读" if mobile else "完成阅读并生成小结", exact=True).click()
    assert saved.value.ok
    expect(page.get_by_role("heading", name="阅读小结" if mobile else "本次共读小结", exact=True)).to_be_visible()
    final = page.request.get(f"{origin}/api/v1/reading-sessions/{sid}").json()["data"]
    assert final["session"]["status"] == "FINISHED" and final["session"]["currentPage"] == len(pages)
    record["completed"] = True
    return record


def setup_guardian(context, origin):
    credentials = {"account": "qa-books-" + secrets.token_hex(4), "password": secrets.token_urlsafe(22)}
    auth = origin + "/api/v1/auth/"
    assert context.request.post(auth + "registrations", data=credentials).status == 201
    assert context.request.post(auth + "sessions", data=credentials).status == 201
    csrf = next(c["value"] for c in context.cookies() if c["name"] == "zhiya_csrf")
    result = context.request.post(origin + "/api/v1/child-profiles", headers={"X-CSRF-Token": csrf},
                                  data={"nickname": "合成读者", "ageBand": "AGE_4_5", "preferredMinutes": 10})
    assert result.status == 201, result.status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="isolated QA database, opened read-only")
    parser.add_argument("--dist", type=Path, default=ROOT / "frontend/dist", help="public frontend build")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--books", nargs="+", type=int)
    parser.add_argument("--versions", type=Path, help="expected version, historic session and media manifest from verify.py")
    parser.add_argument("--view", choices=("desktop", "mobile", "both"), default="both")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    screenshot_dir = args.output.parent / "browser-screenshots"
    screenshot_dir.mkdir(exist_ok=True)
    report = {"environment": "loopback HTTPS; temporary SQLite copy; synthetic guardians; Chrome viewport emulation",
              "physicalDevice": False, "realModel": False, "views": {}}
    with TemporaryDirectory(prefix="zhiya-books-") as tmp:
        folder = Path(tmp)
        dbpath = folder / "test.sqlite3"
        snapshot(args.db.resolve(strict=True), dbpath)
        os.environ.update(ZHIYA_DB_PATH=str(dbpath), YAYA_AGENT2_MODE="off", YAYA_MEMORY_ENABLED="false",
                          MODEL_API_KEY="", DASHSCOPE_API_KEY="")
        from app.main import create_app
        from app.config import Settings
        app = create_app(Settings())
        app.mount("/", StaticFiles(directory=args.dist, html=True))
        cert, key = folder / "cert.pem", folder / "key.pem"
        openssl = shutil.which("openssl") or r"C:/Program Files/Git/usr/bin/openssl.exe"
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key),
                        "-out", str(cert), "-days", "1", "-subj", "/CN=localhost"], check=True, capture_output=True)
        with closing(sqlite3.connect(dbpath)) as db:
            books = editions(db, args.books)
        manifest = {}
        old = {}
        if args.versions:
            manifest = {i["bookId"]: i for i in json.loads(args.versions.read_text("utf-8"))}
            if args.books:
                manifest = {k: v for k, v in manifest.items() if k in args.books}
            assert set(manifest) == {b[2] for b in books}
            with closing(sqlite3.connect(dbpath)) as db:
                for title, version, book_id, number, cover, pages in books:
                    item = manifest[book_id]
                    assert (title, version, len(pages)) == (item["title"], item["versionId"], item["pages"])
                    sources = [cover, *[p[2] for p in pages]]
                    assert [sha((ROOT / f).read_bytes()) for f in sources] == item["mediaSha256"]
                    previous = item["oldVersionId"]
                    assert previous != version
                    old[book_id] = db.execute("""SELECT s.current_page_no,p.body_text,p.image_ref
                        FROM reading_sessions s JOIN story_pages p ON p.version_id=s.version_id AND p.page_no=s.current_page_no
                        WHERE s.id=? AND s.version_id=?""", (item["oldSessionId"], previous)).fetchone()
                    assert old[book_id], item["key"]
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            origin = f"https://127.0.0.1:{sock.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(app, ssl_keyfile=str(key), ssl_certfile=str(cert),
                                                    access_log=False, log_level="error"))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(200):
                    if server.started:
                        break
                    time.sleep(0.1)
                assert server.started
                with sync_playwright() as driver:
                    browser = driver.chromium.launch(channel="chrome")
                    report["chrome"] = browser.version
                    for name, width, height in [("desktop", 1440, 900), ("mobile", 390, 844)]:
                        if args.view not in ("both", name):
                            continue
                        mobile = name == "mobile"
                        ctx = browser.new_context(viewport={"width": width, "height": height}, has_touch=mobile,
                                                  is_mobile=mobile, ignore_https_errors=True, reduced_motion="reduce")
                        historic_context = None
                        if manifest:
                            historic_context = browser.new_context(viewport={"width": width, "height": height}, has_touch=mobile,
                                                                   is_mobile=mobile, ignore_https_errors=True, reduced_motion="reduce")
                            fixture_auth = {"account": "test-parent", "password": "test-password-456"}
                            assert historic_context.request.post(origin + "/api/v1/auth/sessions", data=fixture_auth).status == 201
                            historic_page = historic_context.new_page()
                        setup_guardian(ctx, origin)
                        page = ctx.new_page()
                        page.set_default_timeout(12000)
                        results = []
                        report["views"][name] = {"width": width, "height": height, "books": results}
                        for book in books:
                            try:
                                record = run_book(page, origin, mobile, book, screenshot_dir)
                                if manifest:
                                    item = manifest[book[2]]
                                    index, body, ref = old[book[2]]
                                    url = origin + ("/mobile.html#reader/" if mobile else "/#reader/") + str(item["oldSessionId"])
                                    historic_page.goto(url, wait_until="domcontentloaded")
                                    quote = historic_page.locator(".reading-text:visible" if mobile else ".page-quote:visible").first
                                    expect(quote).to_contain_text(body, timeout=25000)
                                    asset = f"asset-{item['oldVersionId']}-page-{index}"
                                    art = historic_page.locator(f'img[src$="{asset}"]:visible,img[src*="{asset}?"]:visible').first
                                    record["historicalSession"] = dict(sessionId=item["oldSessionId"], versionId=item["oldVersionId"],
                                        page=index, textSha256=sha(body.encode()), image=image_receipt(historic_page, art, ref, asset))
                                    record["key"] = item["key"]
                                results.append(record)
                                print(name, book[0], len(book[-1]), "PASS", flush=True)
                            except Exception as exc:
                                page.screenshot(path=screenshot_dir / f"error-{name}-B{book[2]:03}.png")
                                results.append({"bookId": book[2], "title": book[0], "error": str(exc)[:1400],
                                                "completed": False})
                                print(name, book[0], str(exc)[:800],page.url,flush=True)
                                if args.books and len(args.books)==1:
                                    print(page.locator("body").inner_text()[:1200], flush=True)
                            finally:
                                args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                        ctx.close()
                        if historic_context:
                            historic_context.close()
                    browser.close()
            finally:
                server.should_exit = True
                thread.join(timeout=12)
    if any(not b["completed"] for v in report["views"].values() for b in v["books"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
