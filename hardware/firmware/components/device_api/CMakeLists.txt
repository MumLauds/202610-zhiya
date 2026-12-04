idf_component_register(SRCS "http.c" "dto.c" "transport.c" "wifi.c"
    INCLUDE_DIRS "include"
    PRIV_REQUIRES http_parser json esp-tls mbedtls esp_netif esp_event esp_wifi nvs_flash esp_timer lwip)

idf_build_get_property(h13_simulation ZHIYA_H13_SIMULATION)
if(h13_simulation)
    idf_build_get_property(h13_origin ZHIYA_H11_LAB_ORIGIN)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE ZHIYA_H13_SIMULATION=1
        ZHIYA_H13_LAB_ORIGIN="${h13_origin}")
endif()
