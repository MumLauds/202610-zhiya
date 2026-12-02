#include "h11_online.h"

#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

#include "demo_mock.h"
#include "demo_resource_gate.h"
#include "device_session_esp.h"
#include "device_wifi.h"
#include "esp_heap_caps.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

enum { OWNER_IDLE, OWNER_OFFER, OWNER_READY, OWNER_SKIP, OWNER_RESULT };
enum { ACTION_BEGIN = 1, ACTION_NEXT = 2 };
enum { TICK_MS = 20, DISPLAY_REFRESH_BUDGET_MS = 100 };
static atomic_uint phase, input;
static atomic_bool available, selected, wants_network, cancel_request;
static portMUX_TYPE ui_lock = portMUX_INITIALIZER_UNLOCKED;

static h11_session_t session;
static h11_online_view_t published;
static char entered_code[9];
typedef struct { uint64_t generation, revision; } turn_intent_t;
static turn_intent_t requested_turn;

static struct {
    h11_ticket_t ticket;
    char request[H11_EVENT_CAPACITY], bearer[H11_PROOF_CHARS + 1];
    char *response;
    device_result_t result;
} operation;

extern const unsigned char h11_ca_begin[] asm("_binary_h08_demo_ca_pem_start");
extern const unsigned char h11_ca_end[] asm("_binary_h08_demo_ca_pem_end");
static const char origin[] = ZHIYA_H11_LAB_ORIGIN;

static h11_time_t time_now(void)
{
    struct timeval utc = {0};
    const bool timed = gettimeofday(&utc, NULL) == 0 && utc.tv_sec >= 0;
    return (h11_time_t){.mono_ms = (uint64_t)esp_timer_get_time() / 1000,
                        .utc_ms = (uint64_t)utc.tv_sec * 1000 + (uint64_t)utc.tv_usec / 1000,
                        .utc_trusted = timed && device_wifi_clock_ready()};
}

static bool rf_entropy(void *ignored)
{
    (void)ignored;
    /* Wi-Fi is up and the ESP hardware RNG has an active RF entropy source. */
    return device_wifi_online();
}

static bool canceled(void *ignored)
{
    (void)ignored;
    return atomic_load(&cancel_request) || !atomic_load(&selected) || !device_wifi_clock_ready();
}

static void publish(const char *public_pair)
{
    const h11_assignment_t *a = h11_view(&session);
    taskENTER_CRITICAL(&ui_lock);
    h11_wipe(&published, sizeof(published));
    if (!atomic_load(&selected) || (atomic_load(&input) & ACTION_BEGIN)) {
        taskEXIT_CRITICAL(&ui_lock);
        return;
    }
    published.state = session.state;
    published.generation = session.generation;
    if (session.state == H11_WAIT_PARENT || session.state == H11_CLAIMING) {
        strcpy(published.public_pair, public_pair);
    }
    if (a) {
        published.page = a->page;
        published.revision = a->revision;
        published.visible = true;
        published.visible_until = session.visible_until;
        published.expires_utc_ms = a->expires_utc_ms;
        published.writable = h11_can_write(&session);
        strcpy(published.text, a->text);
    }
    taskEXIT_CRITICAL(&ui_lock);
}

void h11_online_view(h11_online_view_t *out)
{
    taskENTER_CRITICAL(&ui_lock);
    *out = published;
    taskEXIT_CRITICAL(&ui_lock);
    /* Independent display guard also covers a coordinator delayed in JSON decoding. */
    const h11_time_t now = time_now();
    if (!atomic_load(&selected) ||
        (out->visible && (!now.utc_trusted || now.mono_ms >= out->visible_until ||
                          out->visible_until - now.mono_ms <= DISPLAY_REFRESH_BUDGET_MS ||
                          now.utc_ms >= out->expires_utc_ms))) {
        h11_wipe(out, sizeof(*out));
        out->state = H11_RECOVERING;
    }
}

void h11_online_enter(void)
{
    taskENTER_CRITICAL(&ui_lock);
    h11_wipe(entered_code, sizeof(entered_code));
    h11_wipe(&published, sizeof(published));
    atomic_store(&cancel_request, true);
    atomic_store(&input, ACTION_BEGIN);
    atomic_store(&selected, true);
    taskEXIT_CRITICAL(&ui_lock);
}

void h11_online_leave(void)
{
    atomic_store(&selected, false);
    atomic_store(&cancel_request, true);
    taskENTER_CRITICAL(&ui_lock);
    h11_wipe(entered_code, sizeof(entered_code));
    h11_wipe(&published, sizeof(published));
    taskEXIT_CRITICAL(&ui_lock);
}

bool h11_online_selected(void) { return atomic_load(&selected); }

void h11_online_next(uint64_t generation, uint64_t revision)
{
    h11_online_view_t view;
    h11_online_view(&view);
    if (view.writable && view.generation == generation && view.revision == revision) {
        taskENTER_CRITICAL(&ui_lock);
        requested_turn = (turn_intent_t){generation, revision};
        atomic_fetch_or(&input, ACTION_NEXT);
        taskEXIT_CRITICAL(&ui_lock);
    }
    h11_wipe(&view, sizeof(view));
}

bool h11_online_claim(const char *code)
{
    if (!code || strlen(code) != 8 || strspn(code, "0123456789") != 8) {
        return false;
    }
    taskENTER_CRITICAL(&ui_lock);
    const bool accepted = atomic_load(&selected) && published.state == H11_WAIT_PARENT && !entered_code[0];
    if (accepted) {
        memcpy(entered_code, code, sizeof(entered_code));
    }
    taskEXIT_CRITICAL(&ui_lock);
    return accepted;
}

static void clear_response(void)
{
    if (operation.response) {
        h11_wipe(operation.response, DEVICE_BODY_MAX + 1);
        free(operation.response);
    }
    h11_wipe(&operation, sizeof(operation));
}

static void finish(h11_time_t now)
{
    const device_result_t result = operation.result;
    char seconds[11];
    const char *retry_after = NULL;
    if (result.has_retry_after) {
        snprintf(seconds, sizeof(seconds), "%" PRIu32, result.retry_after_seconds);
        retry_after = seconds;
    }
    const h11_response_t response = {
        .status = result.contract_complete ? result.http_status : 0,
        .body = operation.response, .length = result.body_size, .retry_after = retry_after,
    };
    switch (operation.ticket.kind) {
    case H11_CLAIM: {
        h11_claim_reply_t reply;
        const bool decoded = response.status == 201 &&
                             h11_decode_claim(operation.response, response.length, &reply);
        h11_finish_claim(&session, now, operation.ticket, response.status, decoded ? &reply : NULL);
        h11_wipe(&reply, sizeof(reply));
        break;
    }
    case H11_ASSIGNMENT:
        h11_finish_assignment(&session, now, operation.ticket, response);
        break;
    case H11_PAGE_WRITE:
        h11_finish_page(&session, now, operation.ticket, response);
        break;
    default:
        break;
    }
    clear_response();
    atomic_store(&phase, OWNER_IDLE);
}

static bool prepare(h11_time_t now, bool turn)
{
    char code[9];
    taskENTER_CRITICAL(&ui_lock);
    memcpy(code, entered_code, sizeof(code));
    h11_wipe(entered_code, sizeof(entered_code));
    taskEXIT_CRITICAL(&ui_lock);
    h11_claim_payload_t claim;
    if (code[0] && h11_prepare_claim(&session, now, code, &operation.ticket, &claim)) {
        snprintf(operation.request, sizeof(operation.request),
                 "{\"deviceId\":\"%s\",\"pairingCode\":\"%s\",\"deviceProof\":\"%s\"}",
                 claim.device_id, claim.code, claim.proof);
    }
    h11_wipe(&claim, sizeof(claim));
    h11_wipe(code, sizeof(code));
    if (operation.ticket.kind == H11_CLAIM) {
        return true;
    }
    if (turn && h11_can_write(&session)) {
        char event_key[45];
        snprintf(event_key, sizeof(event_key), "h11-%" PRIx64 "-%" PRIx64,
                 session.generation, session.sequence + 1);
        h11_prepare_page(&session, now, event_key, &operation.ticket);
    }
    if (operation.ticket.kind == H11_NO_REQUEST &&
        !h11_poll(&session, now, &operation.ticket)) {
        h11_prepare_replay(&session, now, &operation.ticket);
    }
    if (operation.ticket.kind == H11_NO_REQUEST ||
        !h11_copy_bearer(&session, now, operation.ticket, operation.bearer)) {
        return false;
    }
    if (operation.ticket.kind == H11_PAGE_WRITE) {
        strcpy(operation.request, h11_page_body(&session, operation.ticket));
    }
    return true;
}

static bool begin_pair(char pair[H11_PUBLIC_CAPACITY])
{
    uint8_t id_bytes[16];
    if (!rf_entropy(NULL)) {
        return false;
    }
    esp_fill_random(id_bytes, sizeof(id_bytes));
    char id[33];
    for (unsigned i = 0; i < sizeof(id_bytes); ++i) {
        snprintf(id + 2 * i, 3, "%02x", (unsigned)id_bytes[i]);
    }
    h11_wipe(id_bytes, sizeof(id_bytes));
    return h11_begin_pair(&session, id, pair);
}

static void coordinator(void *unused)
{
    (void)unused;
    char pair[H11_PUBLIC_CAPACITY] = "";
    bool begin = false, turn = false;
    turn_intent_t intent = {0};
    for (;;) {
        taskENTER_CRITICAL(&ui_lock);
        const bool foreground = h11_online_selected();
        const unsigned action = atomic_exchange(&input, 0);
        if (action & ACTION_NEXT) {
            intent = requested_turn;
            turn = true;
        }
        taskEXIT_CRITICAL(&ui_lock);
        const h11_time_t now = time_now();
        h11_link(&session, now, device_wifi_online(), foreground);
        if (!foreground || (action & ACTION_BEGIN)) {
            if (session.state != H11_UNPAIRED) {
                h11_reset(&session);
            }
            h11_wipe(pair, sizeof(pair));
            turn = false;
            begin = foreground;
        } else {
            turn = turn && h11_can_write(&session) && intent.generation == session.generation &&
                   intent.revision == session.revision;
        }
        if (h11_take_actions(&session) & H11_CANCEL_REQUEST) {
            atomic_store(&cancel_request, true);
        }
        if (begin && now.utc_trusted) {
            begin = !begin_pair(pair);
        }
        switch (atomic_load(&phase)) {
        case OWNER_RESULT:
            finish(now);
            break;
        case OWNER_OFFER:
            atomic_store(&cancel_request, false);
            if (foreground && now.utc_trusted && prepare(now, turn)) {
                atomic_store(&phase, OWNER_READY);
            } else {
                clear_response();
                atomic_store(&phase, OWNER_SKIP);
            }
            turn = false;
            break;
        default:
            break;
        }
        taskENTER_CRITICAL(&ui_lock);
        const bool has_code = entered_code[0] != 0;
        taskEXIT_CRITICAL(&ui_lock);
        const h11_pending_t *p = &session.pending;
        const bool replay = session.state == H11_READING && p->state == H11_EVENT_UNKNOWN &&
                            p->reconciled && p->replays < H11_REPLAY_MAX &&
                            p->revision == session.revision && p->target == session.view.next_page &&
                            now.mono_ms >= p->retry_at && now.mono_ms >= session.page_retry_at;
        const bool poll = now.mono_ms >= session.next_poll && now.mono_ms >= session.assignment_retry_at;
        const bool due = session.bearer[0] && (poll || replay);
        atomic_store(&wants_network, foreground && now.utc_trusted && (has_code || turn || due));
        if (foreground && h11_online_selected()) {
            publish(pair);
        }
        vTaskDelay(pdMS_TO_TICKS(TICK_MS) + 1);
    }
}

bool h11_online_start(void)
{
    if (!demo_mock_origin_allowed(origin)) {
        return false;
    }
    static h11_esp_entropy_t source = {.entropy_ready = rf_entropy};
    h11_init(&session, h11_esp_crypto(&source));
    const bool started = xTaskCreate(coordinator, "h11_coord", 8192, NULL, 5, NULL) == pdPASS;
    atomic_store(&available, started);
    return started;
}

bool h11_online_available(void) { return atomic_load(&available); }

bool h11_online_owner_step(void)
{
    switch (atomic_load(&phase)) {
    case OWNER_IDLE:
        if (!atomic_load(&wants_network) || !demo_resource_try(DEMO_RESOURCE_NETWORK)) {
            return false;
        }
        atomic_store(&phase, OWNER_OFFER);
        return true;
    case OWNER_OFFER:
        return true;
    case OWNER_SKIP:
        demo_resource_release(DEMO_RESOURCE_NETWORK);
        atomic_store(&phase, OWNER_IDLE);
        return true;
    case OWNER_READY: {
        const h11_kind_t kind = operation.ticket.kind;
        const char *path = kind == H11_CLAIM ? "/api/v1/devices/pairings/claim" :
                           kind == H11_ASSIGNMENT ? "/api/v1/devices/me/assignment" :
                                                   "/api/v1/devices/me/events";
        char url[192];
        snprintf(url, sizeof(url), "%s%s", origin, path);
        const device_request_t request = {
            .url = url, .mode = DEVICE_ISOLATED_HTTPS, .kind = DEVICE_JSON_RESPONSE,
            .method = kind == H11_ASSIGNMENT ? DEVICE_GET : DEVICE_POST,
            .body = operation.request, .body_size = strlen(operation.request),
            .bearer = kind == H11_CLAIM ? NULL : operation.bearer,
            .timeout_ms = H11_REQUEST_MS, .deadline_ms = (int64_t)operation.ticket.deadline_ms,
            .demo_ca = h11_ca_begin, .demo_ca_size = (uintptr_t)h11_ca_end - (uintptr_t)h11_ca_begin,
        };
        if (!canceled(NULL)) {
            operation.response = heap_caps_malloc(DEVICE_BODY_MAX + 1, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
            if (operation.response) {
                operation.result = device_request(&request, operation.response, DEVICE_BODY_MAX, canceled, NULL);
            }
        }
        h11_wipe(operation.request, sizeof(operation.request));
        h11_wipe(operation.bearer, sizeof(operation.bearer));
        demo_resource_release(DEMO_RESOURCE_NETWORK);
        atomic_store(&phase, OWNER_RESULT);
        return true;
    }
    default:
        return false;
    }
}
