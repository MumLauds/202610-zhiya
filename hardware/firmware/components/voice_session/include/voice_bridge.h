#pragma once
#include "device_session.h"
#include "voice_session.h"
#include "voice_audio_buffer.h"
#include "board_audio.h"

/* Host-only B bridge. A scope can only be projected from a fresh accepted
 * simulated B Assignment. The caller must prove visit identity independently
 * (same page number is not proof after a reading revision change). The
 * returned scope is not a transport grant. All calls serialized. */
bool voice_bridge_scope(h11_session_t *reading, h11_time_t now,
                        uint64_t proven_visit, voice_scope_t *out);

/* Worker callback context owned by the audio owner, not privacy coordinator.
 * Slot reserved PENDING before submitting H07 export. No parallel slot access.
 * live is a nonblocking atomic ticket/deadline guard; on failure the worker
 * still erases H07's source. After worker completion, release H07/gate before
 * publishing. A canceled borrowed slot must be reclaimed by its owner. */
typedef struct {
    voice_buffer_t *slot;
    uint64_t ticket;
    bool (*live)(void *context);
    void *context;
} voice_export_t;
esp_err_t voice_bridge_export(void *context, const uint8_t *pcm, size_t bytes, size_t samples);
