#include "demo_audio.h"

#include <inttypes.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "board_4_3c.h"
#include "board_4_3c_io.h"
#include "board_audio.h"
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
#include "demo_resource_gate.h"
#endif
#include "freertos/queue.h"
#include "freertos/task.h"
#ifdef ZHIYA_H13_SIMULATION
#include "h13_voice.h"
#endif

#ifdef ZHIYA_PRODUCT_UI
#include "product_device.h"
#endif

typedef enum {
    AUDIO_INIT, AUDIO_STATUS, AUDIO_RECORD, AUDIO_STOP, AUDIO_CANCEL,
    AUDIO_REPLAY, AUDIO_CLEAR, AUDIO_TONE, AUDIO_RELEASE,
#ifdef ZHIYA_PRODUCT_UI
    AUDIO_TOUCH,
#endif
} operation_t;

typedef struct {
    operation_t operation;
    uint32_t page;
#ifdef ZHIYA_PRODUCT_UI
    product_command_t touch;
    unsigned value;
#endif
} command_t;

static const char *const names[] = {
    [AUDIO_INIT] = "init", [AUDIO_STATUS] = "status", [AUDIO_RECORD] = "record",
    [AUDIO_STOP] = "stop", [AUDIO_CANCEL] = "cancel", [AUDIO_REPLAY] = "replay",
    [AUDIO_CLEAR] = "clear", [AUDIO_TONE] = "tone", [AUDIO_RELEASE] = "release",
};

static QueueHandle_t commands;
static atomic_uint reading_page;
#ifdef ZHIYA_PRODUCT_UI
static _Atomic(QueueHandle_t) touch_queue;

bool demo_audio_page_current(uint32_t page)
{
    return page == atomic_load(&reading_page);
}

bool product_device_send(product_command_t command, uint32_t context, unsigned value)
{
    const QueueHandle_t queue = atomic_load(&touch_queue);
    const command_t item = {.operation = AUDIO_TOUCH, .page = context, .touch = command, .value = value};
    return queue && demo_audio_page_current(context) && xQueueSend(queue, &item, 0) == pdPASS;
}
#endif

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
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
    /* board_audio_release joins the worker and deletes its queues even if
     * hardware teardown reports an error. Release the reservation only then. */
    demo_resource_release(DEMO_RESOURCE_AUDIO);
#endif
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
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
        if (!demo_resource_try(DEMO_RESOURCE_AUDIO)) {
            return ESP_ERR_INVALID_STATE;
        }
#endif
        const esp_err_t err = board_audio_init();
        *started = err == ESP_OK;
#if defined(ZHIYA_H12_MOCK_MEDIA) || defined(ZHIYA_H11_ONLINE)
        if (!*started) {
            demo_resource_release(DEMO_RESOURCE_AUDIO);
        }
#endif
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
#ifdef ZHIYA_H13_SIMULATION
        if (!started && h13_voice_audio_queued()) {
            h13_voice_audio();
            continue;
        }
        const TickType_t timeout = pdMS_TO_TICKS(20) + 1;
#else
        const TickType_t timeout = started ? pdMS_TO_TICKS(20) + 1 : portMAX_DELAY;
#endif
        const bool received = xQueueReceive(queue, &command, timeout) == pdPASS;
        const uint32_t current_page = atomic_load(&reading_page);
        if (page != current_page) {
            page = current_page;
            if (started) {
                const esp_err_t err = release_audio(&started);
                printf("[DEMO audio] page changed, release=%s\n", esp_err_to_name(err));
            }
#ifdef ZHIYA_PRODUCT_UI
            product_audio_owner_reset(page);
#endif
        }
        if (!received) {
#ifdef ZHIYA_PRODUCT_UI
            product_audio_owner_poll(started, page);
#endif
            continue;
        }
        if (command.page != atomic_load(&reading_page)) {
            puts("[DEMO audio] discarded command from an earlier page");
            continue;
        }
#ifdef ZHIYA_PRODUCT_UI
        if (command.operation == AUDIO_TOUCH) {
            product_audio_owner_command(command.touch, command.value, &started);
            product_audio_owner_poll(started, page);
            continue;
        }
#endif
        const esp_err_t err = apply(command.operation, &started);
        printf("[DEMO audio] %s=%s\n", names[command.operation], esp_err_to_name(err));
#ifdef ZHIYA_PRODUCT_UI
        if (command.operation == AUDIO_RELEASE || command.operation == AUDIO_CANCEL) {
            product_audio_owner_reset(page);
        }
        product_audio_owner_poll(started, page);
#endif
    }
}

#ifndef ZHIYA_PRODUCT_UI
static
#endif
bool demo_audio_start(void)
{
    if (commands) {
        return true;
    }
    const QueueHandle_t queue = xQueueCreate(2, sizeof(command_t));
    if (!queue) {
        return false;
    }
    if (xTaskCreate(audio_owner, "demo_audio", 4096, queue, 4, NULL) != pdPASS) {
        vQueueDelete(queue);
        return false;
    }
    commands = queue;
#ifdef ZHIYA_PRODUCT_UI
    atomic_store(&touch_queue, queue);
#endif
    return true;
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
        if (!demo_audio_start()) {
            puts("[DEMO audio] owner allocation failed");
            return;
        }
    }
    const command_t command = {.operation = operation, .page = atomic_load(&reading_page)};
    if (xQueueSend(commands, &command, 0) != pdPASS) {
        puts("[DEMO audio] command queue full");
    }
}
