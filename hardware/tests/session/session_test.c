#include "device_session.h"
#include "mbedtls/sha256.h"
#ifdef ZHIYA_H13_BRIDGE_TEST
#include "voice_bridge.h"
#include <stdlib.h>
#endif

#include <assert.h>
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#define DEVICE "demo_installation_01"
#define TOKEN "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
#define COMMITMENT "Yw3NKWbEM2aRElRIu7JbT_QSpJxzLbLIq8G4WBvXEN0"
#define PROOF "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
#define UTC UINT64_C(1893456000000)
#define EXPIRES "2030-01-01T00:15:00Z"

static h11_session_t session;
static h11_ticket_t ticket;
static char wire[2048];

static bool sha(void *ctx, const void *data, size_t size, uint8_t out[32])
{
    (void)ctx;
    return mbedtls_sha256(data, size, out, 0) == 0;
}

static bool synthetic(void *ctx, uint8_t out[32])
{
    (void)ctx;
    for (uint8_t i = 0; i < 32; ++i) {
        out[i] = i;
    }
    return true;
}

static const h11_crypto_t crypto = {synthetic, sha, NULL};

static h11_time_t t(uint64_t ms)
{
    return (h11_time_t){ms, UTC + ms, true};
}

static bool zeroed(const void *address, size_t n)
{
    const unsigned char *bytes = address;
    while (n--) {
        if (*bytes++) {
            return false;
        }
    }
    return true;
}

static h11_response_t reply(unsigned status, const char *body)
{
    return (h11_response_t){status, body, body ? strlen(body) : 0, NULL};
}

static void snapshot_fmt(const char *id, const char *version, const char *page, const char *rev,
                         const char *next, const char *text, const char *image, const char *receipt,
                         const char *ask, const char *expires)
{
    const int count = snprintf(wire, sizeof(wire),
        "{\"data\":{\"deviceId\":\"%s\",\"readingSessionId\":%s,\"storybookId\":20,\"storyVersionId\":%s,"
        "\"versionNumber\":1,\"mode\":\"PARENT_CHILD\",\"status\":\"IN_PROGRESS\",\"expiresAt\":\"%s\","
        "\"currentPage\":%s,\"revision\":%s,\"page\":{\"text\":\"%s\",\"imageRef\":%s,"
        "\"defaultNextPageNumber\":%s},\"capabilities\":{\"ask\":\"%s\",\"asr\":\"UNAVAILABLE\","
        "\"tts\":\"UNAVAILABLE\"},\"capabilityRevision\":0,\"lastDeviceEvent\":%s},\"requestId\":\"demo\"}",
        DEVICE, id, version, expires, page, rev, text, image, next, ask, receipt);
    assert(count > 0 && (size_t)count < sizeof(wire));
}

static void snapshot(const char *page, const char *rev, const char *next, const char *receipt)
{
    snapshot_fmt("10", "30", page, rev, next, "DEMO page", "null", receipt, "UNAVAILABLE", EXPIRES);
}

static h11_result_t receive(uint64_t ms)
{
    return h11_finish_assignment(&session, t(ms), ticket, reply(200, wire));
}

static void auth_mode(uint64_t ttl, bool b)
{
    char public_pair[H11_PUBLIC_CAPACITY];
    h11_claim_payload_t payload;
    if (b) h11_init_simulated_b(&session, crypto);
    else h11_init(&session, crypto);
    h11_link(&session, t(0), true, true);
    assert(h11_begin_pair(&session, DEVICE, public_pair));
    assert(h11_prepare_claim(&session, t(0), "00001234", &ticket, &payload));
    h11_claim_reply_t mock = {DEVICE, TOKEN, UTC + ttl};
    assert(h11_finish_claim(&session, t(0), ticket, 201, &mock));
    assert(zeroed(&mock, sizeof(mock)));
    h11_wipe(&payload, sizeof(payload));
    assert(session.state == H11_AUTHORIZED && !h11_view(&session));
}

static void auth(uint64_t ttl) { auth_mode(ttl, false); }

static void open(uint64_t ttl)
{
    auth(ttl);
    snapshot("1", "3", "2", "null");
    assert(h11_poll(&session, t(0), &ticket));
    assert(receive(10) == H11_OK && h11_view(&session)->page == 1);
    assert(h11_can_write(&session));
    assert(h11_take_actions(&session) & H11_SHOW_SNAPSHOT);
}

static void pairing(void)
{
    char public_pair[H11_PUBLIC_CAPACITY];
    h11_public_pair_t parsed;
    h11_claim_payload_t body;
    h11_init(&session, crypto);
    h11_link(&session, t(0), true, true);
    assert(h11_begin_pair(&session, DEVICE, public_pair));
    assert(h11_parse_pairing(public_pair, strlen(public_pair), crypto, &parsed));
    assert(strcmp(parsed.device_id, DEVICE) == 0 && strcmp(parsed.commitment, COMMITMENT) == 0);
    char *short_code = strrchr(public_pair, ':');
    assert(short_code && strcmp(short_code + 1, parsed.fingerprint) == 0);
    assert(h11_parse_pairing(public_pair, (size_t)(short_code - public_pair), crypto, &parsed));

    const char valid_tail = short_code[-1];
    short_code[-1] = 'x';  /* Base64URL alphabet, with non-zero unused bits. */
    assert(!h11_parse_pairing(public_pair, strlen(public_pair), crypto, &parsed));
    short_code[-1] = valid_tail;
    short_code[1] = short_code[1] == '0' ? '1' : '0';
    assert(!h11_parse_pairing(public_pair, strlen(public_pair), crypto, &parsed));
    public_pair[7] = '2';
    assert(!h11_parse_pairing(public_pair, strlen(public_pair), crypto, &parsed));
    assert(!h11_parse_pairing(DEVICE, strlen(DEVICE), crypto, &parsed));

    assert(!h11_prepare_claim(&session, t(0), "00001a34", &ticket, &body));
    assert(h11_prepare_claim(&session, t(0), "00001234", &ticket, &body));
    assert(!strcmp(body.proof, PROOF) && !strcmp(body.code, "00001234"));
    assert(zeroed(session.secret, sizeof(session.secret)));
    h11_wipe(&body, sizeof(body));
    assert(zeroed(&body, sizeof(body)));
    const h11_ticket_t old = ticket;
    assert(h11_begin_pair(&session, DEVICE, public_pair));
    assert(session.generation != old.generation);
    h11_claim_reply_t mock = {DEVICE, TOKEN, UTC + 1000};
    assert(!h11_finish_claim(&session, t(1), old, 201, &mock));
    assert(zeroed(&mock, sizeof(mock)) && !session.bearer[0] && session.state == H11_WAIT_PARENT);
    assert(h11_prepare_claim(&session, t(2), "00001234", &ticket, &body));
    h11_wipe(&body, sizeof(body));
    h11_tick(&session, t(3002));
    assert(session.state == H11_UNPAIRED);
    assert(!h11_prepare_claim(&session, t(3003), "00001234", &ticket, &body));
}

static void dto_boundary(void)
{
    h11_assignment_t a;
    struct bad {
        const char *id, *rev, *next, *text, *image, *last, *ask, *expiry;
    } cases[] = {
        {"9007199254740992", "3", "2", "ok", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1.00000000000000001", "3", "2", "ok", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1", "-0", "2", "ok", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1", "3e0", "2", "ok", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1", "03", "2", "ok", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1", "3", "1", "ok", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1", "3", "2", "\xC0\xAF", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1", "3", "2", "\\u0000", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1", "3", "2", "\\uD800", "null", "null", "UNAVAILABLE", EXPIRES},
        {"1", "3", "2", "ok", "\"https://example.invalid/img\"", "null", "UNAVAILABLE", EXPIRES},
        {"1", "3", "2", "ok", "\"a%20b\"", "null", "UNAVAILABLE", EXPIRES},
        {"1", "3", "2", "ok", "null", "null", "AVAILABLE", EXPIRES},
        {"1", "3", "2", "ok", "null", "null", "UNAVAILABLE", "2030-02-30T00:15:00Z"},
        {"1", "3", "2", "ok", "null", "null", "UNAVAILABLE", "2030-01-01T00:15:00+01:00"},
        {"1", "3", "2", "ok", "null", "{\"clientEventId\":\"a\",\"interactionEventId\":2,\"revision\":4}",
         "UNAVAILABLE", EXPIRES},
    };
    for (size_t i = 0; i < sizeof(cases) / sizeof(*cases); ++i) {
        const struct bad *c = &cases[i];
        snapshot_fmt(c->id, "30", "1", c->rev, c->next, c->text, c->image, c->last, c->ask, c->expiry);
        assert(!h11_decode_assignment(wire, strlen(wire), &a) && zeroed(&a, sizeof(a)));
    }
    char text_limit[DEVICE_TEXT_MAX + 2];
    memset(text_limit, 'a', sizeof(text_limit));
    text_limit[DEVICE_TEXT_MAX + 1] = 0;
    snapshot_fmt("10", "30", "1", "3", "2", text_limit, "null", "null", "UNAVAILABLE", EXPIRES);
    assert(!h11_decode_assignment(wire, strlen(wire), &a));
    text_limit[DEVICE_TEXT_MAX] = 0;
    snapshot_fmt("9007199254740991", "30", "1", "0", "null", text_limit, "\"page_key-1\"", "null",
                 "UNAVAILABLE", "2030-01-01T00:15:00.123456+00:00");
    assert(h11_decode_assignment(wire, strlen(wire), &a) && a.expires_utc_ms == UTC + 900123 &&
           a.session_id == DEVICE_MAX_ID && a.next_page == 0 && strlen(a.text) == DEVICE_TEXT_MAX);
    snapshot_fmt("10", "30", "1", "3", "2", "", "null", "null", "UNAVAILABLE", EXPIRES);
    assert(h11_decode_assignment(wire, strlen(wire), &a) && a.text[0] == '\0' && a.next_page == 2);
    snapshot("1", "3", "2", "null");

    /* Escaped aliases are duplicates after JSON decoding. */
    char duplicate[sizeof(wire) + sizeof("{\"\\u0072equestId\":\"extra\",")];
    snprintf(duplicate, sizeof(duplicate), "{\"\\u0072equestId\":\"extra\",%s", wire + 1);
    assert(!h11_decode_assignment(duplicate, strlen(duplicate), &a));
    snapshot_fmt("10,\"generation\":8", "30", "1", "3", "2", "ok", "null", "null", "UNAVAILABLE", EXPIRES);
    assert(!h11_decode_assignment(wire, strlen(wire), &a));
}

static void claim_wire(void)
{
    h11_claim_reply_t claim;
    char valid[] = "{\"data\":{\"deviceId\":\"" DEVICE "\",\"accessToken\":\"" TOKEN
                   "\",\"expiresAt\":\"" EXPIRES "\"},\"requestId\":\"demo\"}";
    assert(h11_decode_claim(valid, sizeof(valid) - 1, &claim));
    assert(!strcmp(claim.device_id, DEVICE) && !strcmp(claim.access_token, TOKEN) &&
           claim.expires_utc_ms == UTC + 900000);
    assert(zeroed(valid, sizeof(valid)));
    char invalid[] = "{\"data\":{\"deviceId\":\"" DEVICE "\",\"accessToken\":\"" TOKEN
                     "\",\"expiresAt\":\"" EXPIRES "\",\"extra\":1},\"requestId\":\"demo\"}";
    assert(!h11_decode_claim(invalid, sizeof(invalid) - 1, &claim));
    assert(zeroed(invalid, sizeof(invalid)) && zeroed(&claim, sizeof(claim)));
}

static h11_response_t error(unsigned status, const char *code, bool retry, const char *header)
{
    static char body[256];
    snprintf(body, sizeof(body), "{\"error\":{\"code\":\"%s\",\"message\":\"mock\",\"retryable\":%s},"
             "\"requestId\":\"demo\"}", code, retry ? "true" : "false");
    h11_response_t result = reply(status, body);
    result.retry_after = header;
    return result;
}

static void status_codes(void)
{
    struct example {
        unsigned status;
        const char *code;
        h11_result_t meaning;
        bool retryable;
        const char *header;
    } cases[] = {
        {401, "AUTH_REQUIRED", H11_INVALID_AUTH, false, NULL},
        {403, "FORBIDDEN", H11_FORBIDDEN, false, NULL},
        {404, "RESOURCE_NOT_FOUND", H11_NOT_FOUND, false, NULL},
        {409, "SESSION_CONFLICT", H11_STATE_CONFLICT, false, NULL},
        {409, "IDEMPOTENCY_CONFLICT", H11_KEY_CONFLICT, false, NULL},
        {409, "REQUEST_IN_PROGRESS", H11_IN_PROGRESS, true, "1"},
        {413, "REQUEST_TOO_LARGE", H11_TOO_LARGE, false, NULL},
        {415, "UNSUPPORTED_MEDIA_TYPE", H11_MEDIA_TYPE, false, NULL},
        {422, "VALIDATION_ERROR", H11_INVALID_INPUT, false, NULL},
        {422, "DEVICE_CONTENT_UNSUPPORTED", H11_UNSUPPORTED_CONTENT, false, NULL},
        {429, "RATE_LIMITED", H11_RATE_LIMITED, true, "5"},
        {503, "DEPENDENCY_UNAVAILABLE", H11_DEPENDENCY, true, NULL},
        {504, "REQUEST_OUTCOME_UNKNOWN", H11_UNKNOWN, false, NULL},
        {409, "REQUEST_IN_PROGRESS", H11_BAD_REPLY, true, NULL},
        {429, "RATE_LIMITED", H11_BAD_REPLY, true, "0"},
        {503, "DEPENDENCY_UNAVAILABLE", H11_BAD_REPLY, true, "1.5"},
        {504, "REQUEST_OUTCOME_UNKNOWN", H11_BAD_REPLY, true, NULL},
    };
    uint32_t seconds;
    for (size_t i = 0; i < sizeof(cases) / sizeof(*cases); ++i) {
        assert(h11_classify(error(cases[i].status, cases[i].code, cases[i].retryable, cases[i].header),
                            false, &seconds) == cases[i].meaning);
    }
    assert(h11_classify(reply(201, NULL), false, &seconds) == H11_BAD_REPLY);
    assert(h11_classify(reply(201, NULL), true, &seconds) == H11_CREATED);
    assert(h11_classify(reply(200, NULL), true, &seconds) == H11_OK);
}

static void sync_and_scope(void)
{
    open(900000);
    assert(!h11_poll(&session, t(2999), &ticket));
    assert(h11_poll(&session, t(3000), &ticket));
    h11_ticket_t ignored;
    assert(!h11_poll(&session, t(3000), &ignored));
    snapshot("2", "4", "3", "null");
    assert(receive(3020) == H11_OK && h11_view(&session)->page == 2);
    assert((h11_take_actions(&session) & (H11_STOP_AUDIO | H11_CANCEL_MEDIA)) ==
           (H11_STOP_AUDIO | H11_CANCEL_MEDIA));

    assert(h11_poll(&session, t(6000), &ticket));
    snapshot("1", "3", "2", "null");
    assert(receive(6100) == H11_STATE_CONFLICT);
    assert(h11_view(&session)->page == 2 && session.visible_until == 11000);
    assert(h11_poll(&session, t(9000), &ticket));
    snapshot("3", "4", "null", "null");
    assert(receive(9010) == H11_BAD_REPLY && !h11_view(&session));
    assert(!h11_poll(&session, t(12009), &ticket));
    assert(h11_poll(&session, t(12010), &ticket));
    snapshot("2", "4", "3", "null");
    assert(receive(12020) == H11_OK);

    assert(h11_poll(&session, t(15010), &ticket));
    snapshot_fmt("11", "30", "2", "4", "3", "DEMO page", "null", "null", "UNAVAILABLE", EXPIRES);
    assert(receive(15011) == H11_BAD_REPLY && !h11_view(&session));
    assert(h11_poll(&session, t(18011), &ticket));
    snapshot_fmt("10", "31", "2", "4", "3", "DEMO page", "null", "null", "UNAVAILABLE", EXPIRES);
    assert(receive(18012) == H11_BAD_REPLY && !h11_view(&session));
}

static void deadlines(void)
{
    open(900000);
    /* Network owner occupied until after deadline. No callback or new dispatch. */
    h11_tick(&session, t(7999));
    assert(h11_view(&session));
    h11_tick(&session, t(8000));
    assert(!h11_view(&session) && !h11_can_write(&session) && zeroed(&session.view, sizeof(session.view)));
    const unsigned mask = H11_CLEAR_PRIVATE | H11_CANCEL_MEDIA | H11_STOP_AUDIO | H11_BLOCK_WRITES;
    assert((h11_take_actions(&session) & mask) == mask);
    assert(receive(8001) == H11_BAD_REPLY && !h11_view(&session));
    assert(h11_poll(&session, t(8001), &ticket));
    assert(receive(8002) == H11_OK && h11_view(&session));
    assert(session.visible_until == 16001);

    open(900000);
    assert(h11_prepare_page(&session, t(7900), "last-window", &ticket));
    assert(ticket.deadline_ms == 8000);
    h11_tick(&session, t(8000)); /* No response, even if the HTTPS owner is still working. */
    assert(!h11_view(&session) && session.pending.state == H11_EVENT_UNKNOWN);
    assert(h11_finish_page(&session, t(8001), ticket, reply(201, "{}")) == H11_BAD_REPLY);
    assert(!h11_prepare_page(&session, t(8001), "new-key", &ticket));

    open(1200);
    h11_tick(&session, t(1199));
    assert(h11_view(&session));
    h11_tick(&session, t(1200));
    assert(session.state == H11_EXPIRED && zeroed(session.bearer, sizeof(session.bearer)));
    assert(!h11_poll(&session, t(1201), &ticket));

    open(900000);
    assert(h11_poll(&session, t(3000), &ticket));
    assert(receive(6000) == H11_BAD_REPLY && !h11_view(&session));
    assert(h11_take_actions(&session) & H11_CANCEL_REQUEST);
    assert(!h11_poll(&session, t(8999), &ticket));
    assert(h11_poll(&session, t(9000), &ticket));

    open(900000);
    snapshot_fmt("10", "30", "1", "3", "2", "DEMO page", "null", "null", "UNAVAILABLE",
                 "2030-01-01T00:00:04Z");
    assert(h11_poll(&session, t(3000), &ticket) && receive(3010) == H11_OK);
    assert(session.visible_until == 4000);
    h11_tick(&session, t(4000));
    assert(session.state == H11_EXPIRED && !h11_view(&session));
}

static void reconnect_and_revoke(void)
{
    open(900000);
    assert(h11_poll(&session, t(3000), &ticket));
    const h11_ticket_t old = ticket;
    h11_link(&session, t(3010), false, true);
    assert(!h11_view(&session) && session.state == H11_RECOVERING && session.bearer[0]);
    assert(!h11_prepare_page(&session, t(3011), "mock-page-1", &ticket));
    h11_link(&session, t(3020), true, true);
    assert(h11_poll(&session, t(3020), &ticket));
    assert(h11_finish_assignment(&session, t(3021), old, reply(200, wire)) == H11_BAD_REPLY);
    h11_time_t no_clock = t(3022);
    no_clock.utc_trusted = false;
    assert(h11_finish_assignment(&session, no_clock, ticket, reply(200, wire)) == H11_BAD_REPLY);
    assert(!h11_view(&session) && h11_poll(&session, t(3023), &ticket));
    assert(receive(3030) == H11_OK);
    assert(h11_poll(&session, t(6023), &ticket));
    assert(h11_finish_assignment(&session, t(6024), ticket,
                                 error(401, "AUTH_REQUIRED", false, NULL)) == H11_INVALID_AUTH);
    assert(session.state == H11_REVOKED && !h11_view(&session) &&
           zeroed(session.bearer, sizeof(session.bearer)) && zeroed(&session.pending, sizeof(session.pending)));
    assert(receive(6025) == H11_BAD_REPLY);
}

static void assignment_retry_after(void)
{
    const unsigned hide = H11_CLEAR_PRIVATE | H11_CANCEL_MEDIA | H11_STOP_AUDIO | H11_BLOCK_WRITES;
    open(900000);
    assert(h11_poll(&session, t(3000), &ticket));
    assert(h11_finish_assignment(&session, t(3010), ticket,
                                 error(429, "RATE_LIMITED", true, "5")) == H11_RATE_LIMITED);
    assert(!h11_view(&session) && (h11_take_actions(&session) & hide) == hide);
    assert(!h11_poll(&session, t(3500), &ticket));
    h11_link(&session, t(3501), false, true);
    h11_link(&session, t(3502), true, true);
    assert(!h11_poll(&session, t(3502), &ticket));
    h11_link(&session, t(5000), true, false);
    h11_link(&session, t(5500), true, true);
    assert(!h11_poll(&session, t(5500), &ticket));
    h11_tick(&session, t(8000)); /* Owner has given no further callbacks. */
    assert(!h11_view(&session) && zeroed(&session.view, sizeof(session.view)));
    assert(!h11_prepare_page(&session, t(8000), "forbidden", &ticket));
    h11_time_t utc_jump = t(8009);
    utc_jump.utc_ms += 60000;
    assert(!h11_poll(&session, utc_jump, &ticket));
    assert(h11_poll(&session, t(8010), &ticket) && receive(8011) == H11_OK);

    assert(h11_poll(&session, t(11010), &ticket));
    assert(h11_finish_assignment(&session, t(11020), ticket,
                                 error(503, "DEPENDENCY_UNAVAILABLE", true, "7")) == H11_DEPENDENCY);
    h11_link(&session, t(11021), true, false);
    h11_link(&session, t(11022), true, true);
    assert(!h11_poll(&session, t(18019), &ticket));
    assert(h11_poll(&session, t(18020), &ticket));
    assert(h11_finish_assignment(&session, t(18021), ticket,
                                 error(503, "DEPENDENCY_UNAVAILABLE", true, NULL)) == H11_DEPENDENCY);
    assert(!h11_poll(&session, t(21020), &ticket));
    assert(h11_poll(&session, t(21021), &ticket) && receive(21022) == H11_OK);
    assert(h11_poll(&session, t(24021), &ticket));
    assert(h11_finish_assignment(&session, t(24022), ticket,
                                 error(503, "DEPENDENCY_UNAVAILABLE", true, NULL)) == H11_DEPENDENCY);
    h11_link(&session, t(24023), false, true);
    h11_link(&session, t(24024), true, true);
    assert(h11_poll(&session, t(24024), &ticket));
}

static void retry_after_lifecycle(void)
{
    open(4000);
    assert(h11_poll(&session, t(3000), &ticket));
    assert(h11_finish_assignment(&session, t(3010), ticket,
                                 error(429, "RATE_LIMITED", true, "30")) == H11_RATE_LIMITED);
    h11_tick(&session, t(3999));
    assert(session.bearer[0] && !h11_view(&session));
    h11_tick(&session, t(4000));
    assert(session.state == H11_EXPIRED && zeroed(session.bearer, sizeof(session.bearer)));
    assert(!h11_poll(&session, t(33010), &ticket));

    open(900000);
    assert(h11_poll(&session, t(3000), &ticket));
    const h11_ticket_t previous = ticket;
    assert(h11_finish_assignment(&session, t(3010), ticket,
                                 error(429, "RATE_LIMITED", true, "30")) == H11_RATE_LIMITED);
    h11_revoke(&session);
    h11_link(&session, t(3020), false, true);
    h11_link(&session, t(3030), true, true);
    assert(session.state == H11_REVOKED && !h11_poll(&session, t(3030), &ticket));
    assert(!h11_view(&session) && zeroed(session.bearer, sizeof(session.bearer)));

    char public_pair[H11_PUBLIC_CAPACITY];
    h11_claim_payload_t payload;
    assert(h11_begin_pair(&session, DEVICE, public_pair));
    assert(h11_prepare_claim(&session, t(3040), "00001234", &ticket, &payload));
    h11_wipe(&payload, sizeof(payload));
    h11_claim_reply_t claimed = {DEVICE, TOKEN, UTC + 900000};
    assert(h11_finish_claim(&session, t(3041), ticket, 201, &claimed));
    assert(h11_poll(&session, t(3042), &ticket));
    assert(h11_finish_assignment(&session, t(3043), previous,
                                 error(429, "RATE_LIMITED", true, "30")) == H11_BAD_REPLY);
    assert(receive(3044) == H11_OK);
    assert(h11_poll(&session, t(6042), &ticket));
}

static void retry_after_bounds(void)
{
    open(900000);
    assert(h11_poll(&session, t(3000), &ticket));
    assert(h11_finish_assignment(&session, t(3010), ticket,
                                 error(429, "RATE_LIMITED", true, "429496729600x")) == H11_BAD_REPLY);
    assert(!h11_poll(&session, t(6009), &ticket));
    assert(h11_poll(&session, t(6010), &ticket) && receive(6011) == H11_OK);
    assert(h11_poll(&session, t(9010), &ticket));
    assert(h11_finish_assignment(&session, t(9020), ticket,
                                 error(429, "RATE_LIMITED", true, "429496729600000000000")) == H11_RATE_LIMITED);
    h11_link(&session, t(9021), false, true);
    h11_link(&session, t(9022), true, true);
    assert(!h11_poll(&session, t(899999), &ticket));
    assert(!h11_poll(&session, t(900000), &ticket) && session.state == H11_EXPIRED);

    h11_init(&session, crypto);
    h11_time_t near_end = {UINT64_MAX - 6000, UTC, true};
    char public_pair[H11_PUBLIC_CAPACITY];
    h11_claim_payload_t payload;
    h11_link(&session, near_end, true, true);
    assert(h11_begin_pair(&session, DEVICE, public_pair));
    assert(h11_prepare_claim(&session, near_end, "00001234", &ticket, &payload));
    h11_wipe(&payload, sizeof(payload));
    h11_claim_reply_t claimed = {DEVICE, TOKEN, UTC + 900000};
    assert(h11_finish_claim(&session, near_end, ticket, 201, &claimed));
    assert(h11_poll(&session, near_end, &ticket));
    assert(h11_finish_assignment(&session, near_end, ticket,
                                 error(429, "RATE_LIMITED", true, "4294967295")) == H11_RATE_LIMITED);
    h11_link(&session, near_end, false, true);
    h11_link(&session, near_end, true, true);
    near_end.mono_ms = UINT64_MAX - 3000;
    assert(!h11_poll(&session, near_end, &ticket));
}

static void new_event(uint64_t ms)
{
    assert(h11_prepare_page(&session, t(ms), "mock-page-1", &ticket));
    assert(!h11_can_write(&session));
    const char *body = h11_page_body(&session, ticket);
    assert(body && !strcmp(body, "{\"eventType\":\"PAGE_CHANGED\",\"pageNumber\":2,"
                                "\"expectedRevision\":3,\"clientEventId\":\"mock-page-1\"}"));
    h11_ticket_t ignored;
    assert(!h11_prepare_page(&session, t(ms), "other", &ignored));
}

static const char success[] = "{\"data\":{\"interactionEventId\":77,\"revision\":4},\"requestId\":\"demo\"}";
static const char last[] = "{\"clientEventId\":\"mock-page-1\",\"interactionEventId\":77,\"revision\":4}";

static void event_retry_after(void)
{
    open(900000);
    new_event(100);
    assert(h11_finish_page(&session, t(110), ticket, error(429, "RATE_LIMITED", true, "5")) ==
           H11_RATE_LIMITED);
    assert(h11_poll(&session, t(110), &ticket) && receive(120) == H11_OK);
    h11_link(&session, t(130), false, true);
    h11_link(&session, t(140), true, true);
    assert(h11_poll(&session, t(140), &ticket) && receive(150) == H11_OK);
    assert(!h11_can_write(&session));
    assert(!h11_prepare_page(&session, t(5109), "another", &ticket));
    assert(h11_prepare_page(&session, t(5110), "another", &ticket));

    open(900000);
    new_event(100);
    char old_body[H11_EVENT_CAPACITY];
    strcpy(old_body, h11_page_body(&session, ticket));
    assert(h11_finish_page(&session, t(110), ticket,
                           error(409, "REQUEST_IN_PROGRESS", true, "5")) == H11_IN_PROGRESS);
    assert(h11_poll(&session, t(110), &ticket) && receive(120) == H11_OK);
    assert(!h11_prepare_replay(&session, t(5109), &ticket));
    assert(h11_prepare_replay(&session, t(5110), &ticket));
    assert(!strcmp(h11_page_body(&session, ticket), old_body));
    assert(h11_finish_page(&session, t(5111), ticket, error(429, "RATE_LIMITED", true, "10")) ==
           H11_RATE_LIMITED);
    assert(h11_poll(&session, t(5111), &ticket) && receive(5120) == H11_OK);
    assert(h11_poll(&session, t(10000), &ticket) && receive(10010) == H11_OK);
    assert(h11_poll(&session, t(13000), &ticket) && receive(13010) == H11_OK);
    assert(!h11_prepare_replay(&session, t(15110), &ticket));
    assert(h11_prepare_replay(&session, t(15111), &ticket));
    assert(!strcmp(h11_page_body(&session, ticket), old_body));
    assert(session.pending.replays == H11_REPLAY_MAX);
}

static void write_ack_and_conflict(void)
{
    open(900000);
    new_event(100);
    assert(h11_finish_page(&session, t(110), ticket, reply(201, success)) == H11_CREATED);
    assert(h11_view(&session)->page == 1 && session.revision == 3 && !h11_can_write(&session));
    assert(h11_poll(&session, t(110), &ticket));
    snapshot("2", "4", "null", last);
    assert(receive(120) == H11_OK && h11_view(&session)->page == 2 && !h11_can_write(&session));
    assert(!session.pending.state && !h11_prepare_page(&session, t(121), "another", &ticket));

    open(900000);
    new_event(100);
    assert(h11_finish_page(&session, t(110), ticket, error(409, "SESSION_CONFLICT", false, NULL)) ==
           H11_STATE_CONFLICT);
    assert(!session.pending.state && !h11_view(&session));
    assert(h11_poll(&session, t(110), &ticket));
    snapshot("4", "5", "5", "null");
    assert(receive(120) == H11_OK && h11_can_write(&session));
}

static void unknown_confirmed(void)
{
    open(900000);
    new_event(100);
    assert(h11_finish_page(&session, t(110), ticket, error(504, "REQUEST_OUTCOME_UNKNOWN", false, NULL)) ==
           H11_UNKNOWN);
    assert(session.pending.state == H11_EVENT_UNKNOWN && !h11_view(&session));
    assert(h11_poll(&session, t(110), &ticket));
    snapshot("3", "5", "4", last);
    assert(receive(120) == H11_OK && h11_view(&session)->page == 3);
    assert(!session.pending.state && !h11_prepare_replay(&session, t(3110), &ticket));
}

static void bounded_replay(void)
{
    open(900000);
    new_event(100);
    char old_body[H11_EVENT_CAPACITY];
    strcpy(old_body, h11_page_body(&session, ticket));
    assert(h11_finish_page(&session, t(110), ticket, reply(0, NULL)) == H11_UNREACHABLE);
    assert(!h11_prepare_replay(&session, t(110), &ticket));
    assert(h11_poll(&session, t(110), &ticket) && receive(120) == H11_OK);
    assert(session.pending.state == H11_EVENT_UNKNOWN && !h11_prepare_page(&session, t(121), "different", &ticket));
    assert(!h11_prepare_replay(&session, t(3109), &ticket));
    assert(h11_prepare_replay(&session, t(3110), &ticket));
    assert(!strcmp(h11_page_body(&session, ticket), old_body));
    assert(h11_finish_page(&session, t(3111), ticket, reply(200, success)) == H11_OK);
    assert(h11_view(&session)->page == 1 && h11_poll(&session, t(3111), &ticket));
    snapshot("2", "4", "3", last);
    assert(receive(3112) == H11_OK && session.pending.state == H11_NO_EVENT);

    open(900000);
    new_event(100);
    assert(h11_finish_page(&session, t(110), ticket, reply(0, NULL)) == H11_UNREACHABLE);
    assert(h11_poll(&session, t(110), &ticket) && receive(120) == H11_OK);
    assert(h11_prepare_replay(&session, t(3110), &ticket));
    assert(h11_finish_page(&session, t(3111), ticket, reply(0, NULL)) == H11_UNREACHABLE);
    assert(h11_poll(&session, t(3111), &ticket) && receive(3120) == H11_OK);
    assert(h11_poll(&session, t(6200), &ticket) && receive(6210) == H11_OK);
    assert(h11_prepare_replay(&session, t(9111), &ticket));
    assert(!strcmp(h11_page_body(&session, ticket), old_body));
    assert(h11_finish_page(&session, t(9112), ticket, reply(0, NULL)) == H11_UNREACHABLE);
    assert(h11_poll(&session, t(9112), &ticket) && receive(9120) == H11_OK);
    for (uint64_t ms = 12112; ms <= 21112; ms += 3000) {
        assert(h11_poll(&session, t(ms), &ticket) && receive(ms + 1) == H11_OK);
    }
    assert(h11_view(&session) && session.pending.reconciled);
    assert(!h11_prepare_replay(&session, t(21113), &ticket));
    assert(session.pending.replays == H11_REPLAY_MAX && session.pending.state == H11_EVENT_UNKNOWN);
    h11_reset(&session);
    assert(zeroed(&session.pending, sizeof(session.pending)) && zeroed(session.bearer, sizeof(session.bearer)));
}

static void generation_and_revision(void)
{
    open(900000);
    new_event(100);
    h11_ticket_t old = ticket;
    h11_link(&session, t(101), false, true);
    h11_link(&session, t(102), true, true);
    assert(h11_poll(&session, t(102), &ticket));
    snapshot("3", "4", "4", "null");
    assert(receive(103) == H11_OK);
    assert(!h11_prepare_replay(&session, t(3101), &ticket)); /* Web revision advanced. */
    assert(session.pending.state == H11_EVENT_UNKNOWN);
    char public_pair[H11_PUBLIC_CAPACITY];
    assert(h11_begin_pair(&session, DEVICE, public_pair));
    assert(zeroed(&session.pending, sizeof(session.pending)) && old.generation != session.generation);
    assert(h11_finish_page(&session, t(3102), old, reply(201, success)) == H11_BAD_REPLY);
    char bearer[44];
    memset(bearer, 'a', sizeof(bearer));
    assert(!h11_copy_bearer(&session, t(3103), old, bearer));
    assert(zeroed(bearer, sizeof(bearer)));
}

static void b_wire(const char *ask, unsigned cap_rev)
{
    snapshot_fmt("10","30","1","3","2","DEMO page","null","null",ask,EXPIRES);
    char *at = strstr(wire, "\"capabilityRevision\":0");
    assert(at && cap_rev <= 9);
    at[strlen("\"capabilityRevision\":")] = (char)('0'+cap_rev);
}
static void b_capabilities(void)
{
    h11_assignment_t a;
    h11_b_capability_t cap;
    b_wire("AVAILABLE",0);
    assert(!h11_decode_assignment(wire,strlen(wire),&a));
    assert(h11_decode_assignment_simulated_b(wire,strlen(wire),&a,&cap));
    assert(cap.bits==H11_B_ASK && cap.revision==0);
    b_wire("OTHER",1);
    assert(!h11_decode_assignment_simulated_b(wire,strlen(wire),&a,&cap));
    assert(zeroed(&cap,sizeof(cap)) && zeroed(&a,sizeof(a)));
    auth_mode(900000,true);
    b_wire("AVAILABLE",0);
    assert(h11_poll(&session,t(0),&ticket) && receive(10)==H11_OK);
    assert(session.b_snapshot_serial==1 && session.b_capability.bits==H11_B_ASK);
    h11_take_actions(&session);
    b_wire("UNAVAILABLE",1);
    assert(h11_poll(&session,t(3000),&ticket) && receive(3010)==H11_OK);
    assert(h11_view(&session) && session.revision==3 && session.b_snapshot_serial==2);
    assert(session.b_capability.revision==1 && !session.b_capability.bits);
    assert(h11_take_actions(&session)&H11_STOP_AUDIO);
    b_wire("AVAILABLE",1); /* same version different bits */
    assert(h11_poll(&session,t(6000),&ticket) && receive(6010)==H11_BAD_REPLY);
    assert(!h11_view(&session) && session.b_snapshot_serial==2);
    h11_link(&session,t(6011),false,true);
    h11_link(&session,t(6012),true,true);
    b_wire("AVAILABLE",0); /* rollback even across reconnect */
    assert(h11_poll(&session,t(6012),&ticket) && receive(6013)==H11_BAD_REPLY);
    assert(!h11_view(&session) && session.b_capability.revision==1);
    b_wire("AVAILABLE",2);
    h11_link(&session,t(6014),false,true);
    h11_link(&session,t(6015),true,true);
    assert(h11_poll(&session,t(6015),&ticket) && receive(6016)==H11_OK);
    assert(session.b_snapshot_serial==3 && session.b_capability.revision==2);
    h11_tick(&session,t(14015));
    assert(!h11_view(&session));
    h11_revoke(&session);
    assert(!session.b_capability.bits && session.b_snapshot_serial==3);
}
#ifdef ZHIYA_H13_BRIDGE_TEST
typedef struct { unsigned checks, stop; bool fail; size_t size, freed; } export_test_t;
static bool export_live(void *ctx)
{
    export_test_t *e=ctx;
    return ++e->checks != e->stop;
}
static void *export_alloc(void *ctx,size_t n)
{
    export_test_t *e=ctx;
    e->size=n;
    return e->fail?NULL:malloc(n);
}
static void export_free(void *ctx,void *data)
{
    export_test_t *e=ctx;
    assert(zeroed(data,e->size));
    ++e->freed;
    free(data);
}
static void b_bridge(void)
{
    voice_scope_t scope;
    open(900000);
    assert(!voice_bridge_scope(&session,t(11),1,&scope) && zeroed(&scope,sizeof(scope)));
    auth_mode(900000,true);
    b_wire("AVAILABLE",0);
    assert(h11_poll(&session,t(0),&ticket) && receive(10)==H11_OK);
    assert(!voice_bridge_scope(&session,t(10),0,&scope));
    assert(voice_bridge_scope(&session,t(10),9,&scope));
    assert(scope.caps==V_ASK && scope.serial==1 && scope.until_ms==8000);
    voice_session_t voice;
    voice_init(&voice);
    assert(voice_snapshot(&voice,10,scope));
    assert(!voice_snapshot(&voice,11,scope)); /* cached snapshot cannot refresh */
    b_wire("UNAVAILABLE",1);
    assert(h11_poll(&session,t(3000),&ticket) && receive(3010)==H11_OK);
    assert(voice_bridge_scope(&session,t(3010),9,&scope) && !scope.caps);
    assert(voice_snapshot(&voice,3010,scope) && voice.state==V_DISABLED);
    assert(voice_actions(&voice)&V_CLEAR);
    assert(!voice_bridge_scope(&session,t(11000),9,&scope));
    voice_tick(&voice,11000);
    assert(!voice.authorized);
    export_test_t e={0};
    voice_buffer_t slot;
    static unsigned char pcm[16000];
    memset(pcm,0x5a,sizeof(pcm));
    voice_buffer_init(&slot,&e,export_alloc,export_free);
    voice_export_t capture={&slot,1,export_live,&e};
    assert(voice_buffer_begin(&slot,1,VOICE_BUFFER_RECORDING));
    assert(voice_bridge_export(&capture,pcm,sizeof(pcm),8000)==ESP_OK);
    assert(slot.state==VOICE_BUFFER_FROZEN); /* never publishes while worker owns audio */
    assert(voice_buffer_cancel(&slot,1) && e.freed==1);
    capture.ticket=2;
    e.checks=0; e.stop=2;
    assert(voice_buffer_begin(&slot,2,VOICE_BUFFER_RECORDING));
    assert(voice_bridge_export(&capture,pcm,sizeof(pcm),8000)!=ESP_OK);
    assert(slot.state==VOICE_BUFFER_EMPTY && e.freed==2);
    capture.ticket=3;
    e.checks=0; e.stop=0; e.fail=true;
    assert(voice_buffer_begin(&slot,3,VOICE_BUFFER_RECORDING));
    assert(voice_bridge_export(&capture,pcm,sizeof(pcm),8000)!=ESP_OK);
    assert(slot.state==VOICE_BUFFER_EMPTY);
    voice_buffer_erase(pcm,sizeof(pcm));
}
#endif
int main(void)
{
    const struct { const char *name; void (*run)(void); } tests[] = {
        {"pairing, commitment, zeroization and stale claim", pairing},
        {"strict assignment wire and limits", dto_boundary},
        {"exact claim wire and transient zeroization", claim_wire},
        {"HTTP status and error wire", status_codes},
        {"Web revision, stale/conflicting replies, pinned session/version", sync_and_scope},
        {"independent cutoff, expiry and no late renewal", deadlines},
        {"disconnect, clock loss, fresh recovery and revocation", reconnect_and_revoke},
        {"assignment Retry-After survives link and foreground changes", assignment_retry_after},
        {"Retry-After expiry, revocation and generation isolation", retry_after_lifecycle},
        {"Retry-After integer limits and saturated monotonic time", retry_after_bounds},
        {"event Retry-After scope, same-key reconciliation and replay", event_retry_after},
        {"201 receipt, authoritative page and 409 recovery", write_ack_and_conflict},
        {"504 recovered by authoritative receipt", unknown_confirmed},
        {"same key/body 200, bounded replay and no new-key resend", bounded_replay},
        {"generation and changed-revision isolate pending write", generation_and_revision},
        {"isolated B capability version, default A denial and rollback", b_capabilities},
#ifdef ZHIYA_H13_BRIDGE_TEST
        {"H13 accepted scope, capability revoke and bounded PCM export", b_bridge},
#endif
    };
    for (size_t i = 0; i < sizeof(tests) / sizeof(*tests); ++i) {
        tests[i].run();
        puts(tests[i].name);
    }
    printf("H11-PRE PASS %u scenarios, 0 failures\n", (unsigned)(sizeof(tests) / sizeof(*tests)));
}
