#include "http.h"

#include <stdio.h>
#include <string.h>

enum { HEADER_BYTES_MAX = 8192 };

static unsigned lower_ascii(unsigned ch)
{
    return ch >= 'A' && ch <= 'Z' ? ch + ('a' - 'A') : ch;
}

static bool alnum_ascii(unsigned ch)
{
    return (ch >= '0' && ch <= '9') || (lower_ascii(ch) >= 'a' && lower_ascii(ch) <= 'z');
}

static bool same_ascii(const char *a, const char *b, size_t size)
{
    for (size_t i = 0; i < size; ++i) {
        if (lower_ascii((unsigned char)a[i]) != lower_ascii((unsigned char)b[i]) || !a[i]) {
            return false;
        }
    }
    return true;
}

bool device_header_token(const char *text, size_t limit)
{
    if (!text || !*text) {
        return false;
    }
    for (size_t i = 0; text[i]; ++i) {
        const unsigned char ch = text[i];
        if (i >= limit || (!alnum_ascii(ch) && ch != '.' && ch != '_' && ch != '-')) {
            return false;
        }
    }
    return true;
}

bool device_url(const char *url, device_mode_t mode, device_url_t *out)
{
    struct http_parser_url parsed;
    http_parser_url_init(&parsed);
    if (!url || !out || strlen(url) > 500 || http_parser_parse_url(url, strlen(url), 0, &parsed)) {
        return false;
    }
    const unsigned fields = parsed.field_set;
    if (!(fields & (1U << UF_SCHEMA)) || !(fields & (1U << UF_HOST)) ||
        (fields & ((1U << UF_USERINFO) | (1U << UF_FRAGMENT)))) {
        return false;
    }
    const char *scheme = url + parsed.field_data[UF_SCHEMA].off;
    const size_t scheme_size = parsed.field_data[UF_SCHEMA].len;
    const bool tls = scheme_size == 5 && memcmp(scheme, "https", 5) == 0;
    if ((mode == DEVICE_DEMO_HTTP && (scheme_size != 4 || memcmp(scheme, "http", 4))) ||
        (mode != DEVICE_DEMO_HTTP && !tls)) {
        return false;
    }
    *out = (device_url_t){.tls = tls};
    out->port = fields & (1U << UF_PORT) ? parsed.port : tls ? 443 : 80;
    const size_t host_size = parsed.field_data[UF_HOST].len;
    if (!out->port || !host_size || host_size >= sizeof(out->host)) {
        return false;
    }
    memcpy(out->host, url + parsed.field_data[UF_HOST].off, host_size);
    for (size_t i = 0; i < host_size; ++i) {
        const unsigned char ch = out->host[i];
        if (!alnum_ascii(ch) && ch != '-' && ch != '.') {
            return false;  /* This STA diagnostic uses IPv4 and DNS hostnames. */
        }
    }
    const char *path = fields & (1U << UF_PATH) ? url + parsed.field_data[UF_PATH].off : NULL;
    const char *query = fields & (1U << UF_QUERY) ? url + parsed.field_data[UF_QUERY].off : NULL;
    if ((path && *path != '/') || (path && strlen(path) >= sizeof(out->path))) {
        return false;
    }
    const int length = path ? snprintf(out->path, sizeof(out->path), "%s", path) :
        query ? snprintf(out->path, sizeof(out->path), "/?%s", query) : snprintf(out->path, sizeof(out->path), "/");
    if (length <= 0 || (size_t)length >= sizeof(out->path)) {
        return false;
    }
    for (int i = 0; i < length; ++i) {
        if ((unsigned char)out->path[i] < 0x21 || (unsigned char)out->path[i] >= 0x7f ||
            out->path[i] == '\\') {
            return false;
        }
    }
    return true;
}

static bool voice_segment(const char *s, size_t min, size_t max)
{
    if (!s) return false;
    for (size_t i = 0; i <= max; ++i) {
        unsigned c = (unsigned char)s[i];
        if (!c) return i >= min;
        if (!alnum_ascii(c) && c != '-' && c != '_') return false;
    }
    return false;
}

bool device_voice_request_allowed(const device_request_t *r, const device_url_t *url)
{
    static const char audio[] = "/api/v1/devices/me/media/audio-";
    device_url_t origin;
    if (!r || !url || r->mode != DEVICE_ISOLATED_VOICE_HTTPS ||
        !url->tls || !r->voice_origin || !device_url(r->voice_origin, r->mode, &origin) ||
        strcmp(origin.path, "/") || strcmp(origin.host, url->host) || origin.port != url->port ||
        !r->demo_ca || !r->demo_ca_size || r->mock_scenario || r->deadline_ms <= 0 ||
        !r->timeout_ms || r->timeout_ms > 3000 || !voice_segment(r->bearer, 43, 43) ||
        !strchr("AEIMQUYcgkosw048", r->bearer[42])) return false;
#ifdef ZHIYA_H13_LAB_ORIGIN
    if (strcmp(r->voice_origin, ZHIYA_H13_LAB_ORIGIN)) return false;
#endif
    const bool key = voice_segment(r->idempotency_key, 1, 64);
    const bool no_upload = !r->upload && !r->upload_context && !r->multipart_boundary;
    if (r->method == DEVICE_GET) {
        if (r->body || r->body_size || !no_upload) return false;
        if (r->kind == DEVICE_JSON_RESPONSE)
            return key && !r->stream && !r->stream_headers && !r->stream_limit &&
                (!strcmp(url->path, "/api/v1/devices/me/paid-operations/ask") ||
                 !strcmp(url->path, "/api/v1/devices/me/paid-operations/asr") ||
                 !strcmp(url->path, "/api/v1/devices/me/paid-operations/tts"));
        return r->kind == DEVICE_STREAM_RESPONSE && !r->idempotency_key && r->stream &&
               r->stream_headers && r->stream_limit && r->stream_limit <= 256U * 1024U &&
               !strncmp(url->path, audio, sizeof(audio)-1) &&
               voice_segment(url->path+sizeof(audio)-1, 32, 32);
    }
    if (r->method != DEVICE_POST || r->kind != DEVICE_JSON_RESPONSE ||
        r->stream || r->stream_headers || r->stream_limit || !r->body_size) return false;
    if (!strcmp(url->path, "/api/v1/devices/me/voice/transcriptions"))
        return key && r->upload && r->upload_context && !r->body &&
               voice_segment(r->multipart_boundary, 1, 70) && r->body_size <= 400U * 1024U;
    if (!no_upload || !r->body || r->body_size > DEVICE_WRITE_MAX) return false;
    return (!r->idempotency_key && !strcmp(url->path, "/api/v1/devices/me/questions")) ||
           (key && !strcmp(url->path, "/api/v1/devices/me/voice/syntheses"));
}

static int fail(device_http_t *http, device_status_t status)
{
    http->failure = status;
    return -1;
}

static void read_retry_after(device_result_t *result, const char *value, size_t size, bool contract)
{
    uint32_t seconds = 0;
    for (size_t i = 0; i < size; ++i) {
        if (value[i] < '0' || value[i] > '9') { return; }
        const unsigned digit = (unsigned)(value[i] - '0');
        if (seconds > (UINT32_MAX - digit) / 10) {
            if (!contract) { return; }
            seconds = UINT32_MAX;
        } else {
            seconds = seconds * 10 + digit;
        }
    }
    if (size) {
        result->has_retry_after = true;
        result->retry_after_seconds = seconds;
    }
}

static int save_header(device_http_t *http)
{
    if (!http->writing_value) {
        return 0;
    }
    const char *value = http->value;
    size_t size = http->value_size;
    while (size && (*value == ' ' || *value == '\t')) {
        ++value;
        --size;
    }
    while (size && (value[size - 1] == ' ' || value[size - 1] == '\t')) {
        --size;
    }
    if (strcmp(http->field, "content-type") == 0) {
        if (http->seen_type || size >= sizeof(http->result->content_type)) {
            return fail(http, DEVICE_HTTP_PROTOCOL);
        }
        memcpy(http->result->content_type, value, size);
        http->result->content_type[size] = 0;
        http->seen_type = true;
    } else if (http->stream_headers && strcmp(http->field, "transfer-encoding") == 0) {
        /* The opt-in media gate requires unambiguous fixed-length framing. */
        http->seen_transfer_encoding = true;
    } else if (http->contract && strcmp(http->field, "cache-control") == 0) {
        if (http->no_store || size != sizeof("private, no-store") - 1 ||
            !same_ascii(value, "private, no-store", size)) {
            return fail(http, DEVICE_HTTP_PROTOCOL);
        }
        http->no_store = true;
    } else if (http->contract && http->stream_mode && strcmp(http->field, "x-content-type-options") == 0) {
        if (http->nosniff || size != sizeof("nosniff") - 1 || !same_ascii(value, "nosniff", size)) {
            return fail(http, DEVICE_HTTP_PROTOCOL);
        }
        http->nosniff = true;
    } else if ((http->stream_headers || http->contract) && strcmp(http->field, "content-encoding") == 0) {
        if (http->seen_content_encoding || size != sizeof("identity") - 1 ||
            !same_ascii(value, "identity", size)) {
            return fail(http, DEVICE_HTTP_PROTOCOL);
        }
        http->seen_content_encoding = true;
    } else if (strcmp(http->field, "x-request-id") == 0) {
        if (http->seen_id || size >= sizeof(http->result->request_id)) {
            return fail(http, DEVICE_HTTP_PROTOCOL);
        }
        memcpy(http->result->request_id, value, size);
        http->result->request_id[size] = 0;
        http->seen_id = true;
    } else if (strcmp(http->field, "retry-after") == 0) {
        if (http->seen_retry_after) {
            http->result->has_retry_after = false;
            return fail(http, DEVICE_HTTP_PROTOCOL);
        }
        http->seen_retry_after = true;
        read_retry_after(http->result, value, size, http->contract);
        if (http->contract && (!http->result->has_retry_after || *value < '1' || *value > '9')) {
            return fail(http, DEVICE_HTTP_PROTOCOL);
        }
    }
    http->field_size = http->value_size = 0;
    http->writing_value = false;
    return 0;
}

static int field_cb(http_parser *parser, const char *bytes, size_t size)
{
    device_http_t *http = parser->data;
    if (http->headers_done) {
        return 0;  /* Trailers never replace primary headers. */
    }
    if (save_header(http)) {
        return -1;
    }
    if (size >= sizeof(http->field) - http->field_size ||
        (http->head_size += size + 1) > HEADER_BYTES_MAX) {
        return fail(http, DEVICE_LIMIT);
    }
    for (size_t i = 0; i < size; ++i) {
        http->field[http->field_size++] = (char)lower_ascii((unsigned char)bytes[i]);
    }
    http->field[http->field_size] = 0;
    return 0;
}

static int value_cb(http_parser *parser, const char *bytes, size_t size)
{
    device_http_t *http = parser->data;
    if (http->headers_done) {
        return 0;
    }
    if (size >= sizeof(http->value) - http->value_size ||
        (http->head_size += size + 1) > HEADER_BYTES_MAX) {
        return fail(http, DEVICE_LIMIT);
    }
    memcpy(http->value + http->value_size, bytes, size);
    http->value_size += size;
    http->writing_value = true;
    return 0;
}

static bool json_type(const char *type)
{
    const char expected[] = "application/json";
    const size_t n = sizeof(expected) - 1;
    if (!same_ascii(type, expected, n)) { return false; }
    type += n;
    while (*type == ' ' || *type == '\t') { ++type; }
    return !*type || *type == ';';
}

static int headers_cb(http_parser *parser)
{
    device_http_t *http = parser->data;
    http->result->http_status = parser->status_code;
    if (save_header(http)) {
        return -1;
    }
    const char *contract_mime = http->voice_contract ? "audio/wav" : "image/jpeg";
    const size_t mime_length = strlen(contract_mime);
    if (parser->status_code < 200 || parser->upgrade ||
        (http->contract && (!http->no_store || (parser->status_code >= 300 && parser->status_code < 400) ||
                            (http->stream_mode && parser->status_code == 200 && (!http->nosniff ||
                             strlen(http->result->content_type) != mime_length ||
                             !same_ascii(http->result->content_type, contract_mime, mime_length)))))) {
        return fail(http, DEVICE_HTTP_PROTOCOL);
    }
    if (parser->nread > HEADER_BYTES_MAX) {
        return fail(http, DEVICE_LIMIT);
    }
    if (parser->content_length != UINT64_MAX && parser->content_length > http->limit) {
        return fail(http, DEVICE_LIMIT);
    }
    if (http->stream_mode && (parser->status_code < 200 || parser->status_code >= 300 ||
        json_type(http->result->content_type) || !http->result->content_type[0])) {
        return fail(http, parser->status_code >= 300 ? DEVICE_HTTP_STATUS : DEVICE_CONTENT_TYPE);
    }
    if (http->stream_headers) {
        if (http->seen_transfer_encoding) {
            return fail(http, DEVICE_HTTP_PROTOCOL);
        }
        char normalized[sizeof(http->result->content_type)];
        size_t i = 0;
        for (; http->result->content_type[i]; ++i) {
            normalized[i] = (char)lower_ascii((unsigned char)http->result->content_type[i]);
        }
        normalized[i] = 0;
        const uint64_t length = parser->content_length == UINT64_MAX ? 0 : parser->content_length;
        const device_status_t accepted = http->stream_headers(parser->status_code, normalized,
                                                               length, http->stream_context);
        if (accepted != DEVICE_OK) {
            return fail(http, accepted);
        }
    }
    http->headers_done = true;
    return 0;
}

static int body_cb(http_parser *parser, const char *bytes, size_t size)
{
    device_http_t *http = parser->data;
    if (size > http->limit - http->result->body_size) {
        return fail(http, DEVICE_LIMIT);
    }
    if (http->stream_mode) {
        if (!http->stream(bytes, size, http->stream_context)) {
            return fail(http, DEVICE_CANCELED);
        }
    } else {
        memcpy(http->body + http->result->body_size, bytes, size);
    }
    http->result->body_size += size;
    return 0;
}

static int complete_cb(http_parser *parser)
{
    device_http_t *http = parser->data;
    http->complete = true;
    http_parser_pause(parser, 1);
    return 0;
}

void device_http_init(device_http_t *http, device_result_t *result, char *body, size_t capacity,
                      const device_request_t *request)
{
    *http = (device_http_t){.result = result, .body = body, .limit = capacity,
                            .contract = request->mode == DEVICE_ISOLATED_HTTPS ||
                                        request->mode == DEVICE_ISOLATED_VOICE_HTTPS,
                            .voice_contract = request->mode == DEVICE_ISOLATED_VOICE_HTTPS,
                            .stream_mode = request->kind == DEVICE_STREAM_RESPONSE,
                            .stream = request->stream, .stream_context = request->stream_context,
                            .stream_headers = request->kind == DEVICE_STREAM_RESPONSE ? request->stream_headers : NULL};
    if (http->stream_mode) {
        http->limit = request->stream_limit;
    }
    http_parser_init(&http->parser, HTTP_RESPONSE);
    http->parser.data = http;
}

device_status_t device_http_feed(device_http_t *http, const char *data, size_t size)
{
    const http_parser_settings settings = {
        .on_header_field = field_cb, .on_header_value = value_cb, .on_headers_complete = headers_cb,
        .on_body = body_cb, .on_message_complete = complete_cb,
    };
    const size_t consumed = http_parser_execute(&http->parser, &settings, data, size);
    if (http->failure) {
        return http->failure;
    }
    if (consumed != size || (!http->complete && HTTP_PARSER_ERRNO(&http->parser) != HPE_OK) ||
        (!size && !http->complete)) {
        return DEVICE_HTTP_PROTOCOL;
    }
    return DEVICE_OK;
}

device_status_t device_http_result(device_http_t *http)
{
    if (!http->complete) {
        return DEVICE_HTTP_PROTOCOL;
    }
    const unsigned status = http->result->http_status;
    const bool success = status >= 200 && status < 300;
    if (http->stream_mode) {
        return success ? DEVICE_OK : DEVICE_HTTP_STATUS;
    }
    http->body[http->result->body_size] = 0;
    if (!json_type(http->result->content_type)) {
        return http->contract || success ? DEVICE_CONTENT_TYPE : DEVICE_HTTP_STATUS;
    }
    /* The isolated caller validates the exact DTO. In particular a claim token
     * must not be copied into the generic diagnostic JSON tree. */
    if (http->contract) {
        http->result->contract_complete = true;
        return success ? DEVICE_OK : DEVICE_HTTP_STATUS;
    }
    if (!device_decode_envelope(http->body, http->result->body_size, success, http->result)) {
        return success ? DEVICE_JSON : DEVICE_HTTP_STATUS;
    }
    return success ? DEVICE_OK : DEVICE_HTTP_STATUS;
}

device_result_t device_result_finish(device_result_t result, device_method_t method)
{
    const bool confirmed = result.status == DEVICE_OK ||
        (result.status == DEVICE_HTTP_STATUS && result.error_code[0] &&
         result.http_status >= 400 && result.http_status < 500);
    switch (result.status == DEVICE_HTTP_STATUS ? result.http_status : 0) {
    case 401: result.status = DEVICE_UNAUTHORIZED; break;
    case 403: result.status = DEVICE_FORBIDDEN; break;
    case 404: result.status = DEVICE_NOT_FOUND; break;
    case 409:
        if (strcmp(result.error_code, "SESSION_CONFLICT") == 0) {
            result.status = DEVICE_SESSION_CONFLICT;
        } else if (strcmp(result.error_code, "IDEMPOTENCY_CONFLICT") == 0) {
            result.status = DEVICE_IDEMPOTENCY_CONFLICT;
        } else if (strcmp(result.error_code, "REQUEST_IN_PROGRESS") == 0) {
            result.status = DEVICE_REQUEST_IN_PROGRESS;
        } else {
            result.status = DEVICE_CONFLICT;
        }
        break;
    case 503: result.status = DEVICE_UNAVAILABLE; break;
    case 504: result.status = DEVICE_OUTCOME_UNKNOWN; break;
    default: break;
    }
    result.cause = result.status;
    if (method == DEVICE_POST && result.sent &&
        (!confirmed || strcmp(result.error_code, "REQUEST_OUTCOME_UNKNOWN") == 0)) {
        result.status = DEVICE_OUTCOME_UNKNOWN;
    }
    return result;
}

device_status_t device_gate(bool canceled, bool online, int64_t now, int64_t deadline)
{
    if (canceled) { return DEVICE_CANCELED; }
    if (!online) { return DEVICE_OFFLINE; }
    return now >= deadline ? DEVICE_TIMEOUT : DEVICE_OK;
}

bool device_retry_get(const device_result_t *result, const device_request_t *request,
                      int64_t now, int64_t deadline)
{
    return request->mode != DEVICE_ISOLATED_HTTPS && request->mode != DEVICE_ISOLATED_VOICE_HTTPS &&
           request->method == DEVICE_GET && request->kind == DEVICE_JSON_RESPONSE && result->attempts < 2 &&
           now + DEVICE_RETRY_DELAY_MS < deadline &&
           (result->status == DEVICE_DNS || result->status == DEVICE_CONNECT ||
            result->status == DEVICE_READ || (result->status == DEVICE_UNAVAILABLE && result->retryable));
}

const char *device_status_name(device_status_t status)
{
    static const char *const names[] = {
        "OK", "INVALID", "RESOURCE", "NOT_AUTHORIZED", "OFFLINE", "CLOCK", "DNS", "CONNECT",
        "TLS", "READ", "TIMEOUT", "CANCELED", "LIMIT", "HTTP_PROTOCOL", "CONTENT_TYPE", "JSON",
        "HTTP_STATUS", "UNAUTHORIZED", "FORBIDDEN", "NOT_FOUND", "CONFLICT", "SESSION_CONFLICT",
        "IDEMPOTENCY_CONFLICT", "UNAVAILABLE", "REQUEST_OUTCOME_UNKNOWN", "REQUEST_IN_PROGRESS",
    };
    return (unsigned)status < sizeof(names) / sizeof(names[0]) ? names[status] : "UNKNOWN";
}
