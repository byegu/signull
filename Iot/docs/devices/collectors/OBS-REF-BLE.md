# 수집 장비: OBS-REF-BLE

> 작성 2026-10-16 (구매 전 계획값). 확인 못 한 값은 "미확인". 근거: `devices/hardware_plan.md`.

| 항목 | 내용 |
|---|---|
| ID | OBS-REF-BLE |
| 관측 방식 | ble |
| 호스트 (OS, 커널 버전) | Linux 또는 Windows + Wireshark extcap |
| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | nRF52840 Dongle + nRF Sniffer for Bluetooth LE (nrfutil ble-sniffer) [출처: Nordic] — 선택 구매 |
| 안테나 (종류, 이득, 위치·높이) | 동글 내장 안테나, 높이 1.2 m, 안경 정면 1 m |
| 수집 소프트웨어 / 버전 / 실행 명령 | nrfutil ble-sniffer / Wireshark (버전 미정) |
| 스캔·캡처 설정 | 광고 채널 37→38→39 기본 순회 [출처: Nordic 문서] |
| 저장 필드 (필터 설정) | 페이로드 저장 꺼짐, 원본 주소는 수집 즉시 실험별 HMAC 토큰화. 필드는 `data/README.md` observations.csv 기준 |
| 시간 동기화 방법 | 모든 수집 장비를 한 PC에 USB 연결, PC 수신 시각 기준 (EXP-001) |
| 보정/점검 방법 | 세션 시작·끝에 C-beacon(XIAO C3, Company ID 0xFFFF) 대조 시행 |

## 알려진 한계

- 칩 하나는 한 번에 한 채널만 수신 (Nordic 포럼 답변) → 순회 중 일부 광고 누락.
- 구매하지 않으면 EXP-001 config 에서 이 항목 삭제.

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-10-16 | 기록 생성 (계획값) |
