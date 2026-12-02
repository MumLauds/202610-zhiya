#include <assert.h>
#include <stdio.h>

#include "board_audio.h"
#include "demo_resource_gate.h"
#include "product_device.h"

const uint8_t _binary_yaya_welcome_rgb565_start[1] = {0};

static board_audio_status_t audio;
static uint32_t context;
static unsigned inits, records, stops, replays, written_volume;
static bool fail_init, worker_holds_audio;

void demo_audio_page_changed(uint32_t page) { context = page; }
bool demo_audio_page_current(uint32_t page) { return page == context; }

esp_err_t board_audio_init(void)
{
    ++inits;
    if (fail_init) {
        return ESP_ERR_INVALID_STATE;
    }
    audio = (board_audio_status_t){.state = BOARD_AUDIO_INITIALIZING, .volume = BOARD_AUDIO_DEFAULT_VOLUME};
    return ESP_OK;
}

esp_err_t board_audio_retry(void)
{
    assert(audio.state == BOARD_AUDIO_ERROR);
    audio.pending = true;
    return ESP_OK;
}

board_audio_status_t board_audio_status(void) { return audio; }

esp_err_t board_audio_cancel(void) { return ESP_OK; }

esp_err_t board_audio_release(void)
{
    if (worker_holds_audio) {
        assert(!demo_resource_try(DEMO_RESOURCE_NETWORK));
    }
    audio = (board_audio_status_t){0};
    return ESP_OK;
}

static esp_err_t board_4_3c_set_audio_amp(bool on) { assert(!on); return ESP_OK; }
static const char *esp_err_to_name(esp_err_t error) { (void)error; return "host"; }

#include "release_audio.h"

esp_err_t board_audio_set_volume(unsigned volume)
{
    written_volume = volume;
    return ESP_OK;
}

esp_err_t board_audio_record(void)
{
    assert(audio.state == BOARD_AUDIO_IDLE && !audio.pending);
    assert(written_volume == 25);
    ++records;
    audio.pending = true;
    return ESP_OK;
}

esp_err_t board_audio_stop(void)
{
    assert(audio.state == BOARD_AUDIO_RECORDING);
    ++stops;
    return ESP_OK;
}

esp_err_t board_audio_replay(void)
{
    assert(audio.state == BOARD_AUDIO_RECORDED);
    ++replays;
    audio.pending = true;
    return ESP_OK;
}

static void voice_is(uint32_t page, product_voice_t voice)
{
    const product_device_status_t snapshot = product_device_status();
    assert(snapshot.voice_context == page && snapshot.voice == voice);
}

int main(void)
{
    bool started = false;
    product_device_context(1);
    product_audio_owner_reset(1);
    product_device_set_network(PRODUCT_NET_ONLINE);
    assert(product_device_status().network == PRODUCT_NET_ONLINE);
    assert(product_device_status().volume == BOARD_AUDIO_DEFAULT_VOLUME);
    product_audio_owner_command(PRODUCT_VOLUME, 25, &started);
    product_audio_owner_poll(started, 1);
    assert(!started && !inits && product_device_status().volume == 25);

#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
    /* Navigation is immediate while the old HTTPS owner still holds its lease. */
    assert(demo_resource_try(DEMO_RESOURCE_NETWORK));
    product_device_context(3);
    product_audio_owner_reset(3);
    product_audio_owner_command(PRODUCT_RECORD, 0, &started);
    product_audio_owner_poll(started, 3);
    assert(!started && !inits && !records);
    voice_is(3, PRODUCT_VOICE_ERROR);
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    product_audio_owner_poll(started, 3);
    assert(!started && !inits && !records);
    fail_init = true;
    product_audio_owner_command(PRODUCT_RECORD, 0, &started);
    assert(!started && inits == 1 && demo_resource_try(DEMO_RESOURCE_NETWORK));
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    fail_init = false;
    inits = 0;
    product_device_context(1);
    product_audio_owner_reset(1);
#endif

    product_audio_owner_command(PRODUCT_RECORD, 0, &started);
    product_audio_owner_poll(started, 1);
    voice_is(1, PRODUCT_VOICE_STARTING);
    assert(started && inits == 1 && !records);
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
    assert(!demo_resource_try(DEMO_RESOURCE_NETWORK));
#endif
    audio.state = BOARD_AUDIO_IDLE;
    product_device_context(2);
    product_audio_owner_poll(started, 1);
    assert(!records);
    product_audio_owner_reset(2);
    voice_is(2, PRODUCT_VOICE_IDLE);

    product_audio_owner_command(PRODUCT_RECORD, 0, &started);
    product_audio_owner_poll(started, 2);
    product_audio_owner_command(PRODUCT_RECORD, 0, &started);
    voice_is(2, PRODUCT_VOICE_STARTING);
    assert(records == 1 && written_volume == 25);
    audio = (board_audio_status_t){.state = BOARD_AUDIO_RECORDING};
    product_audio_owner_poll(started, 2);
    voice_is(2, PRODUCT_VOICE_RECORDING);
    product_audio_owner_command(PRODUCT_STOP, 0, &started);
    product_audio_owner_command(PRODUCT_STOP, 0, &started);
    product_audio_owner_poll(started, 2);
    assert(stops == 1);
    voice_is(2, PRODUCT_VOICE_STOPPING);
    audio.state = BOARD_AUDIO_RECORDED;
    product_audio_owner_poll(started, 2);
    voice_is(2, PRODUCT_VOICE_READY);
    product_audio_owner_command(PRODUCT_REPLAY, 0, &started);
    product_audio_owner_poll(started, 2);
    assert(replays == 1);
    voice_is(2, PRODUCT_VOICE_PLAYING);
    audio = (board_audio_status_t){.state = BOARD_AUDIO_PLAYING};
    product_audio_owner_poll(started, 2);
    voice_is(2, PRODUCT_VOICE_PLAYING);
    audio.state = BOARD_AUDIO_RECORDED;
    product_audio_owner_poll(started, 2);
    voice_is(2, PRODUCT_VOICE_READY);

    /* H07 returns to IDLE with an error for a recording shorter than its minimum. */
    audio = (board_audio_status_t){.state = BOARD_AUDIO_IDLE, .error = 1};
    product_audio_owner_poll(started, 2);
    voice_is(2, PRODUCT_VOICE_ERROR);
    audio.state = BOARD_AUDIO_ERROR;
    product_audio_owner_poll(started, 2);
    voice_is(2, PRODUCT_VOICE_ERROR);
    product_audio_owner_command(PRODUCT_RECORD, 0, &started);
    product_audio_owner_poll(started, 2);
    voice_is(2, PRODUCT_VOICE_STARTING);
    audio.pending = false;
    product_audio_owner_poll(started, 2);
    voice_is(2, PRODUCT_VOICE_ERROR);
    assert(records == 1 && product_device_status().volume == 25);
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
    worker_holds_audio = true;
#endif
    assert(release_audio(&started) == ESP_OK && !started);
    assert(demo_resource_try(DEMO_RESOURCE_NETWORK));
    demo_resource_release(DEMO_RESOURCE_NETWORK);
#if defined(ZHIYA_H11_ONLINE)
    puts("PASS H11 touch audio resource gate");
#elif defined(ZHIYA_H12_MOCK_MEDIA)
    puts("PASS H12 Mock touch audio resource gate");
#endif
    puts("PASS touch audio adapter: deferred init, stale generation, volume, record/stop/replay, retry");
    return 0;
}
