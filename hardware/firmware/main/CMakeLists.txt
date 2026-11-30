idf_build_get_property(mode ZHIYA_BUILD_MODE)
set(sources app_main.c board_boot.c)
set(deps board_4_3c esp_hw_support esp_psram esp_system log spi_flash)
if(mode MATCHES "^H06_" OR mode STREQUAL "DEMO_COMBINED")
    list(APPEND sources reader_ui.c reader_media.c h06_reader_font.c)
    list(APPEND deps reader_core esp_timer heap esp_rom)
elseif(mode STREQUAL "H07")
    list(APPEND sources h07_audio_ui.c h07_label_font.c h02_title_font.c)
    list(APPEND deps board_audio)
else()
    list(APPEND sources h02_test_ui.c h02_title_font.c)
endif()
if(mode STREQUAL "DEMO_COMBINED")
    list(APPEND sources demo_audio.c demo_mock.c ../diagnostics/h08/main/diagnostics.c)
    list(APPEND deps board_audio device_api esp_driver_usb_serial_jtag mbedtls lwip)
endif()
idf_component_register(SRCS ${sources} PRIV_INCLUDE_DIRS "." PRIV_REQUIRES ${deps})
if(mode STREQUAL "DEMO_COMBINED")
    target_compile_definitions(${COMPONENT_LIB} PRIVATE ZHIYA_COMBINED_MODE=1)
    include("${CMAKE_CURRENT_LIST_DIR}/../cmake/h08_demo_ca.cmake")
endif()

if(mode MATCHES "^H06_" OR mode STREQUAL "DEMO_COMBINED")
    set(reader_books 1)
    if(mode STREQUAL "H06_THREE")
        set(reader_books 3)
    endif()
    idf_build_get_property(python PYTHON)
    idf_build_get_property(build_dir BUILD_DIR)
    set(pack "${build_dir}/reader_pack")
    set(hardware "${CMAKE_CURRENT_LIST_DIR}/../..")
    set(packer "${hardware}/tools/pack_reader_demo.py")
    execute_process(COMMAND "${python}" "${packer}" --out "${pack}" --books "${reader_books}"
                    COMMAND_ERROR_IS_FATAL ANY)
    file(STRINGS "${pack}/inputs.txt" reader_inputs ENCODING UTF-8)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${packer}" ${reader_inputs}
        "${hardware}/tools/page_assets_lib.py"
        "${hardware}/tools/assets_lib.py"
        "${hardware}/mock/fixtures/storybooks.json"
        "${hardware}/mock/fixtures/story-details.json"
        "${hardware}/mock/fixtures/demo-session.json"
        "${hardware}/assets/generated/assets-manifest.json"
        "${hardware}/assets/generated-pages/pages-manifest.json")
    target_sources(${COMPONENT_LIB} PRIVATE "${pack}/reader_demo.c")
    target_compile_definitions(${COMPONENT_LIB} PRIVATE ZHIYA_READER_MODE=1)
    target_add_binary_data(${COMPONENT_LIB} "${pack}/h06_media.bin" BINARY)
elseif(mode STREQUAL "H07")
    target_compile_definitions(${COMPONENT_LIB} PRIVATE ZHIYA_AUDIO_DIAG_MODE=1)
endif()
