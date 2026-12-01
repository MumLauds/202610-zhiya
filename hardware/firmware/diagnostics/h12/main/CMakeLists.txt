idf_component_register(SRCS "diagnostics.c" PRIV_REQUIRES media_player esp_timer esp_psram)

idf_build_get_property(idf_python PYTHON)
get_filename_component(repo "${CMAKE_CURRENT_LIST_DIR}/../../../../.." ABSOLUTE)
set(generated "${CMAKE_CURRENT_BINARY_DIR}/h12-fixture")
execute_process(
    COMMAND "${idf_python}" "${repo}/hardware/tools/pack_media_pre.py" --root "${repo}" --out "${generated}"
    RESULT_VARIABLE pack_result
)
if(NOT pack_result EQUAL 0)
    message(FATAL_ERROR "H12-PRE fixture packing failed. Install hardware/tools/requirements.txt in the SDK Python environment.")
endif()
file(STRINGS "${generated}/h12_inputs.txt" fixture_inputs)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    ${fixture_inputs}
    "${repo}/hardware/tools/pack_media_pre.py"
    "${repo}/hardware/tools/pack_reader_demo.py"
    "${repo}/hardware/tools/page_assets_lib.py"
    "${repo}/hardware/assets/generated/assets-manifest.json"
    "${repo}/hardware/assets/generated-pages/pages-manifest.json"
    "${repo}/hardware/mock/fixtures/storybooks.json"
    "${repo}/hardware/mock/fixtures/story-details.json"
    "${repo}/hardware/mock/fixtures/demo-session.json"
)
target_include_directories(${COMPONENT_LIB} PRIVATE "${generated}")
target_add_binary_data(${COMPONENT_LIB} "${generated}/h12_fixture.bin" BINARY)
