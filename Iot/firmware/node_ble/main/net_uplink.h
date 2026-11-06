// node_ble 선택 기능: Wi-Fi STA 로 접속해 TCP 또는 UDP 로 호스트(make live PORT=tcp:<포트>)에 줄을 보낸다 (CONFIG_AIGLASS_NET_UPLINK).
#pragma once
#include <stdbool.h>
#include <stddef.h>

#include "bin_fmt.h"

void net_init(void);                                 // 저장된 설정이 있고 NET ON 이면 접속 시작
bool net_cmd(const char *cmd, const char *arg);       // NETSSID, NETPASS, NETHOST, NET, NETINFO, NETPROTO, NETBATCH, NETFMT, NETZ (USB 전용)
void net_status(char *buf, size_t n);                 // hb 조각: "net":"off|wifi|tcp","n_net_drop":N
bool net_bin_active(void);                            // UDP + NETFMT BIN 으로 보내는 중인가
void net_obs(const bf_obs_t *o);                      // 관측 하나를 고정 레코드로 (net_bin_active 일 때)
