# 수집 장비: OBS-C2-BLE

> 작성 2026-11-03 (계획값, EXP-012-loc-chanprobe). 확인 못 한 값은 "미확인". 근거: `devices/hardware_plan.md` 3.1절.

| 항목 | 내용 |
|---|---|
| ID | OBS-C2-BLE |
| 관측 방식 | ble |
| 호스트 (OS, 커널 버전) | PC 에 USB 연결(WSL2 usbipd), `make live ID=OBS-C2-BLE PORT=…` 를 센서마다 따로 실행 |
| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | ESP32-C5-DevKitC-1 (미보유 — 구매 필요), node_ble 0.2.0. EXP-012 단계 B 는 CONFIG_AIGLASS_CHAN_PROBE=y (C5 전용) |
| 안테나 (종류, 이득, 위치·높이) | 보드 PCB 안테나, 끝이 위로, 높이 1.2 m, 좌표 (4, 0) m (원점 = C1) |
| 수집 소프트웨어 / 버전 / 실행 명령 | node_ble 0.2.0 + `make live` (DETAIL=1) |
| 스캔·캡처 설정 | 수동 스캔, interval = window = 60 ms, 중복 보고 허용 |
| 저장 필드 (필터 설정) | 페이로드 저장 꺼짐, 원본 주소는 노드에서 실험별 HMAC 토큰화. 필드는 `data/README.md` |
| 시간 동기화 방법 | 모든 센서를 한 PC 에 USB 연결, PC 수신 시각(`t_host_ms`) 기준 |
| 보정/점검 방법 | 기준 비컨(REF-BEACON, 0xFFFF) 격자 시행이 곧 보정 데이터 (EXP-012) |

## 알려진 한계

- 수신 채널(37/38/39)은 표준 보고에 없음. CHAN_PROBE 의 `ble_rx_chan` 은 실기 검증 전 가설 (`knowledge/esp32c5_ble_controller_re.md`).
- 개체별 RSSI 편차 미측정 → 보정 모델이 센서별 상수(A)로 흡수.

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-11-03 | 기록 생성 (계획값, EXP-012) |
| 2026-11-04 | 실물 XIAO C3(rev v0.4, 출고 Arduino 펌웨어 — 첫 보드와 같은 앱 이미지라 덤프 생략) 전체 지우기 후 node_ble 0.3.1-net(USB 무대기 수정) 플래시, SELFTEST ok, net-setup(EXP-014 키). **외장 안테나 없음** — 점검 값은 근거로 쓰지 않음 |
| 2026-11-04 | 동봉 XIAO FPC 안테나(사용자 표기 "A-01") U.FL 연결. 연결 후 Wi-Fi 업링크 85 s 손실 0(약 90 obs/s, 기능 점검) |
