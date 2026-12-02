#pragma once

#include "voice_audio_buffer.h"

#define VOICE_PRE_BOUNDARY_MAX 70U

typedef struct {
    const char *reading_session_id;
    const char *page_number;
    const char *revision;
} voice_multipart_fields_t;

typedef struct {
    /* Private cursor and fixed-size metadata. The slot outlives this cursor. */
    const voice_buffer_t *slot;
    uint64_t ticket;
    size_t offset, total, prefix_bytes, pcm_bytes;
    char prefix[640];
    uint8_t wav[VOICE_PRE_WAV_HEADER_BYTES];
    char suffix[VOICE_PRE_BOUNDARY_MAX + 9U];
} voice_multipart_t;

typedef enum {
    VOICE_MULTIPART_STOPPED, /* unusable cursor/lease or invalid read arguments */
    VOICE_MULTIPART_DATA,
    VOICE_MULTIPART_END,     /* all Content-Length bytes have been read */
} voice_multipart_status_t;

/* Only a published, borrowed recording can be encoded. Fixed field names and a
 * fixed filename. The idempotency key belongs to the caller's HTTP header. */
bool voice_multipart_init(voice_multipart_t *body, const voice_buffer_t *slot,
                          uint64_t ticket, const char *boundary, voice_multipart_fields_t fields);
size_t voice_multipart_content_length(const voice_multipart_t *body);
/* Returns at most capacity bytes and may stop at a section boundary. The owner
 * can abort early by cancelling the lease and ending it after clearing staging. */
voice_multipart_status_t voice_multipart_read(voice_multipart_t *body, void *dest,
                                             size_t capacity, size_t *written);
