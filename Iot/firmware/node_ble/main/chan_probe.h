// chan_probe: ESP32-C5 BLE 컨트롤러 라이브러리 호출을 링커 --wrap 으로 가로채
// 광고 보고마다 컨트롤러 내부 수신 헤더(수신 채널 가설: hdr[0])를 붙이는 실험 기능.
// 근거·가설: knowledge/esp32c5_ble_controller_re.md. CONFIG_AIGLASS_CHAN_PROBE=y 일 때만 링크된다.
// 주소·페이로드는 복사하지 않는다(RSSI·데이터 길이·이벤트 타입만 대조용으로 보관).
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define CP_HDR_LEN 8
#define CP_CHAN_NONE 0xFF

typedef struct {
    uint8_t chan;             // hdr[0] (가설: 수신 채널 0–39). 보고가 수신 처리 밖에서 나오면 CP_CHAN_NONE
    uint8_t hdr[CP_HDR_LEN];  // 수신 헤더 앞 8바이트 (오프셋 검증용)
    int8_t ev_rssi;           // HCI 보고의 RSSI
    uint8_t data_len;         // HCI 보고의 데이터 길이
    uint8_t evtype;           // HCI 확장 보고 event type 하위 5비트(props)
} cp_entry_t;

#if CONFIG_AIGLASS_CHAN_PROBE
// 호스트 태스크(gap_cb)에서 호출. 보고와 RSSI·길이·타입이 맞는 항목을 앞쪽 몇 개 안에서 찾아 꺼낸다.
bool cp_match(int8_t rssi, uint8_t data_len, uint8_t props, cp_entry_t *out);
void cp_reset(void);
// hb 에 덧붙일 JSON 조각 (앞에 쉼표 포함): "cp":[rx_calls,rx_isr,ev_in_rx,ev_out_rx,multi,ring_full,
// send_fail,match,nomatch,skip]
void cp_stats_json(char *buf, size_t n);
#endif
