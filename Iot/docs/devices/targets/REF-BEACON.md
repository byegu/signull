# 대상 기기: REF-BEACON

> 작성 2026-11-03 (계획값, EXP-012-loc-chanprobe). AI 안경이 아니라 위치 실험용 **기준 송신기**다. 확인 못 한 값은 "미확인".

| 항목 | 내용 | 출처/확인 방법 |
|---|---|---|
| 레이블 | REF-BEACON | config.json targets[].label |
| 제조사 / 모델명 / 모델 번호 | ESP32 개발 보드 1개 (XIAO ESP32-C3 또는 ESP32-C5-DevKitC-1 — 미정) | `devices/hardware_plan.md` |
| 하드웨어 리비전 | 미확인 | 부팅 로그로 확인 |
| 펌웨어 버전 (확인 날짜) | node_ble 0.2.0, `MODE BEACON` | `firmware/README.md` |
| 동반 앱 / 버전 | 없음 | |
| 무선 인터페이스 (BLE 버전, Wi-Fi 규격) | BLE 5, 비연결 레거시 광고(ADV_NONCONN_IND), 1M PHY, 100 ms 간격, 광고 채널 37/38/39 모두 | node_ble `start_beacon()` |
| 카메라·마이크·디스플레이 | 없음 | |
| 관리 주체 / 보관 위치 | 연구실 소유 | |
| 기기 고유번호 | (저장소에 기록하지 않음 — 자산 대장 번호만) | |

## 작동 상태 정의

| 상태 이름(`device_state`) | 정의 | 재현 방법 |
|---|---|---|
| beacon_on | Company ID 0xFFFF + "AG" 광고 송신 | `MODE BEACON` → `START` |
| off | 송신 없음 | `STOP` 또는 전원 차단 |

## 설치

- 삼각대 높이 1.2 m, 안테나 방향 고정(두 단계 동일). 전원은 보조배터리(USB 케이블이 안테나 근처를 지나지 않게).
- 격자점 표시: 바닥 테이프, 좌표 원점 = OBS-C1-BLE.

## 관찰된 신호 특징 (실험 결과 근거와 함께)

| 관측 방식 | 특징 | 값/패턴 | 근거 실험 ID |
|---|---|---|---|
| ble | Company ID | 0xFFFF (테스트용 예약값) | 펌웨어 정의 (관찰 전) |

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-11-03 | 기록 생성 (계획값) |
