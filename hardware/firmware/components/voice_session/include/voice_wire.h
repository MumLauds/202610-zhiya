#pragma once
#include "voice_session.h"
#include "voice_multipart.h"
#include "device_api.h"

/* B6a host-only candidate. No credentials, transport registration or authority
 * decisions. The coordinator must check its live ticket/scope before sending
 * any bytes and again before publishing any decoded result. */
typedef enum { VW_ASK, VW_ASR, VW_TTS, VW_RECEIPT, VW_AUDIO } voice_wire_kind_t;
enum { VW_TEXT_MAX = 768, VW_AUDIO_MAX = 256 * 1024 };
typedef struct {
    voice_wire_kind_t kind;
    device_method_t method;
    char path[sizeof("/api/v1/devices/me/media/audio-") + 32];
    char key[65]; /* Header only for ASR/TTS/receipt. ASK key is in JSON. */
    char mime[128], json[384];
    size_t bytes;
    voice_multipart_t multipart;
} voice_wire_plan_t;
typedef enum { VW_NO_RESULT, VW_RESULT, VW_FAILED } voice_wire_receipt_t;
typedef enum { VW_GENERATED, VW_FALLBACK, VW_BLOCKED } voice_wire_answer_t;
typedef struct {
    voice_wire_receipt_t receipt;
    voice_wire_answer_t answer;
    uint64_t event, revision, expires_utc_ms;
    bool reliable;
    voice_question_t question;
    char text[VW_TEXT_MAX + 1];
    char audio_path[sizeof("/api/v1/devices/me/media/audio-") + 32];
} voice_wire_reply_t;

/* Only the two existing B6a questions; natural language expansion needs a
 * separately approved backend contract. TTS B6a only accepts current page. */
bool voice_wire_ask(voice_wire_plan_t *p, uint64_t page, uint64_t revision,
                    const char *key, voice_question_t question);
bool voice_wire_asr(voice_wire_plan_t *p, uint64_t session, uint64_t page,
                    uint64_t revision, const char *key, const char *boundary,
                    const voice_buffer_t *slot, uint64_t capture_ticket);
bool voice_wire_tts(voice_wire_plan_t *p, uint64_t session, uint64_t page,
                    uint64_t revision, const char *key);
bool voice_wire_receipt(voice_wire_plan_t *p, voice_wire_kind_t original, const char *key);
bool voice_wire_audio(voice_wire_plan_t *p, const char *relative_path);
/* Read-only parsing of a complete successful response. For receipt pass the
 * original operation and receipt=true. No HTTP failure proves no charge.
 * The caller owns and erases body; output is erased on any failure. */
bool voice_wire_decode(voice_wire_reply_t *out, voice_wire_kind_t original, bool receipt,
                       unsigned http_status, const char *body, size_t size);

/* One-shot body pump for the sole network owner. The caller must have already
 * reserved the live ticket, validated headers/origin, and serialized slot
 * ownership. live() must be a bounded cancellation/deadline check, including
 * inside sink's TLS writes. sink either consumes the full slice or fails;
 * no retry/rewind is provided. The plan is erased on all exits, but the
 * caller still owns the slot and must end it after owner quiescence. */
typedef bool (*voice_wire_live_fn)(void *context);
typedef bool (*voice_wire_sink_fn)(void *context, const void *bytes, size_t size);
bool voice_wire_send_body(voice_wire_plan_t *plan, voice_wire_live_fn live,
                          voice_wire_sink_fn sink, void *context);

/* Adapter for device_request's upload callback. The plan must remain owned
 * by that request until it returns; no caller reuses the plan on failure. */
bool voice_wire_upload(void *source, device_upload_live_cb live,
                       device_upload_write_cb sink, void *io);

/* Construct a borrowed H08 request descriptor, not a transport authorization.
 * origin is the fixed trusted lab origin, never returned by the backend.
 * plan, url, bearer, CA and stream context remain alive through device_request.
 * Caller checks an active voice ticket before calling device_request with its
 * independent cancellation callback and clears plan/url on every exit. */
bool voice_wire_request(voice_wire_plan_t *plan, const char *origin, const char *bearer,
                        const unsigned char *ca, size_t ca_size, int64_t deadline_ms,
                        uint32_t timeout_ms, char *url, size_t url_capacity,
                        device_stream_headers_cb headers, device_stream_cb stream, void *stream_context,
                        device_request_t *out);
