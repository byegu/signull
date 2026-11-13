# 수집 장비: OBS-C1-WIFI

> 작성 2026-10-16 (구매 전 계획값). 확인 못 한 값은 "미확인". 근거: `devices/hardware_plan.md`.

| 항목 | 내용 |
|---|---|
| ID | OBS-C1-WIFI |
| 관측 방식 | wifi |
| 호스트 (OS, 커널 버전) | PC에 USB 연결 (EXP-001) |
| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | ESP32-C5 DevKitC-1 N8R8 호환 보드 (DOIT ESPC5-32 모듈, HW-983), ESP-IDF v5.5.2 이상 [출처: ESP-IDF COMPATIBILITY]. 칩 리비전 수령 후 확인 |
| 안테나 (종류, 이득, 위치·높이) | 모듈 PCB 안테나, 안테나 끝 위쪽, 높이 1.2 m, C3 와 10 cm 이상 이격 |
| 수집 소프트웨어 / 버전 / 실행 명령 | node_wifi 펌웨어 (미작성) |
| 스캔·캡처 설정 | promiscuous, 확정 채널 고정 (TBD, A1 결과), 관리·액션 프레임만, Frame Control 직접 파싱, 페이로드 수신 즉시 폐기 |
| 저장 필드 (필터 설정) | 페이로드 저장 꺼짐, 원본 주소는 수집 즉시 실험별 HMAC 토큰화. 필드는 `data/README.md` observations.csv 기준 |
| 시간 동기화 방법 | 모든 수집 장비를 한 PC에 USB 연결, PC 수신 시각 기준 (EXP-001) |
| 보정/점검 방법 | 세션 시작·끝에 C-beacon(XIAO C3, Company ID 0xFFFF) 대조 시행 |

## 알려진 한계

- 5 GHz 엿듣기 동작 미확인 (공식 문서에 명시 없음).
- 드라이버의 프레임 종류 표시 오류 보고 (ESP32 포럼, 2026-05) → Frame Control 직접 파싱.
- 6 GHz 관측 불가.
- 정품이 아닌 호환 보드 → RF 특성이 정품과 다를 수 있음.

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-10-16 | 기록 생성 (계획값) |
