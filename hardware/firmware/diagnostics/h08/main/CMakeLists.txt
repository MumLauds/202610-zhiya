get_filename_component(board_main "${CMAKE_CURRENT_LIST_DIR}/../../../main" ABSOLUTE)
idf_component_register(SRCS "diagnostics.c" "${board_main}/board_boot.c" "${board_main}/h02_test_ui.c"
    "${board_main}/h02_title_font.c"
    PRIV_INCLUDE_DIRS "${board_main}"
    PRIV_REQUIRES device_api board_4_3c esp_hw_support esp_psram esp_system log spi_flash
                  esp_driver_usb_serial_jtag heap mbedtls lwip)
include("${board_main}/../cmake/h08_demo_ca.cmake")
