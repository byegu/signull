# 05 위치 추정(Localization) 세부 기획

> 작성 2026-10-19. **세부 기획**이다. 측정값은 없고, 이 문서의 어떤 수치도 이 연구실의 성능이나 권장값이 아니다. 시험 케이스의 숫자는 손계산용 가상 입력이다.
> 상위 문서: [`../planning/localization.md`](../planning/localization.md)(개략 계획, LOC-FR/NFR/D), [`../planning/architecture.md`](../planning/architecture.md)(C11~C17, 포트), [`../planning/ingest_server_ui.md`](../planning/ingest_server_ui.md)(창·센서 상태), [`../decisions.md`](../decisions.md)(결정 사항은 구속), 근거 [`../../knowledge/localization_methods.md`](../../knowledge/localization_methods.md).
> 표기: **[출처]** = 위 근거 노트가 원문 확인한 내용 / **[추정]** = 판단 / "실측 후" = 값이 측정 전이라 비워 둔 설정 키. 언어·코드 위치와 무관하게 쓴다(G-01, G-02). 아래 형식은 의사 타입이다.

---

## 1. 범위·책임

### 포함
- **FeatureExtractor**: 탐지를 통과한 창 요약(`WindowSummary`)을 방법별 특징(센서별 대표 RSSI, 보정 적용, 결측 표시)으로 바꾼다.
- **Localizer 플러그인 계약**과 후보 4종의 구현 명세(G-11): ① 근접·가중 중심(`proximity`, `wcl`), ② 경로손실 거리 기반 삼변측량·min-max(`trilat`, `minmax`), ③ 지문 kNN(`knn`), ④ 베이즈 격자(`bayes_grid`).
- 방식 모드: **BLE 단독, Wi-Fi 단독, 결합(fused)** 모두 지원(G-10).
- **Calibrator**: 기준 비컨 기반 센서 오프셋, 경로손실 A·n 적합, 지문 지도 수집, 드리프트 감시. 수집은 **시행 단위**(G-05).
- **Tracker**(선택적 시간 평활), **ZoneMapper**(좌표 → 구역), 불확실도 표현, 상태 코드.
- 출력은 **좌표 + 구역**(G-09).

### 제외
- 창 분할·워터마크(C11, 수집 기획), 탐지 규칙 판정(C12), 시간 정렬(C10), 저장 형식 자체(C15), 위치 지표 계산(C14 평가 기획; 이 문서는 평가가 쓰는 출력 필드만 정함), 시뮬레이터 전파 모델 구현(C01).
- 사람 식별·추적, 기종 분류(G-14), 원본 MAC·페이로드·SSID 처리. 위치 엔진은 이것들을 **입력으로 받지 않는다**.
- 동시 여러 대 안경의 위치 분리: 구역 내 안경 1대로 제한(G-08). 한 창에 대상이 둘 이상이면 오류로 처리(§4.8).

---

## 2. 관련 요구사항 ID

| ID | 내용(요약) | 이 문서 반영 |
|---|---|---|
| LOC-FR-01 | `WindowSummary`+`layout`만으로 추정, 장비 무의존 | §3.1, §6 |
| LOC-FR-02 | `method_id` 선택, 같은 입력에 여러 방법 비교 | §3.4, §4.1 |
| LOC-FR-03 | 보정 불필요 1종 + 보정 필요 1종 이상 | §4.2~4.5 (4종 모두 명세) |
| LOC-FR-04 | 센서 부족 시 `insufficient_sensors` | §3.6, §4.1 |
| LOC-FR-05 | ZoneMapper, 구역 정의는 설정 | §4.9 |
| LOC-FR-06 | CalibrationModel 생성, ID·입력 해시, 보정/평가 세션 분리 | §3.3, §4.7 |
| LOC-FR-07 | Tracker 켜고 끄기, 평활 전·후 모두 산출 | §4.8 |
| LOC-FR-08 | 지표 계산용 출력 | §3.5, §6 |
| LOC-FR-09 | 방식별(ble/wifi/ble+wifi) 따로 계산 | §4.6 |
| LOC-FR-10 | 합성 장면으로 끝까지 실행 | §7 |
| LOC-NFR-01~07 | 결정성, 처리 시간, 하드코딩 금지, 원본 주소 배제, 손계산 시험, (패키지 제약은 G-01로 해제), 합성 표시·해시 기록 | §4.1, §5, §7 |
| ARC-FR-10, ARC-FR-11 | Localizer 플러그인, GroundTruthSource 정답 | §3.4, §6 |
| ING-FR-09 | 창마다 사용 가능 센서 목록 전달 | §3.1 `sensor_states`·`sensors_online` |
| 결정 | G-05 시행 단위, G-08 1대 제한, G-09 좌표+구역, G-10 따로+결합, G-11 4종 플러그인, G-12 전파 모델 교체 가능·JSON 설정 | 전반 |

---

## 3. 인터페이스·데이터 정의

필수: ● 필수 / ○ 선택. 좌표는 m, 원점 C1, x·y 수평(`hardware_plan.md` §3.1). RSSI는 dBm, 차이는 dB. 시각은 서버 정렬 시각 ms(정수).

### 3.1 입력 `LocInput` (C11 창 요약 + C12 판정 결과)

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `window_id` | int64 | — | ● | 창 식별자(C11 부여, 정의는 04 §3 `floor((t_start_ms − origin_ms) / hop_ms)`) |
| `t_start_ms`, `t_end_ms` | int | ms | ● | 창 경계(정렬 후 서버 시각) |
| `session_id` | string | — | ● | 실험 세션 |
| `trial_id` | string\|null | — | ○ | 시행 중이면 시행 ID(G-05). Tracker 초기화·평가에 사용 |
| `target_ref` | string | — | ● | 탐지 규칙 그룹이 묶은 **대상 참조**(토큰 기반, 원본 주소 아님). 04 `Detection.target_key` 에서 옴. 외부 출력에는 노출하지 않음(G-16) |
| `group_id` | string\|null | — | ○ | 같은 안경의 BLE·Wi-Fi 를 잇는 탐지 규칙 그룹 ID(04 §3.6). 결합(fused) 모드의 대상 연결용. **내부 전달 전용**: 탐지→위치 사이에서만 쓰고 `LocationEstimate`·Store·API·화면에 기록·노출하지 않는다(X-03 결정 2026-10-19). 재분석 때는 같은 `rule_set_hash` 로 다시 계산 |
| `modality` | enum `ble`\|`wifi` | — | ● | 이 요약의 방식. 결합은 §4.6에서 두 입력을 묶음 |
| `sensor_states` | list[`SensorState`] | — | ● | 설정의 **모든** observer 1행(04 §3.4 `SensorWindowState`, X-02). 관측 0건이지만 살아 있는 센서 행 포함 → "살아 있는데 못 들음"과 "센서 없음/죽음"을 구분 |
| `sensors_online` | list[string] | — | ● | `sensor_states` 중 `live=true` 인 observer_id 목록(파생, ING-FR-09) |
| `per_sensor` | list[`SensorSummary`] | — | ● | 관측이 있는 센서만. 빈 목록 허용(→ `no_detection`) |
| `data_status` | enum `measured`\|`synthetic`\|`measured_perturbed` | — | ● | 합성 표시 전파(필수 조건 5) |
| `config_hash` | string | — | ● | 창·탐지 설정 해시 |

`SensorSummary`

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `observer_id` | string | — | ● | 예: `OBS-C1-BLE` |
| `n_obs` | int | 건 | ● | 창 안 관측 수 |
| `rssi_mean_dbm` | float | dBm | ● | dB 척도 산술 평균 |
| `rssi_median_dbm` | float | dBm | ● | 중앙값 |
| `rssi_max_dbm` | float | dBm | ● | 최댓값 |
| `rssi_std_db` | float\|null | dB | ○ | n_obs<2면 null |
| `per_channel` | list[{`channel`:int, `n_obs`:int, `rssi_median_dbm`:float}] | — | ○ | 수신 채널 정보가 있을 때만(ESP32 제공 여부 **미확인**) |

`SensorState` (04 §3.4 `SensorWindowState` 와 같은 필드·의미, 04 §4.3 판정)

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `observer_id`, `modality` | string | — | ● | |
| `live` | bool | — | ● | `false` 면 결측(센서 없음/죽음). `true` 이고 `n_obs_matched=0` 이면 "살아 있는데 대상 못 들음" |
| `state` | enum `unknown`\|`online`\|`stale`\|`offline` | — | ● | 이벤트 시각 기준 |
| `coverage` | float | 비율 | ● | 창 길이 중 live 였던 비율 |
| `n_obs_matched`, `n_hb` | int | 건 | ● | |
| `seq_gaps` | int | 건 | ○ | 창 안 `seq` 누락 수 |
| `n_drop_delta` | int | 건 | ○ | 창에 걸친 hb `n_drop` 증가분 |
| `reboot_in_window` | bool | — | ● | |
| `t_quality_state` | string | — | ● | 창 안 최악 정렬 상태 |

각 방법이 이 정보(특히 살아 있는데 못 들은 센서, `coverage`·`seq_gaps`·`n_drop_delta`)를 어떻게 쓸지는 방법별 미결정(§9).

### 3.2 배치 `Layout` (C17 설정에서 읽음)

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `layout_id` | string | — | ● | |
| `nodes[]` | {`node_id`, `x`, `y`, `z`, `observers`:{`ble`?:string, `wifi`?:string}} | m | ● | 센서 위치. 한 노드에 BLE·Wi-Fi 보드가 있으나 실제 위치 차(≥10 cm, `hardware_plan.md` §3.1)를 무시할지는 §9 |
| `area` | {`polygon`: list[[x,y]]} | m | ● | 위치 추정 대상 영역(기본 시연은 4 m 정사각형) |
| `target_height_m` | float\|null | m | ○ | 3D 거리 보정용(LOC-D-06). null이면 2D |
| `layout_hash` | string | — | ● | 위 내용의 정규화 JSON 해시. 보정 모델과 일치 검사 |

### 3.3 보정 모델 `CalibrationModel`

공통 메타데이터

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `calibration_id` | string | ● | 내용 해시 기반 ID |
| `kind` | enum `offset`\|`pathloss`\|`fingerprint`\|`drift_baseline` | ● | 한 모델 = 한 종류. 방법은 여러 모델을 참조 가능 |
| `modality` | enum `ble`\|`wifi` | ● | 방식별 분리 |
| `source_kind` | enum `reference_beacon`\|`glasses` | ● | 보정 신호원(§4.7.5) |
| `layout_hash` | string | ● | 생성 시 배치 |
| `session_ids` | list[string] | ● | 보정 세션(평가 세션과 겹치면 생성 거부, LOC-FR-06) |
| `trial_ids` | list[string] | ● | 사용 시행 |
| `input_hash` | string | ● | 입력 특징 레코드 정렬 후 해시 |
| `created_at` | string(ISO 8601) | ● | 생성 시각(내용 해시에는 제외) |
| `feature_stat` | enum `mean`\|`median`\|`max` | ● | 보정 때 쓴 창 요약 통계. 추정 때와 다르면 `calibration_mismatch` |
| `data_status` | 위와 같음 | ● | 합성 보정이면 합성 |
| `tool_version` | string | ● | |

종류별 내용

| kind | 내용 필드 |
|---|---|
| `offset` | `offsets`: {observer_id: {`offset_db`: float, `se_db`: float, `n_windows`: int}}. 보정 RSSI = 원 RSSI − offset_db |
| `pathloss` | `scope`: `per_sensor`\|`common`; `d0_m`: float; `params`: {observer_id 또는 `*`: {`A_dbm`, `n`, `sigma_db`(잔차 표준편차), `rmse_db`, `n_points`, `d_min_m`, `d_max_m`(적합에 쓴 거리 범위)}} |
| `fingerprint` | `points[]`: {`point_id`, `x`, `y`, `vector`: {observer_id: {`mean_dbm`, `std_db`, `n_windows`, `missing_rate`}}}; `grid_spec`(격자 생성 규칙 기록) |
| `drift_baseline` | `beacon_position`: {x,y}; `baseline`: {observer_id: {`median_dbm`, `std_db`}} |

### 3.4 Localizer 플러그인 계약

```
describe() -> MethodInfo
locate(features: FeatureSet, layout: Layout, calib: CalibrationBundle, params: MethodParams) -> LocationEstimate
```

`MethodInfo`

| 필드 | 타입 | 설명 |
|---|---|---|
| `method_id` | string | `proximity` `wcl` `trilat` `minmax` `knn` `bayes_grid` (+ 결합 래퍼 `fuse_*`, §4.6) |
| `method_version` | string | 알고리즘 변경 시 증가 |
| `min_sensors` | int | 방법의 이론적 최소(아래 표). 설정 `min_sensors`는 이보다 작을 수 없음 |
| `requires_calibration` | list[kind] | 필수 보정 종류 |
| `optional_calibration` | list[kind] | 있으면 사용 |
| `outputs` | set{`coords`, `zone_direct`} | 좌표 산출 / 구역 직접 산출 |
| `uncertainty_kinds` | set (§3.5) | 낼 수 있는 불확실도 형태 |
| `modalities` | set{`ble`,`wifi`,`fused`} | 지원 방식 |
| `uses_rng` | bool | 난수 사용 여부(4종 모두 false; Tracker 입자 필터만 true) |

| method_id | 이론 최소 센서 | 필수 보정 | 선택 보정 | 출력 | 불확실도 |
|---|---|---|---|---|---|
| `proximity` | 1 | — | offset | coords(센서 위치)·zone_direct | zone_probs(퇴화: 0/1) |
| `wcl` | 1 (해 의미는 2 이상) | — | offset | coords | radius(경험식) |
| `trilat` | 3 | pathloss | offset | coords | cov2, radius |
| `minmax` | 2 (상자 교집합) | pathloss | offset | coords | box, radius |
| `knn` | 1(공통 차원) | fingerprint | offset | coords·zone_direct | radius, zone_probs |
| `bayes_grid` | 1 | pathloss 또는 fingerprint | offset | coords·zone_direct | grid, cov2, radius, zone_probs |

규칙: `locate`는 **상태 없는 순수 함수**다(같은 입력 → 같은 출력, 시계·난수·네트워크·파일 접근 없음). 실패는 예외가 아니라 `status`로 낸다. 프로그래밍 오류(스키마 위반)만 예외. 이 성질 덕분에 단일 프로세스·어댑터 별도 프로세스·MQTT 버스 구성(G-03) 모두에서 같은 구현을 쓴다.

`FeatureSet` (FeatureExtractor 출력)

| 필드 | 타입 | 설명 |
|---|---|---|
| `window_id`, `t_start_ms`, `t_end_ms`, `trial_id`, `modality_mode` | | `modality_mode` ∈ `ble`\|`wifi`\|`fused` |
| `features[]` | {`observer_id`, `node_id`, `modality`, `rssi_dbm`(선택 통계 + 오프셋 적용), `rssi_raw_dbm`, `n_obs`, `std_db`} | 사용 가능한 센서 |
| `missing[]` | {`observer_id`, `reason`: `offline`\|`no_obs`\|`below_min_obs`\|`excluded`, `state`, `coverage`} | 결측 사유. `offline` = `live=false`(센서 없음/죽음, `state` 로 세분), `no_obs` = `live=true` 인데 대상 관측 0(살아 있는데 못 들음) |
| `stat` | `mean`\|`median`\|`max` | LOC-D-03 |
| `offset_applied` | bool, `calibration_ids` | |

### 3.5 출력 `LocationEstimate`

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `estimate_id` | string | — | ● | (window_id, modality_mode, method_id, stage, params_hash) 해시 |
| `window_id`, `t_start_ms`, `t_end_ms`, `session_id`, `trial_id` | | ms | ●/○ | 입력에서 복사 |
| `modality_mode` | `ble`\|`wifi`\|`fused` | — | ● | |
| `stage` | `raw`\|`tracked` | — | ● | Tracker 전·후(LOC-FR-07) |
| `method_id`, `method_version`, `params_hash` | string | — | ● | |
| `calibration_ids` | list[string] | — | ● | 없으면 빈 목록 |
| `status` | enum (§3.6) | — | ● | |
| `x`, `y` | float\|null | m | ● | `status≠ok` 이거나 zone_direct 전용이면 null |
| `z_assumed_m` | float\|null | m | ○ | 3D 거리 보정에 쓴 대상 높이 |
| `uncertainty` | `Uncertainty`\|null | — | ● | 아래 |
| `zone_id` | string\|null | — | ● | ZoneMapper 결과. 영역 밖은 `outside` |
| `zone_probs` | {zone_id: float}\|null | 비율 | ○ | 합 1 |
| `n_sensors_used` | int | 개 | ● | |
| `sensors_used` | list[observer_id] | — | ● | |
| `flags` | list[string] | — | ● | `clipped_to_area`, `outside_hull`, `extrapolated_distance`, `box_expanded`, `fused_partial`, `drift_warning`, `tie_broken`, `low_n_obs` |
| `debug` | object | — | ○ | 센서별 가중치·거리·잔차·이웃 등. 기록 여부 설정 `localization.debug.record` |
| `data_status` | | — | ● | 입력 전파 |
| `config_hash`, `layout_hash` | string | — | ● | |

출력에는 `target_ref`를 **넣지 않는다**(G-16, 1대 제한이므로 불필요). 내부 저장에 필요하면 Store가 별도 열로 둔다(§6).

`Uncertainty` — `kind`에 따라 필드가 다르다. 주 형태는 LOC-D-05(미결정)이므로 플러그인은 지원하는 형태를 **모두** 채울 수 있게 하고, 설정 `localization.uncertainty.emit`로 기록 대상을 고른다.

| kind | 필드 | 의미 |
|---|---|---|
| `radius` | `r_m`, `level`(명목 포함 확률, 예 0.5/0.9는 설정), `calibrated`: bool | 원. `calibrated=false`면 경험식(WCL 등)이라 확률 의미 없음 |
| `cov2` | `sxx`, `sxy`, `syy` (m²) | 2×2 공분산 |
| `box` | `xmin`,`xmax`,`ymin`,`ymax` | min-max 상자 |
| `grid` | `grid_ref`(격자 사양 해시), `probs_ref`(저장 위치) 또는 인라인 `probs` | 사후확률 격자. 크기 때문에 인라인 여부 설정 |
| `zone_probs` | 상위 `zone_probs` 사용 | 구역 확률 |

`radius`의 공분산 변환(cov2가 있을 때): 2D 가우시안 가정 시 `r = sqrt(λ_max · χ²₂(level))`, χ²₂(p) = −2 ln(1−p). 가우시안 가정은 [추정]이며 `calibrated=false`로 표시하고, 실제 적합도는 평가의 "불확실도 적합도" 지표로 확인한다.

### 3.6 상태 코드

| status | 의미 | 발생 조건 | x,y |
|---|---|---|---|
| `ok` | 추정 성공 | | 값 |
| `no_detection` | 대상 관측 없음 | `per_sensor` 빈 목록, 또는 결합 모드에서 두 방식 모두 없음 | null |
| `insufficient_sensors` | 사용 가능 센서(`live=true` 이고 `n_obs ≥ min_obs_per_sensor`) < `min_sensors` | §4.1. live 센서 기준으로 바꿀지는 §9 | null |
| `degenerate` | 계산 불가 | WCL 가중치 합 0, 삼변측량 행렬 특이·미수렴, min-max 빈 교집합(정책 `fail`), 베이즈 사후 전부 0, kNN 공통 차원 부족 | null |
| `no_calibration` | 필수 보정 모델 없음 | `requires_calibration` 미충족 | null |
| `calibration_mismatch` | 보정 모델이 입력과 불일치 | `layout_hash`·`modality`·`feature_stat` 불일치, 보정 세션 = 현재 평가 세션 | null |
| `multiple_targets` | 한 창에 대상 둘 이상 | G-08 위반 입력 | null |

`flags`는 `ok`에 붙는 경고이며 status를 바꾸지 않는다. 기존 개략 계획의 4개(`ok`, `insufficient_sensors`, `no_detection`, `degenerate`)에 3개를 더했다(세부 정의).

---

## 4. 동작 상세

### 4.1 공통 흐름 (창 1개, 방식 모드 1개, 방법 1개)

1. **입력 검사**: 스키마 위반 → 예외(버그). `per_sensor` 비었으면 `no_detection`. `target_ref`가 같은 창에서 둘 이상이면 `multiple_targets`.
2. **센서 필터**: `observer_id`가 layout에 없으면 제외(`excluded`, 경고 로그). `sensor_states` 에서 `live=false` 면 `offline`, `live=true` 인데 `per_sensor` 에 없으면 `no_obs`, `n_obs < min_obs_per_sensor`(실측 후)면 `below_min_obs` 로 결측 처리(`state`·`coverage` 함께 기록).
3. **특징 추출**: `stat`(설정) 값을 대표 RSSI로. `offset` 보정이 설정되어 있으면 `rssi_dbm = raw − offset_db`. 채널 정보 사용 여부는 설정(§9).
4. **보정 검사**: `requires_calibration` 미충족 → `no_calibration`; 메타데이터 불일치 → `calibration_mismatch`.
5. **센서 수 검사**: 사용 가능 수(2단계를 통과한 센서 = `live=true` 이고 관측 있는 센서) < max(`describe().min_sensors`, 설정 `min_sensors`) → `insufficient_sensors`. 04 §4.3 은 이 규정을 따른다.
6. **`locate`** 실행 → raw 추정.
7. **영역 처리**: 좌표가 `area` 밖이면 설정 `clip_to_area`(true면 가장 가까운 경계점으로 투영하고 `clipped_to_area`, false면 그대로 두고 `outside_hull`).
8. **ZoneMapper**(§4.9) → `zone_id`.
9. **Tracker**(§4.8, 켜졌을 때) → `stage=tracked` 추정을 **추가로** 낸다. raw는 항상 남긴다.
10. 출력에 `data_status`, 해시들을 붙여 내보낸다.

같은 창에 설정된 여러 `(modality_mode, method_id)` 조합을 모두 돌려 각각 출력한다(LOC-FR-02, LOC-FR-09).

공통 보조식

- 경로손실 모델 [출처: Zafari 2019]: `P(d) = A − 10 n log10(d / d0)`. A는 d0에서의 RSSI.
- 거리 역산: `d̂ = d0 · 10^((A − P) / (10 n))`; 결과를 `[d_clamp_min_m, d_clamp_max_m]`(실측 후)로 자르고, 보정 적합 범위 `[d_min_m, d_max_m]` 밖이면 `extrapolated_distance` 플래그.
- 수평 거리(3D 보정, LOC-D-06 (b) 선택 시): `Δz = z_sensor − target_height_m`, `r̂ = sqrt(max(d̂² − Δz², 0))`. `d̂ < |Δz|`면 r̂=0, 플래그 `extrapolated_distance`.
- 거리 표준편차 근사(가중용, 1차 테일러): `σ_d ≈ d̂ · ln(10) · σ_P / (10 n)`, σ_P는 보정 `sigma_db`. [추정: 로그정규 근사의 1차 항]

### 4.2 근접(`proximity`)과 가중 중심(`wcl`)

**proximity**
- 입력: 보정 RSSI P_i, 센서 위치 L_i.
- 출력: `i* = argmax P_i`; `(x,y) = L_{i*}`의 수평 좌표; `zone_direct` = 설정 `proximity.sensor_zone_map`(센서 → 구역, 예: C1 → 사분면 Q1)에 있으면 그 구역.
- 동률(차이 ≤ `tie_eps_db`, 실측 후): 설정 `tie_policy` = `fail`(→ `degenerate`) / `lowest_id`(observer_id 사전순 첫째, 플래그 `tie_broken`) / `midpoint`(동률 센서 중점).
- 불확실도: `zone_probs`는 i* 구역 1.0(퇴화). 좌표 해상도가 없으므로 지표 해석 시 주의.
- 실패 양상: 센서 수신 편차·차폐에 민감, 구역 경계 근처 오판 [출처: localization.md §3].

**wcl** [출처: Wang et al. 2010]
- 가중치: `w_i = max(P_i − P_min, 0)^g`. Wang의 정의는 g=1(dB 선형). g≠1은 [추정] 변형이며 설정 `wcl.exponent`(기본값 없음 → 실측 후, 문헌 기준선 비교 시 1).
- `P_min` 결정 `wcl.p_min_mode`:
  - `fixed`: `wcl.p_min_dbm`(실측 후; 수신 감도 근처 값).
  - `relative`: `P_min = min_i P_i − wcl.p_min_margin_db`(실측 후). 항상 모든 센서가 양의 가중치를 받음.
- 위치: `p̂ = Σ w_i L_i / Σ w_i`.
- 불확실도(경험식, `calibrated=false`): `r = sqrt(Σ w_i ‖L_i − p̂‖² / Σ w_i)`.
- 실패: `Σ w_i = 0` → `degenerate`. 경계·꼭짓점 대상이 **중심 쪽으로 편향**[출처]; 결과가 항상 센서 볼록 껍질 안이라 `outside_hull`은 생기지 않음.
- 보정: 필수 없음. `offset` 있으면 적용.

### 4.3 경로손실 거리 기반: 삼변측량(`trilat`)과 min-max(`minmax`)

공통 입력: P_i, L_i, `pathloss` 보정(A_i, n_i, σ_i). 거리 r̂_i는 §4.1 보조식.

**trilat** — 가중 비선형 최소제곱
- 목적함수: `min_p Σ_i w_i (‖p − L_i‖ − r̂_i)²`, `w_i = 1/σ_{d,i}²`(`trilat.weighting = inverse_var`) 또는 1(`uniform`).
- 초기값 `trilat.init`: `wcl`(위 WCL 결과) / `centroid`(센서 중심) / `linear`(아래 선형해).
- 선형해(초기값·대안 `trilat.solver=linear`): 기준 센서 k(가장 강한 센서)를 빼서
  `2(x_i − x_k) x + 2(y_i − y_k) y = r̂_k² − r̂_i² + x_i² − x_k² + y_i² − y_k²`, i≠k → `A p = b`를 최소제곱 `p = (AᵀA)⁻¹Aᵀb`.
- 반복(`solver=gauss_newton` 또는 `levenberg_marquardt`): 잔차 `f_i = ‖p − L_i‖ − r̂_i`, 야코비 행 `J_i = (p − L_i)ᵀ / ‖p − L_i‖`; `Δ = −(JᵀWJ + λI)⁻¹ JᵀW f`. 종료: `‖Δ‖ < trilat.tol_m` 또는 `trilat.max_iter`(둘 다 구현 파라미터, 정확도 목표 아님). ‖p − L_i‖ = 0이면 작은 값으로 대체(구현 상수, 설정 키 `trilat.eps_m`).
- 불확실도: `cov = s² (JᵀWJ)⁻¹`, `s² = Σ w_i f_i² / (m − 2)` (m>2), m=2면 s²=1·(weighting이 inverse_var일 때). `radius`는 §3.5 변환.
- 실패: `AᵀA` 또는 `JᵀWJ`의 조건수 > `trilat.max_cond`(실측 후) → `degenerate`; 미수렴 → `degenerate`(debug에 마지막 p). 일관성 없는 거리 집합에서 잔차 작은 이상치 가능[출처: Langendoen & Reijers 2003] → 잔차 RMS를 debug에 기록하고 `trilat.max_residual_m`(실측 후) 초과 시 플래그 `high_residual`(status 유지) — 거부 여부는 §9.
- 최소 센서 3(2D). 4 모서리 중 3개는 공선이 아니므로 기하적 퇴화는 센서 2개 이하에서만 발생.

**minmax** [출처: Langendoen & Reijers 2003 §2.3.2]
- 상자: `B_i = [x_i − r̂_i, x_i + r̂_i] × [y_i − r̂_i, y_i + r̂_i]`.
- 교집합: `xmin = max_i(x_i − r̂_i)`, `xmax = min_i(x_i + r̂_i)`, y 동일.
- 위치: `p̂ = ((xmin+xmax)/2, (ymin+ymax)/2)`.
- 빈 교집합(xmin>xmax 또는 ymin>ymax) 정책 `minmax.empty_policy`:
  - `fail` → `degenerate`.
  - `expand`: 모든 r̂_i에 같은 배율 s를 곱해 교집합이 생기는 최소 s를 구함(축별로 s = 필요한 값의 최댓값; 해석적: x축 조건 `x_j − s r̂_j ≤ x_i + s r̂_i` → `s ≥ (x_j − x_i)/(r̂_i + r̂_j)`, 모든 쌍·두 축의 최댓값), 플래그 `box_expanded`, debug에 s.
  - `midpoint_of_violation`: 축별로 xmin>xmax이면 (xmin+xmax)/2 사용, 플래그 `box_expanded`.
- 불확실도: `box` 그대로, `radius = ½·대각선`(`calibrated=false`).
- 실패: 대상이 앵커 영역 밖이면 오차 큼[출처: Booranawong 2020]; 거리 오차가 작을 땐 trilat보다 부정확[출처].

### 4.4 지문 kNN(`knn`)

- 입력: 온라인 벡터 `v = {observer: P}`, 지문 지도 `points[j].vector[o].mean_dbm = F_j(o)`.
- 특징 공간 `knn.feature_space`:
  - `absolute`: P 그대로.
  - `relative`: 각 벡터에서 공통 센서 평균을 뺌 (`P_o − mean_o P`). 신호원 송신 출력 차이(비컨 vs 안경)를 상쇄하려는 목적 [추정, LOC-D-04 (a)].
- 결측 처리 `knn.missing_policy`:
  - `common_only`: 온라인·지도 양쪽에 있는 센서만 사용, 공통 수 < `knn.min_common`(실측 후)인 지도점은 후보 제외. 후보가 0이면 `degenerate`.
  - `fill`: 없는 쪽을 `knn.missing_fill_dbm`(실측 후)로 채움.
- 거리 `knn.metric`: `euclidean` `D_j = sqrt(Σ_o (v_o − F_j(o))²)` / `manhattan` / `std_weighted` `sqrt(Σ_o ((v_o − F_j(o))/max(std_j(o), knn.std_floor_db))²)`. `common_only`에서 차원 수가 다르면 `D_j / sqrt(m_j)`로 정규화(설정 `knn.normalize_by_dims`).
- 이웃: D_j 오름차순 상위 k(`knn.k`, 실측 후). 동률은 point_id 사전순(결정성).
- 가중 `knn.weighting`: `uniform` / `inverse_distance` `w_j = 1/(D_j + knn.eps)`.
- 좌표: `p̂ = Σ w_j (x_j, y_j) / Σ w_j`.
- 구역 직접(`zone_direct`): 이웃의 구역(지도점 좌표를 ZoneMapper로 매핑)에 가중 투표, `zone_probs` = 정규화 가중합.
- 불확실도: `radius = sqrt(Σ w_j ‖(x_j,y_j) − p̂‖² / Σ w_j)` (`calibrated=false`).
- 보정: `fingerprint` 필수(수집 §4.7.3). 오프셋은 지도와 온라인에 **같이** 적용하거나 둘 다 미적용(지도 메타 `offset_calibration_id`로 확인, 불일치 시 `calibration_mismatch`).
- 실패: 환경·배치 변화 시 재수집 필요; 비컨 지도가 안경에 맞는지 **미확인**[출처 노트]; 출력이 지도점 볼록 껍질 안으로 제한(가장자리 편향 [추정]).

### 4.5 베이즈 격자(`bayes_grid`)

- 격자: `area`를 `bayes.cell_m`(실측 후 아님 — 계산 해상도이나 결과에 영향, §9) 간격으로 나눈 셀 중심 g. 영역 밖 여유 `bayes.margin_m`(0이면 영역 안만).
- 사전 `bayes.prior`: `uniform` / `tracker`(이전 사후를 이동 커널로 퍼뜨린 것, §4.8 재귀형일 때만).
- 셀별 기대 RSSI μ_o(g), 표준편차 σ_o(g) — `bayes.likelihood_source`:
  - `pathloss`: `μ_o(g) = A_o − 10 n_o log10(d_o(g)/d0)`, d_o(g)는 3D/2D 거리(LOC-D-06), `σ_o = max(sigma_db_o, bayes.sigma_floor_db)`. d_o(g) < d0면 d0로 자름.
  - `fingerprint`: 지도점에서 보간 `bayes.interp` = `nearest` / `idw`(역거리 가중, 지수 `bayes.idw_power`); σ는 지도 `std_db`를 floor와 함께.
- 우도(센서 독립 가정 [출처: Zafari 2019 확률적 방법]): `log L(g) = Σ_o log N(P_o; μ_o(g), σ_o(g)²)`. 상관·비가우시안은 가정 위반 가능(§9).
- 결측 센서 `bayes.missing_policy`: `ignore`(항 생략) / `censored`(`live=true` 인데 관측 없음(`missing.reason=no_obs`) → `log Φ((P_sens − μ_o(g))/σ_o)`, `P_sens` = `bayes.sensitivity_dbm` 실측 후). `live=false`(`offline`) 센서는 항상 생략.
- 템퍼링(과신 완화, 선택): `log L / bayes.temperature`(실측 후, 1이면 없음) [추정].
- 사후: `log post(g) = log prior(g) + log L(g)`; log-sum-exp로 정규화. 모든 값이 −∞/NaN → `degenerate`.
- 점 추정 `bayes.point`: `mean`(Σ post·g) / `map`(최대 셀, 동률은 셀 인덱스 순).
- 불확실도: `cov2` = 사후 공분산, `grid`(설정 시), `radius` = 점 추정 중심으로 누적 사후가 `level` 이상이 되는 최소 반경(셀 중심 거리 정렬 누적; `calibrated=false`, 모델 가정 의존), `zone_probs` = 구역별 셀 사후 합(셀 중심이 속한 구역).
- 실패: 모델 오지정 시 과신(사후가 좁고 틀림) [추정]; 격자 해상도가 점 추정 양자화를 만듦(`map`).

### 4.6 방식 모드: BLE 단독 / Wi-Fi 단독 / 결합

- **단독**: 각 방식의 `observers`, 보정 모델(`modality` 일치)로 위 흐름을 따로 실행. 출력 `modality_mode = ble|wifi`.
- **결합(fused)**: 같은 창의 BLE·Wi-Fi `LocInput`이 **같은 대상**이어야 한다. 1대 제한(G-08)이므로 "그 창에서 각 방식의 탐지 규칙 그룹이 통과시킨 유일한 대상"을 같은 안경으로 본다(연결 근거는 탐지 기획 계약, §6). 후보 3종(어느 것을 쓸지 §9):
  - **F1 특징 결합**: 두 방식 특징을 한 `FeatureSet`으로 합침(관측자는 서로 다른 앵커로 취급, 각자의 오프셋·경로손실·지문 사용). kNN은 벡터 연결, 베이즈는 우도 합, WCL은 가중치를 방식별 정규화 후 합침(`fuse.wcl_modality_weight`, 실측 후), trilat·minmax는 앵커 수 증가.
  - **F2 추정 결합**: 단독 추정 둘을 합침. 공분산이 있으면 역분산 가중 `Σ = (Σ_b⁻¹ + Σ_w⁻¹)⁻¹`, `p = Σ(Σ_b⁻¹ p_b + Σ_w⁻¹ p_w)`; 없으면 `fuse.est_weight_ble`(실측 후) 고정 가중 평균. 구역 확률은 정규화 곱(독립 가정) 또는 가중 평균(`fuse.zone_rule`).
  - **F3 베이즈 결합**: `bayes_grid`에서 두 방식 우도를 곱함(F1의 베이즈 특수형, 별도 id로 둠).
- 한 방식만 있을 때 `fuse.partial_policy`: `fallback`(있는 방식으로 계산, 플래그 `fused_partial`) / `fail`(`insufficient_sensors`).
- 결합 결과 `method_id`는 `fuse_feature:<base>`, `fuse_estimate:<base_ble>+<base_wifi>`, `fuse_bayes` 형태.
- BLE·Wi-Fi 보드 위치 차이(같은 스탠드 ≥10 cm)를 layout에서 따로 둘 수 있게 `observers`별 좌표 재정의 `nodes[].observer_offsets`(○)를 허용.

### 4.7 Calibrator

공통: 보정 데이터는 **보정 전용 세션의 시행**으로 수집한다(G-05). 각 시행 = (`trial_id`, `point_id`, 정답 x·y(·z), 시작·끝 시각, `source_kind`, `orientation`(○), `calibration_purpose`). 입력은 Store의 시행 기록 + 해당 시행 구간 창들의 `LocInput`(보정 신호원의 탐지 규칙 그룹 통과분). 기준 비컨은 연구실 소유, 테스트용 Company ID 0xFFFF(`hardware_plan.md` §3.1). 시행의 앞뒤 `trial_trim_s`(실측 후)는 버린다(설치 중 움직임). 창 수 < `min_windows_per_trial`(실측 후)인 시행은 제외하고 보고서에 남긴다. 평가 세션 ID와 겹치는 세션은 거부(LOC-FR-06).

#### 4.7.1 센서 오프셋 (`offset`)
- 절차 후보 `calibration.offset.procedure`:
  - `equidistant`: 비컨을 모든 센서와 같은 수평 거리인 점(정사각 배치면 중심)에 두고, 방향 `orientations`(설정 목록) 각각 `repeats`회 시행. 센서 o의 대표값 `M_o` = 시행별 창 중앙값들의 중앙값. `offset_o = M_o − mean_o(M_o)`. `se_db` = 시행 간 표준편차/√시행수.
  - `pathloss_residual`: 공통 경로손실(scope=common) 적합 후 센서별 평균 잔차를 offset으로.
- 주의: 등거리라도 안테나 방향·주변 반사로 차이가 생기면 그것도 오프셋에 흡수됨 [추정]. 오프셋 필요성 자체는 실측 후 판단(LOC-D-04).

#### 4.7.2 경로손실 A, n (`pathloss`)
- 절차: 비컨을 격자점(`calibration.points`, 기본 시연은 1 m 격자 25점 — `hardware_plan.md` §2.4)에 두고 각 `repeats`회 시행, 점 순서는 seed로 섞음(시간 드리프트와 위치 혼동 방지).
- 데이터: 센서 o, 시행 t에서 (d_ot, P_ot). d는 3D 또는 수평(LOC-D-06과 같은 선택을 모델에 기록).
- 적합: `u = −10 log10(d/d0)` 로 두면 `P = A + n·u` → 선형 최소제곱. `scope=per_sensor`는 센서별, `common`은 전체(오프셋 적용 후). `fit=ols` / `huber`(δ=`huber_delta_db`, 실측 후).
- 산출: A, n, `sigma_db`(잔차 표준편차, 자유도 m−2), `rmse_db`, `n_points`, 거리 범위.
- 검증: n이 `n_valid_range`(실측 후) 밖이거나 `n_points < min_points`(실측 후)면 모델에 `valid=false`; 사용하는 Localizer는 `calibration_mismatch`가 아니라 `no_calibration`으로 처리.
- 별도 **교차검증 보고**: 시행 단위 leave-one-point-out 잔차를 함께 기록(과적합 확인).

#### 4.7.3 지문 지도 (`fingerprint`)
- 절차: 격자점 × `repeats` 시행, 점 순서 seed로 섞음, 방향 목록 설정. **지도 세션과 평가 세션 분리**(같은 세션 재사용 금지).
- 점별 벡터: 센서별 창 대표값(`feature_stat`)의 평균 `mean_dbm`, 표준편차 `std_db`, 창 수, 관측 없는 창 비율 `missing_rate`.
- 방향별 지도 분리 여부 `calibration.fingerprint.per_orientation`(false면 합침).
- `source_kind` 기록. 비컨 지도로 안경을 추정할지, 안경으로 지도를 만들지는 §9.

#### 4.7.4 드리프트 감시 (`drift_baseline`)
- 보정 직후 고정 위치 비컨의 기준선을 만들고, 평가 세션 중에도 그 비컨을 관측한다(LANDMARC 류 참조 태그 개념, 세부 **미확인** [출처 노트]).
- 창마다 `drift_o = median_o(현재) − baseline_o`. 이동 중앙값(`drift.window_n`, 실측 후) |drift| > `drift.warn_db`(실측 후)면 그 시간 구간 추정에 `drift_warning`.
- 자동 보정(`drift.correct=true`: 오프셋에 drift를 더함)은 §9. 기본 동작은 경고만으로 둔다(값이 측정되지 않아 보정 효과 미확인).

#### 4.7.5 신호원 차이(비컨 vs 안경)
- 송신 출력·안테나 차이로 A가 다를 수 있음 [추정]. 후보: (a) 상대 RSSI 특징(`relative`)으로 회피, (b) 안경을 알려진 점 몇 곳에 두는 시행으로 `ΔA = mean(P_glasses − P_beacon_model)` 추정해 `pathloss` 사본(`source_kind=glasses`) 생성, (c) 안경 지문 지도. 선택은 §9(LOC-D-04).

### 4.8 Tracker

| `tracker.kind` | 상태 | 갱신 | 파라미터(모두 실측 후) | 비고 |
|---|---|---|---|---|
| `none` | — | raw 그대로 | — | 기본 비교 기준 |
| `ema` | p | `p ← α p_new + (1−α) p` | `alpha` | 불확실도 없음 |
| `kalman_cp` (정지 모델) | p, P(2×2) | 예측 `P += Q·Δt`; 갱신 `K = P(P+R)⁻¹`, R = 추정 cov2(없으면 `r_default_m²·I`) | `q_m2_per_s`, `r_default_m2` | |
| `kalman_cv` (등속) | p, v, P(4×4) | 표준 등속 모델 | `q_accel`, `r_default_m2` | 이동 시나리오(LOC-D-09) 때 |
| `grid_recursive` | 격자 사후 | 사전 = 이전 사후 ⊛ 가우시안 커널(σ = `motion_sigma_m_per_s`·Δt) | `motion_sigma_m_per_s` | `bayes_grid` 전용 |
| `particle` | 입자 N | 예측(랜덤워크) + 가중(raw cov2 또는 격자 우도) + 계통 재표본 | `n_particles`, `motion_sigma_m_per_s`, `seed`(필수) | 난수 → seed 없으면 시작 거부 [출처: Shen 2020 PF 사용] |

- 입력은 같은 `(modality_mode, method_id)`의 raw 추정 열. `status≠ok` 창은 예측만 하고(`kalman*`, `particle`, `grid_recursive`) 출력 `tracked`는 `predict_only` 플래그, `ema`는 직전 값 유지 + 플래그. 연속 결측이 `tracker.max_gap_s`(실측 후) 초과면 상태 초기화하고 tracked도 `no_detection`.
- **초기화 규칙**: 세션 시작, `trial_id` 변경(시행 간 독립 유지, G-05), `layout_hash`/`calibration_ids` 변경, 시간 역행.
- 평가는 `stage=raw`와 `stage=tracked`를 모두 계산(LOC-FR-07). Δt는 `t_end_ms` 차이(Clock 미사용, 재생·실시간 동일).

### 4.9 ZoneMapper

- 구역 정의(설정 `zones`): 순서 있는 목록 `[{zone_id, polygon:[[x,y],...]}]`. 프리셋 생성기(설정 `zones.preset`):
  - `quadrants`: area 경계 상자를 중앙선으로 4등분(ID `Q1..Q4`, 번호 규칙은 설정 `quadrant_ids`) — `hardware_plan.md` §4 가설.
  - `grid`: `cell_m` 간격 칸(ID `G_<ix>_<iy>`).
  - `custom`: 사용자 다각형.
  프리셋도 최종적으로 다각형 목록으로 펼쳐 해시(`zones_hash`)에 넣는다. 어떤 정의를 쓸지는 미결정(LOC-D-10).
- 좌표 → 구역: 짝수-홀수 규칙 point-in-polygon. **경계 위 점**은 `zones.boundary_rule`: `first_in_order`(목록 순서 우선) / `half_open`(구간 [min, max) 규칙, 축 정렬 구역에만). 어느 구역에도 없으면 `outside`.
- 구역 직접 방법(`proximity`, `knn`, `bayes_grid`)의 `zone_probs`가 있으면 `zones.source`: `from_coords`(좌표로 매핑) / `from_probs`(argmax, 동률은 목록 순서). 최대 확률 < `zones.min_prob`(실측 후)이면 `zone_id = "uncertain"`(설정 `zones.emit_uncertain`이 true일 때).
- 정답 위치도 같은 ZoneMapper로 매핑(평가에서 같은 규칙 사용).

### 4.10 오류·경계 처리 요약

| 상황 | 처리 |
|---|---|
| layout에 없는 observer | 제외 + 경고 카운터 |
| RSSI가 NaN·양수 등 물리적으로 이상 | FeatureExtractor가 제외(`excluded`), 범위 `rssi_valid_range_dbm`(설정) |
| 보정 모델 버전 섞임(예: BLE 오프셋 + Wi-Fi 경로손실) | modality별 검사, 불일치 → `calibration_mismatch` |
| 거리 역산 오버플로(P ≪ A) | 클램프 + `extrapolated_distance` |
| 창 순서 역전(재생 등) | Localizer 무관(무상태). Tracker는 초기화 |
| 합성 입력 | 모든 출력 `data_status=synthetic`, UI·보고서 배너 |

---

## 5. 설정 키 (JSON, `config.json`의 `localization` 절)

"실측 후" = 값 없음. 이 상태로 해당 기능을 켜면 시작 시 설정 오류로 거부한다(무언의 기본값 금지).

```json
{
  "localization": {
    "runs": [
      {"modality_mode": "ble", "method_id": "wcl"},
      {"modality_mode": "wifi", "method_id": "wcl"},
      {"modality_mode": "fused", "method_id": "fuse_estimate:wcl+wcl"}
    ],
    "feature": {
      "stat": "미결정(LOC-D-03): mean|median|max",
      "use_channels": false,
      "min_obs_per_sensor": "실측 후",
      "rssi_valid_range_dbm": "실측 후",
      "apply_offset": "미결정(LOC-D-04)"
    },
    "min_sensors": "실측 후 (방법 이론 최소 이상, hardware_plan §3.4 계획값 3은 실측 전 계획)",
    "clip_to_area": "미결정",
    "geometry": {"mode": "미결정(LOC-D-06): 2d|3d_fixed_height", "target_height_m": "실측 후"},
    "uncertainty": {"emit": ["radius", "cov2", "zone_probs"], "radius_level": "미결정"},
    "debug": {"record": false},
    "calibration_ids": {"ble": {"offset": null, "pathloss": null, "fingerprint": null}, "wifi": {"offset": null, "pathloss": null, "fingerprint": null}},
    "proximity": {"tie_eps_db": "실측 후", "tie_policy": "lowest_id", "sensor_zone_map": {}},
    "wcl": {"p_min_mode": "미결정: fixed|relative", "p_min_dbm": "실측 후", "p_min_margin_db": "실측 후", "exponent": "실측 후"},
    "pathloss": {"d0_m": 1.0, "d_clamp_min_m": "실측 후", "d_clamp_max_m": "실측 후"},
    "trilat": {"solver": "gauss_newton", "weighting": "inverse_var", "init": "wcl", "tol_m": "구현 파라미터", "max_iter": "구현 파라미터", "eps_m": "구현 파라미터", "max_cond": "실측 후", "max_residual_m": "실측 후"},
    "minmax": {"empty_policy": "미결정: fail|expand|midpoint_of_violation"},
    "knn": {"k": "실측 후", "feature_space": "미결정: absolute|relative", "missing_policy": "common_only", "min_common": "실측 후", "missing_fill_dbm": "실측 후", "metric": "euclidean", "normalize_by_dims": true, "weighting": "inverse_distance", "eps": "구현 파라미터", "std_floor_db": "실측 후"},
    "bayes": {"cell_m": "미결정", "margin_m": 0.0, "prior": "uniform", "likelihood_source": "미결정: pathloss|fingerprint", "interp": "idw", "idw_power": "실측 후", "sigma_floor_db": "실측 후", "missing_policy": "ignore", "sensitivity_dbm": "실측 후", "temperature": "실측 후", "point": "미결정: mean|map"},
    "fuse": {"partial_policy": "미결정: fallback|fail", "wcl_modality_weight": "실측 후", "est_weight_ble": "실측 후", "zone_rule": "미결정: product|weighted_mean"},
    "tracker": {"kind": "none", "alpha": "실측 후", "q_m2_per_s": "실측 후", "q_accel": "실측 후", "r_default_m2": "실측 후", "motion_sigma_m_per_s": "실측 후", "n_particles": "실측 후", "seed": null, "max_gap_s": "실측 후"},
    "zones": {"preset": "미결정(LOC-D-10): quadrants|grid|custom", "cell_m": "미결정", "quadrant_ids": ["Q1", "Q2", "Q3", "Q4"], "custom": [], "boundary_rule": "first_in_order", "source": "from_coords", "min_prob": "실측 후", "emit_uncertain": false}
  },
  "calibration": {
    "offset": {"procedure": "미결정: equidistant|pathloss_residual", "position": {"x": "배치 측정값", "y": "배치 측정값"}, "orientations": [], "repeats": "실측 후"},
    "pathloss": {"scope": "미결정: per_sensor|common", "fit": "ols", "huber_delta_db": "실측 후", "points": "격자 정의 참조", "repeats": "실측 후", "n_valid_range": "실측 후", "min_points": "실측 후"},
    "fingerprint": {"points": "격자 정의 참조", "repeats": "실측 후", "per_orientation": false, "orientations": []},
    "trial_trim_s": "실측 후",
    "min_windows_per_trial": "실측 후",
    "order_seed": null,
    "drift": {"enabled": false, "beacon_position": null, "window_n": "실측 후", "warn_db": "실측 후", "correct": false}
  }
}
```

- `runs`의 예시는 형식 설명용이며 첫 구현 방법 선택(LOC-D-01)이 아니다.
- 설정 해시는 정규화 JSON(키 정렬) 기준. `params_hash`는 해당 방법 절만 해시.

---

## 6. 다른 구성요소와의 계약

| 상대 | 방향 | 계약 |
|---|---|---|
| C11 Windowing | → 위치 | `LocInput` 제공(§3.1, 04 §6 `LocalizationInput` 과 같은 계약), 확정된 창만, 모든 observer 의 `sensor_states`(관측 0 센서 행 포함) 포함. 늦은 이벤트는 확정 창에 넣지 않음(수집 기획) |
| C12 Detection | → 위치 | 대상 규칙 그룹 통과분만 전달, `target_ref`는 토큰 기반 불투명 값. 결합 모드용으로 같은 안경의 BLE·Wi-Fi 를 잇는 **그룹 ID**(`group_id`)를 탐지가 **내부 전달**(저장·API·화면 미노출, X-03 결정 2026-10-19). 제3자 관측은 Recorder 뒤 단계에서 이미 분석 제외(G-16, X-04) |
| C10 Time align | 간접 | 창 시각은 정렬 후 서버 시각. 위치 엔진은 시각을 만들지 않음 |
| C17 Config | → 위치 | §5 키, layout, zones, calibration_ids. 시작 시 검증(“실측 후” 키가 켜진 기능에 필요하면 거부) |
| C15 Storage | 위치 → | `LocationEstimate`를 JSONL(파생 결과) + SQLite 표 `loc_estimates`(키: estimate_id; 색인: session_id, trial_id, window_id, method_id, modality_mode, stage)에 저장(G-04). `CalibrationModel`은 JSON 파일 + 표 `calibration_models`. 결과 manifest에 config_hash, layout_hash, zones_hash, calibration_ids, method_version |
| C14 Evaluation | 위치 → | 필드 `status`, x, y, `uncertainty`, `zone_id`, `zone_probs`, `stage`, `trial_id`, `data_status`를 사용. 정답은 `GroundTruthSource`(시행 격자점), 같은 ZoneMapper로 정답 구역 산출 |
| C16 API/UI | 위치 → | `/api/positions`가 §3.5 필드 중 `debug` 제외 공개. 대상 참조·원본 식별자 없음. 합성 배너 |
| C01 Simulator | → 위치 | 합성 `LocInput` 생성. 시뮬레이터 전파 모델(G-12)과 Localizer의 경로손실 보정은 **서로 독립**(시험에서 모델 일치/불일치를 의도적으로 구성) |
| Calibrator ↔ Store | 양방향 | 보정 세션 시행 기록과 창 특징을 읽고 모델을 씀. 보정 세션 ID 목록을 평가 시 대조 |
| 프로세스 구조(G-03) | — | Localizer·Tracker·ZoneMapper는 순수/명시 상태 객체라 메모리 큐, 별도 프로세스, MQTT 토픽(예: 입력 창 토픽 → 출력 위치 토픽, 토픽 이름은 수집 기획) 어느 쪽에도 그대로 들어감. Tracker 상태는 키 `(session_id, modality_mode, method_id)`별로 한 소비자만 가짐 |

---

## 7. 테스트 케이스 (하드웨어 없음)

공통 layout: C1(0,0), C2(4,0), C3(4,4), C4(0,4), 모두 z=1.2, area = 4×4 정사각형, 2D 모드. 숫자는 손계산용 가상값.

| ID | 대상 | 입력 | 기대 결과 |
|---|---|---|---|
| T01 | proximity | C1=−50, C2=C3=C4=−70 | x,y=(0,0), `ok` |
| T02 | proximity 동률 | C1=C2=−60, 나머지 −70, tie_eps=0.5, policy=`midpoint` | (2,0), 플래그 `tie_broken` |
| T03 | wcl 대칭 | 네 센서 모두 −60, p_min fixed −80, g=1 | (2,2) |
| T04 | wcl 손계산 | C1=−60, C2=−70, C3=C4=−80, p_min −80, g=1 | w=(20,10,0,0) → (40/30, 0) = (1.333…, 0) |
| T05 | wcl 퇴화 | 모두 ≤ −80, p_min −80 | `degenerate` |
| T06 | 거리 역산 | A=−40, n=2, d0=1, P=−60 | d̂=10 m (클램프 없음 설정 시) |
| T07 | trilat 중심 | 정답 (2,2): r̂_i = √8 전부 | (2,2) ± tol, cov 대칭 |
| T08 | trilat 비대칭 | 정답 (1,1): r̂ = (√2, √10, √18, √10) | (1,1) ± tol, 잔차≈0 |
| T09 | trilat 센서 부족 | 센서 2개 | `insufficient_sensors` |
| T10 | minmax 중심 | r̂ 모두 √8 | 상자 x,y∈[1.172, 2.828] → (2,2) |
| T11 | minmax 빈 교집합 | r̂ 모두 1 | `fail`→`degenerate`; `expand`→ s=2, (2,2), `box_expanded` |
| T12 | 3D 보정 | target_height 1.2 → Δz=0 | 2D와 동일. target_height 2.2, d̂=0.5 → r̂=0, `extrapolated_distance` |
| T13 | knn k=1 | 지도 P1(1,1):{−50,−60,−70,−60}, P2(3,3):{−70,−60,−50,−60}; 온라인 = P1 벡터 | (1,1) |
| T14 | knn k=2 균등 | 위 지도, 온라인 아무 값, uniform | (2,2) |
| T15 | knn relative | 온라인 = P1 벡터 + 10 dB 일괄 | absolute는 거리 변함, relative는 (1,1) 그대로 |
| T16 | knn 공통 차원 부족 | 온라인 센서 1개, min_common=2 | `degenerate` |
| T17 | bayes 대칭 | pathloss A,n 공통, 네 센서 같은 P, cell 0.5(셀 중심 0.25…3.75), uniform prior | mean=(2,2), quadrants zone_probs 각 0.25 |
| T18 | bayes 정규화 | 임의 입력 | Σpost=1, 모든 post≥0, 결정적 |
| T19 | no_detection | per_sensor 빈 목록 | `no_detection`, x,y null |
| T20 | no_calibration | trilat, pathloss 없음 | `no_calibration` |
| T21 | calibration_mismatch | 보정 layout_hash ≠ 현재 | `calibration_mismatch` |
| T22 | 보정 세션 겹침 | 평가 세션 ID가 보정 session_ids에 포함 | 생성 거부(Calibrator) 또는 `calibration_mismatch`(Localizer) |
| T23 | offset 적합 | 중심 비컨 M = (−60, −62, −58, −60) | offset = (0, −2, +2, 0); 보정 후 모두 −60 |
| T24 | pathloss 적합 | (d,P) = (1,−40),(2,−46.0206),(4,−52.0412) | A=−40, n=2, rmse≈0 |
| T25 | multiple_targets | 한 창 target_ref 2개 | `multiple_targets` |
| T26 | ZoneMapper | quadrants, 점 (1,1),(3,1),(2,2),(5,1); boundary first_in_order | 각각 해당 Q, (2,2)는 목록 첫 구역, (5,1)은 `outside` |
| T27 | Tracker ema | α=0.5, raw (0,0)→(2,2) | tracked (0,0)→(1,1); trial_id 변경 시 초기화 |
| T28 | Tracker gap | max_gap 초과 결측 | 상태 초기화, tracked `no_detection` |
| T29 | particle 결정성 | 같은 seed 두 번 | 바이트 동일; seed null → 시작 거부 |
| T30 | fused F2 | ble (1,1) cov=I, wifi (3,1) cov=I | (2,1), cov=0.5·I |
| T31 | fused partial | wifi 없음, policy=fallback | ble 결과 + `fused_partial`; fail → `insufficient_sensors` |
| T32 | 합성 표시 | data_status=synthetic | 모든 출력 synthetic |
| T33 | 개인정보 | 출력 스키마 검사 | 출력에 target_ref·MAC 형태 값·payload 필드 없음(스키마 외 필드 0) |
| T34 | 설정 거부 | knn 켜고 `k`가 "실측 후" | 시작 시 설정 오류 |
| T35 | 회귀(합성 장면) | 시뮬레이터 정지 격자 시나리오, 고정 seed | 이전 기록과 출력 동일(허용 오차는 G-17 실측 후), 성능 수치로 쓰지 않음 |

---

## 8. 완료 기준

1. 6개 `method_id` 플러그인과 결합 래퍼가 §3.4 계약을 지키고 T01~T31을 통과.
2. 모든 방법이 같은 입력·설정·seed에서 바이트 동일 출력(LOC-NFR-01, T29 포함).
3. 시뮬레이터·재생 입력만으로 창 → 위치 → Tracker → 구역 → 저장 → 평가 입력까지 끝까지 실행(LOC-FR-10, ARC-FR-02), 합성 표시 전파(T32).
4. Calibrator가 offset·pathloss·fingerprint·drift_baseline 모델을 시행 기록에서 생성하고 ID·입력 해시·세션 분리 검사(T22~T24).
5. 코드에 임계값·좌표·계수 없음: "실측 후" 키를 쓰는 기능은 값 없이 켜지지 않음(T34).
6. 출력에 원본 식별자·대상 참조 없음(T33).
7. 방식별(ble, wifi, fused) 결과가 따로 저장·조회됨(LOC-FR-09), raw와 tracked 모두 저장(LOC-FR-07).

---

## 9. 미결정

| 항목 | 선택지 | 장단점 / 비고 |
|---|---|---|
| 첫 구현 순서 (LOC-D-01) | wcl·proximity / trilat·minmax / knn / bayes_grid | 기획상 4종 모두 후보(G-11). [제안, 미채택] 보정 없는 wcl·proximity를 기준선으로 먼저 |
| 창 요약 통계 (LOC-D-03) | mean / median / max / 채널별 | 채널 정보 제공 여부 미확인. 실측 비교 필요 |
| 보정 범위 (LOC-D-04) | 없음(상대 RSSI) / 오프셋 / 센서별 A,n / 공통 A,n / 안경별(§4.7.5) | 넓을수록 수집 비용·과적합 위험 |
| 불확실도 주 형태 (LOC-D-05) | radius / cov2 / grid / zone_probs | 방법별 지원 상이. radius 수준(level) 미정 |
| 높이 처리 (LOC-D-06) | 2D / 고정 높이 3D / z 추정 | 3D는 target_height 측정 필요 |
| 구역 정의 (LOC-D-10) | quadrants / grid(칸 크기) / custom | 세분할수록 정확도 낮아짐 |
| 결합 방식 | F1 특징 / F2 추정 / F3 베이즈 | F2는 cov 필요, F1은 방식 간 척도 차이, F3는 bayes 전용. 결합 이득 근거 미확인 [출처 노트 §5] |
| 결합 시 대상 연결 | 탐지 규칙 그룹 ID로 묶기 / 시간 동시성만 | 1대 제한(G-08) 전제. 그룹 ID 내부 전달은 허용됨(X-03 결정 2026-10-19), 어느 근거를 쓸지는 미결정(04 §9 U-15와 함께) |
| `insufficient_sensors` 판정 기준 | 사용 가능 센서(live + 관측 있음, 현행 §4.1) / live 센서 수 | 04 탐지의 `min_live_sensors` 검사는 live 기준. 위치는 현행 규정 유지, 변경 여부 미결정 |
| 살아 있는데 못 들은 센서(`no_obs`) 활용 | 방법별: proximity·wcl 무시 / trilat·minmax 무시 또는 "감지 반경 밖" 제약 / knn `missing_policy` 와 연동 / bayes `censored` | 음성 근거로 쓸지 방법마다 결정 필요. `coverage`·`seq_gaps`·`n_drop_delta`·`reboot_in_window` 로 신뢰도 낮은 센서를 거를지도 미결정 |
| 결합 부분 관측 | fallback / fail | fallback은 가용률↑, 비교 공정성↓ |
| WCL P_min | fixed / relative, 지수 g | g≠1은 문헌 근거 없음 |
| min-max 빈 교집합 | fail / expand / midpoint | expand는 가용률↑, 오차 해석 복잡 |
| trilat 이상치 | 플래그만 / 잔차 초과 시 degenerate / 센서 1개 제거 후 재계산(RANSAC 류) | 재계산은 센서 4개일 때 3개 조합 4가지 |
| kNN | absolute / relative, 결측 처리, 거리, k | relative는 신호원 차이 완화 목적 [추정] |
| bayes | likelihood 원천(pathloss/fingerprint), 결측 censored 여부, 셀 크기, mean/map, 템퍼링 | 독립·가우시안 가정 위반 가능 |
| 영역 밖 좌표 | 투영(clip) / 그대로 + 플래그 | clip은 오차 축소처럼 보일 수 있음 |
| BLE·Wi-Fi 보드 좌표 | 같은 노드 좌표 / observer별 좌표 | 차이 ≥10 cm |
| 지문 지도 신호원 | 비컨 / 안경 / 둘 다 | 비컨 지도의 안경 적용 가능성 미확인 |
| 드리프트 | 경고만 / 자동 오프셋 보정 | 자동 보정 효과 미확인 |
| Tracker 종류 | none / ema / kalman_cp / kalman_cv / grid_recursive / particle | 정지만 볼지 이동 포함(LOC-D-09)에 종속 |
| 평가 단위 (LOC-D-07) | **결정(2026-10-18, G-05): 시행 단위.** 시행 대표 추정 규칙은 `06_evaluation_reporting.md` EV-D-01에서 정함 | — |
| 보정 재수집 조건 | 배치 변경 시 / 정기 / 드리프트 경고 시 | |
| `grid` 불확실도 저장 | 인라인 / 별도 파일 참조 | 저장 용량 |
| 수치 전부 | §5 "실측 후" 키, min_sensors | G-17 |

---

## 10. 참고

- 저장소: [`../planning/localization.md`](../planning/localization.md), [`../planning/architecture.md`](../planning/architecture.md), [`../planning/ingest_server_ui.md`](../planning/ingest_server_ui.md), [`../planning/simulation_replay.md`](../planning/simulation_replay.md), [`../planning/detection_privacy_quality.md`](../planning/detection_privacy_quality.md), [`../decisions.md`](../decisions.md), [`../../devices/hardware_plan.md`](../../devices/hardware_plan.md) §2.4·§3.1·§3.4·§4, [`../../knowledge/localization_methods.md`](../../knowledge/localization_methods.md), [`../../knowledge/metrics.md`](../../knowledge/metrics.md).
- 문헌(근거 노트 `knowledge/localization_methods.md`에서 확인된 것만 인용): Zafari et al. 2019(경로손실 모델, kNN·확률적 방법); Wang et al. 2010(WCL, 경계 편향); Langendoen & Reijers 2003(min-max, 삼변측량 이상치); Booranawong et al. 2020(min-max 영역 밖 오차); Faragher & Harle 2015(BLE 지문, 페이딩); Powar et al. 2017·Naghdi & O'Keefe 2020(채널별 RSSI 차이); Shen et al. 2020(칼만+입자 필터); Ni et al. 2004(LANDMARC, 서지만). 서지 상세는 근거 노트 참조.
- [추정] 표시 항목(거리 표준편차 1차 근사, 가우시안 반경 변환, relative 특징, 템퍼링, WCL 지수 변형)은 문헌 근거 없이 이 문서에서 제시한 설계 선택지다.
