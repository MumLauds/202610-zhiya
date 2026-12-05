#include "h11_media.h"

#include <stdio.h>
#include <string.h>

#include "demo_mock.h"
#include "device_session.h"

typedef struct {
    const h11_media_request_t *request;
    const media_pre_sink_t *sink;
    size_t expected;
} transfer_t;

static bool stop(void *context)
{
    const transfer_t *t = context;
    return t->request->canceled(t->request->cancel_context) ||
           t->sink->check(t->sink->context, NULL) != MEDIA_PRE_OK;
}

static device_status_t headers(unsigned status, const char *type, uint64_t length, void *context)
{
    transfer_t *t = context;
    if (stop(t)) {
        return DEVICE_CANCELED;
    }
    if (status != 200 || t->expected) {
        return DEVICE_HTTP_STATUS;
    }
    if (!type || strcmp(type, "image/jpeg")) {
        return DEVICE_CONTENT_TYPE;
    }
    if (!length || length > MEDIA_PRE_JPEG_LIMIT) {
        return length ? DEVICE_LIMIT : DEVICE_HTTP_PROTOCOL;
    }
    if (!t->sink->begin(t->sink->context, status, type, (size_t)length)) {
        return DEVICE_CANCELED;
    }
    t->expected = (size_t)length;
    return DEVICE_OK;
}

static bool chunk(const void *data, size_t bytes, void *context)
{
    const transfer_t *t = context;
    return t->expected && !stop(context) && t->sink->write(t->sink->context, data, bytes);
}

media_pre_error_t h11_media_fetch(const h11_media_request_t *request,
                                 const media_pre_sink_t *sink, bool *unauthorized)
{
    *unauthorized = false;
    const char *const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";
    if (!demo_mock_origin_allowed(request->origin) || !request->ref ||
        !request->ref[0] || strlen(request->ref) > DEVICE_REF_MAX ||
        request->ref[strspn(request->ref, alphabet)]) {
        return MEDIA_PRE_NOT_ALLOWED;
    }
    transfer_t transfer = {.request = request, .sink = sink};
    uint32_t remaining;
    const media_pre_error_t ready = sink->check(sink->context, &remaining);
    if (ready != MEDIA_PRE_OK) {
        return ready;
    }
    if (!remaining || request->canceled(request->cancel_context)) {
        return remaining ? MEDIA_PRE_CANCELED : MEDIA_PRE_TIMEOUT;
    }
    char url[40 + sizeof("/api/v1/devices/me/media/") + DEVICE_REF_MAX];
    const int n = snprintf(url, sizeof(url), "%s/api/v1/devices/me/media/%s", request->origin, request->ref);
    if (n <= 0 || (size_t)n >= sizeof(url)) {
        h11_wipe(url, sizeof(url));
        return MEDIA_PRE_NOT_ALLOWED;
    }
    const device_request_t device = {
        .url = url, .mode = DEVICE_ISOLATED_HTTPS, .method = DEVICE_GET, .kind = DEVICE_STREAM_RESPONSE,
        .bearer = request->bearer, .demo_ca = request->ca, .demo_ca_size = request->ca_size,
        .deadline_ms = request->deadline_ms,
        .timeout_ms = remaining < MEDIA_PRE_MAX_TIMEOUT_MS ? remaining : MEDIA_PRE_MAX_TIMEOUT_MS,
        .stream = chunk, .stream_headers = headers, .stream_context = &transfer, .stream_limit = MEDIA_PRE_JPEG_LIMIT,
    };
    const device_result_t result = device_request(&device, NULL, 0, stop, &transfer);
    h11_wipe(url, sizeof(url));
    const media_pre_error_t current = sink->check(sink->context, NULL);
    if (current != MEDIA_PRE_OK) {
        return current;
    }
    if (request->canceled(request->cancel_context)) {
        return MEDIA_PRE_CANCELED;
    }
    if (result.status == DEVICE_OK) {
        return transfer.expected && result.body_size == transfer.expected ? MEDIA_PRE_OK : MEDIA_PRE_LENGTH;
    }
    *unauthorized = result.status == DEVICE_UNAUTHORIZED;
    switch (result.status) {
    case DEVICE_TIMEOUT: return MEDIA_PRE_TIMEOUT;
    case DEVICE_CANCELED: return MEDIA_PRE_CANCELED;
    case DEVICE_LIMIT: return MEDIA_PRE_LIMIT;
    case DEVICE_CONTENT_TYPE: return MEDIA_PRE_TYPE;
    case DEVICE_HTTP_PROTOCOL: return MEDIA_PRE_LENGTH;
    case DEVICE_RESOURCE: return MEDIA_PRE_NO_MEMORY;
    default: return result.http_status >= 400 ? MEDIA_PRE_HTTP : MEDIA_PRE_IO;
    }
}
