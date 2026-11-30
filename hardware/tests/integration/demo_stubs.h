#pragma once

#include "boot_stubs.h"

#define ESP_ERR_INVALID_ARG 0x102
#define pdPASS 1
#define pdMS_TO_TICKS(ms) (ms)

typedef uint32_t TickType_t;
typedef void *QueueHandle_t;

void board_4_3c_log_memory(void);
esp_err_t board_4_3c_set_audio_amp(bool enabled);
QueueHandle_t xQueueCreate(unsigned depth, unsigned item_size);
void vQueueDelete(QueueHandle_t queue);
int xQueueReceive(QueueHandle_t queue, void *item, TickType_t wait);
int xQueueSend(QueueHandle_t queue, const void *item, TickType_t wait);
int xTaskCreate(void (*task)(void *), const char *name, unsigned stack, void *arg,
                unsigned priority, void *handle);
unsigned uxTaskGetStackHighWaterMark(void *task);
