# 수집 장비: OBS-B02

> `devices/collectors/OBS-B02.md` 로 복사해 사용. ID는 설정 파일 `observers[].id` 와 같아야 한다.

| 항목 | 내용 |
|---|---|
| ID | OBS-B02 |
| 관측 방식 | ble (C3 BLE 센서, Wi-Fi UDP 업링크, G-29) |
| 호스트 (OS, 커널 버전) | 단독 동작(전원만). 수신: 노트북 Windows 핫스팟 → make net-relay UDP=1 → WSL make live |
| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | (보드 미배정 — make board-setup / make board-id 가 채움) |
| 안테나 (종류, 이득, 위치·높이) | XIAO 외장 U.FL(FPC) 필수, 수직. 계획 위치 (4, 0) m, 높이 1.2 m(EXP-015, 실측으로 고침) |
| 수집 소프트웨어 / 버전 / 실행 명령 | node_ble 0.5.6-net, `make board-setup ROLE=c3 … ` → `make live PORT=udp:17777` |
| 스캔·캡처 설정 | BLE: passive/active, scan window/interval · Wi-Fi: 채널 목록, 체류 시간, 저장 프레임 종류 |
| 저장 필드 (필터 설정) | 페이로드 저장 꺼짐, 원본 주소는 수집 즉시 토큰화 |
| 시간 동기화 방법 | SYNC (make live 5 s, make sync-check) |
| 보정/점검 방법 | 기준 비콘 대조 시행 등 |

## 알려진 한계

- 예: 채널 호핑으로 인한 프레임 누락, 스캔 듀티 사이클, 적응형 주소 변경 대응 여부

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-11-05 | 기록 생성(EXP-015 계획, 보드 미배정). 옛 OBS-C1~C4-BLE 이름을 대신함 |
