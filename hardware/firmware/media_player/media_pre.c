#include "media_pre.h"
#include "media_jpeg.h"

#include <stdlib.h>
#include <string.h>

typedef struct {
    const media_pre_asset_t *asset;
    uint64_t queued_ms, deadline_ms;
    uint16_t width, height;
} media_job_t;

typedef enum { SLOT_EMPTY, SLOT_BUSY, SLOT_CACHED, SLOT_RETIRED } slot_state_t;
typedef enum { PREFETCH_IDLE, PREFETCH_QUEUED, PREFETCH_RUNNING, PREFETCH_FAILED } prefetch_state_t;

typedef struct {
    media_job_t job;
    uint16_t *pixels;
    uint16_t pixel_width, pixel_height;
    uint64_t lease;
    slot_state_t state;
} media_slot_t;

struct media_pre {
    media_pre_config_t config;
    media_slot_t slots[MEDIA_PRE_MAX_SLOTS];
    media_job_t current, next;
    media_pre_status_t status;
    uint64_t generation, last_lease;
    prefetch_state_t prefetch;
    bool current_pending, worker_active;
};

static void lock(media_pre_t *media)
{
    media->config.lock(media->config.context);
}

static void unlock(media_pre_t *media)
{
    media->config.unlock(media->config.context);
}

static void wake(media_pre_t *media)
{
    if (media->config.wake) {
        media->config.wake(media->config.context);
    }
}

static size_t pixel_bytes(unsigned width, unsigned height)
{
    return (size_t)width * height * sizeof(uint16_t);
}

static void free_buffer(media_pre_t *media, void *buffer, size_t size)
{
    if (buffer) {
        if (media->config.private_images) {
            volatile uint8_t *bytes = buffer;
            while (size--) { *bytes++ = 0; }
        }
        media->config.release(media->config.context, buffer);
    }
}

media_pre_t *media_pre_create(const media_pre_config_t *config)
{
    if (!config || !config->allowlist || !config->asset_count || config->asset_count > MEDIA_PRE_MAX_ASSETS ||
        !config->slots || config->slots > MEDIA_PRE_MAX_SLOTS || !config->now_ms || !config->lock ||
        !config->unlock || !config->allocate || !config->release || !config->fetch ||
        config->timeout_ms > MEDIA_PRE_MAX_TIMEOUT_MS || (config->private_images && config->slots != 1)) {
        return NULL;
    }
    media_pre_t *media = calloc(1, sizeof(*media));
    if (media) {
        media->config = *config;
        if (!media->config.timeout_ms) {
            media->config.timeout_ms = MEDIA_PRE_TIMEOUT_MS;
        }
    }
    return media;
}

bool media_pre_destroy(media_pre_t *media)
{
    lock(media);
    bool in_use = media->worker_active;
    for (unsigned i = 0; i < media->config.slots; ++i) {
        in_use |= media->slots[i].lease != 0;
    }
    unlock(media);
    if (in_use) {
        return false;
    }
    for (unsigned i = 0; i < media->config.slots; ++i) {
        const media_slot_t *slot = &media->slots[i];
        free_buffer(media, slot->pixels, pixel_bytes(slot->pixel_width, slot->pixel_height));
    }
    free(media);
    return true;
}

static void fit(uint16_t *width, uint16_t *height, unsigned source_width, unsigned source_height)
{
    unsigned w = *width < source_width ? *width : source_width;
    unsigned h = *height < source_height ? *height : source_height;
    if (w * source_height <= h * source_width) {
        h = w * source_height / source_width;
    } else {
        w = h * source_width / source_height;
    }
    *width = (uint16_t)w;
    *height = (uint16_t)h;
}

static media_job_t make_job(media_pre_t *media, const media_pre_key_t *key, uint16_t width, uint16_t height)
{
    if (!key || !key->story_version_id || key->story_version_id > UINT64_C(9007199254740991) ||
        !key->mock_asset_id || (unsigned)key->role > MEDIA_PRE_COVER_THUMB ||
        ((key->role == MEDIA_PRE_PAGE) != (key->page_number != 0)) || !width || !height) {
        return (media_job_t){0};
    }
    for (size_t i = 0; i < media->config.asset_count; ++i) {
        const media_pre_asset_t *asset = &media->config.allowlist[i];
        const media_pre_key_t *entry = &asset->key;
        if (entry->story_version_id != key->story_version_id || entry->page_number != key->page_number ||
            entry->mock_asset_id != key->mock_asset_id || entry->role != key->role) {
            continue;
        }
        if (!media->config.private_images || asset->width || asset->height) {
            if (!asset->width || asset->width > MEDIA_PRE_SOURCE_WIDTH ||
                !asset->height || asset->height > MEDIA_PRE_SOURCE_HEIGHT) {
                break;
            }
            fit(&width, &height, asset->width, asset->height);
        }
        if (!width || !height) {
            break;
        }
        return (media_job_t){.asset = asset, .queued_ms = media->config.now_ms(media->config.context),
                             .width = width, .height = height};
    }
    return (media_job_t){0};
}

static bool same_image(media_job_t a, media_job_t b)
{
    return a.asset == b.asset && a.width == b.width && a.height == b.height;
}

static media_slot_t *cached(media_pre_t *media, media_job_t job)
{
    for (unsigned i = 0; i < media->config.slots; ++i) {
        media_slot_t *slot = &media->slots[i];
        if (slot->state == SLOT_CACHED && same_image(slot->job, job)) {
            return slot;
        }
    }
    return NULL;
}

static void retire_other_images(media_pre_t *media)
{
    for (unsigned i = 0; i < media->config.slots; ++i) {
        media_slot_t *slot = &media->slots[i];
        if (slot->state == SLOT_CACHED && !same_image(slot->job, media->current) &&
            !same_image(slot->job, media->next)) {
            slot->state = SLOT_RETIRED;
        }
    }
}

media_pre_status_t media_pre_show_until(media_pre_t *media, const media_pre_key_t *key, uint16_t box_width,
                                        uint16_t box_height, uint64_t deadline_ms)
{
    media_job_t job = make_job(media, key, box_width, box_height);
    job.deadline_ms = deadline_ms;
    lock(media);
    ++media->generation;
    media->current = job;
    media->next = (media_job_t){0};
    media->prefetch = PREFETCH_IDLE;
    retire_other_images(media);

    media_pre_status_t status = {MEDIA_PRE_PLACEHOLDER, MEDIA_PRE_OK};
    if (job.asset) {
        status.state = cached(media, job) ? MEDIA_PRE_READY : MEDIA_PRE_LOADING;
    } else if (key) {
        status = (media_pre_status_t){MEDIA_PRE_FAILED, MEDIA_PRE_NOT_ALLOWED};
    }
    media->current_pending = status.state == MEDIA_PRE_LOADING;
    media->status = status;
    unlock(media);
    wake(media);
    return status;
}

media_pre_status_t media_pre_show(media_pre_t *media, const media_pre_key_t *key, uint16_t box_width, uint16_t box_height)
{
    return media_pre_show_until(media, key, box_width, box_height, 0);
}

bool media_pre_prefetch_next(media_pre_t *media, const media_pre_key_t *key, uint16_t box_width, uint16_t box_height)
{
    const media_job_t job = make_job(media, key, box_width, box_height);
    if (media->config.slots < 2 || !job.asset || key->role != MEDIA_PRE_PAGE) {
        return false;
    }
    lock(media);
    const media_pre_asset_t *current = media->current.asset;
    const bool eligible = current && current->key.role == MEDIA_PRE_PAGE &&
        current->key.story_version_id == key->story_version_id && current->key.page_number != key->page_number &&
        (media->status.state == MEDIA_PRE_LOADING || media->status.state == MEDIA_PRE_READY);
    const bool already_pending = same_image(media->next, job) &&
        (media->prefetch == PREFETCH_QUEUED || media->prefetch == PREFETCH_RUNNING);
    const bool queued = eligible && !already_pending && !cached(media, job);
    if (queued) {
        media->next = job;
        media->prefetch = PREFETCH_QUEUED;
        retire_other_images(media);
    }
    unlock(media);
    if (queued) {
        wake(media);
    }
    return queued;
}

static uint32_t remaining_budget(media_pre_t *media, media_job_t job)
{
    const uint64_t now = media->config.now_ms(media->config.context);
    const uint64_t elapsed = now - job.queued_ms;
    if (elapsed >= media->config.timeout_ms || (job.deadline_ms && now >= job.deadline_ms)) {
        return 0;
    }
    const uint32_t remaining = media->config.timeout_ms - (uint32_t)elapsed;
    return job.deadline_ms && job.deadline_ms - now < remaining ?
        (uint32_t)(job.deadline_ms - now) : remaining;
}

media_pre_status_t media_pre_status(media_pre_t *media)
{
    lock(media);
    if (media->status.state == MEDIA_PRE_LOADING && !remaining_budget(media, media->current)) {
        media->status = (media_pre_status_t){MEDIA_PRE_FAILED, MEDIA_PRE_TIMEOUT};
        media->current_pending = false;
        media->prefetch = PREFETCH_IDLE;
    }
    media_pre_status_t status = media->status;
    unlock(media);
    return status;
}

bool media_pre_acquire(media_pre_t *media, media_pre_image_t *image)
{
    if (image->lease) {
        return false;
    }
    lock(media);
    media_slot_t *slot = media->status.state == MEDIA_PRE_READY ? cached(media, media->current) : NULL;
    if (!slot || slot->lease) {
        unlock(media);
        return false;
    }
    if (!++media->last_lease) {
        ++media->last_lease;
    }
    slot->lease = media->last_lease;
    *image = (media_pre_image_t){slot->pixels, slot->pixel_width, slot->pixel_height, slot->lease};
    unlock(media);
    return true;
}

void media_pre_release(media_pre_t *media, media_pre_image_t *image)
{
    if (!image->lease) {
        return;
    }
    lock(media);
    for (unsigned i = 0; i < media->config.slots; ++i) {
        if (media->slots[i].lease == image->lease) {
            media->slots[i].lease = 0;
            break;
        }
    }
    *image = (media_pre_image_t){0};
    unlock(media);
    wake(media);
}

void media_pre_clear(media_pre_t *media)
{
    media_pre_show(media, NULL, 0, 0);
}

typedef struct {
    media_pre_t *media;
    media_job_t job;
    uint64_t generation;
    bool foreground;
    uint8_t *compressed;
    size_t length, received;
    media_pre_error_t stream_error;
} media_work_t;

/* Check under lock when selecting or publishing a job, and outside blocking
 * operations via the sink. This revalidates both generation and prefetch target. */
static bool still_wanted(const media_work_t *work)
{
    const media_pre_t *media = work->media;
    return work->generation == media->generation &&
        (work->foreground ? media->status.state == MEDIA_PRE_LOADING :
                           media->prefetch == PREFETCH_RUNNING && same_image(media->next, work->job) &&
                           media->status.state == MEDIA_PRE_READY);
}

static media_pre_error_t check_work(void *context, uint32_t *remaining_ms)
{
    const media_work_t *work = context;
    media_pre_t *media = work->media;
    lock(media);
    const bool wanted = still_wanted(work);
    unlock(media);
    if (!wanted) {
        return MEDIA_PRE_CANCELED;
    }
    const uint32_t remaining = remaining_budget(media, work->job);
    if (!remaining) {
        return MEDIA_PRE_TIMEOUT;
    }
    if (remaining_ms) {
        *remaining_ms = remaining;
    }
    return MEDIA_PRE_OK;
}

static bool begin_stream(void *context, unsigned status, const char *content_type, size_t length)
{
    media_work_t *work = context;
    media_pre_t *media = work->media;
    if (work->stream_error != MEDIA_PRE_OK) {
        return false;
    }
    work->stream_error = check_work(work, NULL);
    if (work->stream_error != MEDIA_PRE_OK) {
        return false;
    }
    if (work->compressed || status != 200) {
        work->stream_error = work->compressed ? MEDIA_PRE_IO : MEDIA_PRE_HTTP;
    } else if (!content_type || strcmp(content_type, "image/jpeg") != 0) {
        work->stream_error = MEDIA_PRE_TYPE;
    } else if (!length || length > MEDIA_PRE_JPEG_LIMIT) {
        work->stream_error = length ? MEDIA_PRE_LIMIT : MEDIA_PRE_LENGTH;
    } else {
        work->compressed = media->config.allocate(media->config.context, length, MEDIA_PRE_PSRAM);
        work->length = length;
        if (!work->compressed) {
            work->stream_error = MEDIA_PRE_NO_MEMORY;
        }
    }
    return work->stream_error == MEDIA_PRE_OK;
}

static bool write_chunk(void *context, const void *data, size_t size)
{
    media_work_t *work = context;
    if (work->stream_error != MEDIA_PRE_OK) {
        return false;
    }
    work->stream_error = check_work(work, NULL);
    if (work->stream_error != MEDIA_PRE_OK) {
        return false;
    }
    if (!work->compressed || !data || !size || size > work->length - work->received) {
        work->stream_error = MEDIA_PRE_LENGTH;
        return false;
    }
    memcpy(work->compressed + work->received, data, size);
    work->received += size;
    return true;
}

static media_pre_error_t load_image(media_work_t *work, media_pre_image_t *image)
{
    media_pre_t *media = work->media;
    const media_job_t job = work->job;
    const media_pre_sink_t sink = {work, begin_stream, write_chunk, check_work};
    media_pre_error_t error = check_work(work, NULL);
    if (error != MEDIA_PRE_OK) {
        return error;
    }
    error = media->config.fetch(media->config.context, job.asset, &sink);
    if (work->stream_error != MEDIA_PRE_OK) {
        return work->stream_error;
    }
    if (error != MEDIA_PRE_OK) {
        return error;
    }
    if (!work->received || work->received != work->length) {
        return MEDIA_PRE_LENGTH;
    }
    uint16_t source_width = job.asset->width, source_height = job.asset->height;
    image->width = job.width;
    image->height = job.height;
    if (media->config.private_images && !source_width && !source_height) {
        error = media_jpeg_dimensions(work->compressed, work->length, &source_width, &source_height);
        if (error == MEDIA_PRE_OK) {
            fit(&image->width, &image->height, source_width, source_height);
        }
    } else {
        error = media_jpeg_check(work->compressed, work->length, source_width, source_height);
    }
    if (error != MEDIA_PRE_OK) {
        return error;
    }
    error = check_work(work, NULL);
    if (error != MEDIA_PRE_OK) {
        return error;
    }
    if (!image->width || !image->height) {
        return MEDIA_PRE_LIMIT;
    }
    const size_t bytes = pixel_bytes(image->width, image->height);
    image->pixels = media->config.allocate(media->config.context, bytes, MEDIA_PRE_PSRAM);
    if (!image->pixels) {
        return MEDIA_PRE_NO_MEMORY;
    }
    void *workspace = media->config.allocate(media->config.context, MEDIA_PRE_JPEG_WORK_BYTES, MEDIA_PRE_WORKSPACE);
    if (!workspace) {
        return MEDIA_PRE_NO_MEMORY;
    }
    const bool decoded = media_jpeg_decode(work->compressed, work->length, workspace,
                                          source_width, source_height, image, &sink);
    free_buffer(media, workspace, MEDIA_PRE_JPEG_WORK_BYTES);
    error = check_work(work, NULL);
    return error != MEDIA_PRE_OK ? error : decoded ? MEDIA_PRE_OK : MEDIA_PRE_JPEG;
}

bool media_pre_worker_step(media_pre_t *media)
{
    media_pre_image_t retired[MEDIA_PRE_MAX_SLOTS] = {{0}};
    lock(media);
    if (media->worker_active) {
        unlock(media);
        return false;
    }
    media->worker_active = true;
    media_slot_t *empty = NULL;
    for (unsigned i = 0; i < media->config.slots; ++i) {
        media_slot_t *slot = &media->slots[i];
        if (slot->state == SLOT_RETIRED && !slot->lease) {
            retired[i] = (media_pre_image_t){slot->pixels, slot->pixel_width, slot->pixel_height, 0};
            *slot = (media_slot_t){.state = SLOT_EMPTY};
        }
        if (slot->state == SLOT_EMPTY && !empty) {
            empty = slot;
        }
    }

    const bool foreground = media->current_pending;
    const bool pending = foreground || (media->prefetch == PREFETCH_QUEUED && media->status.state == MEDIA_PRE_READY);
    media_work_t work = {
        .media = media, .job = foreground ? media->current : media->next,
        .generation = media->generation, .foreground = foreground,
    };
    if (foreground) {
        media->current_pending = false;
        if (!empty) {
            media->status = (media_pre_status_t){MEDIA_PRE_FAILED, MEDIA_PRE_NO_MEMORY};
            media->prefetch = PREFETCH_IDLE;
        }
    } else if (pending) {
        media->prefetch = empty ? PREFETCH_RUNNING : PREFETCH_FAILED;
    }
    if (empty && pending) {
        empty->state = SLOT_BUSY;
    }
    unlock(media);

    /* There is only one worker. Release old allocations before reusing slots. */
    for (unsigned i = 0; i < media->config.slots; ++i) {
        free_buffer(media, (void *)retired[i].pixels, pixel_bytes(retired[i].width, retired[i].height));
    }

    media_pre_image_t image = {0};
    if (empty && pending) {
        media_pre_error_t error = load_image(&work, &image);
        free_buffer(media, work.compressed, work.length);
        lock(media);
        const bool wanted = still_wanted(&work);
        /* Sample the clock at the commit point, after acquiring the state lock. */
        if (wanted && !remaining_budget(media, work.job)) {
            error = MEDIA_PRE_TIMEOUT;
        }
        if (wanted && error == MEDIA_PRE_OK) {
            *empty = (media_slot_t){.job = work.job, .pixels = (uint16_t *)image.pixels,
                                    .pixel_width = image.width, .pixel_height = image.height, .state = SLOT_CACHED};
            image.pixels = NULL;
        } else {
            *empty = (media_slot_t){.state = SLOT_EMPTY};
        }
        if (wanted && foreground) {
            media->status = (media_pre_status_t){error == MEDIA_PRE_OK ? MEDIA_PRE_READY : MEDIA_PRE_FAILED, error};
            if (error != MEDIA_PRE_OK) {
                media->prefetch = PREFETCH_IDLE;
            }
        } else if (wanted) {
            media->prefetch = error == MEDIA_PRE_OK ? PREFETCH_IDLE : PREFETCH_FAILED;
        }
        unlock(media);
    }
    free_buffer(media, (void *)image.pixels, pixel_bytes(image.width, image.height));

    lock(media);
    media->worker_active = false;
    unlock(media);
    return pending;
}
