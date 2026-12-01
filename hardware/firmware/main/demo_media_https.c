#include "demo_media_https.h"
#include "demo_mock.h"
#include "device_api.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    const media_pre_sink_t *sink;
    media_pre_error_t error;
    bool begun;
    size_t length, received;
} stream_t;

static bool check(stream_t *stream, uint32_t *remaining)
{
    if (stream->error == MEDIA_PRE_OK) {
        stream->error = stream->sink->check(stream->sink->context, remaining);
    }
    return stream->error == MEDIA_PRE_OK;
}

static bool canceled(void *context)
{
    return !check(context, NULL);
}

static device_status_t headers(unsigned status, const char *mime, uint64_t length, void *context)
{
    stream_t *stream = context;
    if (!check(stream, NULL)) {
        return DEVICE_CANCELED;
    }
    if (stream->begun || status != 200) {
        stream->error = stream->begun ? MEDIA_PRE_IO : MEDIA_PRE_HTTP;
        return DEVICE_HTTP_STATUS;
    }
    if (strcmp(mime, "image/jpeg")) {
        stream->error = MEDIA_PRE_TYPE;
        return DEVICE_CONTENT_TYPE;
    }
    if (!length || length > MEDIA_PRE_JPEG_LIMIT) {
        stream->error = length ? MEDIA_PRE_LIMIT : MEDIA_PRE_LENGTH;
        return length ? DEVICE_LIMIT : DEVICE_HTTP_PROTOCOL;
    }
    if (!stream->sink->begin(stream->sink->context, status, mime, (size_t)length)) {
        /* The H12 sink retains its more specific allocation/cancel error. */
        stream->error = MEDIA_PRE_IO;
        return DEVICE_CANCELED;
    }
    stream->begun = true;
    stream->length = (size_t)length;
    return DEVICE_OK;
}

static bool body(const void *data, size_t size, void *context)
{
    stream_t *stream = context;
    if (!check(stream, NULL)) {
        return false;
    }
    if (!stream->begun || !data || !size || size > stream->length - stream->received) {
        stream->error = MEDIA_PRE_LENGTH;
        return false;
    }
    if (!stream->sink->write(stream->sink->context, data, size)) {
        stream->error = MEDIA_PRE_IO;
        return false;
    }
    stream->received += size;
    return true;
}

static bool approved(const demo_media_https_t *config, const media_pre_asset_t *asset)
{
    if (!config || !asset || !config->allowlist || !config->asset_count ||
        config->asset_count > MEDIA_PRE_MAX_ASSETS || !config->ca || !config->ca_size ||
        !demo_mock_origin_allowed(config->origin)) {
        return false;
    }
    /* media_pre passes a pointer into this exact immutable allowlist. */
    for (size_t i = 0; i < config->asset_count; ++i) {
        if (asset == &config->allowlist[i]) {
            const media_pre_key_t *key = &asset->key;
            return key->story_version_id && key->story_version_id <= DEVICE_MAX_ID &&
                key->mock_asset_id && (unsigned)key->role <= MEDIA_PRE_COVER_THUMB &&
                ((key->role == MEDIA_PRE_PAGE) == (key->page_number != 0)) &&
                asset->width && asset->width <= MEDIA_PRE_SOURCE_WIDTH &&
                asset->height && asset->height <= MEDIA_PRE_SOURCE_HEIGHT;
        }
    }
    return false;
}

static media_pre_error_t map_error(device_status_t status)
{
    switch (status) {
    case DEVICE_OK: return MEDIA_PRE_OK;
    case DEVICE_TIMEOUT: return MEDIA_PRE_TIMEOUT;
    case DEVICE_CANCELED: return MEDIA_PRE_CANCELED;
    case DEVICE_LIMIT: return MEDIA_PRE_LIMIT;
    case DEVICE_CONTENT_TYPE: return MEDIA_PRE_TYPE;
    case DEVICE_RESOURCE: return MEDIA_PRE_NO_MEMORY;
    case DEVICE_HTTP_STATUS: case DEVICE_UNAUTHORIZED: case DEVICE_FORBIDDEN:
    case DEVICE_NOT_FOUND: case DEVICE_CONFLICT: case DEVICE_UNAVAILABLE:
        return MEDIA_PRE_HTTP;
    default: return MEDIA_PRE_IO;
    }
}

media_pre_error_t demo_media_https_fetch(const demo_media_https_t *config,
                                       const media_pre_asset_t *asset,
                                       const media_pre_sink_t *sink)
{
    if (!approved(config, asset)) {
        return MEDIA_PRE_NOT_ALLOWED;
    }
    if (!sink || !sink->begin || !sink->write || !sink->check) {
        return MEDIA_PRE_IO;
    }
    const media_pre_key_t *key = &asset->key;
    char url[128];
    const int n = snprintf(url, sizeof(url), "%s/__h12_mock/v1/assets/%" PRIu64 "/%" PRIu32
                           "/%" PRIu32 "/%u", config->origin, key->story_version_id,
                           key->page_number, key->mock_asset_id, (unsigned)key->role);
    if (n <= 0 || (size_t)n >= sizeof(url)) {
        return MEDIA_PRE_NOT_ALLOWED;
    }
    stream_t stream = {.sink = sink};
    uint32_t remaining = 0;
    if (!check(&stream, &remaining)) {
        return stream.error;
    }
    if (!remaining) {
        return MEDIA_PRE_TIMEOUT;
    }
    const device_request_t request = {
        .url = url, .mode = DEVICE_DEMO_HTTPS, .method = DEVICE_GET,
        .kind = DEVICE_STREAM_RESPONSE, .demo_ca = config->ca, .demo_ca_size = config->ca_size,
        .timeout_ms = remaining < DEMO_MEDIA_HTTPS_TIMEOUT_MS ? remaining : DEMO_MEDIA_HTTPS_TIMEOUT_MS,
        .stream = body, .stream_context = &stream, .stream_limit = MEDIA_PRE_JPEG_LIMIT,
        .stream_headers = headers,
    };
    const device_result_t result = device_request(&request, NULL, 0, canceled, &stream);
    const bool current = check(&stream, NULL);
    /* Numeric status/cause are device_status_t; media_error is media_pre_error_t.
     * Do not log the URL, response content, credentials or TLS certificate. */
    printf("[H12 NET] version=%" PRIu64 " page=%" PRIu32 " asset=%" PRIu32
           " status=%d cause=%d http=%u bytes=%zu received=%zu declared=%zu"
           " elapsed_ms=%" PRIu32 " budget_ms=%" PRIu32 " attempts=%u"
           " sdk=%d tls=%d cert_flags=0x%x media_error=%d\n",
           key->story_version_id, key->page_number, key->mock_asset_id,
           (int)result.status, (int)result.cause, result.http_status, result.body_size,
           stream.received, stream.length, result.elapsed_ms, request.timeout_ms,
           result.attempts, result.sdk_error, result.tls_error, (unsigned)result.tls_flags,
           (int)stream.error);
    if (!current) {
        return stream.error;
    }
    if (result.status != DEVICE_OK) {
        /* H08 may map 504 to UNKNOWN even for GET; an HTTP response is still a
         * failed media read, never a reason to replay a request automatically. */
        return result.http_status >= 300 && result.status != DEVICE_LIMIT ?
            MEDIA_PRE_HTTP : map_error(result.status);
    }
    return stream.begun && stream.received == stream.length &&
           result.body_size == stream.length ? MEDIA_PRE_OK : MEDIA_PRE_LENGTH;
}
