idf_component_register(
    SRCS "voice_session.c" "voice_audio_buffer.c" "voice_multipart.c" "voice_bridge.c"
         "voice_wire_plan.c" "voice_wire_request.c" "voice_wire_send.c" "voice_wire_decode.c"
    INCLUDE_DIRS "include"
    REQUIRES board_audio device_api device_session
    PRIV_REQUIRES json)
