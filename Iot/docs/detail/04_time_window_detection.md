# 세부 기획 04 — 시간 정렬 · 창(워터마크) · 탐지 규칙 엔진

> 작성 2026-10-19. 세부 기획(구현 가능한 수준의 명세). 언어·코드 위치와 무관하게 쓴다(G-01, G-02): 타입은 의사 타입, 코드는 없다.
> 측정값은 없다. 수치 임계값은 모두 설정 키로 두고 값은 "실측 후"다(G-17). 결정되지 않은 것은 §9 에 모았다("제안"은 채택이 아님).
> 구성요소: C10 Time alignment, C11 Windowing, C12 Detection rule(`architecture.md` §2), 센서 생존 판정의 창 반영(`ingest_server_ui.md` §5).

---

## 1. 범위 · 책임

### 포함

| 모듈 | 책임 |
|---|---|
| `TimeAligner` | `(observer_id, boot_epoch)` 마다 기기 시각 `t_device_ms` → 서버 시각 `t_event_ms` 변환(G-06: 기기 시각 + 노드별 오프셋 추정). 드리프트 처리, 재부팅 감지, 정렬 품질 `t_quality` 부여 |
| `ObservationMatcher` | 탐지 규칙의 **관측 단위** 단계. 규칙 집합(대상별 규칙 그룹)으로 관측 1건의 일치 규칙 ID를 계산. Recorder **뒤** 단계에서 이 결과로 제3자(비일치) 관측을 분석·표시에서 제외한다(G-16, X-04 결정 2026-10-19) |
| `Windower` | 이벤트 시각 기준 창 생성, 워터마크·허용 지연으로 창 확정, 늦은 이벤트 계수, 창별 센서 생존 스냅샷, `WindowSummary` 생성 |
| `WindowDecider` | 탐지 규칙의 **창 단위** 단계. 창 조건(최소 일치 수·RSSI 하한·최소 센서 수) 판정, 단일 대상 가정 처리, 출력 `Detection`(클래스는 `glasses` 하나 + 일치 규칙 ID) |
| `TrialLinker` | 창을 시행(trial)에 연결: `trial_id`, 시행 기준 `t_rel_s`, 경계 걸친 창 표시. 정답과의 연결 키 제공(정답 자체는 넘기지 않음) |

### 제외 (다른 문서 범위)

- 전송·디코드·봉투 검증·중복 제거(`(observer_id, boot_id, seq)`)·금지 필드 차단 자체 → 수집(ingest) 세부 기획. 이 문서는 그 출력 계약만 정한다(§6).
- 센서 상태 기계(online/stale/offline)의 **실시간 운영 표시** → 수집 세부 기획. 이 문서는 창 확정에 쓰는 **이벤트 시각 기준 생존 판정**만 정한다(§4.3).
- 위치 추정·추적·구역 → 위치 세부 기획(`localization.md`). 평가 지표 계산 → 평가 세부 기획.
- 기종 분류(G-14 제외), 주소 변경 전후 연결(DET-FR-07), 사람 위치.

---

## 2. 관련 요구사항 ID

| 문서 | ID | 이 문서에서의 반영 |
|---|---|---|
| `ingest_server_ui.md` | ING-FR-05 | `t_server_ms`·`transport` 를 정렬 입력으로 사용(§3.1) |
| | ING-FR-06 | 정렬 방식·품질을 이벤트마다 기록(`t_quality`, §3.2) |
| | ING-FR-07 | 워터마크·허용 지연·`late` 계수(§4.2) |
| | ING-FR-08 | 중복 제거된 입력 전제, `seq` 끊김을 창 품질에 반영(§4.3) |
| | ING-FR-09 | 창마다 사용 가능 센서 목록(§3.4 `sensors[]`) |
| | ING-FR-11, ING-NFR-01, ING-NFR-07 | 인과적·결정적 처리, `Clock` 주입(§4.5) |
| | ING-NFR-04 | 한 센서 탈락·재부팅이 창 확정을 멈추지 않음(§4.2, §4.3) |
| | ING-FR-15 | manifest 에 정렬 방식·W·L·규칙 해시(§3.6) |
| `architecture.md` | ARC-FR-07, ARC-FR-08, ARC-FR-09, ARC-FR-11, ARC-FR-12, ARC-NFR-02, ARC-NFR-05 | Clock 포트, 정렬 품질, 설정 기반, 정답 분리, 상태 이벤트, 결정성, 원본 없음 |
| `detection_privacy_quality.md` | DET-FR-01~07 | 규칙 AND/OR/제외, `glasses` 출력, 설정값, 규칙 해시·ID, 결정성, 시행 지표 유지, 토큰·창 단위 귀속 |
| | PRV-FR-02, PRV-FR-04 | 비일치 관측을 분석에서 제외한 뒤 창 생성, 위치 입력은 일치분만 |
| | QA-FR-03, QA-FR-06 | §7 시험 |
| `localization.md` | LOC-FR-01, LOC-FR-04, LOC-FR-09 | `WindowSummary` 입력 계약, 센서 수 판단 근거, 방식별 분리 |

---

## 3. 인터페이스 · 데이터 정의

표기: 타입 `int64`(정수), `float64`, `str`, `bool`, `list<T>`, `map<K,V>`, `?`(선택). 시각은 모두 **ms 정수**, 서버 시각은 UTC epoch ms.

### 3.1 입력: `AlignInput` (수집 단계 출력, 중복 제거·금지 필드 검사 완료)

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `kind` | str | — | ✓ | `obs` / `hb` / `hello` / `status` |
| `observer_id` | str | — | ✓ | 설정 `observers[].id` |
| `boot_id` | str | — | ?  | 펌웨어 봉투에 있을 때만(G-16 펌웨어 봉투 미결정). 없으면 §4.1.4 대체 규칙 |
| `seq` | int64 | — | ? | 부팅 내 단조 증가 |
| `t_device_ms` | int64 | ms | ✓(obs, hb) | 부팅 후 기기 시각(X-01). 현행 펌웨어는 `t_dev_ms` 로 내보낸다(새 이름으로 변경 예정, 펌웨어 수정 필요, 미구현) — 전환기 동안 디코더가 L0 입력의 `t_dev_ms` 를 `t_device_ms` 로 매핑해 이 단계에는 새 이름만 온다 |
| `t_server_ms` | int64 | ms | ✓ | 서버 수신 시각(`Clock` 값, 재생 시 기록값) |
| `t_relay_ms` | int64 | ms | ? | 릴레이 수신 시각. 사용 여부는 §9 U-03 |
| `t_device_utc_ms` | int64 | ms | ? | 기기 SNTP 시각. 사용 여부는 §9 U-03 |
| `transport` | str | — | ✓ | `serial/mqtt/http/phone/replay/sim` |
| `session_id`, `exp_id` | str | — | ✓ | |
| `modality` | str | — | obs ✓ | `ble` / `wifi` |
| `device_token` | str(16 hex) | — | obs ✓ | 실험 키 HMAC-SHA256 앞 16 hex(G-07) |
| `rssi_dbm` | int64 | dBm | ? | |
| `channel` | int64 | — | ? | |
| `ble_pdu_type`, `ble_company_id`, `ble_service_uuids`, `ble_name_pattern`, `ble_tx_power_dbm` | str | — | ? | `data/README.md` 컬럼과 같은 이름·표기(`;` 다중값) |
| `wifi_frame_subtype`, `wifi_oui`, `wifi_mac_randomized`, `wifi_ie_signature` | str | — | ? | 같음 |
| `matched_rule_ids` | list<str> | — | obs ✓ | Recorder 뒤 제3자 제외 단계가 `ObservationMatcher` 로 붙인 값. 비어 있는 obs 는 분석 제외로 여기까지 오지 않는다(§4.4.2) |
| `synthetic` | str | — | ✓ | `real` / `synthetic` / `real_modified`(실측 변형) |

### 3.2 출력: `AlignedEvent` = `AlignInput` + 아래

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `boot_epoch` | str | — | ✓ | `boot_id` 가 있으면 그대로, 없으면 `"<observer_id>#<n>"`(재부팅 감지 순번) |
| `t_event_ms` | int64 | ms | ✓ | 정렬된 서버 시각. **한 번 붙으면 바뀌지 않는다**(§4.1.5) |
| `t_quality.method` | str | — | ✓ | 예: `offset_min`, `offset_min_drift`(§4.1.3), `rx_fallback` |
| `t_quality.state` | str | — | ✓ | `warming` / `locked` / `holdover` / `fallback` |
| `t_quality.offset_ms` | float64 | ms | ✓ | 이 이벤트에 쓴 오프셋 |
| `t_quality.drift_ppm` | float64 | ppm | ? | 드리프트 추정 사용 시 |
| `t_quality.n_samples` | int64 | — | ✓ | 추정에 쓴 표본 수 |
| `t_quality.spread_ms` | float64 | ms | ✓ | 추정 창 안 `(t_server_ms − t_device_ms)` 의 중앙값 − 최솟값(지연 변동 지표, 오차 상한 아님) |
| `t_quality.age_ms` | int64 | ms | ✓ | 마지막 오프셋 갱신 후 경과(`t_server_ms` 기준) |
| `t_quality.flags` | list<str> | — | ✓ | `clamped_future`, `offset_jump`, `reboot_inferred`, `wrap_inferred` 등 |

### 3.3 `ClockState` (노드·부팅별 내부 상태, 상태 이벤트로 기록)

| 필드 | 타입 | 설명 |
|---|---|---|
| `observer_id`, `boot_epoch` | str | 키 |
| `state` | str | `warming` / `locked` / `holdover` |
| `samples` | 고리 버퍼 `(t_device_ms, t_server_ms)` | 추정 창 `time_align.estimator.window_ms` 안의 표본 |
| `offset_ms`, `drift_ppm?` | float64 | 현재 추정 |
| `first_t_server_ms`, `last_t_server_ms`, `last_t_device_ms`, `last_seq?` | int64 | 재부팅·되돌아감 감지용 |

상태가 바뀔 때마다 `ClockStateEvent{observer_id, boot_epoch, from, to, reason, t_server_ms, offset_ms}` 를 Recorder 로 보낸다(재분석 시 같은 판단 재현, ARC-FR-12).

### 3.4 `WindowSummary` (창 1개 · 확정 시 1회 발행)

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `window_id` | int64 | — | ✓ | `floor((t_start_ms − origin_ms) / hop_ms)` |
| `t_start_ms`, `t_end_ms` | int64 | ms | ✓ | 반개구간 `[t_start, t_end)`, 서버 시각 |
| `watermark_ms` | int64 | ms | ✓ | 확정 시점 워터마크 |
| `finalize_reason` | str | — | ✓ | `watermark` / `idle_advance` / `end_of_stream` |
| `session_id`, `exp_id` | str | — | ✓ | |
| `trial` | `TrialLink?` | — | ? | §3.7 |
| `synthetic` | str | — | ✓ | 창 안 이벤트 중 가장 "약한" 상태(`synthetic` > `real_modified` > `real`) |
| `sensors[]` | list<`SensorWindowState`> | — | ✓ | 설정의 **모든** observer 에 대해 1행(아래) |
| `tokens[]` | list<`TokenWindowStats`> | — | ✓ | 일치 관측이 있는 `(device_token, modality)` 마다 1행 |
| `counts` | `WindowCounts` | — | ✓ | `n_obs_in`, `n_late_after_close`(다음 확정 시 갱신 안 함, §4.2.4), `n_third_party_excluded`(분석 제외된 제3자 관측 수, 토큰 없이 수만. 원시 기록에는 남아 있음, X-04) |
| `config_hash`, `rule_set_hash`, `align_method` | str | — | ✓ | 재현 키 |

`SensorWindowState`

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `observer_id`, `modality` | str | — | ✓ | |
| `live` | bool | — | ✓ | §4.3 판정. `false` 면 위치 계산에서 "결측", `true` 이고 `n_obs=0` 이면 "들었지만 대상 없음" |
| `state` | str | — | ✓ | `unknown` / `online` / `stale` / `offline` (이벤트 시각 기준) |
| `coverage` | float64 | 비율 | ✓ | 창 길이 중 live 였던 비율(재부팅·탈락 구간 제외) |
| `n_obs_matched`, `n_hb` | int64 | — | ✓ | |
| `seq_gaps` | int64 | — | ? | 창 안에서 감지된 `seq` 누락 수 |
| `n_drop_delta` | int64 | — | ? | 창에 걸친 hb `n_drop` 증가분 |
| `reboot_in_window` | bool | — | ✓ | |
| `t_quality_state` | str | — | ✓ | 창 안 이벤트들의 최악 정렬 상태 |

`TokenWindowStats` (일치 관측만, 센서 × 모달리티별)

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `device_token` | str | — | ✓ | |
| `modality` | str | — | ✓ | |
| `matched_rule_ids` | list<str> | — | ✓ | 이 토큰 관측들의 일치 규칙 ID 합집합(정렬) |
| `per_sensor[]` | list | — | ✓ | `observer_id`, `n_obs`, `rssi`(`RssiStats`), `per_channel?`(map<channel, RssiStats>) |
| `t_first_ms`, `t_last_ms` | int64 | ms | ✓ | 창 안 첫/마지막 일치 관측 |

`RssiStats`: `n`(int64), `mean_dbm`, `median_dbm`, `max_dbm`, `min_dbm`, `std_db`(float64, dB, 표본 표준편차; n<2 이면 null), `mean_power_dbm?`(mW 평균을 dBm 으로). 어떤 통계를 계산·전달할지는 `window.summary.stats` 설정으로 고른다(LOC-D-03 / G-11 미결정 — 엔진은 전부 지원). `rssi_dbm` 없는 관측은 `n_obs` 에는 세고 `RssiStats.n` 에서는 뺀다.

### 3.5 `Detection` (창 1개 · 대상 판정)

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `window_id` | int64 | ✓ | |
| `class` | str | ✓ | `glasses` / `none` (사용자 결과에 이 두 값만 나간다, DET-FR-02) |
| `status` | str | ✓ | `detected` / `none` / `multi_candidate` / `insufficient_sensors` |
| `target_key` | str? | ? | 창 국한 키. 단일 대상 가정에서 고정값 `"glasses"` |
| `members[]` | list<{`modality`, `device_token`}> | ? | 대상으로 묶은 토큰(모달리티별 0~1개, 정책 `merge` 일 때 여러 개) |
| `matched_rule_ids` | list<str> | ✓ | 판정 근거 규칙 ID(정렬). **규칙 그룹(대상) ID는 넣지 않는다** |
| `evidence` | map<modality, {`n_matched`, `n_sensors`, `t_decision_ms`}> | ✓ | `t_decision_ms` = 창 조건을 처음 만족시킨 관측의 `t_event_ms` |
| `candidates_dropped` | int64 | ✓ | 단일 대상 정책으로 버린 후보 수(토큰 값은 남기지 않음) |
| `rule_set_hash` | str | ✓ | DET-FR-04 |

### 3.6 규칙 집합 `RuleSet` (설정 JSON, §5)

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `rule_set_version` | str | ✓ | 사람이 붙이는 판 |
| `groups[]` | list | ✓ | 대상별 규칙 그룹(내부용) |
| `groups[].group_id` | str | ✓ | 내부 키. 같은 안경의 BLE·Wi-Fi 규칙을 묶는 그룹 ID 를 겸한다. 탐지→위치 사이 **내부 전달만** 허용(`LocalizationInput.group_id`, §6), 결과·저장·API·대시보드에 노출 금지(X-03 결정 2026-10-19) |
| `groups[].rules[]` | list | ✓ | `rule_id`(str, 전역 유일, **기종명을 담지 않는 불투명 ID** 예 `R-007`), `when`(필드 조건 map) |
| `exclusions[]` | list | ? | `rule_id`, `when`. 일치하면 양성 규칙보다 우선해 제외 |
| `window_conditions` | map | ✓ | §5 `detection.window` |

- `rule_set_hash` = 정규화 JSON(키 정렬, 공백 없음, UTF-8)의 SHA-256 16진 전체. manifest 와 모든 `Detection` 에 기록.
- `when` 에 허용되는 필드(화이트리스트): `modality`, `ble_pdu_type`, `ble_company_id`, `ble_service_uuids`, `ble_name_pattern`, `wifi_frame_subtype`, `wifi_oui`, `wifi_mac_randomized`, `wifi_ie_signature`. 그 밖의 키는 설정 검증 오류(기존 `detector.py` 는 조용히 불일치 처리 — 변경점).
- 규칙이 비어 있으면(EXP-001 귀속 전) 모든 관측이 비일치 → 원시 기록은 되고 분석에서는 전부 제외 + `ruleset_empty` 경고(X-04). 0단계용 특성 파악 모드(X-05 결정, 차폐 환경 실험에서만 제3자 제외 해제)는 별도 세부 기획 예정. 시뮬레이터 규칙은 테스트 예약값(Company ID `0xFFFF`)만 쓴다(`detection_privacy_quality.md` §1).

### 3.7 `TrialLink`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `trial_id` | str | ✓ | `trials.csv` 의 ID |
| `t_trial_start_ms`, `t_trial_end_ms` | int64 | ✓ | 서버 시각(§4.6) |
| `t_rel_start_s` | float64 | ✓ | 창 시작의 시행 기준 초(`(t_start − t_trial_start)/1000`) |
| `coverage` | str | ✓ | `full` / `partial_start` / `partial_end` |
| `truth_ref` | str | ✓ | 정답 조회 키(`trial_id` 또는 sim 경로 ID). **정답 좌표는 넣지 않는다**(판정기·위치 엔진 비노출) |

---

## 4. 동작 상세

### 4.1 TimeAligner

#### 4.1.1 모델

`t_server_ms = t_device_ms × (1 + ρ) + θ + d`, `d ≥ 0`(노드 큐 + 배치 간격 + 네트워크·릴레이 지연), `θ` = 부팅별 오프셋, `ρ` = 드리프트(무차원, ppm 표기).
`d` 의 최솟값 `d_min` 은 알 수 없으므로 추정 오프셋은 `θ + d_min` 이다. 즉 **모든 노드 시각이 각자의 최소 전송 지연만큼 늦게** 놓인다(체계 편향, 노드마다 다를 수 있음). 이 편향은 보정하지 않고 `t_quality` 와 manifest 에 "최소 지연 가정"으로 명시한다.
참고: ESP-IDF 고해상도 타이머 편차는 ±10 ppm 미만으로 문서화돼 있다 → 동기화 없이 1시간 최대 약 ±36 ms(`knowledge/transport_timesync.md` §2, 출처 수치에서 유도). 이는 문서값이며 이 연구실 측정값이 아니다.

#### 4.1.2 정상 흐름 (이벤트 1건, `t_server_ms` 순서로 도착)

1. `boot_epoch` 결정(§4.1.4). 새 epoch 면 `ClockState` 새로 만들고 `warming`.
2. 표본 추가: `kind ∈ time_align.sample_kinds`(기본 후보 `obs`, `hb`)이고 `t_device_ms` 가 있으면 `(t_device_ms, t_server_ms)` 를 고리 버퍼에 넣고 `t_server_ms − window_ms` 보다 오래된 표본을 버림.
3. 오프셋 갱신(선택한 추정기, §4.1.3).
4. 상태 전이: `warming` → `locked` 는 `n_samples ≥ min_samples` **그리고** `t_server_ms − first_t_server_ms ≥ warmup_ms`. `locked` → `holdover` 는 `age_ms > holdover_after_ms`(표본 없음). 표본이 다시 오면 `locked`.
5. `t_event_ms = round(t_device_ms × (1 + ρ̂) + θ̂)`(드리프트 끔이면 `ρ̂ = 0`).
6. 미래 방지: `t_event_ms > t_server_ms + max_future_ms` 이면 `t_event_ms = t_server_ms`, `flags += clamped_future`.
7. `AlignedEvent` 발행.

`warming` 동안 처리 방법은 `time_align.warming_policy`: `emit`(그때까지 추정으로 붙이고 `state=warming` 표시) / `hold`(표본 `min_samples` 까지 버퍼 후 한꺼번에 붙임, 버퍼 상한 `hold_max_ms` 넘으면 `emit`). 어느 쪽이든 결정적.

#### 4.1.3 추정기 후보 (플러그인, 같은 인터페이스 `update(sample) → (θ̂, ρ̂?)`)

| ID | 방법 | 장점 | 단점 |
|---|---|---|---|
| `offset_min` | 추정 창 안 `min(t_server_ms − t_device_ms)` | 단순, 지연 변동·배치·릴레이 버퍼를 걸러 냄 | 드리프트 무시 → 창이 길면 누적, 창이 짧으면 최소 지연 표본을 놓침 |
| `offset_min_drift` | 추정 창 안 하한 포락선(lower envelope)에 직선 적합: 볼록 껍질 하단 중 창 끝 시각에서 유효한 변으로 `θ, ρ` | 드리프트 동시 추정 | 표본이 적으면 기울기 불안정 → `max_abs_ppm` 넘으면 `ρ̂ = 0` 으로 되돌리고 `flags += drift_rejected` |
| `offset_quantile` | 추정 창 안 `(t_server_ms − t_device_ms)` 의 q 분위수 | 드문 비정상 짧은 지연(시계 이상)에 강건 | 편향이 `d` 의 q 분위수로 커짐 |
| `rx_fallback` | `t_event_ms = t_server_ms` (G-06 방식이 아님) | 비교 기준선, 진단용 | 지연이 그대로 오차 |

어느 추정기를 기본으로 할지는 §9 U-01. 인터페이스는 같으므로 재분석 때 설정만 바꿔 비교한다(ING-FR-11).

#### 4.1.4 재부팅 감지

| 우선 | 조건 | 처리 |
|---|---|---|
| 1 | `boot_id` 가 이전과 다름 | 새 epoch, `ClockStateEvent(reason=boot_id_change)` |
| 2 | `kind=hello` 수신 | 새 epoch(`boot_id` 없을 때) |
| 3 | `t_device_ms < last_t_device_ms − backstep_tolerance_ms` | 새 epoch, `flags += reboot_inferred`. 단 `t_device_ms` 가 정수 상한 근처에서 작은 값으로 돌아갔고 `t_server_ms` 경과와 맞으면 `wrap_inferred` 로 보고 같은 epoch 에서 펼침(unwrap). 상한 비트 수는 `time_align.t_device_wrap_bits` |
| 4 | `seq` 가 작은 값으로 리셋(`seq < last_seq` 이고 `boot_id` 없음) | 3과 함께 판단(둘 중 하나면 새 epoch) |

- 새 epoch 시작 시 그 노드 이전 epoch 의 미발행 버퍼는 이전 추정으로 발행 후 닫는다.
- 재부팅 직후 노드는 `warming` → 생존 판정에서 `t_quality_state=warming` 으로 표시(§4.3).
- 펌웨어에 `boot_id`·`seq` 가 없으면(현재 펌웨어) 3·2 로만 감지 → 짧은 재부팅 중 `t_device_ms` 가 이전보다 커진 경우(이전 부팅이 매우 짧았던 경우)는 놓칠 수 있다. `offset_jump` 검사로 보완: 새 표본의 `t_server_ms − t_device_ms` 가 현재 `θ̂` 보다 `offset_jump_ms` 이상 크면 `flags += offset_jump` 기록, `reboot_on_offset_jump=true` 면 새 epoch.

#### 4.1.5 불변성·결정성

- `t_event_ms` 는 **인과적**(그 이벤트까지 도착한 표본만 사용)으로 정하고 이후 바꾸지 않는다. 그래서 실시간과 재생 결과가 같다(입력 순서 = 기록된 `t_server_ms` 순서, 동률은 `(observer_id, boot_epoch, seq 또는 도착 순번)`).
- 오프셋이 낮아져(더 짧은 지연 표본) 같은 노드의 다음 이벤트가 앞 이벤트보다 이른 시각을 받을 수 있다. 강제로 단조화하지 않는다(창 배정은 순서와 무관, 확정된 창이면 `late`).
- 사후(비인과) 재정렬 모드 제공 여부는 §9 U-02.

### 4.2 Windower

#### 4.2.1 창 배정

- 창 길이 `W = window.length_ms`, 간격 `H = window.hop_ms`(`H = W` 이면 고정 창, `H < W` 면 겹치는 슬라이딩). 원점 `window.origin_ms`(기본 후보: 세션 시작 시각 또는 0).
- 이벤트 시각 `t` 는 `t_start ≤ t < t_start + W` 인 모든 창에 들어간다(`H < W` 이면 여러 창).
- 창 상태: `open`(이벤트 받음) → `closed`(확정, `WindowSummary` 발행) — 되돌리지 않는다.

#### 4.2.2 워터마크

```
node_progress[o] = 노드 o 의 live 이벤트(obs·hb) 중 최대 t_event_ms   (현재 epoch 기준)
WM = min_{o ∈ LiveSet} node_progress[o] − L          (L = window.allowed_lateness_ms)
창 확정 조건: t_end ≤ WM
```

- `LiveSet` = 설정된 observer 중 **처리 시각 기준** `stale` 아님(마지막 `t_server_ms` 가 `now − stale_after_ms` 이후). `now` 는 `Clock` 포트 값(재생 시 `FakeClock` = 현재 처리 중인 이벤트의 `t_server_ms`). 탈락·stale 노드는 빠진다(ING-NFR-04).
- WM 은 단조 증가만 한다(`WM = max(WM_prev, 계산값)`). 노드가 LiveSet 에 복귀해 계산값이 내려가도 이미 확정한 창은 그대로이고, 그 노드의 늦은 이벤트는 `late`.
- hb 도 `node_progress` 를 밀어 준다 → 대상 신호가 없어도 창이 확정된다.
- `LiveSet` 이 비면(전 노드 stale) `window.idle_advance.enabled` 일 때 `WM = now − idle_advance.after_ms` 로 진행, `finalize_reason=idle_advance`. 꺼져 있으면 창은 멈추고 `end_of_stream` 에서 모두 확정.
- 스트림 종료(재생 끝, 세션 종료): 열린 창 전부 `end_of_stream` 으로 확정.

#### 4.2.3 확정 처리

1. 창의 이벤트로 `sensors[]`(§4.3), `tokens[]`(§3.4) 계산. `per_sensor` 는 `observer_id` 오름차순, `tokens` 는 `(modality, device_token)` 오름차순(결정성).
2. `TrialLinker` 로 `trial` 부착(§4.6).
3. `WindowSummary` 발행 → `WindowDecider` → `Detection` 발행. 둘 다 Recorder/Store 로.

#### 4.2.4 늦은 이벤트

- `t_event_ms` 가 속할 창이 모두 `closed` 면 늦은 이벤트: 원본 저장은 이미 수집 단계에서 끝났고, 여기서는 창에 넣지 않고 `late` 로 센다(세션 누계 + 노드별 + 원래 창 ID별). 확정된 `WindowSummary` 는 수정하지 않는다.
- 늦은 이벤트도 TimeAligner 표본으로는 쓴다(오프셋 추정에 유효).
- 재분석에서 늦은 이벤트를 포함할지는 `window.late_policy`: `count_only`(실시간과 동일) / `revise`(수정판 `WindowSummary{revision=n}` 발행). `revise` 채택 여부는 §9 U-05.

#### 4.2.5 경계 · 오류

| 경우 | 처리 |
|---|---|
| `t_event_ms` 가 WM − 아주 먼 과거(`t_event_ms < WM − max_past_ms`) | 늦은 이벤트와 같게 처리 + `flags` `far_past`(시계 이상 의심) 계수 |
| `t_event_ms` 가 `now + max_future_ms` 초과 | 정렬 단계에서 이미 clamp. 그래도 오면 거부·계수 |
| 열린 창 수가 `max_open_windows` 초과 | 가장 오래된 창을 강제 확정(`finalize_reason=overflow`), 경고 계수 |
| 설정에 없는 `observer_id` | 수집 단계에서 거부(계약). 여기 오면 오류 계수 후 폐기 |

### 4.3 창 안의 센서 생존 판정 (이벤트 시각 기준)

결정성을 위해 창 내용의 생존 판정은 **이벤트 시각**으로 한다(처리 시각은 워터마크의 LiveSet 에만 사용).

- 노드 o 의 "생존 근거 시각" 집합 = o 의 obs·hb·status 이벤트 `t_event_ms`(현재 epoch).
- `live(o, 창) = true` ⇔ `[t_start − stale_after_ms, t_end)` 안에 o 의 이벤트가 하나 이상 있고, 그 구간에 `status=offline`(MQTT Will 등) 이후 복귀 이벤트 없이 끝나지 않음.
- `state`: 마지막 이벤트가 `t_end − stale_after_ms` 이후 → `online`; `t_end − offline_after_ms` 이후 → `stale`; 그 이전 또는 offline status → `offline`; 이벤트 한 번도 없음 → `unknown`. `live = (state == online)`.
- `coverage` = 창 안에서 live 였던 시간 비율. 재부팅 감지 시각부터 새 epoch 첫 이벤트까지는 live 아님.
- `t_quality_state = warming` 인 노드의 관측을 위치 계산에 쓸지는 `liveness.use_warming_sensors`(bool, §9 U-07).
- 위치 엔진의 `insufficient_sensors` 판정 기준은 `05_localization.md` §4.1 규정을 따른다(현행: `live=true` 이고 `n_obs ≥ min_obs_per_sensor` 인 사용 가능 센서 수, LOC-FR-04). live 센서 수 기준으로 바꿀지는 05 §9 미결정. `live=true, n_obs=0` 은 "대상 미수신"으로 결측(`live=false`/`unknown`)과 구분해 전달한다(§6).

### 4.4 탐지 규칙 엔진

#### 4.4.1 관측 일치 의미 (기존 `tools/aiglass/detector.py` `rule_matches` 와 같은 의미)

- `when` 안의 모든 필드 AND, 같은 그룹·전체 규칙 목록은 OR.
- `modality` 는 문자열 동일 비교. 그 밖 필드는 허용값 목록과 관측값 집합(`;` 로 나눔, 앞뒤 공백 제거, 대문자화)의 **교집합이 비지 않으면** 일치. 관측에 필드가 비어 있으면 불일치.
- 제외 규칙: 하나라도 일치하면 그 관측의 양성 일치는 모두 무효(`matched_rule_ids = []`).
- 결과 `matched_rule_ids` = 일치한 양성 규칙 ID 전부(정렬). 그룹 ID 는 내부 계산에만.
- Wi-Fi 특징(`wifi_frame_subtype`, `wifi_oui`, `wifi_ie_signature`, `wifi_mac_randomized`)과 BLE 특징(`ble_company_id`, `ble_service_uuids`, `ble_name_pattern`, `ble_pdu_type`)을 같은 방식으로 다룬다. `rssi_dbm` 은 필드 규칙이 아니라 창 조건(§4.4.3).

#### 4.4.2 제3자 관측 제외 (Recorder 뒤, G-16 · X-04 결정 2026-10-19)

- 순서: Privacy gate(금지 필드 검사·토큰화, G1–G6) → Recorder(원시 JSONL) → **제3자 제외 단계**(`ObservationMatcher` 호출) → TimeAligner·Windower. 원시 JSONL 에는 G1–G6 을 통과한(이미 토큰화된) 최소 필드만 남는다. 보존 기한은 미결정(§9 U-10).
- `matched_rule_ids` 가 비면 관측을 **분석·표시에서 제외**하고 `(observer_id, modality, 사유=third_party)` 별 건수를 센다. 이 건수는 창의 `counts.n_third_party_excluded` 로도 전달(정렬된 시각이 필요하면 제외 단계가 TimeAligner 이후에 계수 — 순서는 §6 계약).
- hb·status·hello 는 규칙과 무관하게 통과.
- 결과: Windower·파생 결과·API 에는 일치 관측만 존재. 원시 기록에는 제외 전 관측이 남으므로 **규칙을 바꿔 재분석하면 다시 판정할 수 있다**(같은 원시 기록 + 새 `rule_set_hash`).

#### 4.4.3 창 판정 (`WindowDecider`)

모달리티별로 따로 계산한 뒤 결합한다(G-10: 따로 + 결합 모두).

1. 후보 = `tokens[]` 중 `modality = m` 인 것. 각 후보에서 `rssi_dbm < detection.window.min_rssi_dbm` 인 관측은 일치 수에서 뺀다(`rssi_dbm` 없는 관측은 유지 — 기존 의미 유지).
2. 후보 조건: 일치 관측 수 ≥ `min_matching_observations` **그리고** 일치 관측을 낸 live 센서 수 ≥ `min_sensors_matched`. `t_decision_ms` = 조건을 처음 만족시킨 관측의 `t_event_ms`(시각순 누적).
3. 조건을 만족한 후보가 0 → 그 모달리티 `none`. 1 → 그 토큰. 2 이상 → §4.4.4.
4. 결합: `detection.fusion_mode`
   - `separate`: 모달리티마다 `Detection` 1건(`members` 1개).
   - `fused`: 한 창에 `Detection` 1건. 어느 모달리티든 후보가 있으면 `glasses`, `members` = 모달리티별 선택 토큰(BLE 1 + Wi-Fi 1 가능). 단일 대상 가정(G-08)이므로 BLE 토큰과 Wi-Fi 토큰을 같은 안경으로 묶는 근거는 **가정뿐**이며 `Detection.flags += pairing_by_assumption` 을 남긴다.
   - `both`: 위 둘을 모두 발행(`fusion` 필드로 구분).
5. live 센서 수 < `min_live_sensors` 이면 `status=insufficient_sensors`(`class` 는 판정 결과대로 두되 위치 단계로 넘기지 않음 — 위치 엔진의 센서 수 검사(05 §4.1)와 이중이지만 의도적. 이 검사는 live 센서 수 기준이고 위치 엔진 기준과 다를 수 있다).

#### 4.4.4 단일 대상 가정 — 후보가 2개 이상일 때

G-08 결정으로 구역 안 안경은 최대 1대다. 그래도 한 창·한 모달리티에 조건을 만족한 토큰이 둘 이상 생길 수 있다. 원인 후보: (i) 주소 회전(같은 안경의 이전·새 토큰이 한 창에 걸침), (ii) 실험 조건 위반(두 번째 안경 또는 같은 특징을 내는 다른 기기), (iii) 규칙 오탐. 이 중 무엇인지는 창 안에서 구분할 수 없고, 구분하려고 토큰을 지문으로 잇지 않는다(DET-FR-07).

`detection.multi_candidate_policy` (선택은 §9 U-08):

| 값 | 처리 | 장점 | 단점 |
|---|---|---|---|
| `select_strongest` | 순서 키로 1개 선택: 일치 수 내림 → 일치 센서 수 내림 → 최대 RSSI 중앙값 내림 → 토큰 사전순 | 회전(i) 때 위치를 계속 냄, 결정적 | (ii)(iii) 때 틀린 신호원 위치를 낼 수 있음 |
| `ambiguous_skip` | `status=multi_candidate`, `class=glasses`, 위치 단계로 넘기지 않음 | 가정 위반 시 잘못된 위치 없음 | 회전 창마다 위치 결측 |
| `merge` | 후보 전부를 한 대상으로 합침(센서별 관측 합쳐 통계 재계산) | 회전(i)에서 표본 손실 없음 | (ii) 때 두 신호원 RSSI 가 섞여 위치 왜곡 |

공통: `candidates_dropped`(수만), 창별 `multi_candidate` 횟수를 시행·세션 품질 지표로 집계해 **가정 위반 감시**에 쓴다. 토큰 값 목록은 결과에 남기지 않는다(선택된 `members` 만).

### 4.5 처리 순서 · 결정성

- 단일 입력 순서: `t_server_ms` 오름차순(동률 규칙 §4.1.5). 모든 모듈은 `Clock` 외 시각을 읽지 않는다(ARC-FR-07).
- 집합·맵 출력은 정렬. 부동소수 통계는 정해진 순서로 누적(시각순, 동률은 도착 순번). 난수 없음.
- 세 가지 프로세스 구조(G-03: 단일 프로세스+메모리 큐 / 어댑터 별도 프로세스 / MQTT 내부 버스) 모두에서 이 모듈들은 **하나의 순서화된 입력 스트림**만 가정한다. 여러 프로세스면 정렬기 앞에서 `t_server_ms` 순으로 합치는 병합 단계가 필요(수집 문서 계약).

### 4.6 시행(trial) 연결

- 시행 경계 이벤트 `TrialMark{kind: trial_start|trial_end, trial_id, t_server_ms, source}` 를 입력 스트림의 한 종류로 받는다. 원천 후보: 운영자 API(세션 시작/종료·격자점 기록, `ingest_server_ui.md` §8) → `Clock` 시각, 시뮬레이터 정답 파일의 시행 구간, `trials.csv` `started_at` + 시행 길이(csv-import). 원천 선택은 §9 U-11.
- `t_server_ms` 는 서버 시각이므로 `t_event_ms` 와 같은 시간축(정렬 후). `t_rel_s = (t_event_ms − t_trial_start)/1000` — 기존 `observations.csv` 의 `t_rel_s` 와 같은 의미(`data/README.md`).
- 창 배정: `[t_start, t_end) ⊆ [t_trial_start, t_trial_end)` → `coverage=full`; 겹치기만 → `partial_*`; 안 겹침 → `trial=null`(실시간 표시엔 쓰되 평가 제외). 평가 포함 여부는 `trial.partial_window_policy`(`exclude` / `include`, §9 U-12).
- 시행 끝 마크가 늦게 오면: 시행 끝 이전 창은 이미 `trial` 이 붙어 있음. 끝 마크는 이후 창에만 영향. 시작 마크가 늦게 와서 이미 확정된 창이 시행에 속해야 했던 경우 → 그 창은 `trial=null` 로 남고 `trial_mark_late` 계수(재분석에서는 마크가 원래 시각 순서로 재생되므로 해소).
- 정답 연결: 창에는 `truth_ref` 만. 평가기가 `GroundTruthSource` 에서 (시행 → 격자점 좌표) 또는 (sim 경로 → 창 중간 시각 좌표)를 조회. 판정기·위치 엔진은 정답을 받지 않는다(`simulation_replay.md` §3).
- 시행 단위 탐지 지표(DET-FR-06) 산출 규칙: 시행의 `pred_present` = `full` 창 중 `class=glasses` 가 하나라도 있음; `decision_time_s` = 첫 그런 창의 `evidence.t_decision_ms` − `t_trial_start`; 음성·대조 시행도 같은 규칙. 기존 `detector.window_s`(시행 시작부터의 판정 구간)는 새 `window.length_ms` 와 의미가 다르므로 새 키 이름을 쓴다.

---

## 5. 설정 키 (JSON)

값 `"실측 후"` = 측정 전 비워 둠(설정 검증은 미설정 시 실행 거부, 시뮬레이터 시나리오는 자체 값을 "가정값"으로 명시해 사용). `"선택"` = §9 미결정, 실행 시 반드시 지정.

```json
{
  "time_align": {
    "method": "선택: offset_min | offset_min_drift | offset_quantile | rx_fallback",
    "sample_kinds": "선택: [\"obs\",\"hb\"] 등",
    "estimator": {
      "window_ms": "실측 후",
      "min_samples": "실측 후",
      "warmup_ms": "실측 후",
      "quantile": "실측 후 (offset_quantile 일 때만)",
      "drift": { "max_abs_ppm": "실측 후", "min_span_ms": "실측 후" }
    },
    "warming_policy": "선택: emit | hold",
    "hold_max_ms": "실측 후",
    "holdover_after_ms": "실측 후",
    "max_future_ms": "실측 후",
    "reboot": {
      "backstep_tolerance_ms": "실측 후",
      "offset_jump_ms": "실측 후",
      "reboot_on_offset_jump": "선택: true | false",
      "t_device_wrap_bits": "펌웨어 확인 후"
    }
  },
  "window": {
    "length_ms": "실측 후",
    "hop_ms": "실측 후 (= length_ms 이면 고정 창)",
    "origin_ms": "선택: session_start | 0",
    "allowed_lateness_ms": "실측 후",
    "max_past_ms": "실측 후",
    "max_open_windows": "실측 후",
    "idle_advance": { "enabled": "선택", "after_ms": "실측 후" },
    "late_policy": "선택: count_only | revise",
    "summary": { "stats": "선택: [mean_dbm, median_dbm, max_dbm, min_dbm, std_db, mean_power_dbm] 부분집합", "per_channel": "선택: true | false" }
  },
  "liveness": {
    "stale_after_ms": "실측 후",
    "offline_after_ms": "실측 후",
    "use_warming_sensors": "선택: true | false"
  },
  "detection": {
    "rule_set": {
      "rule_set_version": "사람이 지정",
      "groups": [ { "group_id": "G-1", "rules": [ { "rule_id": "R-001", "when": { "modality": "ble", "ble_company_id": ["0xFFFF"] } } ] } ],
      "exclusions": []
    },
    "window": {
      "min_rssi_dbm": "실측 후 (null = 사용 안 함)",
      "min_matching_observations": "실측 후",
      "min_sensors_matched": "실측 후",
      "min_live_sensors": "실측 후"
    },
    "fusion_mode": "선택: separate | fused | both",
    "multi_candidate_policy": "선택: select_strongest | ambiguous_skip | merge"
  },
  "trial": {
    "mark_source": "선택: api | sim_truth | trials_csv",
    "partial_window_policy": "선택: exclude | include"
  }
}
```

- 위 예시의 `0xFFFF` 규칙은 **시뮬레이터·시험 전용 예약값**이다. 실측 규칙은 EXP-001 귀속 결과에서만 채운다.
- 모든 키는 manifest 의 `config_hash` 에 포함. `rule_set_hash` 는 별도로도 기록.

---

## 6. 다른 구성요소와의 계약

| 상대 | 방향 | 계약 |
|---|---|---|
| 수집(Decode·Privacy gate, C07/C08) | → 이 문서 | §3.1 필드 보장. 중복 제거 완료, `t_server_ms` 오름차순 단일 스트림(여러 프로세스면 병합 후), 설정에 있는 `observer_id` 만, 금지 필드·MAC 형태 값 없음, 비일치 obs 없음(Recorder 뒤 제3자 제외 단계가 이 문서의 `ObservationMatcher`(같은 `rule_set_hash`)로 걸러 냄, §4.4.2) |
| 수집 → 센서 상태(운영 표시) | 공유 | 처리 시각 기준 상태는 수집 쪽, 창 안 판정은 §4.3. 두 판정이 다를 수 있음을 대시보드에 구분 표시 |
| Recorder / Store(C09/C15, JSONL+SQLite, G-04) | 이 문서 → | `AlignedEvent`, `ClockStateEvent`, `WindowSummary`, `Detection`, 늦은 이벤트·제3자 제외 계수를 파생 데이터로 기록(`group_id` 는 기록하지 않음, X-03). 원본(정렬 전)은 수집 쪽이 변경 없이 보관 |
| Localization(C13) | 이 문서 → | `Detection.status=detected` 인 창에 대해 `LocalizationInput`(= `05_localization.md` §3.1 `LocInput`, X-02 반영): 창 정보, `target_key`(→ 05 `target_ref`), modality 또는 fused, `per_sensor[]`(관측 있는 센서: observer_id, modality, n_obs, rssi(`RssiStats`), per_channel?), **`sensor_states[]`**(설정의 모든 observer 1행 = §3.4 `SensorWindowState`: `live`, `state`, `coverage`, `seq_gaps`, `n_drop_delta`, `reboot_in_window`, `t_quality_state`, `n_obs_matched`. 관측 0건이지만 살아 있는 센서 행 포함 → "살아 있는데 못 들음"과 "센서 없음/죽음"을 구분), **`group_id`**(같은 안경의 BLE·Wi-Fi 를 잇는 규칙 그룹 ID, 결합 모드용, **내부 전달 전용** — Recorder·Store·API·화면에 기록·노출하지 않음, 재분석 때는 같은 `rule_set_hash` 로 다시 계산, X-03). 제3자 토큰은 전달되지 않음(PRV-FR-04) |
| Evaluation(C14) | 이 문서 → | `TrialLink`(`trial_id`, `coverage`, `truth_ref`), 시행 단위 `pred_present`·`decision_time_s`, `multi_candidate`·`late`·`insufficient_sensors` 계수 |
| GroundTruthSource | 평가기만 사용 | 이 문서 모듈은 정답을 읽지 않는다 |
| API / 대시보드(C16) | 이 문서 → | 노출: `class`(`glasses`/`none`), `status`, 센서 `live/state/coverage`, 정렬 상태·오프셋·`spread_ms`, late 비율, 창 확정 지연(`now − t_end`). **비노출**: `group_id`(X-03: 탐지→위치 내부 전달만). `rule_id` 노출 범위는 §9 U-09 |
| Simulator / Replay(C01/C02) | → 이 문서 | 시계 오프셋·드리프트·재부팅·되돌아감·지연·역순·중복·센서 탈락 주입 결과를 같은 §3.1 형식으로. `synthetic` 표시 승계 |
| Clock(C18) | → 이 문서 | `now()` 만. 재생 시 `FakeClock` |

---

## 7. 테스트 케이스 (하드웨어 없이, `FakeClock` + 고정 입력)

시각은 ms. 기본 설정(시험 전용 값, 측정값 아님): `W=H=1000`, `origin=0`, `L=200`, `stale_after=3000`, `offline_after=10000`, `min_samples=1`, `warmup=0`, `max_future=0`, `min_matching=1`, `min_sensors_matched=1`, `min_live_sensors=1`, 규칙 `R-001: {modality: ble, ble_company_id: [0xFFFF]}`.

| # | 입력 | 기대 결과 |
|---|---|---|
| T01 오프셋 최솟값 | 노드 A(boot b1) `(t_device_ms, t_server_ms)` = (1000, 5050), (2000, 6030), (3000, 7100), `offset_min` | `t_event_ms` = 5050, 6030, 7030; 세 번째 `offset_ms=4030`, `spread_ms` = 중앙값(4030,4050,4100)=4050 − 4030 = 20 |
| T02 인과성·불변 | T01 뒤 (4000, 8000) 추가 | 앞 세 이벤트 `t_event_ms` 변화 없음, 네 번째 8000 |
| T03 미래 clamp | `drift` 외삽으로 `t_device_ms×(1+ρ̂)+θ̂ = t_server_ms + 5` | `t_event_ms = t_server_ms`, `flags ∋ clamped_future` |
| T04 boot_id 재부팅 | A: b1 (5000, 9000) 후 b2 (100, 9200) | b2 새 epoch, `state=warming`(min_samples=2 설정 시), `ClockStateEvent(reason=boot_id_change)`, b2 `t_event_ms=9200` |
| T05 boot_id 없는 재부팅 | `t_device_ms` 900000 → 1200, `backstep_tolerance=1000` | 새 epoch `A#2`, `flags ∋ reboot_inferred` |
| T06 되돌아감 펼침 | `t_device_wrap_bits=32`, `t_device_ms` = 2^32−500 → 300, `t_server_ms` 차 800 | 같은 epoch, unwrap 후 `t_event_ms` 연속, `flags ∋ wrap_inferred` |
| T07 드리프트(합성) | 지연 고정 50, 기기 시계 +100 ppm 합성, 600 s 표본, `offset_min_drift` | 추정 `ρ̂` 가 +100 ppm 에 대해 합성 데이터 기준 정확(정수 반올림 오차 이내), 모든 `t_event_ms = t_server_ms`. 결과에 "합성" 표시 |
| T08 드리프트 거부 | 표본 2개로 기울기 ±1e5 ppm, `max_abs_ppm=1000` | `ρ̂=0`, `flags ∋ drift_rejected` |
| T09 워터마크 | A 진행 10000, B 진행 9400, 둘 다 live | `WM=9200`; 창 [8000,9000) 확정, [9000,10000) 열림 |
| T10 stale 제외 | B 마지막 `t_server_ms` 3000, `now=10000` | LiveSet={A}, `WM=A진행−200`, 창 확정이 멈추지 않음 |
| T11 늦은 이벤트 | WM=9200 이후 A obs `t_event_ms=8500` 도착 | [8000,9000) 수정 없음, `late=1`(창 8 귀속), 오프셋 표본으로는 사용 |
| T12 idle advance | 전 노드 stale, `idle_advance.after_ms=5000`, `now=20000` | WM=15000, `finalize_reason=idle_advance` |
| T13 hb 만으로 확정 | 일치 obs 0, hb 만 | 창 확정, `tokens=[]`, `Detection.class=none`, `sensors[].live=true, n_obs_matched=0` |
| T14 생존 상태 | 창 [10000,11000), C 마지막 이벤트 6000 | C `state=stale`(11000−3000 > 6000 ≥ 11000−10000), `live=false` |
| T15 재부팅 coverage | A 재부팅 감지 10400, 새 epoch 첫 이벤트 10700 | 창 [10000,11000) A `coverage=0.7`, `reboot_in_window=true` |
| T16 규칙 의미 | obs `ble_service_uuids="fff0; 180A"`, 규칙 `{ble_service_uuids:["FFF0"]}` | 일치(대소문자·공백·`;` 교집합) |
| T17 필드 없음 | obs `ble_company_id` 빈 값, 규칙에 그 필드 | 불일치 |
| T18 제외 우선 | 양성 R-001 일치 + 제외 X-001 일치 | `matched_rule_ids=[]` → 분석 제외, `third_party` 계수 +1 |
| T19 알 수 없는 규칙 필드 | `when: {mac: ...}` | 설정 검증 오류(실행 거부) |
| T20 제3자 제외 | 비일치 obs 10건 + 일치 2건 | 원시 JSONL 12건(토큰화 최소 필드), Windower 입력 2건, `n_third_party_excluded=10`, 창·파생 결과·API 어디에도 비일치 토큰 없음. 비일치 10건을 일치시키는 규칙으로 바꿔 같은 원시 기록을 재분석하면 Windower 입력 12건 |
| T21 RSSI 하한 | 일치 obs RSSI −80, −60, 없음; `min_rssi=−70`, `min_matching=2` | 일치 수 2(−60, 없음) → `detected` |
| T22 다중 후보 | BLE 토큰 t1(5건, 센서 3), t2(5건, 센서 2) | `select_strongest`→t1, `candidates_dropped=1`; `ambiguous_skip`→`multi_candidate`, 위치 단계 미전달; `merge`→members [t1,t2], 통계 합산 |
| T23 동률 결정성 | t1·t2 모든 키 동률 | 사전순 앞 토큰 선택, 반복 실행 동일 |
| T24 결합 | 같은 창 BLE t1, Wi-Fi w1 각 조건 만족, `fused` | `Detection` 1건, members [ble:t1, wifi:w1], `flags ∋ pairing_by_assumption` |
| T25 그룹 비노출 | 규칙 그룹 `G-1` 일치 | `LocalizationInput.group_id=G-1`(내부 전달), `Detection`·`WindowSummary`·`LocationEstimate`·Recorder 파생 기록·API 응답 JSON 어디에도 `G-1` 문자열 없음(X-03) |
| T26 시행 연결 | 시행 10500–15200, W=1000 | [11000,12000)…[14000,15000) `full`, [10000,11000) `partial_start`, [15000,16000) `partial_end` |
| T27 시행 지표 | 시행 내 첫 `glasses` 창 evidence `t_decision=11350` | `pred_present=true`, `decision_time_s=0.85` |
| T28 결정성 | 같은 기록 JSONL 을 두 번 재생(+ 셔플 없음) | `WindowSummary`·`Detection` 직렬화 SHA-256 동일 |
| T29 개인정보 회귀 | T01–T28 모든 출력 | MAC 형태 값·금지 키 없음(기존 `MAC_RE`·`FORBIDDEN_COLUMNS` 재사용) |
| T30 합성 표시 | `synthetic` 입력 1건 섞인 창 | `WindowSummary.synthetic=synthetic` |

---

## 8. 완료 기준

1. §7 T01–T30 이 하드웨어·네트워크 없이 `make test`(또는 새 저장소의 동등 진입점)로 통과.
2. 시뮬레이터 시나리오(시계 오프셋·드리프트·재부팅·지연·역순·센서 탈락 주입)를 끝까지 돌려 창 확정이 멈추지 않고, 모든 창이 `sensors[]` 전체 행을 가짐. 결과에 합성 표시.
3. 같은 입력·설정 재생 결과가 바이트 단위로 같음(T28).
4. manifest 에 `align_method`, 추정기 설정, `W/H/L`, `rule_set_hash`, `config_hash`, 다중 후보 정책, 결합 모드 기록.
5. 설정 검증: "실측 후"/"선택" 키 미지정 시 실행 거부, 규칙 화이트리스트 밖 필드 거부.
6. `LocalizationInput` 확장(`sensor_states[]`, 관측 0 센서 행, 내부 전용 `group_id`)이 `05_localization.md` §3.1·§6 과 일치(X-02·X-03 반영 2026-10-19).
7. §9 항목은 결정 전까지 설정 선택지로 모두 동작(구현이 한 선택지에 묶이지 않음).

---

## 9. 미결정

| ID | 사항 | 선택지 · 장단점 | 비고 |
|---|---|---|---|
| U-01 | 오프셋 추정기 기본값 | `offset_min`(단순, 드리프트 무시) / `offset_min_drift`(드리프트 추정, 표본 부족 시 불안정) / `offset_quantile`(이상치 강건, 편향 큼) | 제안: 모두 구현, 기본은 지연 분포 실측 후 |
| U-02 | 재분석 시 사후(비인과) 정렬 허용 | 허용(전체 표본으로 더 좋은 추정) / 금지(실시간=재분석 동일 코드 원칙 유지) | ING-FR-11 과 충돌 가능 |
| U-03 | `t_relay_ms`·`t_device_utc_ms` 활용 | 무시 / 릴레이 구간 지연 분리용 / SNTP 있는 노드는 우선 사용 | G-06 범위 해석 필요 |
| U-04 | 창 정책 | 고정(H=W) / 슬라이딩(H<W) / 이벤트 수 기반 | `architecture.md` D-07, 값은 G-17 |
| U-05 | 늦은 이벤트 정책 | `count_only`(단순·불변) / `revise`(재분석 정확, 결과 판 관리 필요) | |
| U-06 | 워터마크 정지 시 진행 | `idle_advance` 사용 / 미사용(종료 때 일괄 확정) | 실시간 표시와 정확성 교환 |
| U-07 | warming 센서 관측 사용 | 사용(데이터 많음) / 제외(시각 오차 위험) | |
| U-08 | 다중 후보 정책 | `select_strongest` / `ambiguous_skip` / `merge`(§4.4.4) | 제안: 주소 회전 실측(EXP-001) 후 결정 |
| U-09 | `rule_id` 노출 범위 | 결과 파일만 / API·대시보드까지 | 불투명 ID 라도 설정과 대조하면 대상 그룹 추정 가능 |
| U-10 | 제3자 관측 원시 기록 보존 기한 | 기한 후 파기 / 실험 종료 시 파기 / 기간 미정 보관 | X-04 결정(Recorder 뒤 분석 제외, 재분석 가능)으로 기존 "폐기 전 규칙 변경 대비" 항목 대체. 기한은 decisions.md X-04 미결정 |
| U-11 | 시행 경계 원천 | API 마크 / sim 정답 / `trials.csv` | 실측은 API 마크가 유일할 수 있음 |
| U-12 | 경계 걸친 창 | 평가 제외 / 포함 | |
| U-13 | 판정 단위 | 창 조건(현 설계, `min_matching=1` 이면 관측 단위와 같음) / 관측 단위 별도 출력 | G-16 미결정 하위 항목 |
| U-14 | 펌웨어 봉투 `boot_id`·`seq` | 추가(재부팅·유실 판정 강함) / 없음(§4.1.4 추론만) | G-16 미결정 하위 항목 |
| U-15 | 결합 시 BLE·Wi-Fi 짝짓기 근거 | 단일 대상 가정만(현 설계) / 공존 시간·RSSI 상관 등 추가 근거 | 추가 근거는 지문 연결에 가까워 DET-FR-07 검토 필요 |
| U-16 | 수치 값 | 창 W·H·L, stale/offline, 추정 창·표본 수, 최소 일치·센서 수, RSSI 하한 | G-17 실측 후 |

---

## 10. 참고

- 저장소: `docs/decisions.md`(G-03·G-04·G-06·G-07·G-08·G-10·G-14·G-16·G-17), `docs/planning/ingest_server_ui.md` §3–§5·§7, `docs/planning/architecture.md` §4·§5, `docs/planning/detection_privacy_quality.md` §1·§2·§6, `docs/planning/localization.md` §2, `docs/planning/simulation_replay.md` §2·§3, `data/README.md`, `firmware/README.md`(`hb`·`t_dev_ms` — 현행 펌웨어 이름, 새 이름 `t_device_ms` 로 변경 예정(펌웨어 수정 필요, 미구현)), `tools/aiglass/detector.py`(`rule_matches`, `predict_trial`), `tools/aiglass/schema.py`(`FORBIDDEN_COLUMNS`, `MAC_RE`).
- 근거 노트: `knowledge/transport_timesync.md` §2(ESP-IDF 시계 편차·SNTP, RFC 5905), §3(Apache Flink 워터마크·허용 지연) — 각 항목 [확인 2026-10-18].
