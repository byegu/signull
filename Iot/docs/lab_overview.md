# AI 안경 식별 연구실

BLE·Wi-Fi 같은 무선 신호의 관측 특성으로 AI 안경이 **있는지(탐지)**, 있다면 **어떤 기종인지(기종 분류)**
판단할 수 있는지 실험하는 저장소입니다. 두 과제는 따로 평가하고, 장비·환경·거리별 성능을 재현할 수 있게 기록합니다.

> **범위 밖**: 특정 사람의 신원 확인, 개인별 장기 추적, 통신 내용 복호화·메시지 수집.
> 실험은 연구자가 관리하는 기기와 통제된 환경을 기준으로 합니다. → [`knowledge/research_scope.md`](knowledge/research_scope.md)

## 현재 구현 범위 (중요)

| 구현됨 | 구현 안 됨 |
|---|---|
| CSV 원본 검증(스키마·금지 컬럼·MAC 형태 값) | 실시간 기록(`make live`) → `observations.csv` 변환 (`make ingest`) |
| ESP32 노드 USB 시리얼 실시간 화면·세션 기록·상태별 요약 (`make live`, `live-summary`) — 실기 미검증 |
| node_wifi `TRAFFIC=1` 데이터·제어 프레임 수 집계 → 상태별 채널 트래픽 (`make live-traffic`) — 실기 기능 점검 2026-11-03 |
| 센서별 실시간 기록 여러 개 → 기준 비컨 위치 추정(가중 중심·경로손실·kNN, 채널 사용 변형 +ch)·위치 오차·사분면 정확도·그래프 (`make locate`), 두 단계 비교 (`make locate-compare`) — 합성 기록으로만 시험, 실측 없음 (EXP-012) |
| node_wifi `DSUM=1` 데이터 프레임 송신원(토큰)별 창 집계, 안경 토큰 구분 표시 (`make live-dsum`, `live-onset`) — 수신 실기 미확인 | Wi-Fi 모니터 모드 어댑터 캡처 연동 |
| 전처리, 조건 필터링, 부분집합 저장 | pcap 등 원시 캡처 → CSV 변환기 |
| 설정 파일 서명 규칙 기반 **기준선** 탐지·분류기 | 학습 기반 분류기 |
| 탐지·분류 지표, 탐지 지연, 95% CI, 혼동행렬 | 실측 데이터, 실제 기기 기록 |
| SVG 그래프, 보고서 초안, 실행 기록(manifest) | |
| 실험별 HMAC 토큰 비식별화, 합성 예시 데이터 생성기 | |

- 들어 있는 데이터 `EXP-0000-example` 은 **전부 합성 데이터**입니다. 가상 기기(`EXAMPLE-GLASSES-A/B`)와 가짜 신호 값
  (Company ID 0xFFFF 는 테스트용 예약값)으로 **분석 흐름만 검증**하며, 출력 수치는 어떤 실제 기기의 성능도 나타내지 않습니다.
  콘솔·JSON·그래프·보고서마다 "실제 측정 아님" 경고가 붙습니다.
- 실제 실험은 외부 도구로 수집한 뒤 [`data/README.md`](data/README.md) 의 CSV 형식으로 바꿔 넣어야 합니다.

## 디렉토리 구조

```
.
├── AGENTS.md               에이전트 핵심 규칙 (200자 이하) → 각 폴더 AGENTS.md 로 안내
├── README.md / Makefile    설명 / 실험실 CLI 진입점 (make help)
├── knowledge/              배경 지식, 연구 범위, 지표 정의, 데이터 처리 원칙, 용어, 참고문헌, papers/
├── devices/                targets/ 대상 안경, collectors/ 수집 장비 (모델·펌웨어·설정)
├── experiments/<EXP>/      계획서 README.md, 설정 config.json, collection_log.md
├── data/
│   ├── raw/<EXP>/          원본 CSV + PROVENANCE.md (수정 금지)
│   └── processed/<EXP>/    전처리 결과, subsets/<이름>/ 필터 부분집합 (재생성 가능)
├── tools/aiglass/          CLI 와 분석 유틸리티 (표준 라이브러리만)
├── firmware/               ESP32 수집 노드 펌웨어 (ESP-IDF: node_ble, node_wifi) — 빌드 미검증
├── tests/                  unittest
├── results/<EXP>/          runs/<시각>[__SUBSET]/, latest[__SUBSET]/ — 지표 CSV/JSON, plots/
├── reports/<EXP>/          보고서 초안, figures/<run_id>/
└── templates/              계획서·설정·수집 기록·출처·보고서·기기 기록 템플릿
```

에이전트 지침: 루트 [`AGENTS.md`](AGENTS.md) 는 공통 규칙만, 폴더별 규칙은 `knowledge/ devices/ experiments/ data/ tools/ results/ reports/ templates/` 의 `AGENTS.md` 에 있습니다. 하위 지침은 그 폴더에만 적용되고 루트 규칙에 더해집니다.

## 시작하기

Python 3.10 이상과 GNU make 만 필요합니다(외부 패키지·서버·네트워크 없음).

```bash
make help        # 명령과 인자
make check       # 환경·폴더 확인
make all         # 테스트 → 전처리 → 지표 → 그래프 → 보고서 (합성 예시)
```

## CLI 사용법

모든 명령은 `make <명령> 인자=값` 형식이고, 실제 처리는 `tools/aiglass/` 가 합니다(`PYTHONPATH=tools python3 -m aiglass <명령> --help` 로 직접 실행 가능).
`EXP` 를 생략하면 합성 예시 `EXP-0000-example` 을 씁니다.

```bash
make help
make data-list                                                        # 실험별 원본·전처리·부분집합·결과
make data-schema EXP=EXP-0000-example                                 # 스키마 + 필터 가능 필드·값 범위
make data-filter EXP=EXP-0000-example FIELD=distance_m OP=le VALUE=3  # 조건 필터 → 부분집합
make metrics EXP=EXP-0000-example                                     # 전체 데이터 지표
make metrics EXP=EXP-0000-example SUBSET=distance_m-le-3              # 부분집합 지표
make plot EXP=EXP-0000-example METRIC=detection_rate                  # 거리별 탐지율 그래프
make plot EXP=EXP-0000-example METRIC=fpr BY=rf_environment           # 무선 환경별 오탐률
make report EXP=EXP-0000-example                                      # 보고서 초안
```

새 실험(예: `EXP-001`)도 같은 형식입니다: `make new EXP=EXP-001` → 계획서·설정 작성 → 데이터 배치 → `make metrics EXP=EXP-001` …

### 명령

| 명령 | 필수 인자 | 선택 인자 | 입력 → 출력 |
|---|---|---|---|
| `help` | | | 명령·인자 안내 |
| `check` | | | 환경·의존성·폴더 확인 |
| `data-list` | | | `experiments/*/config.json`, `data/`, `results/` 요약 |
| `data-schema` | | `EXP` | 스키마·연산자. `EXP` 를 주면 전처리 결과의 필드별 수준·값 범위 |
| `validate` | | `EXP CONFIG OBS TRIALS` | 원본 검증만 (파일 생성 없음) |
| `preprocess` | | `EXP CONFIG OBS TRIALS` | `data/raw/<EXP>/` → `data/processed/<EXP>/` |
| `data-filter` | `FIELD OP VALUE` | `EXP FROM SAVE_AS KEEP_EMPTY` | `data/processed/<EXP>/[subsets/<FROM>/]` → `data/processed/<EXP>/subsets/<이름>/` |
| `metrics` | | `EXP CONFIG SUBSET` | 전처리(또는 부분집합) → `results/<EXP>/runs/<시각>[__SUBSET]/` + `latest[__SUBSET]/` |
| `plot` | | `EXP METRIC BY SUBSET SCOPE` | `results/<EXP>/latest[__SUBSET]/` → 그 폴더와 실행 폴더의 `plots/<METRIC>__by_<BY>.svg/.csv` |
| `report` | | `EXP CONFIG SUBSET` | 최신 지표·그래프 → `reports/<EXP>/report_draft_<날짜>[__SUBSET].md`, `figures/<run_id>/` |
| `new` | `EXP` | | `templates/` → `experiments/<EXP>/`, `data/raw/<EXP>/PROVENANCE.md` (덮어쓰지 않음) |
| `live` | | `EXP SOURCE PORT FILE HTTP ID DETAIL RECORD SPEED CH TRAFFIC DSUM` | 노드 시리얼(또는 기록 재생·합성 데모) → 브라우저 `http://127.0.0.1:8765/` 실시간 RSSI 파형·패킷 표 + 상태 표시 버튼 + 센서 목록(online/stale/offline, config `live.health`)·센서 상세·토큰 고정(pin) 센서별 요약 → 화면의 ● 녹화 시작/■ 중지 사이만 `data/raw/<EXP>/live/<시각>.jsonl` 로 저장 (녹화마다 새 파일, 설정 검증 통과 시에만 가능) |
| `net-check` | `FILE`(여러 개) | `EXP` | 다중 센서 수신 검증: `make live` 기록 → `results/<EXP>/net/<기록>/sensors.csv`(센서별·ALL: 관측 전달률, 데이터그램 유실, 가용률, 재부팅, 도착 지연, 처리량, 보드 안 손실, 기준 송신원 칸 적중률, 수신기 큐 지연, 링크 복구), `boots.csv`, `offline.csv`, `coobs.csv`, `summary.json`, `plots/`(SVG+CSV), `run_manifest.json`. 기록이 여러 개면 `compare/`(센서 수별). 설정 `live.health`, `net_check`. 정의 `knowledge/metrics.md` |
| `live-summary` | `FILE` | `EXP` | 실시간 기록 → `results/<EXP>/live/<기록>/summary_by_state.csv`, `segments.csv`, `run_manifest.json` |
| `live-dsum` | `FILE` | `EXP` | `make live … DSUM=1` 기록의 `dsum` 줄 → `results/<EXP>/live/dsum/<기록>/dsum_by_state_token.csv`(상태×송신원 프레임률·바이트·RSSI, 안경 토큰 `watch=token`), `run_manifest.json` |
| `live-traffic` | `FILE` | `EXP` | `make live … TRAFFIC=1` 기록의 `traffic` 줄 → `results/<EXP>/live/traffic/<기록>/traffic_intervals.csv`, `traffic_by_state.csv`, `plots/data_hz_by_rssi.svg/.csv`, `run_manifest.json` (기준 상태 config `live.traffic.baseline_state`) |
| `locate` | `PHASE`, `FILE`(여러 개) | `EXP` | 센서별 `make live` 기록 → config `localization` 으로 창(1 s)별 위치 추정, 방문 단위 교차검증 → `results/<EXP>/locate/<PHASE>/runs/<시각>/`·`latest/`: `windows.csv`, `summary.csv`, `by_point.csv`, `plots/`(오차 CDF, 방법별 오차·사분면 정확도, 실제 vs 추정 지도), `run_manifest.json` |
| `locate-compare` | — | `EXP`, `A`, `B` | 두 단계 최신 결과 → 단계 간·채널 효과·수정 전→후 중앙 오차 차이와 점 단위 짝지은 부트스트랩 95% CI → `results/<EXP>/locate/compare/<A>__vs__<B>/<시각>/comparison.csv`, `plots/` |
| `live-onset` | `FILE` (여러 개 가능) | `EXP STATE` | 상태 표시 뒤 새로 나타난 송신원(귀속 후보, 기준 config `live.onset`)과 반복 k/N → `results/<EXP>/live/onset/<상태>__<시각>/onset.csv`, `repeat.csv` |
| `anonymize` | `EXP IN OUT` | `COL`(기본 mac) | 주소 컬럼을 실험별 HMAC 토큰으로 바꾼 새 CSV |
| `example-data` | | `EXP` | 합성 실험(`synthetic_example`)의 예시 원본 재생성 |
| `test`, `all`, `clean`, `clean-outputs` | | `EXP` | 테스트 / 전체 실행 / 캐시 삭제 / 해당 실험 파생 산출물 삭제 |

`data-filter`, `metrics` 는 먼저 `preprocess` 를 자동 실행합니다.

### 인자

| 인자 | 기본값 | 설명 |
|---|---|---|
| `EXP` | `EXP-0000-example` | 실험 ID. 형식 `EXP-<3~4자리>[-설명]` (예: `EXP-001`, `EXP-0002-ble-baseline`) |
| `CONFIG` | `experiments/<EXP>/config.json` | 다른 설정 파일 |
| `OBS`, `TRIALS` | 설정의 `inputs` | 원본 CSV 직접 지정 |
| `FIELD` | | 필터 필드. 목록은 `make data-schema EXP=…` |
| `OP` | | `eq ne lt le gt ge in contains` |
| `VALUE` | | 비교 값. `in` 은 쉼표 구분 (`VALUE=1,3`) |
| `FROM` | (전체) | 이미 만든 부분집합을 다시 거름 (조건 누적) |
| `SAVE_AS` | `<FIELD>-<OP>-<VALUE>` | 부분집합 이름. `FROM` 이 있으면 `<FROM>__<FIELD>-<OP>-<VALUE>` |
| `KEEP_EMPTY` | (끔) | `1` 이면 필드가 빈 행도 유지 |
| `SUBSET` | (전체) | metrics/plot/report 를 부분집합에 적용 |
| `METRIC` | `detection_rate` | 아래 지표 표 참고 |
| `BY` | `evaluation.group_by` 첫 항목 | plot x축. `all` 이면 관측 방식만 비교 |
| `SCOPE` | `conditional` | `class_*` 지표 범위: `conditional` / `end_to_end` |

인자는 명령행으로만 받습니다. 같은 이름의 환경 변수는 무시됩니다.

### 필터 필드와 연산자

| 수준 | 필드 (예시 실험 기준) | 거르면 |
|---|---|---|
| 시행 | `experiment_id trial_id condition_id repetition sample_type true_present true_label event_time_s duration_s` + 조건 속성 `distance_m orientation obstruction rf_environment device_state distractor target_label …` | 조건에 맞는 시행과 그 시행의 관측값만 남김 |
| 관측 | `t_rel_s observer_id modality device_token rssi_dbm channel ble_* wifi_*` | 시행은 모두 남기고 조건에 맞는 관측값만 남김 |

| OP | 의미 |
|---|---|
| `eq` / `ne` | 같음 / 다름 (숫자면 숫자 비교, 아니면 대소문자 무시) |
| `lt le gt ge` | 미만 / 이하 / 초과 / 이상 (숫자 필드만) |
| `in` | 쉼표로 구분한 값 중 하나 |
| `contains` | 부분 문자열 포함 (예: `ble_service_uuids contains FFF0`) |

주의: 음성·대조 시행은 `distance_m`, `device_state` 가 비어 있습니다. `distance_m le 3` 으로 거르면 음성 시행 대부분이 빠져
오탐률 계산이 어려워지므로, 오탐률도 보려면 `KEEP_EMPTY=1` 을 붙이세요(명령이 경고를 출력합니다).

### 지표 (`METRIC`)

| METRIC | 정의 | 단위 | 계산 기준 |
|---|---|---|---|
| `detection_rate`, `recall` | TP/(TP+FN), 95% Wilson CI | 비율 0–1 | 양성 시행 |
| `precision` | TP/(TP+FP) | 비율 | 양성+음성 시행 |
| `f1` | 2TP/(2TP+FP+FN) | 비율 | 양성+음성 시행 |
| `fpr` | FP/(FP+TN), 95% Wilson CI | 비율 | 음성 시행 |
| `specificity`, `accuracy` | TN/(TN+FP), (TP+TN)/N | 비율 | |
| `latency_mean`, `latency_median`, `latency_p90` | 결정 시각 − 대상 작동 시각 | 초 | 탐지된 양성 시행 |
| `class_precision`, `class_recall`, `class_f1` | 기종별 | 비율 | `conditional`: 탐지된 양성 시행 / `end_to_end`: 전체, `none` 포함 |

탐지 지표와 지연은 `BY` 축(설정의 `evaluation.group_by`: 거리, 기기 상태, 장애물, 무선 환경 등)과
관측 방식 조합(`evaluation.modality_sets`: `ble`, `wifi`, `ble+wifi`)별로 계산됩니다. 정의: [`knowledge/metrics.md`](knowledge/metrics.md)

### 오류 예

```
$ make plot EXP=EXP-0000-example METRIC=foo
오류: METRIC 'foo' 은 지원하지 않습니다. 사용 가능: detection_rate, precision, ...
$ make data-filter EXP=EXP-0000-example FIELD=distance OP=le VALUE=3
오류: FIELD 'distance' 이 없습니다. 사용 가능: experiment_id, trial_id, ... (자세히: make data-schema EXP=EXP-0000-example)
$ make metrics EXP=EXP-999
오류: 실험 'EXP-999' 이 없습니다 (experiments/EXP-999/config.json 없음). 사용 가능: EXP-0000-example
```

## 새 실험 기록 방법

1. 범위 확인(승인은 외부 승인 사이트): [`knowledge/research_scope.md`](knowledge/research_scope.md), [`knowledge/data_handling.md`](knowledge/data_handling.md)
2. `make new EXP=EXP-001` → `experiments/EXP-001/{README.md, config.json, collection_log.md}`, `data/raw/EXP-001/PROVENANCE.md`
3. 기기 기록: `templates/device_*.md` 를 `devices/targets/`, `devices/collectors/` 에 복사해 작성
4. 계획서(목적·가설·판정 기준·환경·절차)와 `config.json`(조건·반복·장비·탐지 규칙·평가 축) 작성.
   승인은 외부 승인 사이트에서 관리합니다(저장소에 승인 항목 없음).
5. 수집(외부 도구) → 주소가 있으면 `make anonymize EXP=EXP-001 IN=/secure/raw.csv OUT=data/raw/EXP-001/observations.csv COL=mac`
   → `trials.csv` 에 시행별 `condition_id`, `event_time_s` 기록
6. `make validate EXP=EXP-001` → `make metrics EXP=EXP-001` → `make plot …` → `make report EXP=EXP-001`
7. 보고서의 해석·한계·다음 실험을 작성하고 `experiments/README.md` 실험 목록 갱신

| 기록 항목 | 위치 |
|---|---|
| 실험 ID·날짜·연구 질문·가설 | `config.json` + 계획서 |
| 대상 기기·수집 장비 | `config.json` `targets[]`, `observers[]` → `devices/` |
| 거리·방향·장애물·무선 환경·기기 상태·반복 | `config.json` `conditions[]` |
| 양성·음성·대조 구분 | `conditions[].sample_type` |
| 승인 | 외부 승인 사이트 (저장소에 기록하지 않음) |
| 결과·한계·다음 실험 | `results/<EXP>/`, `reports/<EXP>/` |

## 재현성과 데이터 관리

- 실험 값은 모두 `experiments/<EXP>/config.json` 에 있고 코드에는 없습니다.
- 원본(`data/raw`)과 가공(`data/processed`)을 분리합니다. 원본 출처는 `PROVENANCE.md`, 전처리·필터 과정은 `preprocess_manifest.json`·`subset_manifest.json` 에 남습니다.
- `metrics` 실행마다 `run_manifest.json` 에 **실험 ID, 실행 명령, 실행 시각(UTC), Python·OS·git, 설정·입력 SHA-256** 을 기록합니다.
  결과 폴더 이름(`<시각>[__SUBSET]`)과 보고서의 `figures/<run_id>/` 가 같은 실행을 가리킵니다.
- 부분집합을 만든 뒤 상위 데이터가 바뀌면 `metrics` 가 경고합니다.
- 탐지기는 결정적이고 합성 데이터는 seed 고정이라 같은 입력·설정이면 같은 수치가 나옵니다.
- 원본에는 통신 내용·원본 주소·SSID·기기 이름 원문을 저장하지 않습니다. 비식별화 방법과 한계: [`knowledge/data_handling.md`](knowledge/data_handling.md)
- `.gitignore` 로 실측 원본, 가공 데이터, 실행 이력(`results/*/runs/`), 원시 캡처, 키, 캐시를 제외합니다.
