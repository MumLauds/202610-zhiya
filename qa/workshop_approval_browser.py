"""Exercise parent approval in Chrome over HTTPS with FastAPI and disposable SQLite."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
from secrets import token_hex, token_urlsafe
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from pytest import MonkeyPatch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'docs/testing/g13/round2'))
from verify import local_app, seed_fixture
from app.services.story_media import TEMPLATE_VERSION_LICENSE_NOTE, select_template_illustrations
from init_db import connect

TITLE = '小兔和雨后的彩虹'
PAGES = ('小兔走出家门，看见雨后的花园。', '小兔和小熊想看看彩虹，商量着从哪里出发。',
         '小兔沿着小路走，遇见了一只蜗牛。', '小熊走到池塘边，看见水里的彩虹。',
         '他们在大树下见面，互相说起路上的发现。', '两个好朋友一起看着天边的彩虹。')
SUBMIT = '审核通过并加入私人书架'
API = '/api/v1/'


def seed_draft(database, owner, version):
    images = select_template_illustrations('AGE_4_5', '友谊', len(PAGES))
    token = token_hex(16)
    receipt = {'data': {'storyVersionId': version, 'illustrationReviewToken': token,
                        'illustration': {'mode': 'TEMPLATE', 'status': 'TEMPLATE'}}}
    with closing(connect(database)) as db, db:
        db.execute('INSERT INTO storybooks VALUES (?, ?, ?, 1)', (version, owner, 'ORIGINAL'))
        db.execute('''INSERT INTO story_versions (id, storybook_id, version_no, title, topics_json,
                      age_min, age_max, license_note, status, created_at, branching)
                      VALUES (?, ?, 1, ?, '["友谊"]', 4, 5, ?, 'PENDING_REVIEW', 1, 1)''',
                   (version, version, TITLE, TEMPLATE_VERSION_LICENSE_NOTE))
        db.executemany('''INSERT INTO story_pages (version_id, page_no, body_text, image_ref, image_license_note,
                          default_next_page_number) VALUES (?, ?, ?, ?, ?, ?)''',
                       [(version, index + 1, PAGES[index], *images[index], target)
                        for index, target in reversed(list(enumerate((2, None, 5, 5, 6, None))))])
        db.executemany('''INSERT INTO story_branches (version_id, from_page_no, next_page_no, choice_label, review_status)
                          VALUES (?, 2, ?, ?, 'PENDING')''', [(version, 3, '沿小路走'), (version, 4, '到池塘看看')])
        db.execute('''INSERT INTO request_executions (owner_account_id,scope_type,scope_id,client_request_id,
                      request_digest,status,execution_token,started_at,deadline_at,completed_at,response_status,response_body)
                      VALUES (?, 'STORY_GENERATION', ?, ?, 'fixture', 'SUCCEEDED', 'fixture', 1, 3, 2, 201, ?)''',
                   (owner, owner, str(version), json.dumps(receipt)))
    return token


def login(client, origin, label):
    credentials = {'account': f'workshop-{label}', 'password': token_urlsafe(18)}
    registered = client.post(origin + API + 'auth/registrations', data=credentials)
    assert registered.status == 201, registered.text()
    reply = client.post(origin + API + 'auth/sessions', data=credentials)
    assert reply.status == 201, reply.text()
    return registered.json()['data']['accountId']


def csrf(context, origin):
    return {'X-CSRF-Token': next(cookie['value'] for cookie in context.cookies(origin) if cookie['name'] == 'zhiya_csrf')}


def button(scope, name):
    return scope.get_by_role('button', name=name, exact=True)


def open_draft(page, url=None):
    if url:
        page.goto(url)
    button(page.locator('.creation-card').filter(has=page.get_by_text(TITLE, exact=True)), '继续审核').click()
    expect(page.locator('.draft-review')).to_be_visible()


def screenshot(page, directory, name):
    page.screenshot(path=directory / f'{name}.png', animations='disabled')


def replace_review_image(database, version):
    """Reproduce a redraw replacing bytes under the same protected page key."""
    token = token_hex(16)
    with closing(connect(database)) as db, db:
        previous, = db.execute('SELECT approved_page_media_json FROM story_versions WHERE id=?', (version,)).fetchone()
        images = json.loads(previous)
        assert images['1'] != images['2']
        images['1'] = images['2']
        db.execute('UPDATE story_versions SET approved_page_media_json=? WHERE id=?', (json.dumps(images), version))
        db.execute('''UPDATE story_pages SET image_ref=(SELECT image_ref FROM story_pages WHERE version_id=? AND page_no=2)
                      WHERE version_id=? AND page_no=1''', (version, version))
        db.execute('''UPDATE request_executions SET response_body=json_set(response_body,'$.data.illustrationReviewToken',?)
                      WHERE json_extract(response_body,'$.data.storyVersionId')=?''', (token, version))
    return token


def review(browser, origin, database, screenshots, *, mobile=False, baseline=False):
    name = 'mobile' if mobile else 'desktop'
    with browser.new_context(viewport={'width': 390 if mobile else 1280, 'height': 740},
                             is_mobile=mobile, has_touch=mobile, locale='zh-CN', service_workers='block',
                             ignore_https_errors=True) as ctx:
        ctx.route('**/*', lambda route: route.continue_() if route.request.url.startswith(origin + '/') else route.abort())
        owner = login(ctx.request, origin, name)
        profile = ctx.request.post(origin + API + 'child-profiles', headers=csrf(ctx, origin),
                                   data={'nickname': '小树叶', 'ageBand': 'AGE_4_5', 'interests': [], 'preferredMinutes': 15})
        assert profile.status == 201, profile.text()
        version = 302 if mobile else 301
        token = seed_draft(database, owner, version)
        page = ctx.new_page()
        page.set_default_timeout(15000)
        url = origin + ('/mobile.html#original' if mobile else '/#workshop')
        open_draft(page, url)
        page.locator('.review-page:visible img').evaluate('image => image.decode()')
        button(page, '预览绘本').click()
        panel = page.locator('.approval-panel')
        expect(panel).to_have_count(0)
        page.evaluate('''() => {
            window.reviewScroll = []
            const scroll = Element.prototype.scrollIntoView
            Element.prototype.scrollIntoView = function (options) {
                if (this.matches('.approval-panel')) window.reviewScroll.push(options)
                scroll.call(this, options)
            }
        }''')
        if baseline:
            button(page, '家长审核').click()
            expect(panel).to_be_focused()
            assert page.evaluate('window.reviewScroll') == []
            screenshot(page, screenshots, f'{name}-before')
            return

        button(page, '前往家长审核').click()
        expect(panel).to_be_focused()
        assert page.evaluate('window.reviewScroll') == [{'behavior': 'smooth', 'block': 'center'}]
        page.wait_for_function('''() => {
            const bounds = document.querySelector('.approval-panel').getBoundingClientRect()
            const center = (bounds.top + bounds.bottom) / 2
            return center > innerHeight / 4 && center < innerHeight * .75
                && (window.scrollY > 0 || document.querySelector('.mobile-main')?.scrollTop > 0)
        }''')
        expect(panel.get_by_text('我们一起检查每一页吧！')).to_be_in_viewport()
        screenshot(page, screenshots, f'{name}-after-scroll')
        submit = button(panel, SUBMIT)
        expect(submit).to_be_disabled()
        if not mobile:
            panel.get_by_role('checkbox').check()
            expect(panel.get_by_text('已审核 1/6 页')).to_be_visible()
            button(page, '返回创作条件').click()
            expect(panel).to_have_count(0)
            page.reload()
            open_draft(page)
            expect(panel.get_by_text('已审核 0/6 页')).to_be_visible()

        for number in range(1, 7):
            if mobile and number > 1:
                button(panel, '审核下一页').click()
                expect(page.locator('.review-page:visible figure')).to_be_in_viewport(ratio=.65)
            else:
                button(page, f'预览第 {number} 页').click()
            confirmation = panel.get_by_role('checkbox')
            expect(confirmation).not_to_be_checked()
            if number == 2:
                expect(panel.get_by_text('沿小路走', exact=False)).to_be_visible()
                expect(panel.get_by_text('到池塘看看', exact=False)).to_be_visible()
            expect(confirmation).to_be_enabled()
            confirmation.check()
            expect(panel.get_by_text(f'已审核 {number}/6 页')).to_be_visible()
            expect(button(page, f'预览第 {number} 页')).to_have_attribute('aria-description', '本页已确认')
            if number == 3:
                expect(submit).to_be_disabled()
                screenshot(page, screenshots, f'{name}-page-review')
        if mobile:
            button(panel, '审核上一页').click()
            expect(page.locator('.review-page:visible figure')).to_be_in_viewport(ratio=.65)
        else:
            button(page, '预览第 2 页').click()
        expect(panel.get_by_role('checkbox')).to_be_checked()
        expect(submit).to_be_enabled()
        path = f'{API}story-versions/{version}/approvals'
        payload = {'versionNumber': 1, 'illustrationReviewToken': token, 'reviewedAllBranches': True,
                   'reviewedPageNumbers': list(range(1, 7))}
        if not mobile:
            with browser.new_context(ignore_https_errors=True) as other:
                login(other.request, origin, 'other')
                denied = other.request.post(origin + path, data=payload, headers=csrf(other, origin))
                assert denied.status == 404, denied.text()
        held = []
        sent = []
        page.on('request', lambda request: sent.append(request) if request.url.endswith(path) else None)
        page.route('**' + path, lambda route: held.append(route), times=1)
        submit.click()
        busy = button(panel, '正在审核并保存…')
        expect(busy).to_be_disabled()
        busy.evaluate('element => element.click()')
        assert len(held) == len(sent) == 1
        assert held[0].request.post_data_json == payload
        with page.expect_response(lambda response: response.url.endswith(path)) as bad:
            held[0].continue_(post_data={**payload, 'reviewedPageNumbers': [1, 2, 3]})
        assert bad.value.status == 422
        expect(panel.get_by_role('alert')).to_be_visible()
        expect(panel.get_by_text('已审核 6/6 页')).to_be_visible()
        expect(submit).to_be_enabled()
        screenshot(page, screenshots, f'{name}-approval-failed')

        if mobile:
            first_page_image = page.locator('.review-page').first.locator('img')
            old_url = first_page_image.get_attribute('src')
            old_image = ctx.request.get(origin + old_url)
            assert old_image.status == 200
            payload['illustrationReviewToken'] = replace_review_image(database, version)
            with page.expect_response(lambda response: response.url.endswith(path)) as stale:
                submit.click()
            assert stale.value.status == 409
            reading_image = re.compile(rf'{API}media/asset-{version}-page-1\?variant=reading&')
            image_request = []
            page.route(reading_image, lambda route: image_request.append(route), times=1)
            with page.expect_request(lambda request: bool(reading_image.search(request.url))):
                button(panel, '核对审核结果').click()
            expect(first_page_image).not_to_have_attribute('src', old_url)
            expect(panel.get_by_role('checkbox')).to_be_disabled()
            expect(panel.get_by_text('已审核 0/6 页')).to_be_visible()
            with page.expect_response(lambda response: bool(reading_image.search(response.url))) as updated:
                image_request[0].continue_()
            assert updated.value.status == 200 and updated.value.body() != old_image.body()
            for number in range(1, 7):
                button(page, f'预览第 {number} 页').click()
                panel.get_by_role('checkbox').check()
            expect(submit).to_be_enabled()
            screenshot(page, screenshots, 'mobile-revised-illustration-reviewed')

            committed = []

            def commit_and_disconnect(route):
                reply = route.fetch()
                assert reply.status == 200, reply.text()
                committed.append(reply.json()['data'])
                route.abort()

            page.route('**' + path, commit_and_disconnect, times=1)
            page.route(f'**{API}story-versions/{version}', lambda route: route.abort(), times=1)
            submit.click()
            check = button(panel, '核对审核结果')
            expect(check).to_be_enabled()
            expect(submit).to_be_disabled()
            expect(panel.get_by_text('已审核 6/6 页')).to_be_visible()
            screenshot(page, screenshots, 'mobile-approval-unconfirmed')
            check.click()
            approved, = committed
        else:
            with page.expect_response(lambda response: response.url.endswith(path)) as saved:
                submit.click()
            assert saved.value.status == 200
            approved = saved.value.json()['data']
        assert approved['status'] == 'APPROVED_PRIVATE' and all(b['reviewStatus'] == 'APPROVED' for b in approved['branches'])
        success = page.locator('.approved-panel[data-status=APPROVED_PRIVATE]')
        expect(success).to_be_visible()
        assert len(sent) == (3 if mobile else 2), 'recovering the saved result must not send another approval POST'
        expect(button(success, '开始阅读这本绘本')).to_be_enabled()
        expect(button(success, '查看私人书架')).to_be_enabled()
        expect(button(page, '前往家长审核')).to_have_count(0)
        success.scroll_into_view_if_needed()
        screenshot(page, screenshots, f'{name}-approved')
        repeated = ctx.request.post(origin + path, data=payload, headers=csrf(ctx, origin))
        assert repeated.status == 409, repeated.text()
        print(f'PASS {name}: actual scroll, page review, API approval and repeat rejection', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dist', type=Path, default=ROOT / 'frontend/dist')
    parser.add_argument('--screenshots', type=Path, required=True)
    parser.add_argument('--baseline', action='store_true')
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as scratch, MonkeyPatch.context() as env:
        directory = Path(scratch)
        database = directory / 'workshop.sqlite3'
        seed_fixture(database)
        env.setenv('ZHIYA_DB_PATH', str(database))
        with local_app(directory, static_directory=args.dist) as (origin, pin), sync_playwright() as driver:
            with driver.chromium.launch(channel='chrome', args=['--ignore-certificate-errors-spki-list=' + pin]) as browser:
                for mobile in (False, True):
                    review(browser, origin, database, args.screenshots, mobile=mobile, baseline=args.baseline)


if __name__ == '__main__':
    main()
