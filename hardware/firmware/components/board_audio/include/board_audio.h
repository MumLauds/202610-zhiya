#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

#define BOARD_AUDIO_RATE 16000U
#define BOARD_AUDIO_MIN_SAMPLES 8000U
#define BOARD_AUDIO_MAX_SAMPLES 240000U
#define BOARD_AUDIO_MAX_VOLUME 40U
#define BOARD_AUDIO_DEFAULT_VOLUME 20U
#define BOARD_AUDIO_DEFAULT_ADC_DB 18U
#define BOARD_AUDIO_DEFAULT_DAC_DB (-18)
#define BOARD_AUDIO_WAV_HEADER_BYTES 44U

typedef enum {
    BOARD_AUDIO_OFFLINE,
    BOARD_AUDIO_INITIALIZING,
    BOARD_AUDIO_IDLE,
    BOARD_AUDIO_RECORDING,
    BOARD_AUDIO_RECORDED,
    BOARD_AUDIO_PLAYING,
    BOARD_AUDIO_ERROR,
} board_audio_state_t;

typedef struct {
    board_audio_state_t state;
    esp_err_t error;
    size_t samples;
    uint16_t peak;
    uint16_t rms;
    uint16_t slot_peak[2];
    uint16_t slot_rms[2];
    uint8_t input_slot;
    unsigned adc_gain_db;
    int dac_gain_db;
    unsigned volume;
    bool muted;
    bool constant_input;
    bool clipped;
    bool pending;
} board_audio_status_t;

/* Serialize init/release with all clients. Release waits for the worker to exit. */
esp_err_t board_audio_init(void);
esp_err_t board_audio_release(void);
board_audio_status_t board_audio_status(void);
esp_err_t board_audio_retry(void);
esp_err_t board_audio_test_tone(void);
esp_err_t board_audio_psram_test_tone(void);
esp_err_t board_audio_set_input_slot(unsigned slot);
esp_err_t board_audio_set_adc_gain(unsigned db);
esp_err_t board_audio_set_dac_gain(int db);
/* Keep input readable until the snapshot has neither pending nor playing. */
esp_err_t board_audio_play_pcm(const int16_t *samples, size_t count);
/* Guard runs before starting and between I2S blocks on the codec worker.
 * Its context and playback PCM remain valid through owner release. */
typedef bool (*board_audio_live_fn)(void *context);
esp_err_t board_audio_record_guarded(board_audio_live_fn live, void *context);
esp_err_t board_audio_play_pcm_guarded(const int16_t *samples, size_t count,
                                        board_audio_live_fn live, void *context);
esp_err_t board_audio_play_wav(const void *buffer, size_t bytes);
esp_err_t board_audio_record(void);
esp_err_t board_audio_stop(void);
esp_err_t board_audio_cancel(void);
esp_err_t board_audio_replay(void);
esp_err_t board_audio_clear(void);
/* Optional bounded export for the audio owner. On accepted queue submission,
 * the callback runs at most once on the audio worker (only if still matching),
 * with stable read-only PCM16 LE.
 * It must return promptly, not call board_audio APIs, not retain the pointer,
 * and may reject (e.g. canceled ticket/allocation failure). The worker erases
 * the original recording after export attempt, including rejection. Caller
 * keeps callback/context alive until pending=false or release has joined.
 * Serialize with every H07 client. Never call from the privacy coordinator.
 * A failed queue submission does not consume the recording. */
typedef esp_err_t (*board_audio_export_fn)(void *context, const uint8_t *pcm,
                                          size_t bytes, size_t samples);
esp_err_t board_audio_export_recording(size_t expected_samples, size_t max_samples,
                                       board_audio_export_fn copy, void *context);
esp_err_t board_audio_set_volume(unsigned percent);
esp_err_t board_audio_set_mute(bool muted);
bool board_audio_wav_header(uint8_t header[BOARD_AUDIO_WAV_HEADER_BYTES], size_t samples);
bool board_audio_wav_pcm(const void *wav, size_t bytes, const uint8_t **pcm, size_t *samples);
