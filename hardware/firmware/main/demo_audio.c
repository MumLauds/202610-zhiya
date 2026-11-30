#include "demo_audio.h"

#include <inttypes.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "board_4_3c.h"
#include "board_4_3c_io.h"
#include "board_audio.h"
#include "freertos/queue.h"
#include "freertos/task.h"

typedef enum {
    AUDIO_INIT, AUDIO_STATUS, AUDIO_RECORD, AUDIO_STOP, AUDIO_CANCEL,
    AUDIO_REPLAY, AUDIO_CLEAR, AUDIO_TONE, AUDIO_RELEASE,
} operation_t;

typedef struct {
    operation_t operation;
    uint32_t page;
} command_t;

static const char *const names[] = {
    [AUDIO_INIT] = "init", [AUDIO_STATUS] = "status", [AUDIO_RECORD] = "record",
    [AUDIO_STOP] = "stop", [AUDIO_CANCEL] = "cancel", [AUDIO_REPLAY] = "replay",
    [AUDIO_CLEAR] = "clear", [AUDIO_TONE] = "tone", [AUDIO_RELEASE] = "release",
};

static QueueHandle_t commands;
static atomic_uint reading_page;

void demo_audio_page_changed(uint32_t generation)
{
    atomic_store(&reading_page, generation);
}

static esp_err_t release_audio(bool *started)
{
    if (!*started) {
        return ESP_OK;
    }
    const board_audio_status_t status = board_audio_status();
    if (status.state == BOARD_AUDIO_RECORDING || status.state == BOARD_AUDIO_PLAYING) {
        board_audio_cancel();
    }
    const esp_err_t err = board_audio_release();
    *started = false;
    if (err != ESP_OK) {
        const esp_err_t amp = board_4_3c_set_audio_amp(false);
        printf("[DEMO audio] forced PA off=%s\n", esp_err_to_name(amp));
    }
    return err;
}

static esp_err_t apply(operation_t operation, bool *started)
{
    if (operation == AUDIO_INIT) {
        if (*started) {
            const board_audio_status_t status = board_audio_status();
            return status.state == BOARD_AUDIO_ERROR ? board_audio_retry() : ESP_OK;
        }
        const esp_err_t err = board_audio_init();
        *started = err == ESP_OK;
        return err;
    }
    if (operation == AUDIO_RELEASE) {
        return release_audio(started);
    }
    if (!*started && operation != AUDIO_STATUS) {
        return ESP_ERR_INVALID_STATE;
    }
    switch (operation) {
    case AUDIO_STATUS: {
        const board_audio_status_t status = *started ? board_audio_status() :
                                            (board_audio_status_t){.state = BOARD_AUDIO_OFFLINE};
        printf("[DEMO audio] state=%d pending=%d samples=%u error=%s owner_stack_free=%u\n",
               (int)status.state, status.pending, (unsigned)status.samples,
               esp_err_to_name(status.error), (unsigned)uxTaskGetStackHighWaterMark(NULL));
        board_4_3c_log_memory();
        return ESP_OK;
    }
    case AUDIO_RECORD:
        return board_audio_record();
    case AUDIO_STOP:
        return board_audio_stop();
    case AUDIO_CANCEL: {
        const board_audio_status_t status = board_audio_status();
        if (status.pending && status.state != BOARD_AUDIO_RECORDING && status.state != BOARD_AUDIO_PLAYING) {
            return release_audio(started);
        }
        return board_audio_cancel();
    }
    case AUDIO_REPLAY:
        return board_audio_replay();
    case AUDIO_CLEAR:
        return board_audio_clear();
    case AUDIO_TONE:
        return board_audio_test_tone();
    default:
        return ESP_ERR_INVALID_ARG;
    }
}

static void audio_owner(void *arg)
{
    const QueueHandle_t queue = arg;
    uint32_t page = atomic_load(&reading_page);
    bool started = false;
    for (;;) {
        command_t command;
        const TickType_t timeout = started ? pdMS_TO_TICKS(20) + 1 : portMAX_DELAY;
        const bool received = xQueueReceive(queue, &command, timeout) == pdPASS;
        const uint32_t current_page = atomic_load(&reading_page);
        if (page != current_page) {
            page = current_page;
            if (started) {
                const esp_err_t err = release_audio(&started);
                printf("[DEMO audio] page changed, release=%s\n", esp_err_to_name(err));
            }
        }
        if (!received) {
            continue;
        }
        if (command.page != atomic_load(&reading_page)) {
            puts("[DEMO audio] discarded command from an earlier page");
            continue;
        }
        const esp_err_t err = apply(command.operation, &started);
        printf("[DEMO audio] %s=%s\n", names[command.operation], esp_err_to_name(err));
    }
}

void demo_audio_command(const char *name)
{
    operation_t operation = AUDIO_INIT;
    const size_t count = sizeof(names) / sizeof(names[0]);
    while ((size_t)operation < count && strcmp(name, names[operation]) != 0) {
        ++operation;
    }
    if ((size_t)operation == count) {
        puts("[DEMO audio] init | status | record | stop | cancel | replay | clear | tone | release");
        return;
    }
    if (!commands) {
        if (operation != AUDIO_INIT) {
            puts("[DEMO audio] offline; use audio init");
            return;
        }
        commands = xQueueCreate(2, sizeof(command_t));
        if (!commands || xTaskCreate(audio_owner, "demo_audio", 4096, commands, 4, NULL) != pdPASS) {
            if (commands) {
                vQueueDelete(commands);
            }
            commands = NULL;
            puts("[DEMO audio] owner allocation failed");
            return;
        }
    }
    const command_t command = {.operation = operation, .page = atomic_load(&reading_page)};
    if (xQueueSend(commands, &command, 0) != pdPASS) {
        puts("[DEMO audio] command queue full");
    }
}
