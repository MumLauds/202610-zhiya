#include "voice_wire.h"
#include <string.h>

static bool send_body(voice_wire_plan_t *plan, voice_wire_live_fn live,
                      voice_wire_sink_fn sink, void *context)
{
    if (!plan) return false;
    unsigned char staging[512];
    size_t sent = 0;
    bool ok = live && sink && plan->method == DEVICE_POST && plan->bytes &&
              ((plan->kind == VW_ASR && plan->multipart.offset == 0 &&
                plan->bytes == voice_multipart_content_length(&plan->multipart)) ||
               ((plan->kind == VW_ASK || plan->kind == VW_TTS) &&
                plan->bytes < sizeof(plan->json) && plan->json[plan->bytes] == '\0' &&
                strlen(plan->json) == plan->bytes));
    while (ok && sent < plan->bytes) {
        if (!live(context)) { ok = false; break; }
        size_t n = 0;
        if (plan->kind == VW_ASR) {
            if (voice_multipart_read(&plan->multipart, staging, sizeof(staging), &n) != VOICE_MULTIPART_DATA) {
                ok = false; break;
            }
        } else {
            n = plan->bytes - sent;
            if (n > sizeof(staging)) n = sizeof(staging);
            memcpy(staging, plan->json + sent, n);
        }
        if (!n || n > sizeof(staging) || n > plan->bytes - sent || !live(context) ||
            !sink(context, staging, n)) {
            ok = false;
            break;
        }
        sent += n;
        voice_buffer_erase(staging, sizeof(staging));
    }
    ok = ok && sent == plan->bytes && live(context);
    voice_buffer_erase(staging, sizeof(staging));
    return ok;
}

bool voice_wire_send_body(voice_wire_plan_t *plan, voice_wire_live_fn live,
                          voice_wire_sink_fn sink, void *context)
{
    const bool ok = send_body(plan, live, sink, context);
    if (plan) {
        voice_buffer_erase(plan, sizeof(*plan));
    }
    return ok;
}

bool voice_wire_upload(void *source, device_upload_live_cb live,
                       device_upload_write_cb sink, void *io)
{
    voice_wire_plan_t *plan = source;
    if (!plan || plan->kind != VW_ASR) {
        return false;
    }
    const bool ok = send_body(plan, live, sink, io);
    /* Consume the cursor while preserving headers borrowed by device_request. */
    voice_buffer_erase(&plan->multipart, sizeof(plan->multipart));
    return ok;
}
