# firmware/ 지침

적용 범위: `firmware/` (ESP-IDF 프로젝트 `node_ble`, `node_wifi`, 공통 컴포넌트 `components/aiglass_common`).

- 원본 MAC/BD_ADDR, 페이로드, SSID, 기기 이름 원문은 **출력하지 않는다.** 주소는 출력 직전 `ag_token()` 으로 바꾸고 버퍼를 지운다.
- 토큰 규칙은 `tools/aiglass/anonymize.py` 와 같아야 한다(HMAC-SHA256, 소문자 hex 주소, 앞 16자). 바꾸면 양쪽과 `SELFTEST` 기대값을 함께 고친다.
- 출력 필드명은 `data/README.md` 의 `observations.csv` 컬럼을 따른다. 새 필드는 스키마·설정(`extra_columns_allowed`)과 함께 추가한다.
- 엿듣기 노드는 송신하지 않는 구성(연결·스캔 없음)을 유지하고, 채널은 STOP 상태에서만 바꾼다. 예외: `node_ble` `NET_UPLINK` 빌드는 데이터 전송을 위해 Wi-Fi 로 송신한다(G-21, 2026-11-03 사용자 결정, BLE 는 계속 수동 스캔). `node_wifi` `BLE_UPLINK` 빌드는 BLE 로 송신한다(연결 가능 광고 + 게이트웨이 연결, G-29, 2026-11-05 사용자 결정) — Wi-Fi 로는 여전히 송신하지 않는다. `node_gw` 는 BLE 중앙(연결·스캔)이며 센서 주소를 출력하지 않는다. `node_combo` 는 스케줄러가 슬롯 경계에서만 채널을 바꾼다(START 중 받은 `CH` 는 다음 Wi-Fi 슬롯부터 적용, 모드 전환 결정은 게이트웨이 — G-24, 2026-11-04).
- 빌드·실기 검증 여부를 `firmware/README.md` 의 "검증 상태" 표에 날짜와 함께 남긴다.
