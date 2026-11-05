# 06 위치 평가·보고 (Evaluator / Reporter) 세부 기획

> 작성 2026-10-19. **세부 기획**이다. 측정값은 없다. 이 문서의 모든 수치 예시는 손계산 시험용이며 성능을 뜻하지 않는다.
> 상위 문서: [`../planning/localization.md`](../planning/localization.md) §6·§7, [`../planning/repo_gap.md`](../planning/repo_gap.md) §2·§3, [`../planning/architecture.md`](../planning/architecture.md)(포트 `GroundTruthSource`·`Evaluator`), [`../decisions.md`](../decisions.md).
> 재사용 근거: [`../../knowledge/metrics.md`](../../knowledge/metrics.md), `tools/aiglass/metrics.py`(`wilson_interval`, `quantile`, `binary_metrics`, `latency_summary`), `tools/aiglass/evaluate.py`(`DEFINITIONS`, `modality_sets` 순회, `predictions.csv` 계약), `tools/aiglass/report.py`(템플릿 채움, manifest 표), `tools/aiglass/common.py`(`build_manifest`, `SYNTHETIC_BANNER`).
> 언어·코드 위치 독립(G-01, G-02). 타입은 의사 타입으로 적는다.

## 1. 범위·책임

### 포함

- **시행(trial) 단위** 위치 평가(G-05): 창별 `LocationEstimate` 스트림을 시행별 **대표 추정** 1개로 줄이고 정답과 비교한다.
- 정답 형식(`TrialTruth`)과 `GroundTruthSource` 출력 계약(실측 격자 기록, 시뮬레이터 시나리오 공통).
- 지표: 점 오차 통계, 오차 CDF, 편향·공분산, 구역 정확도(조건부/종단), 가용률(시행·창), 첫 위치 지연(TTFF), 불확실도 적합도, 음성 시행 오탐 위치율, 탐지 지표(존재 여부만).
- 비교: 방식별(`ble`/`wifi`/`ble+wifi` 결합, G-10), 방법별(`method_id`, G-11 플러그인 4종 후보), 평활 전·후(LOC-FR-07), 대응(paired) 비교.
- 신뢰구간: 비율 = Wilson(현행). 분위수·오차 CI = **선택지로만** 정의(G-17, 실측 후 선택).
- 출력 파일·그림·보고서 절, 실행 manifest, 합성/실측 변형 표시 규칙.

### 제외

- 위치 추정 자체(`Localizer`, `Tracker`, `ZoneMapper` — 다른 세부 문서). 평가는 그 출력만 읽는다.
- 탐지 규칙 판정(평가는 판정 결과만 읽는다). **기종 분류 지표**(`class_*`, 기종 혼동행렬)는 계산하지 않는다(G-14, DET-FR-02).
- 연속 세션·이동 경로 지표(Fréchet 등): 시행 단위 결정(G-05)으로 범위 밖. 이동 시나리오는 미결정(LOC-D-09, §9 EV-D-09).
- 대시보드 화면(기술 미정, G-15). 평가는 대시보드가 읽을 파일/값만 낸다.
- 사람 위치·식별, 원본 MAC·페이로드·SSID 처리. 평가 입력에는 애초에 없다(Privacy gate 이후 데이터만).
- 수치 목표(합격 오차 등) 설정: 측정 후(G-17).

## 2. 관련 요구사항 ID

| ID | 이 문서에서의 반영 |
|---|---|
| LOC-FR-07 | 평활 전·후(`tracker_stage` = `raw`/`smoothed`)를 같은 지표로 계산 §4.6 |
| LOC-FR-08 | §6 지표를 `GroundTruthSource` 정답과 비교, manifest 기록 §4·§3.6 |
| LOC-FR-09 | 방식별 분리 계산 §4.6 |
| LOC-FR-02, ARC-FR-10 | 같은 입력에 여러 `method_id` 비교 §4.6 |
| LOC-FR-06 | 보정 세션 시행이 평가 집합에 섞이면 거부 §4.7 |
| LOC-NFR-01, ARC-NFR-02 | 결정성(bootstrap 포함 seed 고정) §4.8 |
| LOC-NFR-05, QA-FR-04 | 지표 공식 손계산 시험 §7 |
| LOC-NFR-07, ARC-NFR-04, SIM-NFR-06, PRV-FR-07 | 합성 표시 §4.9 |
| ARC-FR-11 | 정답은 `GroundTruthSource`로만 §3.1 |
| ARC-FR-13, QA-FR-07, ING-FR-15 | 실행 manifest §3.6 |
| DET-FR-02, DET-FR-06 | 탐지 지표 = 존재 여부만, Wilson CI 유지 §4.5 |
| QA-FR-03 | 시나리오 회귀의 비교 대상 = 이 문서의 `metrics.json` §6 |
| SIM-FR-12 | 실측·합성 비교 리포트는 이 평가 결과 두 개를 나란히 놓는다(§6) |

## 3. 인터페이스·데이터 정의

좌표계: 수평 2D, 단위 m, 원점 C1(`localization.md` §2). 높이(z) 처리는 LOC-D-06 미결정 → z 필드는 선택이며 지표는 2D만 계산한다(§9 EV-D-08). 시각은 **시행 기준 상대 초**(`t_rel_s`, 정렬 후 부여 — `architecture.md` 공통 이벤트 `trial_id`/`t_rel_s`).

### 3.1 `TrialTruth` (입력, `GroundTruthSource` 출력)

실측은 실험 설정 JSON의 `conditions[]`·격자점 표 + `trials.csv`에서, 시뮬레이터는 시나리오 JSON에서 같은 형식으로 만든다.

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `trial_id` | string | — | ✓ | 실험 내 고유(`trials.csv`) |
| `condition_id` | string | — | ✓ | 조건 속성 연결 키 |
| `repetition` | int ≥1 | — | ✓ | |
| `sample_type` | enum `positive`/`negative`/`control` | — | ✓ | 기존 `conditions[].sample_type` 의미 유지. `control` 은 모든 지표에서 제외하고 개수만 보고 |
| `duration_s` | float >0 | s | ✓ | 시행 길이(시행 구간 = [0, `duration_s`]) |
| `event_time_s` | float ≥0 \| null | s | positive ✓ | 안경 작동/진입 시각. negative·control 은 null |
| `truth_point_id` | string \| null | — | positive ✓ | 격자점 ID(예: `G23`). negative 는 null |
| `truth_x_m`, `truth_y_m` | float | m | positive ✓ | 측정(줄자·마킹)된 정답 좌표 |
| `truth_z_m` | float \| null | m | — | 기록만, 지표 미사용(EV-D-08) |
| `truth_zone_id` | string | — | positive ✓ | 정답 좌표를 **같은 `ZoneMapper`·같은 구역 설정**으로 변환한 값(평가기가 계산해 기록) |
| `truth_on_zone_boundary` | bool | — | positive ✓ | 정답 좌표가 구역 경계 위(거리 ≤ `zone_boundary_tol_m`)인지. 평가기가 계산하며, `true` 면 검증 오류(§4.7, X-08) — 통과한 positive 행은 항상 `false` |
| `position_class` | enum `interior`/`edge`/`corner` | — | positive ✓ | 구역 외곽 경계 기준: 두 축 모두 외곽 위 = corner, 한 축 = edge(`localization.md` §6 분해 요구) |
| `attributes` | map<string,string> | — | ✓(빈 맵 허용) | 방향·차폐·안경 상태 등 조건 속성. 개인정보 금지 |
| `truth_source` | enum `grid_record`/`sim_scenario` | — | ✓ | |
| `data_status` | enum(§4.9) | — | ✓ | |

결정(2026-10-19, X-08, EV-D-03): 정답 격자점은 구역 경계 위에 오지 않도록 실험을 설계한다(예: 오프셋 격자). 구체 격자·구역 수치는 구역 정의(LOC-D-10/U-04) 결정 후 정한다. `devices/hardware_plan.md` §2.4의 1 m 격자 25점안은 이 결정과 충돌한다(사분면이면 x=2 또는 y=2 인 점이 경계 위) → 격자 재설계 필요. 추정 좌표가 경계 위인 경우는 ZoneMapper `boundary_rule`(05)을 그대로 따른다.

### 3.2 `WindowEstimate` (입력, 위치 단계 출력의 평가용 투영)

`localization.md` §2 `LocationEstimate` + 평가 키.

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `trial_id` | string | — | ✓ | 정렬 단계가 부여 |
| `modality_set` | enum `ble`/`wifi`/`ble+wifi` | — | ✓ | `ble+wifi` = 결합 추정(G-10) |
| `method_id` | string | — | ✓ | 플러그인 ID |
| `tracker_stage` | enum `raw`/`smoothed` | — | ✓ | |
| `window_t_start_s`, `window_t_end_s` | float | s(시행 기준) | ✓ | |
| `emitted_at_s` | float \| null | s(시행 기준) | — | 실시간 경로에서 추정이 실제 나간 시각(워터마크 지연 포함). 재분석은 null 가능 |
| `status` | enum `ok`/`insufficient_sensors`/`no_detection`/`degenerate` | — | ✓ | `ok` 외는 모두 "추정 없음" |
| `x_m`, `y_m` | float \| null | m | status=ok ✓ | ok 인데 null·NaN·무한대면 계약 위반(§4.7) |
| `zone_id` | string \| null | — | — | 좌표 없이 구역만 내는 방법 허용(`localization.md` §2) |
| `uncertainty` | `Uncertainty` \| null | — | — | §3.3 |
| `calibration_id` | string \| null | — | — | |
| `n_sensors_used` | int | — | ✓ | |
| `data_status` | enum | — | ✓ | |

### 3.3 `Uncertainty` (불확실도 형태 LOC-D-05 미결정 → 네 형태 모두 평가 가능하게)

| `kind` | 추가 필드 | 의미 |
|---|---|---|
| `radius` | `level` ∈ (0,1), `radius_m` ≥ 0 | 정답이 반경 안에 있을 명목 확률 = `level` |
| `covariance` | `cov_m2` = [[σxx, σxy],[σxy, σyy]] (양의 정부호) | 2D 가우시안 가정 |
| `grid_posterior` | `cells[]`: {`x_m`,`y_m`,`p`}, `cell_size_m` | Σp = 1(±1e-9 허용) |
| `zone_probs` | map zone_id → p | Σp = 1(±1e-9 허용) |

### 3.4 `TrialDetection` (입력, 탐지 단계 출력)

기존 `predictions.csv` 계약에서 `pred_label` 제거: `trial_id`, `modality_set`, `pred_present`(bool), `decision_time_s`(float|null), `ruleset_hash`(DET-FR-04).

### 3.5 `TrialLocation` (중간 산출, 시행 대표 추정 — 파일 `trial_locations`)

키 (`trial_id`, `modality_set`, `method_id`, `tracker_stage`).

| 필드 | 타입 | 단위 | 설명 |
|---|---|---|---|
| `n_windows_eval` | int | — | 평가 구간(§4.2)에 속한 창 수 |
| `n_ok_windows_eval` | int | — | 그중 `status=ok` |
| `trial_status` | enum `ok`/`no_fix` | — | §4.2 규칙 |
| `x_hat_m`, `y_hat_m` | float \| null | m | 대표 좌표 |
| `zone_hat` | string \| null | — | 대표 좌표의 구역(`ZoneMapper`), 구역 전용 방법은 최빈 구역(§4.2) |
| `err_m` | float \| null | m | positive·ok 만 |
| `dx_m`, `dy_m` | float \| null | m | p̂ − p |
| `zone_correct` | bool \| null | — | |
| `ttff_s` | float \| null | s | §4.4 |
| `window_availability` | float \| null | 비율 | n_ok/n_windows (n_windows=0 → null) |
| `covered_rep` | bool \| null | — | 대표 추정 불확실도 적합(§4.4, 대표 불확실도 있을 때만) |
| `window_coverage` | float \| null | 비율 | 시행 내 창 단위 적합 비율 |
| `truth_*`, `sample_type`, `position_class`, `attributes.*` | — | — | 분해 보고용 복사 |

### 3.6 출력(논리 이름; 실제 경로는 G-02 결정 후)

| 산출물 | 형식 | 내용 |
|---|---|---|
| `trial_locations` | CSV | §3.5, 행 정렬 = (modality_set, method_id, tracker_stage, trial_id) 사전순 |
| `location_metrics` | CSV | 그룹(§4.6)별 지표 행. 열 = §4.3 지표 + `n_pos`, `n_ok`, `n_neg`, `n_control_excluded`, CI 열, `ci_method`, `data_status` |
| `error_cdf` | CSV | (그룹, `r_m`, `F`) — 모든 고유 오차값에서의 계단점 + 설정 반경 `cdf_radii_m` |
| `zone_confusion_<group>` | CSV | 행 = 정답 구역, 열 = 추정 구역 + `no_fix` |
| `per_point_metrics` | CSV | 격자점별 n, 중앙값·최대 오차, 편향(dx,dy), 가용률, 구역 정확도(종단) |
| `paired_comparison` | CSV | §4.6 대응 비교 |
| `detection_metrics`, `detection_latency` | CSV | §4.5 (기존 열 재사용, `class_*` 없음) |
| `metrics.json` | JSON | 위 전부의 요약 + `definitions`(지표별 공식·분모·단위 문자열, `evaluate.DEFINITIONS` 방식) + `notice`(합성 배너 또는 null) |
| `run_manifest.json` | JSON | `build_manifest` 필드 + 아래 추가 필드 |
| 그림 | 벡터 이미지(기존 저장소는 SVG) | §4.10 |
| 보고서 절 | Markdown | §4.10 |

`run_manifest.json` 추가 필드(기존: stage, experiment_id, data_status, run_id, executed_at_utc, invocation, environment, config sha256, inputs sha256, outputs):

| 필드 | 설명 |
|---|---|
| `stage` | `"location_eval"` |
| `inputs` | truth, window estimates, detections 파일 각각 경로+SHA-256 |
| `evaluation_config_sha256` | §5 `evaluation` 블록만의 해시(설정 전체 해시와 별도) |
| `methods[]` | {`method_id`, 플러그인 버전, 파라미터 해시, `calibration_id`} |
| `modality_sets[]`, `tracker_stages[]` | 평가한 조합 |
| `zone_config_sha256`, `layout_sha256` | 구역·센서 배치 해시 |
| `ruleset_hash` | 탐지 규칙 집합 해시 |
| `source_kinds[]` | sim/replay/csv/serial/mqtt/http/phone 중 사용된 것 |
| `scenario` | 합성일 때 {`scenario_id`, `seed`, 전파 모델 이름, 파라미터 해시}, 아니면 null |
| `fault_injection` | 주입 내역 해시 또는 null(실측 변형 판정 근거) |
| `ci` | {`method`, `B`, `seed`, `prng`, `alpha`} |
| `evaluator_version`, `definitions_sha256` | 지표 정의 문자열 해시(정의가 바뀌면 바뀜) |
| `excluded` | {`control`: n, `calibration_overlap`: n, `contract_violation`: n} |

## 4. 동작 상세

### 4.1 정상 흐름

```
load config → GroundTruthSource.trials() → TrialTruth[] (truth_zone, position_class 계산)
           → validate (§4.7) → load WindowEstimate[], TrialDetection[]
           → for each (modality_set, method_id, tracker_stage):
                 assign windows to trials (§4.2) → reduce → TrialLocation[]
           → metrics per group (§4.3–4.6) → CI (§4.8)
           → write outputs + metrics.json + run_manifest.json (§3.6)
           → figures, report section (§4.10)
```

상태: `loaded → validated → reduced → computed → written`. 어느 단계든 오류면 부분 출력 없이 종료(출력은 임시 위치에 쓰고 완료 시 한 번에 옮김).

### 4.2 창 → 시행 배정과 대표 추정

1. **배정**: `WindowEstimate.trial_id` 가 같은 창 중 `window_assignment` 규칙(§5)을 만족하는 것. 후보: `contained`(t_start ≥ 0 이고 t_end ≤ duration_s) / `by_t_end`(0 < t_end ≤ duration_s). (EV-D-04)
2. **평가 구간**: positive = [`event_time_s` + `settle_s`, `duration_s`], negative = [`settle_s`, `duration_s`]. 창은 `window_t_end_s` 가 구간 안이면 포함. `settle_s` 는 실측 후.
3. **시행 상태**: `n_ok_windows_eval ≥ min_ok_windows` 이면 `ok`, 아니면 `no_fix`. `min_ok_windows` 실측 후(정수 ≥1).
4. **대표 추정** `trial_reducer`(EV-D-01):
   - `median_xy`: ok 창 x, y 각각의 중앙값(`quantile(·,0.5)` 선형 보간). 대표 불확실도 없음.
   - `mean_xy`: 각각 산술평균. 대표 불확실도 없음.
   - `last_ok`: 평가 구간 마지막 ok 창(동시각이면 t_start 큰 것). 그 창의 불확실도 사용.
   - `tracker_final`: `tracker_stage=smoothed` 의 마지막 ok 창(raw 에 지정 시 설정 오류).
5. **구역 대표**: 좌표가 있으면 `zone_hat = ZoneMapper(x_hat, y_hat)`. 좌표 없이 구역만 내는 방법은 ok 창 `zone_id` 최빈값, 동률이면 구역 ID 사전순 첫 값(결정성). 이때 점 오차 지표는 해당 그룹에서 `n/a`.

### 4.3 위치 지표 (positive 시행 기준)

기호: P = positive 시행 집합(`control` 제외), N_pos = |P|; O ⊂ P = `trial_status=ok` 이고 좌표 있는 시행, N_ok = |O|; eᵢ = √((x̂ᵢ−xᵢ)² + (ŷᵢ−yᵢ)²). 분모 0 → `n/a`(기존 `safe_div` 규칙).

| 지표(열 이름) | 식 | 분모 | 단위 | CI |
|---|---|---|---|---|
| `err_median_m`, `err_p75_m`, `err_p90_m`, `err_p95_m` | `quantile(sorted e, q)` 선형 보간(`metrics.quantile`, numpy 기본과 동일) | N_ok | m | 선택(§4.8) |
| `err_max_m`, `err_min_m` | max/min eᵢ | N_ok | m | 없음 |
| `err_mean_m` | (1/N_ok)Σeᵢ | N_ok | m | 선택 |
| `err_rms_m` | √((1/N_ok)Σeᵢ²) | N_ok | m | 선택 |
| `cdf(r)` | #{i∈O: eᵢ ≤ r}/N_ok (≤ 포함) | N_ok | 비율 | Wilson(반경별) |
| `bias_x_m`, `bias_y_m` | (1/N_ok)Σdxᵢ, (1/N_ok)Σdyᵢ, dx = x̂ − x | N_ok | m | 선택 |
| `bias_norm_m` | √(bias_x² + bias_y²) | N_ok | m | — |
| `cov_xx_m2`, `cov_yy_m2`, `cov_xy_m2` | 표본 공분산 1/(N_ok−1) Σ(dx−b̄x)(dy−b̄y) 등 | N_ok−1 (N_ok<2 → n/a) | m² | — |
| `zone_acc_conditional` | #{i∈O: zone_hatᵢ = truth_zoneᵢ}/N_ok_zone | N_ok_zone = ok 이고 zone_hat 있는 시행 | 비율 | Wilson |
| `zone_acc_end_to_end` | #{i∈P: zone_hatᵢ = truth_zoneᵢ}/N_pos (no_fix = 오답) | N_pos | 비율 | Wilson |
| `availability` | N_ok/N_pos (구역 전용 방법은 ok 수) | N_pos | 비율 | Wilson |
| `window_availability_mean` | 시행별 `window_availability` 의 평균(시행 가중 동일) | n_windows_eval>0 인 positive 시행 수 | 비율 | 선택 |
| `ttff_*` | §4.4 | | s | |
| `coverage_*` | §4.4 | | 비율 | |

- 오차 통계는 **항상 `availability`, N_pos, N_ok 와 같은 행**에 낸다(`localization.md` §6 원칙). 오차만 따로 출력하는 경로를 두지 않는다.
- 경계 위 정답점은 설정·시나리오 검증 단계에서 거부되므로(§4.7, X-08) 구역 지표에 들어오지 않는다. 별도 경계점 처리 규칙·`n_boundary_truth` 열은 두지 않는다.

### 4.4 시간·불확실도·음성 지표

**첫 위치 지연(TTFF)** — positive 시행만.
- ttffᵢ = t_first − `event_time_s`. t_first = 시행 구간 전체(평가 구간이 아님, `settle_s` 무시)에서 첫 `ok` 창의 `ttff_basis` 시각(`window_end` = `window_t_end_s` / `emitted` = `emitted_at_s`, EV-D-05).
- 음수(작동 전 ok — 다른 신호 혼동 가능)는 그대로 둔다(기존 탐지 지연 규칙과 동일).
- 요약: `latency_summary` 재사용 → `ttff_n`, `ttff_mean_s`, `ttff_median_s`, `ttff_p90_s`, `ttff_min_s`, `ttff_max_s` + `ttff_n_no_fix` = 시행 구간 내 ok 창이 하나도 없는 positive 시행 수. 무한대 대입 금지.

**불확실도 적합도** — positive·ok 시행. 대상 창/추정 j 의 "포함" 판정:
- `radius`: eⱼ ≤ `radius_m`. 명목 = `level`.
- `covariance`: d² = Δᵀ Σ⁻¹ Δ (Δ = 추정 − 정답) ≤ χ²₂(q) = −2 ln(1−q). q = 설정 `coverage_nominal_levels`(복수 허용). Σ 특이 → 해당 창 `contract_violation` 집계 후 제외.
- `grid_posterior`: 확률 내림차순으로 셀을 누적해 처음 Σp ≥ q 가 되는 집합(HPD, 동률은 (x,y) 사전순)에 정답이 속한 셀이 들면 포함. 정답이 셀 경계면 x, y 작은 쪽 셀(결정성).
- `zone_probs`: 포함 판정 대신 `zone_brier` = (1/N) Σⱼ Σₖ (pⱼₖ − 1[k = truth_zoneⱼ])², `zone_true_prob_mean` = (1/N)Σ pⱼ,truth.

두 수준으로 낸다:
- `coverage_rep` = #{covered_rep}/N_rep, N_rep = 대표 불확실도가 있는 positive·ok 시행 수(`last_ok`/`tracker_final` 만). Wilson.
- `coverage_window` = (1/M) Σⱼ window_coverageⱼ, window_coverageⱼ = 시행 j 평가 구간 ok 창 중 포함 비율, M = 불확실도 있는 ok 창이 1개 이상인 positive 시행 수(시행 동일 가중; 창 간 상관 때문에 창 풀링 비율은 내지 않음).
- 같은 행에 `coverage_nominal` 과 `coverage_gap` = 관측 − 명목. 명목이 창마다 다르면(radius level 혼재) 수준별로 행을 나눈다.

**음성 시행 오탐 위치율** — negative 시행(N_neg).
- `false_location_rate` = #{negative 시행 중 `trial_status=ok`}/N_neg. Wilson. (§4.2 같은 `min_ok_windows`·`settle_s` 사용)
- 보조 `false_location_window_rate_mean` = negative 시행별 (ok 창 수/평가 구간 창 수)의 평균.
- 오탐 위치의 좌표 분포는 `false_location_points` 로 기록(구역별 개수만, 좌표 원값은 시행 단위 파일에만).

### 4.5 탐지 지표 (존재 여부만)

- y_true = (`sample_type` = positive), y_pred = `pred_present`; control 제외. `binary_counts` → `binary_metrics` 재사용(정밀도·재현율·F1·FPR·특이도·정확도, 재현율·FPR Wilson).
- 탐지 지연 = TP 시행의 `decision_time_s − event_time_s`, `latency_summary` 재사용, 미탐지 수 함께.
- 기종 레이블·`class_*`·다중 클래스 혼동행렬은 만들지 않는다(G-14). 2×2 탐지 혼동행렬만.
- 탐지와 위치는 **독립 산출**: 위치 `availability` 는 탐지 결과로 거르지 않는다(`no_detection` 창은 그냥 ok 아님).

### 4.6 방식·방법 비교

- **그룹 키** = (`modality_set`, `method_id`, `tracker_stage`) × 선택적 분해 차원 `breakdown_by`(예: `truth_point_id`, `position_class`, `truth_zone_id`, `attributes.<키>`). 전체(분해 없음) 행은 항상 낸다.
- 모든 그룹은 **같은 시행 집합 P**를 분모로 쓴다. 어떤 방식이 시행을 못 냈으면 그건 `no_fix` 로 셈(방식마다 다른 시행을 빼면 비교 불가).
- **대응 비교**(`paired_comparison`): 설정 `comparisons[]` 의 (A, B) 쌍마다(A, B = 그룹 키),
  - `n_both_ok`, `n_only_A_ok`, `n_only_B_ok`, `n_neither`(가용률 차이를 숨기지 않음)
  - 둘 다 ok 인 시행에서 Δᵢ = e_Bᵢ − e_Aᵢ: `delta_median_m`, `delta_mean_m`, `n_B_better`(Δ<0), `n_A_better`(Δ>0), `n_tie`(|Δ| ≤ `tie_tol_m`)
  - `zone_acc_e2e_diff` = acc_B − acc_A(같은 P)
  - 유의성 검정·CI 는 §4.8 선택지(EV-D-07).
- `ble+wifi` 는 결합 Localizer 출력 그대로 평가(결합 방식 자체는 위치 문서 책임). 평가기는 개별 방식 결과를 섞어 결합을 만들지 않는다.

### 4.7 오류·경계 처리

| 상황 | 처리 |
|---|---|
| positive 인데 truth 좌표 없음, 필수 필드 누락 | 검증 오류, 종료 |
| 정답 좌표가 구역 경계로부터 `zone_boundary_tol_m` 이내(`truth_on_zone_boundary=true`) | 검증 오류 `truth_on_zone_boundary`, 종료(X-08). 실측 시행 기록과 sim 시나리오 모두 같은 검사 |
| truth 좌표가 구역 외곽 밖 | 경고, `position_class=outside` 로 기록하고 구역 지표에서 제외 수 보고 |
| `status=ok` 인데 x/y null·NaN·∞, 공분산 비양정부호, 확률합 ≠ 1 | 해당 창 `contract_violation` 집계 후 "추정 없음" 처리, manifest `excluded` 기록. 비율 > `max_contract_violation_ratio`(실측 후) 이면 종료 |
| 같은 키(trial, modality, method, stage, t_start, t_end) 중복 창 | 검증 오류(조용한 중복 제거 금지) |
| 창이 없는 시행 | `no_fix`, `window_availability=null` |
| 시행에 truth 는 있으나 추정 파일에 해당 (modality, method) 행 0 | `no_fix`(누락도 실패로 셈), 그룹 전체가 0행이면 경고 |
| 보정 모델 입력 시행 ID와 평가 시행 ID 겹침(LOC-FR-06) | 겹친 시행을 제외하고 `calibration_overlap` 수 기록. 설정 `on_calibration_overlap` = `error`/`exclude`(EV-D-10) |
| 입력들의 `data_status` 가 서로 다름(실측+합성) | 오류, 종료(`simulation_replay.md` §6: 한 실험에 섞지 않음) |
| N=0 인 분모 | `n/a`, CI 도 `n/a` |
| 분위수 CI 가 정의되지 않는 작은 N(§4.8) | 경계값 `n/a`, 사유 열 `ci_note` |

### 4.8 신뢰구간 (선택지; 선택은 실측 후, G-17)

- 비율(가용률, 구역 정확도, CDF(r), 적합도, 오탐 위치율, 재현율·FPR): **Wilson 95%**(`wilson_interval`, 현행 유지, z=1.96).
- 오차 분위수·평균·편향·대응 차이: `ci.method` 설정값으로 선택.
  - `none`: CI 미보고, N 만 명시.
  - `order_statistic`(분위수 전용, 분포 무가정): 오름차순 e₍₁₎..e₍N₎, F = Binomial(N, q) CDF. l = max{k ≥ 1 : F(k−1) ≤ α/2}, u = min{k ≤ N : F(k−1) ≥ 1−α/2}. 구간 [e₍l₎, e₍u₎], 실제 포함확률 F(u−1) − F(l−1) 도 기록. l 또는 u 가 없으면 `n/a`.
  - `bootstrap_trial`: 재표본 단위 = **시행**(창 아님), 그룹별 positive 시행을 복원추출 B회, 각 회 통계량 재계산, 백분위 [α/2, 1−α/2] 를 `quantile` 로. `B`, `seed` 필수, 난수 생성기 이름을 manifest `ci.prng` 에 기록(언어마다 생성기가 달라 교차 언어 재현은 보장하지 않음 — EV-D-06). no_fix 시행도 함께 뽑혀 N_ok 가 회마다 변할 수 있음.
  - `bootstrap_cluster`: 재표본 단위 = 격자점(같은 점 반복 시행 묶음). 반복 간 상관 반영, 표본 수 작아짐.
- 대응 비교 검정 후보(EV-D-07): 부호 검정(n_B_better vs n_A_better, 정확 이항), 대응 bootstrap, 미보고.

### 4.9 합성·실측 변형 표시 규칙

`data_status` 값: `real`(실측), `synthetic`(시뮬레이터; 기존 `synthetic_example` 체계와의 관계는 `simulation_replay.md` §9-8 미결정), `real_perturbed`(실측 재생 + 고장 주입, "실측 변형") — 값 이름은 EV-D-11.

1. 출력의 `data_status` = 입력들의 상태(모두 같아야 함, §4.7). `fault_injection` 이 null 이 아닌 실측 재생은 `real_perturbed`.
2. `synthetic` 이면: 콘솔 첫 줄 `SYNTHETIC_BANNER`, `metrics.json.notice` = 배너, 모든 CSV 행 `data_status` 열, 모든 그림 하단 배너 문구, 보고서 맨 위 인용 블록(기존 `report.py` `data_status_notice` 문구) — 다섯 곳 모두.
3. `real_perturbed` 이면 같은 다섯 곳에 "실측 변형 — 고장 주입 결과, 실측 성능 아님" 표시와 주입 내역 해시.
4. 출력 검증기: `data_status ≠ real` 인데 다섯 곳 중 하나라도 표시가 없으면 오류(SIM-NFR-06). 시험 TC-EV-16.
5. 합성 지표는 보고서 "성능" 절에 넣지 않고 "파이프라인 동작 확인" 절에만 둔다(`architecture.md` 시험 단계 2).

### 4.10 그림·보고서 절

그림(그룹마다; 배너 규칙 §4.9):
- 오차 CDF(계단, 그룹 겹쳐 그림, 범례에 N_ok/N_pos 표기)
- 격자 오차 지도: 격자점 위치에 중앙값 오차 크기 + 편향 화살표(dx, dy), 센서 위치 표시, 사람 표시 없음
- 구역 혼동행렬(`no_fix` 열 포함)
- 가용률·구역 정확도(종단) 막대 + Wilson 구간
- 불확실도 적합도: 명목 수준 vs 관측 포함률 점(대각선 기준)
- TTFF 분포(점/상자) + no_fix 수 주석

보고서 "위치 평가" 절(템플릿 자리표시자 추가는 구현 시 `templates/AGENTS.md` 규칙 따름):
1. 데이터 상태 배너 / 2. 평가 설정 요약(reducer, settle_s, min_ok_windows, 구역 정의, `zone_boundary_tol_m`, CI 방법) / 3. 시행 수 표(positive/negative/control 제외/보정 겹침 제외/계약 위반) / 4. 방식×방법 요약표(가용률, 중앙값·p90 오차, 종단 구역 정확도, 오탐 위치율 — 항상 같은 표) / 5. 그림 / 6. 격자점·위치 분류별 분해 / 7. 대응 비교 / 8. 불확실도 적합도 / 9. 탐지 지표(존재 여부) / 10. 한계(N, 합성 여부, 시행 간 상관) / 11. 재현 정보(manifest 표: run_id, 명령, 설정·입력 해시, 방법·보정 ID, seed).

## 5. 설정 키 (JSON, 실험 설정의 `evaluation.location` 블록)

```json
{
  "evaluation": {
    "location": {
      "modality_sets": ["ble", "wifi", "ble+wifi"],
      "methods": ["<method_id>", "..."],
      "tracker_stages": ["raw", "smoothed"],
      "window_assignment": "미결정(EV-D-04): contained | by_t_end",
      "settle_s": "실측 후",
      "min_ok_windows": "실측 후",
      "trial_reducer": "미결정(EV-D-01): median_xy | mean_xy | last_ok | tracker_final",
      "ttff_basis": "미결정(EV-D-05): window_end | emitted",
      "zone_boundary_tol_m": "실측 후(마킹 정밀도) / 설정값 — 정답점 경계 검사용(X-08)",
      "quantiles": [0.5, 0.75, 0.9, 0.95],
      "cdf_radii_m": "실측 후(구역 크기 결정 후)",
      "coverage_nominal_levels": "미결정(LOC-D-05 결정 후)",
      "breakdown_by": ["truth_point_id", "position_class", "truth_zone_id"],
      "comparisons": [{"a": ["ble", "<method>", "raw"], "b": ["ble+wifi", "<method>", "raw"]}],
      "tie_tol_m": "실측 후",
      "max_contract_violation_ratio": "실측 후",
      "on_calibration_overlap": "미결정(EV-D-10): error | exclude",
      "ci": {"method": "실측 후(G-17): none | order_statistic | bootstrap_trial | bootstrap_cluster",
             "alpha": 0.05, "B": "실측 후", "seed": "필수(정수)"}
    }
  }
}
```

- `quantiles`, `alpha`, `breakdown_by` 예시 값은 정의상 선택(기존 metrics.md 의 중앙값·p90 관행과 Wilson 95%)이지 측정 목표가 아니다.
- "실측 후"/"미결정" 값이 남은 상태로 실측 평가를 실행하면 설정 검증 오류. 합성 파이프라인 시험은 시험 전용 설정 파일에 값을 명시해 실행(값은 시험용이며 권고값 아님).

## 6. 다른 구성요소와의 계약

| 상대 | 방향 | 계약 |
|---|---|---|
| `GroundTruthSource`(실측 격자 기록 / 시뮬레이터) | → 평가 | §3.1 `TrialTruth`. 시뮬레이터는 시나리오의 정지 격자점을 시행으로 내보내야 함 |
| 시간 정렬(C10) | → 평가 | 모든 창에 `trial_id`, 시행 기준 t 부여. 평가는 시각 보정을 하지 않음 |
| Localizer/Tracker/ZoneMapper | → 평가 | §3.2·§3.3. 평가는 `ZoneMapper` 를 **같은 설정 해시로** 다시 호출해 정답 구역을 만든다(구역 정의 불일치 방지) |
| 탐지 | → 평가 | §3.4 |
| Calibrator | → 평가 | `CalibrationModel` 의 `calibration_id` 와 입력 시행 ID 목록(겹침 검사) |
| 저장(JSONL+SQLite, G-04) | ↔ | 평가 입력은 저장소 조회 결과 또는 재생 산출 파일 어느 쪽이든 같은 레코드. 평가 결과는 파생 결과로 원본과 분리 저장(ING-FR-10) |
| 대시보드·API | 평가 → | `metrics.json`, `trial_locations` 를 읽기 전용으로 제공. 실시간 화면의 "현재 오차"는 시행 진행 중이므로 표시 여부·정의는 대시보드 문서 책임 |
| 시나리오 회귀(QA-FR-03) | 평가 → | `metrics.json` 수치 + `definitions_sha256` 를 골든과 비교(허용 오차 G-17) |
| 실측·합성 비교(SIM-FR-12) | 평가 → | 같은 설정으로 낸 두 `metrics.json` 을 나란히(합성 쪽 배너 유지) |
| 공통 실행 기록 | 평가 → | `build_manifest` 형식 + §3.6 추가 필드 |

## 7. 테스트 케이스 (하드웨어 없이, 손계산)

공통 고정 입력 **F1**: 구역 = 사분면, 4×4 m, 반열린 구간 [0,2)·[2,4](외곽 4 는 닫힘) — SW=[0,2)×[0,2), NW=[0,2)×[2,4], NE, SE. 한 방식·한 방법·raw. 시험용 설정: `trial_reducer=last_ok`, `settle_s=0`, `min_ok_windows=1`, `window_assignment=contained`, `ttff_basis=window_end`.

| 시행 | type | truth | event_time_s | 대표 추정 | 불확실도(radius, level 0.9) | pred_present |
|---|---|---|---|---|---|---|
| T1 | positive | (1, 1) SW | 10 | (1, 1) SW, 첫 ok 창 t_end 13 | r=0.5 | true |
| T2 | positive | (0.5, 0.5) SW | 10 | (1.5, 0.5) SW, 첫 ok 11 | r=0.5 | true |
| T3 | positive | (1, 1) SW | 10 | (1, 3) NW, 첫 ok 9.5 | r=2.5 | true |
| T4 | positive | (0.5, 0.5) SW | 10 | (2.3, 2.9) NE, 첫 ok 15 | r=1.0 | true |
| T5 | positive | (3, 3) NE | 10 | 없음(모두 insufficient_sensors) | — | false |
| T6 | negative | — | — | ok 창 1개 | — | true |
| T7 | negative | — | — | 없음 | — | false |
| T8 | control | — | — | ok | — | true |

| ID | 입력 | 기대 결과 |
|---|---|---|
| TC-EV-01 점 오차 | F1 | e = [0, 1, 2, 3]; N_pos=5, N_ok=4 |
| TC-EV-02 분위수 | F1 | median 1.5, p75 2.25, p90 2.7, p95 2.85, max 3, min 0 |
| TC-EV-03 평균·RMS | F1 | mean 1.5, RMS √3.5 = 1.870829 |
| TC-EV-04 CDF | F1, r = 1, 2, 2.5 | F(1)=0.5, F(2)=0.75(≤ 포함), F(2.5)=0.75 |
| TC-EV-05 편향·공분산 | F1 (dx=[0,1,0,1.8], dy=[0,0,2,2.4]) | bias=(0.7, 1.1); cov_xx=0.76, cov_yy=1.64, cov_xy=0.413333 (N−1) |
| TC-EV-06 구역 | F1 | conditional 2/4=0.5 Wilson [0.150036, 0.849964]; end-to-end 2/5=0.4 Wilson [0.117618, 0.769280]; 혼동행렬 SW→SW 2, SW→NW 1, SW→NE 1, NE→no_fix 1 |
| TC-EV-07 가용률 | F1 | 4/5 = 0.8, Wilson [0.375528, 0.963777] |
| TC-EV-08 TTFF | F1 | [3, 1, −0.5, 5] → mean 2.125, median 2.0, p90 4.4, min −0.5, max 5, n_no_fix 1 |
| TC-EV-09 오탐 위치율 | F1 | 1/2 = 0.5, Wilson [0.094529, 0.905471]; T8 은 모든 분모에서 빠지고 `n_control_excluded=1` |
| TC-EV-10 적합도(radius) | F1 | 포함 T1(0≤0.5), T3(2≤2.5); 불포함 T2, T4 → coverage_rep 0.5, nominal 0.9, gap −0.4 |
| TC-EV-11 적합도(covariance) | Σ=I, q=0.95 → χ² 경계 5.991465 | Δ=(1,1): d²=2 포함; Δ=(3,0): d²=9 불포함; Σ=[[1,1],[1,1]](특이) → contract_violation |
| TC-EV-12 탐지 | F1 pred_present | TP4 FN1 FP1 TN1 → recall 0.8, FPR 0.5, precision 0.8; `class_*` 열 없음 |
| TC-EV-13 reducer | 한 시행 ok 창 (1,1),(2,1),(1,3) 시간순 | median_xy → (1,1); mean_xy → (4/3, 5/3); last_ok → (1,3) |
| TC-EV-14 분위수 CI(순서통계) | N=4, q=0.5, α=0.05 | F(0)=0.0625 > 0.025 → l 없음 → `n/a`, `ci_note` 기록. N=9 → [e₍2₎, e₍8₎], 포함확률 0.960938 |
| TC-EV-15 대응 비교 | A 오차 T1..T4 = [0,1,2,3]; B = [1,1,no_fix,2] | n_both_ok 3, n_only_A_ok 1; Δ=[1,0,−1] → delta_median 0, delta_mean 0, B_better 1, A_better 1, tie 1(tie_tol 0) |
| TC-EV-16 합성 표시 | F1 을 data_status=synthetic 로 | 다섯 곳 배너 존재; 그림 하나에서 배너 제거 후 검증기 → 오류 |
| TC-EV-17 상태 혼합 | truth=real, 추정=synthetic | 종료, 출력 없음 |
| TC-EV-18 보정 겹침 | 보정 입력 시행 {T2} | exclude 모드: N_pos=4, `calibration_overlap=1`; error 모드: 종료 |
| TC-EV-19 결정성 | F1 + bootstrap_trial(B, seed 고정) 2회 실행 | manifest 시각 필드 외 모든 출력 바이트 동일 |
| TC-EV-20 분모 0 | positive 시행 0개 | 모든 위치 지표 `n/a`, 오류 아님 |
| TC-EV-21 경계 정답점 | truth (2,1), 추정 (1.9,1) | `truth_on_zone_boundary=true` → 검증 오류 `truth_on_zone_boundary`, 종료(지표 미계산). 같은 추정에 truth (2.5,1) 이면 통과 |
| TC-EV-22 중복 창 | 같은 키 창 2개 | 검증 오류 |
| TC-EV-23 방식 공통 분모 | wifi 가 T1만 ok | wifi availability 1/5(시행 빠지지 않음) |
| TC-EV-24 개인정보 | 출력 전체 스캔 | 금지 컬럼명·MAC 형태 값 없음(QA-FR-06 검사기 재사용) |

## 8. 완료 기준

1. TC-EV-01~24 가 하드웨어·네트워크 없이 `make test` 로 통과(QA-FR-01).
2. 시뮬레이터 seed 고정 시나리오 → 위치 → 평가가 종단 실행되고 §3.6 산출물 전부 + 배너 다섯 곳이 생성됨.
3. `metrics.json.definitions` 의 각 지표 공식·분모·단위 문자열이 이 문서 §4.3~4.5 와 일치하고 `knowledge/metrics.md` 에 위치 지표 절이 추가됨(`knowledge/AGENTS.md` 동기화 규칙, 구현 시점에).
4. 같은 입력 2회 실행 결과 동일(TC-EV-19).
5. 보고서 "위치 평가" 절이 §4.10 순서로 생성되고, 오차 수치가 가용률 없이 나오는 곳이 없음.
6. 기종 분류 지표가 새 평가 출력에 없음.

## 9. 미결정

| ID | 사항 | 선택지와 장단점 |
|---|---|---|
| EV-D-01 | 시행 대표 추정(`trial_reducer`) | median_xy: 이상 창에 강건, 대표 불확실도 없음 / mean_xy: 단순, 이상치 민감 / last_ok: 실시간 화면과 같은 값, 단일 창 잡음 그대로 / tracker_final: 평활 효과 반영, raw 에 못 씀. **제안**: 복수 reducer 를 동시에 계산해 비교 후 결정 |
| EV-D-02 | 시행 ok 기준·안정 시간 | `min_ok_windows`, `settle_s` 값(실측 후). 크면 가용률 낮고 오차 안정 |
| EV-D-03 | 구역 경계 정답점 | **결정(2026-10-19, X-08)**: 정답점이 경계 위에 오지 않게 실험 설계(예: 오프셋 격자), 경계로부터 `zone_boundary_tol_m` 이내면 검증 오류 `truth_on_zone_boundary`. `hardware_plan.md` 의 1 m 격자 25점안은 이 결정과 충돌 → 격자 재설계 필요. 구체 격자·구역 수치는 구역 정의(LOC-D-10/U-04)와 함께 미결정, `zone_boundary_tol_m` 값은 실측 후 |
| EV-D-04 | 창의 시행 배정 | contained: 경계 창 버림, 깨끗함 / by_t_end: 창 손실 없음, 시행 밖 관측 섞임 |
| EV-D-05 | TTFF 기준 시각 | window_end: 재분석 결정적 / emitted: 실시간 지연(워터마크) 반영, 재분석 시 값 없음 |
| EV-D-06 | 분위수·오차 CI 방법(G-17) | none / order_statistic: 무가정, 작은 N 에서 n/a / bootstrap_trial: 유연, 반복 간 상관 무시 / bootstrap_cluster: 상관 반영, 점 25개로 표본 작음. 교차 언어 bootstrap 재현 불가 |
| EV-D-07 | 대응 비교 유의성 | 부호 검정 / 대응 bootstrap / 미보고(차이와 N만) |
| EV-D-08 | 높이(z) | LOC-D-06 결정 따름. 현재 2D 만 |
| EV-D-09 | 이동 시나리오 평가 | 시행 단위 결정(G-05) 하에서는 제외. 필요해지면 정답 타임라인(LOC-D-12)과 경로 지표 별도 기획 |
| EV-D-10 | 보정·평가 시행 겹침 처리 | error: 안전 / exclude: 실행은 되나 실수 은폐 가능 |
| EV-D-11 | `data_status` 값 이름 | 기존 `synthetic_example` 재사용 / `synthetic`·`real_perturbed` 신규(`simulation_replay.md` §9-8) |
| EV-D-12 | 결과 보존 | 시행 단위 파일 장기 보존 / 집계만 / 기한 후 파기(G-18 미결정 항목) |
| EV-D-13 | 그림·보고서 형식 | 기존 SVG·Markdown 유지 / 대시보드와 공유 형식(G-15 와 연결) |

## 10. 참고

- 저장소: `docs/planning/localization.md` §2·§6·§9(LOC-D-05~08·10·12), `docs/planning/repo_gap.md` §2·§3, `docs/planning/architecture.md`(포트 표, ARC-FR-11·13, ARC-NFR-04), `docs/planning/simulation_replay.md` §6·§9, `docs/planning/detection_privacy_quality.md`(QA-FR, D-08·D-13), `docs/decisions.md`(G-05·G-09·G-10·G-11·G-14·G-17), `knowledge/metrics.md`, `data/README.md`(trials.csv), `devices/hardware_plan.md` §2.4(1 m 격자 25점).
- 코드 재사용: `tools/aiglass/metrics.py`(`safe_div`, `wilson_interval`, `quantile`, `binary_counts`, `binary_metrics`, `latency_summary`), `tools/aiglass/evaluate.py`(`DEFINITIONS`, `modality_sets`, 출력·manifest 흐름), `tools/aiglass/report.py`(`data_status_notice`, manifest 표), `tools/aiglass/common.py`(`build_manifest`, `SYNTHETIC_BANNER`, `is_synthetic`).
- 외부 근거(상위 문서 경유, 이 문서에서 새로 확인하지 않음): Moayeri 2021(ISO/IEC 18305 설명 — 점 오차 통계·편향/공분산 진단) — `localization.md` §10.
- χ²₂ 분위수 −2 ln(1−q) 와 이항 순서통계 구간은 표준 확률 성질이며 TC-EV-11·14 손계산으로 검증한다.
