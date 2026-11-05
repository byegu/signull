// node_combo: Wi-Fi 부분(wifi_part.c)과 BLE 부분(ble_part.c)이 main.c 스케줄러에 내놓는 함수.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

void wifi_init(void);
bool wifi_cmd(const char *cmd, const char *arg);   // CH, TRAFFIC, DSUM, DWIN
void wifi_filter(bool drop_beacons);
bool wifi_prepare(void);                           // START: 채널·필터
bool wifi_listen(bool on);                         // 슬롯 경계: promiscuous on/off (켤 때 대기 CH 적용)
void wifi_apply_pending(void);
uint32_t wifi_take_slot_rx(void);
uint8_t wifi_channel(void);
void wifi_add_listen_ms(uint32_t ms);
void wifi_status(char *buf, size_t n);

void ble_init(void);
bool ble_cmd(const char *cmd, const char *arg);    // DETAIL, NAMEPAT, FILTER CID
void ble_filter_all(void);
bool ble_listen(bool on);                          // 슬롯 경계: 수동 스캔 on/off
bool ble_ready(void);
uint32_t ble_take_slot_rx(void);
void ble_status(char *buf, size_t n);
