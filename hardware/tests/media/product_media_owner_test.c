/* Host test of the owner bridge. media_pre and HTTPS are synchronous fakes;
 * real parser/decoder/transport are exercised by their own regression suites. */
#include "product_media.h"
#include "demo_media_https.h"
#include "demo_resource_gate.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

struct media_pre { unsigned unused; };
static struct media_pre singleton;
static media_pre_config_t saved;
static unsigned created, shown, stepped, released, acquired, cleared, fetched;
static const media_pre_key_t *shown_key;
static media_pre_error_t transport_error;
static media_pre_error_t sink_error;
static uint32_t sink_budget = 1200;

media_pre_t *media_pre_create(const media_pre_config_t *config)
{
    ++created;
    saved = *config;
    assert(config->slots == 1 && config->asset_count == 2 && config->timeout_ms == 3000);
    return &singleton;
}

media_pre_status_t media_pre_show(media_pre_t *media, const media_pre_key_t *key,
                                 uint16_t width, uint16_t height)
{
    assert(media == &singleton && width == 456 && height == 324);
    ++shown;
    shown_key = key;
    saved.wake(saved.context);
    return (media_pre_status_t){MEDIA_PRE_LOADING, MEDIA_PRE_OK};
}

void media_pre_clear(media_pre_t *media)
{
    assert(media == &singleton);
    ++cleared;
    saved.wake(saved.context);
}

media_pre_status_t media_pre_status(media_pre_t *media)
{
    assert(media == &singleton);
    return (media_pre_status_t){MEDIA_PRE_READY, MEDIA_PRE_OK};
}

bool media_pre_acquire(media_pre_t *media, media_pre_image_t *image)
{
    assert(media == &singleton && !image->lease);
    ++acquired;
    image->lease = 1;
    return true;
}

void media_pre_release(media_pre_t *media, media_pre_image_t *image)
{
    assert(media == &singleton && image->lease == 1);
    ++released;
    *image = (media_pre_image_t){0};
    saved.wake(saved.context);
}

static media_pre_error_t check(void *ctx, uint32_t *remaining)
{
    (void)ctx;
    if (remaining) { *remaining = sink_budget; }
    return sink_error;
}

static bool begin(void *ctx, unsigned status, const char *mime, size_t length)
{
    (void)ctx;
    return status == 200 && strcmp(mime, "image/jpeg") == 0 && length == 3;
}

static bool write(void *ctx, const void *bytes, size_t size)
{
    (void)ctx;
    return bytes && size == 3;
}

media_pre_error_t demo_media_https_fetch(const demo_media_https_t *config,
                                       const media_pre_asset_t *asset, const media_pre_sink_t *sink)
{
    ++fetched;
    assert(!demo_resource_try(DEMO_RESOURCE_AUDIO));
    assert(asset == config->allowlist && config->asset_count == 2);
    assert(strcmp(config->origin, "https://192.168.2.5:8766") == 0 && config->ca && config->ca_size);
    uint32_t remaining = 0;
    const media_pre_error_t error = sink->check(sink->context, &remaining);
    if (error != MEDIA_PRE_OK) { return error; }
    assert(remaining == 1200);
    assert(sink->begin(sink->context, 200, "image/jpeg", 3));
    assert(sink->write(sink->context, "abc", 3));
    return MEDIA_PRE_OK;
}

bool media_pre_worker_step(media_pre_t *media)
{
    assert(media == &singleton);
    ++stepped;
    const media_pre_sink_t sink = {NULL, begin, write, check};
    transport_error = saved.fetch(saved.context, saved.allowlist, &sink);
    return true;
}

int main(void)
{
    static const unsigned char ca[] = "test CA";
    media_pre_image_t image = {0};
    assert(!product_media_enabled());
    assert(!product_media_enable("https://example.com", ca, sizeof(ca)));
    assert(!product_media_enable("https://192.168.2.5:8766", NULL, 0));
    product_media_show(2, 1, 456, 324);
    assert(!shown && !created && !product_media_acquire(&image));
    assert(product_media_enable("https://192.168.2.5:8766", ca, sizeof(ca)));
    assert(created == 1 && product_media_enabled());
    assert(!product_media_enable("https://192.168.2.6:8766", ca, sizeof(ca)));
    product_media_show(2, 1, 456, 324);
    assert(shown_key && shown_key->page_number == 1 && shown_key->mock_asset_id == 1);
    product_media_show(2, 9, 456, 324);
    assert(shown == 2 && !shown_key);
    product_media_show(2, 0, 456, 324);
    assert(!shown_key); /* Never use a cover as a reading page. */
    assert(product_media_decode_try());
    assert(!product_media_decode_try());
    product_media_owner_step();
    assert(!stepped);
    product_media_decode_release();
    assert(demo_resource_try(DEMO_RESOURCE_AUDIO));
    product_media_owner_step();
    assert(!stepped);
    assert(product_media_decode_try()); /* failed network claim released decoder */
    product_media_decode_release();
    demo_resource_release(DEMO_RESOURCE_AUDIO);
    product_media_owner_step();
    assert(stepped == 1 && fetched == 1 && transport_error == MEDIA_PRE_OK);
    product_media_owner_step();
    assert(stepped == 1); /* No work and no contention at idle polls. */
    sink_error = MEDIA_PRE_TIMEOUT;
    product_media_show(2, 1, 456, 324);
    product_media_owner_step();
    assert(transport_error == MEDIA_PRE_TIMEOUT);
    assert(product_media_acquire(&image) && acquired == 1);
    product_media_clear();
    assert(cleared == 1);
    product_media_release(&image);
    assert(released == 1 && !image.lease);
    product_media_disable();
    assert(cleared == 2);
    assert(!product_media_enabled() && !product_media_acquire(&image));
    product_media_owner_step();
    assert(transport_error == MEDIA_PRE_CANCELED);
    assert(product_media_enable("https://192.168.2.5:8766", ca, sizeof(ca)) && created == 1);
    assert(cleared == 2); /* disabling invalidated the previous media generation */
    assert(demo_resource_try(DEMO_RESOURCE_AUDIO));
    demo_resource_release(DEMO_RESOURCE_AUDIO);
    puts("PASS Mock owner bridge opt-in, immutable origin, page allowlist, decode exclusion and lease/cancel routing");
    return 0;
}
