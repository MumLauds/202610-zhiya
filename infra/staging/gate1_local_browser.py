"""Run browser and voice compatibility checks on isolated loopback synthetic data."""

import argparse
import asyncio
import io
import math
import json
import logging
import os
import re
import runpy
import socket
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
import wave
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright
from reading_sticker_checks import check_turns, fixture_reply
from scrollbar_checks import check_native_scrolling
from loading_checks import check_loading_states

ROOT = Path(__file__).resolve().parents[2]
TITLE = "松鼠的纸风车"
REPLY = "小熊戴着蓝色帽子。"
TRANSCRIPT = "松鼠把什么放进信箱了"
VERSION = 901_000
ORIGINAL_VERSION = VERSION + 1
ACCOUNT = {"account": "gate-one-browser", "password": "synthetic-browser-login"}


class VoiceFixture:
    def __init__(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            samples = (int(5500 * math.sin(math.tau * 240 * i / 16000))
                       if i < 16000 or i >= 24000 else 0 for i in range(48000))
            wav.writeframes(struct.pack("<48000h", *samples))
        self.audio = buffer.getvalue()
        self.speech = []
        self.asr_mode = "ok"
        self.tts_fail = False

    async def transcribe(self, audio, media_type):
        from app.errors import ServiceError
        assert media_type == "audio/wav" and audio.startswith(b"RIFF")
        if self.asr_mode != "ok":
            raise ServiceError("ASR_EMPTY" if self.asr_mode == "empty" else "ASR_PROVIDER_ERROR",
                               "本地合成转写失败", 422 if self.asr_mode == "empty" else 503)
        return SimpleNamespace(text=TRANSCRIPT, reliable=True)

    async def synthesize(self, text, **kwargs):
        from app.errors import ServiceError
        self.speech.append(text)
        if self.tts_fail:
            raise ServiceError("TTS_PROVIDER_ERROR", "本地合成音频失败", 503)
        return self.audio


def post(client, path, data):
    headers = {"X-CSRF-Token": client.cookies.get("zhiya_csrf", "")}
    response = client.post("/api/v1" + path, json=data, headers=headers)
    assert response.status_code == 201, (path, response.status_code)
    return response.json()["data"]


def is_write(fragment, kind=None):
    def check(response):
        return (response.request.method == "POST" and fragment in urlsplit(response.url).path
                and (kind is None or response.request.post_data_json.get("eventType") == kind))
    return check


def require_receipt(response, action):
    data = response.json()["data"]
    assert response.status == 201 and data["agentReceipt"]["version"] == "2.0", response.status
    assert data["agentReceipt"]["action"] == action, data["agentReceipt"]
    return data


def browser_checks(origin, client, profile, voice, wires, screenshots=None):
    result = {"desktop": [], "mobile": [], "voice": [], "browser_response_ms_local": []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--disable-background-networking"],
                                             ignore_default_args=["--hide-scrollbars"])
        desktop = browser.new_context(ignore_https_errors=True, locale="zh-CN")
        page = desktop.new_page()
        page.set_default_timeout(9000)
        page.goto(origin + "/#auth")
        page.get_by_placeholder("3–64 个字符").fill(ACCOUNT["account"])
        page.get_by_placeholder("至少 8 位").fill(ACCOUNT["password"])
        with page.expect_response(is_write("/auth/sessions")) as logged:
            page.get_by_role("button", name=re.compile(r"登录(?:知芽|家长空间)")).click()
        assert logged.value.status == 201
        expect(page.get_by_role("heading", name=TITLE, exact=True).first).to_be_visible()
        result["desktop"].append("login_and_synthetic_book")

        with page.expect_response(is_write("/reading-sessions", "STARTED")) as started:
            with page.expect_response(lambda r: r.request.method == "POST" and
                                      urlsplit(r.url).path == "/api/v1/reading-sessions") as created:
                page.get_by_role("button", name="开始阅读", exact=True).first.click()
        sid = created.value.json()["data"]["readingSessionId"]
        route = f"/reading-sessions/{sid}"
        assert started.value.status == 201
        result["desktop"].append("create_start")
        expect(page.get_by_role("heading", name="和芽芽聊聊")).to_be_visible()
        for label in ("问问芽芽", "先继续看", "再问一个"):
            expect(page.get_by_role("button", name=label, exact=True)).to_have_count(0)
        opening = page.locator(".reader-conversation-opening p")
        expect(opening).to_be_visible()
        for width, height in ((1440, 900), (1366, 768), (1280, 800)):
            page.set_viewport_size({"width": width, "height": height})
            assert abs(page.locator(".narration-card").bounding_box()["y"] -
                       page.locator(".flipbook-stage").bounding_box()["y"]) < 1
            # Headless Chrome can hide the scrollbar while still reserving its gutter.
            scroll_width, available_width = page.evaluate("""() => {
                const { scrollWidth, clientWidth, offsetWidth } = document.documentElement;
                return [scrollWidth, Math.min(clientWidth, offsetWidth)];
            }""")
            assert scroll_width <= available_width, (width, height, scroll_width, available_width)
        assert sum(event["eventType"] == "QUESTION"
                   for event in client.get(origin + "/api/v1" + route).json()["data"]["events"]) == 1
        result["desktop"].append("aligned_spread_and_automatic_opener")
        reply_text = page.locator(".reader-conversation .reader-message:not(.reader-conversation-child) p")

        def type_answer(text, action, displayed):
            editor = page.get_by_label("输入孩子的回答")
            expect(editor).to_be_enabled()
            editor.fill(text)
            before = time.perf_counter()
            with page.expect_response(is_write(route + "/events", "ANSWER")) as answered:
                page.get_by_role("button", name="告诉芽芽", exact=True).click()
            receipt = require_receipt(answered.value, action)
            # The final text shares the media-readiness gate with the audio bar.
            expect(reply_text.last).to_contain_text(displayed, timeout=25_000)
            result["browser_response_ms_local"].append(round(1000 * (time.perf_counter() - before), 1))
            return receipt

        with page.expect_response(is_write("/voice/syntheses")) as reply_audio:
            type_answer("我想给叶子装两扇小翅膀。", "RESPOND", "小翅膀")
        source = reply_audio.value.request.post_data_json
        assert reply_audio.value.status == 201 and source["readReply"] and source["replayEvent"]
        first_reply = page.locator(".reader-conversation li").filter(has_text="叶子添上小翅膀")
        bar = first_reply.locator(".reader-voice-bar")
        expect(bar).to_have_text(re.compile(r"0:\d{2}"))
        expect(bar).to_have_attribute("aria-pressed", "true")
        mouth = page.locator(".reader-chat-heading .yaya-speaking-mouth")
        expect(mouth).to_have_count(1)
        expect(first_reply.locator("img[data-emotion]")).to_have_attribute("data-emotion", "happy")
        if screenshots:
            page.screenshot(path=screenshots / "desktop-reply-emotion.png")
        page.get_by_role("switch", name="芽芽回复自动播音").click()
        expect(bar).to_have_attribute("aria-pressed", "false")
        expect(mouth).to_have_count(0)
        bar.click()
        expect(bar).to_have_attribute("aria-pressed", "true")
        expect(mouth).to_have_count(1)
        bar.click()
        expect(mouth).to_have_count(0)
        result["voice"].append("reply_autoplay_opt_out_manual_replay_and_2d_mouth")
        type_answer("这样就可以飞到月亮背面啦。", "RESPOND", "月亮")
        expect(page.locator('.reader-conversation img[data-emotion="thinking"]')).to_have_count(1)
        expect(page.locator('.reader-voice-bar[aria-pressed="true"]')).to_have_count(0)
        assert "小翅膀" in wires[-1] and "我想给叶子装两扇小翅膀。" not in wires[-1]
        type_answer("你先别问，让我看看它怎么转。", "LISTEN", "好，我陪你看")
        type_answer("我们先休息一下。", "PAUSE", "先歇一会儿")
        type_answer("好了，我想聊聊小熊的帽子。", "RESPOND", REPLY)
        result["desktop"].append("multi_turn_listen_pause_resume")
        if screenshots:
            page.screenshot(path=screenshots / "desktop-reading.png")

        page.get_by_text("共读声音", exact=True).click()
        page.evaluate("""() => {
            window.yayaAmbientStarts = [];
            window.addEventListener('zhiya:ambient-playback', event => {
                if (event.detail.result === 'playing') window.yayaAmbientStarts.push(event.detail.scene);
            });
        }""")
        page.get_by_role("checkbox", name="开启环境音").check()
        page.wait_for_function("window.yayaAmbientStarts.includes('breeze')")
        page.get_by_role("combobox", name="环境音场景").select_option("rain")
        page.wait_for_function("window.yayaAmbientStarts.includes('rain')")
        assert page.locator(".reader-sound input[type=range]").count() == 5
        page.get_by_role("checkbox", name="总静音").check()
        page.get_by_role("checkbox", name="总静音").uncheck()
        page.wait_for_function("window.yayaAmbientStarts.filter(scene => scene === 'rain').length >= 2")
        page.get_by_role("checkbox", name="开启环境音").uncheck()
        result["voice"].append("real_web_audio_breeze_rain_mute_restore")

        detail = client.get(origin + "/api/v1" + route).json()["data"]
        rev = detail["session"]["revision"]
        headers = {"X-CSRF-Token": client.cookies["zhiya_csrf"]}
        transcription_fields = {"readingSessionId": str(sid), "pageNumber": "1", "revision": str(rev)}
        before = len(wires)
        for mode, status in (("error", 503), ("empty", 422), ("ok", 200)):
            voice.asr_mode = mode
            reply = client.post("/api/v1/voice/transcriptions", data=transcription_fields, headers=headers,
                                files={"file": ("speech.wav", voice.audio, "audio/wav")})
            assert reply.status_code == status, (mode, reply.status_code)
        assert len(wires) == before and reply.json()["data"]["text"] == TRANSCRIPT
        page.get_by_label("输入孩子的回答").fill(reply.json()["data"]["text"])
        page.get_by_role("combobox", name="发送方式").select_option("ask")
        with page.expect_response(is_write(route + "/questions")) as spoken_question:
            page.get_by_role("button", name="告诉芽芽", exact=True).click()
        require_receipt(spoken_question.value, "RESPOND")
        expect(reply_text.last).to_have_text(REPLY, timeout=25_000)
        assert wires[-1].endswith(TRANSCRIPT)
        result["voice"].append("asr_error_empty_and_confirmed_text_into_agent")

        asked = post(client, route + "/questions", {
            "inputText": "小熊的帽子是什么颜色？", "pageNumber": 1, "expectedRevision":
            client.get("/api/v1" + route).json()["data"]["session"]["revision"], "clientEventId": "local-voice-ask",
        })
        assert asked["outputText"] == REPLY
        voice.tts_fail = True
        body = {"interactionEventId": asked["interactionEventId"]}
        synth = client.post("/api/v1/voice/syntheses", json=body, headers=headers)
        assert synth.status_code == 503 and voice.speech[-1] == REPLY, synth.status_code
        saved = client.get("/api/v1" + route).json()["data"]["events"]
        assert any(e.get("outputText") == REPLY for e in saved)
        voice.tts_fail = False
        audio = post(client, "/voice/syntheses", body)
        assert client.get(audio["audioUrl"]).content == voice.audio
        result["voice"].append("ask_reply_tts_text_success_and_failure_recovery")

        page.reload()
        expect(page.get_by_role("button", name="下一页", exact=True)).to_be_enabled()
        expect(first_reply.locator("img[data-emotion]")).to_have_attribute("data-emotion", "happy")
        expect(page.get_by_role("switch", name="芽芽回复自动播音")).to_have_attribute("aria-checked", "false")
        with page.expect_response(is_write("/voice/syntheses")) as restored_audio:
            bar.click()
        body = restored_audio.value.request.post_data_json
        assert restored_audio.value.status == 201 and body["interactionEventId"] == source["interactionEventId"]
        assert body["readReply"] and body["replayEvent"]
        expect(bar).to_have_attribute("aria-pressed", "true")
        with page.expect_response(is_write(route + "/events", "PAGE_CHANGED")) as advanced:
            page.get_by_role("button", name="下一页", exact=True).click()
        assert advanced.value.status == 201
        expect(mouth).to_have_count(0)
        assert client.get(audio["audioUrl"]).status_code in (404, 409)
        next_story = "小熊把纸风车插进土里。"
        expect(page.get_by_text(next_story, exact=False).first).to_be_visible()
        page.get_by_role("button", name="上一页", exact=True).click()
        expect(page.get_by_text("松鼠把信轻轻放进信箱。", exact=False).first).to_be_visible()
        page.reload()
        expect(page.get_by_text(next_story, exact=False).first).to_be_visible()
        result["desktop"].append("page_forward_review_refresh")

        with page.expect_response(is_write(route + "/completions")) as completed:
            page.get_by_role("button", name="结束本次阅读").click()
        assert completed.value.status == 200
        expect(page.get_by_role("heading", name="本次共读小结")).to_be_visible()
        summary_title = page.get_by_role("dialog").get_by_text(TITLE, exact=True)
        expect(summary_title).to_be_visible()
        expect(summary_title).not_to_have_css("user-select", "none")
        result["desktop"].append("finish_and_summary")

        mobile_live = post(client, "/reading-sessions", {
            "childProfileId": profile, "storyVersionId": VERSION, "mode": "PARENT_CHILD",
        })["readingSessionId"]
        mobile_voice = browser.new_context(ignore_https_errors=True, viewport={"width": 390, "height": 844},
                                           is_mobile=True, locale="zh-CN", storage_state=desktop.storage_state())
        mobile_page = mobile_voice.new_page()
        mobile_page.goto(f"{origin}/mobile.html#reader/{mobile_live}")
        mobile_page.get_by_label("输入孩子的回答").fill("我想给叶子装两扇小翅膀。")
        with mobile_page.expect_response(is_write("/voice/syntheses")) as phone_audio:
            mobile_page.get_by_role("button", name="告诉芽芽", exact=True).click()
        assert phone_audio.value.status == 201 and phone_audio.value.request.post_data_json["readReply"]
        phone_reply = mobile_page.locator(".reader-conversation li").filter(has_text="叶子添上小翅膀")
        expect(phone_reply.locator("img[data-emotion]")).to_have_attribute("data-emotion", "happy")
        expect(phone_reply.locator(".reader-voice-bar")).to_have_attribute("aria-pressed", "false")
        phone_reply.locator(".reader-voice-bar").click()
        expect(mobile_page.locator(".reader-chat-heading .yaya-speaking-mouth")).to_have_count(1)
        if screenshots:
            mobile_page.screenshot(path=screenshots / "mobile-reply-emotion.png")
        mobile_page.reload()
        expect(phone_reply.locator("img[data-emotion]")).to_have_attribute("data-emotion", "happy")
        mobile_voice.close()
        result["mobile"].append("mobile_reply_mouth_and_restored_emotion")

        mobile_sid = post(client, "/reading-sessions",
                          {"childProfileId": profile, "storyVersionId": ORIGINAL_VERSION,
                           "mode": "PARENT_CHILD"})["readingSessionId"]
        mobile_route = f"/reading-sessions/{mobile_sid}"
        phone = browser.new_context(ignore_https_errors=True, viewport={"width": 390, "height": 844},
                                    is_mobile=True, locale="zh-CN", storage_state=desktop.storage_state())
        handset = phone.new_page()
        handset.set_default_timeout(9000)
        with handset.expect_response(is_write(mobile_route + "/events", "STARTED")) as mobile_start:
            handset.goto(f"{origin}/mobile.html#reader/{mobile_sid}")
        assert mobile_start.value.status == 201
        send = handset.get_by_role("button", name="告诉芽芽", exact=True)
        expect(send).to_be_visible()
        handset.set_viewport_size({"width": 360, "height": 800})
        font_settings = phone.new_cdp_session(handset)
        font_settings.send("Page.setFontSizes", {"fontSizes": {"standard": 24}})
        assert send.evaluate("""button => {
            const range = document.createRange();
            range.selectNodeContents(button);
            const text = range.getBoundingClientRect(), box = button.getBoundingClientRect();
            return text.left >= box.left && text.right <= box.right && box.right <= innerWidth;
        }""")
        font_settings.send("Page.setFontSizes", {"fontSizes": {"standard": 16}})

        def answer_mobile(text, action, reason=None):
            handset.get_by_label("输入孩子的回答").fill(text)
            with handset.expect_response(is_write(mobile_route + "/events", "ANSWER")) as response:
                handset.get_by_role("button", name="告诉芽芽", exact=True).click()
            data = require_receipt(response.value, action)
            assert data["agentReceipt"]["reason"] == reason

        answer_mobile("你先别问，让我看看它怎么转。", "LISTEN")
        expect(handset.get_by_text("好，我陪你看。", exact=False).first).to_be_visible()
        answer_mobile("我们先休息一下。", "PAUSE")
        before = len(wires)
        answer_mobile("好了，我想聊聊小熊的帽子。", "PAUSE", "BOOK_SOURCE_NOT_ALLOWED")
        assert len(wires) == before
        handset.reload()
        expect(handset.get_by_text("这本绘本暂不支持芽芽在线回应", exact=False).first).to_be_visible()
        result["mobile"].append("approved_original_local_fallback")
        result["mobile"].append("reader_interaction_listen_pause_resume_refresh")
        if screenshots:
            send.scroll_into_view_if_needed()
            handset.screenshot(path=screenshots / "mobile-reading.png")
        next_button = handset.get_by_role("button", name=re.compile("下一页"))
        phone.set_offline(True)
        next_button.click()
        handset.wait_for_timeout(400)
        phone.set_offline(False)
        retry = handset.get_by_role("button", name="重新核对进度")
        if retry.is_visible():
            retry.click()
        else:
            next_button.click()
        expect(handset.get_by_text(next_story, exact=False).first).to_be_visible()
        result["mobile"].append("offline_page_write_recovery")
        handset.set_viewport_size({"width": 320, "height": 568})
        handset.goto(f"{origin}/mobile.html#profile")
        opener = handset.locator('.yaya-consent [aria-haspopup="dialog"]')
        expect(opener).to_be_visible()
        root = handset.locator("html")
        original_overflow = root.evaluate("el => getComputedStyle(el).overflowY")
        opener.click()
        consent_dialog = handset.get_by_role("dialog", name="芽芽智能共读授权说明")
        expect(root).to_have_css("overflow-y", "hidden")
        expect(consent_dialog.get_by_role("heading", level=2)).to_be_focused()
        expect(consent_dialog.get_by_text("本授权仅适用于芽芽 2.0", exact=False)).to_be_in_viewport(ratio=1)
        notice = consent_dialog.locator(".consent-notice")
        assert notice.evaluate("el => el.scrollTop") == 0
        assert notice.evaluate("el => { el.scrollTop = el.scrollHeight; return el.scrollTop > 0 }")
        handset.keyboard.press("Escape")
        expect(opener).to_be_focused()
        expect(root).to_have_css("overflow-y", original_overflow)
        result["mobile"].append("small_screen_consent_notice_focus_and_first_paragraph")
        home = desktop.new_page()
        home.goto(origin + "/#home")
        copy = home.locator(".home-copy > :is(h1, p)")
        expect(copy.first).to_be_visible()
        for text in copy.all():
            assert text.evaluate("el => !el.isContentEditable")
            expect(text).to_have_css("caret-color", "rgba(0, 0, 0, 0)")
        home.locator("#home-title span").first.click()
        assert home.evaluate("document.activeElement === document.body")
        home.goto(origin + "/#account/shelf")
        search = home.get_by_placeholder("搜索已加载的绘本")
        search.click()
        expect(search).to_be_focused()
        expect(search).not_to_have_css("caret-color", "rgba(0, 0, 0, 0)")
        home.keyboard.type(TITLE)
        expect(search).to_have_value(TITLE)
        home.close()
        result["desktop"].append("home_static_copy_hides_caret_and_search_keeps_caret")
        check_native_scrolling(browser, origin, desktop.storage_state())
        result["desktop"].append("hidden_scrollbars_native_wheel_keyboard_and_modal_lock")
        result["mobile"].append("hidden_scroll_indicators_with_native_touch")
        check_loading_states(desktop, phone, origin, VERSION, TITLE, screenshots)
        result["desktop"].append("four_yaya_poses_and_book_ready")
        result["mobile"].append("reduced_motion_and_book_loading_failure")
        result["browser"] = {"engine": "Chromium", "version": browser.version, "mobile": "viewport emulation"}
        browser.close()
    return result


def launch(certificate_tool, screenshots=None, *, checks=None):
    with tempfile.TemporaryDirectory(prefix="gate1-synthetic-") as temp:
        path = Path(temp)
        db_path = path / "staging.sqlite3"
        os.environ.update(ZHIYA_DB_PATH=str(db_path), YAYA_AGENT2_STAGE="staging", YAYA_AGENT2_MODE="off")
        from app.config import Settings
        from app.db import yaya_agent as ledger
        from app.main import create_app
        from app.model_gateway import ModelGateway
        from app.services.yaya_agent import YayaAgent
        from app.services.yaya_agent_config import MODEL, YayaSettings
        from app.speech_config import SpeechSettings

        with closing(sqlite3.connect(db_path)) as db:
            db.executescript((ROOT / "database" / "schema.sql").read_text(encoding="utf-8"))
        seed = runpy.run_path(str(ROOT / "infra" / "staging" / "seed.py"))["seed"]
        seed.__globals__["DB"] = db_path
        seed()
        ledger.install()
        certificate, key = path / "localhost.pem", path / "localhost.key"
        subprocess.run([certificate_tool, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
                        "-keyout", str(key), "-out", str(certificate)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        app = create_app(Settings(), SpeechSettings(api_key="synthetic-voice-placeholder",
                         tts_api_url="https://mock.invalid/speech"), yaya_settings=YayaSettings())
        app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True))
        logging.getLogger("zhiya").setLevel(logging.WARNING)
        wires = []
        voice = VoiceFixture()

        def provider(request):
            content = json.loads(request.content)["messages"][-1]["content"]
            wires.append(content)
            message = content.split("用户输入：\n")[-1]
            result = ("叶子添上小翅膀就像一架小小飞船。" if "两扇小翅膀" in message else
                      "它可以带着你飞到月亮背面。" if "月亮背面" in message else REPLY)
            answer = fixture_reply(content) or {"reply": result, "next_action": "RESPOND"}
            if "两扇小翅膀" in message:
                answer["emotion"] = "happy"
            elif "月亮背面" in message:
                answer["emotion"] = "thinking"
            return httpx.Response(200, json={"model": MODEL, "choices": [{"finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(answer)}}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 10}})

        model = Settings(model_api_url="https://ws-local-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
                         model_api_key="synthetic-local-model-placeholder", model_name=MODEL)
        gateway = ModelGateway(model, transport=httpx.MockTransport(provider))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(app, ssl_keyfile=str(key), ssl_certfile=str(certificate),
                                                   access_log=False, log_level="warning"))
            worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            worker.start()
            try:
                until = time.monotonic() + 10
                while not server.started and worker.is_alive() and time.monotonic() < until:
                    time.sleep(.03)
                assert server.started
                with httpx.Client(base_url=origin, verify=str(certificate), trust_env=False) as client:
                    post(client, "/auth/registrations", ACCOUNT)
                    guardian = post(client, "/auth/sessions", ACCOUNT)["accountId"]
                    profile = post(client, "/child-profiles", {"nickname": "合成小芽", "ageBand": "AGE_3_4",
                                                                "preferredMinutes": 10})["childProfileId"]
                    with closing(sqlite3.connect(db_path)) as db, db:
                        db.execute("INSERT INTO storybooks VALUES (?, ?, 'ORIGINAL', 1)", (ORIGINAL_VERSION, guardian))
                        db.execute("""INSERT INTO story_versions
                            (id, storybook_id, version_no, title, topics_json, age_min, age_max,
                             license_note, status, reviewed_by_id, reviewed_at, created_at, branching)
                            VALUES (?, ?, 1, '纸风车原创练习', '[]', 3, 6, '合成素材', 'APPROVED_PRIVATE', ?, 1, 1, 0)""",
                                   (ORIGINAL_VERSION, ORIGINAL_VERSION, guardian))
                        db.execute("""INSERT INTO story_pages
                            (version_id, page_no, body_text, image_ref, default_next_page_number)
                            SELECT ?, page_no, body_text, image_ref, COALESCE(default_next_page_number, 4)
                            FROM story_pages WHERE version_id=?""", (ORIGINAL_VERSION, VERSION))
                        db.execute("""INSERT INTO story_pages (version_id, page_no, body_text, image_ref)
                            VALUES (?, 4, '小熊收好了纸风车。', '')""", (ORIGINAL_VERSION,))
                    ledger.grant_input_consent(guardian, profile, int(time.time() * 1000) + 3_600_000,
                                               notice_version=ledger.YAYA_CONSENT_NOTICE_VERSION)
                    settings = YayaSettings(mode="allowlist", guardians=frozenset({guardian}), model=model,
                        model_input_profiles=frozenset({(guardian, profile)}), ledger_secret="isolated-" * 5)
                    app.state.yaya_agent = YayaAgent(settings, gateway)
                    app.state.voice_gateway = voice
                    result = (checks or browser_checks)(origin, client, profile, voice, wires, screenshots)
            finally:
                server.should_exit = True
                worker.join(timeout=10)
                asyncio.run(gateway.__aexit__(None, None, None))
        result["scope"] = "local_https_browser_synthetic_model_and_voice_transport"
        result["real_provider_calls"] = 0
        result["synthetic_model_calls"] = len(wires)
        result["source_revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openssl", default="openssl")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--screenshots", type=Path, help="Directory for the reading views and four desktop/mobile loading poses")
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    measured = launch(args.openssl, args.screenshots)
    measured["sticker_turns"] = launch(args.openssl, args.screenshots, checks=check_turns)
    args.output.write_text(json.dumps(measured, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(measured, ensure_ascii=False))
