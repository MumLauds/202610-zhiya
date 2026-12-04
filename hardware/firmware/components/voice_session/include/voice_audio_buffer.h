#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* H09 B candidate limits for the host-only PRE recording path. */
#define VOICE_PRE_MIN_RECORD_SAMPLES 8000U
#define VOICE_PRE_MAX_RECORD_SAMPLES 160000U
#define VOICE_PRE_WAV_HEADER_BYTES 44U

bool voice_record_wav_header(uint8_t header[VOICE_PRE_WAV_HEADER_BYTES],
                            size_t samples, size_t pcm_bytes);
/* Exact 44-byte PCM WAV layout. The caller supplies its isolated playback limit. */
bool voice_wav_validate(const void *wav, size_t bytes, size_t max_samples,
                        const uint8_t **pcm, size_t *samples);

typedef enum {
    VOICE_BUFFER_RECORDING,
    VOICE_BUFFER_PLAYBACK,
} voice_buffer_kind_t;

typedef enum {
    VOICE_BUFFER_EMPTY,
    VOICE_BUFFER_PENDING,
    VOICE_BUFFER_FROZEN,
    VOICE_BUFFER_READY,
    VOICE_BUFFER_BORROWED,
    VOICE_BUFFER_CANCELLED,
} voice_buffer_state_t;

typedef struct {
    /* Private state. Keep one instance at a stable address and serialize all calls. */
    uint64_t ticket;
    voice_buffer_state_t state;
    voice_buffer_kind_t kind;
    uint8_t *storage;
    size_t bytes;
    void *context;
    void *(*allocate)(void *context, size_t bytes);
    void (*release)(void *context, void *data);
} voice_buffer_t;

/* Cold init only. Allocator/release are synchronous and must not reenter the slot. */
void voice_buffer_init(voice_buffer_t *slot, void *context,
                       void *(*allocate)(void *, size_t), void (*release)(void *, void *));
/* A ticket increases across operations and pairing generations. Zero is invalid. */
bool voice_buffer_begin(voice_buffer_t *slot, uint64_t ticket, voice_buffer_kind_t kind);
/* The producer keeps its source stable through the copy and erases it separately.
 * A failed freeze for the current reservation retires the ticket. */
bool voice_buffer_freeze_recording(voice_buffer_t *slot, uint64_t ticket,
                                  const void *pcm, size_t bytes, size_t samples);
bool voice_buffer_freeze_playback(voice_buffer_t *slot, uint64_t ticket,
                                 const void *wav, size_t bytes, size_t max_samples);
/* The network owner fills a fixed-size WAV directly in the reserved slot. */
uint8_t *voice_buffer_download(voice_buffer_t *slot, uint64_t ticket, size_t bytes, size_t limit);
bool voice_buffer_finish_download(voice_buffer_t *slot, uint64_t ticket, size_t received,
                                  size_t max_samples, size_t *samples);
/* Publish only after the producer releases its hardware/transport and resource gate. */
bool voice_buffer_publish(voice_buffer_t *slot, uint64_t ticket);
bool voice_buffer_borrow(voice_buffer_t *slot, uint64_t ticket, voice_buffer_kind_t kind);
bool voice_buffer_size(const voice_buffer_t *slot, uint64_t ticket,
                       voice_buffer_kind_t kind, size_t *bytes);
/* Copies an exact slice of PCM. The consumer owns and must erase its staging bytes. */
bool voice_buffer_read(const voice_buffer_t *slot, uint64_t ticket, size_t offset,
                       void *dest, size_t bytes);
/* Read-only PCM loan until the audio worker has joined. */
const int16_t *voice_buffer_playback(const voice_buffer_t *slot, uint64_t ticket);
bool voice_buffer_cancel(voice_buffer_t *slot, uint64_t ticket);
/* Acknowledge after the consumer has stopped and cleared its staging bytes. */
bool voice_buffer_end(voice_buffer_t *slot, uint64_t ticket);
void voice_buffer_erase(void *data, size_t bytes);
