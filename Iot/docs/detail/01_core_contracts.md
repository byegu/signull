# 01. 핵심 계약: 공통 이벤트 스키마·포트·배치/실험 설정·개인정보 게이트 (세부 기획)

> 작성 2026-10-19. **세부 기획**이다. 언어·코드 위치와 무관하게 쓴다(G-01, G-02). 표기는 의사 타입(pseudo-type)과 필드 표이며 코드는 없다.
> 측정값은 없다. 측정되지 않은 수치는 값 대신 "실측 후"로 적는다. 결정되지 않은 것은 §9에 모았고, "제안"은 채택이 아니다.
> 이름은 `planning/architecture.md` §4·§5를 따른다. 다른 기획 문서에서 다른 이름을 쓴 경우는 §3.0 별칭표에 정리했다.

## 1. 범위·책임

### 포함

| # | 항목 | 이 문서가 정하는 것 |
|---|---|---|
| 1 | 공통 이벤트 스키마 | `ObservationEvent`, `HeartbeatEvent`, `SourceStatusEvent`, `GroundTruthEvent`: 공통 머리말, 종류별 본문, 필드·타입·단위·필수 여부, `schema_version` |
| 2 | 포트(인터페이스) | `ObservationSource`, `NodeControl`, `Clock`, `PrivacyGate`, `TimeAligner`, `Windower`, `DetectionRule`, `FeatureExtractor`, `Localizer`, `Tracker`, `ZoneMapper`, `GroundTruthSource`, `Evaluator`, `EventSink`/`Recorder`, `EventStore`, `ResultStore`의 입력·출력·오류 |
| 3 | 공간·배치 설정 | 좌표계, 영역, 노드·센서 좌표, 구역 정의 형식, 정답 격자점 |
| 4 | 실험·시행 설정 | 기존 `experiments/<EXP>/config.json`에 더하는 키(JSON), 시행과 정답 위치의 연결 |
| 5 | 개인정보 게이트 | 금지 키, MAC 형태 값 거부, 허용 목록, 토큰 형식, 제3자 관측 분석 제외(기록 후), 거부·제외 계수 |
| 6 | 출처 표시 | 실측, 합성, 실측 변형을 이벤트·결과·설정에서 표시하는 방법 |
| 7 | 판(version)과 호환 | `schema_version` 규칙, 기존 `data/README.md` `observations.csv`/`trials.csv`와의 상호 변환 |

### 제외 (다른 세부 문서 소유. 여기서는 포트 계약에 필요한 최소 필드만 적음)

- 전송 봉투(`v`, `seq`, `boot_id` 등) 해석, 전송별 어댑터 구현, 저장 파일 배치, API: 수집·서버 세부 문서.
- 시간 정렬 알고리즘과 창·워터마크 정책: 수집·서버 세부 문서.
- 탐지 규칙 문법(`detector` 설정 본문): 탐지 세부 문서.
- `WindowSummary`, `LocationEstimate`, `CalibrationModel`의 상세 필드와 위치 지표 정의: 위치 추정 세부 문서.
- 시나리오 파일 본문과 전파 모델: 시뮬레이터 세부 문서. 공간·배치 블록(§3.4)은 이 문서 형식을 함께 쓴다.
- 기종 분류는 새 프로그램 범위 밖이다(G-14). 사람 식별, 추적, 통신 내용 수집도 하지 않는다.

## 2. 관련 요구사항 ID

| 문서 | ID |
|---|---|
| `planning/architecture.md` | ARC-FR-01, 03, 04, 05, 06, 07, 11, 12, 13 / ARC-NFR-02, 03, 04, 05, 06 |
| `planning/ingest_server_ui.md` | ING-FR-01, 03, 04, 05, 08, 10, 12, 15 / ING-NFR-01, 06 |
| `planning/detection_privacy_quality.md` | DET-FR-02, 04, 07 / PRV-FR-01, 02, 04, 05, 06, 07 / QA-FR-02, 06, 07 |
| `planning/localization.md` | LOC-FR-01, 05, 09 / LOC-NFR-03, 04, 07 |
| `planning/simulation_replay.md` | SIM-FR-02, 09 / SIM-NFR-05, 06 |
| `docs/decisions.md` | G-04, G-05, G-06, G-07, G-08, G-09, G-10, G-12, G-14, G-16 (결정분 반영), G-02·G-03 (위치·구조 독립) |

## 3. 인터페이스·데이터 정의

### 3.0 이름과 별칭

정식 이름은 architecture.md 기준이다. 다른 문서의 이름은 같은 것을 가리키는 별칭으로 본다.

| 정식 이름 | 별칭(문서) | 비고 |
|---|---|---|
| `ObservationSource` | `Source`(ingest) | 어댑터 내부에 `Decoder`를 둔다(§3.2.1) |
| `ObservationEvent` 등 4종 | `Event`(ingest) | 공통 머리말 + `kind` |
| `t_server_ms` | (옛 표기 `t_server`, `t_rx_ms`) | **결정(2026-10-19, X-01)**. `Clock` 포트가 찍는 서버 수신 시각, UTC epoch ms(§3.1.2). 옛 표기는 쓰지 않는다 |
| `t_device_ms` | `t_dev_ms`(현행 펌웨어) | **결정(2026-10-19, X-01)**. `t_dev_ms`는 현행 펌웨어 이름이며, 새 이름 `t_device_ms`로 변경 예정(펌웨어 수정 필요, 미구현). 전환기 동안 L0 입력의 `t_dev_ms`는 디코더가 `t_device_ms`로 매핑한다 |
| `t_event_ms` | (옛 표기 `t_event`) | **결정(2026-10-19, X-01)**. `TimeAligner`가 붙이는 정렬 후 사건 시각 |
| `EventSink`/`Recorder` | `Sink`(ingest) | |
| `EventStore`, `ResultStore` | `Store`(ingest) | 이 문서에서 원본 이벤트용과 결과용을 나눴다 |
| `Clock`의 모의 구현 | `FakeClock`(ingest) | |
| `DetectionRule` | "Detector" | 탐지 포트의 정식 이름 |

### 3.1 공통 이벤트 스키마 (`schema_version` = `"1.0"`)

표기: 타입 `str`, `int`(64비트 정수), `num`(실수), `bool`, `list[T]`, `obj`. ✓ 필수, △ 조건부 필수, 빈칸은 선택.
선택 필드가 값이 없으면 **키를 생략**한다. `null`은 쓰지 않는다(직렬화 결과를 결정적으로 유지하기 위해).

#### 3.1.1 `kind` 값

| `kind` | 의사 타입 | 만드는 쪽 | 설명 |
|---|---|---|---|
| `obs` | `ObservationEvent` | 어댑터 | 수신한 광고·관리 프레임 1개의 메타데이터 |
| `hb` | `HeartbeatEvent` | 어댑터(펌웨어 `hb`) | 노드 카운터 |
| `status` | `SourceStatusEvent` | 어댑터, Ingest, `PrivacyGate` | 연결·센서 상태, 게이트 통계 |
| `truth` | `GroundTruthEvent` | `GroundTruthSource`(sim, 격자 기록) | 정답 위치. 탐지·위치 단계로는 보내지 않는다 |

펌웨어 `hello`는 `status`(`state=booted`)로, `ack`/`err`/`pong`/`selftest`는 이벤트가 아니라 `NodeControl` 응답으로 처리한다.

#### 3.1.2 공통 머리말 (모든 `kind`)

| 필드 | 타입·단위 | 필수 | 설명 / 규칙 |
|---|---|---|---|
| `schema_version` | str `"MAJOR.MINOR"` | ✓ | 이 문서는 `"1.0"`. §4.6 |
| `kind` | str enum | ✓ | §3.1.1 |
| `experiment_id` | str | ✓ | `EXPERIMENT_ID_RE`(`tools/aiglass/common.py`)와 같은 형식 |
| `session_id` | str | | 수집 회차. 시행(`trial_id`)과는 별개다. 형식은 §9 U-10 |
| `source_id` | str | ✓ | 어댑터 인스턴스. 형식 `<type>:<이름>`(예: `sim:main`, `serial:C1`, `csv:EXP-001`). 원본 주소나 IP를 넣지 않는다 |
| `transport` | str enum | ✓ | `sim` `replay` `csv` `serial` `mqtt` `http` `websocket`. 서버(어댑터)가 붙인다 |
| `relay_id` | str | | 폰 등 중계기 식별 이름(설정값). 릴레이 방식(핫스팟·OTG·BLE)은 모두 후보다(G-13) |
| `observer_id` | str | △ | `obs`·`hb`에서 필수. 설정의 `observers[].id`에 있어야 한다 |
| `boot_id` | str | | 펌웨어 봉투가 줄 때만 있다(G-16 미결정분) |
| `seq` | int ≥ 0 | | 부팅 안 단조 증가. 있으면 중복 제거 키로 쓴다(§4.4) |
| `t_device_ms` | int, ms(부팅 기준) | | 장치 시각. sim도 채운다. csv-import에는 없다 |
| `t_relay_ms` | int, UTC epoch ms | | 중계기 수신 시각 |
| `t_server_ms` | int, UTC epoch ms | △ | 서버 수신 시각. 실시간 소스(sim·serial·mqtt·http·websocket)에서는 필수다. replay는 원래 값을 그대로 둔다. csv-import는 §4.7에 따른다 |
| `t_event_ms` | int, UTC epoch ms 또는 시행 기준 ms | | `TimeAligner`만 쓴다. 어댑터가 넣으면 게이트가 거부한다 |
| `t_quality` | obj | | `TimeAligner`만 쓴다: `{method: str, basis: "utc"\|"trial_relative", offset_ms?: int, est_error_ms?: int, state: "ok"\|"provisional"\|"unaligned"}` |
| `trial_id` | str | | 시행 배정 후에 붙는다. csv-import는 원래 값이 있다 |
| `t_rel_s` | num, s | | 시행 시작 기준 경과 시간 |
| `origin` | str enum | ✓ | `real` / `synthetic` / `real_modified`(실측에 고장을 주입한 것). §4.8 |
| `replay_of` | str (hex 64) | | replay가 붙인다. 원래 기록 파일의 SHA-256 |

#### 3.1.3 `ObservationEvent` 본문 (`kind=obs`)

필드 이름은 `data/README.md` `observations.csv` 컬럼과 같다. "CSV 표현"은 내보낼 때의 형식이다.

| 필드 | 타입·단위 | 필수 | 정규화 규칙 | CSV 표현 |
|---|---|---|---|---|
| `modality` | `"ble"`\|`"wifi"` | ✓ | 소문자. 해당 `observer`의 `modality`와 같아야 한다 | 같음 |
| `device_token` | str | ✓ | `^[0-9a-f]{16}$` (HMAC-SHA256 앞 16 hex, 실험 키, G-07) | 같음 |
| `rssi_dbm` | num, dBm | | int8 범위 [−128, 127]. 127은 "값 없음"으로 보고 키를 생략한다(simulation_replay.md §2) | 숫자 |
| `channel` | int | | BLE 37/38/39 또는 Wi-Fi 채널 번호. BLE 노드는 값을 비울 수 있다(firmware/README.md 한계) | 숫자 |
| `ble_pdu_type` | str | | 대문자(예: `ADV_IND`) | 같음 |
| `ble_company_id` | str | | `^0x[0-9A-F]{4}$`로 정규화(`ffff` → `0xFFFF`) | 같음 |
| `ble_service_uuids` | list[str] | | 각 원소는 대문자, 중복 제거, 사전순 | `;`로 연결 |
| `ble_name_pattern` | str | | 패턴 ID. 이름 원문은 넣지 않는다 | 같음 |
| `ble_tx_power_dbm` | int, dBm | | | 숫자 |
| `wifi_frame_subtype` | str | | 펌웨어 표기(`probe_req`, `action:public:vendor:<OUI>:<type>` 등) | 같음 |
| `wifi_oui` | str | | `^[0-9A-F]{6}$`. 전역 주소일 때만 둔다(펌웨어 `node_wifi` 형식) | 같음 |
| `wifi_mac_randomized` | bool | | | `0`/`1` |
| `wifi_ie_signature` | str | | `^[0-9a-f]{16}$` 권장(펌웨어 16자). 다른 길이는 경고만 | 같음 |

`modality=ble`인데 `wifi_*`가 있으면(또는 그 반대) 거부한다(`modality_field_mismatch`).

#### 3.1.4 `HeartbeatEvent` 본문 (`kind=hb`)

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `n_rx`, `n_out`, `n_drop`, `n_filtered` | int ≥ 0 | ✓ | 펌웨어 `hb`의 같은 이름 필드(`firmware/node_*/main/main.c`) |
| `n_nonmgmt` | int ≥ 0 | | `node_wifi`에만 있다 |
| `q_free` | int ≥ 0 | | 큐 여유 |
| `node_mode`, `node_filter` | str | | 펌웨어 `mode`·`filter`의 이름만 바꾼 것. `channel`은 공통 필드명 그대로 쓴다 |

카운터가 부팅 후 누적값인지는 펌웨어 확인이 필요하다(§9 U-13). 처리 쪽은 누적값으로 가정하고, 값이 줄면 재부팅으로 본다.

#### 3.1.5 `SourceStatusEvent` 본문 (`kind=status`)

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `scope` | `"source"`\|`"observer"`\|`"gate"` | ✓ | 상태의 주체 |
| `state` | str enum | ✓ | source: `opening` `running` `stopped` `ended` `error` / observer: `unknown` `online` `stale` `offline` `booted` / gate: `stats` |
| `reason` | str (사유 코드) | | §4.3 사유 코드나 어댑터 오류 코드. 자유 문장은 쓰지 않는다 |
| `counts` | obj{str: int} | | gate: `{"<사유코드>|<observer_id>|<modality>": 누적 수}`. 토큰과 값은 넣지 않는다 |
| `fw_name`, `fw_version` | str | | `hello`에서 가져온다 |

#### 3.1.6 `GroundTruthEvent` 본문 (`kind=truth`)

| 필드 | 타입·단위 | 필수 | 설명 |
|---|---|---|---|
| `trial_id` | str | ✓ | 시행 단위(G-05) |
| `point_id` | str | △ | 격자 정답점 ID(§3.4 `ground_truth.points`). 이것과 좌표 중 하나는 있어야 한다 |
| `x_m`, `y_m` | num, m | △ | 좌표계는 §3.4. `point_id`만 있으면 설정에서 채운다 |
| `z_m` | num, m | | |
| `zone_id` | str | | `ZoneMapper`로 계산하며 입력에 있어도 덮어쓴다 |
| `t_start_ms`, `t_end_ms` | int | ✓ | 정답이 유효한 구간. `t_event_ms`와 같은 기준(`basis`)을 쓴다 |
| `target_ref` | str | | sim은 `SIM-*`, 실측은 시행 조건의 대상 참조. 사람 정보는 넣지 않는다 |

#### 3.1.7 하위 결과 타입 (상세 필드는 소유 문서가 정함)

| 타입 | 이 문서가 고정하는 최소 필드 | 소유 |
|---|---|---|
| `RuleMatch` | `matched: bool`, `rule_ids: list[str]`, `ruleset_version: str`(내용 해시) | 탐지 |
| `GlassesJudgement` | `window_id`, `target_key: str`(불투명 키), `is_glasses: bool`, `rule_ids`, `ruleset_version`, `origin` | 탐지 |
| `WindowSummary` | `window_id`, `t_start_ms`, `t_end_ms`, `basis`, `observers_online: list[str]`, `per_observer[]`(`observer_id`, `modality`, `device_token`, `n_obs`, RSSI 요약), `late_count`, `origin` | 수집·서버 |
| `LocationEstimate` | `window_id`, `target_key`, `modality_set`(`["ble"]`·`["wifi"]`·`["ble","wifi"]`, G-10), `x_m`, `y_m`, `zone_id`, `uncertainty`, `n_sensors_used`, `observers_used`, `method_id`, `calibration_id`, `status`(`ok` `insufficient_sensors` `no_detection` `degenerate`), `origin` | 위치 |

- 규칙 그룹(대상별) ID는 `DetectionRule` 내부에만 둔다. 출력에는 `is_glasses`와 불투명한 `rule_ids`만 내보낸다(G-16).
- 안경은 구역 안에 1대뿐이라고 가정한다(G-08). 그래서 `target_key`는 창마다 하나이고, 토큰이 바뀌어도 이어 붙이지 않는다(DET-FR-07).

### 3.2 포트

공통 규칙:
- 모든 호출은 `Ok(value)` 또는 `Err(PortError)`를 돌려준다. `PortError = {port: str, code: str, detail: str}`이다. `detail`에는 원본 값, 토큰, 키를 넣지 않는다.
- 시각은 `Clock`에서만 얻는다(ARC-FR-07).
- 도메인 포트(`TimeAligner`부터 `Evaluator`까지)는 입출력과 파일 형식을 모른다(ARC-NFR-03).
- 스트림은 "다음 항목 또는 끝"을 내주는 끌어오기(pull) 반복자로 정의한다. 이렇게 하면 메모리 큐, 별도 프로세스, MQTT 버스를 모두 이 위에 얹을 수 있다(G-03).

#### 3.2.1 `ObservationSource`

| 연산 | 입력 | 출력 | 오류 코드 |
|---|---|---|---|
| `open(cfg: SourceConfig, ctx: RunContext)` | §5 `sources[]` 항목, 실행 맥락(`experiment_id`, `origin`, `Clock`, 키 참조) | Ok | `config_invalid`, `unavailable`, `origin_mismatch` |
| `start()` / `stop()` | — | Ok | `not_open`, `device_error` |
| `next()` | — | `CandidateEvent` \| `End` | `disconnected`(복구 가능), `fatal` |
| `close()` | — | Ok (같은 호출을 여러 번 해도 결과가 같다) | — |
| `describe()` | — | `{type, source_id, transport, supports_control: bool, deterministic: bool}` | — |

- `CandidateEvent`는 게이트를 지나기 전의 이벤트 사전이다. 원시 바이트나 원문 줄은 어댑터 밖으로 내보내지 않는다. 디코딩에 실패하면 내용을 버리고 `status`(`reason=decode_error`)만 낸다.
- 상태 변화는 `kind=status` 이벤트로 같은 스트림에 섞어 낸다(ARC-FR-12).
- `deterministic=true`인 소스(sim, replay, csv)는 같은 설정·seed·입력이면 같은 순서로 같은 이벤트를 내야 한다.

#### 3.2.2 `NodeControl` (선택)

| 연산 | 입력 | 출력 | 오류 |
|---|---|---|---|
| `send(cmd: NodeCommand)` | `{observer_id, op: ID\|KEY\|KEYCLEAR\|START\|STOP\|CH\|FILTER\|MODE\|SELFTEST, args: list[str]}` | `Ack{op, ok: bool, info: obj}` | `timeout`, `rejected`, `not_supported` |

`KEY`의 인자(키 값)는 어떤 로그·이벤트·오류에도 남기지 않는다. sim은 이 명령을 흉내만 낸다.

#### 3.2.3 `Clock`

| 연산 | 출력 | 비고 |
|---|---|---|
| `now_ms()` | int UTC epoch ms | 시스템 시계 / 모의 시계 |
| `sleep_until(t_ms)` | Ok | 모의 시계는 즉시 그 시각으로 이동한다 |
| `advance_to(t_ms)` (모의 전용) | Ok \| `Err(clock_backwards)` | 시각은 앞으로만 간다 |
| `kind()` | `"system"`\|`"simulated"`\|`"replay"` | manifest에 기록한다 |

#### 3.2.4 `PrivacyGate`

| 연산 | 입력 | 출력 |
|---|---|---|
| `check(c: CandidateEvent, ctx: GateContext)` | 후보 이벤트, `{config, accepted_versions, observers}` | `Accept(event: 정규화된 이벤트, dropped_fields: list[str])` \| `Reject(reason: str, field?: str)` |
| `stats()` | — | `SourceStatusEvent(scope=gate)` |

- 이 포트는 상태가 없다(카운터만 갖는다). 같은 입력이면 같은 출력이 나오고, 통과한 이벤트를 다시 넣어도 같은 결과가 나온다(멱등).
- 제3자 제외는 이 포트가 하지 않는다. `Recorder` 뒤의 `ThirdPartyFilter`가 분석·표시 경로에서 제외한다(§4.3 G7, X-04).

#### 3.2.5 `TimeAligner`

| 연산 | 입력 | 출력 | 오류 |
|---|---|---|---|
| `observe(e)` | `obs`·`hb`·`status`(`booted`) | 내부 상태(노드별 오프셋) 갱신 | — |
| `align(e)` | 이벤트 | `t_event_ms`와 `t_quality`가 붙은 이벤트 | `unaligned`(이벤트는 `state=unaligned`로 통과시키며 버리지 않는다) |

방식은 G-06(기기 시각 + 노드별 오프셋 추정)을 따른다. 상세는 수집·서버 문서가 정한다.

#### 3.2.6 `Windower`

`push(e) → void`, `advance(watermark_ms) → list[WindowSummary]`, `late_count() → int`. 확정된 창은 다시 열지 않는다.

#### 3.2.7 `DetectionRule`

| 연산 | 입력 | 출력 |
|---|---|---|
| `match_observation(e: ObservationEvent)` | 관측 1건 | `RuleMatch`. 필드 규칙과 제외 규칙만 쓰고 창 조건은 쓰지 않는다 |
| `judge_window(w: WindowSummary)` | 창 | `list[GlassesJudgement]` |
| `version()` | — | `ruleset_version` |

오류: `ruleset_invalid`(설정을 읽을 때). 판정 단위를 관측별로 할지 창별로 할지는 G-16의 미결정분이다. 두 연산을 모두 두어 어느 쪽이든 쓸 수 있게 했다.

#### 3.2.8 `FeatureExtractor` · `Localizer` · `Tracker` · `ZoneMapper`

| 포트 | 연산 | 입력 → 출력 | 오류·상태 |
|---|---|---|---|
| `FeatureExtractor` | `extract(w, judgement, modality_set)` | → `FeatureSet` | 특징이 없으면 빈 집합 |
| `Localizer` | `describe()` | → `{method_id, min_sensors: int, needs_calibration: bool, supports_uncertainty: bool, outputs: "xy"\|"zone"\|"both"}` | — |
| `Localizer` | `locate(features, layout: Layout, calib?: CalibrationModel)` | → `LocationEstimate` | 오류를 던지지 않고 `status`로 표시한다. 필요한 보정이 없으면 `Err(calibration_missing)` |
| `Tracker` | `update(prev_state, est)` | → `(state, est')` | seed는 설정에서 받는다 |
| `ZoneMapper` | `zone_of(x_m, y_m, layout)` | → `zone_id` \| `outside_area` \| `unzoned` | §4.5 |

`Layout`은 §3.4에서 읽은 변경 불가 객체다. 알고리즘 4종(WCL, 삼변측량·min-max, kNN 지문, 베이즈 격자)은 모두 이 포트의 플러그인이다(G-11).

#### 3.2.9 `GroundTruthSource` · `Evaluator`

| 포트 | 연산 | 입력 → 출력 | 오류 |
|---|---|---|---|
| `GroundTruthSource` | `truths(experiment_id, trial_ids?)` | → `list[GroundTruthEvent]` | `point_unknown`, `truth_missing` |
| `Evaluator` | `evaluate(estimates, truths, eval_cfg)` | → `{metrics: table, manifest: RunManifest}` | `origin_mixed`(real과 synthetic이 섞임) |

`GroundTruthSource`의 출력은 `DetectionRule`과 `Localizer`에 넘기지 않는다(simulation_replay.md §3).

#### 3.2.10 `EventSink`/`Recorder` · `EventStore` · `ResultStore`

| 포트 | 연산 | 계약 | 오류 |
|---|---|---|---|
| `EventSink` | `write(e)`, `flush()`, `close()` | 추가만 한다. 한 이벤트는 한 단위로 완결한다(JSONL 한 줄, G-04). 게이트를 통과한 이벤트만 받는다 | `io_error`, `not_gated` |
| `Recorder` | `EventSink` + `header()` | 첫 줄은 기록 머리말: `{record_format: "aiglass-events", schema_version, experiment_id, origin, config_sha256, started_ms}` | 같음 |
| `EventStore` | `query(experiment_id, kind?, observer_id?, from_ms?, to_ms?)` | 조회용 색인(SQLite, G-04)이다. JSONL에서 다시 만들 수 있어야 한다 | `not_found` |
| `ResultStore` | `put(result, manifest)`, `query(...)` | 결과마다 manifest(ARC-FR-13)가 있어야 저장된다 | `manifest_missing`, `origin_mixed` |

"not_gated"를 확인하는 방법: 게이트 통과 표지는 이벤트 필드로 두지 않는다. 대신 파이프라인 조립 단계가 `PrivacyGate`를 거친 경로에만 `EventSink`를 연결한다. 계약 시험이 이 연결을 확인한다.

#### 3.2.11 `RunManifest` (공통)

`{command, started_ms, clock_kind, config_sha256, inputs: [{path_rel, sha256}], source_types: list[str], origin, ruleset_version?, method_ids?, schema_version, code_version, seed?}`.
`origin`이 `real`이 아니면 결과를 내놓는 모든 출력에 `SYNTHETIC_BANNER` 또는 "실측 변형" 표시를 붙인다(§4.8).

### 3.3 이벤트 직렬화

- 한 줄에 JSON 객체 하나(UTF-8). 키 이름은 소문자 snake_case다.
- 정수 시각은 정수로 쓰고 지수 표기를 쓰지 않는다. `num`은 원래 정밀도를 유지한다.
- 결정성을 위해 키를 사전순으로 쓰고 선택 필드가 없으면 생략한다.

### 3.4 공간·배치 설정 (`Layout`)

| 키 | 타입·단위 | 필수 | 설명 |
|---|---|---|---|
| `space.units` | `"m"` | ✓ | m 외의 단위는 거부한다 |
| `space.origin_node` | str | ✓ | 원점이 되는 노드(`hardware_plan.md` §3.1은 C1) |
| `space.axes` | obj `{x_toward: node_id, y_toward: node_id}` | ✓ | 축 방향을 노드로 정의한다(예: x는 C2 쪽, y는 C4 쪽) |
| `space.area_polygon_m` | list[[x, y]] | ✓ | 영역 경계. 단순 다각형이며 꼭짓점이 3개 이상이어야 한다 |
| `space.dimensions` | `2`\|`3` | ✓ | z 사용 여부(G-11 하위 항목은 미결정이라 값을 반드시 적게 한다) |
| `nodes[]` | `{node_id, position_m: {x, y, z}}` | ✓ | 스탠드 위치(`hardware_plan.md` §3.1 표) |
| `observers[].node_id` | str | ✓(위치 실험) | 기존 `observers[]`에 추가하는 키. 좌표는 노드에서 가져온다 |
| `observers[].position_offset_m` | `{x, y, z}` | | 같은 스탠드의 BLE와 Wi-Fi 보드 간격. 없으면 0 |
| `zones.scheme` | str | ✓(구역 출력) | 값은 §9 U-04(사분면, 1 m 칸, 다각형)에 따른다 |
| `zones.items[]` | `{zone_id, polygon_m}` | ✓ | 어떤 scheme이든 결국 다각형 목록으로 펼친다 |
| `ground_truth.points[]` | `{point_id, x_m, y_m, z_m?}` | ✓(위치 평가) | 격자 정답점. 구역 경계 위에 오지 않게 배치한다(결정 2026-10-19, X-08, 예: 오프셋 격자). `hardware_plan.md`의 1 m 격자 25점안은 이 결정과 충돌하므로 격자 재설계가 필요하다. 구체 격자·구역 수치는 미결정(U-04) |

검증 규칙(위반하면 시작할 때 `layout_invalid`):
1. 노드와 정답점은 영역 안이나 경계 위에 있어야 한다.
2. 노드 ID, 센서 ID, 구역 ID, 정답점 ID는 각각 중복되지 않아야 한다.
3. 구역 다각형은 영역 안에 있어야 하고, 내부끼리 겹치지 않아야 한다(경계를 공유하는 것은 허용).
4. 구역들이 영역을 다 덮지 않아도 되며, 빈 곳은 `unzoned`다.
5. `space.dimensions=3`이면 모든 노드에 `z`가 있어야 한다.
6. **정답점은 구역 경계 위에 있으면 안 된다**(결정 2026-10-19, X-08). 정답점에서 어떤 구역 다각형 경계까지의 거리가 `evaluation.location.zone_boundary_tol_m`(평가 문서 소유 키, 값은 실측 후/설정값) 이내면 `layout_invalid`가 아니라 별도 코드 `truth_on_zone_boundary`로 거부한다. 설정·시나리오 검증 단계에서 같은 규칙을 쓴다. 추정 좌표가 경계 위인 경우는 이 규칙이 아니라 `ZoneMapper` 경계 규칙(§4.5)으로 처리한다.

### 3.5 실험·시행 설정 추가 키

기존 `config.json`(`tools/aiglass/schema.py` `validate_config`)에 아래 키를 더한다. 기존 키는 그대로 둔다.

| 키 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `config_schema_version` | str | ✓(새 프로그램) | `"1.0"`. 이 키가 없으면 기존 도구 전용 설정으로 본다(§4.6) |
| `space`, `nodes`, `zones`, `ground_truth` | §3.4 | 위치 실험이면 ✓ | |
| `conditions[].truth_point_id` | str | 양성 위치 시행이면 ✓ | 시행 = 조건(격자점) × 반복(G-05). 음성·대조 조건에는 두지 않는다 |
| `sources[]` | `{source_id, type, params: obj}` | ✓ | `type` ∈ `sim` `replay` `csv` `serial` `mqtt` `http` `websocket`. `params`의 본문은 각 어댑터 문서가 정한다 |
| `token.key_scope` | `"experiment"` | ✓ | G-07에 따른 값 |
| `token.key_ref` | str | 실측이면 ✓ | 키 파일 **위치 참조**(예: 기존 `~/.config/aiglass/keys/<EXP>.key`). 키 값을 설정에 넣으면 거부한다 |
| `privacy` | §5 | ✓ | |
| `schema.accepted_versions` | list[str] | | 기본값은 `["1.0"]` |
| `time.local_timezone` | str(IANA) | csv-import에서 `started_at`에 오프셋이 없을 때 ✓ | §4.7, §9 U-09 |
| `time_alignment`, `windowing`, `detector`, `localization`, `tracking`, `evaluation` | obj | | 키 이름만 예약한다. 본문은 각 소유 문서가 정한다 |

`trials.csv`의 컬럼은 바꾸지 않는다. 시행의 정답 위치는 `trial_id → condition_id → truth_point_id → ground_truth.points`로 찾는다.

## 4. 동작 상세

### 4.1 정상 흐름

```
Source.next() ─CandidateEvent─▶ PrivacyGate.check(G1–G6) ─Accept─▶ Recorder/EventStore ─▶ ThirdPartyFilter(G7, obs만)
                                     │Reject                                                      │제외(기록은 남음)   │통과
                                     ▼                                                            ▼                   ▼
                              gate 카운터(사유)                                    gate 카운터(third_party)   TimeAligner → Windower
                                                                                                             → DetectionRule → FeatureExtractor
                                                                                                             → Localizer → Tracker? → ZoneMapper
                                                                                                             → ResultStore / API
GroundTruthSource ─truth─▶ Evaluator ◀─ LocationEstimate
```

- 어댑터는 `t_server_ms`(`Clock.now_ms()`), `transport`, `source_id`, `experiment_id`, `origin`을 붙인다.
- replay는 기록에 있는 값을 그대로 둔다. 바꾸는 것은 `replay_of` 추가와 §4.8에 따른 `origin` 변경뿐이다.
- 실시간과 재분석의 차이는 `Source`와 `Clock`뿐이다. 그 아래 단계는 같은 코드를 쓴다.

### 4.2 소스 시작 조건

`open()`은 아래 중 하나라도 해당하면 실패한다.
- `token.key_ref`가 없거나 키를 읽을 수 없다(실측) → `config_invalid`.
- 소스의 `origin`이 설정 `data_status`에서 나온 실험 `origin`과 다르다 → `origin_mismatch`. 같은 실험 ID에 실측과 합성을 섞지 않는다(simulation_replay.md §6).

### 4.3 개인정보 게이트 단계 (순서 고정, 처음 걸린 사유 하나로 거부)

| 단계 | 검사 | 실패 시 | 사유 코드 |
|---|---|---|---|
| G1 | 객체인지, `kind`가 아는 값인지, `schema_version`이 수용 판인지 | 거부 | `malformed`, `unknown_kind`, `unsupported_schema_version` |
| G2 | **금지 키**: 모든 깊이의 키를 소문자로 바꾸고 `-`를 `_`로 바꾼 뒤 금지 목록과 비교. 목록 = `schema.py` `FORBIDDEN_COLUMNS` 전체 + `privacy.forbidden_keys_extra` | 거부 | `forbidden_field` |
| G3 | **MAC 형태 값**: 모든 문자열 값과 리스트 원소의 앞뒤 공백을 지우고 `MAC_RE`(`schema.py`: `XX:XX:..`/`XX-XX-..` 6쌍 또는 구분자 없는 hex 12자)와 비교 | 거부 | `mac_like_value` |
| G4 | **허용 목록**: §3.1에 없는 키 | 키를 지우고 계수(이벤트는 통과) | `unknown_field_dropped` |
| G5 | 형식·타입: 필수 필드, enum, `device_token` 정규식, `observer_id`가 설정에 있는지, modality 일치, 수치 범위, `t_event_ms`/`t_quality`가 어댑터 입력에 있는지 | 거부 | `missing_field`, `bad_type`, `bad_token`, `unknown_observer`, `modality_field_mismatch`, `out_of_range`, `reserved_field` |
| G6 | `origin`이 실행 `origin`과 같은지 | 거부 | `origin_mismatch` |
| G7 | **제3자 분석 제외**(`ThirdPartyFilter`, `obs`만, `Recorder` **뒤**): `DetectionRule.match_observation(e).matched == false` | 기록은 그대로 두고, 분석·표시 경로(정렬·창·탐지·위치·결과·API·화면)에서 제외 표시하고 계수 | `third_party_excluded` |
| — | 통과 | 정규화(§3.1.3)한 이벤트를 하위 단계로 보냄 | — |

- **값을 남기지 않는다**: 거부·제외 기록(카운터·로그)에는 사유 코드, `kind`, `source_id`, (형식이 맞으면) `observer_id`, `modality`, 걸린 **키 이름**만 남긴다. 키 이름도 G3 패턴에 맞거나 64자를 넘으면 `<redacted>`로 바꾼다. 원문 줄, 값, 토큰은 로그·예외 메시지·화면 어디에도 넣지 않는다(ARC-NFR-05, ING-NFR-06).
- **계수**: `(사유, observer_id, modality)`별 누적 정수로 센다. `privacy.stats_emit_interval_s`마다, 그리고 소스가 끝날 때 `status(scope=gate)` 이벤트로 내보내 기록한다. 토큰별 집계는 하지 않는다.
- **G7의 의미**(결정 2026-10-19, X-04): 제3자 관측은 `Recorder` 뒤에서 분석·표시에서 제외한다. 원본 기록(JSONL)에는 G1–G6을 통과한(이미 토큰화된) 최소 필드만 남고, 원래 주소·이름 원문 등은 G1–G6 단계에서 이미 없다. 제외 여부는 이벤트 필드로 기록하지 않고 분석할 때마다 그때의 규칙으로 판정한다. 그래서 규칙을 바꾼 뒤 재생·재분석하면 예전에 제외된 관측도 다시 판정된다. 어떤 규칙으로 판정했는지는 manifest의 `ruleset_version`으로 추적한다. 제3자 관측이 담긴 원본 기록의 보존 기한은 미결정이다(§9 U-19).
- G7은 필드 규칙과 제외 규칙만 쓴다. 창 조건(최소 일치 수, RSSI 하한)은 `judge_window`에서 적용한다.
- 위치는 `is_glasses=true`인 창에만 계산한다(PRV-FR-04).
- 숫자 값에는 G3을 적용하지 않는다(시각 정수가 12자리 숫자 문자열로 오인될 수 있음). 다만 csv-import는 기존 `validate`처럼 모든 칸의 원문 문자열에 G3을 적용한다.

### 4.4 중복·순서

- 중복 제거 키는 `(source_id, observer_id, boot_id, seq)`이며 네 값이 다 있을 때만 쓴다. 처리 위치는 Ingest(수집·서버 문서)이고, 게이트는 중복을 판단하지 않는다.
- 중복 제거 키가 없는 소스(현재 펌웨어, csv)는 중복 제거를 하지 않고 `t_quality`에 남긴다(§9 U-17).

### 4.5 좌표와 구역

- 좌표계: 원점은 `origin_node`, 단위는 m, 오른손 좌표계, z는 바닥 기준이다. 모든 `x_m`/`y_m`은 이 좌표계를 쓴다.
- `zone_of(x, y)`:
  1. 영역 밖이면 `outside_area`. 경계 위는 영역 안으로 본다.
  2. `zones.items`를 **나열 순서대로** 보고, 경계를 포함하는 닫힌 다각형 중 처음 포함하는 구역의 ID를 돌려준다. 공유 경계 위의 점은 순서가 앞선 구역에 속한다.
  3. 포함하는 구역이 없으면 `unzoned`.
- 같은 입력이면 늘 같은 구역이 나온다. 부동소수 경계 허용 오차는 `zones.boundary_epsilon_m` 설정값이며 기본값은 없다(실측 후).

### 4.6 판(version)과 호환

| 대상 | 규칙 |
|---|---|
| 이벤트 `schema_version` | 주(MAJOR) 판이 다르면 `unsupported_schema_version`으로 거부한다. 같은 주 판에서 읽는 쪽보다 부 판이 높으면 모르는 키를 G4로 지우고 경고한다. 부 판이 낮으면 없는 선택 필드는 생략된 것으로 본다 |
| 부 판을 올리는 경우 | 선택 필드나 enum 값을 추가할 때 |
| 주 판을 올리는 경우 | 필드 삭제, 이름·타입·단위 변경, 필수화 |
| 기록 파일 | 머리말에 `schema_version`이 있고 줄마다 다시 적는다. replay는 머리말과 줄의 판이 다르면 줄 기준으로 처리하고 경고한다 |
| 전송 봉투 `v` | 이벤트 판과 따로 관리한다. 디코더가 `v`를 보고 이벤트 `1.0`으로 바꾼다(§9 U-11) |
| 설정 | `config_schema_version`이 없는 설정은 기존 `make validate`/`metrics` 경로만 쓴다. 새 프로그램은 `config_missing_version`으로 시작을 거부한다. 기존 설정 파일은 고치지 않고 새 키를 더한 사본을 만든다 |

### 4.7 `observations.csv` / `trials.csv`와의 상호 변환

**가져오기(csv-import → `ObservationEvent`)**

| CSV | 이벤트 | 규칙 |
|---|---|---|
| (기존 `make validate` 통과) | — | 가져오기 전에 기존 검증을 실행하고, 실패하면 소스를 열지 않는다 |
| `trial_id`, `t_rel_s` | 같은 이름 | 그대로 |
| `observer_id` … `wifi_ie_signature` | §3.1.3 | §3.1.3 정규화. 빈 칸은 키를 생략한다 |
| — | `source_id=csv:<EXP>`, `transport=csv`, `schema_version` | 어댑터가 붙인다 |
| — | `origin` | `data_status`가 `real`이면 `real`, `synthetic_example`이면 `synthetic` |
| `trials.started_at` 있음 | `t_server_ms`, `t_event_ms` | `started_at`(오프셋이 없으면 `time.local_timezone`)을 UTC ms로 바꾸고 `t_rel_s`×1000을 더한다. `t_quality={method:"trial_start", basis:"utc", state:"ok"}` |
| `trials.started_at` 없음 | `t_event_ms` | `t_rel_s`×1000(반올림), `basis:"trial_relative"`. `t_server_ms`는 생략한다. 이 경우 창은 같은 시행 안에서만 만든다 |
| 추가 컬럼(`extra_columns_allowed`) | — | G4에 따라 지운다. 반영 방식은 §9 U-03 |

**내보내기(이벤트 → CSV, ING-FR-12)**: 기존 16개 컬럼만 쓴다. `trial_id`·`t_rel_s`가 없는 이벤트는 내보내지 않고 수만 manifest에 남긴다. `ble_service_uuids`는 `;`로 잇고, `wifi_mac_randomized`는 0/1로 쓴다. 내보낸 파일은 `make validate`를 통과해야 한다. 새 필드(`source_id`, `t_device_ms`, `t_server_ms`, `schema_version`, `origin`)는 U-03이 정해질 때까지 내보내지 않는다.

**왕복 성질**: CSV → 이벤트 → CSV를 거치면 원래 파일과 같은 내용이 나와야 한다(컬럼 순서 같고, 수치는 원문 문자열 보존).

### 4.8 출처 표시(합성·실측)

| 이벤트 `origin` | 생기는 경우 | 설정 `data_status`와의 관계 | 출력 표시 |
|---|---|---|---|
| `real` | 실장비 어댑터, 실측 기록 replay, 실측 csv | `real` | 없음 |
| `synthetic` | sim, 합성 기록 replay, 합성 csv | `synthetic_example` 또는 새 값(§9 U-02) | `SYNTHETIC_BANNER` |
| `real_modified` | 실측 기록 replay에 고장 주입을 켠 경우 | 새 값 필요(§9 U-02) | "실측 변형 — 실측 결과와 섞지 말 것" 표시 |

- 표시는 사라지지 않는다. 하위 결과(`WindowSummary`, `LocationEstimate`, 지표, 그림, 보고서, API 응답)는 입력 중 가장 "덜 실제"인 `origin`을 물려받는다. 순서는 `synthetic` > `real_modified` > `real`이다.
- `ResultStore`/`Evaluator`는 서로 다른 `origin`의 입력을 한 결과로 합치지 않는다(`origin_mixed`).
- 합성 토큰은 실제 주소에서 만들지 않은 난수다. 합성 Company ID는 테스트 예약값(`0xFFFF`)만 쓴다(simulation_replay.md §6).

### 4.9 오류·경계 처리 요약

| 상황 | 처리 |
|---|---|
| 어댑터가 끊김 | `next()`가 `disconnected`를 내고 `status(observer=offline)`를 기록한다. 파이프라인은 멈추지 않는다(ING-NFR-04) |
| `observer_id`가 설정에 없음 | G5 `unknown_observer`로 거부 |
| `rssi_dbm=127` | 키 생략(값 없음). 위치 특징에서 빠진다 |
| 토큰이 대문자 hex | 정규화하지 않고 `bad_token`으로 거부(펌웨어와 PC 규칙 불일치를 드러내기 위해) |
| 탐지 규칙이 비어 있음 | 모든 `obs`는 기록되지만 G7에서 전부 분석 제외된다. 시작할 때 `status(reason=ruleset_empty)` 경고를 낸다. 0단계(EXP-001) 특성 파악용 "특성 파악 모드"(X-05 결정: 차폐 환경 실험에서만 제3자 제외 해제, 기한 후 파기)는 별도 세부 기획 예정이며 이 문서는 정하지 않는다(§9 U-06) |
| 모의 시계가 뒤로 감 | `clock_backwards` 오류 후 실행을 중단한다(결정성을 지키기 위해) |
| 설정에 키 값이 들어 있음 | `config_invalid`. 키 값을 메시지에 넣지 않는다 |

## 5. 설정 키 (JSON, 이 문서 소유분)

```json
{
  "config_schema_version": "1.0",
  "space": {
    "units": "m",
    "origin_node": "C1",
    "axes": {"x_toward": "C2", "y_toward": "C4"},
    "area_polygon_m": [[0, 0], [4, 0], [4, 4], [0, 4]],
    "dimensions": "미결정(G-11 하위) — 2 또는 3을 반드시 적음"
  },
  "nodes": [
    {"node_id": "C1", "position_m": {"x": 0, "y": 0, "z": 1.2}}
  ],
  "observers": [
    {"id": "OBS-C1-BLE", "modality": "ble", "node_id": "C1", "position_offset_m": {"x": 0, "y": 0, "z": 0}}
  ],
  "zones": {
    "scheme": "미결정(U-04)",
    "items": [{"zone_id": "Z1", "polygon_m": [[0, 0], [2, 0], [2, 2], [0, 2]]}],
    "boundary_epsilon_m": "실측 후"
  },
  "ground_truth": {"points": [{"point_id": "G-0-0", "x_m": 0, "y_m": 0}]},
  "sources": [{"source_id": "sim:main", "type": "sim", "params": {}}],
  "token": {"key_scope": "experiment", "key_ref": "실측이면 키 파일 위치(값 아님)"},
  "schema": {"accepted_versions": ["1.0"]},
  "time": {"local_timezone": "csv started_at에 오프셋이 없을 때만 필수"},
  "privacy": {
    "forbidden_keys_extra": [],
    "third_party": "exclude_after_record",
    "stats_emit_interval_s": "기본값 없음(운영값, 설정 필수)"
  }
}
```

- 좌표 값(0, 4, 1.2)은 `devices/hardware_plan.md` §3.1의 계획 배치를 옮긴 예시다. 실측한 배치값이 아니다. 실제 값은 설치한 뒤 잰 값으로 바꾼다.
- `privacy.third_party`가 가질 수 있는 값은 `exclude_after_record` 하나다(G-16, X-04 결정: 기록 후 분석·표시 제외). 다른 값이면 `config_invalid`. 특성 파악 모드(X-05)용 값은 그 세부 기획에서 정한다.
- 금지 목록은 줄일 수 없다. `forbidden_keys_extra`로 늘리기만 할 수 있다.

## 6. 다른 구성요소와의 계약

| 상대 | 이 문서가 보장하는 것 | 상대가 지켜야 할 것 |
|---|---|---|
| 어댑터(sim/replay/csv/serial/mqtt/http/폰 릴레이) | 후보 이벤트 형식(§3.1), 시작 조건(§4.2), 계약 시험(§7) | 원시 바이트를 내보내지 않는다. `t_server_ms`/`transport`/`origin`을 붙인다. 공통 계약 시험을 통과해야 등록된다(QA-FR-02, ARC-NFR-06) |
| 수집·서버(Ingest, TimeAligner, Windower, 저장, API) | 게이트를 통과한 정규화 이벤트만 저장 경로로 간다 | `t_event_ms`/`t_quality`는 `TimeAligner`만 쓴다. 저장은 추가만 한다. API는 §4.3 카운터와 `origin` 표시를 그대로 보여 준다 |
| 펌웨어 | 필드명 `observations.csv` 동일, `t_dev_ms`→`t_device_ms` 변환(`t_dev_ms`는 현행 펌웨어 이름, 새 이름 `t_device_ms`로 변경 예정 — 펌웨어 수정 필요, 미구현. 전환기 동안 디코더가 매핑), 토큰 정규식 | 토큰 규칙(HMAC-SHA256, 소문자 hex 주소, 앞 16자, 테스트 벡터 `29b21ed3e2545eab`)이 PC와 같아야 한다 |
| 탐지 | `match_observation`/`judge_window` 시그니처, `RuleMatch`/`GlassesJudgement` 최소 필드 | 대상별 그룹 ID를 출력에 내지 않는다. `ruleset_version`을 붙인다 |
| 위치 추정 | `Layout`, `ZoneMapper` 경계 규칙, `LocationEstimate` 최소 필드, `modality_set` | 상태 코드로 실패를 알린다. `origin`을 물려받는다 |
| 시뮬레이터 | 공간·배치 블록(§3.4) 공유, `origin=synthetic`, 정답은 `truth` 이벤트로 따로 | `SIM-*` ID, 난수 토큰, `0xFFFF`만 쓴다 |
| 평가·보고 | `GroundTruthEvent`, `RunManifest`, `origin` 전파 | `origin`이 섞인 결과는 만들지 않는다 |
| 대시보드 | — | 좌표·구역만 보여 준다. 사람 표시와 토큰 원문 표시를 하지 않는다(PRV-FR-07) |

## 7. 테스트 케이스 (하드웨어 없이, 입력 → 기대 결과)

| # | 대상 | 입력 | 기대 결과 |
|---|---|---|---|
| T01 | G2 | `obs`에 `"mac": "x"` | `Reject(forbidden_field, field="mac")`. 기록 0줄 |
| T02 | G2 대소문자·중첩 | `{"extra": {"Device-Name": "a"}}` | `Reject(forbidden_field)` |
| T03 | G3 | `ble_name_pattern: "AA:BB:CC:DD:EE:FF"` | `Reject(mac_like_value)`. 로그·카운터 어디에도 그 문자열이 없음 |
| T04 | G3 구분자 없음 | `wifi_ie_signature: "aabbccddeeff"` (12자) | `Reject(mac_like_value)` |
| T05 | G3 비해당 | `device_token: "29b21ed3e2545eab"`(16자), `wifi_oui: "AABBCC"` | 통과 |
| T06 | G3 리스트 | `ble_service_uuids: ["FFF0", "00-11-22-33-44-55"]` | `Reject(mac_like_value)` |
| T07 | G4 | 정상 `obs` + `"foo": 1` | `Accept`, `dropped_fields=["foo"]`, 카운터 `unknown_field_dropped` +1 |
| T08 | G4 키 이름 가림 | 키 이름이 `"a1b2c3d4e5f6"` | 통과. 기록되는 키 이름은 `<redacted>` |
| T09 | G5 토큰 | `device_token: "29B21ED3E2545EAB"` | `Reject(bad_token)` |
| T10 | G5 modality | `observer` OBS-C1-BLE인데 `modality: "wifi"` | `Reject(modality_field_mismatch)` |
| T11 | G5 예약 필드 | 어댑터 후보에 `t_event_ms` 있음 | `Reject(reserved_field)` |
| T12 | G1 판 | `schema_version: "2.0"` | `Reject(unsupported_schema_version)` |
| T13 | 판 호환 | `schema_version: "1.3"` + 모르는 선택 키 | `Accept`, 모르는 키 지움, 경고 |
| T14 | 멱등 | T07의 통과 결과를 다시 `check` | 같은 이벤트, `dropped_fields=[]` |
| T15 | G7 | 규칙 `{ble_company_id: 0xFFFF}`, 관측 `0x004C` | 기록 1줄(G1–G6 통과 필드만), 분석 제외, `third_party_excluded|OBS-C1-BLE|ble` +1. 창·탐지·위치·결과·API 어디에도 그 토큰이 없음 |
| T16 | G7 통과 | 같은 규칙, 관측 `0xffff`(소문자) | 정규화 후 `0xFFFF`, 기록 1줄, 분석 경로로 통과 |
| T17 | 빈 규칙 | 규칙 0개, 관측 10건 | 기록 10줄, 분석 제외 10, `status(reason=ruleset_empty)` 1건 |
| T17b | 규칙 변경 재분석 | T15의 기록을 규칙 `{ble_company_id: 0x004C}`로 replay | 같은 관측이 분석 경로로 통과. manifest의 `ruleset_version`이 바뀜 |
| T18 | RSSI | `rssi_dbm: 127` / `-129` | 키 생략 후 통과 / `Reject(out_of_range)` |
| T19 | (삭제 2026-11-03: ethics 관문 제거) | — | — |
| T20 | origin | 실험 `real`, sim 소스 | `open()` → `Err(origin_mismatch)` |
| T21 | 출처 전파 | `real_modified` 이벤트로 만든 창 | `WindowSummary.origin = real_modified`. 보고서에 "실측 변형" 표시 |
| T22 | 혼합 금지 | `real`과 `synthetic` 추정을 `Evaluator`에 함께 넣음 | `Err(origin_mixed)` |
| T23 | 구역 경계 | 사분면 4개(Z1 [0,2]², Z2 [2,4]×[0,2] 순), 점 (2, 1) | `Z1`(앞 순서) |
| T24 | 구역 밖 | 점 (4.5, 1) / 구역이 일부만 있을 때의 빈 곳 | `outside_area` / `unzoned` |
| T25 | 배치 검증 | 노드 (5, 0), 영역 [0,4]² | `layout_invalid` |
| T26 | 구역 겹침 | Z1 [0,3]², Z2 [2,4]² | `layout_invalid` |
| T36 | 경계 정답점(X-08) | 사분면 4개(T23과 같음), 정답점 (2, 1), `zone_boundary_tol_m` 설정됨 | 설정 검증 → `truth_on_zone_boundary`로 거부. 실행 시작 안 함 |
| T27 | CSV 가져오기 | `data/raw/EXP-0000-example` | 모든 행 `origin=synthetic`, `basis=trial_relative`(`started_at` 없음), `t_server_ms` 없음 |
| T28 | CSV 왕복 | T27 결과를 CSV로 내보냄 | 원래 `observations.csv`와 같은 내용. `make validate` 통과 |
| T29 | `started_at` 시간대 | `started_at`에 오프셋 없음, `time.local_timezone` 없음 | csv 소스 `open()` → `config_invalid` |
| T30 | 기록·재생 | sim(seed 고정) → Recorder → replay | 같은 이벤트 열(바이트 동일). replay 쪽에만 `replay_of` 추가. `origin` 유지 |
| T31 | 결정적 직렬화 | 같은 이벤트를 두 번 직렬화 | 바이트 동일(키 사전순, 생략 규칙) |
| T32 | 설정 키 값 | `token.key_ref`에 hex 64자(키 값) | `config_invalid`. 메시지에 값 없음 |
| T33 | 모의 시계 | `advance_to(t)` 후 `advance_to(t−1)` | `Err(clock_backwards)` |
| T34 | 계약 시험 | 모든 어댑터에 같은 묶음(형식·끝·close 여러 번·status 발행·원시 바이트 미노출) | 전부 통과해야 등록 |
| T35 | 개인정보 회귀 | 전체 sim 실행 후 모든 출력(JSONL, SQLite, CSV, 로그, API 응답) 검사 | 금지 키 0, MAC 형태 값 0, `is_glasses=false` 토큰의 위치 0 |

## 8. 완료 기준

1. §3의 모든 타입과 포트가 구현 언어의 인터페이스로 옮겨져 있고, 이름이 §3.0과 같다.
2. T01–T36이 `make test` 하나로 하드웨어, 네트워크, 외부 패키지 없이 통과한다(QA-FR-01).
3. sim, replay, csv 세 어댑터가 계약 시험(T34)을 통과한다.
4. `data/raw/EXP-0000-example`이 가져오기와 내보내기 왕복 후 `make validate`를 통과한다(T28).
5. 개인정보 회귀(T35)가 통과하고, 거부·제외 카운터가 기록과 API에 나온다.
6. 모든 결과에 `RunManifest`와 `origin` 표시가 있다.
7. §9 항목 중 구현 착수 전에 정해야 할 것(U-02, U-03, U-04, U-09)이 `docs/decisions.md`에 결정으로 기록돼 있다. 결정이 안 됐으면 해당 기능을 비활성 상태로 둔다.

## 9. 미결정

| ID | 사항 | 선택지와 장단점 | 관련 |
|---|---|---|---|
| U-01 | 시각 필드 이름 통일 | **결정(2026-10-19, X-01)**: `t_device_ms` / `t_server_ms` / `t_event_ms`. 파생 이름도 맞춘다(`t_server_kind`, `first_t_server_ms`, `last_t_server_ms`, `last_t_device_ms`, `t_relay_ms`, `t_device_utc_ms`). 현행 펌웨어 `t_dev_ms`는 전환기 동안 디코더가 매핑하며, 펌웨어·`data/README.md` 이름 변경은 미구현 | architecture §5, ingest §3, decisions.md X-01 |
| U-02 | 설정 `data_status`의 합성·실측 변형 값 | (a) `synthetic_example` 재사용. 검증 코드는 그대로지만 예시와 시뮬레이터 결과가 구분되지 않는다. (b) `synthetic_sim`, `real_modified` 신설. 구분은 되지만 `schema.py`/`common.py` 수정이 필요하다 | simulation §9-8 |
| U-03 | 새 필드의 CSV 반영 | (a) 이벤트 기록에만 둠. (b) `extra_columns_allowed`로 등록. (c) `data/README.md` 스키마 개정 | architecture D-16, G-16 |
| U-04 | 구역 정의(`zones.scheme`) | 사분면 / 1 m 칸 / 사용자 다각형. 이 문서는 모두 다각형 목록으로 표현할 수 있게 했다. 칸이 잘수록 구역 정확도가 낮아진다. 정답점은 구역 경계 위에 두지 않는다는 것만 결정됐다(2026-10-19, X-08, §3.4 규칙 6). 구체 격자·구역 수치는 미결정 | G-09, LOC-D-10, X-08 |
| U-05 | MAC 정규식 확장 | (a) 현행 `MAC_RE` 그대로. 기존 검증과 같지만 `aabb.ccdd.eeff` 같은 표기는 통과한다. (b) 점 표기와 섞인 구분자까지 확장. 더 안전하지만 기존 `validate`와 결과가 달라진다. 제안: (b)를 두 곳에 함께 적용 | PRV-FR-02 |
| U-06 | 규칙이 정해지기 전(EXP-001 결과 전) 실측 경로 | **결정(2026-10-19, X-05)**: 별도 "특성 파악 모드"를 둔다(차폐 환경 실험에서만 제3자 제외 해제, 기한 후 파기). 세부(모드 켜는 조건, 기한, 설정 값)는 별도 세부 기획 예정. 그 전에는 빈 규칙이면 기록 후 전부 분석 제외 + `ruleset_empty` 경고(§4.9) | G-16, detection D-02, X-05 |
| U-07 | 제3자 필터 위치 | **결정(2026-10-19, X-04)**: `Recorder` 뒤. 원본에는 토큰화된 최소 필드가 남고, 규칙 변경 후 재분석으로 다시 판정 가능(§4.3 G7) | G-04, G-16, X-04 |
| U-08 | 모르는 필드 | (a) 지우고 계수(이 문서·ingest 방식). (b) 이벤트 거부. 더 엄격하지만 펌웨어 판 차이로 전량 손실될 수 있다 | ING-FR-03 |
| U-09 | `started_at` 시간대 | (a) 설정 `time.local_timezone` 필수. (b) `trials.csv`에 오프셋 포함을 의무화. 기존 데이터 개정이 필요하다 | data/README |
| U-10 | `session_id`와 시행의 관계, 형식 | (a) 세션 = 수집 회차, 시행은 세션 안에 있음. (b) 시행마다 세션 1개. 이동 경로 정답(G-12 하위)과도 관련된다 | G-05, G-12 |
| U-11 | 봉투 `v`와 `schema_version` 관계, 펌웨어 봉투 변경 | 따로 관리(이 문서) / 하나로 통일. 펌웨어 `v·seq·boot_id` 추가 여부는 G-16 미결정분 | ingest D3 |
| U-12 | 키 배포 방식과 `key_ref` 형식 | 서버→노드 `KEY` 명령 / 노드별 수동 입력. 시뮬레이터에서 키를 어떻게 다룰지도 포함 | G-07 하위 |
| U-13 | `hb` 카운터 의미 | 부팅 후 누적인지 주기별인지 펌웨어 코드로 확인해야 한다 | firmware |
| U-14 | `rule_ids`가 대상 그룹을 드러내는지 | (a) 불투명 ID(해시)로 바꿔 출력. (b) 설정 ID 그대로. 디버그하기 쉽지만 분류 정보가 노출될 수 있다 | G-16 |
| U-15 | `uncertainty` 형태, 2D/3D | 위치 추정 문서가 정한다(LOC-D-05, G-11 하위). 이 문서는 키만 둔다 | localization |
| U-16 | 중복 제거 키가 없을 때(현행 펌웨어) | (a) 중복 제거 안 함. (b) `(observer, t_device_ms, token, rssi)` 근사 키. 잘못 지울 위험이 있다 | ING-FR-08 |
| U-17 | 위치 결과 보존 | 창별 좌표 시계열 / 집계만 / 기한 뒤 파기. 보존 기간은 사람이 정한다 | G-18 |
| U-18 | 수치 경계값 | `zones.boundary_epsilon_m`, `privacy.stats_emit_interval_s`, `evaluation.location.zone_boundary_tol_m`(§3.4 규칙 6) | 실측 후 / 운영 결정 |
| U-19 | 제3자 관측이 담긴 원본 기록(JSONL)의 보존 기한 | 기한 뒤 파기 / 기한 뒤 제3자 줄만 삭제 / 실험 종료 시 파기. 기한은 사람이 정한다(X-04 미결정분) | X-04, G-18 |
| U-20 | G7 사유 코드 이름 | **결정(2026-10-19, 이름 정합)**: 사유 코드 `third_party_excluded`, 창 계수 `n_third_party_excluded`(04), 운영 계수 `third_party_excluded`(07)로 통일 | X-04 |

## 10. 참고

- 저장소 기획 문서: `docs/planning/architecture.md`(§4 포트, §5 스키마, D-16), `docs/planning/ingest_server_ui.md`(§3 봉투 v1, §4 시간 정렬, §5 상태), `docs/planning/detection_privacy_quality.md`(§3 개인정보, §5 시험), `docs/planning/localization.md`(§2 입출력, 인터페이스 표), `docs/planning/simulation_replay.md`(§3 시나리오, §6 합성 표시), `docs/planning/repo_gap.md`(§2, §4), `docs/decisions.md`.
- 저장소 코드·데이터: `tools/aiglass/schema.py`(`OBSERVATION_COLUMNS`, `FORBIDDEN_COLUMNS`, `MAC_RE`, `validate_config`), `tools/aiglass/common.py`(`EXPERIMENT_ID_RE`, `SYNTHETIC_STATUS`, `REAL_STATUS`, `SYNTHETIC_BANNER`), `tools/aiglass/anonymize.py`(토큰 16 hex), `firmware/README.md`(프로토콜, 테스트 벡터), `firmware/node_wifi/main/main.c`·`firmware/node_ble/main/main.c`(`obs`/`hb` 필드 형식), `data/README.md`, `data/raw/EXP-0000-example/`, `experiments/EXP-001/config.json`, `devices/hardware_plan.md` §3.1.
- 외부 근거는 새로 인용하지 않았다. 설계 근거는 `knowledge/hw_abstraction_prior_art.md`, `knowledge/transport_timesync.md`(위 기획 문서들이 인용한 노트)를 따른다.
