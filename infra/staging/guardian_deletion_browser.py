"""Chrome acceptance of guardian erasure using the existing isolated HTTPS staging harness."""

import argparse
import json
import os
import re
import secrets
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

import gate1_local_browser as gate
from app.services import guardian_deletion


def verify(origin, client, screenshots):
    result = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--disable-background-networking"])
        result["browser"] = browser.version
        context = browser.new_context(ignore_https_errors=True, locale="zh-CN", viewport={"width": 1280, "height": 820})
        page = context.new_page()
        page.goto(origin + "/#auth")
        page.get_by_placeholder("3–64 个字符").fill(gate.ACCOUNT["account"])
        page.get_by_placeholder("至少 8 位").fill(gate.ACCOUNT["password"])
        with page.expect_response(gate.is_write("/auth/sessions")) as login:
            page.get_by_role("button", name=re.compile(r"登录(?:知芽|家长空间)")).click()
        assert login.value.status == 201
        page.goto(origin + "/#account/profile")
        opening = page.get_by_role("button", name="注销家庭账号", exact=True)
        opening.click()
        dialog = page.get_by_role("dialog")
        final = dialog.get_by_role("button", name="确认永久注销")
        expect(final).to_be_disabled()
        dialog.screenshot(path=screenshots / "desktop-confirmation.png")
        dialog.get_by_role("button", name="保留账号").click()
        assert client.get("/api/v1/auth/sessions/current").status_code == 200
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(origin + "/?entry=mobile#account/profile")
        opening.click()
        expect(final).to_be_disabled()
        page.screenshot(path=screenshots / "mobile-confirmation.png")
        dialog.get_by_label("当前家长密码").fill(gate.ACCOUNT["password"])
        dialog.get_by_role("checkbox").check()
        with page.expect_response(gate.is_write("/auth/account-deletion")) as deleted:
            final.click()
        assert deleted.value.status == 204
        expect(dialog).to_have_count(0)
        assert client.get("/api/v1/auth/sessions/current").status_code == 401
        assert client.get("/api/v1/child-profiles").status_code == 401
        assert client.post("/api/v1/auth/sessions", json=gate.ACCOUNT).status_code == 401
        browser.close()
    result.update(desktop_cancel="PASS", mobile_confirm=204, stale_guardian_session=401, erased_login=401)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openssl", default="openssl")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="synthetic-deletion-ledger-") as tmp:
        os.environ.update(ZHIYA_DELETION_LEDGER=str(Path(tmp) / "ledger.sqlite"),
                          ZHIYA_DELETION_KEY=secrets.token_hex(32))
        os.environ["ZHIYA_DELETION_LEDGER_ID"] = guardian_deletion.initialize()
        gate.browser_checks = lambda origin, client, *unused: verify(origin, client, args.output)
        result = gate.launch(args.openssl)
    (args.output / "browser-result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))
