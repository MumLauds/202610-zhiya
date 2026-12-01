#include "media_pre.h"
#include "h12_fixture.h"

#include <inttypes.h>
#include <stdatomic.h>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_psram.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

extern const uint8_t fixture_begin[] asm("_binary_h12_fixture_bin_start");
extern const uint8_t fixture_end[] asm("_binary_h12_fixture_bin_end");
static const char *const TAG = "h12_media_pre";
static portMUX_TYPE state_lock = portMUX_INITIALIZER_UNLOCKED;
static TaskHandle_t worker, owner;
static atomic_bool delay_once, fixture_waiting;
enum { WAKE_MEDIA = 1, STOP_MEDIA = 2 };

static uint64_t now_ms(void *context)
{
    (void)context;
    return esp_timer_get_time() / 1000;
}

static void take_lock(void *context)
{
    (void)context;
    portENTER_CRITICAL(&state_lock);
}

static void release_lock(void *context)
{
    (void)context;
    portEXIT_CRITICAL(&state_lock);
}

static void wake(void *context)
{
    (void)context;
    if (worker) {
        xTaskNotify(worker, WAKE_MEDIA, eSetBits);
    }
}

static void *allocate(void *context, size_t size, media_pre_heap_t heap)
{
    (void)context;
    const uint32_t caps = heap == MEDIA_PRE_PSRAM ? MALLOC_CAP_SPIRAM : MALLOC_CAP_INTERNAL;
    return heap_caps_malloc(size, caps | MALLOC_CAP_8BIT);
}

static void release(void *context, void *ptr)
{
    (void)context;
    heap_caps_free(ptr);
}

static media_pre_error_t fetch(void *context, const media_pre_asset_t *asset, const media_pre_sink_t *sink)
{
    (void)context;
    const size_t index = asset - fixture_assets;
    if (index >= sizeof(fixture_slices) / sizeof(fixture_slices[0])) {
        return MEDIA_PRE_NOT_ALLOWED;
    }
    const size_t offset = fixture_slices[index].offset;
    const size_t length = fixture_slices[index].length;
    const size_t total = (uintptr_t)fixture_end - (uintptr_t)fixture_begin;
    if (offset > total || length > total - offset ||
        !sink->begin(sink->context, 200, "image/jpeg", length)) {
        return MEDIA_PRE_IO;
    }
    for (size_t sent = 0; sent < length;) {
        size_t chunk = length - sent > 1024 ? 1024 : length - sent;
        if (!sink->write(sink->context, fixture_begin + offset + sent, chunk)) {
            return MEDIA_PRE_IO;
        }
        sent += chunk;
        if (atomic_exchange(&delay_once, false)) {
            atomic_store(&fixture_waiting, true);
            media_pre_error_t error;
            while ((error = sink->check(sink->context, NULL)) == MEDIA_PRE_OK) {
                vTaskDelay(pdMS_TO_TICKS(20));
            }
            atomic_store(&fixture_waiting, false);
            return error;
        }
    }
    return MEDIA_PRE_OK;
}

static void media_worker(void *context)
{
    media_pre_t *media = context;
    for (;;) {
        uint32_t signals = 0;
        xTaskNotifyWait(0, UINT32_MAX, &signals, portMAX_DELAY);
        while (media_pre_worker_step(media)) {
        }
        if (signals & STOP_MEDIA) {
            ESP_LOGI(TAG, "JPEG worker stack_free=%u B", (unsigned)uxTaskGetStackHighWaterMark(NULL));
            xTaskNotifyGive(owner);
            vTaskDelete(NULL);
            return;
        }
    }
}

static bool show_page(media_pre_t *media, size_t asset_index)
{
    media_pre_status_t status = media_pre_status(media);
    while (status.state == MEDIA_PRE_LOADING) {
        vTaskDelay(pdMS_TO_TICKS(20));
        status = media_pre_status(media);
    }
    media_pre_image_t image = {0};
    if (!media_pre_acquire(media, &image)) {
        ESP_LOGE(TAG, "page=%" PRIu32 " state=%d error=%d", fixture_assets[asset_index].key.page_number,
                 status.state, status.error);
        return false;
    }
    uint32_t checksum = 0;
    for (size_t i = 0; i < (size_t)image.width * image.height; ++i) {
        checksum = checksum * 31 + image.pixels[i];
    }
    ESP_LOGI(TAG, "page=%" PRIu32 " RGB565=%ux%u checksum=%08" PRIx32,
             fixture_assets[asset_index].key.page_number, image.width, image.height, checksum);
    media_pre_release(media, &image);
    return true;
}

void app_main(void)
{
    const media_pre_config_t config = {
        .allowlist = fixture_assets,
        .asset_count = sizeof(fixture_assets) / sizeof(fixture_assets[0]),
        .slots = 2,
        .now_ms = now_ms,
        .lock = take_lock,
        .unlock = release_lock,
        .wake = wake,
        .allocate = allocate,
        .release = release,
        .fetch = fetch,
    };
    owner = xTaskGetCurrentTaskHandle();
    media_pre_t *media = media_pre_create(&config);
    if (!media || xTaskCreate(media_worker, "h12_jpeg", 4096, media, 3, &worker) != pdPASS) {
        if (media) {
            media_pre_destroy(media);
        }
        ESP_LOGE(TAG, "could not start media diagnostic");
        return;
    }

    media_pre_show(media, &fixture_assets[0].key, 400, 300);
    bool first = show_page(media, 0);
    media_pre_show(media, NULL, 0, 0);
    bool missing = media_pre_status(media).state == MEDIA_PRE_PLACEHOLDER;

    atomic_store(&delay_once, true);
    media_pre_show(media, &fixture_assets[0].key, 400, 300);
    const uint64_t start = now_ms(NULL);
    while (!atomic_load(&fixture_waiting) && now_ms(NULL) - start < 500) {
        vTaskDelay(pdMS_TO_TICKS(20));
    }
    bool interrupted = atomic_load(&fixture_waiting);
    media_pre_show(media, &fixture_assets[1].key, 176, 132);
    bool second = show_page(media, 1);
    media_pre_clear(media);
    xTaskNotify(worker, STOP_MEDIA, eSetBits);
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
    const bool released = media_pre_destroy(media);
    const bool psram = esp_psram_is_initialized();
    ESP_LOGI(TAG, "H12-PRE %s first=%d missing=%d cancel_in_flight=%d second=%d released=%d psram=%d largest=%u",
             first && missing && interrupted && second && released && psram ? "PASS" : "FAIL",
             first, missing, interrupted, second, released, psram,
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM));
}
