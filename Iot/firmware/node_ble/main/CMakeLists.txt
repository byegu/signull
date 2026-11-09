set(_srcs "main.c" "chan_probe.c")
set(_reqs aiglass_common bt nvs_flash)
if(CONFIG_AIGLASS_NET_UPLINK)
    list(APPEND _srcs "net_uplink.c" "bin_fmt.c")  # defl_fixed 는 aiglass_common 으로 옮김(2026-11-05)
    list(APPEND _reqs esp_wifi esp_netif esp_event lwip)
endif()
idf_component_register(SRCS ${_srcs}
                       INCLUDE_DIRS "."
                       REQUIRES ${_reqs})

# 채널 태그 탐침 (knowledge/esp32c5_ble_controller_re.md). 디스어셈블로 확인한 라이브러리와 같을 때만 링크한다.
if(CONFIG_AIGLASS_CHAN_PROBE)
    set(_cp_lib "$ENV{IDF_PATH}/components/bt/controller/lib_esp32c5/esp32c5-bt-lib/libble_app.a")
    set(_cp_expected "8ddce4072d4182410115ce9409e3239caab0e5eae6c67745de7238c388d7c6e9")
    file(SHA256 "${_cp_lib}" _cp_actual)
    if(NOT _cp_actual STREQUAL _cp_expected)
        message(FATAL_ERROR "AIGLASS_CHAN_PROBE: libble_app.a SHA-256 ${_cp_actual} != 분석한 버전 ${_cp_expected}. "
                            "오프셋을 다시 확인하기 전에는 켜지 마세요.")
    endif()
    target_link_libraries(${COMPONENT_LIB} INTERFACE
        "-Wl,--wrap=r_ble_ll_scan_rx_pkt_in"
        "-Wl,--wrap=r_ble_ll_hci_event_send")
endif()
