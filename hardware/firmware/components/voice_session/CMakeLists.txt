idf_component_register(
    SRCS "voice_audio_buffer.c" "voice_multipart.c" "voice_session.c"
    INCLUDE_DIRS "include"
    PRIV_REQUIRES board_audio
)
target_include_directories(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_LIST_DIR}/../board_audio")
