# 03. 시뮬레이터·고장 주입·재생기 세부 기획

> 작성 2026-10-19. **세부 기획**(구현 전). 측정값 없음. 언어·코드 위치 독립(G-01, G-02)으로 쓴다. 타입은 의사 표기다.
> 상위 문서: [`../planning/simulation_replay.md`](../planning/simulation_replay.md)(SIM-*), [`../planning/architecture.md`](../planning/architecture.md)(C01·C02·C18), [`../planning/ingest_server_ui.md`](../planning/ingest_server_ui.md)(봉투 v1, `Clock`), [`../decisions.md`](../decisions.md).
> 근거 노트: [`../../knowledge/rf_simulation_models.md`](../../knowledge/rf_simulation_models.md)(이하 **[RF §n]**). 기존 구현 참고: `tools/aiglass/example_data.py`.
> 표기: **결정(G-xx)** = decisions.md의 결정을 따름 / **제안** = 채택 아님 / **실측 후** = 값을 지금 두지 않음 / **가정값** = 안경 0단계 측정 전 임시 값임을 데이터에 표시.

---

## 1. 범위·책임

### 포함
| 구성요소 | 책임 |
|---|---|
| **S1 시나리오 로더·검증기** | JSON 시나리오(결정 G-12) 읽기, 스키마·제약 검사, 정규화 후 해시(`scenario_hash`) 계산 |
| **S2 장면 생성기(시뮬레이터 코어)** | 시행 단위(결정 G-05) 가상 시간축 위에서 대상·방해 기기의 송신 이벤트 생성 → 센서 수신 판정 → 전파 모델 → RSSI 양자화 → 센서 로컬 시계로 봉투 v1 메시지 생성 |
| **S3 전파 모델 플러그인** | 공통 인터페이스 + 후보 4종(A 로그거리+잡음, B 공간상관 그림자, C ITU-R P.1238, D 실측 재표본화). 모두 교체 가능(결정 G-12) |
| **S4 송신(방출) 모델** | BLE 광고 타이밍·채널·주소 회전, Wi-Fi 프레임 발생 과정·채널 |
| **S5 센서 수신 모델** | BLE 스캔 창·채널 순환, Wi-Fi 고정 채널, 감도 하한, 바이어스, 양자화, 배치 업로드, 하트비트 |
| **S6 고장 주입층** | 센서 단계(시계·RSSI·탈락·재부팅)와 전송 단계(손실·지연·순서·중복) 변형, 주입 기록. sim과 replay 모두를 감쌈 |
| **S7 난수 공급자** | 이름 붙은 하위 스트림, 결정성 보장 |
| **S8 정답·부가 출력** | 정답 파일(대상 위치·상태·토큰 대응), 시행 표, 방출 기록(선택), 주입 기록, manifest |
| **S9 재생기(replay)** | 기록 JSONL 재생(실시간·배속·최대 속도·단계), 모의 시계 구동, 해시 확인, 상태 승계 |
| **S10 검증 리포트** | 합성 대 실측(또는 공개 데이터) 통계 비교. 합격 기준은 실측 후 |

### 제외
- 기종 분류(결정 G-14), 탐지 규칙 판정(탐지 문서), 위치 추정(위치 문서), 시간 정렬·창·워터마크(수집 문서). 본 구성요소는 이것들의 **입력과 정답**만 만든다.
- 실장비 어댑터(serial/mqtt/http/폰 릴레이), 저장소 스키마(SQLite) 상세, 대시보드.
- 원본 MAC·페이로드·SSID·기기 이름 **생성 자체를 하지 않는다**(SIM-NFR-05). 사람 위치·궤적 모델 없음(사람은 정적 장애물 손실 항으로만 표현 가능).
- 레이 트레이싱(planning §4 E), COST 231 다중벽 독립 모델(planning §4 D): 이 문서는 다중벽을 공통 "장애물 손실 항"(§4.3.1)으로만 수용한다. 별도 플러그인 추가는 인터페이스상 가능하나 상세는 범위 밖.

---

## 2. 관련 요구사항 ID

| 출처 | ID | 본 문서 대응 절 |
|---|---|---|
| simulation_replay | SIM-FR-01 시나리오+seed → 관측·정답 | §3.1, §4.1, §3.6 |
| | SIM-FR-02 실장비와 같은 스키마 | §3.5(봉투 v1) |
| | SIM-FR-03 전파 모델 교체 | §3.3, §4.3 |
| | SIM-FR-04 BLE 광고 타이밍·스캔 창 | §4.4 |
| | SIM-FR-05 Wi-Fi 채널 일치 시만 기록 | §4.5 |
| | SIM-FR-06 궤적·상태 구간·상태별 프로파일 | §3.1.4, §4.2 |
| | SIM-FR-07 방해 기기 | §3.1.5 |
| | SIM-FR-08 고장 주입 독립 seed·기록 | §4.7, §3.6.4 |
| | SIM-FR-09 재생 속도·SHA-256 | §4.9 |
| | SIM-FR-10 실시간/일괄 모드 | §4.8 |
| | SIM-FR-11 manifest | §3.6.5 |
| | SIM-FR-12 검증 리포트 | §4.10 |
| | SIM-NFR-01 결정성 / -03 값 외부화 / -04 생성 속도 / -05 MAC 금지 / -06 합성 표시 | §4.6, §5, §4.11 |
| | SIM-NFR-02 표준 라이브러리만 | G-01 결정(언어·패키지 제약 없음)과 충돌 → **재검토 대상**으로 §9에 표시. 이 문서는 외부 의존 없이 구현 가능한 명세만 쓴다 |
| architecture | ARC-FR-01·02·04·06·07·11·13, ARC-NFR-01·02·04·05 | §3.5, §4.8, §4.9, §6 |
| ingest_server_ui | ING-FR-01·02·05·08·11, ING-NFR-01·07 | §3.5, §4.8, §4.9 |
| localization | LOC-FR-10(합성 장면으로 끝까지 실행), LOC-NFR-01 | §3.6.1, §6 |
| detection_privacy_quality | DET-FR-07, PRV-FR-01·02·07, QA-FR-02·03·06·07 | §4.4.4, §4.11, §7 |

---

## 3. 인터페이스·데이터 정의

공통 단위: 거리 m, 시간 ms(정수) 또는 s(실수, 필드명에 `_s`), 전력 dBm/dB, 주파수 MHz(정수) — ITU 식 내부에서만 GHz로 환산. 좌표계: 원점 C1, x·y 수평, z 높이(`hardware_plan.md` §3.1).
필수 열: ✓ 필수 / ○ 선택 / △ 조건부.

### 3.1 시나리오 JSON 스키마 (`scenario_schema_version` = 1)

최상위:

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `scenario_schema_version` | int | ✓ | 모르는 주 버전은 거부 |
| `scenario_id` | string | ✓ | `SCN-` 접두 권장(제안) |
| `data_status` | enum | ✓ | 합성 표시 값. 문자열 값은 미결정(§9 U-03). 없거나 실측 값이면 **로드 거부**(SIM-NFR-06) |
| `description` | string | ○ | 개인정보 기재 금지 |
| `seed` | uint64 | ✓ | 주 seed(§4.6) |
| `fault_seed` | uint64 | ○ | 고장 주입 전용 seed. 없으면 `seed`에서 파생(SIM-FR-08 "독립 seed") |
| `time` | object | ✓ | §3.1.1 |
| `space` | object | ✓ | §3.1.2 |
| `sensors` | array | ✓ | §3.1.3 |
| `emission_profiles` | map<id, Profile> | ✓ | §3.1.6 |
| `trials` | array | ✓ | §3.1.4 |
| `distractors` | array | ○ | §3.1.5 (시행 공통 기본값; 시행별 덮어쓰기 가능) |
| `propagation` | object | ✓ | §3.1.7 |
| `transport` | object | ✓ | §3.1.8 업로드 배치·하트비트 |
| `faults` | array | ○ | §3.1.9 |
| `outputs` | object | ✓ | §3.1.10 |

#### 3.1.1 `time`
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `virtual_epoch_utc_ms` | int64 | ✓ | 가상 서버 시각 원점. `t_server_ms` = 이 값 + 가상 경과. 실제 날짜와 겹치지 않는 값 권장(제안) |
| `inter_trial_gap_ms` | int | ✓ | 시행 사이 간격(센서 시계는 계속 흐름) |
| `sim_step` | — | — | 없음. 이벤트 구동(§4.1), 고정 시간 간격 없음 |

#### 3.1.2 `space`
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `bounds` | {x_min,y_min,x_max,y_max} | ✓ | 구역 경계(m) |
| `grid_points` | array<{id, x, y}> | ○ | 정답 격자. 시행이 `grid_point_id`로 참조. 결정 X-08(2026-10-19): 정답점은 구역 경계 위에 오지 않게 배치(예: 오프셋 격자) — `hardware_plan.md`의 1 m 격자 25점안은 이 결정과 충돌 → 격자 재설계 필요. 구체 격자·구역 수치는 미결정 |
| `zone_boundary_tol_m` | float(m) | ○ | 정답점–구역 경계 최소 거리. 이 값 이내면 로드 거부 `truth_on_zone_boundary`(§4.11, X-08). 값은 실측 후/설정값 |
| `obstacles` | array<{id, polygon:[[x,y]...], z_min, z_max, loss_db_per_crossing}> | ○ | 직선 경로가 다각형 경계를 넘을 때마다 손실 가산(§4.3.1). `loss_db_per_crossing` 실측 후 |
| `zones_ref` | string | ○ | 구역 정의 설정 참조(구역 정의 자체는 미결정 G-09). 정답 파일에 구역을 계산해 넣을지 여부는 §3.6.1 |

#### 3.1.3 `sensors[]`
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `observer_id` | string | ✓ | 예 `OBS-C1-BLE`. 실장비 설정과 같은 ID |
| `position` | {x,y,z} | ✓ | m |
| `modality` | `ble`\|`wifi` | ✓ | |
| `rx_gain_db` | float | ✓ | 안테나·경로 이득. 실측 후(기본 0은 "보정 없음"의 의미) |
| `rssi_bias_db` | float | ✓ | 노드 고유 편차. 실측 후 |
| `sensitivity_dbm` | int | ✓ | 감도 하한. **실측 후** [RF §4] |
| `rssi_clip` | {min:int, max:int} | ✓ | 보고 범위. 형식상 int8 [RF §4]; 실제 포화값은 실측 후 |
| `report_channel` | bool | ✓ | BLE 스캔 결과에 채널이 붙는지 미확인[RF §4] → 설정. false면 `channel` 비움 |
| `ble_scan` | {interval_ms, window_ms, channel_sequence:[37,38,39], duty_reduction} | △ ble | 스캐너 모델(§4.4.2). 값 실측 후 |
| `wifi_rx` | {band, channel} | △ wifi | 고정 채널(`hardware_plan.md` §3.2) |
| `clock` | {initial_offset_ms, drift_ppm, boot_at_ms} | ✓ | 센서 로컬 시계 기본 특성(§4.2.3). 고장 주입과 별개로 "정상 상태"의 오차 |
| `queue_capacity` | int | ○ | 노드 큐 크기(넘치면 `n_drop` 증가). 실측 후 |

#### 3.1.4 `trials[]` (시행 단위, 결정 G-05)
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `trial_id` | string | ✓ | 시나리오 내 고유. `trials.csv` 와 같은 형식 |
| `condition_id` | string | ✓ | |
| `repetition` | int | ✓ | 1부터 |
| `duration_ms` | int | ✓ | |
| `sample_type` | `positive`\|`negative`\|`control` | ✓ | 기존 스키마와 동일 |
| `target` | object | △ positive | 아래 표. negative/control이면 없음 |
| `distractors` | array | ○ | 시행별 방해 기기(없으면 최상위 기본값) |
| `obstruction_ids` | array<string> | ○ | 이 시행에서 켜는 장애물 |
| `fault_ids` | array<string> | ○ | 이 시행에만 적용할 고장(없으면 전역 고장만) |

`target`:
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `device_id` | string | ✓ | `SIM-` 접두 필수(검증) |
| `role` | `glasses` | ✓ | 대상은 항상 안경 |
| `trajectory` | object | ✓ | `{kind:"static", grid_point_id | position{x,y,z}}`. `kind:"waypoints"`(경유점+속도)는 **예약 필드**, 구현 여부 미결정(§9 U-04) |
| `state_timeline` | array<{t_start_ms, state}> | ✓ | 시행 기준 상대 ms. `state` ∈ 프로파일에 정의된 상태(예: `off`,`standby`,`capture`,`transmit`). 첫 항목 t=0 필수, 시간 오름차순 |
| `event_time_ms` | int | △ | 대상 작동/진입 시각 → `trials.csv.event_time_s`. 없으면 첫 비-`off` 상태 시작 |
| `profile_id` | string | ✓ | `emission_profiles` 키 |
| `eirp_offset_db` | float | ○ | 개체 차이(기본 0) |
| `orientation_loss_db` | float | ○ | 방향 손실 단순 항. 실측 후 |

**제약**: 한 시행에서 `role=glasses` 인 송신기는 1대만(결정 G-08). 방해 기기에 `role=glasses`를 줄 수 없다(위반 시 로드 거부).

#### 3.1.5 방해 기기 `distractors[]`
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `device_id` | string | ✓ | `SIM-` 접두 |
| `role` | `third_party`\|`reference_beacon` | ✓ | `reference_beacon` = 기준 비컨(Company ID 0xFFFF 테스트 값) |
| `count` | int | ○ | 같은 정의 복제 수(기본 1). 복제마다 `device_id` 뒤 `-k` |
| `trajectory` | 위와 동일 | ✓ | 위치 무작위면 `{kind:"static", random_in: bounds|polygon}` → 하위 스트림 `distractor/<id>/placement` 사용 |
| `state_timeline`, `profile_id` | 위와 동일 | ✓ | |
| `rule_match_intent` | `match`\|`no_match`\|`partial` | ✓ | 시험 의도 표시(정답에만 기록; 탐지기에 전달 안 함). 실제 일치 여부는 탐지 규칙이 정한다 |

#### 3.1.6 `emission_profiles` (송신 프로파일)
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `assumed` | bool | ✓ | 안경 0단계 측정 전 = true. true면 출력·리포트에 "가정값 프로파일" 표시 |
| `source_note` | string | ✓ | 근거(문헌 노트 절, 실측 실험 ID, "가정") |
| `ble` | map<state, BleState> | ○ | |
| `wifi` | map<state, WifiState> | ○ | |
| `address` | {rotation_period_s, rotation_jitter_s, per_modality_independent} | ✓ | 주소 회전(§4.4.4). 범위 근거 [RF §2] |
| `features` | {ble_*, wifi_*} | ○ | 관측 레코드에 붙는 비식별 특징값(기존 `observations.csv` 컬럼만). Company ID는 테스트 예약값만 |

`BleState`: `{adv_interval_ms, adv_delay_model:{kind:"uniform"|"histogram"|"fixed", min_ms, max_ms, histogram?}, channels:[37,38,39], intra_event_gap_ms, eirp_dbm, pdu_type}`
- `adv_interval_ms`는 0.625 ms 배수, 20 ms~10.24 s 범위 검사 [RF §2]. `adv_delay` 기본 범위 0~10 ms [RF §2], 분포는 구현 의존(관찰 보고: 비균일) → `kind` 선택, 히스토그램은 실측 후.
- 상태 `off`는 `ble` 항목을 두지 않거나 `adv_interval_ms: null`.

`WifiState`: `{band, frames:[{subtype, process:{kind:"periodic"|"poisson"|"burst", period_ms?, jitter_ms?, rate_hz?, burst:{n, intra_gap_ms, channels:[...]}}, channel_policy:{kind:"fixed"|"list_cycle", channels}}], eirp_dbm}` — 값 모두 가정값(0단계 전) [RF §3].

#### 3.1.7 `propagation`
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `model_id` | `log_distance`\|`correlated_shadowing`\|`itu_p1238`\|`empirical_resample` | ✓ | §4.3 |
| `params` | object | ✓ | 모델별 스키마(§4.3) |
| `per_modality` | map<ble\|wifi, {model_id, params}> | ○ | 방식별 다른 모델 허용 |
| `frequency_mhz_by_channel` | map | ✓ | 채널→중심 주파수. BLE 37/38/39, Wi-Fi 채널 표(규격값; 설정에 둠) |

#### 3.1.8 `transport`
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `batch_period_ms` | {min, max} | ✓ | 노드 배치 업로드 주기(펌웨어 계획 0.3~0.5 s, `hardware_plan.md`). 확정은 실측 후 |
| `batch_mode` | `per_record`\|`items_array` | ✓ | 봉투 하나에 obs 1건 / `items[]` 여러 건(ING D3 미결정 → 둘 다 생성 가능) |
| `base_delay_ms` | DelayModel | ✓ | 정상 상태 전송 지연. 실측 후 |
| `hb_period_ms` | int | ✓ | 현재 펌웨어 5 s(`firmware/README.md`) |
| `envelope` | {include_boot_id, include_seq, v} | ✓ | 펌웨어 봉투 변경 미결정(G-16) → 켜고 끔 |
| `transport_label` | string | ✓ | 서버가 붙이는 `transport`. 기본 `sim` |

`DelayModel` = `{kind:"fixed"|"uniform"|"lognormal"|"empirical", params}` (분포 형태도 실측 후).

#### 3.1.9 `faults[]` — §3.4
#### 3.1.10 `outputs`
`{mode:"batch"|"realtime", dir_ref, write_emission_log:bool, write_csv_export:bool, csv_columns:"observations_v1"}` — 저장 위치는 G-02(미정)라 경로가 아니라 참조 키.

### 3.2 내부 도메인 타입 (의사 표기)

```
Vec3        { x: f64 m, y: f64 m, z: f64 m }
Emission    { emission_id: u64, device_id, modality, t_sim_ms: f64, channel: int,
              freq_mhz: int, eirp_dbm: f64, addr_epoch: int, frame_subtype?: str }
LinkQuery   { tx_pos: Vec3, rx_pos: Vec3, freq_mhz, t_sim_ms, link_key: (device_id, observer_id),
              obstacles_crossed: [obstacle_id], trial_id }
LinkSample  { loss_db: f64, components: { mean_db, static_shadow_db, temporal_db, obstacle_db },
              flags: [ "extrapolated_distance" | "no_empirical_support" | ... ] }
Reception   { emission_id, observer_id, rssi_float_dbm, rssi_dbm: int | null, received: bool,
              drop_reason?: "channel_mismatch"|"scan_window"|"below_sensitivity"|"sensor_down"|"queue_full" }
SensorState { observer_id, boot_id: str, seq: u64, up: bool, clock: ClockModel, queue_used: int,
              counters: { n_rx, n_out, n_drop, n_filtered } }
ClockModel  { boot_at_sim_ms, offset_ms, drift_ppm, jumps: [(t_sim_ms, delta_ms)], wrap_modulus_ms? }
```

### 3.3 전파 모델 플러그인 인터페이스

```
PropagationModel
  describe() -> { model_id, model_version, params_schema, needs: {obstacles, grid, empirical_pool},
                  stateful: bool, valid_range: {d_min_m?, d_max_m?, freq_mhz?} }
  init(params, layout: {sensors, space}, rng: RngProvider, data?: EmpiricalPool) -> Error | ok
  sample(q: LinkQuery) -> LinkSample      # 결정적: 같은 (init, 호출 순서 무관) → 같은 값 (§4.6.3)
  params_hash() -> hex                    # 정규화 JSON의 SHA-256
```
- 수신 전력: `P_rx = eirp_dbm + eirp_offset_db − loss_db + rx_gain_db − orientation_loss_db` (bias·양자화는 S5 담당, §4.4.3).
- 모델은 **수신 판정·양자화·시계를 모른다.** 거리·주파수·위치·시각만 받는다.
- **호출 순서 독립성**: `sample`은 `(link_key, 위치 칸, 시간 칸, emission_id)`에서 파생한 하위 스트림으로 난수를 얻어, 방해 기기 추가 등으로 호출 순서가 바뀌어도 기존 링크 값이 바뀌지 않게 한다(§4.6).

### 3.4 고장 정의 `faults[]`

공통: `{fault_id, type, stage:"sensor"|"transport", targets:{observer_ids|"*", modality?}, window:{trial_ids? | t_sim_ms:[start,end)}, params}`

| type | stage | params | 효과 |
|---|---|---|---|
| `loss_bernoulli` | transport | `p` | 메시지 단위 독립 손실 |
| `loss_burst` | transport | `{p_good_to_bad, p_bad_to_good, loss_in_good, loss_in_bad}` | 2상태 마르코프(길버트-엘리엇형) 묶음 손실 |
| `delay` | transport | `DelayModel` | `t_server_ms` 추가 지연. 메시지 간 순서 뒤바뀜이 자연 발생 |
| `reorder` | transport | `{p, max_displacement}` | 명시적 순서 교환 |
| `duplicate` | transport | `{p, delay_ms}` | 같은 (boot_id, seq) 재전송 |
| `batch_hold` | transport | `{hold_ms}` | 묶음 도착(배치 여러 개가 한꺼번에) |
| `clock_offset` | sensor | `{offset_ms}` | `t_device_ms` 고정 오프셋 |
| `clock_drift` | sensor | `{ppm}` | 선형 드리프트 |
| `clock_jump` | sensor | `{at_ms, delta_ms}` | 시각 점프(NTP 재동기 흉내) |
| `timestamp_wrap` | sensor | `{modulus_ms}` | 시각 필드 되돌아감(예: 2^32 µs ≈ 71.6분 [RF §4]) |
| `sensor_down` | sensor | `{reboot_on_return: bool}` | 구간 정지(obs·hb 없음). 복귀 시 재부팅이면 `boot_id` 새로, `seq`·시계 리셋 |
| `hb_missing` | sensor | `{p}` | 하트비트만 누락 |
| `reconnect_dup` | transport | `{replay_last_n_batches}` | 재접속 후 마지막 배치 재전송 |
| `queue_overflow` | sensor | `{capacity}` | 큐 초과분 버림, `n_drop` 증가 |
| `rssi_bias` | sensor | `{bias_db}` | 보정 안 된 노드 |
| `rssi_saturation` | sensor | `{min, max}` | 포화·하한 잘림 |
| `rssi_missing` | sensor | `{p, sentinel:127}` | 값 누락(BLE 127 = 없음 [RF §4]) |

### 3.5 출력 메시지 (관측 스트림) — 봉투 v1과 같은 형식

시뮬레이터는 **실장비와 같은 봉투 v1 메시지**(`ingest_server_ui.md` §3)를 `RawMessage`로 낸다 → 디코더·개인정보 차단을 실장비와 같은 경로로 통과(ING-FR-01, ARC-FR-01).

| 필드 | 생성 규칙 |
|---|---|
| `v`, `type`(`hello`/`obs`/`hb`/`status`) | 설정 |
| `observer_id` | 센서 설정 |
| `boot_id` | △(`envelope.include_boot_id`) 하위 스트림 `sensor/<id>/boot` 로 16 hex 생성. 재부팅마다 새 값 |
| `seq` | △ 부팅 내 단조 증가 |
| `t_device_ms` | 센서 로컬 시계(§4.2.3). 이름은 결정 X-01. 현행 펌웨어 L0 키는 `t_dev_ms`(새 이름으로 변경 예정, 펌웨어 수정 필요, 미구현)이며 전환기 동안 디코더가 `t_device_ms` 로 매핑 → L0 흉내 출력 시에는 키 `t_dev_ms` 로 낸다 |
| `modality, device_token, rssi_dbm, channel, ble_*, wifi_*` | §4.4, §4.5. `observations.csv` 컬럼명만 |
| `n_rx, n_out, n_drop, n_filtered, q_free` | hb에서 센서 카운터 |
| `t_server_ms`, `transport` | 원래 "서버가 붙임". sim에서는 S6 이후 계산된 도착 시각을 **모의 시계 진행 기준**으로 넘기고, 실제 부착은 수집 계층이 `Clock.now()`로 한다(§6 계약 C-2) |

부가로 메시지에 시뮬레이션 내부 ID(`emission_id`)를 넣지 않는다. 정답과의 연결은 정답 파일의 `(observer_id, boot_id, seq)` 색인으로만 한다(탐지기 누설 방지).

### 3.6 부가 출력 (관측과 별도 파일)

#### 3.6.1 정답 `truth.jsonl` (`GroundTruthSource` 입력, ARC-FR-11)
| 레코드 `kind` | 필드 |
|---|---|
| `header` | `scenario_id, scenario_hash, seed, data_status, schema_version, profile_assumed:[profile_id]` |
| `trial` | `trial_id, condition_id, repetition, sample_type, t_start_server_ms, t_end_server_ms, event_time_s, started_at_virtual_utc` |
| `target_pose` | `trial_id, device_id, role, t_from_ms, t_to_ms, x, y, z, grid_point_id?` (정지면 1건) |
| `device_state` | `trial_id, device_id, t_from_ms, t_to_ms, state` |
| `token_epoch` | `trial_id, device_id, modality, device_token, t_from_ms, t_to_ms` — 합성 토큰↔가상 기기 대응(합성이라 허용, 탐지기에는 미전달) |
| `distractor` | `trial_id, device_id, role, rule_match_intent, x, y, z` |
| `zone` | ○ `trial_id, device_id, zone_id` — 구역 정의 확정(G-09) 후, 위치 문서의 `ZoneMapper`와 **같은 구현**으로 계산할 때만 |
| `link_flag` | ○ 거리 외삽 등 모델 경고 집계 |

#### 3.6.2 시행 표 `trials.csv` 호환 출력
기존 `TRIAL_COLUMNS` 그대로. `started_at` = 가상 UTC, `notes` = 합성 경고 문구.

#### 3.6.3 방출 기록 `emissions.jsonl` (선택, 검증·디버그용)
`emission_id, device_id, t_sim_ms, channel, addr_epoch` + 센서별 `Reception`(received, drop_reason, rssi_float_dbm). 탐지·위치 경로에는 넣지 않는다.

#### 3.6.4 주입 기록 `faults.jsonl` (SIM-FR-08)
`{fault_id, type, stage, observer_id, boot_id?, seq?, t_sim_ms, action:"dropped"|"delayed"|"duplicated"|"reordered"|"modified", before?:{field:value}, after?:{field:value}}` — `before/after`에는 시각·RSSI 등 비식별 필드만. 손실된 메시지도 `(observer_id, boot_id, seq)`로 남겨 유실 계수 시험에 쓴다.

#### 3.6.5 manifest (SIM-FR-11, QA-FR-07)
기존 `build_manifest` 형식 + `scenario_hash, seed, fault_seed, rng_scheme_id, propagation:{model_id, model_version, params_hash}, profiles_hash, empirical_pool_hash?, runtime:{language, runtime_version, platform}, generator_version, output_hashes:{file: sha256}`.

### 3.7 재생기 인터페이스

```
ReplaySource : ObservationSource
  open(record_ref, manifest_ref) -> Error("hash_mismatch"|"unknown_version"|...) | ok
  configure({ speed: "realtime" | {factor: f64} | "max" | "step", start_at?: trial_id | t_server_ms,
              end_at?, loop: false, faults?: [FaultDef], fault_seed? })
  start() / pause() / resume() / seek(trial_id | t_server_ms) / step(n) / stop()
  status() -> { position_rx_ms, n_emitted, speed, state: idle|running|paused|done|error }
MockClock : Clock
  now() -> t_ms ; sleep_until(t_ms) ; advance_to(t_ms)   # replay/sim 이 구동
```

---

## 4. 동작 상세

### 4.1 정상 흐름(일괄·실시간 공통)

1. **로드**: 시나리오 JSON → 스키마 검사 → 제약 검사(§4.11) → 정규화(키 정렬·수치 표준 표기) → `scenario_hash`=SHA-256.
2. **준비**: `RngProvider(seed, fault_seed)` 생성, 전파 모델 `init`, 센서 상태 초기화(`hello` 메시지 예약), 시행을 가상 시간축에 배치: `trial_k.start = trial_{k−1}.end + inter_trial_gap_ms`.
3. **방출 일정**: 시행마다 송신기(대상+방해 기기)의 상태 구간별 방출 과정(§4.4, §4.5)으로 `Emission`을 **지연 생성**(다음 1건만 큐에 둠).
4. **이벤트 큐**: 우선순위 큐, 키 = `(t_sim_ms, kind_order, device_id|observer_id, local_counter)` — 동시각 정렬을 완전히 결정(§4.6.4). 종류: emission, scan_channel_switch, batch_flush, heartbeat, fault_on/off, trial_boundary.
5. **수신 판정**(센서마다): 센서 `up`? → 채널/스캔 창 일치? → `PropagationModel.sample` → `P_rx` → §4.4.3 후처리 → 감도 하한 → 노드 큐 적재.
6. **배치 업로드**: `batch_flush`에서 큐를 봉투 메시지로 만들고 `t_device_ms`(센서 시계), `seq` 부여.
7. **고장 주입**(전송 단계) → 도착 시각 `t_arrive_sim_ms` = flush 시각 + base_delay + 고장 지연.
8. **배출**: 도착 시각 순으로 `RawMessage` 배출. 일괄 모드는 파일에, 실시간 모드는 `MockClock`/실시계에 맞춰 Source 스트림으로(§4.8).
9. **정답·기록**: 시행 경계·상태 변화·토큰 회전 시 `truth.jsonl` 기록. 종료 시 manifest.

### 4.2 시간 모델

#### 4.2.1 세 가지 시각
| 시각 | 정의 | 사용처 |
|---|---|---|
| `t_sim_ms` (f64) | 시나리오 시작부터 가상 물리 시각 | 방출·수신·전파 |
| `t_device_ms` (int) | 센서 로컬 시계 = 부팅 기준(펌웨어와 같음) | 봉투 |
| `t_server_ms` (int) | `virtual_epoch_utc_ms` + 도착 `t_sim_ms`(반올림 규칙: 내림) | 모의 시계·수집 계층 |
결정 G-06(기기 시각+노드별 오프셋 추정)을 시험할 수 있게 `t_device_ms`와 `t_server_ms`를 **서로 다른 시계**로 만든다.

#### 4.2.2 시행 상대 시각
`t_rel_s = (t_sim_ms − trial.start_sim_ms)/1000` 는 정답·CSV 내보내기에만 쓴다. 관측 메시지에는 넣지 않는다(실장비도 없음, 정렬기가 부여).

#### 4.2.3 센서 시계
`t_device_ms = floor( (t_sim_ms − boot_at_sim_ms) × (1 + drift_ppm·10⁻⁶) + offset_ms + Σ jumps_applied )`, `timestamp_wrap` 이 있으면 `mod modulus_ms`. 재부팅 시 `boot_at_sim_ms` = 복귀 시각, offset 재추첨(하위 스트림 `sensor/<id>/boot/<n>`; 분포는 설정 `clock.reboot_offset_model`, 실측 후).

#### 4.2.4 상태 구간
`state_timeline`은 오른쪽 열린 구간. 상태 전환 시각에 진행 중이던 방출 과정은 끊고, 새 상태 과정의 첫 이벤트는 "전환 시각 + 첫 간격 표본"(위상 무작위; 하위 스트림 `device/<id>/state/<k>`).

### 4.3 전파 모델 4종

공통: `d = ‖tx_pos − rx_pos‖₃ᴰ`, `d_eff = max(d, d_min_m)`(`d_min_m` 설정; 기존 코드는 0.1 m 사용). 장애물 항은 §4.3.1. 모든 무작위 항은 §4.6 하위 스트림.

#### 4.3.1 공통 장애물 항
`obstacle_db = Σ_{활성 장애물 o} crossings(o, 선분 tx→rx) × loss_db_per_crossing(o)` (2D 투영 교차, z 범위 밖이면 제외). COST 231 다중벽의 벽 손실 합 형태와 같은 구조이며 계수는 회귀값이라 실측 맞춤 필요 [RF §1.3].

#### 4.3.2 A. `log_distance` (로그 거리 + 독립 가우스)
`loss = PL0_db + 10·n·log10(d_eff/d0_m) + obstacle_db + X`, `X ~ N(0, sigma_db)` 방출×센서마다 독립.
params: `PL0_db, n, d0_m, d_min_m, sigma_db` — 모두 실측 후(문헌 범위 γ 1.5~3.0, σ 3~14 dB는 **범위 참고만** [RF §1.1]).
기존 `example_data.py` 와의 대응: `rssi_at_1m_dbm` = `eirp − PL0_db`(d0=1), `noise_db` = `sigma_db`. 이관용 변환 표를 구현 문서에 둔다.
한계: 공간 상관 없음 → 위치 오차 낙관 가능(추정) [RF §1.1].

#### 4.3.3 B. `correlated_shadowing` (A + 공간 상관 그림자 + 시간 페이딩 분리)
`loss = PL0 + 10n·log10(d_eff/d0) + obstacle_db + S_obs(p_tx) + F_link(t)`
- **정적 그림자 S**: 센서별 2D 가우스 확률장. 구역 경계를 `field_grid_m` 간격 격자로 나누고 격자점 값을 다변량 정규에서 1회 추출(공분산 `σ_S²·ρ(Δ)`, `ρ` = `kernel`: `exponential`(exp(−Δ/L)) 또는 `gaussian`(exp(−Δ²/L²)), L = `corr_length_m`). 격자점 사이는 쌍선형 보간. 센서 간 상관 `rho_cross` (0이면 독립; >0이면 공통 성분 `√ρ·Z_common + √(1−ρ)·Z_sensor`). 장은 **시나리오 실행당 1회** 생성, 하위 스트림 `prop/shadow/<observer_id>`(공통 성분은 `prop/shadow/common`).
- **시간 페이딩 F**: `kind: iid`(N(0,σ_F)) 또는 `ar1`(F_t = a·F_{t−} + √(1−a²)·N(0,σ_F), `a = exp(−Δt/tau_ms)`), 링크마다 상태 유지. 하위 스트림 `prop/fading/<device_id>/<observer_id>`.
- `per_channel_offset_db`: BLE 채널 37/38/39별 고정 편차(채널마다 RSSI가 다르다는 관찰, `localization.md` §3 근거) — 선택, 값 실측 후.
params: `PL0_db, n, d0_m, d_min_m, sigma_shadow_db, corr_length_m, kernel, field_grid_m, rho_cross, fading:{kind, sigma_db, tau_ms}, per_channel_offset_db?` — 값 전부 실측 후. 커널 형태의 문헌 근거는 현재 `knowledge/`에 없음 → 사용 전 근거 노트 추가 필요(§9 U-06).
결정성 주의: 정적 장 생성은 격자 크기·순서가 고정되어야 하며 격자 크기가 바뀌면 장 전체가 바뀐다(설정 해시에 포함되므로 허용).

#### 4.3.4 C. `itu_p1238` (ITU-R P.1238-13 식 (1))
`loss = 10·α·log10(d) + β + 10·γ·log10(f_GHz) + obstacle_db + X`, `X ~ N(0,σ)`, d = 3D 거리(m), 같은 층 [RF §1.2].
- `preset`: `lecture_los`(α 1.56, β 30.47, γ 2.23, σ 2.92; 2–21 m), `lecture_nlos`(1.40, 39.53, 2.37, 3.33; 4–25 m), `office_los`(1.47, 34.17, 2.08, 3.68; 2–27 m) — 문헌값 [RF §1.2]. `custom`이면 α, β, γ, σ, valid_range 직접.
- **적용 범위 밖** `d < valid_min`(구역 내 흔함): `out_of_range_policy` = `extrapolate`(식 그대로, 링크 플래그 `extrapolated_distance`) / `clamp`(d=valid_min으로 계산, 플래그) / `reject`(시나리오 로드 거부). 기본값 없음(§9 U-05). 플래그 비율은 정답 `link_flag`와 리포트에 표시.
- 출력·리포트에 "문헌 계수 기반 합성(우리 환경 측정 아님)" 표시 [RF 머리말].

#### 4.3.5 D. `empirical_resample` (실측 재표본화)
- 입력 `EmpiricalPool`: 실측 보정 세션(기준 비컨 격자, `hardware_plan.md` 3단계)에서 만든 표. 행 = `(observer_id, modality, grid_point_id, x, y, channel?, rssi_dbm[])` 또는 잔차형 `(..., residual_db[])` + 적합된 평균 모델 파라미터. **토큰·시각·원 메시지 없이 RSSI 값만** 보관. 풀의 SHA-256과 원 실험 ID를 manifest에 기록.
- `mode`: `raw_bootstrap`(가장 가까운 격자점의 RSSI 값을 복원 추출) / `residual_bootstrap`(평균 모델 + 잔차 복원 추출; 송신 eirp 차이를 반영 가능).
- 격자 밖 위치: `interp` = `nearest` / `idw_k`(가까운 k점의 평균 모델 보간 + 선택된 한 점의 잔차). `max_support_distance_m` 초과 시 플래그 `no_empirical_support` 및 `on_unsupported` = `error`/`fallback_model:<model_id>`(기본 없음, 명시 필요).
- 이 모델은 `loss_db`가 아니라 수신 전력을 직접 갖는 경우가 있으므로 `LinkSample.loss_db` = `eirp_ref − rssi_sample`로 환산(`eirp_ref` = 풀 생성 시 기준 비컨 eirp, 풀 메타에 필수).
- 풀이 없으면 `init`이 오류(조용한 대체 금지). 재표본 결과도 **합성**으로 표시(실측 변형 아님 — 새 관측 시퀀스이므로).
- 공개 데이터(UCI 435, Zenodo 7193602)로 만든 풀은 **형식·형태 점검용**으로만 허용, 우리 파라미터로 쓰지 않음 [RF §5]. 범위는 G-18 미결정.

### 4.4 BLE 송신·수신 모델

#### 4.4.1 광고 이벤트
`t_{k+1} = t_k + adv_interval_ms + adv_delay_k`, `adv_delay_k` ~ `adv_delay_model`(uniform[0,10] ms 기본 범위 [RF §2], 분포 형태는 설정). 이벤트 k에서 채널 `channels` 순서로 패킷 송신, 패킷 j 시각 = `t_k + j·intra_event_gap_ms`(값 실측 후). 하위 스트림 `device/<id>/ble/advdelay`.

#### 4.4.2 스캐너 수신
- 스캐너는 `channel_sequence`를 `interval_ms`마다 순환, 각 interval 시작부터 `window_ms` 동안 수신. 패킷 시각이 창 안이고 채널이 같으면 수신 후보.
- `duty_reduction`: Wi-Fi 공존 등으로 창이 줄어드는 비율(`hardware_plan.md` "BLE 스캔 시간 감소(양은 측정 필요)") — 실측 후, 기본은 적용 안 함(0).
- 스캐너 위상: 센서마다 하위 스트림 `sensor/<id>/scan_phase`로 초기 위상 추첨.
- 감도 근처 수신 실패 확률(`reception_curve`: RSSI→수신 확률 표)은 선택. 없으면 하한 이상 = 수신.
- 수동 스캔·중복 허용(펌웨어 계획)이므로 SCAN_RSP는 생성하지 않는다.

#### 4.4.3 RSSI 후처리(BLE·Wi-Fi 공통, 순서 고정)
1. `r = P_rx + rssi_bias_db (+ fault rssi_bias)`
2. 양자화: `q = floor(r + 0.5)` (1 dB 정수 [RF §4]; 반올림 규칙을 명시해 언어 간 차이 제거)
3. 보고 범위 자르기: `q = clamp(q, rssi_clip.min, rssi_clip.max)`, 그다음 int8 [−128, 127] 범위 확인. BLE는 127을 "없음" 예약값으로 쓰므로 정상 값의 최대는 126.
4. 감도: `q < sensitivity_dbm` 이면 버림(`drop_reason=below_sensitivity`, 센서 `n_filtered`가 아니라 수신 안 됨으로 처리).
5. 고장 `rssi_saturation`, `rssi_missing` 은 이 뒤에 적용(값을 127로 치환하거나 범위 재절단).

#### 4.4.4 주소 회전과 토큰
- 기기마다 `addr_epoch` 카운터. 회전 시각 = 이전 + `rotation_period_s` + U(−jitter, +jitter) [RF §2: 1 s~1 h, 기본 900 s, 6.1 무작위화]. `per_modality_independent`면 BLE·Wi-Fi 따로.
- **토큰**: `device_token = hex(HMAC-SHA256(K_sim, "SIM|" + device_id + "|" + modality + "|" + addr_epoch))[0:16]`. 결정 G-07(실험 키, 16 hex)과 같은 형식. `K_sim`은 하위 스트림 `token/key`에서 32바이트로 파생(실험 키 파일 불필요, manifest에 `token_key_source: sim_derived`). 입력 문자열에는 주소 형태 값이 없으므로 MAC 형태 값이 생성될 경로가 없다(SIM-NFR-05). 기존 생성기는 순수 난수 토큰 — 방식 차이는 §9 U-09.
- 회전 전후 토큰 연결 정보는 **정답 파일에만** 있다(DET-FR-07: 파이프라인은 연결하지 않음).

### 4.5 Wi-Fi 송신·수신 모델
- 상태별 `frames[]`마다 독립 발생 과정: `periodic`(주기+지터), `poisson`(율), `burst`(n개 프레임을 `intra_gap_ms` 간격으로 `channels` 목록 순회 — 탐색형 송신 표현). 하위 스트림 `device/<id>/wifi/<subtype>`.
- 프레임 채널이 센서 `wifi_rx.channel`·`band`와 같을 때만 수신 후보(SIM-FR-05). 이후 §4.4.3 동일.
- 레코드 특징: `wifi_frame_subtype`, `wifi_mac_randomized`(프로파일), `wifi_ie_signature`(프로파일에 둔 합성 해시값), `wifi_oui`는 비움(합성 기기에 실제 OUI 사용 금지).
- 6 GHz 등 C5가 못 보는 대역은 수신 0건으로 자연 처리(`hardware_plan.md` 미확인 사항).

### 4.6 난수 하위 스트림(결정성)

> G-12 "난수 분리 방식"은 **미결정**이다. 이 절은 **제안 설계**로 쓰며, 구현은 `RngProvider` 인터페이스 뒤에 두어 다른 방식으로 교체할 수 있게 한다(§9 U-01).

#### 4.6.1 인터페이스
```
RngProvider(master_seed: u64, fault_seed: u64?)
  stream(name: string) -> Rng          # 같은 이름 → 같은 수열, 이름이 다르면 독립
Rng
  next_u64() ; uniform() -> [0,1) ; normal(mu, sigma) ; exponential(rate) ; choice_index(n)
```

#### 4.6.2 파생 규칙(제안)
- `stream_seed(name) = first_8_bytes(HMAC-SHA256(key = be64(master_seed), msg = "aiglass-sim/v1/" + name))` — 고장 계열 이름(`fault/...`)은 `fault_seed` 사용.
- 생성기 알고리즘은 **명세로 고정된 것**만 쓴다(언어 내장 기본 난수의 버전 간 변화 문제 [RF §6]). 후보: 카운터 기반(`HMAC/SHA-256(stream_seed, counter)`), SplitMix64, PCG 계열 — §9 U-01.
- 분포 변환도 명세로 고정: 정규 = Box–Muller(두 uniform 소비, 두 번째 값 버림 — 상태 단순화), 지수 = `−ln(1−u)/rate`, 정수 = `floor(u·n)`. 언어 라이브러리 분포 함수 사용 금지.

#### 4.6.3 이름 규칙(고정, 버전 접두)
| 이름 | 소비자 |
|---|---|
| `device/<device_id>/ble/advdelay`, `device/<id>/wifi/<subtype>`, `device/<id>/state/<k>`, `device/<id>/addr` | 방출 |
| `distractor/<id>/placement` | 방해 기기 위치 |
| `sensor/<observer_id>/scan_phase`, `sensor/<id>/boot/<n>`, `sensor/<id>/batch` | 센서 |
| `prop/shadow/<observer_id>`, `prop/shadow/common`, `prop/fading/<device>/<observer>`, `prop/iid/<device>/<observer>`, `prop/empirical/<device>/<observer>` | 전파 |
| `transport/<observer_id>/delay` | 정상 지연 |
| `fault/<fault_id>/<observer_id>` | 고장 |
| `token/key` | 토큰 키 |
- 링크 단위 스트림이므로 **방해 기기 하나를 추가해도 대상 링크의 수열은 바뀌지 않는다**(시험 T-RNG-2). 단, 노드 큐 공유·배치 경계 등 결정적 상호작용으로 대상 메시지의 `seq`·배치 묶음은 바뀔 수 있다(정상).

#### 4.6.4 순서 결정성
- 이벤트 큐 동시각 정렬: `(t_sim_ms, kind_order[fault_on < trial_boundary < emission < scan_switch < batch_flush < heartbeat < fault_off], id 사전순, local_counter)`.
- 부동소수 계산 순서 고정(합계는 정의된 순서로 누적), 출력 수치 표기: RSSI 정수, 좌표 소수 3자리(정답), 시각 정수 ms. JSON 직렬화는 키 정렬·공백 규칙 고정 → 바이트 동일성(SIM-NFR-01)은 "같은 시나리오·seed·생성기 버전·런타임 버전"에서 보장.

### 4.7 고장 주입층

- **위치**: 두 단계. (1) `stage=sensor`: 센서 모델 안에서 시계·RSSI·탈락·큐를 바꿈(봉투 생성 전). (2) `stage=transport`: 봉투 메시지 스트림을 감싸는 데코레이터 `FaultInjector(Source) → Source`.
- **replay 위에서의 적용**: 전송 단계 고장은 그대로. 센서 단계 고장은 기록된 필드 변환으로 근사(`clock_*` → `t_device_ms` 재계산, `rssi_*` → 값 변환, `sensor_down` → 구간 메시지 삭제). 원 기록이 실측이면 출력 상태는 "실측 변형"(§4.11).
- **순서**: 센서 단계 → 배치 → 전송 손실 → 지연 → 순서·중복 → 배출. 한 메시지에 여러 고장이 맞으면 `faults[]` 정의 순서대로 적용, 손실이 먼저 확정되면 이후 고장은 미적용.
- **손실 단위**: `batch_mode=items_array`면 손실은 봉투(배치) 단위, `per_record`면 레코드 단위.
- **기록**: 모든 작용을 `faults.jsonl`에 기록(§3.6.4). 고장 seed가 같으면 같은 주입(관측 seed와 독립 → 같은 장면에 다른 고장 비교 가능).
- **경계**: 지연으로 시행 끝을 넘어 도착하는 메시지도 그대로 배출(늦은 이벤트 처리는 창 계층 책임). `sensor_down` 중 하트비트·`status` 없음. 복귀 시 재부팅이면 `hello` 재전송.

### 4.8 실행 모드와 프로세스 구조
- **일괄(batch)**: 이벤트 큐를 끝까지 돌려 `observations.jsonl`(봉투 메시지, 도착 순) + 부가 파일을 쓴다. 기록 형식은 Recorder와 같은 JSONL(결정 G-04) → 그대로 replay 입력이 된다.
- **실시간(realtime)**: 같은 생성기를 지연 평가로 돌리고 각 메시지를 도착 시각에 Source 스트림으로 낸다. 시계는 `Clock` 포트: 실시계면 `t_server_ms`를 실시계 기준으로 재기준화(`virtual_epoch` 대신 시작 시각), 시험에서는 `MockClock`.
- **전달 바인딩**(결정 G-03: 세 후보 모두 가능하게): `SimSource`는 메시지 스트림만 낸다. (a) 같은 프로세스 메모리 큐에 직접, (b) 별도 프로세스로 실행해 표준 출력 JSONL 또는 로컬 소켓으로, (c) MQTT 토픽 `aiglass/<session>/<observer_id>/obs|hb|status`로 발행. 생성 결과는 바인딩과 무관하게 같아야 한다(시험 T-MODE-2).
- 생성 속도 목표(SIM-NFR-04)는 미정 — 측정 후.

### 4.9 재생기

1. `open`: 기록 파일 SHA-256을 manifest 값과 비교, 다르면 거부(SIM-FR-09). 봉투 `v` 미지원이면 거부.
2. 순서: **파일에 쓰인 순서**(Recorder 추가 순서) 그대로. `t_server_ms`가 역행하는 줄이 있어도 순서를 바꾸지 않고 시계는 단조 유지(`max(now, t_server_ms)`), 역행 건수를 상태에 계수.
3. 속도:
   | 모드 | 시계 동작 |
   |---|---|
   | `realtime` | 벽시계 대기 Δt = t_server_ms(i) − t_server_ms(i−1) |
   | `{factor: s}` | 대기 Δt/s (s>0) |
   | `max` | 대기 없음. `MockClock.advance_to(t_server_ms(i))` 후 배출 |
   | `step` | `step(n)` 호출 때만 n개 배출(시험·대시보드 단계 재생) |
   모든 모드에서 파이프라인이 보는 `Clock.now()` = 현재 메시지의 기록 `t_server_ms`(모의 시계). 따라서 **속도가 달라도 파이프라인 결과는 같다**(워터마크가 기록 시각 기준이므로).
4. `seek`: 대상 시행의 첫 메시지 위치로 이동(시행 경계는 정답/시행 표 또는 기록의 세션 이벤트로 찾음). 이전 상태(정렬기 오프셋 등)는 파이프라인이 초기화 — 재생기는 `status{kind:"seek"}` 이벤트를 낸다.
5. 필드 처리: 원 `transport`·`t_server_ms` 보존, 재생 표시는 `source_id`/`transport=replay`를 별도 필드로(원 값 덮어쓰지 않음; 정확한 필드명은 수집 문서와 합의, §6 C-3).
6. 상태 승계: 원 기록 `data_status` 그대로. 고장 주입이 켜지면 실측 → "실측 변형", 합성 → 합성 유지.
7. 재생 대상 범위(정규화 레코드만 / 원시 메시지까지)는 G-04 미결정 → 재생기는 "봉투 메시지 JSONL"을 1차 대상으로 하고, 정규화 레코드 JSONL은 `record_kind` 헤더로 구분해 둘 다 읽을 수 있게 설계.

### 4.10 시뮬레이터 검증(실측·공개 데이터 대비)
- **데이터 분리**(필수): 보정용과 검증용을 격자점 또는 날짜로 나눈다. 분리 방식과 ID를 리포트에 기록. 같은 데이터로 맞추고 검증 금지.
- **절차**: 실측 세션(기준 비컨 격자) → 보정 세트로 전파 모델 파라미터 적합(적합 방법·잔차 기록) → 검증 세트와 같은 배치·격자·시간 길이로 시나리오 생성 → 아래 통계 비교 → 같은 위치 방법을 양쪽에 돌려 하위 지표 비교.
- **비교 항목**(planning §5): 센서·거리별 RSSI 평균·분산 / RSSI 분포(분위수 표, QQ용 데이터) / 센서별 초당 수신 수 / 광고 이벤트 간 수신 간격 분포 / 연속 손실 길이 분포 / 센서 간 RSSI 상관 / 하위 위치 지표(오차 중앙값·p90·구역 정확도·가용률) 차이.
- **출력** `ValidationReport{sim_run_ref, real_ref, split, per_item:[{item, sim_stat, real_stat, distance_metric_id, value}], verdict: "not_evaluated"}` — **합격 기준은 실측 후**(G-17) → 현재 `verdict`는 항상 `not_evaluated`, 수치만 보고.
- **공개 데이터**: UCI 435(수신기 이동 폰), Zenodo 7193602(ESP32 다중 고정 수신, Wi-Fi) [RF §5] — 모델 **형태** 점검만(예: 거리 의존성의 모양). 리포트에 CC BY 4.0 출처 표기. 사용 범위는 G-18 미결정.
- 리포트·그래프 모두 합성 경고와 "가정값 프로파일" 여부 표시.

### 4.11 합성 표시·검증 규칙(오류 처리 포함)
| 검사 | 시점 | 실패 시 |
|---|---|---|
| `data_status`가 합성 값 | 로드 | 거부 |
| 기기 ID `SIM-` 접두, Company ID 테스트 예약값만 | 로드 | 거부 |
| 한 시행 안경 2대 이상 | 로드 | 거부(G-08) |
| `state_timeline` 정렬·t=0 시작·프로파일에 없는 상태 | 로드 | 거부 |
| 광고 간격 범위·0.625 ms 배수 | 로드 | 거부 |
| 장애물 다각형 자기교차, 센서·대상이 경계 밖 | 로드 | 거부(경계 밖 대상은 `allow_outside_bounds:true`일 때만 허용 — 영역 밖 시험용) |
| 정답점(`grid_points`, 정지 `trajectory.position`)이 구역 경계로부터 `zone_boundary_tol_m` 이내 | 로드 | 거부 `truth_on_zone_boundary`(결정 X-08). 구역 정의가 없을 때의 처리는 §9 U-16 |
| 실측 후 값이 비어 있음(null) | 로드 | 거부 + 어떤 키인지 표시(조용한 기본값 금지) |
| 출력에 MAC 형태 값·금지 필드 | 출력 직후 자체 검사 | 실행 실패(SIM-NFR-05, PRV-FR-02와 같은 규칙 목록 재사용) |
| 출력 파일·manifest에 합성 표시 누락 | 출력 직후 | 실행 실패(SIM-NFR-06) |
| 실측·합성 혼합 실험 ID | 로드(재생+합성 결합 시) | 거부 |
| 전파 모델 `init` 실패(풀 없음, 범위 정책 reject) | 준비 | 실행 실패, 사유 코드 |
콘솔·JSON·CSV `notes`·그래프·대시보드에 기존 `SYNTHETIC_BANNER`와 같은 문구 사용(ARC-NFR-04).

---

## 5. 설정 키 (JSON)

값 표기: `"실측 후"` = 지금 값 없음(로드 시 null 거부) / `"가정값"` = 0단계 전 임시 값을 시나리오 작성자가 넣고 `assumed:true` / 문헌·규격 값은 출처 표시.

```json
{
  "scenario_schema_version": 1,
  "scenario_id": "SCN-<id>",
  "data_status": "<합성 값: 미결정 U-03>",
  "seed": "<uint64>",
  "fault_seed": "<uint64, 선택>",
  "time": { "virtual_epoch_utc_ms": "<int64>", "inter_trial_gap_ms": "<int>" },
  "space": {
    "bounds": { "x_min": 0, "y_min": 0, "x_max": 4, "y_max": 4 },
    "grid_points": "<정답 격자: 구역 경계 밖 배치(X-08). hardware_plan §2.4 1 m 격자안은 재설계 필요>",
    "zone_boundary_tol_m": "실측 후",
    "obstacles": [ { "id": "OB1", "polygon": [], "z_min": 0, "z_max": 0, "loss_db_per_crossing": "실측 후" } ]
  },
  "sensors": [ {
    "observer_id": "OBS-C1-BLE", "position": { "x": 0, "y": 0, "z": 1.2 }, "modality": "ble",
    "rx_gain_db": "실측 후", "rssi_bias_db": "실측 후", "sensitivity_dbm": "실측 후",
    "rssi_clip": { "min": "실측 후", "max": "실측 후" }, "report_channel": "미확인 → 실측 후",
    "ble_scan": { "interval_ms": "실측 후", "window_ms": "실측 후", "channel_sequence": [37, 38, 39], "duty_reduction": 0 },
    "clock": { "initial_offset_ms": "<시험값>", "drift_ppm": "<시험값>", "boot_at_ms": 0,
               "reboot_offset_model": "실측 후" },
    "queue_capacity": "실측 후"
  } ],
  "emission_profiles": { "<id>": {
    "assumed": true, "source_note": "가정 — 0단계 측정 전",
    "ble": { "<state>": { "adv_interval_ms": "가정값", "adv_delay_model": { "kind": "uniform", "min_ms": 0, "max_ms": 10 },
                          "channels": [37, 38, 39], "intra_event_gap_ms": "실측 후", "eirp_dbm": "가정값", "pdu_type": "가정값" } },
    "wifi": { "<state>": { "band": "가정값", "frames": [], "eirp_dbm": "가정값" } },
    "address": { "rotation_period_s": "가정값(범위 1–3600 s, RF §2)", "rotation_jitter_s": "가정값", "per_modality_independent": true },
    "features": {}
  } },
  "trials": [],
  "distractors": [],
  "propagation": {
    "model_id": "<log_distance|correlated_shadowing|itu_p1238|empirical_resample — 기본 미결정 U-02>",
    "params": {
      "log_distance": { "PL0_db": "실측 후", "n": "실측 후", "d0_m": 1.0, "d_min_m": "실측 후", "sigma_db": "실측 후" },
      "correlated_shadowing": { "PL0_db": "실측 후", "n": "실측 후", "d0_m": 1.0, "d_min_m": "실측 후",
        "sigma_shadow_db": "실측 후", "corr_length_m": "실측 후", "kernel": "<exponential|gaussian>",
        "field_grid_m": "<시험값>", "rho_cross": "실측 후",
        "fading": { "kind": "<iid|ar1>", "sigma_db": "실측 후", "tau_ms": "실측 후" }, "per_channel_offset_db": "실측 후" },
      "itu_p1238": { "preset": "<lecture_los|lecture_nlos|office_los|custom>", "out_of_range_policy": "<미결정 U-05>" },
      "empirical_resample": { "pool_ref": "<보정 세션 풀>", "mode": "<raw_bootstrap|residual_bootstrap>",
        "interp": "<nearest|idw_k>", "k": "<int>", "max_support_distance_m": "실측 후", "on_unsupported": "<error|fallback_model:...>" }
    },
    "frequency_mhz_by_channel": { "37": 2402, "38": 2426, "39": 2480 }
  },
  "transport": {
    "batch_period_ms": { "min": 300, "max": 500 },
    "batch_mode": "<per_record|items_array>",
    "base_delay_ms": { "kind": "<fixed|uniform|lognormal|empirical>", "params": "실측 후" },
    "hb_period_ms": 5000,
    "envelope": { "v": 1, "include_boot_id": "<G-16 미결정>", "include_seq": "<G-16 미결정>" },
    "transport_label": "sim"
  },
  "faults": [],
  "outputs": { "mode": "<batch|realtime>", "dir_ref": "<G-02 위치 미정>", "write_emission_log": false, "write_csv_export": true }
}
```
- `batch_period_ms` 300/500, `hb_period_ms` 5000은 **펌웨어 계획값**(`hardware_plan.md`, `firmware/README.md`)이지 측정값이 아니다. BLE 채널 주파수(2402/2426/2480 MHz)는 규격값.
- 재생기 설정: `{ "record_ref", "manifest_ref", "speed": "realtime|{factor}|max|step", "start_at", "end_at", "faults": [], "fault_seed" }`.
- 검증 리포트 설정: `{ "real_ref", "split": {"by": "grid_point|date", "calib_ids": [], "valid_ids": []}, "items": [...], "distance_metric_ids": "실측 후", "thresholds": "실측 후" }`.

---

## 6. 다른 구성요소와의 계약

| # | 상대 | 계약 |
|---|---|---|
| C-1 | `ObservationSource` 포트(아키텍처) | `SimSource`, `ReplaySource`, `FaultInjector` 모두 같은 포트 구현. 공통 계약 시험 묶음 통과(QA-FR-02, ARC-NFR-06) |
| C-2 | 수집(디코더·`Clock`) | sim은 봉투 v1 `RawMessage`만 냄. `t_server_ms`·`transport` 부착은 수집 계층이 `Clock.now()`로 수행. sim/replay가 `MockClock`을 도착 시각으로 진행시킨 뒤 배출 → 결과적으로 `t_server_ms` = 계산된 도착 시각 |
| C-3 | Recorder·저장(JSONL+SQLite, 결정 G-04) | sim 일괄 출력 형식 = Recorder 기록 형식(줄 단위 완결 JSONL) → 재생기 입력. 재생 표시 필드명은 수집 문서와 합의 |
| C-4 | 개인정보 차단(PRV) | sim 출력도 차단기를 통과해야 하며, 제3자(`third_party`) 관측의 서버 처리(결정 G-16·X-04: 게이트 통과 최소 필드는 기록, Recorder 뒤에서 분석·표시 제외)를 시험할 수 있도록 방해 기기 메시지를 실제처럼 섞어 낸다 |
| C-5 | 시간 정렬(결정 G-06) | `t_device_ms`(센서 시계)와 `t_server_ms`(도착)가 분리돼 있어 오프셋·드리프트·재부팅 추정 시험 가능. 정답 파일에 센서별 실제 오프셋·드리프트(시계 정답)를 `clock_truth` 레코드로 추가 출력(○)해 정렬 품질 평가에 씀 |
| C-6 | `GroundTruthSource`·평가(위치 문서) | `truth.jsonl`만으로 시행·정답 좌표·상태·토큰 대응을 제공. 구역은 위치 문서 `ZoneMapper` 구현을 공유(정의 G-09 미결정) |
| C-7 | 탐지(규칙 그룹, 결정 G-16) | 탐지기는 정답·`rule_match_intent`를 못 본다. 프로파일 `features`가 규칙 시험 입력 |
| C-8 | 위치 엔진(결정 G-10, G-11) | BLE·Wi-Fi 각각과 결합 시험이 가능하도록 같은 대상에 두 방식 방출 동시 생성. 엔진 무관 |
| C-9 | 기존 CSV 경로(ING-FR-12) | `write_csv_export`로 `observations.csv`·`trials.csv` 생성, `make validate` 통과(합성 상태 값 U-03 의존) |
| C-10 | manifest(QA-FR-07) | §3.6.5 필드. 결과를 쓰는 하위 단계가 sim manifest 해시를 인용 |

---

## 7. 테스트 케이스 (하드웨어 없이)

기호: 모든 시험은 `MockClock`, 고정 seed. "σ=0"은 무작위 항을 끈 결정적 시험.

| ID | 입력 | 기대 결과 |
|---|---|---|
| T-SCH-1 | `data_status` 누락 시나리오 | 로드 거부, 사유 `missing_synthetic_status` |
| T-SCH-2 | 한 시행에 `role=glasses` 2대 | 로드 거부(G-08) |
| T-SCH-3 | `device_id="DEV-1"` | 거부(`SIM-` 접두) |
| T-SCH-4 | `sensitivity_dbm: null` | 거부, 키 이름 표시 |
| T-SCH-5 | `adv_interval_ms: 100.1` | 거부(0.625 ms 배수 아님) |
| T-SCH-6 | 구역 정의 있음, 정답 격자점 1개가 구역 경계 위(거리 0 < `zone_boundary_tol_m`) | 로드 거부, 사유 `truth_on_zone_boundary`(X-08) |
| T-DET-1 | 같은 시나리오·seed 2회 실행 | 모든 출력 파일 SHA-256 동일 |
| T-DET-2 | seed만 변경 | `observations.jsonl` 해시 다름, 정답 좌표(정지 격자)는 동일 |
| T-RNG-1 | `stream("a")` 두 번 생성 | 첫 100개 값 동일; `stream("b")`와 다름 |
| T-RNG-2 | 방해 기기 1대 추가 | 대상 기기의 방출 시각 목록과 링크별 `rssi_float_dbm`(방출 기록) 불변 |
| T-RNG-3 | `fault_seed`만 변경 | 고장 전 메시지 집합(방출 기록) 불변, `faults.jsonl` 변경 |
| T-PROP-A1 | A, PL0=40, n=2, d0=1, σ=0, eirp=0, rx_gain=0, d=2 m | loss=46.0206 → P_rx=−46.0206 → `rssi_dbm=−46` |
| T-PROP-A2 | A, d=0.05, d_min=0.1 | d_eff=0.1 사용 |
| T-PROP-C1 | C `lecture_los`, f=2400 MHz, d=4 m, σ=0 | loss = 15.6·0.60206 + 30.47 + 22.3·0.38021 = 48.34 dB(±0.01) |
| T-PROP-C2 | C `lecture_los`, d=1 m, `extrapolate` | 값 계산 + 플래그 `extrapolated_distance`; `reject`면 로드 거부 |
| T-PROP-B1 | B, σ_F=0, 같은 링크·같은 위치 두 시행 | 두 시행의 정적 그림자 성분 동일 |
| T-PROP-B2 | B, `rho_cross=0` vs 1, 대상 같은 위치 | ρ=1이면 모든 센서 S 동일, ρ=0이면 센서별 스트림 값 |
| T-PROP-B3 | B, σ_S=0 | A(σ=σ_F, iid)와 같은 평균 |
| T-PROP-D1 | D, 풀 없음 | `init` 오류 `no_empirical_pool` |
| T-PROP-D2 | D, 풀 1점 rssi=[−60,−61], `raw_bootstrap`, 대상이 그 점 | 출력 RSSI ∈ {−60,−61} |
| T-PROP-D3 | D, 대상이 지원 거리 밖, `on_unsupported=error` | 실행 실패 |
| T-Q-1 | r=−70.5 / −70.49 / −129.2 / 130 (clip −100..−20, 감도 −95) | −70 / −70 / 잘림 −100 → 감도 미만 버림 / −20 |
| T-Q-2 | BLE r=127.0 정상 값, clip max 126 | 126(127은 없음 예약) |
| T-BLE-1 | adv 100 ms, delay fixed 0, 스캔 창=간격, 단일 센서 | 각 광고 이벤트당 정확히 1건 수신 |
| T-BLE-2 | 스캔 window=0 | 수신 0건, drop_reason `scan_window` |
| T-BLE-3 | delay uniform[0,10], 1만 이벤트 | 간격 ∈ [100, 110] ms 전부 |
| T-BLE-4 | rotation 900 s, jitter 0, 시행 1800 s | 토큰 정확히 3종(16 hex 소문자), MAC 형태 정규식 불일치 |
| T-WIFI-1 | 대상 ch 6, 센서 ch 1 | 해당 센서 obs 0건 |
| T-WIFI-2 | burst 채널 [1,6,11], 센서 ch 6 | burst당 1건 |
| T-CLK-1 | offset +500 ms | 모든 `t_device_ms`가 오프셋 0 실행보다 정확히 +500 |
| T-CLK-2 | drift 100 ppm, 부팅 후 1000 s 방출 | `t_device_ms` 차이 = 100 ms(내림 규칙) |
| T-CLK-3 | wrap modulus 2^32 µs/1000 ms 근처 | 값이 0 근처로 되돌아감 |
| T-FLT-1 | `loss_bernoulli p=1`, C2만 | C2 obs·hb 0건, `faults.jsonl` dropped 건수 = 생성 건수 |
| T-FLT-2 | `sensor_down [10 s,20 s) reboot_on_return` | 구간 내 메시지 0건, 복귀 후 `hello`, `boot_id` 변경, `seq` 0부터 |
| T-FLT-3 | `duplicate p=1` | 같은 `(observer_id, boot_id, seq)` 2회 — 수집 계층 중복 제거 시험 입력 |
| T-FLT-4 | `delay` 큰 값 | 도착 순서가 생성 순서와 다른 메시지 존재, 정답·방출 기록 불변 |
| T-FLT-5 | `rssi_missing p=1` | 모든 BLE `rssi_dbm=127` |
| T-OUT-1 | 출력에 `aa:bb:cc:dd:ee:ff` 강제 주입(시험 훅) | 자체 검사 실패 |
| T-OUT-2 | 정답·manifest의 합성 표시 | 모두 존재, CSV `notes`에 경고 |
| T-RPL-1 | 기록 1바이트 변경 | `open` 거부 `hash_mismatch` |
| T-RPL-2 | `max` 모드 | 종료 시 `Clock.now()` = 마지막 `t_server_ms`, 벽시계 대기 0 |
| T-RPL-3 | `{factor:2}`, 가짜 벽시계 | 총 대기 = (마지막−처음 t_server_ms)/2 |
| T-RPL-4 | 같은 기록을 `max`와 `realtime`(가짜 벽시계) 재생 → 파이프라인 | `LocationEstimate` 목록 동일 |
| T-RPL-5 | 실측 기록 + 고장 주입 | 출력 상태 "실측 변형" |
| T-RPL-6 | `t_server_ms` 역행 줄 포함 | 순서 유지, 시계 단조, 역행 계수 1 |
| T-MODE-1 | 일괄 출력 → 재생 vs 같은 시나리오 실시간(MockClock) | 파이프라인이 받는 메시지 열 동일 |
| T-MODE-2 | 메모리 큐 / 표준 출력 JSONL 바인딩 | 메시지 열 바이트 동일 |
| T-E2E-1 | 정지 격자점(구역 경계 밖, X-08) × 반복, 4 BLE 센서 | 수집→탐지→위치→평가 완주, 결과에 합성 경고(LOC-FR-10, ARC-FR-02) |
| T-E2E-2 | `third_party` 방해 기기 포함 | 기록 후 분석 제외 표시·계수(X-04), 위치 결과·화면에 해당 토큰 없음 |
| T-VAL-1 | 합성 vs 합성(같은 모델, 다른 seed)으로 검증 리포트 | 리포트 생성, `verdict=not_evaluated` |

---

## 8. 완료 기준

1. §3.1 스키마 검증기와 §4.11 검사 전부 구현, T-SCH 통과.
2. 전파 모델 인터페이스 + A·B·C 구현, D는 풀 형식·오류 경로까지 구현(실측 풀 없이 T-PROP-D1~D3을 시험용 소형 풀로 통과).
3. BLE·Wi-Fi 방출·수신·양자화·주소 회전 구현, T-BLE·T-WIFI·T-Q 통과.
4. 고장 유형 §3.4 전부(센서·전송 단계) + 기록, T-FLT·T-CLK 통과, sim과 replay 양쪽에서 동작.
5. 결정성: T-DET·T-RNG 통과, manifest에 런타임·생성기·rng 방식 기록.
6. 재생기 4개 속도 모드·seek·해시 확인, T-RPL 통과. 실시간/일괄 동일성 T-MODE 통과.
7. 공통 Source 계약 시험 통과(sim, replay, fault 래퍼).
8. T-E2E-1·2가 하드웨어·네트워크 없이 단일 시험 명령으로 통과.
9. 검증 리포트 생성기(T-VAL-1). 합격 판정 로직은 기준 확정 전까지 비활성.
10. 모든 산출물에 합성 표시, 가정값 프로파일 표시, MAC·금지 필드 0건(T-OUT).
수치 성능(생성 속도·지연)은 완료 기준에 넣지 않는다(SIM-NFR-04 목표 미정).

---

## 9. 미결정

| ID | 사항 | 선택지 | 트레이드오프 / 제안 |
|---|---|---|---|
| U-01 | 난수 분리 방식·생성기 알고리즘(G-12 하위) | 단일 스트림 / 이름 기반 하위 스트림(§4.6, HMAC 파생) / 카운터 기반 무상태 난수 / SplitMix64·PCG 등 | 단일은 항목 추가 시 전체 변동. 하위 스트림은 국소 변경에 강하나 구현 증가. 카운터 기반은 언어 간 동일성 가장 쉬움, 속도 느릴 수 있음. **제안**: 이름 기반 하위 스트림 + 카운터 기반 생성기 |
| U-02 | 회귀 시험 기본 전파 모델(4종 모두 후보, G-12) | A / B / C / D | A는 기존 코드와 연속·단순하나 낙관적 가능. B는 현실적 구조, 근거 값 없음. C는 문헌 계수 있으나 2 m 미만 외삽. D는 실측 필요. **제안**: 회귀는 A(σ>0)와 C 둘, B·D는 실측 후 |
| U-03 | 합성 상태 값 문자열(G-12 하위) | `synthetic_example` 재사용 / `synthetic_sim` 신설 / 실측 변형용 별도 값(`real_perturbed` 등) | 재사용은 기존 검증 무변경이나 예시와 구분 불가. 신설은 스키마·검증 수정 필요 |
| U-04 | 정지 격자만 / 이동 경로 포함(G-12 하위) | `static`만 / `waypoints` 구현 | 시행 단위 평가(G-05)에는 정지로 충분. 이동은 추적기 시험에 필요하나 정답 타임라인 평가 필요 |
| U-05 | ITU 계수 적용 범위 밖 처리 | extrapolate / clamp / reject | 구역 대부분이 2 m 미만 거리를 포함 → reject는 사실상 사용 불가, extrapolate는 근거 없음을 플래그로만 표시 |
| U-06 | B의 공간 상관 커널·근거 | exponential / gaussian / 실측 변이도에서 추정 | 커널 근거 문헌이 `knowledge/`에 없음 → 노트 추가 필요 |
| U-07 | 재생 대상 범위(G-04 하위) | 봉투 메시지 JSONL만 / 정규화 레코드도 / 둘 다 | 봉투는 디코더까지 시험 가능, 원시 보관 위험 관리 필요 |
| U-08 | 봉투의 `boot_id`·`seq`·배치(`items[]`)(G-16, ING D3) | 생성함 / 안 함 / 설정 | 펌웨어 결정 전까지 설정으로 둘 다 생성(이 문서 방식) |
| U-09 | 합성 토큰 생성 방식 | HMAC(파생 키, 가상 기기·epoch) / 기존처럼 순수 난수 | HMAC은 실장비 형식·회전 의미를 재현, 키 파생 규칙 필요. 순수 난수는 단순, 회전 표현 별도 필요. 키 배포(G-07 하위)와 독립 |
| U-10 | 기존 `example_data.py` 관계(G-02: 별도 저장소) | 새 저장소에서 신규 구현(기존 유지) / 기존 이관·교체 | 신규는 탐지 실험 형식과 분리, 기존 테스트 영향 없음. 이관은 파라미터 대응표(§4.3.2) 필요 |
| U-11 | SIM-NFR-01·02 문구 | "Python 버전"→"런타임 버전", 표준 라이브러리 제한 폐기 여부 | G-01 결정과 충돌. planning 문서 소유자가 결정·표시 |
| U-12 | 공개 데이터 활용 범위(G-18) | 사용 안 함 / 형태 점검만 / 고정 회귀 입력(저장소 외부) | CC BY 4.0 표기, 환경 차이 |
| U-13 | 검증 합격 기준·거리 지표(G-17) | KS 등 분포 거리 / 하위 위치 지표 차이 / 정성 | **실측 후** |
| U-14 | 실측 후 수치 전부 | 감도·clip·바이어스·스캔 창·advDelay 분포·intra_event_gap·지연 분포·큐 크기·전파 파라미터·장애물 손실·재부팅 오프셋 | 기준 비컨 격자(hardware_plan 3단계)·안경 0단계 측정 후 |
| U-15 | 2D/3D(G-11 하위) | 정답에 z 항상 기록(이 문서) / 2D만 | 전파 거리는 3D로 계산, 평가 차원은 위치 문서 결정 |
| U-16 | 구역 정의(`zones_ref`, G-09·01 U-04·LOC-D-10 미결정)가 없는 시나리오에서 `truth_on_zone_boundary` 검사 | 검사 생략+경고 / 로드 거부 / 구역 정의 확정 전까지 검사 비활성 | X-08 결정은 검사 자체만 정함. 구역 없이 실행하는 회귀 시나리오 존재 여부에 달림 |

---

## 10. 참고

저장소 내부:
- [`docs/planning/simulation_replay.md`](../planning/simulation_replay.md) §2–§9 (SIM-FR/NFR, 후보 비교, 검증 개략)
- [`docs/planning/architecture.md`](../planning/architecture.md) §2 C01·C02·C18, §4 포트, §5 이벤트 스키마
- [`docs/planning/ingest_server_ui.md`](../planning/ingest_server_ui.md) §3 봉투 v1, §4 시간 정렬, §7 같은 코드 경로
- [`docs/planning/localization.md`](../planning/localization.md) §2 `LocationEstimate`, §3 채널별 RSSI 차이, §6 지표
- [`docs/planning/detection_privacy_quality.md`](../planning/detection_privacy_quality.md) §5 테스트 전략
- [`docs/decisions.md`](../decisions.md) G-01~G-18
- [`knowledge/rf_simulation_models.md`](../../knowledge/rf_simulation_models.md) §1(로그 거리, ITU-R P.1238-13 계수, 다중벽), §2(BLE 광고 타이밍·RPA), §3(Wi-Fi), §4(ESP32 RSSI·타임스탬프 형식), §5(공개 데이터), §6(난수 재현성) — 원 링크와 `[확인 2026-10-18]`은 해당 노트에 있음
- `devices/hardware_plan.md` §3.1(좌표·observer_id), §3.2–3.3(배치 업로드·하트비트), `firmware/README.md`(hb 5 s, `t_dev_ms` — 현행 펌웨어 이름, 새 이름 `t_device_ms` 로 변경 예정(펌웨어 수정 필요, 미구현))
- `tools/aiglass/example_data.py`(로그 거리+가우스, 포아송 방출, 난수 토큰), `tools/aiglass/common.py`(`SYNTHETIC_BANNER`, `build_manifest`), `tools/aiglass/schema.py`(관측·시행 컬럼, 금지 컬럼)

이 문서에서 새로 확인한 외부 출처는 없다.
