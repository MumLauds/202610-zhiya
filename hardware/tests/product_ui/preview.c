#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#include <windowsx.h>

#include "board_audio.h"
#include "reader_ui.c"

enum { WIDTH = 800, HEIGHT = 480, MAX_IMAGES = 23 };
static lv_display_t *display;
static lv_indev_t *input;
static lv_indev_data_t pointer;
static uint16_t draw_buffer[WIDTH * 32], mascot_data[PRODUCT_MASCOT_W * PRODUCT_MASCOT_H];
static uint32_t frame[WIDTH * HEIGHT];
static struct {
    uint32_t offset;
    uint16_t *pixels;
} host_images[MAX_IMAGES];
static unsigned host_image_count;
const uint8_t *const product_mascot_pixels = (const uint8_t *)mascot_data;

static product_device_status_t host_status = {.volume = BOARD_AUDIO_DEFAULT_VOLUME};
static uint32_t current_context, device_tick;
static bool fail_media, fail_audio, media_ready;
static reader_media_request_t queued_media;

product_device_status_t product_device_status(void)
{
    return host_status;
}

void product_device_context(uint32_t context)
{
    current_context = context;
}

bool product_device_send(product_command_t command, uint32_t context, unsigned value)
{
    if (context != current_context) {
        return false;
    }
    if (command == PRODUCT_VOLUME) {
        host_status.volume = value;
    } else {
        host_status.voice_context = context;
        device_tick = lv_tick_get();
        switch (command) {
        case PRODUCT_RECORD:
            host_status.voice = PRODUCT_VOICE_STARTING;
            break;
        case PRODUCT_STOP:
            host_status.voice = PRODUCT_VOICE_STOPPING;
            break;
        case PRODUCT_REPLAY:
            host_status.voice = PRODUCT_VOICE_PLAYING;
            break;
        default:
            return false;
        }
    }
    return true;
}

static void device_service(void)
{
    if (host_status.voice_context != current_context) {
        host_status.voice = PRODUCT_VOICE_IDLE;
        host_status.voice_context = current_context;
        return;
    }
    const uint32_t elapsed = lv_tick_elaps(device_tick);
    if (host_status.voice == PRODUCT_VOICE_STARTING && elapsed >= 150) {
        host_status.voice = fail_audio ? PRODUCT_VOICE_ERROR : PRODUCT_VOICE_RECORDING;
        fail_audio = false;
        device_tick = lv_tick_get();
    } else if ((host_status.voice == PRODUCT_VOICE_RECORDING && elapsed >= 15000) ||
               (host_status.voice == PRODUCT_VOICE_STOPPING && elapsed >= 150) ||
               (host_status.voice == PRODUCT_VOICE_PLAYING && elapsed >= 2500)) {
        host_status.voice = PRODUCT_VOICE_READY;
    }
}

void board_4_3c_log_memory(void) {}

bool reader_media_request(const reader_media_request_t *media)
{
    queued_media = *media;
    media_ready = true;
    return true;
}

bool reader_media_receive(reader_media_result_t *result)
{
    if (!media_ready) {
        return false;
    }
    media_ready = false;
    *result = (reader_media_result_t){.generation = queued_media.generation};
    if (fail_media) {
        return true;
    }
    for (unsigned slot = 0; slot < READER_MEDIA_SLOTS; ++slot) {
        const reader_asset_t asset = queued_media.assets[slot];
        for (unsigned i = 0; asset.size && i < host_image_count; ++i) {
            if (host_images[i].offset == asset.offset) {
                const size_t bytes = (size_t)asset.width * asset.height * sizeof(uint16_t);
                result->pixels[slot] = malloc(bytes);
                if (result->pixels[slot]) {
                    memcpy(result->pixels[slot], host_images[i].pixels, bytes);
                }
                break;
            }
        }
    }
    return true;
}

static void load_pixels(const char *assets, const char *file, uint16_t *output, size_t count)
{
    char path[MAX_PATH];
    const int length = snprintf(path, sizeof(path), "%s/%s", assets, file);
    assert(length > 0 && length < (int)sizeof(path));
    FILE *stream = fopen(path, "rb");
    if (!stream || fread(output, sizeof(*output), count, stream) != count || fgetc(stream) != EOF) {
        fprintf(stderr, "Cannot read host artwork: %s\n", path);
        exit(1);
    }
    fclose(stream);
}

static void load_image(const char *assets, reader_asset_t asset)
{
    if (!asset.size) {
        return;
    }
    assert(host_image_count < MAX_IMAGES);
    char name[40];
    snprintf(name, sizeof(name), "cover-%" PRIu32 ".565", asset.offset);
    const size_t count = (size_t)asset.width * asset.height;
    uint16_t *pixels = malloc(count * sizeof(*pixels));
    assert(pixels);
    load_pixels(assets, name, pixels, count);
    host_images[host_image_count].offset = asset.offset;
    host_images[host_image_count++].pixels = pixels;
}

static void load_artwork(const char *assets)
{
    load_pixels(assets, "mascot.565", mascot_data, PRODUCT_MASCOT_W * PRODUCT_MASCOT_H);
    for (size_t i = 0; i < reader_demo.count; ++i) {
        const reader_book_t *book = &reader_demo.books[i];
        load_image(assets, book->thumb);
        load_image(assets, book->cover);
        for (size_t p = 0; p < book->page_count; ++p) {
            load_image(assets, book->pages[p].image);
        }
    }
}

static void flush(lv_display_t *target, const lv_area_t *area, uint8_t *bytes)
{
    const uint16_t *pixels = (const uint16_t *)bytes;
    for (int y = area->y1; y <= area->y2; ++y) {
        for (int x = area->x1; x <= area->x2; ++x) {
            const uint16_t pixel = *pixels++;
            const uint32_t r = (pixel >> 11) & 31;
            const uint32_t g = (pixel >> 5) & 63;
            const uint32_t b = pixel & 31;
            frame[y * WIDTH + x] = ((r << 3 | r >> 2) << 16) |
                                  ((g << 2 | g >> 4) << 8) | (b << 3 | b >> 2);
        }
    }
    lv_display_flush_ready(target);
}

static void read_pointer(lv_indev_t *indev, lv_indev_data_t *data)
{
    (void)indev;
    *data = pointer;
}

static void initialize_lvgl(void)
{
    lv_init();
    display = lv_display_create(WIDTH, HEIGHT);
    assert(display);
    lv_display_set_color_format(display, LV_COLOR_FORMAT_RGB565);
    lv_display_set_buffers(display, draw_buffer, NULL, sizeof(draw_buffer), LV_DISPLAY_RENDER_MODE_PARTIAL);
    lv_display_set_flush_cb(display, flush);
    input = lv_indev_create();
    assert(input);
    lv_indev_set_display(input, display);
    lv_indev_set_type(input, LV_INDEV_TYPE_POINTER);
    lv_indev_set_read_cb(input, read_pointer);
    lv_indev_set_mode(input, LV_INDEV_MODE_EVENT);
    assert(reader_ui_create(display) == ESP_OK);
}

static void sample(lv_indev_state_t state, int x, int y, uint32_t delay)
{
    lv_tick_inc(delay);
    lv_obj_update_layout(screen);
    pointer = (lv_indev_data_t){.point = {x, y}, .state = state};
    lv_indev_read(input);
}

static void drag(int x, int y, int dx, int dy, uint32_t duration)
{
    sample(LV_INDEV_STATE_PRESSED, x, y, 0);
    sample(LV_INDEV_STATE_PRESSED, x + dx, y + dy, duration / 2);
    sample(LV_INDEV_STATE_RELEASED, x + dx, y + dy, duration - duration / 2);
    device_service();
    tick(NULL);
}

static void tap(int x, int y)
{
    drag(x, y, 0, 0, 40);
}

static void advance(uint32_t ms)
{
    lv_tick_inc(ms);
    device_service();
    tick(NULL);
}

static void capture(const char *directory, const char *name)
{
    if (!directory) {
        return;
    }
    lv_refr_now(display);
    char path[MAX_PATH];
    const int length = snprintf(path, sizeof(path), "%s/%s.ppm", directory, name);
    assert(length > 0 && length < (int)sizeof(path));
    FILE *stream = fopen(path, "wb");
    assert(stream);
    fprintf(stream, "P6\n%d %d\n255\n", WIDTH, HEIGHT);
    for (int i = 0; i < WIDTH * HEIGHT; ++i) {
        const uint32_t pixel = frame[i];
        fputc((pixel >> 16) & 255, stream);
        fputc((pixel >> 8) & 255, stream);
        fputc(pixel & 255, stream);
    }
    assert(fclose(stream) == 0);
}

static void expect_text(lv_obj_t *object, const char *text)
{
    assert(object && strcmp(lv_label_get_text(object), text) == 0);
}

static void test_preview(const char *directory)
{
    assert(scene == WELCOME);
    expect_text(product_network_label, "离线，可本地阅读");
    capture(directory, "01-start");
    tap(101, 440);
    assert(scene == SETTINGS);
    host_status.network = PRODUCT_NET_CONNECTING;
    advance(25);
    expect_text(product_network_label, "网络连接中");
    host_status.network = PRODUCT_NET_ONLINE;
    advance(25);
    expect_text(product_network_label, "已连接 Wi-Fi");
    host_status.network = PRODUCT_NET_OFFLINE;
    advance(25);
    tap(660, 209);
    expect_text(product_volume_label, "25 / 40");
    tap(660, 209);
    tap(660, 209);
    tap(660, 209);
    assert(lv_obj_has_state(product_louder, LV_STATE_DISABLED));
    tap(470, 209);
    tap(470, 209);
    tap(470, 209);
    tap(470, 209);
    expect_text(product_volume_label, "20 / 40");
    capture(directory, "09-settings");
    tap(610, 336);
    assert(scene == BINDING);
    capture(directory, "10-binding");
    tap(200, 440);
    assert(scene == SETTINGS);
    tap(100, 440);
    assert(scene == WELCOME);

    tap(650, 440);
    assert(scene == HOME && pictures[0].pixels);
    capture(directory, "02-home");
    tap(110, 440);
    assert(scene == SHELF && pictures[0].pixels);
    capture(directory, "03-shelf");
    if (reader_demo.count > 2) {
        drag(210, 180, -84, 0, 100);
        assert(shelf_page == 1 && pictures[0].pixels);
        tap(218, 180);
        assert(scene == DETAIL && selected == &reader_demo.books[2]);
        tap(100, 440);
        assert(scene == SHELF && shelf_page == 1);
        advance(250);
        tap(435, 440);
        assert(shelf_page == 0);
        puts("PASS three-book mode preserves cover hit targets, paging and return group");
    }
    tap(212, 180);
    assert(scene == DETAIL && selected == reader_demo.books);
    capture(directory, "04-detail");
    tap(630, 440);
    assert(scene == READING && reader_current(&session)->number == 1 && pictures[0].pixels);
    tap(195, 440);
    assert(reader_current(&session)->number == 1);
    capture(directory, "05-reader");
    advance(250);
    tap(305, 440);
    assert(reader_current(&session)->number == 2);
    drag(260, 190, -85, 0, 100);
    tap(305, 440);
    assert(reader_current(&session)->number == 2);
    fail_media = true;
    advance(250);
    drag(260, 190, -85, 0, 100);
    assert(reader_current(&session)->number == 3);
    expect_text(pictures[0].caption, "图片暂不可用");
    assert(body.label && *lv_label_get_text(body.label));
    capture(directory, "06-missing-artwork");
    fail_media = false;

    tap(570, 440);
    assert(voice_layer && host_status.voice == PRODUCT_VOICE_IDLE);
    fail_audio = true;
    tap(213, 369);
    advance(150);
    expect_text(voice_status, "录音或回放失败，请重试");
    tap(213, 369);
    advance(150);
    expect_text(voice_status, "录音中");
    assert(!lv_obj_has_state(voice_record, LV_STATE_DISABLED));
    const uint32_t current_page = reader_current(&session)->number;
    drag(185, 190, -90, 0, 100);
    assert(reader_current(&session)->number == current_page);
    capture(directory, "07-voice-recording");
    tap(213, 369);
    advance(150);
    expect_text(voice_status, "录音已结束，可以回放");
    tap(407, 369);
    expect_text(voice_status, "正在播放录音");
    const uint32_t old_context = product_context;
    tap(580, 369);
    assert(!voice_layer && product_context != old_context);
    product_poll();
    tap(570, 440);
    host_status.voice = PRODUCT_VOICE_READY;
    host_status.voice_context = old_context;
    product_poll();
    expect_text(voice_status, "点开始录音后才会录制");
    assert(lv_obj_has_state(voice_replay, LV_STATE_DISABLED));
    tap(580, 369);
    advance(25);
    assert(host_status.voice == PRODUCT_VOICE_IDLE);
    const uint32_t page_context = product_context;
    advance(250);
    tap(305, 440);
    assert(reader_current(&session)->number == 4 && product_context != page_context);
    puts("PASS delayed audio, explicit recording, failure/retry, playback, cancellation and generation isolation");

    tap(81, 440);
    assert(scene == SHELF);
    tap(95, 440);
    assert(scene == HOME && reader_current(&session)->number == 4);
    tap(640, 440);
    assert(scene == READING && reader_current(&session)->number == 4);
    tap(704, 440);
    assert(scene == CONFIRM);
    tap(278, 325);
    assert(scene == READING);
    while (reader_current(&session)->next) {
        advance(250);
        tap(305, 440);
    }
    const uint32_t last_page = reader_current(&session)->number;
    advance(250);
    tap(305, 440);
    assert(reader_current(&session)->number == last_page);
    tap(704, 440);
    assert(scene == SUMMARY && reader_unique_pages(&session) == last_page);
    capture(directory, "08-finish");
    const uint64_t finished_id = session.local_id;
    tap(552, 440);
    assert(scene == READING && session.local_id != finished_id && reader_current(&session)->number == 1);

    char long_body[421];
    long_body[0] = 0;
    for (int i = 0; i < 14; ++i) {
        strcat(long_body, "一一一一一一一一一一");
    }
    lv_obj_clean(screen);
    body.label = body.prev = body.next = NULL;
    body.count = body.section = 0;
    reading_body(long_body);
    assert(body.count == 3);
    const lv_obj_t *body_object = body.label;
    tap(704, 347);
    assert(body.label == body_object && body.section == 1);
    tap(704, 347);
    assert(body.section == 2 && lv_obj_has_state(body.next, LV_STATE_DISABLED));
    tap(704, 347);
    assert(body.section == 2);
    tap(575, 347);
    assert(body.section == 1);
    puts("PASS offline start, settings, book navigation, mixed-input cooldown, missing art, resume, last page, reread and long text");
}

static LRESULT CALLBACK window_event(HWND window, UINT message, WPARAM wparam, LPARAM lparam)
{
    switch (message) {
    case WM_TIMER:
        lv_tick_inc(16);
        device_service();
        lv_timer_handler();
        InvalidateRect(window, NULL, FALSE);
        return 0;
    case WM_PAINT: {
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(window, &paint);
        const BITMAPINFO bitmap = {.bmiHeader = {
            .biSize = sizeof(BITMAPINFOHEADER), .biWidth = WIDTH, .biHeight = -HEIGHT,
            .biPlanes = 1, .biBitCount = 32, .biCompression = BI_RGB,
        }};
        SetDIBitsToDevice(dc, 0, 0, WIDTH, HEIGHT, 0, 0, 0, HEIGHT, frame, &bitmap, DIB_RGB_COLORS);
        EndPaint(window, &paint);
        return 0;
    }
    case WM_LBUTTONDOWN:
        SetCapture(window);
        sample(LV_INDEV_STATE_PRESSED, GET_X_LPARAM(lparam), GET_Y_LPARAM(lparam), 0);
        return 0;
    case WM_MOUSEMOVE:
        if (wparam & MK_LBUTTON) {
            sample(LV_INDEV_STATE_PRESSED, GET_X_LPARAM(lparam), GET_Y_LPARAM(lparam), 0);
        }
        return 0;
    case WM_LBUTTONUP:
        sample(LV_INDEV_STATE_RELEASED, GET_X_LPARAM(lparam), GET_Y_LPARAM(lparam), 0);
        ReleaseCapture();
        return 0;
    case WM_CAPTURECHANGED:
        if (pointer.state == LV_INDEV_STATE_PRESSED) {
            pointer.state = LV_INDEV_STATE_RELEASED;
            lv_indev_reset(input, NULL);
        }
        return 0;
    case WM_KEYDOWN:
        if (wparam == VK_F2) {
            host_status.network = (host_status.network + 1) % 3;
        } else if (wparam == VK_F3) {
            fail_media = !fail_media;
        } else if (wparam == VK_F4) {
            fail_audio = true;
        }
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(window, message, wparam, lparam);
}

static int run_window(void)
{
    HINSTANCE instance = GetModuleHandleW(NULL);
    typedef BOOL (WINAPI *set_dpi_aware_fn)(void);
    set_dpi_aware_fn set_dpi_aware = (set_dpi_aware_fn)GetProcAddress(
        GetModuleHandleW(L"user32.dll"), "SetProcessDPIAware");
    if (set_dpi_aware) {
        set_dpi_aware();
    }
    WNDCLASSW config = {
        .lpfnWndProc = window_event, .hInstance = instance, .lpszClassName = L"ZhiyaLVGLPreview",
        .hCursor = LoadCursorW(NULL, MAKEINTRESOURCEW(32512)),
    };
    if (!RegisterClassW(&config)) {
        return 1;
    }
    RECT rect = {.right = WIDTH, .bottom = HEIGHT};
    const DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    AdjustWindowRect(&rect, style, FALSE);
    HWND window = CreateWindowExW(0, config.lpszClassName, L"知芽 · LVGL 主机预览",
                                  style, CW_USEDEFAULT, CW_USEDEFAULT, rect.right - rect.left,
                                  rect.bottom - rect.top, NULL, NULL, instance, NULL);
    if (!window || !SetTimer(window, 1, 16, NULL)) {
        return 1;
    }
    ShowWindow(window, SW_SHOW);
    MSG message;
    int result;
    while ((result = GetMessageW(&message, NULL, 0, 0)) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return result < 0;
}

int main(int argc, char **argv)
{
    if (argc != 2 && argc != 4) {
        fprintf(stderr, "Usage: %s ASSET_DIR [--capture CAPTURE_DIR]\n", argv[0]);
        return 2;
    }
    load_artwork(argv[1]);
    initialize_lvgl();
    if (argc == 4 && strcmp(argv[2], "--capture") == 0) {
        test_preview(argv[3]);
        return 0;
    }
    return run_window();
}
