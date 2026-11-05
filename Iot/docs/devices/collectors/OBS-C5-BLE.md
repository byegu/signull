# 수집 장비: OBS-C5-BLE

> 작성 2026-10-28 (보드 수령, 실기 검증 전). 확인 못 한 값은 "미확인".

| 항목 | 내용 |
|---|---|
| ID | OBS-C5-BLE |
| 관측 방식 | ble |
| 호스트 (OS, 커널 버전) | PC USB 연결 (WSL2 는 usbipd 로 연결) |
| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | Espressif ESP32-C5-DevKitC-1-N8R8 (정품, ESP32-C5-WROOM-1 계열 모듈, 8 MB 플래시·8 MB PSRAM). BLE 5 (LE 전용, Bluetooth Classic 없음) [출처: ESP-IDF BLE overview esp32c5]. 칩 리비전 v1.2 (esptool 확인 2026-10-28). 펌웨어 `firmware/node_ble` 0.2.0, ESP-IDF v5.5 계열 |
| 안테나 (종류, 이득, 위치·높이) | 모듈 PCB 안테나, 안테나 끝 위쪽, 높이 약 1.2 m, 주변 금속 없음 |
| 수집 소프트웨어 / 버전 / 실행 명령 | `make live EXP=EXP-010-x01-signals PORT=/dev/ttyACM0 ID=OBS-C5-BLE` |
| 스캔·캡처 설정 | 수동(passive) 확장 스캔, 1M PHY, 간격 = 창 = 60 ms(듀티 100%), 중복 보고 허용, `DETAIL ON` |
| 저장 필드 (필터 설정) | 페이로드·이름 원문 미출력. 주소는 노드에서 실험별 HMAC 토큰으로 바꾼 뒤 출력. DETAIL 은 주소 종류(상위 2비트)·AD 타입 번호·길이 등 메타데이터만 |
| 시간 동기화 방법 | 노드 시각 `t_dev_ms` + 호스트 수신 시각의 최소 지연 오프셋 |
| 보정/점검 방법 | `SELFTEST`(토큰 테스트 벡터), 기준 비컨 대조(보유 시) |

## 알려진 한계

- **연결 후 데이터 채널(0–36) 패킷은 볼 수 없다.** 스캐너는 광고 채널 37/38/39 의 광고만 받는다. 연결을 따라가려면 연결 수립 패킷을 보고 채널 호핑을 따라가는 전용 스니퍼(nRF Sniffer 등)가 필요하다.
- **Bluetooth Classic(BR/EDR: 통화·음악 오디오) 수신 불가** (C5 는 LE 전용).
- 수동 스캔이라 SCAN_RSP 는 받지 않는다 → 이름·UUID 가 스캔 응답에만 있으면 안 보인다(능동 스캔은 송신하므로 엿듣기 원칙상 사용하지 않음).
- 수신 채널(37/38/39)은 NimBLE 보고에 없어 `channel` 이 비어 있다.
- RSSI 는 1 dB 단위 패킷별 값이며 보정 안 됨. 원시 파형(IQ)은 얻을 수 없다.
- Coded PHY 는 기본 꺼짐(`CONFIG_AIGLASS_SCAN_CODED`).
- **배터리·충전 회로 없음.** 전원은 USB-C 포트 둘 중 하나 이상 / 5V·GND 핀 / 3V3·GND 핀 중 한 가지만 쓴다(동시 사용 금지) [출처: ESP32-C5-DevKitC-1 User Guide "Power Supply Options", 사용자 제공 PDF 2025-11-12판 6쪽, 확인 2026-10-28]. LiPo 를 5V·3V3 핀에 직접 연결하지 않는다(`devices/hardware_plan.md` §2.3).
- 펌웨어는 플래시에 남아 전원만 넣으면 실행되지만, 현재 node_ble 은 호스트가 `KEY`·`START` 를 보내야 스캔하고 출력은 USB 뿐이다 → PC 없이 단독으로는 관측·저장하지 않는다.

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-10-28 | 기록 생성. node_ble 에 C5 대상·DETAIL/NAMEPAT 추가 |
| 2026-10-28 | node_ble 0.2.0 빌드(ESP-IDF v5.5.6)·업로드, 실기 기능 점검 통과 (`firmware/README.md` 검증 상태) |
