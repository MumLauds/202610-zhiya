#include "device_session_esp.h"
#include "esp_log.h"

#include <string.h>

#define MOCK_ID "h11_mock_device_01"
#define MOCK_UTC UINT64_C(1893456000000)
#define MATCH(s) s, sizeof(s) - 1, NULL
#define ASSIGNMENT(p, r, n, receipt) \
    "{\"data\":{\"deviceId\":\"" MOCK_ID "\",\"readingSessionId\":10,\"storybookId\":20," \
    "\"storyVersionId\":30,\"versionNumber\":1,\"mode\":\"PARENT_CHILD\",\"status\":\"IN_PROGRESS\"," \
    "\"expiresAt\":\"2030-01-01T00:15:00Z\",\"currentPage\":" p ",\"revision\":" r \
    ",\"page\":{\"text\":\"H11-PRE Mock\",\"imageRef\":null,\"defaultNextPageNumber\":" n \
    "},\"capabilities\":{\"ask\":\"UNAVAILABLE\",\"asr\":\"UNAVAILABLE\",\"tts\":\"UNAVAILABLE\"}," \
    "\"capabilityRevision\":0,\"lastDeviceEvent\":" receipt "},\"requestId\":\"h11-mock\"}"

static const char *const TAG = "h11_pre";
static h11_session_t session;
static const char page1[] = ASSIGNMENT("1", "3", "2", "null");
static const char page2[] = ASSIGNMENT("2", "4", "3",
    "{\"clientEventId\":\"demo-turn-1\",\"interactionEventId\":77,\"revision\":4}");
static const char write_ack[] = "{\"data\":{\"interactionEventId\":77,\"revision\":4},\"requestId\":\"h11-mock\"}";
static const char conflict[] =
    "{\"error\":{\"code\":\"SESSION_CONFLICT\",\"message\":\"Mock\",\"retryable\":false},\"requestId\":\"h11-mock\"}";

static h11_time_t mock_time(uint64_t ms)
{
    return (h11_time_t){.mono_ms = ms, .utc_ms = MOCK_UTC + ms, .utc_trusted = true};
}

static bool mock_random(void *ctx, uint8_t out[32])
{
    (void)ctx;
    memset(out, 1, 32);
    return true;
}

static bool run(void)
{
    h11_crypto_t crypto = h11_esp_crypto(NULL);
    crypto.random = mock_random;
    h11_init(&session, crypto);
    h11_link(&session, mock_time(0), true, true);
    char public_pair[H11_PUBLIC_CAPACITY];
    h11_claim_payload_t claim;
    h11_ticket_t ticket;
    if (!h11_begin_pair(&session, MOCK_ID, public_pair) ||
        !h11_prepare_claim(&session, mock_time(0), "00001234", &ticket, &claim)) {
        return false;
    }
    h11_wipe(&claim, sizeof(claim));
    h11_claim_reply_t mock = {MOCK_ID, "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", MOCK_UTC + H11_TOKEN_MS};
    if (!h11_finish_claim(&session, mock_time(1), ticket, 201, &mock) ||
        !h11_poll(&session, mock_time(1), &ticket) ||
        h11_finish_assignment(&session, mock_time(2), ticket, (h11_response_t){200, MATCH(page1)}) != H11_OK ||
        !h11_prepare_page(&session, mock_time(3), "demo-turn-1", &ticket) ||
        h11_finish_page(&session, mock_time(4), ticket, (h11_response_t){201, MATCH(write_ack)}) != H11_CREATED ||
        !h11_poll(&session, mock_time(4), &ticket) ||
        h11_finish_assignment(&session, mock_time(5), ticket, (h11_response_t){200, MATCH(page2)}) != H11_OK ||
        !h11_prepare_page(&session, mock_time(6), "demo-turn-2", &ticket) ||
        h11_finish_page(&session, mock_time(7), ticket, (h11_response_t){409, MATCH(conflict)}) != H11_STATE_CONFLICT ||
        !h11_poll(&session, mock_time(7), &ticket) ||
        h11_finish_assignment(&session, mock_time(8), ticket, (h11_response_t){200, MATCH(page2)}) != H11_OK) {
        return false;
    }
    h11_take_actions(&session);
    h11_revoke(&session);
    const unsigned actions = h11_take_actions(&session);
    return !h11_view(&session) && session.state == H11_REVOKED &&
           (actions & (H11_CLEAR_PRIVATE | H11_STOP_AUDIO | H11_CANCEL_MEDIA)) ==
           (H11_CLEAR_PRIVATE | H11_STOP_AUDIO | H11_CANCEL_MEDIA);
}

void app_main(void)
{
    ESP_LOGI(TAG, "H11-PRE DEMO/Mock only");
    if (run()) {
        ESP_LOGI(TAG, "Mock pairing, snapshot, turn, conflict, revoke and clear: PASS");
    } else {
        ESP_LOGE(TAG, "Mock transition failed");
    }
    h11_reset(&session);
}