cmake_minimum_required(VERSION 3.16)

set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../../media_player")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
idf_build_set_property(MINIMAL_BUILD ON)
project(zhiya_h12_media_pre)

idf_build_get_property(idf_version IDF_VER)
if(NOT IDF_TARGET STREQUAL "esp32s3" OR NOT idf_version STREQUAL "v5.5.5")
    message(FATAL_ERROR "H12-PRE requires ESP32-S3 and ESP-IDF v5.5.5")
endif()
