#include "h13_voice.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "board_audio.h"
#include "demo_resource_gate.h"

#define ORIGIN "https://192.168.10.12"
#define API ORIGIN "/api/v1/devices/me"
#define AUDIO "/api/v1/devices/me/media/audio-0123456789abcdefghijklmnopqrstuv"

static h11_session_t reading;
static uint64_t time_ms = 1000, release_at, revoke_at;
static bool clock_ready = true, fail_alloc, try_late;
static unsigned asr_posts, ask_posts, receipt_reads, tts_posts, played, audio_starts;
static board_audio_state_t board_state;
static board_audio_live_fn guard;
static void *guard_context;
static int16_t pcm[8000];
static char original[65];

static h11_time_t now(void)
{
    return (h11_time_t){.mono_ms=time_ms,.utc_ms=UINT64_C(1796360000000)+time_ms,
                        .utc_trusted=clock_ready};
}

static void tick(void)
{
    h11_link(&reading, now(), clock_ready, true);
    h13_voice_tick(&reading, now(), true, false, true);
}

static h13_voice_view_t view(void)
{
    h13_voice_view_t result;
    h13_voice_view(&result);
    return result;
}

static void assignment(uint64_t revision, uint64_t capability, unsigned allowed)
{
    ++reading.b_snapshot_serial;
    reading.view.session_id = reading.view.book_id = reading.view.version_id = reading.view.page = 1;
    reading.view.expires_utc_ms = UINT64_MAX;
    reading.b_capability = (h11_b_capability_t){capability, allowed};
    reading.revision = reading.view.revision = revision;
    reading.next_poll = time_ms + H11_POLL_MS;
    reading.visible_until = time_ms + H11_VISIBILITY_MS;
    tick();
}

bool device_wifi_clock_ready(void) { return clock_ready; }
int64_t esp_timer_get_time(void) { return (int64_t)(time_ms * 1000); }
uint32_t esp_random(void) { return 1021; }
void *heap_caps_malloc(size_t bytes, unsigned caps) { (void)caps; return fail_alloc ? NULL : malloc(bytes); }
esp_err_t board_4_3c_set_audio_amp(bool on) { (void)on; return ESP_OK; }

void vTaskDelay(int ticks)
{
    time_ms += (unsigned)ticks;
    if (release_at && time_ms >= release_at) {
        release_at = 0;
        h13_voice_release(false);
    }
    if (revoke_at && time_ms >= revoke_at) {
        revoke_at = 0;
        h11_revoke(&reading);
    }
    tick();
}

esp_err_t board_audio_init(void) { board_state=BOARD_AUDIO_IDLE; return ESP_OK; }
esp_err_t board_audio_release(void) { board_state=BOARD_AUDIO_OFFLINE; guard=NULL; return ESP_OK; }
esp_err_t board_audio_cancel(void) { board_state=BOARD_AUDIO_IDLE; return ESP_OK; }
esp_err_t board_audio_stop(void) { board_state=BOARD_AUDIO_RECORDED; return ESP_OK; }

board_audio_status_t board_audio_status(void)
{
    return (board_audio_status_t){.state=board_state,
        .samples=board_state==BOARD_AUDIO_RECORDED ? sizeof(pcm)/2 : 0};
}

esp_err_t board_audio_record_guarded(board_audio_live_fn live, void *context)
{
    assert(live(context));
    assert(!demo_resource_try(DEMO_RESOURCE_NETWORK));
    guard=live;
    guard_context=context;
    ++audio_starts;
    board_state=BOARD_AUDIO_RECORDING;
    return ESP_OK;
}

esp_err_t board_audio_export_recording(size_t expected, size_t maximum,
                                       board_audio_export_fn export, void *context)
{
    assert(expected==8000 && maximum==160000 && guard(guard_context));
    const esp_err_t result=export(context,(const uint8_t *)pcm,sizeof(pcm),expected);
    board_state=BOARD_AUDIO_IDLE;
    return result;
}

esp_err_t board_audio_play_pcm_guarded(const int16_t *samples, size_t count,
                                        board_audio_live_fn live, void *context)
{
    assert(live(context) && count==8000 && samples[0]==0);
    assert(!demo_resource_try(DEMO_RESOURCE_NETWORK));
    if (revoke_at) {
        board_state=BOARD_AUDIO_PLAYING;
        vTaskDelay(11);
        assert(!live(context));
    }
    ++played;
    board_state=BOARD_AUDIO_IDLE;
    return ESP_OK;
}

typedef struct { device_cancel_cb cancel; void *context; size_t length; } upload_t;
static bool can_write(void *context)
{
    upload_t *upload = context;
    return !upload->cancel(upload->context);
}

static bool write_bytes(void *context, const void *data, size_t bytes)
{
    upload_t *upload=context;
    assert(data && bytes && bytes<=512);
    upload->length += bytes;
    return true;
}

device_result_t device_request(const device_request_t *r,char *body,size_t capacity,
                               device_cancel_cb cancel,void *context)
{
    assert(!demo_resource_try(DEMO_RESOURCE_AUDIO));
    assert(!cancel(context));
    assert(r->mode==DEVICE_ISOLATED_VOICE_HTTPS && r->timeout_ms==3000 &&
           r->deadline_ms>(int64_t)time_ms && r->deadline_ms<=(int64_t)(time_ms+3000));
    device_result_t result={.status=DEVICE_OK,.contract_complete=true,.http_status=200,.sent=true};
    const char *content = NULL;
    if (!strcmp(r->url,API "/voice/transcriptions")) {
        ++asr_posts;
        upload_t upload={.cancel=cancel,.context=context};
        assert(r->upload(r->upload_context,can_write,write_bytes,&upload));
        assert(upload.length==r->body_size && upload.length>sizeof(pcm));
        content="{\"data\":{\"text\":\"故事里有谁？\",\"status\":\"RECOGNIZED\",\"reliable\":false},\"requestId\":\"test\"}";
    } else if (!strcmp(r->url,API "/questions")) {
        ++ask_posts;
        const char *key = strstr(r->body,"\"clientEventId\":\"");
        assert(key);
        key+=strlen("\"clientEventId\":\"");
        assert(sscanf(key,"%64[^\"]",original)==1);
        result.status=DEVICE_OUTCOME_UNKNOWN;
        result.http_status=504;
    } else if (!strcmp(r->url,API "/paid-operations/ask")) {
        ++receipt_reads;
        assert(r->method==DEVICE_GET && !strcmp(original,r->idempotency_key));
        content="{\"data\":{\"state\":\"SUCCEEDED\",\"result\":{\"interactionEventId\":17,\"revision\":2,"
                "\"status\":\"FALLBACK\",\"outputText\":\"fixture answer\"}},\"requestId\":\"test\"}";
    } else if (!strcmp(r->url,API "/voice/syntheses")) {
        ++tts_posts;
        result.http_status=201;
        content="{\"data\":{\"audioUrl\":\"" AUDIO "\",\"expiresAt\":\"2026-12-04T23:00:00Z\"},\"requestId\":\"test\"}";
    } else {
        assert(!strcmp(r->url,ORIGIN AUDIO) && r->method==DEVICE_GET);
        unsigned char header[44];
        assert(board_audio_wav_header(header, 8000));
        assert(r->stream_headers(200,"audio/wav",44+sizeof(pcm),r->stream_context)==DEVICE_OK);
        assert(r->stream(header,sizeof(header),r->stream_context));
        assert(r->stream(pcm,sizeof(pcm),r->stream_context));
    }
    if (try_late) {
        try_late=false;
        time_ms=reading.visible_until;
        tick();
        assert(cancel(context) && !view().answer[0] && !view().transcript[0]);
    }
    if (content) {
        result.body_size=strlen(content);
        assert(result.body_size<capacity);
        memcpy(body,content,result.body_size+1);
    }
    return result;
}

static bool never(void *unused) { (void)unused; return false; }

static void network(void)
{
    assert(demo_resource_try(DEMO_RESOURCE_NETWORK));
    assert(h13_voice_network_due(&reading,now()) && h13_voice_prepare(&reading,now()));
    h13_voice_network(ORIGIN,(const unsigned char *)"test CA",8,never);
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    assert(!h13_voice_finish(now(),true));
    tick();
}

static void seed(void)
{
    reading=(h11_session_t){.simulated_b=true,.generation=1,.state=H11_READING,
        .online=true,.foreground=true,.token_mono_end=100000,.token_utc_end=UINT64_MAX,
        .view={.session_id=1,.book_id=1,.version_id=1,.page=1,.expires_utc_ms=UINT64_MAX}};
    strcpy(reading.bearer,"fixture");
    h13_voice_init();
    h13_voice_open();
    tick();
    assignment(1,1,V_CAPS);
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    seed();
    assert(view().state==V_READY);
    h13_voice_press();
    tick();
    assert(h13_voice_audio_queued());
    h13_voice_release(false);
    tick();
    h13_voice_audio();
    tick();
    assert(audio_starts==0 && !asr_posts && !view().transcript[0]);
    assignment(1,1,V_CAPS);
    h13_voice_press();
    tick();
    release_at=time_ms+650;
    h13_voice_audio();
    tick();
    assert(audio_starts==1 && !h13_voice_network_due(&reading,now()));
    assignment(1,1,V_CAPS);
    network();
    assert(asr_posts==1 && view().state==V_CONFIRM && view().transcript[0]);
    assert(!h13_voice_network_due(&reading,now()) && !ask_posts);
    assignment(1,1,V_CAPS);
    h13_voice_choose(V_WHO);
    tick();
    network();
    assert(ask_posts==1 && !receipt_reads && view().notice==H13_NOTICE_UNKNOWN);
    assignment(2,1,V_CAPS);
    network();
    assert(ask_posts==1 && receipt_reads==1 && view().state==V_ANSWER && view().answer[0]);
    puts("PASS actual coordinator: early release, capture/export, refreshed ASR, explicit ASK and original receipt");

    /* Same page, different authoritative revision; no pending ASK can prove continuity. */
    assignment(4,1,V_CAPS);
    assert(!view().answer[0] && view().state==V_READY);
    h13_voice_test_sound();
    tick();
    network();
    assert(tts_posts==1 && !h13_voice_network_due(&reading,now()));
    assignment(4,1,V_CAPS);
    network();
    assert(!h13_voice_audio_queued());
    assignment(4,1,V_CAPS);
    assert(h13_voice_audio_queued());
    h13_voice_audio();
    tick();
    assert(played==1 && view().state==V_READY);
    puts("PASS actual coordinator: same-page revision invalidation, independent test WAV and fresh playback gate");

    assignment(4,2,V_CAPS);
    h13_voice_test_sound();
    tick();
    network();
    assignment(4,2,V_CAPS);
    try_late=true;
    network();
    assert(!h13_voice_audio_queued() && view().state==V_DISABLED);
    reading.state=H11_READING;
    assignment(4,3,V_CAPS);
    h13_voice_test_sound();
    tick();
    fail_alloc=true;
    network();
    fail_alloc=false;
    assert(tts_posts==2 && view().notice==H13_NOTICE_ERROR);
    puts("PASS actual coordinator: independent eight-second cutoff, late transport return and allocation failure");

    assignment(4,4,V_CAPS);
    h13_voice_test_sound();
    tick();
    network();
    assignment(4,4,V_CAPS);
    network();
    assignment(4,4,V_CAPS);
    assert(h13_voice_audio_queued());
    revoke_at=time_ms+1;
    h13_voice_audio();
    tick();
    assert(reading.state==H11_REVOKED && !view().capabilities && !view().transcript[0] && !view().answer[0]);
    assert(demo_resource_try(DEMO_RESOURCE_NETWORK));
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    puts("PASS actual coordinator: revocation during playback stops the worker guard and releases the gate");
    return 0;
}
