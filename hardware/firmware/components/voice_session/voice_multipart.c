#include "voice_multipart.h"

#include <stdio.h>
#include <string.h>

#define MAX_SAFE_ID UINT64_C(9007199254740991)
#define PRE_MULTIPART_MAX (400U * 1024U)

static bool valid_decimal(const char *digits, bool allow_zero)
{
    if (!digits || !*digits || (*digits == '0' && (!allow_zero || digits[1]))) {
        return false;
    }
    uint64_t value = 0;
    for (const char *digit = digits; *digit; ++digit) {
        if (*digit < '0' || *digit > '9' || value > (MAX_SAFE_ID - (unsigned)(*digit - '0')) / 10U) {
            return false;
        }
        value = value * 10U + (unsigned)(*digit - '0');
    }
    return true;
}

static size_t boundary_length(const char *boundary)
{
    if (!boundary) {
        return 0;
    }
    for (size_t i = 0; i <= VOICE_PRE_BOUNDARY_MAX; ++i) {
        const char c = boundary[i];
        if (!c) {
            return i;
        }
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
              (c >= '0' && c <= '9') || c == '-' || c == '_')) {
            break;
        }
    }
    return 0;
}

static bool boundary_is_clear(const voice_multipart_t *body, const char *boundary, size_t length)
{
    char marker[VOICE_PRE_BOUNDARY_MAX + 2U] = {'-', '-'};
    memcpy(marker + 2, boundary, length);
    const size_t marker_bytes = length + 2;
    uint8_t window[256];
    memcpy(window, body->wav, sizeof(body->wav));
    size_t used = sizeof(body->wav);
    size_t offset = 0;
    bool clear = false;
    for (;;) {
        size_t chunk = body->pcm_bytes - offset;
        if (chunk > sizeof(window) - used) {
            chunk = sizeof(window) - used;
        }
        if (!voice_buffer_read(body->slot, body->ticket, offset, window + used, chunk)) {
            break;
        }
        offset += chunk;
        used += chunk;
        size_t i = 0;
        for (; marker_bytes <= used - i; ++i) {
            if (window[i] == '-' && !memcmp(window + i, marker, marker_bytes)) {
                break;
            }
        }
        if (marker_bytes <= used - i) {
            break;
        }
        if (offset == body->pcm_bytes) {
            clear = true;
            break;
        }
        /* Keep only suffixes that could start a crossing match. */
        used -= i;
        memmove(window, window + i, used);
    }
    voice_buffer_erase(window, sizeof(window));
    return clear;
}

bool voice_multipart_init(voice_multipart_t *body, const voice_buffer_t *slot,
                          uint64_t ticket, const char *boundary, voice_multipart_fields_t fields)
{
    *body = (voice_multipart_t){0};
    const size_t boundary_bytes = boundary_length(boundary);
    size_t pcm_bytes;
    if (!boundary_bytes || !valid_decimal(fields.reading_session_id, false) ||
        !valid_decimal(fields.page_number, false) || !valid_decimal(fields.revision, true) ||
        !voice_buffer_size(slot, ticket, VOICE_BUFFER_RECORDING, &pcm_bytes) ||
        !voice_record_wav_header(body->wav, pcm_bytes / 2U, pcm_bytes)) {
        return false;
    }

    body->slot = slot;
    body->ticket = ticket;
    body->pcm_bytes = pcm_bytes;
    if (!boundary_is_clear(body, boundary, boundary_bytes)) {
        return false;
    }

    const int prefix = snprintf(body->prefix, sizeof(body->prefix),
        "--%s\r\nContent-Disposition: form-data; name=\"readingSessionId\"\r\n\r\n%s\r\n"
        "--%s\r\nContent-Disposition: form-data; name=\"pageNumber\"\r\n\r\n%s\r\n"
        "--%s\r\nContent-Disposition: form-data; name=\"revision\"\r\n\r\n%s\r\n"
        "--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"recording.wav\"\r\n"
        "Content-Type: audio/wav\r\n\r\n",
        boundary, fields.reading_session_id, boundary, fields.page_number, boundary, fields.revision, boundary);
    const int suffix = snprintf(body->suffix, sizeof(body->suffix), "\r\n--%s--\r\n", boundary);
    if (prefix < 0 || (size_t)prefix >= sizeof(body->prefix) ||
        suffix < 0 || (size_t)suffix >= sizeof(body->suffix)) {
        return false;
    }
    /* PCM and each metadata section were bounded before this sum. */
    const size_t total = (size_t)prefix + sizeof(body->wav) + pcm_bytes + (size_t)suffix;
    if (total > PRE_MULTIPART_MAX) {
        return false;
    }
    body->prefix_bytes = (size_t)prefix;
    body->total = total;
    return true;
}

size_t voice_multipart_content_length(const voice_multipart_t *body)
{
    return body->total;
}

voice_multipart_status_t voice_multipart_read(voice_multipart_t *body, void *dest,
                                             size_t capacity, size_t *written)
{
    if (!written) {
        return VOICE_MULTIPART_STOPPED;
    }
    *written = 0;
    size_t pcm_bytes;
    if (!body->total || !dest || !capacity ||
        !voice_buffer_size(body->slot, body->ticket, VOICE_BUFFER_RECORDING, &pcm_bytes)) {
        return VOICE_MULTIPART_STOPPED;
    }
    if (body->offset == body->total) {
        return VOICE_MULTIPART_END;
    }
    const size_t offset = body->offset;
    const size_t wav_start = body->prefix_bytes;
    const size_t pcm_start = wav_start + sizeof(body->wav);
    const size_t suffix_start = pcm_start + pcm_bytes;
    size_t chunk;
    const void *source;
    if (offset < wav_start) {
        chunk = wav_start - offset;
        source = body->prefix + offset;
    } else if (offset < pcm_start) {
        chunk = pcm_start - offset;
        source = body->wav + (offset - wav_start);
    } else if (offset < suffix_start) {
        chunk = suffix_start - offset;
        source = NULL;
    } else {
        chunk = body->total - offset;
        source = body->suffix + (offset - suffix_start);
    }
    if (chunk > capacity) {
        chunk = capacity;
    }
    if (source) {
        memcpy(dest, source, chunk);
    } else if (!voice_buffer_read(body->slot, body->ticket, offset - pcm_start, dest, chunk)) {
        return VOICE_MULTIPART_STOPPED;
    }
    body->offset += chunk;
    *written = chunk;
    return VOICE_MULTIPART_DATA;
}
