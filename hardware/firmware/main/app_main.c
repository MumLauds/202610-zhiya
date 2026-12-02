#include "board_boot.h"
#include "esp_log.h"

#if defined(ZHIYA_READER_MODE)
#include "reader_media.h"
#include "reader_ui.h"
#ifdef ZHIYA_COMBINED_MODE
#include "h08_diagnostics.h"
#ifdef ZHIYA_H11_ONLINE
#include "h11_online.h"
#endif
#ifdef ZHIYA_PRODUCT_UI
#include "demo_audio.h"
#endif
#endif
#elif defined(ZHIYA_AUDIO_DIAG_MODE)
#include "board_audio.h"
#include "h07_audio_ui.h"
#else
#include "h02_test_ui.h"
#endif

void app_main(void)
{
#if defined(ZHIYA_READER_MODE)
    if (zhiya_board_boot(reader_ui_create) != ESP_OK) {
        return;
    }
    // Publish media queues while the reader's LVGL timer is excluded.
    if (board_4_3c_lock(portMAX_DELAY)) {
        const esp_err_t err = reader_media_start();
        board_4_3c_unlock();
        if (err != ESP_OK) {
            ESP_LOGW("zhiya_boot", "H06 media unavailable: %s", esp_err_to_name(err));
        }
    }
#ifdef ZHIYA_COMBINED_MODE
#ifdef ZHIYA_PRODUCT_UI
    if (!demo_audio_start()) {
        ESP_LOGW("zhiya_boot", "Product audio owner unavailable");
    }
#endif
#ifdef ZHIYA_H11_ONLINE
    if (!h11_online_start()) {
        ESP_LOGW("zhiya_boot", "H11 isolated mode unavailable");
    }
#endif
    h08_diagnostics_run();
#endif
#elif defined(ZHIYA_AUDIO_DIAG_MODE)
    if (zhiya_board_boot(h07_audio_ui_create) != ESP_OK) {
        return;
    }
    // Publish the worker handles before the H07 timer can poll them.
    if (board_4_3c_lock(portMAX_DELAY)) {
        const esp_err_t err = board_audio_init();
        board_4_3c_unlock();
        if (err != ESP_OK) {
            ESP_LOGE("zhiya_boot", "H07 task initialization failed: %s", esp_err_to_name(err));
        }
    }
#else
    zhiya_board_boot(h02_test_ui_create);
#endif
}
