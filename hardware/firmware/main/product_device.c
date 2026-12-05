#include "product_device.h"

#include "board_audio.h"
#include "demo_audio.h"
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
#include "demo_resource_gate.h"
#endif
#include "esp_log.h"
#include "freertos/FreeRTOS.h"

extern const uint8_t welcome_art[] asm("_binary_yaya_welcome_rgb565_start");
const uint8_t *const product_mascot_pixels = welcome_art;

static portMUX_TYPE status_lock = portMUX_INITIALIZER_UNLOCKED;
/* Adult product demo only: a clearer initial level, within the H07 limit.
 * Do not change DAC gain, mute behavior, or the hardware safety ceiling. */
#ifdef ZHIYA_H13_PRODUCT
enum { PRODUCT_INITIAL_VOLUME = 30 };
#else
enum { PRODUCT_INITIAL_VOLUME = BOARD_AUDIO_DEFAULT_VOLUME };
#endif
static product_device_status_t published = {.volume = PRODUCT_INITIAL_VOLUME};
_Static_assert(PRODUCT_VOLUME_MAX == BOARD_AUDIO_MAX_VOLUME, "Use the verified H07 volume range");
_Static_assert((unsigned)PRODUCT_INITIAL_VOLUME <= (unsigned)PRODUCT_VOLUME_MAX, "Initial volume must stay within limit");

/* Only the combined audio owner accesses these fields. */
static unsigned wanted_volume = PRODUCT_INITIAL_VOLUME;
static bool record_when_ready, command_failed;
static product_voice_t intent;

product_device_status_t product_device_status(void)
{
    taskENTER_CRITICAL(&status_lock);
    const product_device_status_t status = published;
    taskEXIT_CRITICAL(&status_lock);
    return status;
}

void product_device_set_network(product_net_t network)
{
    taskENTER_CRITICAL(&status_lock);
    published.network = network;
    taskEXIT_CRITICAL(&status_lock);
}

static void publish_audio(uint32_t page, product_voice_t voice)
{
    taskENTER_CRITICAL(&status_lock);
    published.voice_context = page;
    published.voice = voice;
    published.volume = wanted_volume;
    taskEXIT_CRITICAL(&status_lock);
}

void product_device_context(uint32_t context)
{
    demo_audio_page_changed(context);
}

void product_audio_owner_reset(uint32_t page)
{
    record_when_ready = false;
    command_failed = false;
    intent = PRODUCT_VOICE_IDLE;
    publish_audio(page, PRODUCT_VOICE_IDLE);
}

static void audio_result(esp_err_t result)
{
    command_failed = result != ESP_OK;
    if (command_failed) {
        ESP_LOGW("product_audio", "Touch audio operation failed: %s", esp_err_to_name(result));
    }
}

void product_audio_owner_command(product_command_t command, unsigned value, bool *started)
{
    const board_audio_status_t status = *started ? board_audio_status() :
                                        (board_audio_status_t){.state = BOARD_AUDIO_OFFLINE};
    switch (command) {
    case PRODUCT_RECORD:
        if (record_when_ready || status.pending || status.state == BOARD_AUDIO_RECORDING ||
            status.state == BOARD_AUDIO_PLAYING) {
            return;
        }
        if (!*started) {
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
            if (!demo_resource_try(DEMO_RESOURCE_AUDIO)) {
                audio_result(ESP_ERR_INVALID_STATE);
                /* Error is published by the owner's immediately following poll.
                 * No queued latent record after the network request finishes. */
                break;
            }
#endif
            audio_result(board_audio_init());
            *started = !command_failed;
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
            if (!*started) {
                demo_resource_release(DEMO_RESOURCE_AUDIO);
            }
#endif
        } else if (status.state == BOARD_AUDIO_ERROR) {
            audio_result(board_audio_retry());
        } else {
            command_failed = false;
        }
        record_when_ready = !command_failed;
        intent = PRODUCT_VOICE_STARTING;
        break;
    case PRODUCT_STOP:
        if (status.state == BOARD_AUDIO_RECORDING && intent != PRODUCT_VOICE_STOPPING) {
            audio_result(board_audio_stop());
            intent = command_failed ? PRODUCT_VOICE_IDLE : PRODUCT_VOICE_STOPPING;
        }
        break;
    case PRODUCT_REPLAY:
        if (status.state == BOARD_AUDIO_RECORDED && !status.pending) {
            audio_result(board_audio_replay());
            intent = command_failed ? PRODUCT_VOICE_IDLE : PRODUCT_VOICE_PLAYING;
        }
        break;
    case PRODUCT_VOLUME:
        if (value <= PRODUCT_VOLUME_MAX) {
            audio_result(*started ? board_audio_set_volume(value) : ESP_OK);
            if (!command_failed) {
                wanted_volume = value;
            }
        }
        break;
    }
}

void product_audio_owner_poll(bool started, uint32_t page)
{
    if (!demo_audio_page_current(page)) {
        return;
    }
    const board_audio_status_t status = started ? board_audio_status() :
                                        (board_audio_status_t){.state = BOARD_AUDIO_OFFLINE};
    if (record_when_ready && !status.pending &&
        (status.state == BOARD_AUDIO_IDLE || status.state == BOARD_AUDIO_RECORDED)) {
        record_when_ready = false;
        const esp_err_t volume = status.volume == wanted_volume ? ESP_OK : board_audio_set_volume(wanted_volume);
        if (demo_audio_page_current(page)) {
            audio_result(volume == ESP_OK ? board_audio_record() : volume);
            /* The prior snapshot predates the record request. */
            publish_audio(page, command_failed ? PRODUCT_VOICE_ERROR : PRODUCT_VOICE_STARTING);
        }
        return;
    }
    if (record_when_ready && status.state == BOARD_AUDIO_ERROR && !status.pending) {
        record_when_ready = false;
    }
    product_voice_t voice = PRODUCT_VOICE_IDLE;
    if (record_when_ready || (intent == PRODUCT_VOICE_STARTING && status.pending)) {
        voice = PRODUCT_VOICE_STARTING;
    } else if (status.state == BOARD_AUDIO_RECORDING) {
        voice = intent == PRODUCT_VOICE_STOPPING ? PRODUCT_VOICE_STOPPING : PRODUCT_VOICE_RECORDING;
    } else if (status.state == BOARD_AUDIO_PLAYING || (intent == PRODUCT_VOICE_PLAYING && status.pending)) {
        voice = PRODUCT_VOICE_PLAYING;
    } else if (command_failed || status.error != ESP_OK || status.state == BOARD_AUDIO_ERROR) {
        voice = PRODUCT_VOICE_ERROR;
    } else if (status.state == BOARD_AUDIO_RECORDED) {
        voice = PRODUCT_VOICE_READY;
    }
    if (voice != PRODUCT_VOICE_STARTING && voice != PRODUCT_VOICE_STOPPING && voice != PRODUCT_VOICE_PLAYING) {
        intent = PRODUCT_VOICE_IDLE;
    }
    publish_audio(page, voice);
}
