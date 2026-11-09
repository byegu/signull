idf_component_register(SRCS "main.c" "wifi_part.c" "ble_part.c"
                       INCLUDE_DIRS "."
                       REQUIRES aiglass_common esp_wifi esp_event nvs_flash bt)
