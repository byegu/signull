# 07. 저장·서버·API·대시보드·배포/운영·품질 전략 (세부 기획)

> 작성 2026-10-19. **세부 기획**이다. 측정값은 없다. 지연·처리량·크기·보존 기간 수치는 적지 않고, 설정 키에 "실측 후" 또는 "미결정"으로 둔다.
> 상위 문서: [`../planning/ingest_server_ui.md`](../planning/ingest_server_ui.md) §6–§9·§11, [`../planning/detection_privacy_quality.md`](../planning/detection_privacy_quality.md) §3·§5, [`../planning/architecture.md`](../planning/architecture.md) C09·C15·C16·C19, [`../decisions.md`](../decisions.md).
> 이 문서가 따르는 결정: G-02(코드 위치 미정 → 언어·위치 독립 명세), G-03(프로세스 3후보 모두 유지), G-04(JSONL 원시 기록 + SQLite 조회), G-05(시행 단위), G-06(기기 시각+노드별 오프셋), G-07(실험 키), G-08(구역 내 안경 1대), G-09(좌표+구역), G-10(BLE·Wi-Fi 따로+결합), G-12(설정 형식 JSON), G-13(원격 서버+폰 릴레이, 릴레이 방식 3후보), G-15(대시보드·푸시 기술 모두 후보), G-16(제3자 관측은 서버에서 제외, 출력은 "glasses"만), X-01(시간 필드명), X-04(제3자 관측은 Recorder 뒤에서 분석·표시 제외), G-18(법규 확인 완료 — 사용자 진술).
> 표기: 타입은 의사 타입이다(`str`, `int`, `float`, `bool`, `ms`=정수 밀리초 UTC epoch, `obj`, `list<T>`, `?`=선택). 코드는 없다.

---

## 1. 범위·책임

### 포함

| 영역 | 이 문서가 정하는 것 |
|---|---|
| 저장(C15) | 디렉터리 배치, JSONL 원시 기록 줄 형식·세그먼트 회전·무결성, SQLite 표·인덱스, 파생 데이터 분리, 보존·파기 절차의 틀(기간 값은 미결정) |
| Recorder(C09) | 무엇을 언제 어떤 순서로 쓰는지, 장애 시 동작, 재생기(C02)와의 계약 |
| 실시간/재분석 동일 경로 | 파이프라인 조립 규칙, `run` 개념, 재현 조건(시계 tick 기록 포함) |
| 서버 런타임 | 논리 구성요소와 3개 프로세스 후보(G-03)에 대한 배치, 단일 쓰기 규칙, 시작·정지·재시작 |
| API | 자원, 메서드, 요청·응답 필드, 오류 형식, 실시간 푸시 메시지(전송 기술 무관) |
| 대시보드 | 기능 목록(평면도, 센서 상태, 실시간 추정·불확실도·구역, 시행 제어, 재생). 기술 선택은 하지 않음 |
| 보안 | 후보 비교와 어느 후보든 지켜야 할 최소 조건 |
| 배포·운영 | 원격 서버+폰 릴레이 구성, 설정·비밀·실험 키 취급, 로그, 감시, 백업·복구·파기 명령 |
| 품질 | 전 구성요소 공통 시험 계층(단위/계약/시나리오 회귀/종단), 하드웨어 없는 CI |

### 제외 (다른 세부 문서·구성요소 책임)

- 봉투 디코딩·Privacy gate 규칙 자체(C08), 시간 정렬 알고리즘(C10), 창·워터마크(C11), 탐지 규칙(C12), 위치 추정·구역 매핑·지표 공식(C13·C14), 시뮬레이터(C01). 이 문서는 그 **출력을 저장·전달·표시**하는 쪽만 다룬다.
- 폰 릴레이 앱 내부 구현(릴레이가 지켜야 할 계약만 §6.4에 적음), 펌웨어 변경.
- 기종 분류(G-14), 사람 식별·추적, 원본 MAC·페이로드·SSID·기기 이름·IP 저장.

---

## 2. 관련 요구사항 ID

| 출처 | ID | 이 문서에서 다루는 곳 |
|---|---|---|
| ingest_server_ui | ING-FR-02 | §4.3, §7 E2E |
| | ING-FR-05 | §3.1 `t_server_ms`·`transport` |
| | ING-FR-08 | §3.1 `(observer_id, boot_id, seq)` 보존(중복 판정은 C07) |
| | ING-FR-09 | §3.3 `sensor_status`, §4.6 대시보드 |
| | ING-FR-10 | §3.1, §4.1 (추가 전용·파생 분리) |
| | ING-FR-11 | §4.3 |
| | ING-FR-12 | §4.8 `export-csv` |
| | ING-FR-13 | §3.4, §3.5 |
| | ING-FR-14 | §4.6 |
| | ING-FR-15 | §3.3 `runs.manifest_json` |
| | ING-NFR-01·04·05·06·07 | §4.3, §4.4, §4.1, §4.7, §7 |
| architecture | ARC-FR-06·07·12·13 | §4.2, §4.3, §3.3, §3.3 |
| | ARC-NFR-01·02·04·05 | §7, §4.3, §3.4 배너 필드, §4.7 |
| detection_privacy_quality | PRV-FR-02·05·06·07 | §4.5, §4.6, §4.8, §4.6 |
| | QA-FR-01~07 | §7 |
| | DET-FR-04 | §3.3 `estimates.ruleset_hash` |
| localization | LOC-FR-08·09 | §3.3 `estimates.modality_set`, `metrics` |
| simulation_replay | SIM-FR-09 | §4.2 (세그먼트 SHA-256 확인) |

이 문서 안의 항목 번호(`T-xx`, `F-xx`, `E-xx`)는 이 문서 안에서만 쓰는 참조 번호이며 planning 요구사항 ID가 아니다.

---

## 3. 인터페이스·데이터 정의

### 3.0 식별자와 계층

```
experiment(exp_id) ─< session(session_id) ─< trial(trial_id)        ← 시행 단위(G-05)
                         │
                         ├─ raw/ 세그먼트(JSONL, 추가 전용)          ← 원시 기록(진본)
                         └─ run(run_id) ─< window ─< estimate       ← 파생(SQLite, 다시 만들 수 있음)
```

| ID | 형식 | 만드는 쪽 | 비고 |
|---|---|---|---|
| `exp_id` | `EXP-###` | 실험 설정 | 기존 규칙 |
| `session_id` | `<exp_id>-S<YYYYMMDD>-<n>` | 서버(세션 시작 API) | 실측·합성 공통 |
| `trial_id` | `<session_id>-T<n>` | 서버(시행 시작 API) 또는 시뮬레이터 시나리오 | |
| `run_id` | `R<YYYYMMDDThhmmss>-<짧은 해시>` | 파이프라인 실행마다 | 실시간 1회 = run 1개, 재분석 1회 = run 1개 |
| `seg_no` | 정수, 1부터 | Recorder | 세션 안에서 증가 |
| `rec_seq` | 정수, 1부터 | Recorder | 세션 안 전체 기록 순번(세그먼트를 넘어 연속) |

### 3.1 JSONL 원시 기록 줄 (`rec_v` = 1)

한 줄 = UTF-8 JSON 객체 1개 + `\n`. 줄 안에 개행 없음. 키 순서는 의미 없음(재생기는 키로 읽음). **Privacy gate를 통과한 뒤, 시간 정렬 전**의 레코드다(`ingest_server_ui.md` §6 "원본 이벤트는 변경 없이").

공통 머리 필드(모든 줄):

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `rec_v` | int | ✓ | 기록 줄 형식 판. 재생기는 모르는 주 판이면 거부 |
| `rec` | str | ✓ | 줄 종류(아래 표) |
| `rec_seq` | int | ✓ | 세션 안 기록 순번. 재생 순서의 기준 |
| `session_id` | str | ✓ | |
| `t_server_ms` | ms | ✓ | 서버(또는 sim/replay에선 모의 시계)가 받은 시각. `Clock` 포트 값(ARC-FR-07) |
| `synthetic` | bool | ✓ | 합성 여부 |
| `data_status` | str | ✓ | `real` / `synthetic` / `real_modified`(실측 변형). 세션 머리와 같아야 함 |

`rec` 종류별 필드:

| `rec` | 의미 | 추가 필드(필수 ✓ / 선택 ?) |
|---|---|---|
| `head` | 세그먼트 첫 줄 | ✓`seg_no`, ✓`exp_id`, ✓`mode`(`live`/`sim`), ✓`config_hash`(sha256, 비밀 제외), ✓`schema_version`(이벤트 스키마 판), ?`prev_seg_sha256`, ?`key_ref`(키 **이름표** 문자열, 키·키 해시 아님) |
| `obs` | 관측 1건 | ✓`transport`(`serial/mqtt/http/ws/udp/phone/sim/csv`), ✓`source_id`, ✓`observer_id`, ?`boot_id`, ?`seq`, ✓`t_device_ms`, ?`t_device_utc_ms`, ?`relay_id`, ?`t_relay_ms`, ✓`modality`, ✓`device_token`(16 hex), ✓`rssi_dbm`, ?`channel`, ?`ble_*`, ?`wifi_*` (`architecture.md` §5 필드명, 시간 필드는 X-01 결정 이름) |
| `hb` | 센서 하트비트 | 머리 필드 + `transport, source_id, observer_id, boot_id?, seq?, t_device_ms, relay_id?, t_relay_ms?` + ?`n_rx`, ?`n_out`, ?`n_drop`, ?`n_filtered`, ?`q_free` |
| `hello` | 센서 시작 알림 | `obs`와 같은 출처 필드 + ?`fw_version` |
| `src` | 어댑터·전송 계층 상태(입력 사실) | ✓`source_id`, ✓`event`(`connected/disconnected/will/error/resumed`), ?`observer_id`, ?`reason_code` |
| `ctl` | 운영자 제어(입력 사실) | ✓`action`(`session_start/session_stop/trial_start/trial_stop/trial_abort/truth_mark`), ?`trial_id`, ?`truth`{`x`,`y`: float m, `zone_id`?: str, `grid_point`?: str}, ?`rep`: int, ?`note_code`: str(자유 문장 금지) |
| `tick` | 시계 진행 표지 | 필드 없음. 입력이 없을 때도 stale/offline·창 확정이 재현되도록 `storage.tick_interval_ms` 마다 기록 |
| `rej` | Privacy gate·디코더 거부 **건수** | ✓`reason_code`, ✓`count`, ?`source_id`. 거부된 메시지의 내용·키 이름 값은 쓰지 않음 |
| `tail` | 정상 종료 시 세그먼트 마지막 줄 | ✓`n_lines`(자신 제외), ✓`reason`(`rotate/session_stop/shutdown`) |

- 금지: `mac`, `bd_addr`, `addr`, `payload`, `ssid`, `local_name`, `name`, `ip`, 기기 이름 원문, MAC 형태 값(`tools/aiglass/schema.py` 의 `FORBIDDEN_COLUMNS`·`MAC_RE` 와 같은 목록). Recorder는 쓰기 직전 같은 검사를 **한 번 더** 하고, 걸리면 그 줄을 쓰지 않고 `rej`(reason `recorder_guard`)로 계수 + 오류 로그(내용 없이).
- 시간 필드명은 X-01 결정(2026-10-19)을 따른다: 기기 시각 `t_device_ms`, 서버 수신 시각 `t_server_ms`. 현행 펌웨어는 `t_dev_ms`를 내보낸다(현행 펌웨어 이름, 새 이름 `t_device_ms`로 변경 예정 — 펌웨어 수정 필요, 미구현). 전환기 동안 L0 입력의 `t_dev_ms`는 디코더가 `t_device_ms`로 매핑하고, 원시 기록에는 새 이름만 쓴다.
- 제3자 관측(규칙 비일치)은 **결정(2026-10-19, X-04): Recorder 뒤에서 분석·표시 제외**한다. 원시 JSONL에는 Privacy gate(G1–G6)를 통과한 토큰화된 최소 필드의 `obs` 줄로 기록되고, 파생 표(SQLite)·API·푸시·대시보드·CSV 내보내기에는 나오지 않으며 건수만 `counters`에 남는다(§3.3). 대상 판정은 규칙 집합(`ruleset_hash`)에 따른 **파생**이므로 `obs` 줄에 대상 여부 필드를 두지 않고, 재분석 run마다 그 run의 규칙으로 다시 판정한다 — 규칙을 바꾼 재분석에서 다시 판정 가능. 규칙 집합이 비어 있으면 기록은 되고 분석에서는 전부 제외 + `ruleset_empty` 경고. 0단계용 특성 파악 모드(X-05)는 별도 세부 기획 예정. 원시에 남은 제3자 관측의 보존 기한은 미결정(S-10, G-18).
- 센서 상태 판정 결과(online/stale/offline)는 **파생**이므로 원시 기록에 쓰지 않는다. 원시에는 판정의 입력(`hb`, `src`, `tick`)만 둔다.

### 3.2 파일 배치

```
<data_root>/
  <exp_id>/
    sessions/<session_id>/
      session.json                 ← 세션 머리(시작 시 1회 쓰고, 종료 시 새 파일로 교체: 아래)
      raw/seg-000001.jsonl         ← 열린 세그먼트(쓰는 중)
      raw/seg-000001.jsonl.sha256  ← 닫힐 때 생성(한 줄: "<hex>  seg-000001.jsonl")
      raw/segments.jsonl           ← 닫힌 세그먼트 목록(추가 전용, 줄당 1 세그먼트)
    index.sqlite (+ -wal, -shm)    ← 조회용 파생 DB(실험 단위)
    runs/<run_id>/manifest.json    ← run manifest(사본, SQLite와 같은 내용)
    exports/<run_id>/observations.csv, trials.csv   ← ING-FR-12 내보내기
```

- `session.json` 필드: `session_id, exp_id, mode, data_status, synthetic, started_at_ms, ended_at_ms?, config_hash, layout_hash, ruleset_hash, key_ref?, sources[]{source_id, transport}`. 종료 시 `session.json.tmp`에 쓰고 원자적 이름 바꾸기.
- `segments.jsonl` 한 줄: `seg_no, file, sha256, n_lines, rec_seq_first, rec_seq_last, t_server_first_ms, t_server_last_ms, closed_reason`.
- `index.sqlite`는 **진본이 아니다**. 언제든 `raw/`와 run 설정으로 다시 만든다(§4.8 `rebuild-index`). 그래서 SQLite 손상은 데이터 손실이 아니다.
- WAL 파일은 같은 컴퓨터 로컬 디스크에만 둔다(네트워크 파일시스템 불가) [`knowledge/transport_timesync.md`, SQLite WAL].

### 3.3 SQLite 표·인덱스 (파생)

| 표 | 열(타입, 키) | 채우는 쪽 | 인덱스 |
|---|---|---|---|
| `sessions` | `session_id` TEXT PK, `exp_id`, `mode`, `data_status`, `synthetic` INT, `started_at_ms` INT, `ended_at_ms` INT?, `config_hash`, `layout_hash`, `ruleset_hash`, `key_ref`? | 세션 API | `(exp_id, started_at_ms)` |
| `segments` | `session_id`, `seg_no` INT, `file`, `sha256`?, `n_lines`?, `rec_seq_first`, `rec_seq_last`?, `t_server_first_ms`, `t_server_last_ms`?, `closed` INT; PK(`session_id`,`seg_no`) | Recorder | `(session_id, t_server_first_ms)` |
| `trials` | `trial_id` PK, `session_id`, `rep` INT?, `truth_x` REAL?, `truth_y` REAL?, `truth_zone` TEXT?, `grid_point` TEXT?, `t_start_ms`, `t_end_ms`?, `status`(`running/done/aborted`) | `ctl` 줄 처리 | `(session_id, t_start_ms)` |
| `runs` | `run_id` PK, `session_id`, `kind`(`live/reanalysis`), `config_hash`, `code_version`, `aligner_id`, `window_cfg_json`, `method_ids_json`, `source_kind`, `synthetic` INT, `data_status`, `started_at_ms`, `finished_at_ms`?, `status`(`running/done/failed`), `manifest_json` | 파이프라인 | `(session_id, started_at_ms)` |
| `windows` | `run_id`, `window_id` INT, `t_start_ms`, `t_end_ms`, `t_finalized_ms`, `n_events` INT, `n_late` INT, `online_observers_json`; PK(`run_id`,`window_id`) | C11 출력 | `(run_id, t_start_ms)` |
| `estimates` | `run_id`, `window_id`, `modality_set`(`ble/wifi/fused`), `method_id`, `smoothed` INT, `status`(`ok/insufficient_sensors/no_detection/degenerate`), `x` REAL?, `y` REAL?, `uncertainty_json`?, `zone_id`?, `n_sensors_used` INT, `calibration_id`?, `ruleset_hash`, `trial_id`?; PK(`run_id`,`window_id`,`modality_set`,`method_id`,`smoothed`) | C13 출력 | `(run_id, method_id, modality_set, window_id)`, `(trial_id)` |
| `sensor_status` | `run_id`, `observer_id`, `t_ms`, `state`(`unknown/online/stale/offline`), `boot_id`?, `offset_ms` REAL?, `offset_err_ms` REAL?, `seq_gap_total` INT, `n_drop_total` INT? | C07·C10 출력(상태 **변화** 시점만) | `(run_id, observer_id, t_ms)` |
| `counters` | `run_id`, `t_bucket_ms`, `name`, `value` INT; PK(`run_id`,`t_bucket_ms`,`name`) | 각 단계 | PK |
| `metrics` | `run_id`, `scope`(`all/trial/grid_point/condition`), `scope_key`, `modality_set`, `method_id`, `smoothed`, `metric`, `value` REAL?, `n` INT, `ci_json`? | C14 출력 | `(run_id, metric)` |
| `schema_meta` | `key` PK, `value` | 생성 시 | — |

- `estimates`에 들어가는 것은 탐지 규칙을 통과한 대상(안경) 몫뿐이다(PRV-FR-04). 대상 키(`device_token`)는 이 표에 두지 않는다 — 출력은 "glasses" 하나(G-16, G-08 구역 내 1대).
- `uncertainty_json`: `{"kind": str, ...}`. `kind`와 내부 필드는 localization 세부 문서(LOC-D-05) 정의를 그대로 담는다. 이 문서는 해석하지 않고, 대시보드는 `kind`별 그리기 함수를 등록해 쓴다(§4.6).
- `counters.name` 예: `rx_total`, `rej.<reason_code>`, `dup`, `late`, `seq_gap`, `third_party_excluded`(X-04: 원시엔 기록, 파생에서 제외된 건수), `recorder_guard`. `t_bucket_ms` 폭은 `storage.counter_bucket_ms`(실측 후).
- 파생 표에는 원시 `obs` 내용을 복사하지 않는다. 이벤트 단위 조회가 필요하면 `segments`로 파일·범위를 찾아 JSONL을 읽는다(인덱스 크기 억제). 이 경로로 읽은 이벤트도 파생·화면으로 낼 때는 run의 규칙으로 제3자 관측을 제외한다(X-04).

### 3.4 API (HTTP, JSON, 경로 접두사 `/api/v1`)

공통:
- 응답 본문은 항상 `{"data": ..., "meta": {...}}` 또는 `{"error": {...}}`.
- `meta`: `api_v`(int), `synthetic`(bool), `data_status`(str), `banner`(str?, 합성·실측 변형이면 `SYNTHETIC_BANNER` 또는 "실측 변형" 문구), `next_cursor`(str?).
- 오류: `{"error": {"code": str, "message": str(사람용, 입력값 원문 포함 금지), "field"?: str}}`. HTTP 상태: 400 형식, 401 인증, 403 권한, 404 없음, 409 상태 충돌(이미 실행 중 등), 413 너무 큼, 422 의미 오류(봉투 판 모름 등), 429 과다, 503 준비 안 됨.
- 목록은 `limit`(최대 `api.page_limit_max`, 실측 후)와 `cursor`(불투명 문자열). 시간 범위는 `from_ms`, `to_ms`(반열림 `[from, to)`).
- 권한 역할: `viewer`(읽기), `operator`(세션·시행·재분석 제어), `ingest`(수집 입구 전용). 인증 방식은 §4.5·미결정 S-05.

| 메서드·경로 | 역할 | 요청 | 응답 `data` |
|---|---|---|---|
| `GET /health` | 없음 | — | `{status:"ok"}` (프로세스 생존만) |
| `GET /ready` | 없음 | — | `{ready: bool, checks: {store, recorder, sources, disk}}` 각 `ok/fail` |
| `GET /layout` | viewer | `?exp_id` | `{area:{w_m,h_m}, origin:"C1", sensors:[{observer_id, modality, x,y,z}], zones:[{zone_id, polygon:[[x,y],...]}]}` — 설정에서 읽음, 하드코딩 금지 |
| `GET /sessions` | viewer | `?exp_id&from_ms&to_ms&limit&cursor` | `[Session]` (§3.3 `sessions` 열) |
| `POST /sessions` | operator | `{exp_id, mode:"live"\|"sim", data_status, sources:[{source_id, transport, params_ref?}], scenario_ref?}` | `Session` |
| `GET /sessions/{sid}` | viewer | — | `Session + {trials_count, active_run_id?}` |
| `POST /sessions/{sid}/stop` | operator | — | `Session`(ended) |
| `GET /sessions/{sid}/trials` | viewer | — | `[Trial]` |
| `POST /sessions/{sid}/trials` | operator | `{truth:{x,y,zone_id?,grid_point?}, rep?}` | `Trial`(running). 진행 중 시행이 있으면 409 |
| `POST /trials/{tid}/stop` / `/abort` | operator | — | `Trial` |
| `GET /sensors` | viewer | `?session_id&run_id?` | `[{observer_id, modality, state, last_t_server_ms, boot_id?, offset_ms?, offset_err_ms?, seq_gap_total, n_drop_total?, x,y}]` |
| `GET /estimates` | viewer | `?run_id&from_ms&to_ms&method_id?&modality_set?&smoothed?&limit&cursor` | `[Estimate]` (§3.3 `estimates` 열 + `t_start_ms,t_end_ms`) |
| `GET /estimates/latest` | viewer | `?session_id&method_id?&modality_set?` | `Estimate?` |
| `GET /stats` | viewer | `?run_id&from_ms&to_ms&bucket_ms?` | `[{t_bucket_ms, name, value}]` + 요약 `{late_ratio, finalize_lag_ms_p50?}`(계산값만, 목표값 없음) |
| `GET /runs` · `GET /runs/{rid}` | viewer | `?session_id` | `[Run]` · `Run + manifest` |
| `POST /runs` | operator | `{session_id, config_ref \| config_overrides:{window?, aligner?, localization?}, speed:"max"}` | `Run`(running, kind=reanalysis). 비동기, 상태는 `GET /runs/{rid}` |
| `GET /runs/{rid}/metrics` | viewer | `?scope&method_id?&modality_set?` | `[Metric]` |
| `POST /ingest` | ingest | 봉투 v1 1건 또는 `{items:[봉투...]}`(배치 허용 여부 미결정 D3 → 둘 다 받음) | 202 `{accepted:int, rejected:{<reason_code>:int}}`. 거부 내용 되돌려 주지 않음 |
| `GET /stream` | viewer | `?session_id&types=estimate,sensor,...&since=<stream_seq>?` | 푸시 메시지 스트림(§3.5). 전송 기술은 미결정 |
| `GET /stream/poll` | viewer | `?session_id&after=<stream_seq>&limit` | `[PushMessage]` — 폴링 후보이자 다른 후보의 장애 대비 경로 |

- 쓰기 API는 모두 `ctl` 줄로 원시 기록에 남는다(재생 시 시행 경계 재현). `POST /runs`는 원시 기록을 바꾸지 않는다.
- `POST /ingest`는 `PhoneRelaySource`/`HttpSource`의 서버 쪽 입구다. MQTT·WebSocket·UDP 입구는 같은 디코더로 이어지고 이 API와 같은 계수를 남긴다.

### 3.5 푸시 메시지 (`PushMessage`)

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `stream_seq` | int | ✓ | 세션 안 단조 증가. 재연결 시 `since`로 이어 받기(SSE `Last-Event-ID`와 대응) |
| `type` | str | ✓ | `estimate` / `sensor` / `window` / `trial` / `session` / `run` / `alive` |
| `t_ms` | ms | ✓ | 서버 시각(재생 중이면 모의 시각) |
| `session_id`, `run_id` | str | ✓ | |
| `synthetic`, `data_status` | | ✓ | 배너용 |
| `body` | obj | ✓ | `estimate`=Estimate, `sensor`=센서 상태 1건, `window`={window_id, n_events, n_late, finalize_lag_ms}, `trial`=Trial, `session`=Session, `run`={run_id,status,progress?}, `alive`={} |

- 서버는 세션별 최근 `api.push_buffer_len`(실측 후)개를 보관해 `since` 이어 받기를 처리하고, 범위를 벗어나면 `type=session` + `body.resync=true`를 보내 클라이언트가 GET으로 다시 읽게 한다.

### 3.6 관리 명령(CLI, `make` 대상으로 노출)

| 명령 | 입력 | 동작 | 종료 코드 |
|---|---|---|---|
| `serve` | 배포 설정 경로 | 서버 시작(§4.4) | 0 정상 / 2 설정 오류 |
| `reanalyze` | `session_id`, 설정 경로 | §4.3 재분석 run 1회(API 없이) | 0 / 2 데이터 오류 |
| `verify-store` | `exp_id` 또는 `session_id` | 세그먼트 sha256·`rec_seq` 연속성·금지 필드 검사 | 0 / 2 불일치 |
| `rebuild-index` | `exp_id` | `index.sqlite`를 원시 기록과 기존 run 설정으로 다시 생성 | 0 / 2 |
| `export-csv` | `run_id` | `observations.csv`·`trials.csv` 내보내기(ING-FR-12) | 0 / 2 |
| `purge` | `exp_id`, 대상(`raw/derived/logs`) | 보존 정책 적용·파기 기록(§4.8). 대화식 확인 필수 | 0 / 2 |

종료 코드 2 = 데이터·설정 오류(기존 `tools/` 규칙 DataError와 같은 의미).

---

## 4. 동작 상세

### 4.1 Recorder

정상 흐름:
1. 세션 시작(`ctl session_start` 처리) → `session.json` 작성 → `seg-000001.jsonl` 열고 `head` 줄.
2. Privacy gate를 통과한 이벤트를 **받은 순서대로** 한 줄씩 추가. `rec_seq`는 Recorder가 붙인다(하나의 쓰기 주체, §4.4).
3. `storage.tick_interval_ms`마다 `tick` 줄(`t_server_ms`=Clock 현재값). 입력이 있는 동안에도 쓴다(재현에 필요한 판단 시점을 고정).
4. 플러시: `storage.flush_policy`(`per_line` / `interval`)와 `storage.flush_interval_ms`(실측 후). 플러시 단위는 항상 **완결된 줄**.
5. 회전: `segment_max_bytes` 또는 `segment_max_duration_s` 초과 시(둘 다 실측 후), 또는 세션 종료 시 → `tail` 줄 → 플러시·동기화 → sha256 계산 → `.sha256` 파일 → `segments.jsonl` 추가 → 다음 세그먼트 `head`(`prev_seg_sha256` 포함).
6. 세션 종료 → 마지막 세그먼트 닫기 → `session.json` 갱신.

오류·경계:
| 상황 | 동작 |
|---|---|
| 서버 비정상 종료 후 재시작 | 열린 세그먼트는 **수정하지 않는다**. 마지막 줄이 `\n`으로 끝나지 않으면 그 꼬리는 재생기가 버리고 `truncated_tail` 계수. 해당 세그먼트에 `.sha256`을 이때 만들고 `segments.jsonl`에 `closed_reason:"recovered"`. 세션이 살아 있으면 새 세그먼트로 이어 쓰고 `rec_seq`는 마지막 완결 줄 다음 번호부터 |
| 디스크 쓰기 실패 | 수집 입구는 503(`/ingest`)·어댑터 중지 신호, `ready=false`, 오류 로그·경보. 메모리에 무한정 쌓지 않음(`recorder.max_pending`, 실측 후 — 넘으면 버리고 `recorder_dropped` 계수) |
| 디스크 여유 부족 | `monitoring.disk_free_min_bytes`(실측 후) 미만이면 새 세션 시작 거부(409 `disk_low`) |
| 금지 필드 감지(가드) | §3.1 참조. 줄을 쓰지 않음 |
| 시계 역행(`t_server_ms` 감소) | 그대로 기록(사실 기록). 재생은 `rec_seq` 순서를 따르고 모의 시계는 `max(지금까지 t_server_ms)`로 진행(§4.2) |
| 재생·재분석 run | Recorder **끔**(원시 기록은 한 세션에 한 번만 생김). `recorder.enabled`는 mode가 live/sim일 때만 참 |

### 4.2 재생기(C02)와의 계약

- 입력: `session_id` → `segments.jsonl` 순서대로 세그먼트를 읽는다. 닫힌 세그먼트는 sha256 확인(SIM-FR-09), 불일치면 거부(종료 코드 2).
- 순서: `rec_seq` 오름차순. 빠지거나 겹친 `rec_seq`는 `verify-store` 오류.
- 모의 시계(FakeClock): 줄을 낼 때마다 `now = max(now, t_server_ms)`. 배속 재생은 `now` 차이를 배율로 나눠 벽시계 대기, 최대 속도는 대기 없음 — 어느 경우든 파이프라인이 보는 `Clock` 값은 같다(결정성).
- `head`·`tail`·`rej`는 파이프라인에 넘기지 않고 계수만 복원. `obs/hb/hello/src/ctl/tick`은 넘긴다.
- 합성·실측 상태는 원 기록을 승계, 재생 중 고장 주입이 있으면 `data_status=real_modified`(simulation_replay.md 재생기 상태 승계 원칙).

### 4.3 실시간 vs 재분석 — 같은 코드 경로

```
Pipeline(config, Source, Clock, Sinks)
  live:        Source = 실장비/시뮬레이터 어댑터들, Clock = 시스템 시계(sim은 시뮬레이터 시계), Sinks = [Recorder, StoreWriter, PushHub]
  reanalysis:  Source = ReplaySource(session), Clock = FakeClock(기록 t_server_ms), Sinks = [StoreWriter(new run_id), PushHub(선택)]
```

규칙:
1. 파이프라인 내부(디코더 이후~위치·평가)는 두 경우 **같은 구현**을 쓴다. 분기는 조립 시점의 Source·Clock·Sinks 선택뿐(ARC-FR-03).
2. 파이프라인 안의 시간 판단(stale/offline, 창 확정, 워터마크)은 오직 `Clock` 값과 입력 줄로만 한다. 별도 타이머 스레드가 판단하지 않는다 — 타이머는 `tick` 레코드를 만들어 **입력으로** 넣는다. 그래서 live 판단 = 재생 판단.
3. 재분석 run은 원 run과 다른 `run_id`를 받고 원 run 결과를 덮어쓰지 않는다. 같은 설정·코드 판으로 재분석하면 원 live run과 `estimates`·`windows`·`sensor_status`가 같아야 한다(시험 T-30).
4. 난수를 쓰는 단계(추적 입자 필터 등)는 run 설정의 seed만 쓴다.
5. 재분석은 서버 실행 중에도 가능(`POST /runs`) — 단, SQLite 쓰기는 §4.4 단일 쓰기 주체를 통한다.

### 4.4 서버 런타임과 프로세스 후보

논리 구성요소(어느 후보든 같다):

| 구성요소 | 책임 | 상태 |
|---|---|---|
| IngressGateway | 전송별 입구(HTTP `/ingest`, MQTT 구독, WS, UDP, serial). 봉투 형식 파싱 전 크기·속도 제한 | 연결 상태 |
| Core | 디코더 → Privacy gate → (Recorder) → TimeAlign → Window → Detect → Locate → Track/Zone → Evaluate | 파이프라인 상태 |
| Recorder | §4.1 | 열린 세그먼트 |
| StoreWriter | SQLite 쓰기(**프로세스 전체에서 유일한 쓰기 주체**) | 쓰기 큐 |
| ApiServer | §3.4 읽기 API, 제어 API를 Core 명령으로 변환 | 없음(읽기는 SQLite 읽기 연결) |
| PushHub | §3.5 버퍼·구독자 관리 | 세션별 링 버퍼 |
| RunManager | 재분석 run 큐 실행(Core 인스턴스 추가 생성) | run 상태 |

후보별 배치(G-03, 셋 다 가능해야 함):

| 후보 | 배치 | 경계 메시지 | 이 문서 설계가 요구하는 것 |
|---|---|---|---|
| A. 단일 프로세스 + 메모리 큐 | 전부 한 프로세스, 구성요소 사이 메모리 큐 | 메모리 객체 | 큐는 상한(`runtime.queue_max`, 실측 후)과 넘침 계수를 가짐 |
| B. 어댑터 별도 프로세스 | IngressGateway(전송별)가 별도 프로세스 → 로컬 IPC(표준 입출력/로컬 소켓)로 Core | **§3.1 JSONL 줄 형식**(단 `rec_seq`·`session_id`는 Core가 붙임) | 어댑터 프로세스는 디스크·SQLite에 쓰지 않음. 연결 끊김은 Core가 `src` 레코드로 기록 |
| C. MQTT 내부 버스 | 어댑터 → 브로커 토픽 → Core 구독; Core 결과 → 토픽 → ApiServer/PushHub | 입력 쪽 = §3.1 줄 형식, 출력 쪽 = §3.5 `PushMessage` | 브로커는 기록 진본이 아님. Recorder·StoreWriter는 Core 쪽 단일 프로세스. QoS·재전달 중복은 `(observer_id,boot_id,seq)`로 C07이 제거 |

공통 불변 조건:
- Privacy gate의 **권위 있는 검사는 Core 안**에서 한다(어댑터가 미리 검사해도 생략 불가).
- Recorder와 StoreWriter는 세션당/DB당 하나의 쓰기 주체. 후보 B·C에서도 이 둘을 여러 프로세스로 나누지 않는다.
- 경계 메시지 형식이 원시 기록 형식과 같으므로, 어떤 후보에서 만든 기록이든 같은 재생기로 재생된다.

시작·정지:
1. 시작: 배포 설정 읽기 → 비밀 파일 존재·권한 확인(값은 로그 금지) → 데이터 디렉터리 쓰기 가능·여유 확인 → `index.sqlite` 열기(스키마 판 다르면 `rebuild-index` 안내 후 종료 2) → 열린 채 남은 세그먼트 복구(§4.1) → API·입구 열기 → `ready=true`.
2. 정상 정지: 입구 닫기 → 큐 비우기(`runtime.drain_timeout_ms`, 실측 후) → 진행 중 시행 `trial_abort`(`ctl`, reason shutdown) → 세그먼트 `tail`·닫기 → SQLite 체크포인트 → 종료.
3. 활성 세션이 있는 채 재시작되면 세션은 이어진다(같은 `session_id`, 새 세그먼트). 진행 중이던 시행은 `aborted`로 남고 운영자가 다시 시작한다.

### 4.5 보안 (후보와 최소 조건)

후보(G-15 보안 미결정 → 미결정 S-05):

| 후보 | 범위 | 장점 | 단점 |
|---|---|---|---|
| A. 인증 없음(LAN 전용) | 개발·현장 노트북 | 단순 | 원격 서버(G-13)에 쓸 수 없음 |
| B. 토큰(헤더) | 역할별 토큰 | 단순, 표준 라이브러리로 가능 | TLS 없으면 토큰·데이터 노출 |
| C. TLS + 토큰 | 원격 서버 | 전송 보호 | 인증서 발급·갱신, ESP32 직결 시 펌웨어 부담(폰 릴레이면 TLS는 폰~서버 구간) |
| D. 역방향 프록시가 TLS·인증 담당 | 원격 서버 | 서버 코드 단순 | 외부 프로그램 설정·운영 |
| MQTT 쪽 | 평문 / 사용자 인증 / TLS | detection D-07 | 같음 |

어느 후보든 지킬 최소 조건:
1. 역할 분리: `ingest` 자격으로는 읽기·제어 불가, `viewer`로는 쓰기 불가.
2. 자격 증명은 설정 JSON·저장소에 넣지 않고 **비밀 파일 경로**(`security.secrets_file`)로만 참조. 비교는 상수 시간. 로그·오류 응답·manifest·`config_hash`에 포함 금지.
3. 원격 노출 시 B 단독 금지(전송 구간 보호 필요) — 이는 C 또는 D를 요구하지만 어느 쪽인지는 미결정.
4. 입구 보호: 요청 크기 상한(`api.ingest_max_bytes`), 속도 상한(`api.ingest_rate_limit`), 둘 다 실측 후. 넘치면 413/429 + 계수.
5. 접속 IP·User-Agent는 저장·로그하지 않는다(IP는 금지 필드). 속도 제한에 필요하면 메모리에서만 쓰고 버린다.
6. CORS는 대시보드 출처만 허용(`api.allowed_origins`, 배포별).

### 4.6 대시보드 기능

기술(정적 HTML+JS / 프레임워크 / Grafana / 정적 SVG)과 푸시 방식(SSE / WebSocket / 폴링)은 모두 후보(G-15). 아래 기능은 §3.4·§3.5 API만으로 구현 가능해야 한다.

| ID | 기능 | 데이터 출처 | 표시 규칙 |
|---|---|---|---|
| F-01 | 2D 평면도 | `GET /layout` | 구역 크기·센서 좌표·구역 다각형을 설정에서 그림. 원점 C1. 1 m 격자선(격자점 목록이 설정에 있으면 표시) |
| F-02 | 센서 상태 | `GET /sensors` + `sensor` 푸시 | 센서별 상태 색(unknown/online/stale/offline), 마지막 수신 경과, 오프셋·추정 오차, 유실(`seq_gap_total`)·`n_drop`. BLE·Wi-Fi 노드 구분. 창별 사용 가능 센서 수 |
| F-03 | 실시간 추정 | `estimate` 푸시, `GET /estimates/latest` | 점 + 불확실도(`uncertainty.kind`별 그리기 함수: 예 원·타원·격자 확률 — 정의는 LOC-D-05) + 해당 구역 강조. `status≠ok`면 점 대신 사유 표시. `modality_set`(ble/wifi/fused)·`method_id` 선택. 최근 `dashboard.tail_s`(실측 후)초 꼬리만, 장기 경로 누적 표시 없음 |
| F-04 | 시행 제어 | `POST /sessions`, `/trials`, `/stop`, `/abort` | operator만. 세션 시작(모드·data_status·소스), 격자점/정답 위치 선택 → 시행 시작·종료·중단. 진행 중 시행·반복 번호 표시. 디스크 부족이면 버튼 비활성 + 사유 |
| F-05 | 재생 | `GET /runs`, `/estimates`(범위), `/sensors?run_id`, `/sessions/{sid}/trials` | 세션·run 선택, 시간 슬라이더, 배속, 정답 위치 오버레이와 오차 선, 시행 경계 표시. 재생은 저장된 파생 결과를 읽어 그린다(재계산 아님). 재계산이 필요하면 `POST /runs` |
| F-06 | 품질 표시 | `GET /stats`, `window` 푸시 | 거부 사유별 건수, late 비율, 창 확정 지연, 중복·유실 — 측정된 값만, 목표선 없음 |
| F-07 | 배너 | 모든 응답 `meta` | 합성이면 `SYNTHETIC_BANNER`, 실측 변형이면 그 문구. 화면 상단 고정, 닫기 불가 |
| F-08 | 지표 보기 | `GET /runs/{rid}/metrics` | 위치 지표는 반드시 가용률과 함께(localization §6 원칙). 합성 run은 "성능 근거 아님" 표시 |

금지: 사람 형상·이름·사진, 토큰 표시(`device_token`은 화면에 내지 않음), 원본 주소, 장기 이동 경로 누적.

### 4.7 로그·감시

로그:
- 형식: 한 줄 JSON(`t_ms, level, component, event, session_id?, run_id?, observer_id?, source_id?, count?, reason_code?`). 자유 문장 `msg`는 고정 문구만.
- 금지: 수신 메시지 원문·일부, 거부 사유가 된 값, `device_token`, 자격 증명, IP·User-Agent, 실험 키·키 경로 내용. 예외 스택에 입력값이 섞이지 않도록 오류 객체는 코드·위치만 남긴다.
- 위치: `logging.dir`(배포별). 회전·보존 `logging.rotate_bytes`·`retention.logs_days`(실측 후 / 미결정).

감시 지표(값은 수집만, 경보 임계는 실측 후):

| 지표 | 단위 | 경보 키 |
|---|---|---|
| 센서별 수신율, 마지막 수신 경과 | 건/s, ms | `monitoring.sensor_silence_ms` |
| 거부 사유별 건수, `recorder_guard` | 건 | `monitoring.reject_rate_max` (`recorder_guard`는 1건이라도 경보) |
| late·중복·seq 끊김 | 건 | `monitoring.late_ratio_max` |
| 창 확정 지연(확정 시각 − 창 끝) | ms | `monitoring.finalize_lag_max_ms` |
| 큐 길이·넘침 | 건 | `monitoring.queue_high_water` |
| 디스크 여유, 열린 세그먼트 크기 | bytes | `monitoring.disk_free_min_bytes` |
| SQLite 쓰기 오류·대기 | 건, ms | `monitoring.db_error_any`(bool) |
| 릴레이 지연(`t_server_ms − t_relay_ms`) 분포 | ms | 없음(관찰용) |
| 푸시 구독자 수, 재동기 횟수 | 건 | 없음 |

노출: `GET /stats`(실험 데이터 관점)와 별도로 운영 지표 노출 방식(로그만 / 지표 엔드포인트 / 외부 감시 도구)은 **미결정 S-08**.

### 4.8 배포·운영

구성(G-13 결정):
```
[C1..C4 BLE/Wi-Fi 노드] ──(핫스팟 Wi-Fi | USB OTG | BLE: 모두 후보)──▶ [폰 릴레이(페어링 폰과 다른 기기)]
        └─(현장 공유기 경유 가능)                                         │ 이동통신/인터넷, 주 전송 미결정(MQTT/HTTP/WS/UDP)
                                                                           ▼
                                                     [원격 서버: IngressGateway → Core → Recorder/SQLite → API/PushHub]
                                                                           ▼
                                                     [브라우저 대시보드(운영자·관찰자)]
```

릴레이가 지킬 계약(앱 구현은 범위 밖):
1. 센서 메시지 내용을 바꾸지 않는다(봉투 필드 추가만: `relay_id`, `t_relay_ms`).
2. 폰 자신의 식별 정보(IMEI, 전화번호, 위치, 주변 BLE 스캔 결과)를 붙이지 않는다. BLE 릴레이 방식이면 릴레이가 수신하는 것은 센서 노드 메시지뿐이며 주변 기기 광고를 전달하지 않는다.
3. 서버 연결이 끊기면 버퍼링 여부·한도는 `relay.buffer_*`(실측 후). 재전송분은 서버가 `(observer_id,boot_id,seq)`로 중복 제거.
4. 서버 쪽에서는 릴레이 방식이 무엇이든 `PhoneRelaySource` 하나(전송별 입구 + `transport`·`relay_id` 기록)로 받는다.

설정·비밀:
| 층 | 파일 | 내용 | `config_hash` 포함 |
|---|---|---|---|
| 실험 설정 | `experiments/<EXP>/config.json` | 배치(layout), 구역, 규칙, 창, 정렬, 위치 방법 | ✓ |
| 배포 설정 | `<배포 디렉터리>/server.json` | §5 키(포트, data_root, 런타임 후보, 보안 모드, 감시) | 일부(✓: storage·runtime 동작 키 / ✗: 경로·포트) |
| 비밀 | `security.secrets_file`(권한 소유자 전용) | 역할별 자격 증명, TLS 키 경로 | ✗(절대 포함 안 함) |

실험 키(G-07, 실험 키 = HMAC-SHA256, 앞 16 hex):
- 서버는 토큰화된 `device_token`만 받으므로 **실험 키가 필요 없다**. 서버는 키를 읽지도, 저장하지도, 전달하지도 않는다(ingest_server_ui §10 필수 조건). 세션·기록에는 이름표 `key_ref`만 둔다.
- 키 위치는 현행 규칙 `~/.config/aiglass/keys/<EXP>.key`(운영자 컴퓨터, 저장소 밖). 노드로의 배포 경로(서버→노드 / 운영자 직접 serial `KEY` / 폰 OTG 경유)는 **미결정(G-07 하위)** — 서버 API에 키 전달 엔드포인트를 두지 않는 것이 이 문서의 전제이며, 서버 경유 배포가 결정되면 이 절을 개정한다.
- 시뮬레이터는 run마다 일회용 키를 메모리에서 만들고 버린다(합성 토큰만 기록).
- 실험 종료 시 키 파기 → PROVENANCE에 파기일(PRV-FR-03·06, `knowledge/data_handling.md` §4).

서버 시계: `t_server_ms`의 기준이므로 서버 OS 시계는 NTP 동기 상태여야 한다(동기 여부를 `ready.checks`에 포함 — 판정 방법은 배포 환경에 따름).

백업·복구:
- 백업 대상 = 닫힌 세그먼트 + `.sha256` + `segments.jsonl` + `session.json` + `runs/*/manifest.json` + 실험 설정. SQLite는 대상 아님(재생성).
- 복구 = 파일 복사 → `verify-store` → `rebuild-index`.
- 백업 위치·주기·암호화 여부는 **미결정 S-09**.

보존·파기(PRV-FR-06, G-18 미결정):
- `purge`는 보존 기간을 명령 인자(`--older-than <일수>`, 외부 승인 사이트의 승인 내용에 따라 사람이 정함)로 받아 대상 파일을 지우고, 실행 기록(대상 세션 목록, 파일 수, 일시)을 PROVENANCE에 추가한다. 값이 비어 있으면 아무것도 지우지 않고 종료 2.
- 위치 결과(`estimates`) 보존 단위·기간은 G-18 미결정 — 그동안 `estimates`는 run 단위로 삭제 가능하게만 설계(`purge --derived --run`).

---

## 5. 설정 키 (JSON)

값이 "실측 후"면 측정 후 정함, "미결정"이면 §9 항목에서 사람이 정함. 그 외 값은 이 설계의 동작 선택이며 측정값이 아니다.

```json
{
  "storage": {
    "data_root": "<배포별 경로>",
    "rec_v": 1,
    "segment_max_bytes": "실측 후",
    "segment_max_duration_s": "실측 후",
    "flush_policy": "미결정(per_line | interval) — S-03",
    "flush_interval_ms": "실측 후",
    "tick_interval_ms": "실측 후",
    "counter_bucket_ms": "실측 후",
    "sqlite": { "journal_mode": "wal", "busy_timeout_ms": "실측 후", "scope": "experiment" }
  },
  "recorder": { "enabled_modes": ["live", "sim"], "max_pending": "실측 후" },
  "runtime": {
    "process_model": "미결정(single | adapter_process | mqtt_bus) — G-03",
    "queue_max": "실측 후",
    "drain_timeout_ms": "실측 후",
    "reanalysis_concurrency": "실측 후"
  },
  "api": {
    "listen": "<배포별 host:port>",
    "page_limit_max": "실측 후",
    "push_transport": "미결정(sse | websocket | poll) — G-15",
    "push_buffer_len": "실측 후",
    "ingest_max_bytes": "실측 후",
    "ingest_rate_limit": "실측 후",
    "allowed_origins": ["<배포별>"]
  },
  "dashboard": { "tail_s": "실측 후", "default_method_id": "<localization 설정의 방법 ID>", "default_modality_set": "미결정(ble | wifi | fused)" },
  "security": {
    "mode": "미결정(none_lan | token | tls_token | proxy) — S-05",
    "secrets_file": "<배포별 경로, 저장소 밖>",
    "mqtt_mode": "미결정(plain | auth | tls)"
  },
  "relay": { "buffer_max_bytes": "실측 후", "buffer_max_age_s": "실측 후" },
  "logging": { "dir": "<배포별>", "level": "info", "rotate_bytes": "실측 후" },
  "monitoring": {
    "sensor_silence_ms": "실측 후",
    "reject_rate_max": "실측 후",
    "late_ratio_max": "실측 후",
    "finalize_lag_max_ms": "실측 후",
    "queue_high_water": "실측 후",
    "disk_free_min_bytes": "실측 후",
    "db_error_any": true,
    "exposure": "미결정(log_only | metrics_endpoint | external) — S-08"
  },
  "retention": {
    "raw": "미결정(외부 승인 사이트의 승인 내용에 따름)",
    "derived_estimates": "미결정 — G-18",
    "logs_days": "미결정",
    "exports": "미결정"
  }
}
```

---

## 6. 다른 구성요소와의 계약

| 상대 | 이 문서가 받는 것 | 이 문서가 주는 것 | 계약 |
|---|---|---|---|
| C04~C07 어댑터·Ingest | 디코드된 이벤트(`obs/hb/hello`), 연결 상태 | `t_server_ms`(Clock), `src` 기록, 503 역압 | 어댑터는 파일·DB에 직접 쓰지 않는다 |
| C08 Privacy gate | 통과 이벤트, 거부 사유별 건수 | Recorder 가드(2차 검사) | 금지 목록은 하나의 정의를 공유(`schema.py` 목록) |
| C02 재생기 | — | §3.1 줄, `segments.jsonl`, sha256 | §4.2 |
| C01 시뮬레이터 | 합성 이벤트·정답(`ctl truth_mark` 또는 시나리오 정답) | 세션·Recorder | 합성 표시 필드 필수 |
| C10 TimeAligner | 노드별 오프셋·오차·boot 변화 | `sensor_status` 표 | 상태 **변화**만 저장 |
| C11 Windower | `WindowSummary` 메타(창 경계, late, online 목록) | `windows` 표, `window` 푸시 | |
| C12 탐지 | 규칙 집합 해시, 대상 판정 | `estimates.ruleset_hash`, `counters.third_party_excluded` | 비대상 관측은 원시엔 기록, 파생 저장·화면 없음(G-16, X-04) |
| C13 위치 | `LocationEstimate`(x, y, uncertainty, zone_id, n_sensors_used, method_id, calibration_id, status) × modality_set × smoothed | `estimates` 표, `estimate` 푸시 | `uncertainty`는 불투명 JSON으로 저장 |
| C14 평가 | 지표 행, `GroundTruthSource`용 `trials` | `metrics` 표 | 가용률 함께 저장 |
| C17 Config | 실험·배포 설정 | `config_hash`(비밀 제외) | 값 하드코딩 금지 |
| C18 Clock | 현재 시각 | `tick` 기록 | 파이프라인 시간 판단은 Clock만 |
| 폰 릴레이 | 봉투 + `relay_id`, `t_relay_ms` | `/ingest` 응답(계수만) | §4.8 릴레이 계약 |

---

## 7. 테스트 케이스 (하드웨어·네트워크·외부 패키지 없이)

### 7.1 전체 품질 전략

| 층 | 대상 | 방법 | 실행 |
|---|---|---|---|
| 단위 | 각 구성요소 순수 로직(줄 직렬화, 회전 판단, 커서, 오류 매핑, 보존 대상 선택) | 고정 입력·손계산 기대값, FakeClock | `make test` |
| 계약 | (1) 모든 `ObservationSource` 어댑터(QA-FR-02), (2) `Store` 구현(메모리 / JSONL+SQLite) 같은 시험 묶음, (3) API 응답 스키마, (4) 푸시 전송 후보(SSE·WS·폴링)별 같은 메시지 순서, (5) 프로세스 후보 A/B/C 경계 메시지 | 같은 시험 묶음을 구현마다 실행. serial은 가짜 포트·기록된 JSON Lines, MQTT는 가짜 브로커(메모리) | `make test` |
| 시나리오 회귀 | seed 고정 시뮬레이터 시나리오 → run → 지표·추정(QA-FR-03) | 골든 파일 비교. 허용 오차는 detection D-11 미결정 → 그전까지 정확 일치 + 플랫폼 차이 발생 시 보고 | `make test` |
| 종단(E2E) | sim 세션 시작 → 수집 → 기록 → 추정 → API·푸시 → 정지 → 재분석 | 서버를 같은 프로세스 또는 루프백으로 띄움(외부 네트워크 없음). 대시보드는 렌더링 대신 API 응답·뷰 모델 검사 | `make test` |
| 개인정보 회귀 | JSONL, SQLite 전 표, 로그, API·푸시 응답, CSV 내보내기 | 금지 키·MAC 형태 값·IP 형태 값 전수 검사(QA-FR-06) | `make test` |
| 재현성 | live run ↔ 재분석 run, 같은 seed 2회 | 결과 표 비교 + manifest 해시(QA-FR-07) | `make test` |
| CI | 위 전부 | 진입점 `make test` 하나(QA-FR-01). 외부 패키지가 필요한 어댑터(승인 시)는 별도 선택 작업으로 분리하고 핵심 묶음은 그것 없이 통과 | CI 설정은 저장소 결정(G-02) 후 |

### 7.2 케이스 (입력 → 기대 결과)

| ID | 입력 | 기대 결과 |
|---|---|---|
| T-01 | `obs` 1건 기록 | 줄이 `\n`으로 끝남, §3.1 필수 필드 모두 존재, `rec_seq=2`(`head` 다음) |
| T-02 | `mac` 키 또는 `AA:BB:CC:DD:EE:FF` 값이 섞인 이벤트를 Recorder에 직접 투입(gate 우회 모의) | 줄 미기록, `recorder_guard`=1, 로그에 값 없음 |
| T-03 | `segment_max_bytes`를 작게 둔 시험 설정 + 이벤트 다수 | 세그먼트 ≥2, 각 `tail.n_lines` 일치, `.sha256` 일치, 다음 `head.prev_seg_sha256` = 이전 sha256, `rec_seq` 연속 |
| T-04 | 마지막 줄이 반쯤 쓰인 세그먼트로 서버 시작 | 원 파일 바이트 불변, `closed_reason=recovered`, 재생 시 `truncated_tail=1`, 새 세그먼트 `rec_seq`가 이어짐 |
| T-05 | 닫힌 세그먼트 1바이트 변경 후 재생 | 재생 거부, 종료 코드 2 |
| T-06 | `rec_seq` 3이 빠진 기록에 `verify-store` | 종료 2, 빠진 범위 보고 |
| T-07 | `t_server_ms`가 한 번 감소하는 기록 재생 | FakeClock 단조(감소 무시), 순서는 `rec_seq` |
| T-08 | `rec_v=2` 줄 | 재생기 거부(모르는 주 판) |
| T-09 | 규칙 비일치(제3자) `obs` 1건 + 대상 `obs` 1건 기록 후 live run, 이어서 그 제3자 토큰을 포함하도록 규칙만 바꾼 재분석 | 원시 JSONL에 2줄 모두 존재(토큰화 최소 필드, 대상 여부 필드 없음). live run: `windows`·`estimates`·API·푸시·CSV에 제3자 유래 흔적 없음, `third_party_excluded`=1. 재분석 run: 새 `ruleset_hash`로 해당 관측이 분석에 포함됨, 원 run 행 불변 |
| T-10 | 빈 `index.sqlite` 삭제 후 `rebuild-index` | 원래와 같은 `sessions/segments/trials/runs/windows/estimates/sensor_status/metrics` 내용(행 집합 동일) |
| T-11 | `estimates` 행 | `device_token` 열 없음, 비대상 관측 유래 행 없음 |
| T-12 | 규칙 집합이 빈 설정으로 `obs` 3건 처리 | 원시 3줄 기록, 파생·화면 대상 0건, `third_party_excluded`=3, `ruleset_empty` 경고 로그(내용 없이) |
| T-20 | `GET /estimates?from_ms&to_ms` 경계에 걸친 창 | 반열림 규칙대로 포함·제외, `next_cursor`로 이어 받으면 중복·누락 없음 |
| T-21 | (삭제 2026-11-03: ethics 관문 제거, 승인은 외부 승인 사이트) | — |
| T-22 | 진행 중 시행이 있을 때 `POST /trials` | 409 |
| T-23 | `viewer` 자격으로 `POST /trials`, `ingest` 자격으로 `GET /estimates` | 둘 다 403 |
| T-24 | `/ingest`에 금지 필드 포함 봉투 3건 + 정상 2건(배치) | 202 `{accepted:2, rejected:{forbidden_field:3}}`, 응답·로그에 원문 없음 |
| T-25 | `/ingest` 크기 상한 초과 | 413, 계수 |
| T-26 | 합성 세션의 모든 API 응답 | `meta.synthetic=true`, `banner` 존재 |
| T-27 | 푸시 구독 중 끊김 → `since=k`로 재연결 | `k+1`부터 순서대로, 버퍼 밖이면 `resync=true` |
| T-28 | 같은 sim 세션을 SSE·WS·폴링 후보(구현된 것)로 구독 | 같은 `stream_seq`·`type` 순서 |
| T-30 | sim live run R1 기록 → 같은 설정 재분석 R2 | R1·R2의 `windows`, `estimates`, `sensor_status` 행이 `run_id` 외 동일 |
| T-31 | 입력 없이 시간만 흐르는 구간(sim에서 센서 1대 침묵) | live와 재분석 모두 같은 `tick` 시점에 stale→offline 전이 |
| T-32 | 재분석을 창 길이만 바꿔 실행 | 새 run 생성, 원 run 행 불변, manifest의 `window_cfg` 다름 |
| T-33 | 프로세스 후보 B·C 경계를 가짜 IPC·가짜 브로커로 대체해 T-30 반복 | 후보 A와 같은 결과 |
| T-34 | 가짜 브로커가 같은 메시지를 2번 전달(QoS 1 모의) | 원시 기록에는 2줄(사실), 파생 `dup`=1, 추정 결과는 1번 전달과 동일 |
| T-40 | E2E: sim 시나리오(정지 격자점 시행 3개) 시작→시행 제어 API→정지 | 세션 1, 시행 3(done), run 1, `estimates`·`metrics` 행 존재, 모든 산출물 합성 표시 |
| T-41 | E2E 중 센서 1대 탈락 주입 | 서버 계속 동작(ING-NFR-04), 해당 센서 offline 푸시, `insufficient_sensors`는 방법 최소 센서 수에 따라서만 발생 |
| T-42 | E2E 중 서버 정상 정지·재시작 | 진행 시행 `aborted`, 세션 이어짐, `verify-store` 통과 |
| T-50 | 개인정보 전수 검사(E2E 산출물 전체: JSONL, SQLite 전 열, 로그, 응답 캡처, CSV) | 금지 키 0, MAC 형태 값 0, IP 형태 값 0(설정된 `listen` 값 제외 규칙은 시험 설정에서 명시) |
| T-51 | 로그 전수 | `device_token` 패턴(16 hex) 0, 자격 증명 문자열 0 |
| T-52 | `config_hash` 계산 입력 | `security.secrets_file` 내용·자격 증명 미포함 |
| T-60 | `export-csv` 결과에 기존 `make validate` | 통과(ING-FR-12) |
| T-61 | `purge` + `--older-than` 없음 | 아무것도 지우지 않음, 종료 2 |
| T-62 | `purge --derived --run R1` | R1 행만 삭제, 원시 기록·다른 run 불변, PROVENANCE 기록 추가 |
| T-63 | 대시보드 뷰 모델: `uncertainty.kind`가 등록 안 된 값 | 점만 그리고 "불확실도 형식 미지원" 표시(오류로 멈추지 않음) |
| T-64 | 대시보드 뷰 모델: `status=insufficient_sensors` | 점 없음, 사유 표시, 구역 강조 없음 |

---

## 8. 완료 기준

1. §7.2의 T-01~T-64가 `make test` 하나로 하드웨어·외부 네트워크 없이 통과한다(외부 패키지가 필요한 어댑터 시험은 승인 시 별도 작업).
2. sim 세션의 live run과 재분석 run 결과가 같다(T-30·T-31), 프로세스 후보 A와, 구현된 B·C 경계 대체 시험 결과가 같다(T-33).
3. `index.sqlite`를 지우고 `rebuild-index`로 같은 조회 결과를 얻는다(T-10).
4. 개인정보 전수 검사(T-50~T-52)가 E2E 산출물 전체에서 0건이다.
5. 대시보드 F-01~F-08이 §3.4·§3.5 API만으로 동작함을 뷰 모델 시험으로 확인하고, 합성 배너가 모든 화면에 있다.
6. 모든 run에 manifest(설정 해시, 정렬 방식, 창 설정, 어댑터 종류, 코드 판, 합성 여부)가 SQLite와 `runs/<run_id>/manifest.json`에 있다.
7. §5의 "실측 후"·"미결정" 키가 코드 기본값 없이 설정에서만 읽히고, 값이 없으면 시작 시 종료 코드 2로 알린다(시험 설정에서는 시험용 값 명시).

---

## 9. 미결정

| ID | 사항 | 선택지와 장단점 | 비고 |
|---|---|---|---|
| S-01 | 제3자 관측 폐기 위치(G-16 하위) | **결정(2026-10-19, X-04)**: (b) 원시엔 기록(토큰화 최소 필드), 파생·화면에서 제외 — 규칙 개정 재분석 가능. 기각: (a) Recorder 앞 폐기(재분석 복원 불가), (c) 집계 건수만 원시에 | 원시의 제3자 관측 보존 기한은 미결정(S-10) |
| S-02 | 재생 대상 범위(G-04 하위) | (a) 정규화 레코드(§3.1)만 — 이 문서 기준 / (b) 전송 원시 메시지까지 — 디코더 회귀 가능 / 원시 저장 위험. (b)를 택하면 `rec=msg` 종류 추가로 확장 | |
| S-03 | 플러시 정책 | (a) 줄마다 — 손실 최소 / 쓰기 부담. (b) 주기 — 효율 / 비정상 종료 시 최근 구간 손실 | 부하 측정 후 |
| S-04 | SQLite 단위 | (a) 실험당 1개(이 문서 기술) — 실험 내 교차 조회 / 큰 파일. (b) 세션당 1개 — 파기 단순 / 교차 조회 불편. (c) 서버 전체 1개 | 파기 정책(G-18)과 연동 |
| S-05 | 보안 방식(G-15 하위) | §4.5 A~D, MQTT 평문·인증·TLS | 원격 배포라 A 단독 불가 |
| S-06 | 주 전송·푸시 기술(G-13·G-15 하위) | 주 전송 MQTT/HTTP/WS/UDP, 푸시 SSE/WS/폴링 | API·메시지는 기술 무관하게 설계됨 |
| S-07 | 서버 런타임 구현 방식 | (a) 스레드 + 표준 HTTP 서버 — 의존성 없음 / 동시 연결 한계(추정). (b) 비동기 이벤트 루프 — 연결 많을 때 유리 / 복잡. (c) 웹 프레임워크 — 개발 빠름 / 외부 패키지 | 언어 결정(세부 기획) 후 |
| S-08 | 운영 지표 노출 | 로그만 / 지표 엔드포인트 / 외부 감시 도구 연동 | |
| S-09 | 백업 위치·주기·암호화, 원격 서버 디스크 암호화 | 서버 로컬 / 별도 저장소 / 연구실 내부 | 토큰화 데이터도 가명 정보 |
| S-10 | 보존 기간·위치 결과 보존 형태(G-18) | 창별 시계열 / 집계만 / 기한 후 파기 | 값은 사람이 정함 |
| S-11 | 실험 키의 노드 배포 경로(G-07 하위) | 운영자 serial `KEY` / 폰 OTG 앱 경유 / 서버 경유 — 서버 경유면 서버가 키를 다루게 되어 §4.8 전제 변경 | 이 문서는 서버 비경유 전제 |
| S-12 | 대시보드 기본 표시 방식·modality | ble / wifi / fused, 방법 ID | 위치 세부 기획 결과 후 |
| S-13 | 시나리오 회귀 허용 오차 | detection D-11 (정확 일치 / 지표별 허용폭) | G-17(실측 후) |
| S-14 | 다중 동시 세션 | 서버당 활성 세션 1개 / 여러 개 | 구역 내 안경 1대(G-08)와 별개로 구역이 여럿일 수 있는지 |

---

## 10. 참고

저장소 안 근거만 인용했다(외부 원문은 이번에 새로 열지 않음).

- [`../planning/ingest_server_ui.md`](../planning/ingest_server_ui.md) §2·§3·§5–§11 — 봉투 v1, 저장 후보, 같은 코드 경로, API·대시보드 목록, 배포 후보, D1–D13
- [`../planning/architecture.md`](../planning/architecture.md) §2·§4·§5·§6 — C09·C15·C16·C19, 포트, 공통 스키마, 검증 방법
- [`../planning/detection_privacy_quality.md`](../planning/detection_privacy_quality.md) §3·§5·§6 — 개인정보 필수 조건, 테스트 전략, PRV/QA 요구사항
- [`../planning/localization.md`](../planning/localization.md) §2·§6 — `LocationEstimate` 필드, 지표·가용률 원칙
- [`../planning/simulation_replay.md`](../planning/simulation_replay.md) — 재생기 SHA-256 확인, 실측 변형 표시, 재생 대상 범위 미결정
- [`../decisions.md`](../decisions.md) — G-01~G-18
- [`../../knowledge/transport_timesync.md`](../../knowledge/transport_timesync.md) — SQLite WAL(같은 컴퓨터, -wal/-shm), Python sqlite3 선택 모듈, SSE `Last-Event-ID`, MQTT QoS·Will, Android 포그라운드 서비스 (각 `[확인 2026-10-18]`)
- [`../../knowledge/data_handling.md`](../../knowledge/data_handling.md) §2·§4 — 가명화 한계, 보존·파기·PROVENANCE
- [`../../knowledge/hw_abstraction_prior_art.md`](../../knowledge/hw_abstraction_prior_art.md) — 기록·재생 선행 사례(rosbag2, MCAP, Kismet)
- 저장소 코드: `tools/aiglass/schema.py`(`FORBIDDEN_COLUMNS`, `MAC_RE`), `tools/aiglass/common.py`(`SYNTHETIC_BANNER`, manifest), `firmware/README.md`(`KEY`, `SELFTEST`, 테스트 벡터)
