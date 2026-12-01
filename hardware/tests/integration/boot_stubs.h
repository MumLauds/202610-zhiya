#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ESP_OK 0
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_NO_MEM 0x101
#define portMAX_DELAY UINT32_MAX
#define CHIP_ESP32S3 9
#define ESP_LOGI(tag, ...) test_log(tag, __VA_ARGS__)
#define ESP_LOGW(tag, ...) test_log(tag, __VA_ARGS__)
#define ESP_LOGE(tag, ...) test_log(tag, __VA_ARGS__)

enum { ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_USB, ESP_RST_JTAG };

typedef int esp_err_t;
typedef int esp_reset_reason_t;
typedef struct lv_display_t lv_display_t;
typedef esp_err_t (*board_4_3c_create_ui_cb_t)(lv_display_t *);
typedef struct { int model, cores, revision; } esp_chip_info_t;

void test_log(const char *tag, const char *format, ...);
esp_err_t board_4_3c_init(board_4_3c_create_ui_cb_t create_ui);
bool board_4_3c_lock(uint32_t wait);
void board_4_3c_unlock(void);
const char *esp_err_to_name(esp_err_t error);
const char *esp_get_idf_version(void);
esp_reset_reason_t esp_reset_reason(void);
void esp_chip_info(esp_chip_info_t *info);
esp_err_t esp_flash_get_physical_size(void *chip, uint32_t *bytes);
bool esp_psram_is_initialized(void);
size_t esp_psram_get_size(void);
