#pragma once

#include "board_4_3c.h"

/* Entry points call this once. A failed self-check never invokes the BSP. */
esp_err_t zhiya_board_boot(board_4_3c_create_ui_cb_t create_ui);
