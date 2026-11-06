# EXP-0000-example 실험 계획서 — ⚠ 합성 데이터 시연용

> **이 실험은 실제로 수행되지 않았다.** 폴더 구조, 설정 파일, `make` 파이프라인이 어떻게 맞물리는지
> 보여 주는 예시다. 모든 기기·장비·수치는 가상이며 `results/EXP-0000-example/` 의 지표는
> 어떤 실제 기기의 탐지 가능성도 나타내지 않는다.

| 항목 | 내용 |
|---|---|
| 실험 ID | EXP-0000-example |
| 작성일 | 2026-10-16 |
| 상태 | 예시 (합성 데이터) |
| 설정 | `config.json` (`data_status: synthetic_example`) |

## 1. 연구 질문 (예시)

수동 BLE 스캔과 Wi-Fi 관리 프레임 관측 중 어느 쪽이 대상 기기 **존재 탐지**와 **기종 식별**에 유리한가?
탐지와 식별은 따로 평가한다.

## 2. 가설 (예시)

| # | 가설 | 판정 기준 |
|---|---|---|
| H1 | BLE 탐지 재현율이 Wi-Fi보다 높다 | 두 방식 재현율 95% CI가 겹치지 않음 |
| H2 | 같은 제조사 제품이 있는 환경(`N-distractor`)에서 Wi-Fi OUI 규칙의 오탐률이 높아진다 | `rf_environment`/조건별 FPR 비교 |

## 3–4. 대상 기기·수집 장비

- 대상: `EXAMPLE-GLASSES-A` (BLE+Wi-Fi), `EXAMPLE-GLASSES-B` (BLE만) — `devices/targets/`
- 장비: `OBS-BLE-1` (passive BLE), `OBS-WIFI-1` (관리 프레임, 채널 1/6/11) — `devices/collectors/`

## 5–6. 조건

| 묶음 | 조건 | 반복 |
|---|---|---|
| 양성 | 기종 A·B × 거리 1/3/8 m × 상태 idle/active, 정면, 장애물 없음 | 각 3 |
| 양성 | 기종 A, 3 m, 벽 1장(`obstruction: wall`), active | 3 |
| 음성 | 빈 환경(quiet), 주변 기기 많음(busy), 같은 제조사 다른 제품(distractor) | 각 6 |
| 대조 | 기준 비콘 1 m (지표 제외, 수집 장비 동작 확인) | 3 |

시행 길이 30 s, 대상 기기 작동 시각 `event_time_s = 5`.

## 7. 절차 (실제 실험이라면)

1. 대조 시행으로 두 수집 장비 동작 확인
2. 조건 순서 무작위화 후 시행, `collection_log.md` 와 `trials.csv` 기록
3. `make metrics EXP=…` → `make report EXP=…`

## 8. 승인

- 승인은 외부 승인 사이트에서 관리한다(2026-11-03부터 저장소에 승인 항목을 기록·검증하지 않음).

## 9. 분석 계획

- 관측 방식 조합: `ble`, `wifi`, `ble+wifi`(둘 중 하나라도 규칙 충족)
- 비교 축: 거리, 기기 상태, 장애물, 무선 환경
- 탐지 규칙: 30 s 창에서 서명 규칙 일치 관측 2개 이상, RSSI ≥ −90 dBm
