#include "product_media.h"
#include "demo_media_https.h"
#include "demo_mock.h"
#include "demo_resource_gate.h"
#include "h12_https_assets.h"

#include <inttypes.h>
#include <stdatomic.h>
#include <string.h>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static portMUX_TYPE state_lock = portMUX_INITIALIZER_UNLOCKED;
static _Atomic(media_pre_t *) instance;
static atomic_bool enabled, work_due;
static atomic_flag decoder = ATOMIC_FLAG_INIT;
/* Published once by the serial owner before the instance is made visible. */
static char origin_copy[40];
static demo_media_https_t transport;

bool product_media_decode_try(void)
{
    return !atomic_flag_test_and_set(&decoder);
}

void product_media_decode_release(void)
{
    atomic_flag_clear(&decoder);
}

static uint64_t now_ms(void *context)
{
    (void)context;
    return esp_timer_get_time() / 1000;
}

static void lock(void *context)
{
    (void)context;
    portENTER_CRITICAL(&state_lock);
}

static void unlock(void *context)
{
    (void)context;
    portEXIT_CRITICAL(&state_lock);
}

static void wake(void *context)
{
    (void)context;
    atomic_store(&work_due, true);
}

static void *allocate(void *context, size_t bytes, media_pre_heap_t heap)
{
    (void)context;
    const uint32_t caps = heap == MEDIA_PRE_PSRAM ? MALLOC_CAP_SPIRAM : MALLOC_CAP_INTERNAL;
    return heap_caps_malloc(bytes, caps | MALLOC_CAP_8BIT);
}

static void release(void *context, void *memory)
{
    (void)context;
    heap_caps_free(memory);
}

/* Wrapping the original sink keeps cancellation checks in both layers.
 * The wrapper only lives during this synchronous request. */
static media_pre_error_t enabled_check(void *context, uint32_t *remaining)
{
    const media_pre_sink_t *sink = context;
    if (!atomic_load(&enabled)) {
        return MEDIA_PRE_CANCELED;
    }
    return sink->check(sink->context, remaining);
}

static bool enabled_begin(void *context, unsigned status, const char *mime, size_t length)
{
    const media_pre_sink_t *sink = context;
    return atomic_load(&enabled) && sink->begin(sink->context, status, mime, length);
}

static bool enabled_write(void *context, const void *data, size_t size)
{
    const media_pre_sink_t *sink = context;
    return atomic_load(&enabled) && sink->write(sink->context, data, size);
}

static media_pre_error_t fetch(void *context, const media_pre_asset_t *asset, const media_pre_sink_t *sink)
{
    (void)context;
    const media_pre_sink_t guarded = {(void *)sink, enabled_begin, enabled_write, enabled_check};
    return demo_media_https_fetch(&transport, asset, &guarded);
}

bool product_media_enable(const char *origin, const unsigned char *ca, size_t ca_size)
{
    if (!demo_mock_origin_allowed(origin) || strlen(origin) >= sizeof(origin_copy) ||
        !ca || !ca_size) {
        return false;
    }
    if (atomic_load(&instance)) {
        if (strcmp(origin, origin_copy) || ca != transport.ca || ca_size != transport.ca_size) {
            return false; /* Immutable origin: no in-flight pointer replacement. */
        }
        atomic_store(&enabled, true);
        return true;
    }
    strcpy(origin_copy, origin);
    transport = (demo_media_https_t){
        .origin = origin_copy, .ca = ca, .ca_size = ca_size,
        .allowlist = demo_media_assets,
        .asset_count = sizeof(demo_media_assets) / sizeof(demo_media_assets[0]),
    };
    const media_pre_config_t config = {
        .allowlist = transport.allowlist, .asset_count = transport.asset_count, .slots = 1,
        .now_ms = now_ms, .lock = lock, .unlock = unlock, .wake = wake, .allocate = allocate,
        .release = release, .fetch = fetch, .timeout_ms = DEMO_MEDIA_HTTPS_TIMEOUT_MS,
    };
    media_pre_t *media = media_pre_create(&config);
    if (!media) {
        return false;
    }
    atomic_store(&instance, media);
    atomic_store(&enabled, true);
    return true;
}

void product_media_disable(void)
{
    /* Serial caller holds the LVGL lock, excluding a new show/acquire.
     * Clearing the media generation also invalidates a decode in progress,
     * even if a subsequent enable occurs before that decode finishes. */
    atomic_store(&enabled, false);
    product_media_clear();
}

bool product_media_enabled(void)
{
    return atomic_load(&enabled);
}

void product_media_show(uint64_t version, uint32_t page, uint16_t width, uint16_t height)
{
    media_pre_t *media = atomic_load(&instance);
    if (!media) {
        return;
    }
    const media_pre_key_t *key = NULL;
    if (product_media_enabled()) {
        for (size_t i = 0; i < transport.asset_count; ++i) {
            const media_pre_key_t *candidate = &transport.allowlist[i].key;
            if (candidate->role == MEDIA_PRE_PAGE && candidate->story_version_id == version &&
                candidate->page_number == page) {
                key = candidate;
                break;
            }
        }
    }
    media_pre_show(media, key, width, height);
}

void product_media_clear(void)
{
    media_pre_t *media = atomic_load(&instance);
    if (media) { media_pre_clear(media); }
}

media_pre_status_t product_media_status(void)
{
    media_pre_t *media = atomic_load(&instance);
    return media ? media_pre_status(media) : (media_pre_status_t){MEDIA_PRE_PLACEHOLDER, MEDIA_PRE_OK};
}

bool product_media_acquire(media_pre_image_t *image)
{
    media_pre_t *media = atomic_load(&instance);
    return media && product_media_enabled() && media_pre_acquire(media, image);
}

void product_media_release(media_pre_image_t *image)
{
    media_pre_t *media = atomic_load(&instance);
    if (media) { media_pre_release(media, image); }
}

void product_media_owner_step(void)
{
    media_pre_t *media = atomic_load(&instance);
    if (!media || !atomic_exchange(&work_due, false)) {
        return; /* Idle polls must not contend with audio or H06. */
    }
    if (!product_media_decode_try()) {
        atomic_store(&work_due, true);
        return;
    }
    if (!demo_resource_try(DEMO_RESOURCE_NETWORK)) {
        product_media_decode_release();
        atomic_store(&work_due, true);
        return; /* LVGL's monotonic status poll expires a queued request. */
    }
    /* One step per H08 queue check: no second transport task, no prefetch.
     * Reserve through TLS destruction, decode and retired buffer reclamation. */
    const uint64_t start = now_ms(NULL);
    const bool worked = media_pre_worker_step(media);
    const uint64_t elapsed = now_ms(NULL) - start;
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    product_media_decode_release();
    if (worked) {
        ESP_LOGI("h12_mock", "owner step_ms=%" PRIu64 " stack_free=%u B",
                 elapsed, (unsigned)uxTaskGetStackHighWaterMark(NULL));
        (void)elapsed; /* Host test log macro may discard arguments. */
    }
}
