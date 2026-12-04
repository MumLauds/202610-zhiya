#include "session_internal.h"
#include "device_json.h"

#include <limits.h>
#include <string.h>

#define FIELD(obj, name) cJSON_GetObjectItemCaseSensitive((obj), (name))

static bool shape(const cJSON *obj, int fields)
{
    return cJSON_IsObject(obj) && cJSON_GetArraySize(obj) == fields;
}

static const char *text(const cJSON *obj, const char *key, size_t min, size_t max)
{
    const char *value = cJSON_GetStringValue(FIELD(obj, key));
    if (!value) {
        return NULL;
    }
    size_t length = strlen(value);
    return length >= min && length <= max ? value : NULL;
}

static bool literal(const cJSON *obj, const char *key, const char *value)
{
    const char *actual = cJSON_GetStringValue(FIELD(obj, key));
    return actual && strcmp(actual, value) == 0;
}

static bool id(const cJSON *obj, const char *key, uint64_t *out)
{
    return device_json_integer(obj, key, 1, DEVICE_MAX_ID, out);
}

static bool revision(const cJSON *obj, const char *key, uint64_t *out)
{
    return device_json_integer(obj, key, 0, DEVICE_MAX_ID, out);
}

static int digits(const char *value, size_t length)
{
    int n = 0;
    for (size_t i = 0; i < length; ++i) {
        if (value[i] < '0' || value[i] > '9') {
            return -1;
        }
        n = n * 10 + (value[i] - '0');
    }
    return n;
}

static bool leap(unsigned year)
{
    return year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
}

static unsigned leap_days(unsigned year)
{
    return year / 4 - year / 100 + year / 400;
}

static bool utc_time(const char *value, uint64_t *out)
{
    static const int month_days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (!value || strlen(value) < 20 || value[4] != '-' || value[7] != '-' ||
        value[10] != 'T' || value[13] != ':' || value[16] != ':') {
        return false;
    }
    const int year = digits(value, 4), month = digits(value + 5, 2), day = digits(value + 8, 2);
    const int hour = digits(value + 11, 2), minute = digits(value + 14, 2), second = digits(value + 17, 2);
    if (year < 1970 || month < 1 || month > 12 || day < 1 ||
        day > month_days[month - 1] + (month == 2 && leap(year)) ||
        hour < 0 || hour > 23 || minute < 0 || minute > 59 || second < 0 || second > 59) {
        return false;
    }
    const char *zone = value + 19;
    unsigned ms = 0;
    if (*zone == '.') {
        const char *fraction = ++zone;
        while (*zone >= '0' && *zone <= '9') {
            ++zone;
        }
        if (zone == fraction || zone - fraction > 9) {
            return false;
        }
        /* Round toward expiry rather than granting an extra fractional millisecond. */
        for (int i = 0; i < 3; ++i) {
            ms *= 10;
            if (i < zone - fraction) {
                ms += (unsigned)(fraction[i] - '0');
            }
        }
    }
    if (strcmp(zone, "Z") && strcmp(zone, "+00:00")) {
        return false;
    }
    uint64_t days = (uint64_t)(year - 1970) * 365 + leap_days(year - 1) - leap_days(1969);
    for (int m = 1; m < month; ++m) {
        days += month_days[m - 1] + (m == 2 && leap(year));
    }
    *out = (((days + (unsigned)(day - 1)) * 24 + (unsigned)hour) * 60 * 60 +
            (unsigned)(minute * 60 + second)) * 1000 + ms;
    return true;
}

static const cJSON *envelope(const cJSON *root, const char *key)
{
    const cJSON *data = FIELD(root, key);
    return shape(root, 2) && text(root, "requestId", 1, DEVICE_REQUEST_ID_MAX) &&
           cJSON_IsObject(data) ? data : NULL;
}

static bool read_page(const cJSON *page, h11_assignment_t *out)
{
    const cJSON *image = FIELD(page, "imageRef");
    const char *body = text(page, "text", 0, DEVICE_TEXT_MAX);
    const char *ref = cJSON_GetStringValue(image);
    if (!shape(page, 3) || !body ||
        (!cJSON_IsNull(image) && !h11_segment(ref, 1, DEVICE_REF_MAX)) ||
        (!cJSON_IsNull(FIELD(page, "defaultNextPageNumber")) && !id(page, "defaultNextPageNumber", &out->next_page)) ||
        out->page == out->next_page) {
        return false;
    }
    strcpy(out->text, body);
    if (ref) {
        strcpy(out->image_ref, ref);
    }
    return true;
}

static bool read_last(const cJSON *last, h11_assignment_t *out)
{
    if (cJSON_IsNull(last)) {
        return true;
    }
    const char *key = cJSON_GetStringValue(FIELD(last, "clientEventId"));
    if (!shape(last, 3) || !h11_segment(key, 1, H11_KEY_MAX) ||
        !id(last, "interactionEventId", &out->last_event.interaction_id) ||
        !revision(last, "revision", &out->last_event.revision) || out->last_event.revision > out->revision) {
        return false;
    }
    strcpy(out->last_event.key, key);
    return true;
}

static void wipe_strings(cJSON *node)
{
    for (; node; node = node->next) {
        wipe_strings(node->child);
        if (node->valuestring) {
            h11_wipe(node->valuestring, strlen(node->valuestring));
        }
        if (node->string) {
            h11_wipe(node->string, strlen(node->string));
        }
    }
}

static bool read_capabilities(const cJSON *data, h11_b_capability_t *out)
{
    const cJSON *cap = FIELD(data, "capabilities");
    static const struct { const char *name; unsigned bit; } ops[] = {
        {"asr", H11_B_ASR}, {"ask", H11_B_ASK}, {"tts", H11_B_TTS},
    };
    if (!shape(cap, 3) || !revision(data, "capabilityRevision", &out->revision)) {
        return false;
    }
    for (size_t i = 0; i < sizeof(ops) / sizeof(*ops); ++i) {
        if (literal(cap, ops[i].name, "AVAILABLE")) {
            out->bits |= ops[i].bit;
        } else if (!literal(cap, ops[i].name, "UNAVAILABLE")) {
            return false;
        }
    }
    return true;
}

static bool decode_assignment(const char *body, size_t size, h11_assignment_t *out,
                              h11_b_capability_t *b)
{
    if (b) h11_wipe(b, sizeof(*b));
    if (!out) return false;
    memset(out, 0, sizeof(*out));
    cJSON *root = device_json_parse(body, size);
    const cJSON *data = envelope(root, "data");
    h11_b_capability_t cap = {0};
    const char *device = cJSON_GetStringValue(FIELD(data, "deviceId"));
    const bool ok = shape(data, 14) && h11_segment(device, 16, H11_KEY_MAX) &&
                    id(data, "readingSessionId", &out->session_id) && id(data, "storybookId", &out->book_id) &&
                    id(data, "storyVersionId", &out->version_id) && id(data, "versionNumber", &out->version_number) &&
                    literal(data, "mode", "PARENT_CHILD") && literal(data, "status", "IN_PROGRESS") &&
                    utc_time(text(data, "expiresAt", 20, 36), &out->expires_utc_ms) &&
                    id(data, "currentPage", &out->page) && revision(data, "revision", &out->revision) &&
                    read_page(FIELD(data, "page"), out) && read_last(FIELD(data, "lastDeviceEvent"), out) &&
                    read_capabilities(data, &cap) && (b || (!cap.bits && !cap.revision));
    if (ok) {
        strcpy(out->device_id, device);
        if (b) *b = cap;
    } else {
        h11_wipe(out, sizeof(*out));
    }
    wipe_strings(root);
    cJSON_Delete(root);
    return ok;
}

bool h11_decode_assignment(const char *body, size_t size, h11_assignment_t *out)
{
    return decode_assignment(body, size, out, NULL);
}

bool h11_decode_assignment_simulated_b(const char *body, size_t size,
                                        h11_assignment_t *out, h11_b_capability_t *cap)
{
    if (!cap) {
        if (out) h11_wipe(out, sizeof(*out));
        return false;
    }
    return decode_assignment(body, size, out, cap);
}

bool h11_read_receipt(h11_response_t response, uint64_t *interaction, uint64_t *rev)
{
    cJSON *root = device_json_parse(response.body, response.length);
    const cJSON *data = envelope(root, "data");
    const bool ok = shape(data, 2) && id(data, "interactionEventId", interaction) &&
                    id(data, "revision", rev);
    cJSON_Delete(root);
    return ok;
}

static bool retry_after(const char *header, uint32_t *out)
{
    *out = 0;
    if (!header) {
        return true;
    }
    if (*header < '1' || *header > '9') {
        return false;
    }
    for (; *header; ++header) {
        if (*header < '0' || *header > '9') {
            return false;
        }
        const unsigned d = (unsigned)(*header - '0');
        /* The contract gives no numeric maximum. Saturation still outlasts any token. */
        *out = *out > (UINT32_MAX - d) / 10 ? UINT32_MAX : *out * 10 + d;
    }
    return true;
}

static const struct {
    unsigned status;
    const char *code;
    h11_result_t result;
    bool retriable, retry_required;
} errors[] = {
    {401, "AUTH_REQUIRED", H11_INVALID_AUTH, false, false},
    {403, "FORBIDDEN", H11_FORBIDDEN, false, false},
    {403, "CSRF_INVALID", H11_FORBIDDEN, false, false},
    {403, "REAUTH_REQUIRED", H11_FORBIDDEN, false, false},
    {403, "CAPABILITY_UNAVAILABLE", H11_FORBIDDEN, false, false},
    {404, "RESOURCE_NOT_FOUND", H11_NOT_FOUND, false, false},
    {409, "SESSION_CONFLICT", H11_STATE_CONFLICT, false, false},
    {409, "PAIRING_CONFLICT", H11_STATE_CONFLICT, false, false},
    {409, "PAIRING_ALREADY_ISSUED", H11_STATE_CONFLICT, false, false},
    {409, "IDEMPOTENCY_CONFLICT", H11_KEY_CONFLICT, false, false},
    {409, "REQUEST_IN_PROGRESS", H11_IN_PROGRESS, true, true},
    {413, "REQUEST_TOO_LARGE", H11_TOO_LARGE, false, false},
    {415, "UNSUPPORTED_MEDIA_TYPE", H11_MEDIA_TYPE, false, false},
    {422, "VALIDATION_ERROR", H11_INVALID_INPUT, false, false},
    {422, "DEVICE_CONTENT_UNSUPPORTED", H11_UNSUPPORTED_CONTENT, false, false},
    {429, "RATE_LIMITED", H11_RATE_LIMITED, true, true},
    {503, "DEPENDENCY_UNAVAILABLE", H11_DEPENDENCY, true, false},
    {504, "REQUEST_OUTCOME_UNKNOWN", H11_UNKNOWN, false, false},
};

h11_result_t h11_classify(h11_response_t response, bool write, uint32_t *retry_seconds)
{
    *retry_seconds = 0;
    switch (response.status) {
    case 0: return H11_UNREACHABLE;
    case 200: return H11_OK;
    case 201: return write ? H11_CREATED : H11_BAD_REPLY;
    default: break;
    }
    cJSON *root = device_json_parse(response.body, response.length);
    const cJSON *error = envelope(root, "error");
    const cJSON *retryable = FIELD(error, "retryable");
    const char *code = text(error, "code", 1, 64);
    h11_result_t result = H11_BAD_REPLY;
    if (shape(error, 3) && code && text(error, "message", 1, DEVICE_ERROR_MAX) &&
        cJSON_IsBool(retryable) && retry_after(response.retry_after, retry_seconds)) {
        for (size_t i = 0; i < sizeof(errors) / sizeof(*errors); ++i) {
            const bool allowed = errors[i].retriable && (errors[i].status != 503 || !write);
            if (response.status == errors[i].status && !strcmp(code, errors[i].code) &&
                cJSON_IsTrue(retryable) == allowed && (!errors[i].retry_required || *retry_seconds)) {
                result = errors[i].result;
                break;
            }
        }
    }
    cJSON_Delete(root);
    return result;
}

/* Claim JSON is mutable scratch. Redact the credential before cJSON allocates any
 * strings, and erase the entire original response on all exits. The device API
 * serializes the token field and value as literal ASCII with no escapes. */
static bool redact_claim(char *body, size_t size, char token[44])
{
    size_t i = 0;
    bool found = false;
    while (i < size) {
        if (body[i++] != '"') {
            continue;
        }
        const size_t start = i;
        while (i < size && body[i] != '"') {
            if (body[i++] == '\\' && i < size) {
                ++i;
            }
        }
        if (i == size) { return false; }
        const bool token_field = i - start == 11 && !memcmp(body + start, "accessToken", 11);
        ++i;
        if (!token_field) { continue; }
        while (i < size && strchr(" \t\r\n", body[i]) && body[i]) { ++i; }
        if (i == size || body[i] != ':') { continue; }
        ++i;
        while (i < size && strchr(" \t\r\n", body[i]) && body[i]) { ++i; }
        if (found || size - i < 45 || body[i] != '"' || body[i + 44] != '"') {
            return false;
        }
        memcpy(token, body + i + 1, 43);
        token[43] = 0;
        if (!h11_canonical32(token)) { return false; }
        memset(body + i + 1, 'A', 43);
        i += 45;
        found = true;
    }
    return found;
}

bool h11_decode_claim(char *body, size_t size, h11_claim_reply_t *out)
{
    if (out) { h11_wipe(out, sizeof(*out)); }
    if (!body) { return false; }
    char token[44] = "";
    cJSON *root = out && size && size <= DEVICE_BODY_MAX && redact_claim(body, size, token) ?
                  device_json_parse(body, size) : NULL;
    const cJSON *data = envelope(root, "data");
    const char *id_value = cJSON_GetStringValue(FIELD(data, "deviceId"));
    const bool ok = shape(data, 3) && h11_segment(id_value, 16, H11_KEY_MAX) &&
                    literal(data, "accessToken", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA") &&
                    utc_time(text(data, "expiresAt", 20, 36), &out->expires_utc_ms);
    if (ok) {
        strcpy(out->device_id, id_value);
        memcpy(out->access_token, token, sizeof(token));
    }
    h11_wipe(token, sizeof(token));
    h11_wipe(body, size);
    wipe_strings(root);
    cJSON_Delete(root);
    return ok;
}
