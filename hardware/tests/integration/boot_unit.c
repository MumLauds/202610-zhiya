#include <assert.h>
#include <stdio.h>

#include "boot_stubs.h"

void app_main(void);

static int chip;
static uint32_t flash;
static bool psram;
static esp_err_t bsp_error, worker_error;
static unsigned bsp_calls, ui, worker, locked, flash_checks, psram_checks, serial_starts;

void test_log(const char *tag, const char *format, ...) { (void)tag; (void)format; }
const char *esp_err_to_name(esp_err_t error) { (void)error; return "error"; }
const char *esp_get_idf_version(void) { return "v5.5.5"; }
esp_reset_reason_t esp_reset_reason(void) { return ESP_RST_POWERON; }
void esp_chip_info(esp_chip_info_t *info) { *info = (esp_chip_info_t){chip, 2, 1}; }
esp_err_t esp_flash_get_physical_size(void *ignored, uint32_t *bytes)
{
    (void)ignored;
    ++flash_checks;
    *bytes = flash;
    return ESP_OK;
}
bool esp_psram_is_initialized(void) { ++psram_checks; return psram; }
size_t esp_psram_get_size(void) { return 8U * 1024U * 1024U; }

esp_err_t board_4_3c_init(board_4_3c_create_ui_cb_t create_ui)
{
    assert(++bsp_calls == 1);
    return bsp_error != ESP_OK ? bsp_error : create_ui(NULL);
}
bool board_4_3c_lock(uint32_t wait)
{
    assert(wait == portMAX_DELAY && locked == 0 && bsp_calls == 1);
    locked = 1;
    return true;
}
void board_4_3c_unlock(void)
{
    assert(locked == 1);
    locked = 0;
}

esp_err_t h02_test_ui_create(lv_display_t *display) { assert(!display && !ui); ui = 2; return ESP_OK; }
esp_err_t reader_ui_create(lv_display_t *display) { assert(!display && !ui); ui = 6; return ESP_OK; }
esp_err_t h07_audio_ui_create(lv_display_t *display) { assert(!display && !ui); ui = 7; return ESP_OK; }

esp_err_t reader_media_start(void)
{
    assert(locked == 1 && ui == 6 && !worker);
    worker = 6;
    return worker_error;
}
void h08_diagnostics_run(void)
{
    assert(!locked && ui == 6 && worker == 6);
    ++serial_starts;
}

esp_err_t board_audio_init(void)
{
    assert(locked == 1 && ui == 7 && !worker);
    worker = 7;
    return worker_error;
}

static void reset(void)
{
    chip = CHIP_ESP32S3;
    flash = 16U * 1024U * 1024U;
    psram = true;
    bsp_error = worker_error = ESP_OK;
    bsp_calls = ui = worker = locked = flash_checks = psram_checks = serial_starts = 0;
}

static void check_self_test_failure(void)
{
    app_main();
    assert(flash_checks == 1 && psram_checks == 1);
    assert(bsp_calls == 0 && ui == 0 && worker == 0 && locked == 0 && serial_starts == 0);
}

int main(void)
{
    reset();
    flash = 8U * 1024U * 1024U;
    check_self_test_failure();

    reset();
    psram = false;
    check_self_test_failure();

    reset();
    chip = 0;
    check_self_test_failure();

    reset();
    bsp_error = ESP_ERR_NO_MEM;
    app_main();
    assert(bsp_calls == 1 && ui == 0 && worker == 0 && locked == 0 && serial_starts == 0);

    for (unsigned fail = 0; fail <= 1; ++fail) {
        reset();
        worker_error = fail ? ESP_ERR_NO_MEM : ESP_OK;
        app_main();
        assert(bsp_calls == 1 && ui == EXPECTED_UI && worker == EXPECTED_WORKER && locked == 0);
#ifdef ZHIYA_COMBINED_MODE
        assert(serial_starts == 1);
#else
        assert(serial_starts == 0);
#endif
    }
    printf("PASS boot UI %u: self-test, BSP failure, one startup, worker success/failure\n", ui);
    return 0;
}
