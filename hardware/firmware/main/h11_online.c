#include "h11_online.h"

#include <inttypes.h>
#include <limits.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

#include "demo_mock.h"
#include "demo_resource_gate.h"
#include "device_session_esp.h"
#include "device_wifi.h"
#include "h11_media.h"
#include "esp_heap_caps.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

enum { OWNER_IDLE, OWNER_OFFER, OWNER_READY, OWNER_SKIP, OWNER_RESULT };
enum { ACTION_REPAIR = 1, ACTION_NEXT = 2 };
enum { TICK_MS = 20, DISPLAY_REFRESH_BUDGET_MS = 100, MEDIA_MIN_WINDOW_MS = 350 };
static atomic_uint phase, input, selection_epoch, view_epoch;
static atomic_bool available, selected, wants_network, cancel_request;
static portMUX_TYPE ui_lock = portMUX_INITIALIZER_UNLOCKED;
static portMUX_TYPE media_lock = portMUX_INITIALIZER_UNLOCKED;
static atomic_uint displayed_visit;
static atomic_bool reclaim_media, cancel_picture;
static media_pre_t *media;
static unsigned image_visit, last_visit;
static bool image_attempted;
/* One immutable job kind in the H12 cache. Authorization is carried by the
 * coordinator's visit token and operation, never by this catalog entry. */
static const media_pre_asset_t current_image = {.key = {1, 1, 1, MEDIA_PRE_PAGE}};

static h11_session_t session;
static h11_online_view_t published;
static h11_online_timing_t timing;
static char entered_code[9];
typedef struct { uint64_t generation, revision; } turn_intent_t;
static turn_intent_t requested_turn;

static struct {
    h11_ticket_t ticket;
    unsigned epoch;
    unsigned image_visit;
    uint64_t image_deadline;
    bool image_unauthorized;
    char image_ref[DEVICE_REF_MAX + 1];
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
    return atomic_load(&cancel_request) || operation.epoch != atomic_load(&selection_epoch) ||
           !atomic_load(&selected) || !device_wifi_clock_ready();
}

static bool image_canceled(void *ignored)
{
    return canceled(ignored) || atomic_load(&cancel_picture) ||
           atomic_load(&displayed_visit) != operation.image_visit;
}

static uint64_t media_now(void *context)
{
    (void)context;
    return (uint64_t)esp_timer_get_time() / 1000;
}

static void lock_media(void *context) { (void)context; taskENTER_CRITICAL(&media_lock); }
static void unlock_media(void *context) { (void)context; taskEXIT_CRITICAL(&media_lock); }
static void wake_media(void *context) { (void)context; atomic_store(&reclaim_media, true); }

static void *allocate_image(void *context, size_t bytes, media_pre_heap_t heap)
{
    (void)context;
    const uint32_t caps = heap == MEDIA_PRE_PSRAM ? MALLOC_CAP_SPIRAM : MALLOC_CAP_INTERNAL;
    return heap_caps_malloc(bytes, caps | MALLOC_CAP_8BIT);
}

static void release_image(void *context, void *memory) { (void)context; free(memory); }

static media_pre_error_t fetch_image(void *context, const media_pre_asset_t *asset, const media_pre_sink_t *sink)
{
    (void)context;
    if (asset != &current_image) {
        return MEDIA_PRE_NOT_ALLOWED;
    }
    const h11_media_request_t request = {
        .origin = origin, .ref = operation.image_ref, .bearer = operation.bearer,
        .ca = h11_ca_begin, .ca_size = (uintptr_t)h11_ca_end - (uintptr_t)h11_ca_begin,
        .deadline_ms = (int64_t)operation.image_deadline, .canceled = image_canceled,
    };
    return h11_media_fetch(&request, sink, &operation.image_unauthorized);
}

static void publish(const char *public_pair, unsigned epoch)
{
    const h11_assignment_t *a = h11_view(&session);
    taskENTER_CRITICAL(&ui_lock);
    h11_wipe(&published, sizeof(published));
    if (!atomic_load(&selected) || epoch != atomic_load(&selection_epoch)) {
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
        published.book_id = a->book_id;
        published.version_id = a->version_id;
        published.revision = a->revision;
        published.visible = true;
        published.visible_until = session.visible_until;
        published.assignment_ticket = timing.assignment_ticket;
        published.expires_utc_ms = a->expires_utc_ms;
        published.writable = h11_can_write(&session) && !(atomic_load(&input) & ACTION_NEXT);
        published.image_visit = atomic_load(&cancel_picture) ? 0 : image_visit;
        strcpy(published.text, a->text);
    }
    taskEXIT_CRITICAL(&ui_lock);
}

static bool visible_now(const h11_online_view_t *view, h11_time_t now)
{
    return view->visible && now.utc_trusted && now.mono_ms < view->visible_until &&
           view->visible_until - now.mono_ms > DISPLAY_REFRESH_BUDGET_MS &&
           now.utc_ms < view->expires_utc_ms;
}

#ifdef ZHIYA_H13_PRODUCT
bool h11_online_page_current(uint64_t generation, uint64_t revision, uint64_t book,
                             uint64_t version, uint64_t page)
{
    const h11_time_t now = time_now();
    taskENTER_CRITICAL(&ui_lock);
    const bool current = atomic_load(&selected) && !(atomic_load(&input) & ACTION_NEXT) &&
        visible_now(&published, now) && published.generation == generation &&
        published.revision == revision && published.book_id == book &&
        published.version_id == version && published.page == page;
    taskEXIT_CRITICAL(&ui_lock);
    return current;
}
#endif

void h11_online_view(h11_online_view_t *out)
{
    taskENTER_CRITICAL(&ui_lock);
    *out = published;
    const unsigned epoch = atomic_load(&selection_epoch);
    const unsigned visibility_epoch = atomic_load(&view_epoch);
    taskEXIT_CRITICAL(&ui_lock);
    /* Independent display guard also covers a coordinator delayed in JSON decoding. */
    const h11_time_t now = time_now();
    if (!atomic_load(&selected) || epoch != atomic_load(&selection_epoch) ||
        visibility_epoch != atomic_load(&view_epoch) ||
        (out->visible && !visible_now(out, now))) {
        h11_wipe(out, sizeof(*out));
        out->state = H11_RECOVERING;
    }
}

h11_online_timing_t h11_online_timing(void)
{
    taskENTER_CRITICAL(&ui_lock);
    const h11_online_timing_t result = timing;
    taskEXIT_CRITICAL(&ui_lock);
    return result;
}

void h11_online_note_detached(uint64_t assignment_ticket)
{
    const uint64_t now = media_now(NULL);
    taskENTER_CRITICAL(&ui_lock);
    if (assignment_ticket && timing.assignment_ticket == assignment_ticket) {
        timing.detached_ms = now;
    }
    taskEXIT_CRITICAL(&ui_lock);
}

void h11_online_image_request(unsigned visit)
{
    atomic_store(&displayed_visit, visit);
}

static bool image_current(unsigned visit)
{
    const h11_time_t now = time_now();
    taskENTER_CRITICAL(&ui_lock);
    const bool current = visit && published.image_visit == visit && atomic_load(&selected) &&
                         !atomic_load(&cancel_picture) && visible_now(&published, now);
    taskEXIT_CRITICAL(&ui_lock);
    return current;
}

media_pre_status_t h11_online_image_status(unsigned visit)
{
    return media && image_current(visit) ? media_pre_status(media) :
                                          (media_pre_status_t){MEDIA_PRE_PLACEHOLDER, MEDIA_PRE_OK};
}

bool h11_online_image_acquire(unsigned visit, media_pre_image_t *image)
{
    if (!media || !image_current(visit) || !media_pre_acquire(media, image)) {
        return false;
    }
    if (!image_current(visit)) {
        media_pre_release(media, image);
        return false;
    }
    return true;
}

void h11_online_image_release(media_pre_image_t *image)
{
    if (media) {
        media_pre_release(media, image);
    }
}

void h11_online_enter(void)
{
    taskENTER_CRITICAL(&ui_lock);
    h11_wipe(entered_code, sizeof(entered_code));
    h11_wipe(&published, sizeof(published));
    atomic_fetch_add(&selection_epoch, 1);
    atomic_store(&cancel_request, true);
    atomic_store(&cancel_picture, true);
    atomic_store(&input, 0);
    atomic_store(&selected, true);
    taskEXIT_CRITICAL(&ui_lock);
}

void h11_online_leave(void)
{
    taskENTER_CRITICAL(&ui_lock);
    atomic_store(&selected, false);
    atomic_store(&cancel_request, true);
    atomic_store(&cancel_picture, true);
    atomic_fetch_add(&selection_epoch, 1);
    atomic_store(&input, 0);
    h11_wipe(entered_code, sizeof(entered_code));
    h11_wipe(&published, sizeof(published));
    taskEXIT_CRITICAL(&ui_lock);
}

bool h11_online_selected(void) { return atomic_load(&selected); }

void h11_online_retry(void)
{
    taskENTER_CRITICAL(&ui_lock);
    if (atomic_load(&selected)) {
        atomic_fetch_or(&input, ACTION_REPAIR);
    }
    taskEXIT_CRITICAL(&ui_lock);
}

void h11_online_next(uint64_t generation, uint64_t revision)
{
    const h11_time_t now = time_now();
    taskENTER_CRITICAL(&ui_lock);
    if (atomic_load(&selected) && published.writable && visible_now(&published, now) &&
        published.generation == generation && published.revision == revision) {
        requested_turn = (turn_intent_t){generation, revision};
        atomic_fetch_or(&input, ACTION_NEXT);
        published.writable = false;
        published.image_visit = 0;
        atomic_store(&cancel_picture, true);
    }
    taskEXIT_CRITICAL(&ui_lock);
}

bool h11_online_public_pair(char out[H11_PUBLIC_CAPACITY])
{
    taskENTER_CRITICAL(&ui_lock);
    const bool ready = atomic_load(&selected) && published.state == H11_WAIT_PARENT &&
                       published.public_pair[0] && !entered_code[0];
    if (ready) {
        memcpy(out, published.public_pair, H11_PUBLIC_CAPACITY);
    } else {
        out[0] = 0;
    }
    taskEXIT_CRITICAL(&ui_lock);
    return ready;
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
    if (operation.image_visit) {
        if (operation.image_unauthorized && operation.image_visit == image_visit &&
            !image_canceled(NULL)) {
            h11_revoke(&session);
        }
        clear_response();
        atomic_store(&phase, OWNER_IDLE);
        return;
    }
    const device_result_t *result = &operation.result;
    char seconds[11];
    const char *retry_after = NULL;
    if (result->has_retry_after) {
        snprintf(seconds, sizeof(seconds), "%" PRIu32, result->retry_after_seconds);
        retry_after = seconds;
    }
    const h11_response_t response = {
        .status = result->contract_complete ? result->http_status : 0,
        .body = operation.response, .length = result->body_size, .retry_after = retry_after,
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
        if (h11_finish_assignment(&session, now, operation.ticket, response) == H11_OK) {
            taskENTER_CRITICAL(&ui_lock);
            timing = (h11_online_timing_t){.started_ms = operation.ticket.started_ms,
                                          .until_ms = session.visible_until,
                                          .assignment_ticket = operation.ticket.id};
            taskEXIT_CRITICAL(&ui_lock);
        }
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

static void retire_image(void)
{
    if (image_visit) {
        media_pre_clear(media);
        image_visit = 0;
    }
    image_attempted = false;
}

static void sync_actions(bool turning, unsigned epoch)
{
    const unsigned actions = h11_take_actions(&session);
    if (actions & H11_CANCEL_REQUEST) {
        atomic_store(&cancel_request, true);
    }
    if (actions & H11_CLEAR_PRIVATE) {
        taskENTER_CRITICAL(&ui_lock);
        atomic_fetch_add(&view_epoch, 1);
        atomic_store(&cancel_picture, true);
        h11_wipe(&published, sizeof(published));
        taskEXIT_CRITICAL(&ui_lock);
    }
    if (turning || (actions & H11_CANCEL_MEDIA)) {
        retire_image();
    }
    if (media && !turning && !image_visit && (actions & H11_SHOW_SNAPSHOT) &&
        session.view.image_ref[0] && last_visit < UINT_MAX) {
        taskENTER_CRITICAL(&ui_lock);
        if (epoch == atomic_load(&selection_epoch) && !(atomic_load(&input) & ACTION_NEXT)) {
            image_visit = ++last_visit;
            atomic_store(&cancel_picture, false);
        }
        taskEXIT_CRITICAL(&ui_lock);
    }
}

static uint64_t media_deadline(h11_time_t now)
{
    if (!media || !image_visit || image_attempted || atomic_load(&cancel_picture) ||
        atomic_load(&displayed_visit) != image_visit || !h11_view(&session) ||
        session.pending.state != H11_NO_EVENT || !now.utc_trusted) {
        return 0;
    }
    const uint64_t end = session.next_poll < session.visible_until ? session.next_poll : session.visible_until;
    if (end <= now.mono_ms || end - now.mono_ms < MEDIA_MIN_WINDOW_MS) {
        return 0;
    }
    /* Leave the same short margin for the next Assignment and UI handoff. */
    return end - DISPLAY_REFRESH_BUDGET_MS;
}

static bool prepare_image(h11_time_t now)
{
    const uint64_t deadline = media_deadline(now);
    if (!deadline) {
        return false;
    }
    operation.image_visit = image_visit;
    operation.image_deadline = deadline;
    strcpy(operation.image_ref, session.view.image_ref);
    strcpy(operation.bearer, session.bearer);
    image_attempted = true;
    media_pre_show_until(media, &current_image.key, H11_IMAGE_WIDTH, H11_IMAGE_HEIGHT, deadline);
    return true;
}

static bool prepare(h11_time_t now, bool turn, unsigned epoch)
{
    char code[9];
    taskENTER_CRITICAL(&ui_lock);
    if (!atomic_load(&selected) || epoch != atomic_load(&selection_epoch)) {
        taskEXIT_CRITICAL(&ui_lock);
        return false;
    }
    atomic_store(&cancel_request, false);
    operation.epoch = epoch;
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
    if (operation.ticket.kind == H11_NO_REQUEST) {
        return !turn && prepare_image(now);
    }
    if (!h11_copy_bearer(&session, now, operation.ticket, operation.bearer)) {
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
    unsigned previous_epoch = 0;
    turn_intent_t intent = {0};
    for (;;) {
        taskENTER_CRITICAL(&ui_lock);
        const bool foreground = h11_online_selected();
        const unsigned epoch = atomic_load(&selection_epoch);
        const unsigned action = atomic_exchange(&input, 0);
        if (action & ACTION_NEXT) {
            intent = requested_turn;
            turn = true;
        }
        taskEXIT_CRITICAL(&ui_lock);
        const h11_time_t now = time_now();
        const bool online = device_wifi_online();
        if (epoch != previous_epoch) {
            /* Suspend first even when two taps occur between coordinator ticks.
             * The old view and tickets retire, but a valid RAM token survives. */
            h11_link(&session, now, online, false);
            if (session.state == H11_WAIT_PARENT) {
                h11_reset(&session);
            }
            h11_wipe(pair, sizeof(pair));
            turn = false;
            begin = foreground && session.state == H11_UNPAIRED;
            previous_epoch = epoch;
        }
        h11_link(&session, now, online, foreground);
        if (foreground && (action & ACTION_REPAIR) &&
            (session.state == H11_UNPAIRED || session.state == H11_EXPIRED || session.state == H11_REVOKED)) {
            begin = true;
        }
        turn = turn && h11_can_write(&session) && intent.generation == session.generation &&
               intent.revision == session.revision;
        sync_actions((action & ACTION_NEXT) != 0, epoch);
        if (begin && now.utc_trusted) {
            begin = !begin_pair(pair);
        }
        switch (atomic_load(&phase)) {
        case OWNER_RESULT:
            if (foreground && operation.epoch == epoch) {
                finish(now);
            } else {
                clear_response();
                atomic_store(&phase, OWNER_IDLE);
            }
            break;
        case OWNER_OFFER:
            if (foreground && now.utc_trusted && prepare(now, turn, epoch)) {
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
        sync_actions(false, epoch);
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
        atomic_store(&wants_network, foreground && now.utc_trusted &&
                     (has_code || turn || due || media_deadline(now)));
        if (foreground && h11_online_selected()) {
            publish(pair, epoch);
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
    const media_pre_config_t config = {
        .allowlist = &current_image, .asset_count = 1, .slots = 1, .private_images = true,
        .now_ms = media_now, .lock = lock_media, .unlock = unlock_media, .wake = wake_media,
        .allocate = allocate_image, .release = release_image, .fetch = fetch_image,
        .timeout_ms = MEDIA_PRE_MAX_TIMEOUT_MS,
    };
    media = media_pre_create(&config);
    const bool started = xTaskCreate(coordinator, "h11_coord", 8192, NULL, 5, NULL) == pdPASS;
    if (!started && media) {
        media_pre_destroy(media);
        media = NULL;
    }
    atomic_store(&available, started);
    return started;
}

bool h11_online_available(void) { return atomic_load(&available); }

bool h11_online_owner_step(void)
{
    if (!h11_online_available()) {
        return false;
    }
    switch (atomic_load(&phase)) {
    case OWNER_IDLE:
        if (media && atomic_exchange(&reclaim_media, false)) {
            /* A job is queued only in OWNER_OFFER. Here we reclaim retired pixels. */
            media_pre_worker_step(media);
        }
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
        if (operation.image_visit) {
            media_pre_worker_step(media);
            h11_wipe(operation.image_ref, sizeof(operation.image_ref));
            h11_wipe(operation.bearer, sizeof(operation.bearer));
            const media_pre_status_t status = media_pre_status(media);
            printf("[H11 media] state=%d error=%d net_stack_free=%u B\n", status.state, status.error,
                   (unsigned)uxTaskGetStackHighWaterMark(NULL));
            demo_resource_release(DEMO_RESOURCE_NETWORK);
            atomic_store(&phase, OWNER_RESULT);
            return true;
        }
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
