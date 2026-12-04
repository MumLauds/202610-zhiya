#include "voice_wire.h"
#include <stdio.h>
#include <string.h>

bool voice_wire_request(voice_wire_plan_t *plan, const char *origin, const char *bearer,
                        const unsigned char *ca, size_t ca_size, int64_t deadline_ms,
                        uint32_t timeout_ms, char *url, size_t url_capacity,
                        device_stream_headers_cb headers, device_stream_cb stream, void *stream_context,
                        device_request_t *out)
{
    if (!out) return false;
    *out = (device_request_t){0};
    if (!plan || !origin || !bearer || !ca || !ca_size || !url || !url_capacity ||
        deadline_ms <= 0 || !timeout_ms || timeout_ms > 3000) return false;
    static const char multipart[] = "multipart/form-data; boundary=";
    const bool asr = plan->kind == VW_ASR;
    const bool audio = plan->kind == VW_AUDIO;
    const bool get = plan->kind == VW_RECEIPT || audio;
    if ((unsigned)plan->kind > VW_AUDIO || plan->method != (get ? DEVICE_GET : DEVICE_POST) ||
        (get ? plan->bytes != 0 : !plan->bytes) ||
        (audio ? (!headers || !stream) : (headers || stream || stream_context))) return false;
    if (asr && (strncmp(plan->mime, multipart, sizeof(multipart)-1) ||
                !plan->mime[sizeof(multipart)-1] || plan->multipart.offset ||
                voice_multipart_content_length(&plan->multipart) != plan->bytes)) return false;
    const int n = snprintf(url,url_capacity,"%s%s",origin,plan->path);
    if (n <= 0 || (size_t)n >= url_capacity) {
        voice_buffer_erase(url,url_capacity);
        return false;
    }
    *out = (device_request_t){.url=url,.voice_origin=origin,.mode=DEVICE_ISOLATED_VOICE_HTTPS,
        .method=plan->method,.kind=audio?DEVICE_STREAM_RESPONSE:DEVICE_JSON_RESPONSE,
        .body=get||asr?NULL:plan->json,.body_size=plan->bytes,
        .bearer=bearer,.demo_ca=ca,.demo_ca_size=ca_size,.deadline_ms=deadline_ms,.timeout_ms=timeout_ms,
        .idempotency_key=plan->key[0]?plan->key:NULL,
        .multipart_boundary=asr?plan->mime+sizeof(multipart)-1:NULL,
        .upload=asr?voice_wire_upload:NULL,.upload_context=asr?plan:NULL,
        .stream_headers=headers,.stream=stream,.stream_context=stream_context,
        .stream_limit=audio?VW_AUDIO_MAX:0};
    return true;
}
