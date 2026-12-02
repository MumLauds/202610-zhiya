idf_component_register(SRCS "pairing.c" "assignment.c" "session.c" "platform_esp.c"
    INCLUDE_DIRS "include"
    REQUIRES device_api
    PRIV_REQUIRES json esp_hw_support mbedtls)