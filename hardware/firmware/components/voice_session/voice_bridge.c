#include "voice_bridge.h"
#include <string.h>

_Static_assert((unsigned)H11_B_ASR == (unsigned)V_ASR &&
               (unsigned)H11_B_ASK == (unsigned)V_ASK &&
               (unsigned)H11_B_TTS == (unsigned)V_TTS, "capability map");

bool voice_bridge_scope(h11_session_t *s, h11_time_t now,
                        uint64_t proven_visit, voice_scope_t *out)
{
    if (!out) return false;
    voice_buffer_erase(out, sizeof(*out));
    if (!s || !proven_visit || !s->simulated_b) return false;
    h11_tick(s, now);
    const h11_assignment_t *a = h11_view(s);
    if (!a || !s->online || !s->foreground || !now.utc_trusted ||
        !s->b_snapshot_serial || now.mono_ms >= s->visible_until ||
        now.utc_ms >= a->expires_utc_ms || s->pending.state != H11_NO_EVENT) return false;
    *out = (voice_scope_t){.generation=s->generation, .session=a->session_id,
        .book=a->book_id, .version=a->version_id, .page=a->page, .visit=proven_visit,
        .revision=a->revision, .capability_revision=s->b_capability.revision,
        .serial=s->b_snapshot_serial, .until_ms=s->visible_until, .caps=s->b_capability.bits};
    return true;
}
esp_err_t voice_bridge_export(void *context, const uint8_t *pcm, size_t bytes, size_t samples)
{
    voice_export_t *export = context;
    if (!export || !export->slot || !export->live || !export->live(export->context)) return ESP_ERR_INVALID_STATE;
    if (!voice_buffer_freeze_recording(export->slot, export->ticket, pcm, bytes, samples)) {
        return ESP_ERR_INVALID_STATE;
    }
    if (!export->live(export->context)) {
        voice_buffer_cancel(export->slot, export->ticket);
        return ESP_ERR_INVALID_STATE;
    }
    return ESP_OK;
}
