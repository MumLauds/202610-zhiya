#include "voice_audio_buffer.h"

#include "board_audio.h"
#include <string.h>

_Static_assert(VOICE_PRE_WAV_HEADER_BYTES == BOARD_AUDIO_WAV_HEADER_BYTES, "WAV header size");

static bool recording_size_valid(size_t samples, size_t pcm_bytes)
{
    return samples >= VOICE_PRE_MIN_RECORD_SAMPLES && samples <= VOICE_PRE_MAX_RECORD_SAMPLES &&
           pcm_bytes == samples * 2U;
}

bool voice_record_wav_header(uint8_t header[VOICE_PRE_WAV_HEADER_BYTES],
                            size_t samples, size_t pcm_bytes)
{
    return recording_size_valid(samples, pcm_bytes) && board_audio_wav_header(header, samples);
}

bool voice_wav_validate(const void *wav, size_t bytes, size_t max_samples,
                        const uint8_t **pcm, size_t *samples)
{
    const uint8_t *input = wav;
    const uint8_t *payload;
    size_t count;
    if (!input || !pcm || !samples || !max_samples || max_samples > BOARD_AUDIO_MAX_SAMPLES ||
        bytes < VOICE_PRE_WAV_HEADER_BYTES || bytes - VOICE_PRE_WAV_HEADER_BYTES > max_samples * 2U ||
        memcmp(input + 12, "fmt ", 4) || memcmp(input + 36, "data", 4) ||
        !board_audio_wav_pcm(input, bytes, &payload, &count) ||
        payload != input + VOICE_PRE_WAV_HEADER_BYTES || bytes - VOICE_PRE_WAV_HEADER_BYTES != count * 2U) {
        return false;
    }
    *pcm = payload;
    *samples = count;
    return true;
}

void voice_buffer_erase(void *data, size_t bytes)
{
    volatile uint8_t *cursor = data;
    while (bytes--) {
        *cursor++ = 0;
    }
}

void voice_buffer_init(voice_buffer_t *slot, void *context,
                       void *(*allocate)(void *, size_t), void (*release)(void *, void *))
{
    *slot = (voice_buffer_t){.context = context, .allocate = allocate, .release = release};
}

static void clear_slot(voice_buffer_t *slot)
{
    if (slot->storage) {
        voice_buffer_erase(slot->storage, slot->bytes);
        slot->release(slot->context, slot->storage);
    }
    slot->storage = NULL;
    slot->bytes = 0;
    slot->state = VOICE_BUFFER_EMPTY;
}

bool voice_buffer_begin(voice_buffer_t *slot, uint64_t ticket, voice_buffer_kind_t kind)
{
    if (slot->state != VOICE_BUFFER_EMPTY || ticket <= slot->ticket || !slot->allocate ||
        !slot->release || (kind != VOICE_BUFFER_RECORDING && kind != VOICE_BUFFER_PLAYBACK)) {
        return false;
    }
    slot->ticket = ticket;
    slot->kind = kind;
    slot->state = VOICE_BUFFER_PENDING;
    return true;
}

static bool pending(const voice_buffer_t *slot, uint64_t ticket, voice_buffer_kind_t kind)
{
    return slot->ticket == ticket && slot->state == VOICE_BUFFER_PENDING && slot->kind == kind;
}

static bool freeze(voice_buffer_t *slot, const void *pcm, size_t bytes)
{
    uint8_t *storage = slot->allocate(slot->context, bytes);
    if (!storage) {
        clear_slot(slot);
        return false;
    }
    memcpy(storage, pcm, bytes);
    slot->storage = storage;
    slot->bytes = bytes;
    slot->state = VOICE_BUFFER_FROZEN;
    return true;
}

bool voice_buffer_freeze_recording(voice_buffer_t *slot, uint64_t ticket,
                                  const void *pcm, size_t bytes, size_t samples)
{
    if (!pending(slot, ticket, VOICE_BUFFER_RECORDING)) {
        return false;
    }
    if (!pcm || !recording_size_valid(samples, bytes)) {
        clear_slot(slot);
        return false;
    }
    return freeze(slot, pcm, bytes);
}

bool voice_buffer_freeze_playback(voice_buffer_t *slot, uint64_t ticket,
                                 const void *wav, size_t bytes, size_t max_samples)
{
    const uint8_t *pcm;
    size_t samples;
    if (!pending(slot, ticket, VOICE_BUFFER_PLAYBACK)) {
        return false;
    }
    if (!voice_wav_validate(wav, bytes, max_samples, &pcm, &samples)) {
        clear_slot(slot);
        return false;
    }
    return freeze(slot, pcm, samples * 2U);
}

uint8_t *voice_buffer_download(voice_buffer_t *slot, uint64_t ticket, size_t bytes, size_t limit)
{
    if (!pending(slot, ticket, VOICE_BUFFER_PLAYBACK) || slot->storage ||
        bytes <= VOICE_PRE_WAV_HEADER_BYTES || bytes > limit) {
        return NULL;
    }
    slot->storage = slot->allocate(slot->context, bytes);
    if (slot->storage) {
        slot->bytes = bytes;
    }
    return slot->storage;
}

bool voice_buffer_finish_download(voice_buffer_t *slot, uint64_t ticket, size_t received,
                                  size_t max_samples, size_t *samples)
{
    const uint8_t *pcm;
    if (!pending(slot, ticket, VOICE_BUFFER_PLAYBACK) || !slot->storage ||
        received != slot->bytes ||
        !voice_wav_validate(slot->storage, received, max_samples, &pcm, samples)) {
        return false;
    }
    slot->bytes = *samples * 2U;
    memmove(slot->storage, pcm, slot->bytes);
    voice_buffer_erase(slot->storage + slot->bytes, VOICE_PRE_WAV_HEADER_BYTES);
    slot->state = VOICE_BUFFER_FROZEN;
    return true;
}

bool voice_buffer_publish(voice_buffer_t *slot, uint64_t ticket)
{
    if (ticket != slot->ticket || slot->state != VOICE_BUFFER_FROZEN) {
        return false;
    }
    slot->state = VOICE_BUFFER_READY;
    return true;
}

bool voice_buffer_borrow(voice_buffer_t *slot, uint64_t ticket, voice_buffer_kind_t kind)
{
    if (ticket != slot->ticket || slot->state != VOICE_BUFFER_READY || kind != slot->kind) {
        return false;
    }
    slot->state = VOICE_BUFFER_BORROWED;
    return true;
}

bool voice_buffer_size(const voice_buffer_t *slot, uint64_t ticket,
                       voice_buffer_kind_t kind, size_t *bytes)
{
    if (!bytes || ticket != slot->ticket || slot->state != VOICE_BUFFER_BORROWED || kind != slot->kind) {
        return false;
    }
    *bytes = slot->bytes;
    return true;
}

bool voice_buffer_read(const voice_buffer_t *slot, uint64_t ticket, size_t offset,
                       void *dest, size_t bytes)
{
    if (ticket != slot->ticket || slot->state != VOICE_BUFFER_BORROWED ||
        !dest || !bytes || offset > slot->bytes || bytes > slot->bytes - offset) {
        return false;
    }
    memcpy(dest, slot->storage + offset, bytes);
    return true;
}

const int16_t *voice_buffer_playback(const voice_buffer_t *slot, uint64_t ticket)
{
    size_t bytes;
    return voice_buffer_size(slot, ticket, VOICE_BUFFER_PLAYBACK, &bytes) ?
           (const int16_t *)slot->storage : NULL;
}

bool voice_buffer_cancel(voice_buffer_t *slot, uint64_t ticket)
{
    if (ticket != slot->ticket || slot->state == VOICE_BUFFER_EMPTY ||
        slot->state == VOICE_BUFFER_CANCELLED) {
        return false;
    }
    if (slot->state == VOICE_BUFFER_BORROWED) {
        slot->state = VOICE_BUFFER_CANCELLED;
    } else {
        clear_slot(slot);
    }
    return true;
}

bool voice_buffer_end(voice_buffer_t *slot, uint64_t ticket)
{
    if (ticket != slot->ticket ||
        (slot->state != VOICE_BUFFER_BORROWED && slot->state != VOICE_BUFFER_CANCELLED)) {
        return false;
    }
    clear_slot(slot);
    return true;
}
