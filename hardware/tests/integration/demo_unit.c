#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <string.h>

#include "board_audio.h"
#include "demo_audio.h"
#include "demo_mock.h"
#include "demo_stubs.h"

static struct {
    unsigned size, count;
    unsigned char items[2][16];
} queue;
static bool fail_alloc, fail_task;
static unsigned deletes, full, phase;
static unsigned init_calls, recordings, cancels, replays, releases, amp_off;
static board_audio_status_t audio;
static void (*run_owner)(void *);
static jmp_buf end;

QueueHandle_t xQueueCreate(unsigned depth, unsigned item_size)
{
    assert(depth == 2 && item_size <= sizeof(queue.items[0]));
    if (fail_alloc) {
        return NULL;
    }
    queue.size = item_size;
    queue.count = 0;
    return &queue;
}

void vQueueDelete(QueueHandle_t handle)
{
    assert(handle == &queue);
    ++deletes;
}

int xQueueSend(QueueHandle_t handle, const void *item, TickType_t wait)
{
    assert(handle == &queue && wait == 0);
    if (queue.count == 2) {
        ++full;
        return 0;
    }
    memcpy(queue.items[queue.count++], item, queue.size);
    return pdPASS;
}

int xTaskCreate(void (*task)(void *), const char *name, unsigned stack, void *arg,
                unsigned priority, void *handle)
{
    assert(strcmp(name, "demo_audio") == 0 && stack == 4096 && arg == &queue);
    assert(priority == 4 && !handle && !run_owner);
    if (fail_task) {
        return 0;
    }
    run_owner = task;
    return pdPASS;
}

int xQueueReceive(QueueHandle_t handle, void *item, TickType_t wait)
{
    assert(handle == &queue);
    assert(wait == (audio.state != BOARD_AUDIO_OFFLINE ? 21 : portMAX_DELAY));
    if (!queue.count) {
        switch (phase++) {
        case 0:
            assert(init_calls == 0 && recordings == 0);
            demo_audio_command("init");
            break;
        case 1:
            assert(init_calls == 1);
            demo_audio_command("record");
            break;
        case 2:
            assert(audio.state == BOARD_AUDIO_RECORDING && recordings == 1);
            demo_audio_page_changed(3);
            return 0;
        case 3:
            assert(audio.state == BOARD_AUDIO_OFFLINE && cancels == 1 && releases == 1 && amp_off == 1);
            demo_audio_command("init");
            demo_audio_command("record");
            break;
        case 4:
            assert(audio.state == BOARD_AUDIO_RECORDING && recordings == 2);
            demo_audio_command("stop");
            demo_audio_command("replay");
            break;
        case 5:
            assert(audio.state == BOARD_AUDIO_PLAYING && replays == 1);
            demo_audio_page_changed(4);
            demo_audio_command("init");
            break;
        case 6:
            assert(audio.state == BOARD_AUDIO_OFFLINE && init_calls == 2 && cancels == 2 && releases == 2);
            demo_audio_command("release");
            demo_audio_command("release");
            break;
        default:
            assert(releases == 2);
            longjmp(end, 1);
        }
    }
    memcpy(item, queue.items[0], queue.size);
    if (--queue.count) {
        memcpy(queue.items[0], queue.items[1], queue.size);
    }
    return pdPASS;
}

esp_err_t board_audio_init(void)
{
    assert(audio.state == BOARD_AUDIO_OFFLINE);
    audio.state = BOARD_AUDIO_IDLE;
    ++init_calls;
    return ESP_OK;
}
esp_err_t board_audio_release(void)
{
    assert(audio.state == BOARD_AUDIO_IDLE);
    audio.state = BOARD_AUDIO_OFFLINE;
    if (++releases == 2) {
        demo_audio_page_changed(5);  /* Another turn while the first one was releasing. */
    }
    return releases == 1 ? ESP_ERR_INVALID_STATE : ESP_OK;
}
board_audio_status_t board_audio_status(void) { return audio; }
esp_err_t board_audio_record(void)
{
    assert(audio.state == BOARD_AUDIO_IDLE);
    ++recordings;
    audio.state = BOARD_AUDIO_RECORDING;
    return ESP_OK;
}
esp_err_t board_audio_stop(void)
{
    assert(audio.state == BOARD_AUDIO_RECORDING);
    audio.state = BOARD_AUDIO_RECORDED;
    return ESP_OK;
}
esp_err_t board_audio_cancel(void)
{
    assert(audio.state == BOARD_AUDIO_RECORDING || audio.state == BOARD_AUDIO_PLAYING);
    audio.state = BOARD_AUDIO_IDLE;
    ++cancels;
    return ESP_OK;
}
esp_err_t board_audio_replay(void)
{
    assert(audio.state == BOARD_AUDIO_RECORDED);
    audio.state = BOARD_AUDIO_PLAYING;
    ++replays;
    return ESP_OK;
}
esp_err_t board_audio_retry(void) { assert(0); return ESP_ERR_INVALID_STATE; }
esp_err_t board_audio_clear(void) { assert(0); return ESP_ERR_INVALID_STATE; }
esp_err_t board_audio_test_tone(void) { assert(0); return ESP_ERR_INVALID_STATE; }

esp_err_t board_4_3c_set_audio_amp(bool enabled) { assert(!enabled); ++amp_off; return ESP_OK; }
unsigned uxTaskGetStackHighWaterMark(void *task) { assert(!task); return 200; }
void board_4_3c_log_memory(void) {}
const char *esp_err_to_name(esp_err_t error) { return error == ESP_OK ? "ok" : "failed"; }

static void mock_origins(void)
{
    const char *allowed[] = { "https://10.0.0.10", "https://172.16.0.1:8766",
                              "https://172.31.255.254", "https://192.168.1.42:65535" };
    const char *rejected[] = {
        NULL, "", "http://192.168.0.1", "https://example.com", "https://127.0.0.1",
        "https://169.254.1.1", "https://8.8.8.8", "https://172.32.0.1", "https://172.15.0.1",
        "https://192.168.1", "https://192.168.1.256", "https://192.168.001.1",
        "https://192.168.1.1:0", "https://192.168.1.1:65536", "https://192.168.1.1:8080/path",
        "https://192.168.1.1@external.example", "https://192.168.1.1#fragment",
    };
    for (unsigned i = 0; i < sizeof(allowed) / sizeof(allowed[0]); ++i) {
        assert(demo_mock_origin_allowed(allowed[i]));
    }
    for (unsigned i = 0; i < sizeof(rejected) / sizeof(rejected[0]); ++i) {
        assert(!demo_mock_origin_allowed(rejected[i]));
    }
    puts("PASS combined Mock admits only canonical private IPv4 HTTPS origins");
}

int main(void)
{
    mock_origins();
    demo_audio_page_changed(1);
    demo_audio_command("record");
    assert(!run_owner);
    fail_alloc = true;
    demo_audio_command("init");
    assert(!run_owner && !deletes);
    fail_alloc = false;
    fail_task = true;
    demo_audio_command("init");
    assert(!run_owner && deletes == 1);
    fail_task = false;
    demo_audio_command("init");
    demo_audio_command("record");
    demo_audio_command("replay");
    assert(run_owner && full == 1);
    demo_audio_page_changed(2);
    if (!setjmp(end)) {
        run_owner(&queue);
        assert(0);
    }
    puts("PASS lazy owner, queue/alloc failures, stale commands, recording/playback cancellation and release retry");
    return 0;
}
