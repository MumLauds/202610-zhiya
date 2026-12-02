#include "demo_media_https.h"
#include "device_api.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

static const media_pre_asset_t assets[] = {{{2, 1, 1, MEDIA_PRE_PAGE}, 400, 300}};
static const unsigned char ca[] = "test CA pointer";
static unsigned requests, begins, writes;
static unsigned scenario;
static media_pre_error_t state;
static uint32_t budget;

static media_pre_error_t check(void *ctx, uint32_t *remaining)
{
    (void)ctx;
    if (remaining) { *remaining = budget; }
    return state;
}
static bool begin(void *ctx, unsigned code, const char *mime, size_t len)
{
    (void)ctx;
    assert(code == 200 && !strcmp(mime, "image/jpeg") && len == 3);
    ++begins;
    return true;
}
static bool write_bytes(void *ctx, const void *data, size_t size)
{
    (void)ctx;
    assert(begins == 1 && data && size == 3);
    ++writes;
    return true;
}
device_result_t device_request(const device_request_t *r, char *buffer, size_t capacity,
                               device_cancel_cb cancel, void *context)
{
    ++requests;
    assert(!buffer && !capacity && r->mode == DEVICE_DEMO_HTTPS && r->method == DEVICE_GET);
    assert(r->kind == DEVICE_STREAM_RESPONSE && r->stream_limit == 65536 && r->timeout_ms == (budget < DEMO_MEDIA_HTTPS_TIMEOUT_MS ? budget : DEMO_MEDIA_HTTPS_TIMEOUT_MS));
    assert(r->demo_ca == ca && r->demo_ca_size == sizeof(ca) && !r->body && !r->mock_scenario);
    assert(!strcmp(r->url, "https://192.168.2.5:8766/__h12_mock/v1/assets/2/1/1/0"));
    assert(!cancel(context));
    device_result_t result = {.status = DEVICE_OK, .http_status = 200, .attempts = 1};
    if (scenario == 1) { result.status = DEVICE_TLS; return result; }
    if (scenario == 2) { state = MEDIA_PRE_TIMEOUT; assert(cancel(context)); result.status = DEVICE_CANCELED; return result; }
    if (scenario == 3) { result.status = DEVICE_LIMIT; return result; }
    if (scenario == 4) { result.status = DEVICE_NOT_FOUND; result.http_status = 404; return result; }
    result.status = r->stream_headers(200, scenario == 5 ? "image/png" : "image/jpeg",
                                      scenario == 6 ? 0 : 3, r->stream_context);
    if (result.status != DEVICE_OK) { return result; }
    if (scenario == 7) { state = MEDIA_PRE_CANCELED; assert(cancel(context)); result.status = DEVICE_CANCELED; return result; }
    if (scenario == 8) { return result; } /* even bogus OK cannot publish a short stream */
    assert(r->stream("abc", 3, r->stream_context));
    result.body_size = 3;
    return result;
}
int main(void)
{
    demo_media_https_t config = {"https://192.168.2.5:8766", ca, sizeof(ca), assets, 1};
    const media_pre_sink_t sink = {NULL, begin, write_bytes, check};
    const media_pre_error_t expected[] = {
        MEDIA_PRE_OK, MEDIA_PRE_IO, MEDIA_PRE_TIMEOUT, MEDIA_PRE_LIMIT, MEDIA_PRE_HTTP,
        MEDIA_PRE_TYPE, MEDIA_PRE_LENGTH, MEDIA_PRE_CANCELED, MEDIA_PRE_LENGTH,
    };
    for (scenario = 0; scenario < sizeof(expected)/sizeof(expected[0]); ++scenario) {
        begins = writes = 0;
        state = MEDIA_PRE_OK;
        budget = 1300;
        assert(demo_media_https_fetch(&config, assets, &sink) == expected[scenario]);
        assert(begins == (unsigned)(scenario == 0 || scenario == 7 || scenario == 8));
        assert(writes == (unsigned)(scenario == 0));
    }
    scenario = 0;
    for (uint32_t ms = 2500; ms <= 3500; ms += 500) {
        begins = writes = 0;
        state = MEDIA_PRE_OK;
        budget = ms;
        assert(demo_media_https_fetch(&config, assets, &sink) == MEDIA_PRE_OK);
        assert(begins == 1 && writes == 1);
    }
    const unsigned before = requests;
    state = MEDIA_PRE_OK;
    media_pre_asset_t copy = assets[0];
    assert(demo_media_https_fetch(&config, &copy, &sink) == MEDIA_PRE_NOT_ALLOWED);
    config.origin = "https://example.com";
    assert(demo_media_https_fetch(&config, assets, &sink) == MEDIA_PRE_NOT_ALLOWED);
    config.origin = "https://192.168.2.5:8766/path";
    assert(demo_media_https_fetch(&config, assets, &sink) == MEDIA_PRE_NOT_ALLOWED);
    config.origin = "https://192.168.2.5:8766";
    budget = 0;
    assert(demo_media_https_fetch(&config, assets, &sink) == MEDIA_PRE_TIMEOUT);
    assert(requests == before);
    puts("PASS H12 HTTPS adapter allowlist, pinned origin/CA, header gate, deadline, cancellation and short body");
    return 0;
}
