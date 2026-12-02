#include "media_pre.h"
#include "h12_fixture.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { PAGE1, PAGE2, COVER, THUMB, OTHER_VERSION };
enum { FRAME_BYTES = 400 * 300 * 2 };

typedef enum {
    NORMAL, HTTP_ERROR, REDIRECT, WRONG_TYPE, UNKNOWN_LENGTH, HUGE_BODY, SHORT_BODY, EXTRA_BYTES,
    BAD_SOI, OVERSIZE_SOF, WRONG_SOF, PROGRESSIVE, NO_EOI, BROKEN_SCAN, READ_ERROR, INTERRUPT, EXPIRE, SWITCH_AFTER_DECODE,
} fault_t;

typedef struct {
    media_pre_t *media;
    fault_t fault;
    uint64_t now, publish_at_ms;
    uint32_t timeout_ms, last_remaining;
    bool sample_on_publish, advance_on_lock, probe_running_prefetch, private_images;
    unsigned locked, wakes, queries, fail_at, allocations;
    size_t psram, workspace, psram_peak, workspace_peak;
    uint8_t *bundle;
    unsigned seen[8];
} test_t;

typedef union {
    struct { size_t size; media_pre_heap_t heap; } allocation;
    max_align_t align;
} block_t;

static uint64_t now_ms(void *context)
{
    test_t *test = context;
    if (test->sample_on_publish) {
        test->sample_on_publish = false;
        if (test->locked) {
            test->now = test->publish_at_ms;
        } else {
            /* An unlocked clock sample goes stale before publication acquires the lock. */
            test->advance_on_lock = true;
        }
    }
    return test->now;
}

static void lock(void *context)
{
    test_t *test = context;
    assert(!test->locked++);
    if (test->advance_on_lock) {
        test->advance_on_lock = false;
        test->now = test->publish_at_ms;
    }
}

static void unlock(void *context)
{
    test_t *test = context;
    assert(test->locked-- == 1);
}

static void wake(void *context)
{
    test_t *test = context;
    assert(!test->locked);
    ++test->wakes;
}

static void *allocate(void *context, size_t size, media_pre_heap_t heap)
{
    test_t *test = context;
    assert(!test->locked);
    if (++test->allocations == test->fail_at) {
        return NULL;
    }
    block_t *block = malloc(sizeof(*block) + size);
    assert(block);
    block->allocation.size = size;
    block->allocation.heap = heap;
    size_t *current = heap == MEDIA_PRE_PSRAM ? &test->psram : &test->workspace;
    size_t *peak = heap == MEDIA_PRE_PSRAM ? &test->psram_peak : &test->workspace_peak;
    *current += size;
    if (*current > *peak) {
        *peak = *current;
    }
    memset(block + 1, 0xa5, size);
    return block + 1;
}

static media_pre_status_t show(test_t *test, unsigned asset, uint16_t width, uint16_t height)
{
    return media_pre_show(test->media, &fixture_assets[asset].key, width, height);
}

static void release(void *context, void *ptr)
{
    test_t *test = context;
    assert(!test->locked);
    block_t *block = (block_t *)ptr - 1;
    const size_t size = block->allocation.size;
    if (test->private_images) {
        for (size_t i = 0; i < size; ++i) {
            assert(((const uint8_t *)ptr)[i] == 0);
        }
    }
    size_t *current = block->allocation.heap == MEDIA_PRE_PSRAM ? &test->psram : &test->workspace;
    assert(*current >= size);
    *current -= size;
    free(block);
    if (test->publish_at_ms && size == fixture_slices[test->seen[test->queries - 1]].length) {
        test->now = test->timeout_ms - 1;
        test->sample_on_publish = true;
    }
    if (test->fault == SWITCH_AFTER_DECODE && size == fixture_slices[PAGE1].length) {
        /* Turn from the UI after decode has produced pixels but before publication. */
        test->fault = NORMAL;
        assert(show(test, PAGE2, 400, 300).state == MEDIA_PRE_LOADING);
    }
}

static size_t header_marker(const uint8_t *jpeg, size_t size, uint8_t wanted)
{
    for (size_t i = 2; i + 4 < size;) {
        assert(jpeg[i] == 0xff);
        if (jpeg[i + 1] == wanted) {
            return i;
        }
        i += 2 + jpeg[i + 2] * 256u + jpeg[i + 3];
    }
    assert(false);
    return 0;
}

static media_pre_error_t fetch(void *context, const media_pre_asset_t *asset, const media_pre_sink_t *sink)
{
    test_t *test = context;
    assert(!test->locked && test->queries < sizeof(test->seen) / sizeof(test->seen[0]));
    const size_t index = test->private_images ? PAGE1 : (size_t)(asset - fixture_assets);
    assert(index <= OTHER_VERSION);
    test->seen[test->queries++] = (unsigned)index;
    if (test->probe_running_prefetch) {
        assert(index == PAGE2);
        const unsigned wakes = test->wakes;
        assert(!media_pre_prefetch_next(test->media, &asset->key, 400, 300));
        assert(test->wakes == wakes);
    }
    uint32_t remaining = 0;
    assert(sink->check(sink->context, &remaining) == MEDIA_PRE_OK);
    assert(remaining && remaining <= test->timeout_ms);
    test->last_remaining = remaining;

    uint8_t jpeg[MEDIA_PRE_JPEG_LIMIT];
    size_t length = fixture_slices[index].length;
    memcpy(jpeg, test->bundle + fixture_slices[index].offset, length);
    unsigned status = 200;
    const char *type = "image/jpeg";
    size_t declared = length;
    switch (test->fault) {
    case HTTP_ERROR: status = 404; break;
    case REDIRECT: status = 302; break;
    case WRONG_TYPE: type = "image/webp"; break;
    case UNKNOWN_LENGTH: declared = 0; break;
    case HUGE_BODY: declared = sizeof(jpeg) + 1; break;
    case SHORT_BODY: --length; break;
    case EXTRA_BYTES: --declared; break;
    case BAD_SOI: jpeg[0] = 0; break;
    case OVERSIZE_SOF: jpeg[header_marker(jpeg, length, 0xc0) + 7] = 0xff; break;
    case WRONG_SOF: --jpeg[header_marker(jpeg, length, 0xc0) + 8]; break;
    case PROGRESSIVE: jpeg[header_marker(jpeg, length, 0xc0) + 1] = 0xc2; break;
    case NO_EOI: --length; --declared; break;
    case BROKEN_SCAN: {
        const size_t scan = header_marker(jpeg, length, 0xda);
        length = declared = scan + 20;
        memset(jpeg + scan + 14, 0, 4);
        jpeg[length - 2] = 0xff;
        jpeg[length - 1] = 0xd9;
        break;
    }
    default: break;
    }
    if (!sink->begin(sink->context, status, type, declared)) {
        return MEDIA_PRE_IO;
    }
    if (test->fault == EXPIRE) {
        test->now += remaining;
        assert(sink->check(sink->context, NULL) == MEDIA_PRE_TIMEOUT);
        return MEDIA_PRE_TIMEOUT;
    }
    for (size_t i = 0; i < length;) {
        size_t chunk = length - i > 503 ? 503 : length - i;
        if (!sink->write(sink->context, jpeg + i, chunk)) {
            return MEDIA_PRE_IO;
        }
        if (test->fault == READ_ERROR) {
            return MEDIA_PRE_IO;
        }
        if (test->fault == INTERRUPT) {
            media_pre_clear(test->media);
            assert(sink->check(sink->context, NULL) == MEDIA_PRE_CANCELED);
            assert(!sink->write(sink->context, jpeg + i, chunk));
            return MEDIA_PRE_OK;
        }
        i += chunk;
    }
    return MEDIA_PRE_OK;
}

static media_pre_t *start_with_timeout(test_t *test, uint8_t *bundle, unsigned slots, uint32_t timeout)
{
    *test = (test_t){.bundle = bundle, .timeout_ms = timeout ? timeout : MEDIA_PRE_TIMEOUT_MS};
    const media_pre_config_t config = {
        .allowlist = fixture_assets, .asset_count = sizeof(fixture_assets) / sizeof(fixture_assets[0]),
        .slots = slots, .context = test, .now_ms = now_ms, .lock = lock, .unlock = unlock,
        .wake = wake, .allocate = allocate, .release = release, .fetch = fetch, .timeout_ms = timeout,
    };
    test->media = media_pre_create(&config);
    return test->media;
}

static void start(test_t *test, uint8_t *bundle, unsigned slots)
{
    assert(start_with_timeout(test, bundle, slots, 0));
}

static void drain(test_t *test)
{
    while (media_pre_worker_step(test->media)) {
    }
}

static void finish(test_t *test)
{
    assert(media_pre_destroy(test->media));
    assert(!test->workspace && !test->psram);
    assert(test->workspace_peak <= MEDIA_PRE_JPEG_WORK_BYTES);
    assert(test->psram_peak <= 2 * FRAME_BYTES + MEDIA_PRE_JPEG_LIMIT);
}

static media_pre_image_t acquire(test_t *test, unsigned width, unsigned height)
{
    media_pre_image_t image = {0};
    assert(media_pre_status(test->media).state == MEDIA_PRE_READY);
    assert(media_pre_acquire(test->media, &image));
    assert(image.width == width && image.height == height && image.pixels && image.lease);
    return image;
}

static void rendering(uint8_t *bundle)
{
    test_t test;
    start(&test, bundle, 2);
    assert(media_pre_show(test.media, NULL, 0, 0).state == MEDIA_PRE_PLACEHOLDER);
    assert(test.wakes == 1);
    media_pre_key_t wrong = fixture_assets[PAGE1].key;
    wrong.mock_asset_id = 999;
    assert(media_pre_show(test.media, &wrong, 400, 300).error == MEDIA_PRE_NOT_ALLOWED);
    wrong = fixture_assets[COVER].key;
    wrong.role = MEDIA_PRE_PAGE;
    assert(media_pre_show(test.media, &wrong, 400, 300).error == MEDIA_PRE_NOT_ALLOWED);
    assert(!media_pre_worker_step(test.media) && !test.queries);

    assert(show(&test, PAGE1, 800, 480).state == MEDIA_PRE_LOADING);
    assert(!test.queries && !test.psram);
    drain(&test);
    media_pre_image_t full = acquire(&test, 400, 300);
    assert(!media_pre_destroy(test.media));
    assert(show(&test, PAGE1, 177, 132).state == MEDIA_PRE_LOADING);
    drain(&test);
    media_pre_image_t scaled = acquire(&test, 176, 132);
    for (unsigned y = 0; y < scaled.height; ++y) {
        for (unsigned x = 0; x < scaled.width; ++x) {
            assert(scaled.pixels[y * scaled.width + x] ==
                   full.pixels[(y * 300 / scaled.height) * 400 + x * 400 / scaled.width]);
        }
    }
    media_pre_release(test.media, &full);
    media_pre_release(test.media, &scaled);

    assert(show(&test, COVER, 240, 168).state == MEDIA_PRE_LOADING);
    drain(&test);
    media_pre_image_t cover = acquire(&test, 224, 168);
    media_pre_release(test.media, &cover);

    assert(show(&test, THUMB, 176, 132).state == MEDIA_PRE_LOADING);
    drain(&test);
    media_pre_image_t thumb = acquire(&test, 175, 132);
    media_pre_release(test.media, &thumb);
    assert(test.queries == 4);
    finish(&test);
    puts("PASS mock allowlist, placeholder, real JPEG, RGB565, and contain targets");
}

static void cache_and_leases(uint8_t *bundle)
{
    test_t test;
    start(&test, bundle, 2);
    assert(show(&test, PAGE1, 400, 300).state == MEDIA_PRE_LOADING);
    assert(!media_pre_prefetch_next(test.media, &fixture_assets[OTHER_VERSION].key, 400, 300));
    assert(media_pre_prefetch_next(test.media, &fixture_assets[PAGE2].key, 400, 300));
    drain(&test);
    assert(test.queries == 2 && test.seen[0] == PAGE1 && test.seen[1] == PAGE2);
    assert(test.psram == 2 * FRAME_BYTES);
    assert(test.psram_peak == 2 * FRAME_BYTES + fixture_slices[PAGE2].length);
    media_pre_image_t old = acquire(&test, 400, 300);
    const uint16_t first_pixel = old.pixels[0];

    assert(show(&test, PAGE2, 400, 300).state == MEDIA_PRE_READY);
    assert(!media_pre_acquire(test.media, &old));
    media_pre_image_t next = acquire(&test, 400, 300);
    const uint16_t next_pixel = next.pixels[0];
    assert(show(&test, OTHER_VERSION, 400, 300).state == MEDIA_PRE_LOADING);
    drain(&test);
    assert(media_pre_status(test.media).error == MEDIA_PRE_NO_MEMORY);
    assert(old.pixels[0] == first_pixel && test.queries == 2);
    media_pre_release(test.media, &old);
    assert(!old.lease && !old.pixels);

    assert(show(&test, OTHER_VERSION, 400, 300).state == MEDIA_PRE_LOADING);
    drain(&test);
    assert(test.seen[2] == OTHER_VERSION && next.pixels[0] == next_pixel);
    media_pre_image_t current = acquire(&test, 400, 300);
    assert(memcmp(next.pixels, current.pixels, FRAME_BYTES));

    media_pre_clear(test.media);
    drain(&test);
    assert(media_pre_status(test.media).state == MEDIA_PRE_PLACEHOLDER);
    assert(test.psram == 2 * FRAME_BYTES);
    media_pre_release(test.media, &next);
    media_pre_release(test.media, &current);
    drain(&test);
    assert(!test.psram);
    assert(show(&test, PAGE1, 400, 300).state == MEDIA_PRE_LOADING);
    drain(&test);
    assert(test.queries == 4 && test.seen[3] == PAGE1);
    finish(&test);

    start(&test, bundle, 1);
    show(&test, PAGE1, 400, 300);
    assert(!media_pre_prefetch_next(test.media, &fixture_assets[PAGE2].key, 400, 300));
    drain(&test);
    assert(test.queries == 1 && test.psram_peak == FRAME_BYTES + fixture_slices[PAGE1].length);
    finish(&test);

    start(&test, bundle, 2);
    show(&test, PAGE1, 400, 300);
    drain(&test);
    test.fault = HTTP_ERROR;
    test.probe_running_prefetch = true;
    const media_pre_key_t *page2 = &fixture_assets[PAGE2].key;
    assert(media_pre_prefetch_next(test.media, page2, 400, 300));
    const unsigned wakes = test.wakes;
    assert(!media_pre_prefetch_next(test.media, page2, 400, 300) && test.wakes == wakes);
    drain(&test);
    assert(!media_pre_worker_step(test.media));  /* Failure does not queue a retry. */
    assert(test.queries == 2 && test.psram == FRAME_BYTES);
    current = acquire(&test, 400, 300);
    media_pre_release(test.media, &current);
    test.fault = NORMAL;
    assert(media_pre_prefetch_next(test.media, page2, 400, 300));
    drain(&test);
    assert(test.queries == 3 && test.seen[2] == PAGE2);
    assert(!media_pre_prefetch_next(test.media, page2, 400, 300));
    assert(show(&test, PAGE2, 400, 300).state == MEDIA_PRE_READY);
    finish(&test);

    start(&test, bundle, 2);
    show(&test, PAGE1, 400, 300);
    drain(&test);
    old = acquire(&test, 400, 300);
    show(&test, PAGE2, 400, 300);
    drain(&test);
    const media_pre_key_t *page1 = &fixture_assets[PAGE1].key;
    assert(media_pre_prefetch_next(test.media, page1, 400, 300));
    drain(&test);
    assert(test.queries == 2 && test.psram == 2 * FRAME_BYTES);
    media_pre_release(test.media, &old);
    drain(&test);
    assert(test.queries == 2);
    assert(media_pre_prefetch_next(test.media, page1, 400, 300));
    drain(&test);
    assert(test.queries == 3 && show(&test, PAGE1, 400, 300).state == MEDIA_PRE_READY);
    finish(&test);
    puts("PASS prefetch dedup, explicit retry after failure or pinned slots, cache, and leases");
}

static void failed_images(uint8_t *bundle)
{
    const struct { fault_t fault; media_pre_error_t error; } cases[] = {
        {HTTP_ERROR, MEDIA_PRE_HTTP}, {REDIRECT, MEDIA_PRE_HTTP}, {WRONG_TYPE, MEDIA_PRE_TYPE},
        {UNKNOWN_LENGTH, MEDIA_PRE_LENGTH}, {HUGE_BODY, MEDIA_PRE_LIMIT}, {SHORT_BODY, MEDIA_PRE_LENGTH},
        {EXTRA_BYTES, MEDIA_PRE_LENGTH}, {BAD_SOI, MEDIA_PRE_JPEG}, {OVERSIZE_SOF, MEDIA_PRE_LIMIT},
        {WRONG_SOF, MEDIA_PRE_JPEG}, {PROGRESSIVE, MEDIA_PRE_JPEG}, {NO_EOI, MEDIA_PRE_JPEG},
        {BROKEN_SCAN, MEDIA_PRE_JPEG}, {READ_ERROR, MEDIA_PRE_IO}, {EXPIRE, MEDIA_PRE_TIMEOUT},
    };
    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        test_t test;
        start(&test, bundle, 1);
        test.fault = cases[i].fault;
        show(&test, PAGE1, 400, 300);
        drain(&test);
        const media_pre_status_t state = media_pre_status(test.media);
        if (state.state != MEDIA_PRE_FAILED || state.error != cases[i].error) {
            fprintf(stderr, "fault=%d state=%d error=%d expected=%d\n",
                    test.fault, state.state, state.error, cases[i].error);
            abort();
        }
        media_pre_image_t image = {0};
        assert(!media_pre_acquire(test.media, &image));
        assert(test.queries == 1 && !test.psram && !test.workspace);
        if (test.fault == BROKEN_SCAN) {
            assert(test.workspace_peak == MEDIA_PRE_JPEG_WORK_BYTES);
        } else {
            assert(!test.workspace_peak);
        }
        finish(&test);
    }

    for (unsigned failure = 1; failure <= 3; ++failure) {
        test_t test;
        start(&test, bundle, 1);
        test.fail_at = failure;
        show(&test, PAGE1, 400, 300);
        drain(&test);
        assert(media_pre_status(test.media).error == MEDIA_PRE_NO_MEMORY);
        assert(!test.psram && !test.workspace);
        assert(show(&test, PAGE1, 400, 300).state == MEDIA_PRE_LOADING);
        drain(&test);
        assert(media_pre_status(test.media).state == MEDIA_PRE_READY);
        finish(&test);
    }
    puts("PASS HTTP status, content type, lengths, unsupported/corrupt JPEG, decoder error, timeout, and OOM");
}

static void canceled_images(uint8_t *bundle)
{
    test_t test;
    start(&test, bundle, 2);
    show(&test, PAGE1, 400, 300);
    media_pre_clear(test.media);
    drain(&test);
    assert(!test.queries);

    show(&test, PAGE1, 400, 300);
    test.fault = INTERRUPT;
    drain(&test);
    assert(media_pre_status(test.media).state == MEDIA_PRE_PLACEHOLDER);
    assert(test.queries == 1 && !test.psram);

    test.fault = SWITCH_AFTER_DECODE;
    show(&test, PAGE1, 400, 300);
    assert(media_pre_worker_step(test.media));
    assert(media_pre_status(test.media).state == MEDIA_PRE_LOADING && !test.psram);
    drain(&test);
    assert(test.seen[2] == PAGE2 && media_pre_status(test.media).state == MEDIA_PRE_READY);
    assert(test.psram == FRAME_BYTES);

    show(&test, PAGE1, 400, 300);
    test.now += MEDIA_PRE_TIMEOUT_MS;
    assert(media_pre_status(test.media).error == MEDIA_PRE_TIMEOUT);
    drain(&test);
    assert(test.queries == 3 && !test.psram);
    finish(&test);
    puts("PASS queued cancellation, stream cancellation, late decoded result, and queued deadline");
}

static void publication_deadline(uint8_t *bundle)
{
    for (unsigned at = MEDIA_PRE_TIMEOUT_MS - 1; at <= MEDIA_PRE_TIMEOUT_MS + 1; ++at) {
        test_t test;
        start(&test, bundle, 2);
        test.publish_at_ms = at;
        show(&test, PAGE1, 400, 300);
        drain(&test);
        media_pre_image_t image = {0};
        assert(media_pre_acquire(test.media, &image) == (at < MEDIA_PRE_TIMEOUT_MS));
        const media_pre_status_t status = media_pre_status(test.media);
        if (at < MEDIA_PRE_TIMEOUT_MS) {
            assert(status.state == MEDIA_PRE_READY);
            media_pre_release(test.media, &image);
        } else {
            assert(status.state == MEDIA_PRE_FAILED && status.error == MEDIA_PRE_TIMEOUT);
            assert(!test.psram);
        }
        finish(&test);
    }

    test_t test;
    start(&test, bundle, 2);
    show(&test, PAGE1, 400, 300);
    drain(&test);
    test.publish_at_ms = MEDIA_PRE_TIMEOUT_MS;
    assert(media_pre_prefetch_next(test.media, &fixture_assets[PAGE2].key, 400, 300));
    drain(&test);
    assert(media_pre_status(test.media).state == MEDIA_PRE_READY && test.psram == FRAME_BYTES);
    test.publish_at_ms = 0;
    assert(show(&test, PAGE2, 400, 300).state == MEDIA_PRE_LOADING);
    drain(&test);
    assert(test.queries == 3 && media_pre_status(test.media).state == MEDIA_PRE_READY);
    finish(&test);
    puts("PASS current deadline at 1499/1500/1501 ms and no late prefetch cache hit");
}

static void configured_deadline(uint8_t *bundle)
{
    test_t test;
    assert(!start_with_timeout(&test, bundle, 1, MEDIA_PRE_MAX_TIMEOUT_MS + 1));
    assert(!start_with_timeout(&test, bundle, 1, UINT32_MAX));

    for (unsigned at = 2999; at <= 3001; ++at) {
        assert(start_with_timeout(&test, bundle, 1, 3000));
        assert(show(&test, PAGE1, 400, 300).state == MEDIA_PRE_LOADING);
        test.now = 1600;
        assert(media_pre_status(test.media).state == MEDIA_PRE_LOADING);
        test.publish_at_ms = at;
        drain(&test);
        assert(test.last_remaining == 1400 && test.queries == 1);
        media_pre_image_t image = {0};
        assert(media_pre_acquire(test.media, &image) == (at < 3000));
        if (image.lease) {
            media_pre_release(test.media, &image);
        } else {
            assert(media_pre_status(test.media).error == MEDIA_PRE_TIMEOUT && !test.psram);
        }
        finish(&test);
    }

    assert(start_with_timeout(&test, bundle, 1, 3000));
    show(&test, PAGE1, 400, 300);
    test.now = 2999;
    assert(media_pre_status(test.media).state == MEDIA_PRE_LOADING);
    test.now = 3000;
    assert(media_pre_status(test.media).error == MEDIA_PRE_TIMEOUT);
    drain(&test);
    assert(!test.queries && !test.psram);
    finish(&test);

    assert(start_with_timeout(&test, bundle, 1, 3000));
    show(&test, PAGE1, 400, 300);
    test.now = 1700;
    test.fault = EXPIRE;
    drain(&test);
    assert(test.last_remaining == 1300 && media_pre_status(test.media).error == MEDIA_PRE_TIMEOUT);
    assert(test.queries == 1 && !test.psram);
    finish(&test);

    assert(start_with_timeout(&test, bundle, 1, 3000));
    show(&test, PAGE1, 400, 300);
    test.now = 1700;
    test.fault = INTERRUPT;
    drain(&test);
    assert(test.queries == 1 && !test.psram && media_pre_status(test.media).state == MEDIA_PRE_PLACEHOLDER);
    test.fault = NORMAL;
    show(&test, PAGE2, 400, 300);
    drain(&test);
    assert(test.last_remaining == 3000 && test.queries == 2 && test.seen[1] == PAGE2);
    assert(media_pre_status(test.media).state == MEDIA_PRE_READY);
    finish(&test);
    puts("PASS bounded custom 3000 ms queue, stream, publication, cancel and next-generation deadline");
}

static void private_visits(uint8_t *bundle)
{
    test_t test = {.bundle = bundle, .timeout_ms = 3000, .private_images = true, .now = 1000};
    const media_pre_asset_t asset = {.key = fixture_assets[PAGE1].key};
    const media_pre_config_t config = {
        .allowlist = &asset, .asset_count = 1, .slots = 1, .private_images = true,
        .context = &test, .now_ms = now_ms, .lock = lock, .unlock = unlock, .wake = wake,
        .allocate = allocate, .release = release, .fetch = fetch, .timeout_ms = 3000,
    };
    test.media = media_pre_create(&config);
    assert(test.media && !media_pre_prefetch_next(test.media, &asset.key, 200, 100));
    assert(media_pre_show_until(test.media, &asset.key, 200, 100, 1400).state == MEDIA_PRE_LOADING);
    drain(&test);
    assert(test.last_remaining == 400);
    media_pre_image_t old = acquire(&test, 133, 100);
    const uint64_t old_lease = old.lease;
    media_pre_clear(test.media);
    media_pre_image_t next = {0};
    assert(!media_pre_acquire(test.media, &next) && test.psram);
    drain(&test);
    assert(test.psram); /* Retired pixels remain until LVGL detaches. */
    media_pre_release(test.media, &old);
    drain(&test);
    assert(!test.psram);

    test.fault = EXPIRE;
    assert(media_pre_show_until(test.media, &asset.key, 200, 100, 1500).state == MEDIA_PRE_LOADING);
    drain(&test);
    assert(test.queries == 2 && test.now == 1500 && test.last_remaining == 500);
    assert(media_pre_status(test.media).error == MEDIA_PRE_TIMEOUT && !test.psram);
    test.fault = INTERRUPT;
    assert(media_pre_show_until(test.media, &asset.key, 200, 100, 2000).state == MEDIA_PRE_LOADING);
    drain(&test);
    assert(media_pre_status(test.media).state == MEDIA_PRE_PLACEHOLDER && !test.psram);
    assert(!media_pre_acquire(test.media, &next));
    test.fault = NORMAL;
    assert(media_pre_show_until(test.media, &asset.key, 200, 100, 2000).state == MEDIA_PRE_LOADING);
    drain(&test);
    next = acquire(&test, 133, 100);
    assert(next.lease != old_lease && test.queries == 4);
    media_pre_release(test.media, &next);
    finish(&test);
    puts("PASS private JPEG discovery, same-page new lease, deadline, canceled success and erased buffers");
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    FILE *file = fopen(argv[1], "rb");
    size_t size = fixture_slices[OTHER_VERSION].offset + fixture_slices[OTHER_VERSION].length;
    uint8_t *bundle = malloc(size);
    assert(file && bundle && fread(bundle, 1, size, file) == size && fgetc(file) == EOF);
    fclose(file);
    rendering(bundle);
    cache_and_leases(bundle);
    failed_images(bundle);
    canceled_images(bundle);
    publication_deadline(bundle);
    configured_deadline(bundle);
    private_visits(bundle);
    free(bundle);
    return 0;
}
