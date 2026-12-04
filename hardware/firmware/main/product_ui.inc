/* Product presentation over the H06 reader's navigation, input and media owner. */
static lv_obj_t *product_network_label, *product_volume_label;
static lv_obj_t *product_quieter, *product_louder;
static lv_obj_t *voice_layer, *voice_status, *voice_record, *voice_replay, *voice_record_label;
static product_device_status_t shown_status;
static uint32_t product_context;
static bool status_dirty, voice_submit_failed;
static scene_t settings_from;
static const char product_retry[] = "请重试";
#ifdef ZHIYA_H11_ONLINE
static h11_online_view_t online_display;
static lv_obj_t *online_next;

static bool online_display_changed(void)
{
    h11_online_view_t current;
    h11_online_view(&current);
    const bool changed = current.state != online_display.state ||
                         current.visible != online_display.visible ||
                         current.generation != online_display.generation ||
                         current.image_visit != online_display.image_visit ||
                         current.revision != online_display.revision;
    if (!changed && online_next && current.writable != online_display.writable) {
        lv_obj_set_state(online_next, LV_STATE_DISABLED, !current.writable);
        online_display.writable = current.writable;
    }
    h11_wipe(&current, sizeof(current));
    return changed;
}
#endif

static void status_bar(const char *title)
{
    lv_obj_t *bar = panel(0, 0, 800, 58, FOREST);
    if (bar) {
        lv_obj_set_style_radius(bar, 0, 0);
        lv_obj_set_style_text_color(bar, lv_color_hex(PAPER), 0);
        label(bar, "知芽", 24, 13, 76, 36);
        lv_obj_t *heading = label(bar, title, 108, 13, 448, 36);
        if (heading) {
            lv_label_set_long_mode(heading, LV_LABEL_LONG_DOT);
        }
#ifdef ZHIYA_PRODUCT_HOST
        label(bar, "主机预览", 576, 13, 116, 36);
#endif
    }
    lv_obj_t *badge = panel(698, 10, 78, 38, PEACH);
    if (badge) {
        lv_obj_t *caption = lv_label_create(badge);
        if (caption) {
            lv_label_set_text(caption, "DEMO");
            lv_obj_center(caption);
        }
    }
}

static lv_obj_t *product_label(lv_obj_t *parent, const char *text, int x, int y, int width,
                               int height, unsigned color, const lv_font_t *font)
{
    lv_obj_t *object = label(parent, text, x, y, width, height);
    if (object) {
        lv_obj_set_style_text_color(object, lv_color_hex(color), 0);
        if (font) {
            lv_obj_set_style_text_font(object, font, 0);
        }
    }
    return object;
}

static lv_obj_t *title(const char *text, int x, int y, int width)
{
    return product_label(screen, text, x, y, width, 52, FOREST, &product_heading_font);
}

static lv_obj_t *card(int x, int y, int width, int height, unsigned color)
{
    lv_obj_t *object = panel(x, y, width, height, color);
    if (object) {
        lv_obj_set_style_border_width(object, 1, 0);
        lv_obj_set_style_border_color(object, lv_color_hex(0xDED4C0), 0);
    }
    return object;
}

static void product_invalidate_voice(void)
{
    if (++product_context == 0) {
        ++product_context;
    }
    product_device_context(product_context);
}

static const char *network_text(product_net_t network)
{
    switch (network) {
    case PRODUCT_NET_CONNECTING: return "网络连接中";
    case PRODUCT_NET_ONLINE: return "已连接 Wi-Fi";
    default: return "离线，可本地阅读";
    }
}

static void product_poll(void)
{
    const product_device_status_t status = product_device_status();
    if (product_network_label && (status_dirty || status.network != shown_status.network)) {
        lv_label_set_text(product_network_label, network_text(status.network));
    }
    if (product_volume_label && (status_dirty || status.volume != shown_status.volume)) {
        lv_label_set_text_fmt(product_volume_label, "%u / %u", status.volume, PRODUCT_VOLUME_MAX);
        lv_obj_set_state(product_quieter, LV_STATE_DISABLED, status.volume == 0);
        lv_obj_set_state(product_louder, LV_STATE_DISABLED, status.volume >= PRODUCT_VOLUME_MAX);
    }
    if (voice_layer && (status_dirty || status.voice != shown_status.voice ||
                        status.voice_context != shown_status.voice_context)) {
        const product_voice_t state = status.voice_context == product_context ?
                                      status.voice : PRODUCT_VOICE_IDLE;
        const char *text;
        switch (state) {
        case PRODUCT_VOICE_STARTING: text = "正在准备录音"; break;
        case PRODUCT_VOICE_RECORDING: text = "录音中"; break;
        case PRODUCT_VOICE_STOPPING: text = "正在结束录音"; break;
        case PRODUCT_VOICE_READY: text = "录音已结束，可以回放"; break;
        case PRODUCT_VOICE_PLAYING: text = "正在播放录音"; break;
        case PRODUCT_VOICE_ERROR: text = "录音或回放失败，请重试"; break;
        default: text = "点开始录音后才会录制"; break;
        }
        lv_label_set_text(voice_status, voice_submit_failed ? "操作未完成，请重试" : text);
        lv_label_set_text(voice_record_label, state == PRODUCT_VOICE_RECORDING ? "结束录音" : "开始录音");
        lv_obj_set_state(voice_record, LV_STATE_DISABLED,
                         state == PRODUCT_VOICE_STARTING || state == PRODUCT_VOICE_STOPPING ||
                         state == PRODUCT_VOICE_PLAYING);
        lv_obj_set_state(voice_replay, LV_STATE_DISABLED, state != PRODUCT_VOICE_READY);
    }
    shown_status = status;
    status_dirty = false;
}

static const reader_book_t *home_book(void)
{
    if (reader_current(&session) && session.status == READER_IN_PROGRESS) {
        return session.book;
    }
    return reader_demo.count ? &reader_demo.books[0] : NULL;
}

static void product_mascot(void)
{
    lv_obj_t *stage = card(534, 74, 242, 316, SAGE);
    if (!stage || !product_mascot_pixels) {
        return;
    }
    static lv_image_dsc_t mascot;
    mascot = (lv_image_dsc_t){
        .header = {.magic = LV_IMAGE_HEADER_MAGIC, .cf = LV_COLOR_FORMAT_RGB565,
                   .w = PRODUCT_MASCOT_W, .h = PRODUCT_MASCOT_H, .stride = PRODUCT_MASCOT_W * 2},
        .data_size = PRODUCT_MASCOT_W * PRODUCT_MASCOT_H * 2, .data = product_mascot_pixels,
    };
    lv_obj_t *image = lv_image_create(stage);
    if (image) {
        lv_image_set_src(image, &mascot);
        lv_obj_align(image, LV_ALIGN_TOP_MID, 0, 22);
    }
    lv_obj_t *caption = product_label(stage, "芽芽", 0, 270, 240, 34, FOREST, NULL);
    if (caption) {
        lv_obj_set_style_text_align(caption, LV_TEXT_ALIGN_CENTER, 0);
    }
}

static void product_shelf(void)
{
    status_bar("我的绘本");
    bind_touch(panel(24, 70, 752, 324, CREAM), NO_ACTION, true);
    const size_t first = shelf_page * 2;
    if (!reader_demo.count) {
        card(24, 74, 752, 316, PAPER);
        title("本机暂无可读绘本", 54, 140, 630);
        product_label(screen, "请家长检查本地绘本资源", 54, 204, 630, 48, 0x61685C, NULL);
    } else if (reader_demo.count == 1) {
        const reader_book_t *book = reader_demo.books;
        bind_touch(card(24, 70, 456, 324, SAGE), FIRST_BOOK, true);
        picture(0, book->cover, 24, 70, 456, 324);
        if (pictures[0].frame) {
            bind_touch(pictures[0].frame, FIRST_BOOK, true);
        }
        card(496, 70, 280, 324, PAPER);
        title(book->title, 514, 101, 244);
        lv_obj_t *meta = product_label(screen, "", 514, 174, 244, 78, 0x61685C, NULL);
        lv_label_set_text_fmt(meta, "适合 %u–%u 岁\n共 %u 页", (unsigned)book->age_min,
                             (unsigned)book->age_max, (unsigned)book->page_count);
        button("绘本详情", 514, 306, 244, FIRST_BOOK, true, true);
    } else {
        for (unsigned slot = 0; slot < 2 && first + slot < reader_demo.count; ++slot) {
            const reader_book_t *book = &reader_demo.books[first + slot];
            const int x = 24 + slot * 384;
            const action_t open = slot ? SECOND_BOOK : FIRST_BOOK;
            bind_touch(card(x, 70, 368, 324, PAPER), open, true);
            picture(slot, book->thumb, x + 16, 84, 336, 166);
            if (pictures[slot].frame) {
                bind_touch(pictures[slot].frame, open, true);
            }
            lv_obj_t *name = product_label(screen, book->title, x + 16, 260, 256, 35, FOREST, NULL);
            lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);
            lv_obj_t *pages = product_label(screen, "", x + 274, 260, 82, 36, 0x61685C, NULL);
            lv_label_set_text_fmt(pages, "%u 页", (unsigned)book->page_count);
            button("绘本详情", x + 16, 316, 336, open, true, true);
        }
    }
    button("返回首页", 24, 410, 148, BACK, true, false);
    if (reader_demo.count > 2) {
        button("上一组", 382, 410, 120, SHELF_PREV, shelf_page > 0, false);
        lv_obj_t *page = product_label(screen, "", 524, 425, 108, 36, FOREST, NULL);
        lv_label_set_text_fmt(page, "%u / %u", (unsigned)shelf_page + 1,
                              (unsigned)((reader_demo.count + 1) / 2));
        button("下一组", 656, 410, 120, SHELF_NEXT, first + 2 < reader_demo.count, false);
    }
}

#ifdef ZHIYA_H11_ONLINE
static void product_online(void)
{
    status_bar("在线阅读");
    lv_obj_t *content = card(24, 123, 752, 268, PAPER);
    if (online_display.visible) {
        lv_obj_t *page = product_label(screen, "", 24, 77, 752, 38, FOREST, NULL);
        lv_label_set_text_fmt(page, "第 %" PRIu64 " 页", online_display.page);
        if (content) {
            picture_t *picture = &pictures[0];
            picture->frame = panel(40, 139, H11_IMAGE_WIDTH, H11_IMAGE_HEIGHT, CREAM);
            if (picture->frame) {
                picture->caption = product_label(picture->frame,
                    online_display.image_visit ? "图片加载中" : "图片暂不可用", 0, 0, 240, 38, 0x61685C, NULL);
                if (picture->caption) {
                    lv_obj_center(picture->caption);
                }
                h11_online_image_request(online_display.image_visit);
            }
            lv_obj_t *scroll = card(380, 139, 380, H11_IMAGE_HEIGHT, PAPER);
            if (scroll) {
                lv_obj_add_flag(scroll, LV_OBJ_FLAG_SCROLLABLE);
                lv_obj_set_scroll_dir(scroll, LV_DIR_VER);
                lv_obj_t *text = product_label(scroll, "", 8, 4, 360, LV_SIZE_CONTENT, INK, &h06_reader_font);
                if (text) {
                    lv_label_set_long_mode(text, LV_LABEL_LONG_WRAP);
                    lv_label_set_text_static(text, online_display.text);
                }
            }
        }
        online_next = button("下一页", 600, 410, 176, NEXT_ONLINE, online_display.writable, true);
#ifdef ZHIYA_H13_SIMULATION
        button("芽芽问答", 392, 410, 184, OPEN_ONLINE_VOICE, true, false);
#endif
    } else if (online_display.state == H11_WAIT_PARENT || online_display.state == H11_CLAIMING) {
        product_label(screen, "家长绑定", 24, 77, 752, 38, FOREST, NULL);
        product_label(screen, online_display.public_pair, 48, 155, 704, 115, INK, NULL);
        product_label(screen, online_display.state == H11_CLAIMING ? "网络连接中" : "请家长通过串口完成绑定",
                      48, 290, 704, 52, FOREST, NULL);
    } else {
        const bool retry = online_display.state == H11_REVOKED || online_display.state == H11_EXPIRED ||
                           online_display.state == H11_UNPAIRED;
        const char *message = "网络连接中";
        switch (online_display.state) {
        case H11_UNPAIRED: message = "请家长连接 Wi-Fi 或重试绑定"; break;
        case H11_AUTHORIZED: message = "已绑定"; break;
        case H11_EXPIRED: message = "请重试绑定"; break;
        case H11_REVOKED: message = "绑定已结束"; break;
        default: break;
        }
        product_label(screen, message, 48, 180, 704, 52, FOREST, NULL);
        if (retry) {
            button("重试", 600, 410, 176, REPAIR_ONLINE, true, false);
        }
    }
    button("返回首页", 24, 410, 170, BACK, true, false);
}
#endif

#ifdef ZHIYA_H13_SIMULATION
static h13_voice_view_t voice_display;
static lv_obj_t *online_voice_status, *online_voice_transcript, *online_voice_question, *online_voice_answer;
static lv_obj_t *online_voice_press, *online_voice_who, *online_voice_what, *online_voice_test;

static void product_clear_online_voice(void)
{
    h11_wipe(&voice_display, sizeof(voice_display));
}

static void online_voice_touch(lv_event_t *event)
{
    switch (lv_event_get_code(event)) {
    case LV_EVENT_PRESSED:
        h13_voice_press();
        break;
    case LV_EVENT_RELEASED:
        h13_voice_release(false);
        break;
    case LV_EVENT_PRESS_LOST:
    case LV_EVENT_INDEV_RESET:
        if (scene == ONLINE_VOICE) {
            h13_voice_release(true);
        }
        break;
    default:
        break;
    }
}

static const char *online_voice_message(void)
{
    if (voice_display.notice == H13_NOTICE_UNKNOWN) { return "操作结果未知"; }
    if (voice_display.notice == H13_NOTICE_ERROR) { return "录音或网络操作未完成，请重试"; }
    if (voice_display.notice == H13_NOTICE_FAILED) { return "操作失败"; }
    if (voice_display.notice == H13_NOTICE_RESULT_LOST) { return "操作已完成，结果无法取回"; }
    if (voice_display.notice == H13_NOTICE_BLOCKED) { return "回答不可显示"; }
    if (voice_display.notice == H13_NOTICE_AUTH) { return "授权已失效，正在检查"; }
    if (voice_display.notice == H13_NOTICE_LINK) { return "网络不可用"; }
    switch (voice_display.state) {
    case V_DISABLED: return "正在检查家长授权或网络";
    case V_STARTING: return "正在启动录音";
    case V_RECORDING: return "正在录音，松手结束";
    case V_STOPPING:
    case V_RECORDED:
    case V_RECOGNIZING: return "正在识别";
    case V_CONFIRM: return "请选择并确认一个测试问题";
    case V_ASKING:
    case V_WAIT_ANSWER: return "芽芽正在思考";
    case V_SYNTHESIZING:
    case V_FETCH:
    case V_DOWNLOADING:
    case V_PLAY_READY: return "正在准备当前页测试音";
    case V_PLAYING: return "正在播放当前页测试音";
    default: return voice_display.notice == H13_NOTICE_TEST_ANSWER ? "芽芽的测试回答" :
                    "模拟能力就绪";
    }
}

static void online_voice_enable(lv_obj_t *button, bool enabled)
{
    if (button) {
        lv_obj_set_state(button, LV_STATE_DISABLED, !enabled);
    }
}

static void product_poll_online_voice(void)
{
    h13_voice_view_t next;
    h13_voice_view(&next);
    const bool changed = next.state != voice_display.state || next.notice != voice_display.notice ||
                         next.capabilities != voice_display.capabilities || next.question != voice_display.question ||
                         strcmp(next.transcript, voice_display.transcript) ||
                         strcmp(next.answer, voice_display.answer);
    if (changed) {
        product_clear_online_voice();
        voice_display = next;
        if (online_voice_status) {
            lv_label_set_text_static(online_voice_status, online_voice_message());
        }
        if (online_voice_transcript) {
            lv_label_set_text_static(online_voice_transcript, voice_display.transcript);
        }
        if (online_voice_answer) {
            lv_label_set_text_static(online_voice_answer, voice_display.answer);
        }
        if (online_voice_question) {
            lv_label_set_text_static(online_voice_question, voice_display.question == V_WHO ?
                "故事里有谁？" : voice_display.question == V_WHAT_HAPPENED ? "这一页发生了什么？" : "");
        }
    }
    h11_wipe(&next, sizeof(next));
    const bool ready = voice_display.state == V_READY || voice_display.state == V_ANSWER;
    const bool recording = voice_display.state == V_STARTING || voice_display.state == V_RECORDING;
    online_voice_enable(online_voice_press, (ready || recording) && (voice_display.capabilities & V_ASR));
    const bool ask = (ready || voice_display.state == V_CONFIRM) && (voice_display.capabilities & V_ASK);
    online_voice_enable(online_voice_who, ask);
    online_voice_enable(online_voice_what, ask);
    online_voice_enable(online_voice_test, ready && (voice_display.capabilities & V_TTS));
}

static void product_online_voice(void)
{
    status_bar("芽芽语音问答");
    product_mascot();
    card(24, 74, 494, 318, PAPER);
    product_label(screen, "隔离模拟 · 固定问题和测试音", 42, 90, 458, 32, FOREST, NULL);
    online_voice_status = product_label(screen, "正在检查家长授权或网络", 42, 129, 458, 32, FOREST, NULL);
    product_label(screen, "模拟转写", 42, 167, 458, 32, FOREST, NULL);
    online_voice_transcript = product_label(screen, "", 42, 203, 458, 56, INK, NULL);
    online_voice_question = product_label(screen, "", 42, 235, 458, 30, FOREST, NULL);
    product_label(screen, "测试回答", 42, 268, 458, 32, FOREST, NULL);
    online_voice_answer = product_label(screen, "", 42, 304, 458, 78, INK, NULL);
    if (online_voice_transcript) { lv_label_set_long_mode(online_voice_transcript, LV_LABEL_LONG_WRAP); }
    if (online_voice_answer) { lv_label_set_long_mode(online_voice_answer, LV_LABEL_LONG_WRAP); }
    button("返回", 24, 410, 94, CLOSE_ONLINE_VOICE, true, false);
    online_voice_press = button("按住说话", 128, 410, 136, NO_ACTION, false, true);
    online_voice_what = button("这一页发生了什么？", 274, 410, 224, ONLINE_VOICE_WHAT, false, false);
    online_voice_who = button("故事里有谁？", 504, 410, 150, ONLINE_VOICE_WHO, false, false);
    online_voice_test = button("测试音", 662, 410, 114, ONLINE_VOICE_TEST, false, false);
    if (online_voice_press) {
        static const lv_event_code_t events[] = {
            LV_EVENT_PRESSED, LV_EVENT_RELEASED, LV_EVENT_PRESS_LOST, LV_EVENT_INDEV_RESET,
        };
        for (size_t i = 0; i < sizeof(events) / sizeof(events[0]); ++i) {
            lv_obj_add_event_cb(online_voice_press, online_voice_touch, events[i], NULL);
        }
    }
}
#endif

static void product_draw(void)
{
#ifdef ZHIYA_H11_ONLINE
    online_next = NULL;
#endif
    product_network_label = product_volume_label = NULL;
    product_quieter = product_louder = NULL;
    voice_layer = voice_status = voice_record = voice_replay = voice_record_label = NULL;
    product_invalidate_voice();
    status_dirty = true;

    switch (scene) {
#ifdef ZHIYA_H13_SIMULATION
    case ONLINE_VOICE:
        product_online_voice();
        break;
#endif
    case WELCOME:
        status_bar("绘本共读");
        card(24, 74, 494, 316, PAPER);
        panel(50, 108, 48, 5, GOLD);
        title("知芽绘本共读", 50, 130, 434);
        product_label(screen, "陪孩子读好每一页", 50, 197, 430, 42, 0x61685C, NULL);
        panel(50, 261, 442, 95, SAGE);
        product_network_label = product_label(screen, "", 68, 272, 400, 36, FOREST, NULL);
        product_label(screen, reader_demo.count ? "设备已启动 · 本地绘本可读" : "设备已启动 · 暂无本地绘本",
                      68, 309, 400, 38, 0x61685C, NULL);
        product_mascot();
        button("设备状态", 24, 410, 174, OPEN_SETTINGS, true, false);
        button("进入本地演示", 524, 410, 252, ENTER, true, true);
        break;
    case HOME: {
        status_bar("首页");
        const reader_book_t *book = home_book();
        const reader_page_t *page = session.status == READER_IN_PROGRESS ? reader_current(&session) : NULL;
        if (book) {
            picture(0, book->cover, 24, 70, 456, 324);
        } else {
            panel(24, 70, 456, 324, SAGE);
            title("本机暂无可读绘本", 50, 177, 405);
        }
        card(496, 70, 280, 324, PAPER);
        product_label(screen, page ? "上次读到" : "今天的故事", 514, 98, 244, 40, 0x61685C, NULL);
        if (book) {
            title(book->title, 514, 151, 244);
            lv_obj_t *progress = product_label(screen, "", 514, 219, 244, 38, FOREST, NULL);
            if (page) {
                lv_label_set_text_fmt(progress, "第 %u 页 / 共 %u 页", (unsigned)page->number,
                                      (unsigned)book->page_count);
            } else {
                lv_label_set_text_fmt(progress, "本地绘本 · 共 %u 页", (unsigned)book->page_count);
            }
        }
        product_network_label = product_label(screen, "", 514, 319, 244, 38, 0x61685C, NULL);
        button("我的绘本", 24, 410, 166, OPEN_SHELF, true, false);
        button("设备状态", 204, 410, 166, OPEN_SETTINGS, true, false);
#ifdef ZHIYA_H11_ONLINE
        button("在线阅读", 382, 410, 142, OPEN_ONLINE, h11_online_available(), false);
#endif
        button(page ? "继续阅读" : "开始阅读", 536, 410, 240, RESUME, book != NULL, true);
        break;
    }
    case SHELF:
        product_shelf();
        break;
    case DETAIL: {
        status_bar("绘本详情");
        picture(0, selected->cover, 24, 70, 456, 324);
        card(496, 70, 280, 324, PAPER);
        title(selected->title, 514, 100, 244);
        lv_obj_t *age = product_label(screen, "", 514, 171, 244, 35, 0x61685C, NULL);
        lv_label_set_text_fmt(age, "适合 %u–%u 岁",
                              (unsigned)selected->age_min, (unsigned)selected->age_max);
        if (*selected->summary) {
            lv_obj_t *summary = product_label(screen, selected->summary, 514, 218, 244, 99, INK, NULL);
            lv_label_set_long_mode(summary, LV_LABEL_LONG_DOT);
        }
        lv_obj_t *pages = product_label(screen, "", 514, 330, 244, 34, FOREST, NULL);
        lv_label_set_text_fmt(pages, "共 %u 页", (unsigned)selected->page_count);
        button("回书架", 24, 410, 150, BACK, true, false);
        button("开始阅读", 524, 410, 252, START, true, true);
        break;
    }
    case READING: {
        const reader_page_t *page = reader_current(&session);
        status_bar(selected->title);
        picture(0, page->image, 24, 70, 456, 324);
        card(496, 70, 280, 324, PAPER);
        reading_body(page->text);
        const bool more = page->next != 0 && session.length < READER_MAX_HISTORY;
        button("回书架", 24, 410, 110, BACK, true, false);
        button("上一页", 144, 410, 106, PREVIOUS, session.length > 1, false);
        button("下一页", 260, 410, 106, NEXT, more, true);
        panel(378, 422, 128, 36, SAGE);
        lv_obj_t *progress = product_label(screen, "", 378, 424, 128, 33, FOREST, NULL);
        lv_obj_set_style_text_align(progress, LV_TEXT_ALIGN_CENTER, 0);
        lv_label_set_text_fmt(progress, "%u / %u 页", (unsigned)page->number, (unsigned)selected->page_count);
        button("录音", 518, 410, 108, OPEN_VOICE, true, false);
        button(more ? "结束" : "完成阅读", 636, 410, 140,
               page->next ? ASK_FINISH : COMPLETE, true, !more);
        break;
    }
    case CONFIRM:
        status_bar(selected->title);
        card(128, 108, 544, 270, PAPER);
        title("要结束本次阅读吗？", 166, 144, 472);
        product_label(screen, "可以继续看这一页", 166, 214, 420, 48, 0x61685C, NULL);
        button("继续阅读", 166, 292, 218, KEEP_READING, true, true);
        button("结束阅读", 416, 292, 218, FINISH, true, false);
        break;
    case SUMMARY: {
        status_bar("阅读小结");
        card(128, 86, 544, 304, PAPER);
        panel(166, 125, 56, 5, GOLD);
        title(reader_unique_pages(&session) == selected->page_count ? "读完了！" : "本次阅读已结束",
              166, 149, 470);
        product_label(screen, selected->title, 166, 229, 456, 41, FOREST, NULL);
        lv_obj_t *progress = product_label(screen, "", 166, 286, 456, 52, 0x61685C, NULL);
        lv_label_set_text_fmt(progress, "已读 %u 页 / 共 %u 页",
                             (unsigned)reader_unique_pages(&session), (unsigned)selected->page_count);
        button("回书架", 128, 410, 170, BACK, true, false);
        button("再读一遍", 444, 410, 228, READ_AGAIN, true, true);
        break;
    }
    case SETTINGS:
        status_bar("设备状态");
        card(24, 74, 376, 316, PAPER);
        card(416, 74, 360, 316, PAPER);
        title("网络", 48, 104, 320);
        product_network_label = product_label(screen, "", 48, 179, 326, 40, FOREST, NULL);
        product_label(screen, "如需联网，请家长协助通过串口配置。",
                      48, 245, 320, 96, 0x61685C, NULL);
        title("回放音量", 440, 104, 310);
        product_quieter = button("-", 440, 177, 60, QUIETER, true, false);
        product_volume_label = product_label(screen, "", 508, 193, 116, 38, FOREST, NULL);
        lv_obj_set_style_text_align(product_volume_label, LV_TEXT_ALIGN_CENTER, 0);
        product_louder = button("+", 634, 177, 60, LOUDER, true, false);
        button("家长绑定说明", 440, 306, 312, OPEN_BINDING, true, false);
        button("返回", 24, 410, 150, BACK, true, false);
        break;
    case BINDING:
        status_bar("家长绑定");
        card(128, 91, 544, 299, PAPER);
        title("设备绑定尚未开放", 166, 146, 470);
        product_label(screen, "需要帮助时请找家长，设备可以继续离线阅读。",
                      166, 223, 444, 104, 0x61685C, NULL);
        button("返回", 128, 410, 150, BACK, true, false);
        break;
#ifdef ZHIYA_H11_ONLINE
    case ONLINE:
        product_online();
        break;
#endif
    }
    product_poll();
}

static void product_open_voice(void)
{
    voice_layer = panel(0, 58, 800, 422, CREAM);
    if (!voice_layer) {
        return;
    }
    lv_obj_add_flag(voice_layer, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_style_radius(voice_layer, 0, 0);
    lv_obj_set_style_bg_opa(voice_layer, LV_OPA_90, 0);
    /* Use the existing screen-coordinate layout for the modal card and its controls. */
    lv_obj_t *parent = screen;
    screen = voice_layer;
    card(110, 30, 580, 354, PAPER);
    title("读一读，听一听", 140, 58, 520);
    voice_status = product_label(voice_layer, "", 140, 123, 520, 43, FOREST, NULL);
    product_label(voice_layer, "语音识别和 AI 问答未接入", 140, 183, 520, 35, 0x61685C, NULL);
#ifdef ZHIYA_PRODUCT_HOST
    product_label(voice_layer, "主机预览 · 录音和回放为模拟", 140, 224, 520, 36, 0x61685C, NULL);
#endif
    voice_record = button("开始录音", 140, 282, 166, RECORD_TOGGLE, true, true);
    voice_record_label = lv_obj_get_child(voice_record, 0);
    voice_replay = button("播放录音", 322, 282, 166, REPLAY, false, false);
    button("取消", 504, 282, 152, CLOSE_VOICE, true, false);
    screen = parent;
    voice_submit_failed = false;
    status_dirty = true;
    product_poll();
}

static void product_close_voice(void)
{
    product_invalidate_voice();
    lv_obj_delete(voice_layer);
    voice_layer = voice_status = voice_record = voice_replay = voice_record_label = NULL;
    voice_submit_failed = false;
}
