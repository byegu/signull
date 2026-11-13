# 수집 장비: OBS-C1-BLE

> 작성 2026-10-16 (구매 전 계획값). 확인 못 한 값은 "미확인". 근거: `devices/hardware_plan.md`.

| 항목 | 내용 |
|---|---|
| ID | OBS-C1-BLE |
| 관측 방식 | ble |
| 호스트 (OS, 커널 버전) | PC에 USB 연결 (EXP-001). 시연 단계에서는 MQTT 업로드로 전환 |
| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | Seeed XIAO ESP32-C3, ESP-IDF v5.2 이상 (v5.5.2 이상으로 통일 예정) [출처: ESP-IDF COMPATIBILITY] |
| 안테나 (종류, 이득, 위치·높이) | XIAO 동봉 외장 안테나(U.FL), 수직, 높이 1.2 m |
| 수집 소프트웨어 / 버전 / 실행 명령 | `firmware/node_ble` 0.2.0 (esp32c3 빌드: `idf.py -B build_c3 -DSDKCONFIG=sdkconfig.c3 -DIDF_TARGET=esp32c3 build`, 2026-11-03 플래시). `make live … PORT=<C5>,<C3> ID=OBS-C5-WIFI,OBS-C1-BLE` |
| 스캔·캡처 설정 | 수동 스캔, 상시, 중복 보고 허용, 출력 usb |
| 저장 필드 (필터 설정) | 페이로드 저장 꺼짐, 원본 주소는 수집 즉시 실험별 HMAC 토큰화. 필드는 `data/README.md` observations.csv 기준 |
| 시간 동기화 방법 | 모든 수집 장비를 한 PC에 USB 연결, PC 수신 시각 기준 (EXP-001) |
| 보정/점검 방법 | 세션 시작·끝에 C-beacon(XIAO C3, Company ID 0xFFFF) 대조 시행 |

## 알려진 한계

- 스캔 보고에 광고 수신 채널(37/38/39)이 포함되는지 미확인.
- MQTT 업로드 병행 시 BLE 스캔 시간 감소 (공존 시분할 [출처: Espressif]) — EXP-001 은 USB 출력이라 해당 없음.

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-10-16 | 기록 생성 (계획값) |
| 2026-11-03 | EXP-012-loc-chanprobe 계획: 이 자리(0, 0)에 **ESP32-C5-DevKitC-1** 사용(CHAN_PROBE 가 C5 전용이라 네 모서리 모두 C5). XIAO C3 계획은 EXP-001 용으로 유지 |
| 2026-11-03 | 실물 연결(칩 ESP32-C3 rev v0.4, 4 MB 플래시). node_ble 0.2.0 플래시, SELFTEST ok, 8 s 시험 BLE obs 837건·n_drop 0. 외장 안테나 연결 여부·설치 높이는 미기록 |
| 2026-11-03 | node_ble 0.3.0-net(Wi-Fi 전송 빌드) 플래시. USB 명령 확인, Wi-Fi·TCP 실기 미확인. 이 모드에서는 보드가 Wi-Fi 로 송신함(G-21) |
| 2026-11-03 | node_ble 0.3.1-net 플래시(묶음 전송 150 ms, IDSAVE). 보드에 ID OBS-C1-BLE 저장 |
| 2026-11-04 | EXP-014-net-uplink 계획: 무선 센서 W 역할(node_ble 0.3.1-net, 보조배터리/USB 전원 조건별). G-21 무선 결정 |
| 2026-11-04 | 확인해 보니 보드에 Arduino 펌웨어가 올라가 있었음(11-03 기록과 다름, 경위 미확인) → 전체 덤프 백업 후 node_ble 0.3.x-net(`build_c3net`) 플래시. SELFTEST ok, NET 미설정 |
| 2026-11-04 | **외장 안테나 미연결 확인**(사용자 확인). XIAO C3 는 내장 안테나가 없음 → 이 날 이전·이 날의 Wi-Fi·BLE 점검 값(EXP-014 0-8 링크 불량 포함)은 안테나 없이 잰 것. RSSI·수신율 근거로 쓰지 않는다. 동봉 U.FL 안테나 연결 후 재점검 예정 |
