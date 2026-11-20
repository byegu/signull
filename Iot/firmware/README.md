# firmware/ — 수집 노드 펌웨어 (ESP-IDF)

| 프로젝트 | 보드 | 역할 | observer_id 기본값 |
|---|---|---|---|
| `node_ble` | Seeed XIAO ESP32-C3, ESP32-C5 DevKitC-1 | 수동 BLE 스캔 (+ `MODE BEACON`: 기준 비컨 0xFFFF, `DETAIL ON`: 특성 파악 메타데이터) | `OBS-C1-BLE` (EXP-010: `ID OBS-C5-BLE`) |
| `node_wifi` | ESP32-C5 DevKitC-1 (DOIT 호환 포함) | 고정 채널 Wi-Fi 관리 프레임 관측 (수신 전용) + `TRAFFIC ON` 데이터·제어 프레임 수 집계 (0.2.0) + `DSUM ON` 데이터 프레임 송신원(토큰)별 창 집계 (0.3.0) | `OBS-C1-WIFI` |
| `node_combo` | ESP32-C5 DevKitC-1 | **BLE 수동 스캔 + Wi-Fi 엿듣기를 한 보드에서 시분할**(앱 TDM, Wi-Fi 300 ms → BLE 200 ms 반복 [시작값], `SLOT` 명령). obs/dsum/traffic 줄은 node_wifi 0.3.0·node_ble 0.2.0 과 같고, 슬롯마다 `slot` 줄 (0.1.0, G-20 B) | `OBS-C5-COMBO` |
| `node_gw` | ESP32-C5 DevKitC-1 | **BLE 중앙 게이트웨이**(G-29): `node_wifi` BLE 업링크 센서들에 연결해 받은 데이터그램을 USB 로 `{"type":"dg","link","oid","b64"}` 줄로 넘김. `SEND <oid|*> <명령>`, `GWITVL <ms>`, `GWMAX <n>`, `GWINFO`, 5 s 마다 `gw` 줄(링크별 RSSI·MTU·데이터그램·동기 오류), 연결·끊김 `gwlink` 줄 | `OBS-GW-1` |
| `components/aiglass_common` | 공통 | USB 줄 프로토콜, HMAC 토큰, 하트비트 | |

배경과 하드웨어 구성: `devices/hardware_plan.md`, 실험: `experiments/EXP-001/`. 작업 규칙: `AGENTS.md`.

## 검증 상태

| 항목 | 상태 | 날짜 |
|---|---|---|
| 빌드 (`idf.py build`) | **미검증** — 작성 환경에 ESP-IDF 없음 | 2026-10-16 |
| 실기 동작 | **미검증** — 보드 미수령 | |
| 토큰 테스트 벡터 | PC 측 값 계산 완료 (`29b21ed3e2545eab`), 보드 `SELFTEST` 미실행 | 2026-10-16 |
| node_ble 0.2.0 (C5 대상, DETAIL/NAMEPAT) — 빌드 | **통과**: ESP-IDF v5.5.6, `idf.py set-target esp32c5 && idf.py build`, 경고 없음, 앱 0x91ae0 B (파티션 43% 여유). NimBLE 확장 광고 필드명 일치 확인. 최초 빌드의 `-Wformat-truncation` 오류는 버퍼 확대로 수정 | 2026-10-28 |
| node_ble 0.2.0 — 실기 (ESP32-C5-DevKitC-1-N8R8, 칩 rev v1.2) | **동작 확인**: `idf.py flash` 성공, PING/ACK, `SELFTEST ok:true`(PC 값과 일치), `make live RECORD=0` 13 s 동안 obs 7,561건·hb `n_drop 0, n_trunc 0`, DETAIL 필드 출력 확인. 기록 안 함(기능 점검) | 2026-10-28 |
| node_wifi 0.1.0 (C5 대상) — 빌드 | **통과**: ESP-IDF v5.5.6, `idf.py set-target esp32c5 && idf.py build`, 경고 없음, 앱 0xb9240 B (파티션 28% 여유). C5 는 `SOC_WIFI_HE_SUPPORT`·`SOC_WIFI_MAC_VERSION_NUM=3` → `rx_ctrl` 은 `esp_wifi_rxctrl_t`(v3): `rssi` 8비트, `channel` **8비트**(5 GHz 번호 안 잘림), `sig_len` 14비트. `SOC_WIFI_SUPPORT_5G=1` 이라 `esp_wifi_set_band_mode` 가 실제로 링크됨(nm 확인) | 2026-10-29 |
| node_wifi 0.1.0 — 실기 (같은 C5 보드, 칩 rev v1.2) | **동작 확인**: `idf.py -p /dev/ttyACM0 flash` 성공, `PING`→pong, `SELFTEST ok:true`(29b21ed3e2545eab), START 중 `CH` → `err stop first`. 채널 1·6·11·36·44·149·157 에서 각 6 s 수신, obs 의 `channel` = 설정 채널, `n_drop 0`, `q_free 32`, 최대 약 108 obs/s(CH 6). → **5 GHz 수신 확인**(36–157). `make live … ID=OBS-C5-WIFI CH=11 RECORD=0` 으로 CH 전달·obs 330건 전부 ch 11 확인. 기록 안 함(기능 점검, 사람 많은 장소 — 집계만 확인, 토큰 미열람) | 2026-10-29 |
| node_ble 채널 탐침 (`CONFIG_AIGLASS_CHAN_PROBE`, 기본 꺼짐, C5 전용) — 빌드 | **통과**: ESP-IDF v5.5.6, 경고 없음, 앱 0x92110 B. `libble_app.a` SHA-256 `8ddce407…c6e9` 일치 확인(다르면 CMake 가 빌드 중단). ELF 에서 `r_ble_ll_scan_rx_pkt_in` 호출 1곳·`r_ble_ll_hci_event_send` 호출 54곳이 `__wrap_*` 로 연결됨 확인. 탐침 끈 기본 빌드는 0x91ae0 B(이전과 같음). 탐침 빌드 산출물: `backups/2026-11-03_node_ble_chanprobe_build/` | 2026-11-03 |
| node_ble 채널 탐침 — 실기 | **미실행**: 보드를 다른 작업(node_wifi)이 쓰는 중이라 보류. 절차: `knowledge/esp32c5_ble_controller_re.md` 5절 | |
| node_wifi 0.2.0 (`TRAFFIC` 집계) — 빌드 | **통과**: ESP-IDF v5.5.6, esp32c5, 경고 없음, 앱 0xb9700 B (28% 여유) | 2026-11-03 |
| node_wifi 0.2.0 — 실기 (같은 C5 보드) | **동작 확인**: flash 성공, `SELFTEST ok:true`, `TRAFFIC ON/OFF` ack, 잘못된 인자 `err`. `TRAFFIC ON` 에서 채널 1·6·11·36·44·149 의 데이터(ToDS/FromDS)·제어·MISC 프레임 수 증가, `n_drop 0`. `make live … TRAFFIC=1 RECORD=0` 으로 명령 전달·`traffic` 줄 화면 도착 확인. PC 802.11ac 업로드(ch 44, 약 52 Mbit/s)는 데이터 프레임 수에 안 나타남(VHT 0, MISC 0). 카운터 멈춤 후 재부팅 1회(재현 안 됨, 원인 미확인). 집계만 열람, 저장 안 함 → `knowledge/wifi_traffic_observability.md` §3 | 2026-11-03 |
| node_wifi 0.3.0 (`DSUM`) — 빌드·플래시 | **통과**: 경고 없음, 앱 0xb9e80 B (27% 여유). `SELFTEST ok:true`, `DWIN 50`→err, `DWIN 500`→ack, `DSUM MAYBE`→err, `DSUM ON/OFF`→ack, hb 에 `dsum`·`dwin_ms`·`n_dsum_out`·`n_dtab_full`. **DSUM 수신 실기는 미확인** — 작업 장소(사무실)가 승인 범위 밖이라 실행하지 않음. 연구실에서 첫 확인 | 2026-11-03 |
| node_combo 0.1.0 — 빌드·플래시 | **통과**: ESP-IDF v5.5.6, 경고 없음, 앱 0x101e10 B (큰 단일 앱 파티션 1.5 MB, 31% 여유). `SELFTEST ok:true`. hb 454 B(512 B 이내) | 2026-11-03 |
| node_combo 0.1.0 — 실기 기능 점검 (연구실, 기록 안 함) | **동작 확인**: `SLOT 200 300` 12 s: BLE obs 1,605·Wi-Fi 관리 obs 287·dsum 13, slot 줄 BLE 24개(평균 listen 201 ms)·Wi-Fi 24개(309 ms), START 중 `CH 1` → 다음 Wi-Fi 슬롯부터 ch1 (err 없음), `n_drop`·`ble_n_drop`·`n_trunc`·`n_slot_fail` 0. `SLOT 0 500`(Wi-Fi 만) 8 s: obs 287, `SLOT 500 0`(BLE 만) 8 s: obs 2,522. **수신 시간 1초당** BLE 333/s(시분할) vs 312/s(단독), Wi-Fi 39/s vs 35/s(채널 6·1 섞임) → 시분할의 손실은 대체로 듣는 시간 비율만큼으로 보임(기능 점검, 측정 아님) | 2026-11-03 |
| node_combo 0.1.1 (Wi-Fi 슬롯 ±jitter) — 빌드·플래시·실기 | **통과**: 경고 없음, 앱 0x101ef0 B. 0.1.0 의 고정 슈퍼프레임(520 ms, 기록 20261103T050542Z)이 1 s 간격 광고 기기와 맞물려 광고가 8 s 씩 연달아 Wi-Fi 슬롯에만 떨어진 것을 기록의 slot 줄로 확인(예측한 광고 시각이 Wi-Fi 슬롯이면 미수신, BLE 슬롯이면 수신) → Wi-Fi 슬롯 = 300 ± 100 ms 무작위. 실기 12 s: Wi-Fi listen 208–399 ms, 슈퍼프레임 420–610 ms, `n_slot_fail`·drop 0 | 2026-11-03 |
| node_ble 0.2.0 — XIAO ESP32-C3 실기 (칩 rev v0.4) | **동작 확인**: 별도 빌드 폴더 `build_c3`·`sdkconfig.c3`(C5 설정 유지), 경고 없음, 앱 0x6b210 B (58% 여유). `SELFTEST ok:true`, 8 s 스캔 obs 837건, `n_drop 0`, `n_trunc 0`. 기록 안 함 | 2026-11-03 |
| node_ble 0.3.0-net (`NET_UPLINK`, XIAO C3) — 빌드·플래시 | **통과**: `build_c3net`·`sdkconfig.c3net`(기본 빌드와 분리), 경고 없음, 앱 0xf2750 B (큰 단일 앱 파티션, 35% 여유). USB 로 `SELFTEST ok`, `NETINFO`→net 줄, `NETHOST 1.2.3`→err, 키 없이 `KEYSAVE`→err, hb `net:"off"`. **Wi-Fi 접속·TCP 전송은 실기 미확인**(공유기 설정 전). 공통 코드 변경 뒤 node_ble(C5)·node_wifi·node_combo 다시 빌드, 경고 없음 | 2026-11-03 |
| node_ble 0.3.1-net (묶음 전송·IDSAVE) — 빌드·플래시 | **통과**: 경고 없음, 앱 0xf2c10 B. hb `net_batch_ms 150`, `n_net_flush`. `ID OBS-IDTEST` + `IDSAVE` → 재부팅 후 pong observer_id = OBS-IDTEST (저장 확인, 이후 OBS-C1-BLE 로 되돌림). Wi-Fi·TCP 실기는 아직(핫스팟 설정 전) | 2026-11-03 |
| node_ble 0.3.x-net (`build_c3net`, 2026-11-03 15:43 빌드, 이후 소스 변경 없음) — XIAO C3 rev v0.4 플래시 | **통과**: 보드에 node_ble 대신 Arduino 펌웨어가 있어 전체 덤프(`backups/2026-11-04_c3_arduino_flash_dump/`) 후 `write_flash @flash_args`, 해시 확인. PING→pong(`OBS-C1-BLE`), `SELFTEST ok:true`(29b21ed3e2545eab), NETINFO `on:false, ssid_set:false`, hb `net:"off"`, `net_batch_ms 150`. **Wi-Fi·TCP 실기는 아직**(노트북 핫스팟 설정 전, EXP-014 0-1) | 2026-11-04 |
| aiglass_common `ag_emit_line`: NET_UPLINK 빌드는 USB 쓰기 0 대기 (2026-11-04) — node_ble 0.3.1-net 재빌드·플래시 (XIAO C3 rev v0.4, `node_ble.bin` SHA-256 `274255f2…2b29`, 경고 없음, 35% 여유) | **동작 확인**: 수정 전 USB 를 읽는 호스트가 없을 때 TCP 수신 약 12 obs/s(25 s 311건), hb 미수신(hb 작업이 출력 잠금에서 굶은 것으로 추정). 수정 후 같은 조건(USB 꽂힘·안 읽음, Wi-Fi 만 수신) 45 s: hb 5 s 마다 9건, `n_out` 1,951 = 받은 obs 1,951, `n_drop`·`n_net_drop` 0, 약 45 obs/s. 펌웨어 버전 문자열은 그대로(0.3.1-net) — 다음 변경 때 올릴 것. node_wifi·node_combo 는 영향 없음(네트워크 전송 없음 → 기존 50 ms 대기 유지), 재빌드 안 함. 기록 안 함(기능 점검, obs 수만 셈) | 2026-11-04 |
| node_ble **0.3.2-net** — aiglass_common `ag_emit_line`: 본문+"\n" 을 한 번에 USB 로 씀(드라이버 쓰기는 전부/없음 → 따로 쓰면 0 대기에서 줄이 붙어 깨짐), USB 로 빠진 줄 수 `n_usb_drop`(hb, NET 빌드) (2026-11-04) | **통과**: 경고 없음, 앱 0xf2ce0 B(35% 여유), `node_ble.bin` SHA-256 `1d487e77…`. OBS-C2-BLE(XIAO C3, 안테나 있음) 플래시(NVS 설정 유지). NET ON·FILTER ALL·START 상태 USB 30 s: 정상 줄 3,555 / 깨진 줄 0 / 빈 줄 0, `n_usb_drop` 0 (수정 전 같은 조건 854 줄 중 446 줄 파싱 실패). node_wifi·node_combo 는 같은 공통 코드를 쓰지만 다시 빌드하지 않음(NET 없음 → 50 ms 대기 유지, 다음 빌드 때 한 번 쓰기로 바뀜). OBS-C1-BLE 는 아직 0.3.1-net | 2026-11-04 |
| node_ble **0.4.0-net** — `NETPROTO TCP|UDP`, `NETBATCH`, `NETFMT FULL|SHORT`, `NETZ ON|OFF`(작은 deflate `defl_fixed.c`, ROM tdefl 은 작업 메모리 167,744 B 필요·남은 힙 35,268 B 라 불가), UDP 데이터그램 머리말(boot_id·seq), hb `net_proto`·`n_dgram`·`b_raw`·`b_tx` (2026-11-04) | **통과**: 경고 없음, 앱 0xf4140 B, `node_ble.bin` SHA-256 `c0d79046…`. PC 검증 `tests/test_fw_defl.py`(gcc + Python zlib 왕복). 실기(OBS-C2-BLE): UDP 전체/짧은/짧은+압축 각 20 s 유실 0, 관측 전달 100%, 관측당 269/81/36 B. 수신 쪽 `tools/aiglass/net_udp.py`, 중계 `make net-relay UDP=1`. `make live PORT=udp:<포트>` 는 2026-11-04 추가(`tests/test_live_udp.py`, 실기 미확인) | 2026-11-04 |
| node_ble **0.5.0-net** — `NETFMT BIN`(이진 고정 형식, `bin_fmt.c`: 버퍼에 고정 레코드 ≈20 B, 데이터그램 ver 2 에서 토큰·속성 데이터그램 내 사전 + pdu·이름 패턴 미리 정한 번호표) (2026-11-04) | **통과**: 경고 없음, 앱 0xf4d20 B, `node_ble.bin` SHA-256 `16e3028b…`. PC 왕복 `tests/test_fw_binfmt.py`(gcc ↔ `net_udp.decode_bin`). 실기(OBS-C2-BLE): 깨진 데이터그램 0, 관측 전체 키 복원, 전송 12.6–13.4 B/obs, 1 s 묶음 실제 주기 1.00 s | 2026-11-04 |
| node_ble **0.5.1–0.5.3-net** — 이진 형식: 원문을 모으다 바로 사전 부호화해 송신 대기열에 쌓고 묶음 주기마다 한꺼번에 보냄(`n_early`), send() ENOMEM 재시도(`n_retry`), 버퍼 24→16 KB(원문 3 KB×2 + 대기열 10 KB, 텍스트 8 KB×2), `CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM` 10→6, NETINFO `heap_min`·`n_sfail`·`last_errno` (2026-11-04) | **통과**: 경고 없음, 0.5.3 앱 0xf5050 B, `node_ble.bin` SHA-256 `7be38f74…`. 실기(OBS-C2-BLE): 1 s·2 s 묶음 재시도·송신 실패 0, 전달 100%, 최소 힙 약 19.4 KB(0.5.1·0.5.2 는 2 s 묶음에서 힙 부족으로 send() 실패). 관측 280/s 이상에서 2 s 묶음이 약 1.6 s 로 앞당겨짐 | 2026-11-04 |
| node_ble **0.5.4-net** — 기본값을 G-27 결정으로: `NETPROTO UDP`·`NETFMT BIN`·`NETZ OFF`·`CONFIG_AIGLASS_NET_BATCH_MS=1000`(범위 20–5000) (2026-11-04) | 빌드 **통과**: 경고 없음, 앱 0xf5000 B, `node_ble.bin` SHA-256 `996c3e12…`. **플래시 안 함**(보드 분리 상태). 이미 설정이 저장된 보드는 저장값을 따르므로 `make net-setup` 을 다시 하거나 USB 로 NETBATCH 1000 을 보낸다(OBS-C2-BLE 는 현재 2000 저장) | 2026-11-04 |
| **node_wifi 0.4.0-ble** (`CONFIG_AIGLASS_BLE_UPLINK`, `build_c5ble`·`sdkconfig.c5ble`·`sdkconfig.defaults.ble`) — Wi-Fi 엿듣기(송신 없음) + BLE 주변기기 업링크(G-29): 모든 줄을 1 s 묶음·deflate(`defl_fixed`, aiglass_common 으로 옮김) 데이터그램으로 만들어 GATT 알림 스트림 `[A5 5A][len][데이터그램]` 으로 보냄. 명령 `UPBATCH`·`UPZ`·`UPINFO`, hb `up`·`n_dgram`·`n_up_drop`·`n_up_retry`·`b_tx` (2026-11-05) | **빌드 통과**(경고 없음, 앱 0x112a40 B, 27% 여유, SHA-256 `c0226b6f…`), BT 끈 기본 node_wifi 빌드도 통과. **플래시·USB 확인**(ESP32-C5 rev v1.2, 이전 node_combo 대체): `SELFTEST ok`, ID `OBS-C1-WIFI` IDSAVE, `UPINFO` 정상(연결 없음), CH 6 START 15 s 동안 obs 475·n_drop 0·hb `up:"adv"` → BLE 광고 중 엿듣기 동작. **BLE 광고의 실제 송출·게이트웨이 연결·전송은 미확인**(게이트웨이 보드 없음, Windows PowerShell 5 는 WinRT 이벤트를 못 받아 노트북 확인 실패) | 2026-11-05 |
| **node_gw 0.1.0** (새 프로젝트, ESP32-C5) — BLE 중앙 게이트웨이 (2026-11-05) | **빌드 통과**(경고 없음, 앱 0xa5e50 B, 56% 여유). 실기 미확인(두 번째 C5 필요) | 2026-11-05 |
| aiglass_common: `defl_fixed` 를 node_ble 에서 공통으로 옮김, `ag_emit_line` 긴 줄(> 1 KB)은 1 KB 씩 나눠 USB 로 씀(node_gw 데이터그램 줄) (2026-11-05) | node_ble `build_c3net` 다시 빌드 통과(0xf5020 B), `tests/test_fw_defl.py` 경로 수정 후 통과. node_combo 는 다시 빌드하지 않음 | 2026-11-05 |
| **node_gw 0.1.1** + node_wifi 0.4.0-ble 실기 (2026-11-05) | **동작 확인**: 0.1.0 은 공통 코드가 on_start 뒤에 started 를 켜서 스캔이 시작되지 않음 → 자체 실행 플래그로 고침(0.1.1, SHA-256 `e694fd4c…`). 연결·구독 1.6 s(MTU 247), `SEND <oid> START/STOP` ack, 25 s 데이터그램 83개 유실 0, 원문 2,925 B → 전송 449 B(deflate), USB 대조 같은 관측 898/906. EXP-016 9창(간격 50/100/400 ms) 유실 0·끊김 0 | 2026-11-05 |
| **node_wifi 0.5.0-ble** — 관측 줄 `wifi_seq`(802.11 일련번호, 머리 정보), `UP OFF\|ADV\|IDLE\|ON`, `UPMODE AUTO\|WIN`(WIN = 묶음 송신 중 엿듣기 멈춤, `sniff_pause/resume`), 묶음마다 `upburst` 줄, hb `upm`·`upwin`·`gap_ms` (2026-11-05, `docs/planning/c5_ble_uplink.md`) | **통과·실기 기능 점검**(경고 없음, 앱 0x112f90 B, SHA-256 `58de0ffb…`, 기록 안 함): 모든 obs 에 `wifi_seq`; 게이트웨이 간격 400 ms 에서 AUTO 송신 호출 1–2 ms, WIN 은 묶음마다 약 399 ms 엿듣기 멈춤; IDLE 연결 유지·데이터 없음; ADV 연결 끊고 연결 불가 광고(게이트웨이 재연결 안 함); OFF 광고 중단; 다시 ON 자동 재연결·데이터 재개. BT 끈 기본 node_wifi 도 같은 main.c(`wifi_seq` 포함) — 다시 빌드할 때 반영 | 2026-11-05 |
| **SYNC 1단계** — aiglass_common `SYNC <t_ref_ms> [src]` → `{"type":"sync","observer_id","t_ref_ms","t_dev_ms","src","n"}`(받은 순간 기기 시각; 답이 늦게 가도 추정에 영향 없음). node_gw 0.3.0: 5 s 마다 준비된 센서 링크에 `SYNC <t_gw> gw`. 호스트 `make live` 가 연결 보드마다 `live.sync_s`(기본 5 s) 간격으로 `SYNC <ms> host`(옛 펌웨어가 err 로 답하면 그 보드엔 중단). 분석 `make sync-check FILE=…` (`tools/aiglass/timesync.py`: 오프셋 = min(t_dev − t_ref), 퍼짐, 드리프트, 센서→게이트웨이→노트북 연결) (2026-11-05) | **빌드 통과**(모두 경고 없음): node_wifi **0.5.1-ble** 0x1177e0 B SHA-256 `4d1f6b86…`, node_gw **0.3.0** 0xa6080 B `7970c18f…`, node_ble **0.5.5-net** 0xf5180 B `9a93d21c…`. `tests/test_timesync.py`(손 계산) 포함 `make test` 105 통과. **실기**: OBS-C1-WIFI 에 0.5.1-ble 플래시, USB 로 SYNC 20회(0.5 s 간격) → sync 20줄, d 퍼짐 3 ms(기능 점검, 기록 안 함). **게이트웨이 경유(`src gw`)·연결 비교·C3 는 미확인**(게이트웨이·C3 보드 미연결, node_gw 0.3.0·node_ble 0.5.5-net 플래시 안 함) | 2026-11-05 |
| **보드 식별** — aiglass_common: `hello`·`pong` 에 `hw`(보드 태그 = SHA-256("aiglass-hw-v1"+칩 MAC) 앞 4바이트, MAC 원문은 안 냄)·`chip`, `pong` 에 `fw`. node_wifi **0.5.2-ble**, node_gw **0.3.1**, node_ble **0.5.6-net**. 호스트 `make board-id PORT= [ID=] [FORCE=1]`(`tools/aiglass/board_id.py`): 대장 `devices/boards.csv` 와 중복 검사 → `ID`·`IDSAVE` → RTS 재시작 → 저장 확인 → 대장·`devices/collectors/<ID>.md`. `make net-setup` 도 대장이 있으면 같은 중복 검사. 이름 제안: BLE 센서 OBS-B01…, Wi-Fi 센서 OBS-W01…, 게이트웨이 OBS-GW-1… (2026-11-05) | **빌드 통과**(경고 없음): node_wifi 0x1178f0 B SHA-256 `a3ab379f…`, node_gw 0xa6250 B `adff5b05…`, node_ble 0xf5280 B `11337b0d…`. `tests/test_board_id.py` 포함 `make test` 110 통과. **실기**: C5 센서에 0.5.2-ble 플래시, `make board-id PORT=/dev/ttyACM0` → hw `9e290fb2`, 현재 ID OBS-C1-WIFI, 제안 OBS-W01. RTS 재시작 후 t_dev 초기화·저장 ID 유지 확인. **ID 는 아직 주지 않음**(사용자 지시: C3·C5 연결 후 일괄). node_gw·node_ble 은 플래시 안 함 | 2026-11-05 |
| **실험실 준비** — node_ble 0.5.6-net 에 `MODESAVE`(BEACON 저장 시 부팅하면 혼자 비컨, `beacon_auto` 줄). 호스트 `make board-setup`(굽기 → ID → 실험 키 → C3 Wi-Fi / 비컨 저장), `make usb-attach`, `make hotspot` (2026-11-05) | node_ble 다시 빌드 **통과**(경고 없음, 0xf5400 B, SHA-256 `7d0cad7c…`). C5 센서로 board-setup 굽기 단계(같은 0.5.2-ble 다시 굽기·이름 확인)와 잘못된 칩 감지(`--chip esp32c3` → "This chip is ESP32-C5") 확인. **MODESAVE·비컨 자동 시작은 C3 실기 미확인**(C3 미연결) | 2026-11-05 |
| 관찰: C5 센서(node_wifi 0.5.2-ble, START 안 함) USB 명령 무응답 (2026-11-05) | 약 1 시간 놓아 둔 뒤 PING 에 답이 없음, RTS 재시작으로 바로 회복(ID·설정 유지). **원인 미확인**(USB 쓰기 대기·호스트 포트 닫힘 상태 의심, 재현 안 해 봄). `make board-id`·`board-setup` 은 무응답이면 한 번 재시작 후 다시 묻게 함 | 2026-11-05 |
| **팀 저장소 내보내기** `make export-iot DEST=…/S15P31B104/Iot` + `make fw-build ROLE=c3\|c5\|gw\|all` (2026-11-05) | 내보낸 Iot/ 에서 `make check`·`make test`(112, 예시 데이터 자동 생성 후 4 건 건너뜀 — preprocess·metrics 전)·`make validate`·`make fw-build`(3종 경고 없음, 1분 30초)·`make board-id`·`make hotspot`·`make usb-attach` 동작 확인 | 2026-11-05 |
| **내보내기 확장(실험실 재구축)** — 지식 노트·설계 문서·스킬·data PROVENANCE·합성 예시·결과 latest·보고서까지, 제3자 토큰 거름(설정에 없는 16 hex 토큰: 데이터 파일 1개 이상·문서 5개 초과면 제외), `make privacy-check`·`make setup-idf`, `make check` 보드·수집 도구 점검 (2026-11-05) | Iot/ 에서 `make check`·`make test`(114, 3 건너뜀 — preprocess 전)·`make privacy-check`(0)·`make validate` 통과. 결과 10개(EXP-010 1, EXP-011 9) 제외됨 | 2026-11-05 |
| **보드 세팅 줄임 명령** `make ble [번호]`·`make wifi [번호]`·`make gw [번호]`·`make beacon` + `force`·`noflash` 단어(대시 붙여도 됨, `make ble -- 1 --force`) → `board-setup` ROLE=c3·c5·gw·beacon, 번호 → OBS-B0n·OBS-W0n·OBS-GW-n. EXP 기본 `LAB_EXP`(EXP-015-multi-uplink), HOST 기본 `LAB_HOST`(192.168.137.1), PORT 는 /dev/ttyACM* 가 하나면 자동, 핫스팟 이름은 `SSID=` 또는 `~/.config/aiglass/wifi.ssid`(저장소 밖)·`AIGLASS_WIFI_SSID`. GNU make 는 `make ble 1 --force` 를 자기 옵션으로 보고 거부해서 단어로 받음 (2026-11-06) | `tests/test_board_short.py` 포함 `make test` 128 통과. **실기**(OBS-B01, hw ac07d87b): `make ble 2 noflash` → 대장 중복으로 멈춤(보드 변경 없음), `make ble 1 noflash` → ID 유지·대장 같은 짝·Wi-Fi 설정·실험 키 저장·보드 IP 받음. `make wifi`·`make gw`·`make beacon` 은 `make -n` 펼침만 확인(실기 미확인) | 2026-11-06 |
| node_ble **0.5.7** — `ADVCH 0|37|38|39`(비컨 광고 채널, NimBLE channel_map), `SCANCH 0|37|38|39`(스캔 채널, **C3 전용**, 헤더 없는 컨트롤러 함수 `esp_ble_scan_channel_setting`, `knowledge/esp32c3_ble_scan_channel_fix.md`), hb·pong 에 `adv_ch`·`scan_ch`. 저장 안 함. 호스트 `make board-setup ROLE=c5beacon`, `make scanch-test` (2026-11-06) | **빌드 통과**(경고 없음): C3 `build_c3net` 0.5.7-net 0xf5590 B SHA-256 `e0bd7694…`(ELF 에 `esp_ble_scan_channel_setting` 링크 확인), C5 `build` 0.5.7 0x96ec0 B `22c0ac4c…`. `tests/test_scanch.py` 포함 `make test` 132 통과. **실기 미확인**(플래시 안 함, SCANCH 실제 고정 여부는 EXP-019) | 2026-11-06 |
| node_ble **0.5.8-net** — 이진 업링크 광고 상세 확장(데이터그램 **ver 3**, `NETDETAIL ON|OFF`, NVS `det`, 기본 OFF = ver 2 그대로), USB DETAIL 에 `ble_name_len` 추가 (2026-11-20, S15P31B104-239) | **빌드 통과**(경고 없음): C3 `build_c3net` 0xf5a80 B(34% 여유) SHA-256 `68c30c8d…`, C5 `build`(굽지 않음) 0x96ef0 B. PC 시험 `tests/test_fw_binfmt.py`(ver 2 바이트가 상세 유무와 무관 = 0.5.7 호환, ver 3 왕복, 데이터그램 ≤ 1,400 B, 켠 직후 상세 없는 레코드) 통과. **OBS-B01 굽기**(NVS 보존: ID·키·SSID/비밀번호·HOST 192.168.137.1:7777·UDP·BIN·1000 ms·압축 끔 그대로), `make board-id` → 0.5.8-net·OBS-B01. USB 실기 60 s(DETAIL ON): obs 15,090(251/s), 깨진 줄·`n_drop`·`n_trunc`·`n_usb_drop` 0, 상세 키(`ble_addr_kind`·`ble_data_len`·`ble_ad_types`·`ble_flags`·`ble_mfg_len`·`ble_name_len`) 모두 출력, 힙 최소 29.9 KB. `NETDETAIL` 잘못된 인자 err, 재부팅 뒤 저장값 유지. Wi-Fi 실송신(2.4 GHz 핫스팟 → `win_relay` → WSL, 수신은 이 판 `net_decode`): OFF(ver 2) 60 s 데이터그램 271(4.5/s)·관측 15,831·seq 유실 0·최대 1,376 B·13.2 B/관측, ON(ver 3) 120 s 데이터그램 435(3.6/s)·관측 28,158 전부 상세 7키 복원·seq 유실 0·최대 1,376 B(p50 1,285)·15.6 B/관측, 두 경우 `n_drop`·`n_net_drop`·`n_sfail`·`n_retry`·`n_early` 0, 힙 최소 23.4 → 22.9 KB. 설치된 센서 연결 프로그램 `net_decode.py` 가 옛 판(ver 1·2 만)이라 보드는 `NETDETAIL OFF`(ver 2)로 둠. 되돌리기: 연구 작업공간 `backups/2026-11-20_node_ble_058_pre/build_c3net_057/`(0.5.7-net, SHA-256 `e0bd7694…`)에서 `esptool write_flash @flash_args` | 2026-11-20 |
| 연결 메모 | 최초 연결 시 "USB" 포트가 Windows 에 안 잡혀 BOOT+RESET(다운로드 모드)로 잡음. WSL 재시작 후에는 `usbipd detach` → `attach` 필요 | 2026-10-28 |

빌드하면서 확인할 것 (API 이름·필드는 ESP-IDF 버전마다 다를 수 있음):
- `usb_serial_jtag_vfs_use_driver()` (IDF 5.3+ 헤더 `driver/usb_serial_jtag_vfs.h`)
- NimBLE `ble_gap_ext_disc`, `struct ble_gap_ext_disc_desc` 필드(`props`, `legacy_event_type`), `BLE_GAP_SCAN_ITVL_MS`, `BLE_GAP_ADV_ITVL_MS`
- ESP32-C5 `wifi_promiscuous_pkt_t.rx_ctrl` 의 `rssi`, `channel`, `sig_len` 필드, `esp_wifi_set_band_mode`, 5 GHz 채널에서 `esp_wifi_set_channel` 동작
- `mbedtls_md_hmac` (IDF 6.x 의 mbedTLS 변경 영향 미확인 → **v5.5 계열 권장**)

## 빌드·업로드

ESP-IDF **v5.5.2 이상, v5.5 계열** 권장 (C5 v1.0 은 v5.5.2+ 필요, C3 v1.1 은 v5.2+ 필요 — ESP-IDF COMPATIBILITY.md).

```bash
. $IDF_PATH/export.sh

cd firmware/node_ble
idf.py set-target esp32c3
idf.py build
idf.py -p /dev/ttyACM0 flash        # Windows: -p COMx

# 같은 node_ble 을 ESP32-C5 DevKitC-1 에 올릴 때 (EXP-010)
idf.py set-target esp32c5 && idf.py build && idf.py -p /dev/ttyACM0 flash

cd ../node_wifi
idf.py set-target esp32c5
idf.py build
idf.py -p /dev/ttyACM1 flash        # C5 는 보드의 "USB"(칩 내장 USB) 포트 사용
```

```bash
cd firmware/node_combo                # BLE + Wi-Fi 시분할 (같은 C5 보드에 올리면 node_wifi 를 대체)
idf.py set-target esp32c5 && idf.py build && idf.py -p /dev/ttyACM0 flash
```

`menuconfig` 의 "AI glasses lab" 메뉴에서 기본 observer_id, 스캔 간격, 기본 채널, 국가 코드(KR)를 바꿀 수 있다.
빌드 산출물(`build/`, `sdkconfig`)은 `.gitignore` 로 제외된다.

## 프로토콜 (USB Serial/JTAG, 115200 무관, 줄 단위)

호스트 → 노드 (대소문자 무관, START 전에 설정):

| 명령 | 노드 | 설명 |
|---|---|---|
| `PING` | 공통 | 상태 응답 (`pong`: observer_id, 보드 태그 `hw`, `chip`, `fw` — 보드 식별 펌웨어부터) |
| `ID <observer_id>` | 공통 | config.json `observers[].id` 로 설정 |
| `KEY <64 hex>` | 공통 | 실험 키(`~/.config/aiglass/keys/<EXP>.key`) 를 RAM 에만 설정. 되울리지 않음 |
| `KEYCLEAR` | 공통 | 키 삭제 |
| `SELFTEST` | 공통 | 테스트 벡터 토큰 계산 → `ok:true` 면 PC `anonymize` 와 같은 토큰 |
| `START` / `STOP` | 공통 | 관측 시작·중지 (스캔 노드는 KEY 필수) |
| `SYNC <t_ref_ms> [src]` | 공통 | 시각 맞추기: 받은 순간의 기기 시각을 붙여 `sync` 줄로 답함(`src` 기본 host, node_gw 는 `gw`). 언제든 가능(START 중 포함). 분석 `make sync-check` |
| `MODE SCAN` / `MODE BEACON` | node_ble | 스캐너 / 기준 비컨 |
| `MODESAVE` | node_ble | 지금 모드를 저장. BEACON 이 저장돼 있으면 부팅 때 혼자 비컨 시작(`beacon_auto` 줄, 키 불필요). 해제: `STOP` → `MODE SCAN` → `MODESAVE` (0.5.6-net, `make board-setup ROLE=beacon`) |
| `FILTER ALL` / `FILTER CID 05D6,FFFF` | node_ble | 전부 출력(EXP-001 기본) / Company ID 일치만 |
| `DETAIL ON` / `DETAIL OFF` | node_ble | 특성 파악용 메타데이터 덧붙임 (아래 표). 기본 OFF |
| `NAMEPAT heycyan,x01` / `NAMEPAT` | node_ble | Local Name 부분 문자열 패턴(최대 4개, 소문자 비교). 일치 시 `ble_name_pattern=P<번호>`, 이름 원문은 출력 안 함. 인자 없으면 비움 |
| `CH <n>` | node_wifi | 관측 채널 (STOP 상태에서만) |
| `FILTER ALL` / `FILTER NOBEACON` | node_wifi | 비컨 포함 / 비컨 제외 |
| `DSUM ON` / `DSUM OFF` | node_wifi 0.3.0 | 데이터 프레임을 송신 주소(A2)별로 DWIN 창 동안 집계해 창마다 `dsum` 줄(주소는 토큰). STOP 상태에서만, 기본 OFF. 거르지 않음 |
| `DWIN <ms>` | node_wifi 0.3.0 | dsum 창 길이 100–5000 ms (기본 500). `make live` 는 config `live.dsum.window_ms` 를 보냄 |
| `TRAFFIC ON` / `TRAFFIC OFF` | node_wifi 0.2.0 | 데이터·제어·MISC 프레임도 받아 **수만** 집계(STOP 상태에서만, 기본 OFF). 주소·내용은 읽지 않음 → 5 s 마다 `traffic` 줄 |

노드 → 호스트 (JSON Lines, `type` 으로 구분. JSON 이 아닌 줄은 로그이므로 무시):

| type | 내용 |
|---|---|
| `hello` | 부팅 시 펌웨어 이름, observer_id, IDF 버전 |
| `obs` | 관측 1건. `observer_id, t_dev_ms, modality, device_token, rssi_dbm, channel` + `ble_*` 또는 `wifi_*` (observations.csv 컬럼명) |
| `hb` | 5 s 하트비트: 수신·출력·버림·필터 수, 큐 여유 (node_wifi 0.2.0: `traffic` true/false) |
| `dsum` | node_wifi `DSUM ON` 일 때 창마다 송신원별 1줄: `t_dev_ms`(창 끝), `win_ms`, `channel`, `device_token`, `n`, `n_null`, `n_tods`, `n_fromds`, `bytes`, `rssi_mean`(0.1 dB), `rssi_max`, `rssi_min`, `fmt_mask`(bit = `cur_bb_format`), `wifi_oui`(전역 주소일 때), `wifi_mac_randomized`. 창 표 16개 초과 송신원은 hb `n_dtab_full`. 분석: `make live-dsum`, `make live-onset` |
| `traffic` | node_wifi `TRAFFIC ON` 일 때 hb 와 함께 5 s 마다. **부팅 후 누적값**: `n_data`, `n_qos`, `n_nullfn`(Null·QoS Null), `n_ctrl`, `data_bytes`(MPDU 길이 합), `n_dir`[ToDS·FromDS 비트 0..3], `n_data_rssi`[≥-40, -55~-40, -70~-55, <-70 dBm], `n_misc`(MIMO 등 디코드 못 함, 길이만), `n_misc_rssi`, `n_fmt`[`cur_bb_format` 0..7: 11b,11g,HT,VHT,HE_SU,HE_MU,HE_ERSU,HE_TB]. 분석: `make live-traffic` |
| `ack` / `err` / `pong` / `selftest` | 명령 응답 |

- `DETAIL ON` 때 node_ble `obs` 에 붙는 필드 (모두 메타데이터, 값 원문 없음 — `make live` 기록 전용, `observations.csv` 스키마 밖):

  | 필드 | 내용 |
  |---|---|
  | `ble_addr_kind` | `public` / `random_static` / `rpa` / `nrpa` (랜덤 주소 상위 2비트, Core Spec Vol 6 Part B 1.3). 주소 자체는 토큰만 |
  | `ble_adv_props` | HCI 확장 광고 보고 event properties (bit0 연결 가능, bit1 스캔 가능, bit2 지향, bit3 스캔 응답, bit4 legacy) |
  | `ble_primary_phy` / `ble_secondary_phy` | `1M` / `2M` / `coded` |
  | `ble_adv_sid`, `ble_periodic_itvl` | 확장 광고 SID, 주기 광고 간격(1.25 ms 단위, 0 = 없음) |
  | `ble_data_status`, `ble_data_len` | 0 완료 / 1 이어짐 / 2 잘림, 광고 데이터 길이(바이트) |
  | `ble_ad_types` | AD 구조 타입 번호 목록 (예 `01;03;09;FF`). 이름(08/09)·제조사 데이터(FF) **값은 출력하지 않음** |
  | `ble_flags` | Flags AD 값 (예 `0x06` = LE General Discoverable + BR/EDR 미지원) |
  | `ble_mfg_len` | 제조사 데이터 길이 (내용 아님) |
  | `ble_hdr_tx_power_dbm` | 확장 광고 헤더의 TxPower (없으면 빈 값) |
  | `ble_name_len` | 이름 AD(08/09) 길이, 없으면 빈 값 (0.5.8). 이름 원문은 출력하지 않음 |
  | (hb) `detail`, `n_trunc` | DETAIL 상태, 1024 B 줄 한도 초과로 버린 수 |
- `CONFIG_AIGLASS_CHAN_PROBE=y`(실험용, C5 전용) 때 `DETAIL ON` obs 에 `ble_rx_chan`(컨트롤러 수신 헤더 0번 바이트 — **수신 채널이라는 가설, 실기 검증 전**), `ble_rx_hdr`(헤더 앞 8바이트 hex)가 붙고, hb 에 `cp`:[rx_calls, rx_isr, ev_in_rx, ev_out_rx, multi, ring_full, send_fail, match, nomatch, skip] 가 붙는다. 검증 전에는 `channel` 컬럼을 채우지 않는다. 근거: `knowledge/esp32c5_ble_controller_re.md`.
- `t_dev_ms` 는 보드 부팅 후 시간이다. 호스트가 수신 시각과 `hb` 로 오프셋을 잡아 `t_rel_s`(시행 시작 기준)로 바꾼다 — 변환기(`make ingest`, 미구현)의 일.
- BLE `channel` 은 NimBLE 보고에 수신 채널이 없어 빈 값이다.
- BLE `ble_service_uuids` 에는 서비스 UUID 목록과 서비스 데이터의 16비트 UUID 가 함께 들어간다.
- Wi-Fi 액션 프레임은 `wifi_frame_subtype` 에 `action:public:vendor:<OUI>:<type>` 형태로 기록한다. OUI type 의 의미(예: Wi-Fi Direct, Wi-Fi Aware)는 표준 원문으로 확인 후 해석한다.

### node_ble Wi-Fi 전송 (`CONFIG_AIGLASS_NET_UPLINK`, 0.3.0-net, 기본 꺼짐)

- 단독 동작용(G-21): BLE 수동 스캔은 그대로, 줄을 USB 와 함께 **Wi-Fi(STA) + TCP** 로 PC(`make live PORT=tcp:<포트>`)에 보낸다. C3 공존 표 STA 접속 + BLE 스캔 = Y. 이 모드의 보드는 Wi-Fi 로 **송신**한다 — Wi-Fi 센서에는 배경 송신원으로 보인다.
- 빌드: `cd firmware/node_ble && idf.py -B build_c3net -DSDKCONFIG=sdkconfig.c3net -DIDF_TARGET=esp32c3 -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.net" build`
- 설정(USB 전용, NVS 저장): `NETSSID <이름>`, `NETPASS <비밀번호>`(되울림 없음), `NETHOST <IPv4> <포트>`, `NET ON|OFF`, `NETINFO`(→ `{"type":"net",...}`, 비밀번호·SSID 원문 없음). 한 번에: `make net-setup EXP=… PORT=/dev/ttyACM0 ID=<보드 ID> SSID=… HOST=<PC IP>` (비밀번호는 입력창). 보드마다 ID 만 바꿔 반복.
- 키: 공통 명령 `KEYSAVE`(RAM 키를 NVS 에 저장, 부팅 때 자동 로드), `KEYCLEAR` 는 저장 키도 지움. 네트워크로 온 `KEY`/`KEYSAVE`/`KEYCLEAR`·`NET*`(NETINFO 제외)는 `err USB only`. 호스트는 TCP 보드에 키를 보내지 않는다.
- **묶음 전송**(0.3.1): 줄을 버퍼(8 KB × 2)에 모아 `CONFIG_AIGLASS_NET_BATCH_MS`(기본 150 ms)마다, 또는 1,400 B 가 차면 한 번에 보낸다. 줄 단위로만 쌓아 줄이 잘리지 않는다. 보드 여러 대가 한 채널을 나눠 쓸 때 패킷 수를 줄여 Wi-Fi 무선 사용 시간(=BLE 스캔 손실)을 줄이려는 것. hb `n_net_flush`, `net_batch_ms`.
- **보드 ID 저장**: 공통 명령 `IDSAVE`(지금 ID 를 NVS 에 저장, 부팅 때 기본값 대신 사용, 네트워크로는 거부). 호스트는 `PORT=tcp:7777` 하나로 여러 보드를 받고 연결 직후 hello 의 observer_id 로 구분한다(`tcp:7777/<ID>`). 같은 ID 가 다시 붙으면 이전 연결을 끊는다. tcp 포트에는 `ID=` 를 주지 않는다(USB 와 섞을 때 `ID=OBS-C5-WIFI,-`).
- TCP 연결 직후 hello 를 다시 보낸다. 못 보낸 줄은 hb `n_net_drop`. 끊기면 2 s 마다 다시 붙는다(스캔은 계속, 그동안 줄은 USB 로만).
- WSL2 PC: mirrored 네트워크면 Windows IP 로 받는다. Windows 방화벽(및 Hyper-V 방화벽)에서 TCP 포트 인바운드를 열어야 한다.

### 이진 업링크 상세 확장 (BIN ver 3, 0.5.8-net, `NETDETAIL ON`)

목적: 기기 찾기 오경보(근처 기기의 맨 ADV_IND, 주소가 300–560 ms 마다 바뀜)를 안경과 가르려면 pdu·company/UUID/tx 유무·RSSI 만으로는 부족하다. 광고 구조 메타데이터를 업링크로 보낸다. 값 원문(이름·제조사 데이터·서비스 데이터·주소)은 보내지 않는다.

| 필드(복원 키) | 인코딩 | 비고 |
|---|---|---|
| `ble_addr_kind` | dx b0–2: 0 public, 1 random_static, 2 rpa, 3 nrpa, 4 random_reserved, 7 모름(빈 값) | 랜덤 주소 상위 2비트만 |
| `ble_data_len` | dlen u8 | 광고(또는 SCAN_RSP 보고) 데이터 길이. 수동 스캔이라 SCAN_RSP 는 보통 없다 |
| `ble_flags` | dx b3 이면 flags u8 (`0x06` 형식), 없으면 빈 값 | Flags AD(01) 값 |
| `ble_name_len` | dx b4 이면 name_len u8 (문자열), 없으면 빈 값 | 이름 AD(08/09) **길이만**. 짧은/완전 구분은 `ble_ad_types` 의 08/09 |
| `ble_mfg_len` | dx b5 이면 mfg_len u8, 없으면 0 | 제조사 데이터 길이(company id 포함) |
| `ble_data_trunc` | dx b6 | 확장 광고 데이터 미완/잘림(새 키, USB 의 `ble_data_status` ≠ 0 에 해당) |
| `ble_ad_types` | n_ad u8 + 타입 n_ad 바이트(나온 순서, 최대 16) | `01;0A;FF` 형식. 순서까지 보내므로 해시 불필요 → 솔트 없음 |

- 위치: 속성 묶음(pdu·pflags·cid·txp·uuids) 끝. 속성 묶음은 데이터그램 안 사전으로 한 번만 실리므로 같은 기기의 반복 관측은 비용이 없다(합성 시험: 관측당 +2 B 미만).
- 버전: 머리말 ver 3 + flags b3(8). ver 2 만 아는 파서(net_udp ≤ 0.5.7 용, sensor-forwarder `net_decode.py` 이전 판)는 ver 3 을 `DatagramError`(모르는 버전)로 **버린다**(잘못 풀지 않음). 그래서 기본은 OFF 이고, 받는 쪽 파서를 올린 뒤 보드마다 USB 로 `NETDETAIL ON` 을 보낸다(NVS 저장, `make net-setup`·`make ble` 은 이 값을 바꾸지 않음).
- OFF(ver 2) 데이터그램은 0.5.7 과 바이트 단위로 같다(버퍼에도 상세를 쌓지 않음 — 0.5.7 과 같은 19 B + UUID). ON 이면 버퍼 레코드가 6 B + AD 수만큼 커져(합성 ≈ 33 B/관측) 원문 버퍼(3 KB)가 더 자주 부호화되고 데이터그램이 조금 더 잦아진다. 데이터그램 상한 `DG_MAX` 1,400 B 는 그대로(WSL 루프백 1,472 B 한도 아래).
- USB `DETAIL` 과는 별개다. 운영 센서 프로그램이 보내는 `DETAIL OFF` 는 USB JSON 상세만 끄고 이진 업링크 상세(`NETDETAIL`)에는 영향이 없다.
- 상태: `NETINFO` `detail`, hb `net_proto` 끝 `+d`.

### node_combo 추가 사항 (0.1.0)

- 명령: `SLOT <ble_ms> <wifi_ms>` (STOP 상태, 각 0 또는 50–5000, 0 = 그 방식 끔). `FILTER ALL` 은 양쪽, `FILTER NOBEACON` 은 Wi-Fi, `FILTER CID …` 는 BLE. 그 밖의 node_wifi(`CH`, `TRAFFIC`, `DSUM`, `DWIN`)·node_ble(`DETAIL`, `NAMEPAT`) 명령은 그대로. `MODE BEACON` 없음(송신 안 함).
- **`CH` 는 START 중에도 받는다** — 다음 Wi-Fi 슬롯 시작 때 적용(G-24 제안: 스케줄러가 슬롯 경계에서 바꾸는 것만 허용). 호스트(`make live`)는 hello 의 fw 이름이나 `slot` 줄로 node_combo 를 알아보고 STOP/START 없이 `CH` 만 보낸다. [안경 찾기·따라가기]는 채널마다 그 채널의 Wi-Fi 슬롯 하나가 끝날 때까지 기다린다.
- `slot` 줄: `{"type":"slot","observer_id","t_dev_ms"(끝),"t_start_ms","modality":"wifi"|"ble","channel"(Wi-Fi 번호, BLE 는 ""),"listen_ms","n_rx","ok"}`. 0건 슬롯도 낸다(coverage).
- hb: node_wifi 필드(짧게: `channel`, `n_rx`, `n_nonmgmt`, `n_out`, `n_drop`, `q_free`, `traffic`, `dsum`, `dwin_ms`, `n_dsum_out`, `n_dtab_full`) + `wifi_listen_ms`(누적) + `ble_n_rx`, `ble_n_out`, `ble_n_drop`, `n_trunc` + `slot_ble_ms`, `slot_wifi_ms`, `n_slots`, `n_slot_fail`. `traffic` 줄에도 `wifi_listen_ms` → `make live-traffic` 의 `listen_ratio`.
- DSUM 표 항목은 (주소, 채널) 단위라 채널이 바뀐 창에서도 채널이 섞이지 않는다.
- 코드: `wifi_part.c` = node_wifi main.c, `ble_part.c` = node_ble main.c 에서 가져와 슬롯 제어만 바꿈. **node_wifi·node_ble 을 고치면 여기도 같이 고친다.**

## 알려진 한계

- **BLE·Wi-Fi 동시 수신은 `node_combo` 시분할로만**(2026-11-03, G-20 B): 같은 순간에 둘 다 듣지는 않는다. 기본 비율 Wi-Fi 60%·BLE 40% 는 시작값이고, 짧은 안경 Wi-Fi 전송(4–5 s)을 놓치는 정도는 본 시행 전에 확인해야 한다. 슬롯 사이 가드 시간은 두지 않았다. 주기적으로 광고하는 기기와 슬롯 주기가 맞물리지 않게 Wi-Fi 슬롯 길이를 흔든다(0.1.1, `SLOT b w [jitter]`, 기본 ±100 ms) — 그래도 광고 하나하나는 약 40% 확률로만 들린다(1 s 간격 광고면 5 s 동안 하나도 못 들을 확률 약 8% [계산, 독립 가정]).

- **node_wifi**: 프레임 앞 512바이트까지만 IE 해시에 반영. 드라이버의 프레임 종류 표시 오류 보고가 있어 Frame Control 로 다시 거르지만, 관리 프레임이 data 로 분류돼 필터에서 빠지는 경우는 `AIGLASS_ACCEPT_DATA_TYPE` 로만 대응 가능. **data·control 프레임은 출력하지 않는다**(`ACCEPT_DATA_TYPE=y` 여도 hb `n_nonmgmt` 집계만, `TRAFFIC ON` 이어도 채널 단위 수만) → 안경이 station 으로 붙어 data 만 보내면 전송 중 안경 프레임을 **안경 것으로 귀속할 수 없다**(그 채널 트래픽 증가로만 보임). 20 MHz 1×1 수신이라 넓은 대역·다중 스트림 데이터 PPDU 는 세어지지 않는다(2026-11-03 기능 점검). `TRAFFIC` 카운터는 START·CH 로 초기화되지 않는다(호스트가 차이로 계산, 채널 바뀐 쌍은 버림). 5 GHz(36–157) 수신은 확인(2026-10-29), 6 GHz 불가. `hello` 는 부팅 때만 나와 `make live` 를 나중에 켜면 기록 헤더 `node_hello` 가 null. `make live` 가 보내는 `DETAIL`/`NAMEPAT` 은 node_wifi 에서 `err unknown command`(무해).
- **node_ble**: 원시 광고 바이트는 큐 안에서만 존재. Local Name 패턴 매칭(`ble_name_pattern`) 미구현. 큐가 차면 `n_drop` 증가 → 하트비트로 확인.
- 키는 전원이 꺼지면 사라진다. 세션마다 호스트가 다시 보낸다.
