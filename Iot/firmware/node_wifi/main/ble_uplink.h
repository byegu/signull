// node_wifi 선택 기능 (CONFIG_AIGLASS_BLE_UPLINK): Wi-Fi 엿듣기 결과를 BLE(GATT 알림)로 게이트웨이(node_gw)에 보낸다.
// 결정: docs/decisions.md G-29 (2026-11-05). Wi-Fi 로는 여전히 송신하지 않는다(엿듣기 채널을 자유롭게 고르기 위해).
#pragma once
#include <stdbool.h>
#include <stddef.h>

void ble_uplink_init(void);                         // NimBLE 시작, 광고(연결 가능), 묶음 전송 작업
bool ble_uplink_cmd(const char *cmd, const char *arg);  // UPBATCH <ms>, UPZ ON|OFF, UP OFF|ADV|IDLE|ON, UPMODE AUTO|WIN, UPINFO (USB 전용, UPINFO 제외)
void ble_uplink_status(char *buf, size_t n);        // hb 조각

// main.c 가 제공: WIN 모드에서 엿듣기를 잠깐 멈추고 다시 켠다
bool sniff_pause(void);
void sniff_resume(void);
