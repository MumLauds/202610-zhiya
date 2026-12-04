#include "h13_voice.h"

#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "board_audio.h"
#include "board_4_3c_io.h"
#include "demo_resource_gate.h"
#include "device_wifi.h"
#include "esp_heap_caps.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "voice_bridge.h"

enum { HANDOFF_IDLE, HANDOFF_READY, HANDOFF_DONE };
enum { POLL_MARGIN_MS = 250, NET_MIN_MS = 400, AUDIO_SETUP_MS = 350, AUDIO_POLL_MS = 10,
       DISPLAY_MARGIN_MS = 100, RECEIPT_BACKOFF_SECONDS = 3 };
static atomic_bool opened, held, interrupted;
static atomic_uint command, privacy_epoch;
enum { COMMAND_NONE, COMMAND_WHO, COMMAND_WHAT, COMMAND_TEST };
static portMUX_TYPE view_lock = portMUX_INITIALIZER_UNLOCKED;
static h13_voice_view_t published, view;
static unsigned published_epoch, scope_epoch;
static voice_session_t voice;
static voice_buffer_t slot;

static struct {
    uint64_t generation, session, version, page, revision, navigation, serial;
} visit_anchor;
static uint64_t visit, receipt_event;
static voice_question_t selection, receipt_choice;
static bool test_sound;
static char audio_path[sizeof(((voice_wire_reply_t *)0)->audio_path)];

static atomic_uint audio_phase, capture_limit;
static atomic_bool audio_cancel, recording;
static struct {
    uint64_t ticket, slot_ticket, stop_at, cutoff;
    unsigned epoch;
    size_t samples;
    bool playback, ok;
} audio;

static atomic_bool net_cancel;
static struct {
    uint64_t ticket, deadline, slot_ticket;
    unsigned epoch;
    voice_wire_kind_t kind, original;
    voice_scope_t scope;
    voice_question_t question;
    char bearer[H11_PROOF_CHARS + 1], key[65], boundary[40], path[sizeof(audio_path)];
    char *body;
    device_result_t result;
    size_t samples, expected, received;
    uint8_t *wav;
    device_cancel_cb outer_cancel;
    bool finished_wav;
} net;

static uint64_t mono_ms(void) { return (uint64_t)esp_timer_get_time() / 1000; }

static uint64_t earlier(uint64_t first, uint64_t second)
{
    return first < second ? first : second;
}

static void *allocate(void *context, size_t bytes)
{
    (void)context;
    return heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}

static void release(void *context, void *data)
{
    (void)context;
    free(data);
}

void h13_voice_init(void)
{
    voice_init(&voice);
    voice_buffer_init(&slot, NULL, allocate, release);
}

void h13_voice_interrupt(void)
{
    atomic_fetch_add(&privacy_epoch, 1);
    atomic_store(&held, false);
    atomic_store(&interrupted, true);
    atomic_store(&audio_cancel, true);
    atomic_store(&net_cancel, true);
    atomic_store(&command, COMMAND_NONE);
    taskENTER_CRITICAL(&view_lock);
    h11_wipe(&published, sizeof(published));
    taskEXIT_CRITICAL(&view_lock);
}

void h13_voice_open(void)
{
    h13_voice_interrupt();
    atomic_store(&opened, true);
}

void h13_voice_close(void)
{
    atomic_store(&opened, false);
    h13_voice_interrupt();
}

void h13_voice_press(void)
{
    taskENTER_CRITICAL(&view_lock);
    if (atomic_load(&opened) && !atomic_load(&interrupted) &&
        (published.state == V_READY || published.state == V_ANSWER) && (published.capabilities & V_ASR) &&
        mono_ms() < published.until_ms) {
        atomic_store(&held, true);
    }
    taskEXIT_CRITICAL(&view_lock);
}

void h13_voice_release(bool canceled)
{
    if (atomic_exchange(&held, false) && canceled) {
        h13_voice_interrupt();
    }
}

static void submit(unsigned input)
{
    taskENTER_CRITICAL(&view_lock);
    if (atomic_load(&opened) && !atomic_load(&interrupted) && mono_ms() < published.until_ms) {
        atomic_store(&command, input);
    }
    taskEXIT_CRITICAL(&view_lock);
}

void h13_voice_choose(voice_question_t question)
{
    if (question == V_WHAT_HAPPENED || question == V_WHO) {
        submit(question == V_WHO ? COMMAND_WHO : COMMAND_WHAT);
    }
}

void h13_voice_test_sound(void) { submit(COMMAND_TEST); }

void h13_voice_view(h13_voice_view_t *out)
{
    taskENTER_CRITICAL(&view_lock);
    *out = published;
    const unsigned epoch = published_epoch;
    taskEXIT_CRITICAL(&view_lock);
    const bool online = device_wifi_clock_ready();
    if (!atomic_load(&opened) || epoch != atomic_load(&privacy_epoch) ||
        atomic_load(&interrupted) || mono_ms() >= out->until_ms || !online) {
        const h13_notice_t notice = !online ? H13_NOTICE_LINK :
                                    out->until_ms ? H13_NOTICE_AUTH : out->notice;
        h11_wipe(out, sizeof(*out));
        out->notice = notice;
    }
}

static bool live_audio(void *unused)
{
    (void)unused;
    return !atomic_load(&audio_cancel) && !atomic_load(&interrupted) &&
           audio.epoch == atomic_load(&privacy_epoch) &&
           atomic_load(&opened) && mono_ms() < audio.cutoff && device_wifi_clock_ready();
}

bool h13_voice_audio_queued(void) { return atomic_load(&audio_phase) == HANDOFF_READY; }

static void audio_wait(void) { vTaskDelay(pdMS_TO_TICKS(AUDIO_POLL_MS) + 1); }

static bool live_capture(void *unused)
{
    return live_audio(unused) && (atomic_load(&held) || atomic_load(&recording));
}

static esp_err_t export_pcm(void *unused, const uint8_t *pcm, size_t bytes, size_t samples)
{
    (void)unused;
    const size_t limit = atomic_load(&capture_limit);
    if (samples > limit) {
        samples = limit;
        bytes = samples * 2U;
    }
    voice_export_t export = {.slot = &slot, .ticket = audio.slot_ticket, .live = live_audio};
    const esp_err_t result = voice_bridge_export(&export, pcm, bytes, samples);
    if (result == ESP_OK) {
        audio.samples = samples;
    }
    return result;
}

static bool capture(void)
{
    if (!atomic_load(&held) || board_audio_record_guarded(live_capture, NULL) != ESP_OK) {
        return false;
    }
    bool stopping = false;
    while (live_audio(NULL)) {
        const board_audio_status_t status = board_audio_status();
        if (status.state == BOARD_AUDIO_RECORDING) {
            atomic_store(&recording, true);
            if (!stopping && (!atomic_load(&held) || mono_ms() >= audio.stop_at)) {
                stopping = board_audio_stop() == ESP_OK;
            }
        } else if (!status.pending && status.state == BOARD_AUDIO_RECORDED && stopping) {
            if (!atomic_load(&capture_limit)) {
                audio_wait();
                continue;
            }
            if (board_audio_export_recording(status.samples, VOICE_PRE_MAX_RECORD_SAMPLES,
                                             export_pcm, NULL) != ESP_OK) {
                return false;
            }
            while (board_audio_status().pending && live_audio(NULL)) {
                audio_wait();
            }
            return live_audio(NULL) && board_audio_status().error == ESP_OK;
        } else if (!status.pending) {
            return false;
        }
        audio_wait();
    }
    return false;
}

static bool play(void)
{
    const int16_t *pcm = voice_buffer_playback(&slot, audio.slot_ticket);
    if (!pcm || mono_ms() + (audio.samples + 15) / 16 + POLL_MARGIN_MS > audio.cutoff ||
        board_audio_play_pcm_guarded(pcm, audio.samples, live_audio, NULL) != ESP_OK) {
        return false;
    }
    do {
        audio_wait();
        const board_audio_status_t status = board_audio_status();
        if (!status.pending && status.state != BOARD_AUDIO_PLAYING) {
            return live_audio(NULL) && status.error == ESP_OK;
        }
    } while (live_audio(NULL));
    return false;
}

void h13_voice_audio(void)
{
    if (live_audio(NULL) && demo_resource_try(DEMO_RESOURCE_AUDIO)) {
        if (board_audio_init() == ESP_OK) {
            while (live_audio(NULL) && board_audio_status().state == BOARD_AUDIO_INITIALIZING) {
                audio_wait();
            }
            if (live_audio(NULL) && board_audio_status().state == BOARD_AUDIO_IDLE) {
                audio.ok = audio.playback ? play() : capture();
            }
            if (!audio.ok) {
                (void)board_audio_cancel();
            }
            /* Only the audio owner waits for the codec worker and its PCM borrow. */
            if (board_audio_release() != ESP_OK) {
                (void)board_4_3c_set_audio_amp(false);
                audio.ok = false;
            }
        }
        demo_resource_release(DEMO_RESOURCE_AUDIO);
    }
    atomic_store(&audio_phase, HANDOFF_DONE);
}

static void drop_slot(void)
{
    voice_buffer_cancel(&slot, slot.ticket);
    voice_buffer_end(&slot, slot.ticket);
}

static bool owners_idle(void)
{
    return !net.ticket && atomic_load(&audio_phase) == HANDOFF_IDLE;
}

static void refresh(h11_session_t *reading, uint64_t now)
{
    if (reading->bearer[0] && reading->active.kind == H11_NO_REQUEST) {
        reading->next_poll = now;
    }
}

static void finish_audio(h11_time_t now)
{
    if (atomic_load(&audio_phase) != HANDOFF_DONE) {
        return;
    }
    if (voice_ticket_current(&voice, now.mono_ms, audio.ticket) && audio.ok) {
        if (audio.playback) {
            drop_slot();
            voice_played(&voice, now.mono_ms, audio.ticket);
        } else if (voice_buffer_publish(&slot, audio.slot_ticket) &&
                   voice_recorded(&voice, now.mono_ms, audio.ticket, audio.samples)) {
            /* The slot is now owned by the coordinator. */
        } else {
            voice_cancel(&voice, now.mono_ms);
            view.notice = H13_NOTICE_ERROR;
        }
    } else if (voice.ticket == audio.ticket) {
        voice_cancel(&voice, now.mono_ms);
        view.notice = H13_NOTICE_ERROR;
    }
    h11_wipe(&audio, sizeof(audio));
    atomic_store(&audio_phase, HANDOFF_IDLE);
}

static bool revision_can_be_ask(const h11_assignment_t *a)
{
    /* Assignment's lastDeviceEvent is a device navigation receipt, never ASK.
     * Keep an ambiguous original key for +1 only. The receipt must prove the
     * actual server visit before the answer can be published. */
    return voice.pending && voice.paid_kind == V_ASK &&
           a->revision == voice.pending_scope.revision + 1 &&
           visit_anchor.navigation == a->last_event.interaction_id;
}

static void snapshot(h11_session_t *reading, h11_time_t now)
{
    if (reading->b_snapshot_serial == visit_anchor.serial) {
        return;
    }
    voice_scope_t scope;
    const h11_assignment_t *a = h11_view(reading);
    if (!a || !voice_bridge_scope(reading, now, 1, &scope)) {
        return;
    }
    if (!visit || scope.generation != visit_anchor.generation || scope.session != visit_anchor.session ||
        scope.version != visit_anchor.version || scope.page != visit_anchor.page ||
        a->last_event.interaction_id != visit_anchor.navigation ||
        (scope.revision != visit_anchor.revision && !revision_can_be_ask(a))) {
        ++visit;
    }
    visit_anchor.generation = scope.generation;
    visit_anchor.session = scope.session;
    visit_anchor.version = scope.version;
    visit_anchor.page = scope.page;
    visit_anchor.revision = scope.revision;
    visit_anchor.navigation = a->last_event.interaction_id;
    visit_anchor.serial = scope.serial;
    scope.visit = visit;
    voice_snapshot(&voice, now.mono_ms, scope);
}

static uint64_t window(const h11_session_t *reading, uint64_t now)
{
    const uint64_t end = earlier(reading->visible_until, reading->next_poll);
    return end > now && end - now > POLL_MARGIN_MS ? end - POLL_MARGIN_MS : 0;
}

static void start_audio(const h11_session_t *reading, uint64_t now)
{
    if (!owners_idle() || reading->pending.state != H11_NO_EVENT) {
        return;
    }
    const uint64_t end = window(reading, now);
    uint64_t ticket;
    if (voice.state == V_PLAY_READY && end > now + AUDIO_SETUP_MS &&
        (voice.samples + 15) / 16 <= end - now - AUDIO_SETUP_MS &&
        voice_play(&voice, now, earlier(end, voice.media_until), &ticket)) {
        if (!voice_buffer_borrow(&slot, slot.ticket, VOICE_BUFFER_PLAYBACK)) {
            voice_cancel(&voice, now);
            return;
        }
        audio.playback = true;
        audio.cutoff = voice.deadline;
        audio.samples = voice.samples;
    } else if (atomic_load(&held) && end > now + AUDIO_SETUP_MS + 500 &&
               voice_press(&voice, now, end, &ticket)) {
        if (!voice_buffer_begin(&slot, ticket, VOICE_BUFFER_RECORDING)) {
            voice_cancel(&voice, now);
            return;
        }
        view.notice = H13_NOTICE_NONE;
        view.question = V_NO_QUESTION;
        h11_wipe(view.answer, sizeof(view.answer));
        h11_wipe(view.transcript, sizeof(view.transcript));
        audio.stop_at = end;
        audio.cutoff = earlier(voice.scope.until_ms, end + POLL_MARGIN_MS);
    } else {
        return;
    }
    audio.ticket = ticket;
    audio.epoch = scope_epoch;
    audio.slot_ticket = slot.ticket;
    atomic_store(&recording, false);
    atomic_store(&capture_limit, 0);
    atomic_store(&audio_cancel, false);
    atomic_store(&audio_phase, HANDOFF_READY);
}

static void apply_actions(h11_session_t *reading, uint64_t now)
{
    const unsigned actions = voice_actions(&voice);
    if (actions & V_CANCEL_IO) {
        atomic_store(&held, false);
        atomic_store(&audio_cancel, true);
        atomic_store(&net_cancel, true);
    }
    if (actions & V_CLEAR) {
        h11_wipe(view.transcript, sizeof(view.transcript));
        h11_wipe(view.answer, sizeof(view.answer));
        h11_wipe(audio_path, sizeof(audio_path));
        view.question = V_NO_QUESTION;
        selection = V_NO_QUESTION;
        test_sound = false;
        if (!voice.pending) {
            receipt_event = 0;
            receipt_choice = V_NO_QUESTION;
        }
        if (view.notice == H13_NOTICE_TEST_ANSWER || view.notice == H13_NOTICE_BLOCKED) {
            view.notice = H13_NOTICE_NONE;
        }
    }
    if (actions & V_STOP_CAPTURE) {
        atomic_store(&held, false);
        const uint64_t samples = (voice.capture_end - voice.capture_start) * 16U;
        /* A nonzero value also releases a short capture from its export wait. */
        atomic_store(&capture_limit, samples ? (unsigned)samples : 1);
    }
    if (actions & V_REFRESH) {
        refresh(reading, now);
    }
    if (owners_idle() && (voice.cleanup_ticket || (actions & V_DROP_BUFFERS) ||
                         (!voice.authorized && slot.state != VOICE_BUFFER_EMPTY))) {
        drop_slot();
        voice_cleanup_done(&voice, voice.cleanup_ticket);
    }
}

void h13_voice_tick(h11_session_t *reading, h11_time_t now, bool foreground, bool turning,
                    bool network_idle)
{
    const bool active = foreground && atomic_load(&opened);
    scope_epoch = atomic_load(&privacy_epoch);
    const bool canceled = atomic_exchange(&interrupted, false);
    const bool terminal = !foreground || reading->state == H11_REVOKED ||
                          reading->state == H11_EXPIRED || reading->state == H11_UNPAIRED;
    voice_tick(&voice, now.mono_ms);
    if (!active || turning || canceled || !h11_view(reading) || !reading->online ||
        !now.utc_trusted || reading->pending.state != H11_NO_EVENT) {
        if (voice.authorized || canceled || turning || (terminal && voice.pending)) {
            voice_invalidate(&voice, now.mono_ms, terminal);
        }
        if (turning) {
            visit_anchor.page = 0;
        }
        if (active && canceled) {
            refresh(reading, now.mono_ms);
        }
    } else {
        snapshot(reading, now);
        if (!atomic_load(&held)) {
            voice_release(&voice, now.mono_ms);
        }
        if (voice.state == V_STARTING && atomic_load(&recording)) {
            voice_audio_ready(&voice, now.mono_ms, audio.ticket);
        }
    }

    finish_audio(now);
    apply_actions(reading, now.mono_ms);
    const unsigned intent = atomic_exchange(&command, COMMAND_NONE);
    if (active && voice.authorized) {
        if (intent == COMMAND_TEST && voice.state == V_READY && (voice.scope.caps & V_TTS)) {
            test_sound = true;
            view.notice = H13_NOTICE_NONE;
        } else if ((intent == COMMAND_WHO || intent == COMMAND_WHAT) && (voice.scope.caps & V_ASK)) {
            const voice_question_t q = intent == COMMAND_WHO ? V_WHO : V_WHAT_HAPPENED;
            if (voice_select_fixed(&voice, now.mono_ms, q) || voice.state == V_READY) {
                selection = q;
                view.notice = H13_NOTICE_NONE;
            }
        }
        if (network_idle && !selection && !test_sound) {
            start_audio(reading, now.mono_ms);
        }
    }

    taskENTER_CRITICAL(&view_lock);
    h11_wipe(&published, sizeof(published));
    if (active && voice.authorized && !atomic_load(&interrupted) && atomic_load(&opened) &&
        scope_epoch == atomic_load(&privacy_epoch)) {
        published = view;
        published_epoch = scope_epoch;
        published.state = voice.state;
        published.capabilities = voice.scope.caps;
        published.until_ms = voice.scope.until_ms > DISPLAY_MARGIN_MS ?
                             voice.scope.until_ms - DISPLAY_MARGIN_MS : 0;
        if (voice.pending && (voice.state == V_UNKNOWN || voice.state == V_QUERYING)) {
            published.notice = receipt_event ? H13_NOTICE_NONE : H13_NOTICE_UNKNOWN;
            if (receipt_event) {
                published.state = V_WAIT_ANSWER;
            }
        } else if (voice.state == V_READY && view.notice == H13_NOTICE_TEST_ANSWER) {
            published.state = V_ANSWER;
        }
    } else if (active && (reading->state == H11_REVOKED || reading->state == H11_EXPIRED ||
                          reading->state == H11_RECOVERING)) {
        published.notice = H13_NOTICE_AUTH;
    }
    taskEXIT_CRITICAL(&view_lock);
}

static bool live_network(void *unused)
{
    (void)unused;
    return !atomic_load(&net_cancel) && !atomic_load(&interrupted) && atomic_load(&opened) &&
           net.epoch == atomic_load(&privacy_epoch) &&
           mono_ms() < net.deadline && !net.outer_cancel(NULL);
}

static bool cancel_network(void *context) { return !live_network(context); }

bool h13_voice_network_due(const h11_session_t *reading, h11_time_t now)
{
    const uint64_t end = window(reading, now.mono_ms);
    if (!owners_idle() || !voice.authorized || voice.ticket || voice.cleanup_ticket ||
        voice.last_serial <= voice.fresh_after || end < now.mono_ms + NET_MIN_MS ||
        reading->pending.state != H11_NO_EVENT || !atomic_load(&opened)) {
        return false;
    }
    switch (voice.state) {
    case V_UNKNOWN:
        return voice.pending && voice.queries < 3 && now.mono_ms >= voice.retry_at &&
               voice.query_until >= now.mono_ms + NET_MIN_MS;
    case V_FETCH:
        return voice.media_until >= now.mono_ms + NET_MIN_MS;
    case V_RECORDED:
        return now.mono_ms >= voice.retry_at;
    case V_CONFIRM:
    case V_READY:
        return (selection || test_sound) && now.mono_ms >= voice.retry_at;
    default:
        return false;
    }
}

static voice_wire_kind_t wire_kind(unsigned capability)
{
    return capability == V_ASR ? VW_ASR : capability == V_ASK ? VW_ASK : VW_TTS;
}

bool h13_voice_prepare(const h11_session_t *reading, h11_time_t now)
{
    if (!h13_voice_network_due(reading, now) || !reading->bearer[0]) {
        return false;
    }
    const uint64_t time = now.mono_ms;
    uint64_t deadline = earlier(window(reading, time), time + H11_REQUEST_MS);
    uint64_t ticket;
    if (voice.state == V_UNKNOWN) {
        deadline = earlier(deadline, voice.query_until);
        if (!voice_query(&voice, time, deadline, &ticket)) {
            return false;
        }
        net.kind = VW_RECEIPT;
        net.original = wire_kind(voice.paid_kind);
        strcpy(net.key, voice_query_key(&voice, ticket));
    } else if (voice.state == V_FETCH) {
        deadline = earlier(deadline, voice.media_until);
        if (!voice_fetch(&voice, time, deadline, &ticket)) {
            return false;
        }
        net.kind = VW_AUDIO;
        strcpy(net.path, audio_path);
    } else {
        const unsigned cap = voice.state == V_RECORDED ? V_ASR : selection ? V_ASK : V_TTS;
        const voice_question_t question = cap == V_ASK ? selection : V_NO_QUESTION;
        /* Pairing generation and monotonic operation sequence prevent key reuse. */
        snprintf(net.key, sizeof(net.key), "h13-%" PRIx64 "-%" PRIx64,
                 voice.scope.generation, voice.sequence + 1);
        if (!voice_paid(&voice, time, cap, question, net.key, deadline, &ticket)) {
            h11_wipe(net.key, sizeof(net.key));
            selection = V_NO_QUESTION;
            test_sound = false;
            return false;
        }
        net.kind = wire_kind(cap);
        net.question = question;
        if (cap == V_ASK) {
            receipt_event = 0;
            receipt_choice = question;
            view.question = question;
            h11_wipe(view.answer, sizeof(view.answer));
        } else if (cap == V_ASR) {
            snprintf(net.boundary, sizeof(net.boundary), "Zhiya%08" PRIx32 "%08" PRIx32,
                     esp_random(), esp_random());
        }
        selection = V_NO_QUESTION;
        test_sound = false;
    }
    net.ticket = ticket;
    net.epoch = scope_epoch;
    net.deadline = deadline;
    net.scope = voice.scope;
    strcpy(net.bearer, reading->bearer);
    atomic_store(&net_cancel, false);
    if (net.kind == VW_ASR && voice_buffer_borrow(&slot, slot.ticket, VOICE_BUFFER_RECORDING)) {
        net.slot_ticket = slot.ticket;
    } else if (net.kind == VW_AUDIO && voice_buffer_begin(&slot, ticket, VOICE_BUFFER_PLAYBACK)) {
        net.slot_ticket = ticket;
    }
    return true;
}

static device_status_t wav_headers(unsigned status, const char *mime, uint64_t length, void *context)
{
    (void)context;
    if (!live_network(NULL) || status != 200 || strcmp(mime, "audio/wav") ||
        length <= VOICE_PRE_WAV_HEADER_BYTES || length > VW_AUDIO_MAX) {
        return DEVICE_HTTP_PROTOCOL;
    }
    net.expected = (size_t)length;
    net.wav = voice_buffer_download(&slot, net.slot_ticket, net.expected, VW_AUDIO_MAX);
    return net.wav ? DEVICE_OK : DEVICE_RESOURCE;
}

static bool wav_chunk(const void *data, size_t bytes, void *context)
{
    (void)context;
    if (!live_network(NULL) || !net.wav || bytes > net.expected - net.received) {
        return false;
    }
    memcpy(net.wav + net.received, data, bytes);
    net.received += bytes;
    return true;
}

static bool plan_request(voice_wire_plan_t *plan)
{
    const voice_scope_t *scope = &net.scope;
    switch (net.kind) {
    case VW_ASR:
        return net.slot_ticket && voice_wire_asr(plan, scope->session, scope->page, scope->revision,
                                                 net.key, net.boundary, &slot, net.slot_ticket);
    case VW_ASK:
        return voice_wire_ask(plan, scope->page, scope->revision, net.key, net.question);
    case VW_TTS:
        return voice_wire_tts(plan, scope->session, scope->page, scope->revision, net.key);
    case VW_RECEIPT:
        return voice_wire_receipt(plan, net.original, net.key);
    case VW_AUDIO:
        return net.slot_ticket && voice_wire_audio(plan, net.path);
    }
    return false;
}

void h13_voice_network(const char *origin, const unsigned char *ca, size_t ca_size,
                       device_cancel_cb cancel)
{
    net.outer_cancel = cancel;
    net.result.status = DEVICE_INVALID;
    voice_wire_plan_t plan = {0};
    char url[192] = {0};
    device_request_t request;
    const bool wav = net.kind == VW_AUDIO;
    if (live_network(NULL) && plan_request(&plan) &&
        voice_wire_request(&plan, origin, net.bearer, ca, ca_size, (int64_t)net.deadline,
                           H11_REQUEST_MS, url, sizeof(url), wav ? wav_headers : NULL,
                           wav ? wav_chunk : NULL, NULL, &request)) {
        if (!wav) {
            net.body = allocate(NULL, DEVICE_BODY_MAX + 1);
        }
        if (wav || net.body) {
            net.result = device_request(&request, net.body, wav ? 0 : DEVICE_BODY_MAX, cancel_network, NULL);
        } else {
            net.result.status = DEVICE_RESOURCE;
        }
    }
    if (wav && net.result.status == DEVICE_OK && live_network(NULL)) {
        net.finished_wav = voice_buffer_finish_download(&slot, net.slot_ticket, net.received,
                                                        (VW_AUDIO_MAX - VOICE_PRE_WAV_HEADER_BYTES) / 2,
                                                        &net.samples);
    }
    h11_wipe(&plan, sizeof(plan));
    h11_wipe(url, sizeof(url));
    h11_wipe(net.bearer, sizeof(net.bearer));
}

static uint64_t media_expiry(h11_time_t now, uint64_t expires)
{
    if (!now.utc_trusted || expires <= now.utc_ms) {
        return 0;
    }
    const uint64_t remaining = expires - now.utc_ms;
    return remaining <= UINT64_MAX - now.mono_ms ? now.mono_ms + remaining : 0;
}

static void finish_receipt(h11_time_t now, const voice_wire_reply_t *reply, bool decoded,
                           uint32_t retry)
{
    bool same_answer = false;
    if (decoded && reply->receipt == VW_RESULT && net.original == VW_ASK) {
        /* The backend's original-key GET verifies the navigation event of the
         * actual server visit, pairing generation, capability version and ASK event. */
        same_answer = voice.scope.visit == voice.pending_scope.visit &&
                      reply->revision == voice.scope.revision &&
                      reply->revision == voice.pending_scope.revision + 1 &&
                      (!receipt_event || receipt_event == reply->event);
        if (!same_answer) {
            decoded = false;
        }
    }
    if (!decoded && retry < RECEIPT_BACKOFF_SECONDS) {
        retry = RECEIPT_BACKOFF_SECONDS;
    }
    voice_query_result(&voice, now.mono_ms, net.ticket, decoded, retry);
    if (!decoded) {
        return;
    }
    if (reply->receipt == VW_FAILED) {
        view.notice = H13_NOTICE_FAILED;
    } else if (reply->receipt == VW_NO_RESULT) {
        view.notice = H13_NOTICE_RESULT_LOST;
    } else if (same_answer && reply->answer == VW_FALLBACK) {
        strcpy(view.answer, reply->text);
        view.question = receipt_choice;
        view.notice = H13_NOTICE_TEST_ANSWER;
    } else if (same_answer && reply->answer == VW_BLOCKED) {
        view.notice = H13_NOTICE_BLOCKED;
    } else if (net.original == VW_ASR) {
        strcpy(view.transcript, reply->text);
        voice.state = V_CONFIRM;
        view.notice = H13_NOTICE_NONE;
    } else if (net.original == VW_TTS) {
        const uint64_t expires = media_expiry(now, reply->expires_utc_ms);
        if (expires) {
            strcpy(audio_path, reply->audio_path);
            voice.media_until = expires;
            voice.state = V_FETCH;
            view.notice = H13_NOTICE_NONE;
        } else {
            view.notice = H13_NOTICE_RESULT_LOST;
        }
    } else {
        /* The isolated backend has no approved GENERATED provenance. */
        view.notice = H13_NOTICE_BLOCKED;
    }
}

static void finish_paid(h11_time_t now, const voice_wire_reply_t *reply, bool decoded,
                        uint32_t retry)
{
    if (decoded && net.kind == VW_ASR) {
        if (voice_asr_result(&voice, now.mono_ms, net.ticket, reply->reliable, reply->question)) {
            strcpy(view.transcript, reply->text);
        }
    } else if (decoded && net.kind == VW_TTS) {
        if (voice_tts_result(&voice, now.mono_ms, net.ticket, media_expiry(now, reply->expires_utc_ms))) {
            strcpy(audio_path, reply->audio_path);
        }
    } else {
        if (decoded && net.kind == VW_ASK) {
            receipt_event = reply->event;
        }
        const bool unsent = !net.result.sent && !decoded;
        voice_paid_failure(&voice, now.mono_ms, net.ticket, unsent, retry);
        if (unsent) {
            view.notice = H13_NOTICE_ERROR;
        }
    }
}

bool h13_voice_finish(h11_time_t now, bool current)
{
    const bool live = current && !atomic_load(&net_cancel) && atomic_load(&opened) &&
                      net.epoch == atomic_load(&privacy_epoch) &&
                      voice_ticket_current(&voice, now.mono_ms, net.ticket);
    const bool unauthorized = live && (net.result.status == DEVICE_UNAUTHORIZED ||
                                       (net.result.contract_complete && net.result.http_status == 401));
    if (net.kind == VW_ASR) {
        drop_slot();
    }
    if (net.kind == VW_AUDIO) {
        const bool fits = (net.samples + 15) / 16 <= H11_POLL_MS - POLL_MARGIN_MS - AUDIO_SETUP_MS;
        const bool valid = live && !unauthorized && net.finished_wav &&
                           fits && voice_buffer_publish(&slot, net.slot_ticket);
        if (!valid) {
            drop_slot();
        }
        if (live && !unauthorized && !voice_downloaded(&voice, now.mono_ms, net.ticket, valid, net.samples)) {
            view.notice = H13_NOTICE_ERROR;
        }
    } else if (live && !unauthorized) {
        const bool receipt = net.kind == VW_RECEIPT;
        voice_wire_reply_t reply = {0};
        const bool decoded = net.result.contract_complete && net.body &&
            voice_wire_decode(&reply, receipt ? net.original : net.kind, receipt,
                              net.result.http_status, net.body, net.result.body_size);
        const uint32_t retry = net.result.has_retry_after ? net.result.retry_after_seconds : 0;
        if (receipt) {
            finish_receipt(now, &reply, decoded, retry);
        } else {
            finish_paid(now, &reply, decoded, retry);
        }
        h11_wipe(&reply, sizeof(reply));
    }
    if (net.body) {
        h11_wipe(net.body, DEVICE_BODY_MAX + 1);
        free(net.body);
    }
    h11_wipe(&net, sizeof(net));
    return unauthorized;
}

