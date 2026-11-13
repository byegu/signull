# EXP-0000-example 결과 보고서 (초안)

> **⚠ 예시(합성) 데이터 — 실제 측정 결과가 아님 / SYNTHETIC EXAMPLE DATA — NOT A REAL MEASUREMENT**
> 아래 수치는 계산 흐름 시연용이며 어떤 기기의 성능도 나타내지 않는다.

| 항목 | 내용 |
|---|---|
| 제목 | [예시] BLE vs Wi-Fi 관측 방식별 탐지·식별 파이프라인 시연 |
| 실험일 | 2026-10-16 |
| 초안 생성 | 2026-10-16T00:49:20+00:00 (`make report`) |
| 분석 데이터 범위 | 전체 전처리 데이터 |
| 작성자 | |

## 1. 연구 질문과 가설

[예시] 수동 BLE 스캔과 Wi-Fi 관리 프레임 관측 중 어느 쪽이 대상 기기 존재 탐지와 기종 식별에 유리한가?

- [예시] BLE 광고 특징만으로 탐지 재현율이 Wi-Fi보다 높다
- [예시] 같은 제조사 제품이 있는 환경에서는 Wi-Fi OUI 규칙의 오탐률이 높아진다

## 2. 승인·동의 및 수집 범위

| 항목 | 내용 |
|---|---|
| approval_ref | 해당 없음 — 합성 데이터 |
| consent | 해당 없음 — 사람 참여 없음 |
| collection_scope | 합성 관측값만 (광고/관리 프레임 메타데이터 형식 모사) |
| bystander_policy | 해당 없음 — 합성 데이터 |
| retention | 저장소에 보관(합성) |
| identifier_handling | 합성 랜덤 토큰. 실제 실험은 anonymize(HMAC, 실험별 키) 사용 |
| payload_collected | False |

## 3. 대상 기기와 수집 장비

**대상 기기**

| 레이블 | 모델/펌웨어 | 기록 파일 |
|---|---|---|
| EXAMPLE-GLASSES-A | (예시) 가상 안경 A / EXAMPLE | devices/targets/EXAMPLE-GLASSES-A.md |
| EXAMPLE-GLASSES-B | (예시) 가상 안경 B / EXAMPLE | devices/targets/EXAMPLE-GLASSES-B.md |

**수집 장비**

| ID | 관측 방식 | 장비 | 설정 |
|---|---|---|---|
| OBS-BLE-1 | ble | (예시) 가상 BLE 스캐너 | {"scan_mode": "passive", "scan_window_ms": 100, "scan_interval_ms": 100} |
| OBS-WIFI-1 | wifi | (예시) 가상 Wi-Fi 모니터 | {"capture": "management_frames_only", "channels": [1, 6, 11], "dwell_ms": 200} |

## 4. 실험 조건

| condition_id | sample_type | target_label | distance_m | orientation | obstruction | rf_environment | device_state | distractor | duration_s | repetitions |
|---|---|---|---|---|---|---|---|---|---|---|
| P-A-1m-idle | positive | EXAMPLE-GLASSES-A | 1 | front | none | moderate | idle |  | 30 | 3 |
| P-A-1m-active | positive | EXAMPLE-GLASSES-A | 1 | front | none | moderate | active |  | 30 | 3 |
| P-A-3m-idle | positive | EXAMPLE-GLASSES-A | 3 | front | none | moderate | idle |  | 30 | 3 |
| P-A-3m-active | positive | EXAMPLE-GLASSES-A | 3 | front | none | moderate | active |  | 30 | 3 |
| P-A-8m-idle | positive | EXAMPLE-GLASSES-A | 8 | front | none | moderate | idle |  | 30 | 3 |
| P-A-8m-active | positive | EXAMPLE-GLASSES-A | 8 | front | none | moderate | active |  | 30 | 3 |
| P-B-1m-idle | positive | EXAMPLE-GLASSES-B | 1 | front | none | moderate | idle |  | 30 | 3 |
| P-B-1m-active | positive | EXAMPLE-GLASSES-B | 1 | front | none | moderate | active |  | 30 | 3 |
| P-B-3m-idle | positive | EXAMPLE-GLASSES-B | 3 | front | none | moderate | idle |  | 30 | 3 |
| P-B-3m-active | positive | EXAMPLE-GLASSES-B | 3 | front | none | moderate | active |  | 30 | 3 |
| P-B-8m-idle | positive | EXAMPLE-GLASSES-B | 8 | front | none | moderate | idle |  | 30 | 3 |
| P-B-8m-active | positive | EXAMPLE-GLASSES-B | 8 | front | none | moderate | active |  | 30 | 3 |
| P-A-3m-wall | positive | EXAMPLE-GLASSES-A | 3 | front | wall | moderate | active |  | 30 | 3 |
| N-empty | negative | none |  |  | none | quiet |  |  | 30 | 6 |
| N-busy | negative | none |  |  | none | busy |  |  | 30 | 6 |
| N-distractor | negative | none | 3 |  | none | moderate |  | sim-other-product | 30 | 6 |
| K-beacon | control | none | 1 | front | none | quiet |  |  | 30 | 3 |

**탐지·식별 규칙**

```json
{
  "type": "signature_rule",
  "window_s": 30,
  "min_rssi_dbm": -90,
  "min_matching_observations": 2,
  "signatures": {
    "EXAMPLE-GLASSES-A": [
      {
        "modality": "ble",
        "ble_company_id": [
          "0xFFFF"
        ],
        "ble_service_uuids": [
          "FFF0"
        ]
      },
      {
        "modality": "wifi",
        "wifi_oui": [
          "EXAMPLE-OUI-A"
        ]
      }
    ],
    "EXAMPLE-GLASSES-B": [
      {
        "modality": "ble",
        "ble_company_id": [
          "0xFFFF"
        ],
        "ble_service_uuids": [
          "FFF1"
        ]
      }
    ]
  }
}
```

## 5. 결과

### 5.1 탐지 (존재 여부)

| 관측 방식 | 그룹 | 값 | n | TP/FP/TN/FN | 정밀도 | 재현율 [95% CI] | F1 | 오탐률 [95% CI] |
|---|---|---|---|---|---|---|---|---|
| ble | all | all | 57 | 38/0/18/1 | 1.000 | 0.974 [0.868, 0.995] | 0.987 | 0.000 [0.000, 0.176] |
| ble | distance_m | 1 | 12 | 11/0/0/1 | 1.000 | 0.917 [0.646, 0.985] | 0.957 | n/a [n/a, n/a] |
| ble | distance_m | 3 | 21 | 15/0/6/0 | 1.000 | 1.000 [0.796, 1.000] | 1.000 | 0.000 [0.000, 0.390] |
| ble | distance_m | 8 | 12 | 12/0/0/0 | 1.000 | 1.000 [0.757, 1.000] | 1.000 | n/a [n/a, n/a] |
| ble | distance_m | n/a | 12 | 0/0/12/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.243] |
| ble | device_state | active | 21 | 21/0/0/0 | 1.000 | 1.000 [0.845, 1.000] | 1.000 | n/a [n/a, n/a] |
| ble | device_state | idle | 18 | 17/0/0/1 | 1.000 | 0.944 [0.742, 0.990] | 0.971 | n/a [n/a, n/a] |
| ble | device_state | n/a | 18 | 0/0/18/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.176] |
| ble | obstruction | none | 54 | 35/0/18/1 | 1.000 | 0.972 [0.858, 0.995] | 0.986 | 0.000 [0.000, 0.176] |
| ble | obstruction | wall | 3 | 3/0/0/0 | 1.000 | 1.000 [0.438, 1.000] | 1.000 | n/a [n/a, n/a] |
| ble | rf_environment | busy | 6 | 0/0/6/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.390] |
| ble | rf_environment | moderate | 45 | 38/0/6/1 | 1.000 | 0.974 [0.868, 0.995] | 0.987 | 0.000 [0.000, 0.390] |
| ble | rf_environment | quiet | 6 | 0/0/6/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.390] |
| wifi | all | all | 57 | 12/6/12/27 | 0.667 | 0.308 [0.186, 0.464] | 0.421 | 0.333 [0.163, 0.563] |
| wifi | distance_m | 1 | 12 | 3/0/0/9 | 1.000 | 0.250 [0.089, 0.532] | 0.400 | n/a [n/a, n/a] |
| wifi | distance_m | 3 | 21 | 6/6/0/9 | 0.500 | 0.400 [0.198, 0.643] | 0.444 | 1.000 [0.610, 1.000] |
| wifi | distance_m | 8 | 12 | 3/0/0/9 | 1.000 | 0.250 [0.089, 0.532] | 0.400 | n/a [n/a, n/a] |
| wifi | distance_m | n/a | 12 | 0/0/12/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.243] |
| wifi | device_state | active | 21 | 12/0/0/9 | 1.000 | 0.571 [0.365, 0.755] | 0.727 | n/a [n/a, n/a] |
| wifi | device_state | idle | 18 | 0/0/0/18 | n/a | 0.000 [0.000, 0.176] | 0.000 | n/a [n/a, n/a] |
| wifi | device_state | n/a | 18 | 0/6/12/0 | 0.000 | n/a [n/a, n/a] | 0.000 | 0.333 [0.163, 0.563] |
| wifi | obstruction | none | 54 | 9/6/12/27 | 0.600 | 0.250 [0.138, 0.411] | 0.353 | 0.333 [0.163, 0.563] |
| wifi | obstruction | wall | 3 | 3/0/0/0 | 1.000 | 1.000 [0.438, 1.000] | 1.000 | n/a [n/a, n/a] |
| wifi | rf_environment | busy | 6 | 0/0/6/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.390] |
| wifi | rf_environment | moderate | 45 | 12/6/0/27 | 0.667 | 0.308 [0.186, 0.464] | 0.421 | 1.000 [0.610, 1.000] |
| wifi | rf_environment | quiet | 6 | 0/0/6/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.390] |
| ble+wifi | all | all | 57 | 38/6/12/1 | 0.864 | 0.974 [0.868, 0.995] | 0.916 | 0.333 [0.163, 0.563] |
| ble+wifi | distance_m | 1 | 12 | 11/0/0/1 | 1.000 | 0.917 [0.646, 0.985] | 0.957 | n/a [n/a, n/a] |
| ble+wifi | distance_m | 3 | 21 | 15/6/0/0 | 0.714 | 1.000 [0.796, 1.000] | 0.833 | 1.000 [0.610, 1.000] |
| ble+wifi | distance_m | 8 | 12 | 12/0/0/0 | 1.000 | 1.000 [0.757, 1.000] | 1.000 | n/a [n/a, n/a] |
| ble+wifi | distance_m | n/a | 12 | 0/0/12/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.243] |
| ble+wifi | device_state | active | 21 | 21/0/0/0 | 1.000 | 1.000 [0.845, 1.000] | 1.000 | n/a [n/a, n/a] |
| ble+wifi | device_state | idle | 18 | 17/0/0/1 | 1.000 | 0.944 [0.742, 0.990] | 0.971 | n/a [n/a, n/a] |
| ble+wifi | device_state | n/a | 18 | 0/6/12/0 | 0.000 | n/a [n/a, n/a] | 0.000 | 0.333 [0.163, 0.563] |
| ble+wifi | obstruction | none | 54 | 35/6/12/1 | 0.854 | 0.972 [0.858, 0.995] | 0.909 | 0.333 [0.163, 0.563] |
| ble+wifi | obstruction | wall | 3 | 3/0/0/0 | 1.000 | 1.000 [0.438, 1.000] | 1.000 | n/a [n/a, n/a] |
| ble+wifi | rf_environment | busy | 6 | 0/0/6/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.390] |
| ble+wifi | rf_environment | moderate | 45 | 38/6/0/1 | 0.864 | 0.974 [0.868, 0.995] | 0.916 | 1.000 [0.610, 1.000] |
| ble+wifi | rf_environment | quiet | 6 | 0/0/6/0 | n/a | n/a [n/a, n/a] | n/a | 0.000 [0.000, 0.390] |

### 5.2 탐지 지연

| 관측 방식 | 그룹 | 값 | 양성 n | 탐지 n | 평균(s) | 중앙값(s) | p90(s) |
|---|---|---|---|---|---|---|---|
| ble | all | all | 39 | 38 | 4.461 | 2.543 | 8.979 |
| ble | distance_m | 1 | 12 | 11 | 3.382 | 2.090 | 8.743 |
| ble | distance_m | 3 | 15 | 15 | 4.843 | 3.115 | 8.719 |
| ble | distance_m | 8 | 12 | 12 | 4.971 | 2.875 | 9.051 |
| ble | device_state | active | 21 | 21 | 1.810 | 1.648 | 3.385 |
| ble | device_state | idle | 18 | 17 | 7.735 | 7.526 | 15.195 |
| ble | obstruction | none | 36 | 35 | 4.679 | 2.597 | 9.031 |
| ble | obstruction | wall | 3 | 3 | 1.915 | 1.307 | 3.200 |
| ble | rf_environment | moderate | 39 | 38 | 4.461 | 2.543 | 8.979 |
| wifi | all | all | 39 | 12 | 7.513 | 6.309 | 11.586 |
| wifi | distance_m | 1 | 12 | 3 | 7.194 | 7.151 | 9.546 |
| wifi | distance_m | 3 | 15 | 6 | 5.778 | 5.123 | 9.555 |
| wifi | distance_m | 8 | 12 | 3 | 11.300 | 11.006 | 18.429 |
| wifi | device_state | active | 21 | 12 | 7.513 | 6.309 | 11.586 |
| wifi | device_state | idle | 18 | 0 | n/a | n/a | n/a |
| wifi | obstruction | none | 36 | 9 | 8.896 | 7.460 | 13.377 |
| wifi | obstruction | wall | 3 | 3 | 3.363 | 4.384 | 4.699 |
| wifi | rf_environment | moderate | 39 | 12 | 7.513 | 6.309 | 11.586 |
| ble+wifi | all | all | 39 | 38 | 4.355 | 2.383 | 8.979 |
| ble+wifi | distance_m | 1 | 12 | 11 | 3.382 | 2.090 | 8.743 |
| ble+wifi | distance_m | 3 | 15 | 15 | 4.575 | 2.287 | 8.719 |
| ble+wifi | distance_m | 8 | 12 | 12 | 4.971 | 2.875 | 9.051 |
| ble+wifi | device_state | active | 21 | 21 | 1.618 | 1.103 | 2.597 |
| ble+wifi | device_state | idle | 18 | 17 | 7.735 | 7.526 | 15.195 |
| ble+wifi | obstruction | none | 36 | 35 | 4.650 | 2.490 | 9.031 |
| ble+wifi | obstruction | wall | 3 | 3 | 0.908 | 0.928 | 1.010 |
| ble+wifi | rf_environment | moderate | 39 | 38 | 4.355 | 2.383 | 8.979 |

### 5.3 기종 식별

| 관측 방식 | 식별 정확도(조건부) | 식별 macro-F1(조건부) | 종단간 macro-F1 |
|---|---|---|---|
| ble | 1.000 | 1.000 | 0.986 |
| wifi | 1.000 | 1.000 | 0.308 |
| ble+wifi | 1.000 | 1.000 | 0.923 |

| 관측 방식 | 범위 | 클래스 | support | 정밀도 | 재현율 | F1 |
|---|---|---|---|---|---|---|
| ble | conditional | EXAMPLE-GLASSES-A | 21 | 1.000 | 1.000 | 1.000 |
| ble | conditional | EXAMPLE-GLASSES-B | 17 | 1.000 | 1.000 | 1.000 |
| ble | end_to_end | EXAMPLE-GLASSES-A | 21 | 1.000 | 1.000 | 1.000 |
| ble | end_to_end | EXAMPLE-GLASSES-B | 18 | 1.000 | 0.944 | 0.971 |
| ble | end_to_end | none | 18 | 0.947 | 1.000 | 0.973 |
| wifi | conditional | EXAMPLE-GLASSES-A | 12 | 1.000 | 1.000 | 1.000 |
| wifi | conditional | EXAMPLE-GLASSES-B | 0 | n/a | n/a | n/a |
| wifi | end_to_end | EXAMPLE-GLASSES-A | 21 | 0.667 | 0.571 | 0.615 |
| wifi | end_to_end | EXAMPLE-GLASSES-B | 18 | n/a | 0.000 | 0.000 |
| wifi | end_to_end | none | 18 | 0.308 | 0.667 | 0.421 |
| ble+wifi | conditional | EXAMPLE-GLASSES-A | 21 | 1.000 | 1.000 | 1.000 |
| ble+wifi | conditional | EXAMPLE-GLASSES-B | 17 | 1.000 | 1.000 | 1.000 |
| ble+wifi | end_to_end | EXAMPLE-GLASSES-A | 21 | 0.778 | 1.000 | 0.875 |
| ble+wifi | end_to_end | EXAMPLE-GLASSES-B | 18 | 1.000 | 0.944 | 0.971 |
| ble+wifi | end_to_end | none | 18 | 0.923 | 0.667 | 0.774 |

- `conditional`: 실제 양성이면서 탐지된 시행만으로 계산 (탐지와 분리한 식별 성능)
- `end_to_end`: 모든 평가 시행, 레이블에 `none` 포함 (탐지+식별 결합 성능)
- 혼동행렬: 결과 폴더의 `confusion_*.csv`

### 5.4 그래프

![detection_rate__by_distance_m](figures/20261016T004920Z/detection_rate__by_distance_m.svg)  
`detection_rate__by_distance_m` — 값 표: `figures/20261016T004920Z/detection_rate__by_distance_m.csv`

### 5.5 지표 정의

| 지표 | 식 | 단위 | 기준 |
|---|---|---|---|
| precision | TP / (TP + FP) | 비율(0–1) | 시행 단위, 양성+음성 시행 |
| recall | TP / (TP + FN) | 비율(0–1) | 시행 단위, 양성 시행 (= 탐지율 detection_rate, TPR) |
| f1 | 2TP / (2TP + FP + FN) | 비율(0–1) | 시행 단위, 양성+음성 시행 |
| fpr | FP / (FP + TN) | 비율(0–1) | 시행 단위, 음성 시행 (오탐률) |
| latency | decision_time_s - event_time_s | 초(s) | 탐지된 양성 시행(TP)만. 미탐지는 n_positive - n_detected 로 별도 표시 |
| classification_accuracy | 정답 기종 = 예측 기종 비율 | 비율(0–1) | 실제 양성이면서 탐지된 시행(조건부) |
| macro_f1 | 기종별 F1의 산술평균 | 비율(0–1) | 조건부: 기종 레이블만 / 종단간: 'none' 제외 기종 레이블 |
| ci95 | Wilson score interval | 비율(0–1) | 재현율·오탐률의 95% 신뢰구간 |

## 6. 해석 (연구자 작성)

- 가설별 판정:
- 관측 방식 비교:
- 거리·상태·환경에 따른 차이:

## 7. 한계 (연구자 작성)

- 표본 수와 신뢰구간 폭:
- 통제 환경과 실제 환경의 차이:
- 펌웨어·앱 버전 의존성:
- 기타:

## 8. 다음 실험 (연구자 작성)

-

## 9. 재현 정보

| 항목 | 값 |
|---|---|
| run_id | 20261016T004920Z |
| 실행 시각(UTC) | 2026-10-16T00:49:20+00:00 |
| 실행 명령 | make metrics EXP=EXP-0000-example           |
| 설정 파일 / SHA-256 | experiments/EXP-0000-example/config.json / 78037f9afced0d49… |
| Python / 플랫폼 | 3.10.21 / Linux-6.18.33.2-microsoft-standard-WSL2-x86_64-with-glibc2.43 |
| git commit | (git 없음) |
| 결과 폴더 | results/EXP-0000-example/runs/20261016T004920Z/ |

재실행: `make report EXP=EXP-0000-example` (같은 원본·설정이면 같은 수치가 나와야 한다. 입력 해시는 `run_manifest.json` 참고)
