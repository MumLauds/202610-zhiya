#include <assert.h>
#include <setjmp.h>
#include <sys/time.h>

static unsigned clock_ms;
static int test_time(struct timeval *utc, void *zone)
{
    (void)zone;
    utc->tv_sec = 1893456000 + clock_ms / 1000;
    utc->tv_usec = clock_ms % 1000 * 1000;
    return 0;
}

#define gettimeofday test_time
#include "h11_online.c"
#undef gettimeofday

const unsigned char h11_ca_begin[] = "test";
const unsigned char h11_ca_end[] = "";

#define TOKEN "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
#define EXPIRY "2030-01-01T00:00:10Z"

static jmp_buf done;
static unsigned stage, claims, reads, media_clears, initial_visit;
static unsigned steps;
static uint64_t generation;
static unsigned read_status = 200;
static unsigned fake_media;

bool device_wifi_online(void) { return true; }
bool device_wifi_clock_ready(void) { return true; }
int64_t esp_timer_get_time(void) { return (int64_t)clock_ms * 1000; }
void esp_fill_random(void *out, size_t n) { memset(out, 1, n); }
void *heap_caps_malloc(size_t n, unsigned caps) { (void)caps; return malloc(n); }

static bool digest(void *ctx, const void *data, size_t n, uint8_t out[32])
{
    (void)ctx;
    (void)data;
    (void)n;
    memset(out, 0, 32);
    return true;
}

static bool entropy(void *ctx, uint8_t out[32])
{
    (void)ctx;
    esp_fill_random(out, 32);
    return true;
}

h11_crypto_t h11_esp_crypto(h11_esp_entropy_t *source)
{
    assert(source->entropy_ready(NULL));
    return (h11_crypto_t){entropy, digest, NULL};
}

bool demo_mock_origin_allowed(const char *url) { return url == origin; }
bool demo_resource_try(demo_resource_t owner) { return owner == DEMO_RESOURCE_NETWORK; }
void demo_resource_release(demo_resource_t owner) { assert(owner == DEMO_RESOURCE_NETWORK); }

media_pre_t *media_pre_create(const media_pre_config_t *config)
{
    assert(config->slots == 1 && config->private_images);
    return (media_pre_t *)&fake_media;
}

bool media_pre_destroy(media_pre_t *value) { assert(value == media); return true; }
void media_pre_clear(media_pre_t *value) { assert(value == media); ++media_clears; }
bool media_pre_worker_step(media_pre_t *value)
{
    assert(value == media && image_canceled(NULL));
    return false;
}

media_pre_status_t media_pre_status(media_pre_t *value)
{
    assert(value == media);
    return (media_pre_status_t){MEDIA_PRE_PLACEHOLDER, MEDIA_PRE_OK};
}

bool media_pre_acquire(media_pre_t *value, media_pre_image_t *image)
{
    assert(value == media && image);
    return false;
}

void media_pre_release(media_pre_t *value, media_pre_image_t *image) { assert(value == media && image); }
media_pre_status_t media_pre_show_until(media_pre_t *value, const media_pre_key_t *key,
                                       uint16_t w, uint16_t h, uint64_t deadline)
{
    assert(value == media && key && w && h && deadline > clock_ms);
    return (media_pre_status_t){MEDIA_PRE_LOADING, MEDIA_PRE_OK};
}

media_pre_error_t h11_media_fetch(const h11_media_request_t *request,
                                 const media_pre_sink_t *sink, bool *unauthorized)
{
    (void)request;
    (void)sink;
    (void)unauthorized;
    assert(!"The transport is stubbed by media_pre_worker_step");
    return MEDIA_PRE_NOT_ALLOWED;
}

device_result_t device_request(const device_request_t *request, char *buffer, size_t cap,
                               device_cancel_cb is_canceled, void *ctx)
{
    assert(!is_canceled(ctx));
    unsigned status;
    int len;
    if (request->method == DEVICE_POST) {
        ++claims;
        assert(!request->bearer && strstr(request->url, "/claim"));
        status = 201;
        len = snprintf(buffer, cap, "{\"data\":{\"deviceId\":\"%s\",\"accessToken\":\"" TOKEN
                       "\",\"expiresAt\":\"" EXPIRY "\"},\"requestId\":\"claim\"}", session.device_id);
    } else {
        ++reads;
        assert(!strcmp(request->bearer, TOKEN) && strstr(request->url, "/assignment"));
        status = read_status;
        len = status == 401 ?
            snprintf(buffer, cap, "{\"error\":{\"code\":\"AUTH_REQUIRED\",\"message\":\"mock\","
                     "\"retryable\":false},\"requestId\":\"read\"}") :
            snprintf(buffer, cap, "{\"data\":{\"deviceId\":\"%s\",\"readingSessionId\":10,"
                     "\"storybookId\":20,\"storyVersionId\":30,\"versionNumber\":1,"
                     "\"mode\":\"PARENT_CHILD\",\"status\":\"IN_PROGRESS\",\"expiresAt\":\"" EXPIRY "\","
                     "\"currentPage\":1,\"revision\":1,\"page\":{\"text\":\"private\",\"imageRef\":\"visit-key\","
                     "\"defaultNextPageNumber\":2},\"capabilities\":{\"ask\":\"UNAVAILABLE\","
                     "\"asr\":\"UNAVAILABLE\",\"tts\":\"UNAVAILABLE\"},\"capabilityRevision\":0,"
                     "\"lastDeviceEvent\":null},\"requestId\":\"read\"}", session.device_id);
    }
    assert(len > 0 && (size_t)len < cap);
    return (device_result_t){.http_status = status, .contract_complete = true, .body_size = (size_t)len};
}

int xTaskCreate(void (*task)(void *), const char *name, unsigned stack, void *arg, int priority, void *out)
{
    assert(task == coordinator && name && stack && !arg && priority && !out);
    return pdPASS;
}

void vTaskDelay(unsigned ticks)
{
    assert(ticks && ++steps < 100);
    ++clock_ms;
    h11_online_view_t view;
    h11_online_view(&view);
    switch (stage) {
    case 0:
        assert(view.state == H11_WAIT_PARENT && h11_online_claim("00001234"));
        ++stage;
        break;
    case 1:
        if (view.visible) {
            assert(reads == 1 && claims == 1 && view.image_visit && !strcmp(view.text, "private"));
            assert(view.assignment_ticket == h11_online_timing().assignment_ticket);
            initial_visit = view.image_visit;
            generation = view.generation;
            assert(h11_online_page_current(generation, 1, 20, 30, 1));
            assert(!h11_online_page_current(generation, 2, 20, 30, 1));
            assert(!h11_online_page_current(generation, 1, 20, 30, 2));
            assert(!h11_online_page_current(generation, 1, 20, 31, 1));
            h11_online_image_request(initial_visit);
            ++stage;
        }
        break;
    case 2:
        if (atomic_load(&phase) == OWNER_READY && operation.image_visit) {
            assert(!image_canceled(NULL));
            h11_online_leave();
            assert(image_canceled(NULL) && !image_current(initial_visit));
            assert(!h11_online_page_current(generation, 1, 20, 30, 1));
            h11_online_view(&view);
            assert(!view.visible && !view.text[0] && !view.image_visit);
            ++stage;
        }
        break;
    case 3:
        assert(reads == 1 && media_clears == 1 && !image_visit);
        assert(!strcmp(session.bearer, TOKEN));
        h11_online_enter();
        h11_online_view(&view);
        assert(!view.visible);
        ++stage;
        break;
    case 4:
        if (view.visible) {
            assert(reads == 2 && claims == 1 && view.generation == generation);
            assert(view.image_visit && view.image_visit != initial_visit && !image_current(initial_visit));
            /* Leave and reenter before the coordinator can observe the home screen. */
            h11_online_leave();
            h11_online_enter();
            h11_online_view(&view);
            assert(!view.visible);
            read_status = 401;
            ++stage;
        }
        break;
    case 5:
        assert(!view.visible);
        if (view.state == H11_REVOKED) {
            assert(reads == 3 && claims == 1 && media_clears == 2 && !session.bearer[0]);
            assert(!h11_online_page_current(generation, 1, 20, 30, 1));
            h11_online_leave();
            h11_online_enter();
            ++stage;
        }
        break;
    case 6:
        assert(view.state == H11_REVOKED && !view.public_pair[0]);
        assert(!view.visible && reads == 3 && !h11_online_claim("00001234"));
        h11_online_retry();
        ++stage;
        break;
    case 7:
        assert(view.state == H11_WAIT_PARENT && view.generation != generation);
        assert(h11_online_claim("00001234"));
        read_status = 200;
        ++stage;
        break;
    case 8:
        if (view.visible) {
            assert(reads == 4 && claims == 2);
            h11_online_leave();
            ++stage;
        }
        break;
    case 9:
        assert(session.bearer[0] && !view.visible);
        clock_ms = 10000;
        ++stage;
        break;
    case 10:
        assert(session.state == H11_EXPIRED && !session.bearer[0] && !view.visible);
        h11_online_enter();
        ++stage;
        break;
    case 11:
        assert(view.state == H11_EXPIRED && !view.public_pair[0]);
        assert(!view.visible && reads == 4 && claims == 2);
        longjmp(done, 1);
    default:
        assert(0);
    }
    h11_online_owner_step();
}

int main(void)
{
    assert(h11_online_start());
    h11_online_enter();
    if (!setjmp(done)) {
        coordinator(NULL);
    }
    /* A delayed detach from an older view must not be credited to a renewal. */
    timing = (h11_online_timing_t){.started_ms = 200, .until_ms = 8200, .assignment_ticket = 2};
    clock_ms = 300;
    h11_online_note_detached(1);
    assert(h11_online_timing().detached_ms == 0);
    h11_online_note_detached(2);
    assert(h11_online_timing().detached_ms == 300);
    puts("PASS online return, RAM credential reuse, stale media cancellation, revocation and expiry");
}
