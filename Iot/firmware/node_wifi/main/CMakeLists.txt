set(_srcs "main.c")
if(CONFIG_AIGLASS_BLE_UPLINK)
    list(APPEND _srcs "ble_uplink.c")
endif()
# bt 는 늘 의존한다: ESP-IDF 는 의존성을 Kconfig 보다 먼저 계산해 조건부 REQUIRES 가 반영되지 않는다.
# BLE 업링크를 끈 기본 빌드(CONFIG_BT_ENABLED=n)에서는 bt 가 거의 비어 있다.
idf_component_register(SRCS ${_srcs}
                       INCLUDE_DIRS "."
                       REQUIRES aiglass_common esp_wifi esp_event nvs_flash bt)
