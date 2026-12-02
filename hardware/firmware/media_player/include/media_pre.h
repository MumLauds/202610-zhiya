#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    MEDIA_PRE_SOURCE_WIDTH = 400,
    MEDIA_PRE_SOURCE_HEIGHT = 300,
    MEDIA_PRE_JPEG_LIMIT = 64 * 1024,
    MEDIA_PRE_JPEG_WORK_BYTES = 8 * 1024,
    MEDIA_PRE_TIMEOUT_MS = 1500, /* Default, including standalone Flash PRE. */
    MEDIA_PRE_MAX_TIMEOUT_MS = 3000, /* Bounded opt-in override for Mock HTTPS. */
    MEDIA_PRE_MAX_SLOTS = 2,
    MEDIA_PRE_MAX_ASSETS = 144,
};

typedef enum { MEDIA_PRE_PAGE, MEDIA_PRE_COVER_DETAIL, MEDIA_PRE_COVER_THUMB } media_pre_role_t;

typedef struct {
    uint64_t story_version_id;
    uint32_t page_number;       /* Zero for covers. */
    uint32_t mock_asset_id;     /* Local allowlist ID. Zero is never an asset. */
    media_pre_role_t role;
} media_pre_key_t;

typedef struct {
    media_pre_key_t key;
    uint16_t width, height;
} media_pre_asset_t;

typedef enum { MEDIA_PRE_PLACEHOLDER, MEDIA_PRE_LOADING, MEDIA_PRE_READY, MEDIA_PRE_FAILED } media_pre_state_t;
typedef enum {
    MEDIA_PRE_OK, MEDIA_PRE_NOT_ALLOWED, MEDIA_PRE_NO_MEMORY, MEDIA_PRE_TIMEOUT,
    MEDIA_PRE_CANCELED, MEDIA_PRE_IO, MEDIA_PRE_HTTP, MEDIA_PRE_TYPE, MEDIA_PRE_LENGTH,
    MEDIA_PRE_LIMIT, MEDIA_PRE_JPEG,
} media_pre_error_t;

typedef struct {
    media_pre_state_t state;
    media_pre_error_t error;
} media_pre_status_t;

typedef struct {
    const uint16_t *pixels;
    uint16_t width, height;
    uint64_t lease;
} media_pre_image_t;

typedef struct {
    void *context;
    /* One begin followed by in-order chunks. Zero length represents unknown/empty.
     * A false return stops delivery. Callbacks cannot outlive fetch. */
    bool (*begin)(void *context, unsigned status, const char *content_type, size_t length);
    bool (*write)(void *context, const void *data, size_t size);
    /* Check before blocking and between chunks. Fetch must honor remaining_ms. */
    media_pre_error_t (*check)(void *context, uint32_t *remaining_ms);
} media_pre_sink_t;

typedef enum { MEDIA_PRE_PSRAM, MEDIA_PRE_WORKSPACE } media_pre_heap_t;

typedef struct {
    const media_pre_asset_t *allowlist; /* Immutable and valid until destruction. */
    size_t asset_count;
    unsigned slots;                   /* 1 for current only, 2 to allow prefetch. */
    void *context;
    /* Monotonic, nonblocking clock safe to read while holding the state lock. */
    uint64_t (*now_ms)(void *context);
    /* Lock only protects scalar state. Use a short task-safe lock across UI/worker. */
    void (*lock)(void *context);
    void (*unlock)(void *context);
    /* Optional, nonblocking worker wakeup. The owner may also wake its own worker. */
    void (*wake)(void *context);
    void *(*allocate)(void *context, size_t bytes, media_pre_heap_t heap);
    void (*release)(void *context, void *memory);
    /* Synchronous worker-only fixture adapter. It receives an approved asset,
     * never a URL, path, arbitrary ref, or credential. */
    media_pre_error_t (*fetch)(void *context, const media_pre_asset_t *asset, const media_pre_sink_t *sink);
    /* Immutable total queue-to-publication deadline. Zero preserves 1500 ms.
     * Values above MEDIA_PRE_MAX_TIMEOUT_MS are rejected at creation. */
    uint32_t timeout_ms;
    /* Private current-page adapter: probe zero-sized catalog entries from the
     * validated JPEG, prohibit prefetch, and erase buffers before release. */
    bool private_images;
} media_pre_config_t;

typedef struct media_pre media_pre_t;

media_pre_t *media_pre_create(const media_pre_config_t *config);
/* Stop/join the worker and release all display leases before destroying. */
bool media_pre_destroy(media_pre_t *media);

/* Use from one UI owner. NULL selects the local placeholder. A new request
 * supersedes queued/in-flight work. Fits inside the box without upscaling. */
media_pre_status_t media_pre_show(media_pre_t *media, const media_pre_key_t *key, uint16_t box_width, uint16_t box_height);
/* Optional absolute monotonic end, in addition to the immutable request budget. */
media_pre_status_t media_pre_show_until(media_pre_t *media, const media_pre_key_t *key,
                                        uint16_t box_width, uint16_t box_height, uint64_t deadline_ms);
/* Optional caller-supplied successor of the current page in the same version.
 * True means one attempt was queued. Cached, queued, running, or ineligible
 * requests return false. After failure, a new call can queue the same request. */
bool media_pre_prefetch_next(media_pre_t *media, const media_pre_key_t *key, uint16_t box_width, uint16_t box_height);
media_pre_status_t media_pre_status(media_pre_t *media);
/* Pass a zero-initialized view. At most one display lease per cached image.
 * Detach LVGL and invalidate its image cache before releasing the lease. */
bool media_pre_acquire(media_pre_t *media, media_pre_image_t *image);
void media_pre_release(media_pre_t *media, media_pre_image_t *image);
/* Cancel, reset to placeholder and retire all cached pixels. Held leases stay
 * valid until detached. The worker reclaims retired pixels once unpinned. */
void media_pre_clear(media_pre_t *media);

/* Call only on one dedicated worker. Drain until false, then wait for a wakeup.
 * Only the monotonic clock may be read under the lock. Transport, decoding,
 * and memory allocation/release run outside it. */
bool media_pre_worker_step(media_pre_t *media);
