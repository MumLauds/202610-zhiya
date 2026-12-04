#include "voice_wire.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#define PREFIX "/api/v1/devices/me"
static bool number(uint64_t n, bool zero) { return n <= DEVICE_MAX_ID && (zero || n); }
static bool segment(const char *s, size_t min, size_t max)
{
    if (!s) return false;
    for (size_t i = 0; i <= max; ++i) {
        const unsigned char c = s[i];
        if (!c) return i >= min;
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
    }
    return false;
}
static bool begin(voice_wire_plan_t *p, voice_wire_kind_t kind, device_method_t method,
                  const char *path, const char *key)
{
    if (!p) return false;
    voice_buffer_erase(p, sizeof(*p));
    if (key && !segment(key, 1, 64)) return false;
    p->kind = kind;
    p->method = method;
    strcpy(p->path, path);
    if (key) strcpy(p->key, key);
    return true;
}
static bool bad(voice_wire_plan_t *p)
{
    if (p) voice_buffer_erase(p, sizeof(*p));
    return false;
}
static bool json_done(voice_wire_plan_t *p, int n)
{
    if (n <= 0 || (size_t)n >= sizeof(p->json)) return bad(p);
    strcpy(p->mime, "application/json");
    p->bytes = (size_t)n;
    return true;
}
bool voice_wire_ask(voice_wire_plan_t *p, uint64_t page, uint64_t revision,
                    const char *key, voice_question_t question)
{
    const char *q = question == V_WHAT_HAPPENED ? "这一页发生了什么？" :
                    question == V_WHO ? "故事里有谁？" : NULL;
    if (!q || !number(page, false) || !number(revision, true) || !segment(key, 1, 64) ||
        !begin(p, VW_ASK, DEVICE_POST, PREFIX "/questions", NULL)) return bad(p);
    return json_done(p, snprintf(p->json, sizeof(p->json),
        "{\"pageNumber\":%" PRIu64 ",\"expectedRevision\":%" PRIu64
        ",\"clientEventId\":\"%s\",\"inputText\":\"%s\"}", page, revision, key, q));
}
bool voice_wire_asr(voice_wire_plan_t *p, uint64_t session, uint64_t page,
                    uint64_t revision, const char *key, const char *boundary,
                    const voice_buffer_t *slot, uint64_t capture_ticket)
{
    if (!slot || !number(session, false) || !number(page, false) || !number(revision, true) ||
        !segment(key, 1, 64) || !segment(boundary, 1, VOICE_PRE_BOUNDARY_MAX) ||
        !begin(p, VW_ASR, DEVICE_POST, PREFIX "/voice/transcriptions", key)) return bad(p);
    char s[17], n[17], rev[17];
    snprintf(s, sizeof(s), "%" PRIu64, session);
    snprintf(n, sizeof(n), "%" PRIu64, page);
    snprintf(rev, sizeof(rev), "%" PRIu64, revision);
    const voice_multipart_fields_t fields = {s, n, rev};
    if (!voice_multipart_init(&p->multipart, slot, capture_ticket, boundary, fields)) return bad(p);
    const int len = snprintf(p->mime, sizeof(p->mime), "multipart/form-data; boundary=%s", boundary);
    if (len <= 0 || (size_t)len >= sizeof(p->mime)) return bad(p);
    p->bytes = voice_multipart_content_length(&p->multipart);
    return true;
}
bool voice_wire_tts(voice_wire_plan_t *p, uint64_t session, uint64_t page,
                    uint64_t revision, const char *key)
{
    if (!number(session, false) || !number(page, false) || !number(revision, true) ||
        !segment(key, 1, 64) || !begin(p, VW_TTS, DEVICE_POST, PREFIX "/voice/syntheses", key))
        return bad(p);
    return json_done(p, snprintf(p->json, sizeof(p->json),
        "{\"readingSessionId\":%" PRIu64 ",\"pageNumber\":%" PRIu64 ",\"revision\":%" PRIu64 "}",
        session, page, revision));
}
bool voice_wire_receipt(voice_wire_plan_t *p, voice_wire_kind_t original, const char *key)
{
    const char *path = original == VW_ASK ? PREFIX "/paid-operations/ask" :
                       original == VW_ASR ? PREFIX "/paid-operations/asr" :
                       original == VW_TTS ? PREFIX "/paid-operations/tts" : NULL;
    return path && segment(key, 1, 64) && begin(p, VW_RECEIPT, DEVICE_GET, path, key) ? true : bad(p);
}
bool voice_wire_audio(voice_wire_plan_t *p, const char *relative_path)
{
    static const char prefix[] = PREFIX "/media/audio-";
    if (!relative_path || strncmp(relative_path, prefix, sizeof(prefix) - 1) ||
        !segment(relative_path + sizeof(prefix) - 1, 32, 32)) return bad(p);
    return begin(p, VW_AUDIO, DEVICE_GET, relative_path, NULL);
}
