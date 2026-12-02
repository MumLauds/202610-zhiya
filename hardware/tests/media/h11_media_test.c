#include "h11_media.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

enum fault { GOOD, WRONG_MIME, NO_LENGTH, TOO_LARGE, TRUNCATED, MISSING, REVOKED, SLOW, LATE };
static enum fault fault;
static unsigned sends;
static size_t received;
static bool canceled;
static uint32_t window = 1300;
static const unsigned char ca[] = "fake-public-ca";
static const char token[] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";
static const char fixture[] = "xyz";

void h11_wipe(void *data, size_t size) { memset(data, 0, size); }

static media_pre_error_t check(void *context, uint32_t *remaining)
{
    (void)context;
    if (remaining) { *remaining = window; }
    return MEDIA_PRE_OK;
}

static bool begin(void *context, unsigned status, const char *type, size_t bytes)
{
    (void)context;
    assert(status == 200 && !strcmp(type, "image/jpeg") && bytes == 3);
    received = 0;
    return true;
}

static bool write_bytes(void *context, const void *data, size_t bytes)
{
    (void)context;
    assert(!memcmp(data, fixture + received, bytes));
    received += bytes;
    return true;
}

static bool is_canceled(void *context) { (void)context; return canceled; }

device_result_t device_request(const device_request_t *request, char *buffer, size_t capacity,
                               device_cancel_cb cancel, void *context)
{
    ++sends;
    assert(!buffer && !capacity && !cancel(context));
    assert(request->mode == DEVICE_ISOLATED_HTTPS && request->method == DEVICE_GET);
    assert(request->kind == DEVICE_STREAM_RESPONSE && request->stream_limit == 65536);
    assert(request->timeout_ms == 1300 && request->deadline_ms == 1400);
    assert(request->demo_ca == ca && request->demo_ca_size == sizeof(ca) && request->bearer == token);
    assert(!strcmp(request->url, "https://192.168.1.2:8443/api/v1/devices/me/media/Current_Visit"));
    if (fault == MISSING) { return (device_result_t){.status = DEVICE_NOT_FOUND, .http_status = 404}; }
    if (fault == REVOKED) { return (device_result_t){.status = DEVICE_UNAUTHORIZED, .http_status = 401}; }
    if (fault == SLOW) { return (device_result_t){.status = DEVICE_TIMEOUT}; }
    const char *type = fault == WRONG_MIME ? "image/webp" : "image/jpeg";
    const size_t length = fault == NO_LENGTH ? 0 : fault == TOO_LARGE ? 65537 : 3;
    const device_status_t status = request->stream_headers(200, type, length, request->stream_context);
    if (status != DEVICE_OK) {
        return (device_result_t){.status = status, .http_status = 200};
    }
    assert(request->stream(fixture, 2, request->stream_context));
    if (fault == TRUNCATED) { return (device_result_t){.status = DEVICE_OK, .body_size = 2}; }
    if (fault == LATE) {
        canceled = true;
        assert(cancel(context) && !request->stream(fixture + 2, 1, request->stream_context));
        return (device_result_t){.status = DEVICE_OK, .body_size = 3};
    }
    assert(request->stream(fixture + 2, 1, request->stream_context));
    return (device_result_t){.status = DEVICE_OK, .body_size = 3};
}

int main(void)
{
    const media_pre_sink_t sink = {.begin = begin, .write = write_bytes, .check = check};
    h11_media_request_t request = {
        .origin = "https://192.168.1.2:8443", .bearer = token, .deadline_ms = 1400,
        .ca = ca, .ca_size = sizeof(ca), .canceled = is_canceled,
    };
    bool revoked;
    const char *const invalid[] = {"", "../old", "https://example.test/path", "a%2Fb", "a?x=1"};
    for (size_t i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i) {
        request.ref = invalid[i];
        assert(h11_media_fetch(&request, &sink, &revoked) == MEDIA_PRE_NOT_ALLOWED && !sends);
    }
    request.ref = "Current_Visit";
    request.origin = "http://192.168.1.2:8443";
    assert(h11_media_fetch(&request, &sink, &revoked) == MEDIA_PRE_NOT_ALLOWED && !sends);
    request.origin = "https://example.test";
    assert(h11_media_fetch(&request, &sink, &revoked) == MEDIA_PRE_NOT_ALLOWED && !sends);
    request.origin = "https://192.168.1.2:8443";
    const media_pre_error_t expected[] = {
        MEDIA_PRE_OK, MEDIA_PRE_TYPE, MEDIA_PRE_LENGTH, MEDIA_PRE_LIMIT, MEDIA_PRE_LENGTH,
        MEDIA_PRE_HTTP, MEDIA_PRE_HTTP, MEDIA_PRE_TIMEOUT, MEDIA_PRE_CANCELED,
    };
    for (fault = GOOD; fault <= LATE; ++fault) {
        assert(h11_media_fetch(&request, &sink, &revoked) == expected[fault]);
        assert(revoked == (fault == REVOKED));
    }
    assert(sends == LATE + 1);
    puts("PASS H11 JPEG adapter fixed HTTPS/Bearer, bounds, 404/401, timeout and late cancellation");
    return 0;
}
