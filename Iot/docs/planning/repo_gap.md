# 기존 저장소 감사·격차 분석 (하드웨어 독립 위치 특정 프로그램 기준)

> 작성 2026-10-18. **개략 계획**이다. 결정이 필요한 항목은 결정하지 않고 `detection_privacy_quality.md` 의 "미결정 사항"과 이 문서 §6 에 모았다.
> 근거는 저장소 파일 경로로 적는다. 현재 상태 확인: `make test` → 26개 테스트 통과(2026-10-18 실행, 코드 수정 없음).

## 1. 목표와 현재 저장소의 차이 (요약)

| 항목 | 현재 저장소 | 새 목표 | 근거 |
|---|---|---|---|
| 과제 | 탐지 + **기종 분류** (`class_*` 지표) | 탐지("안경 신호인지") + **위치 추정**. 분류 없음 | `README.md` 1행, `knowledge/research_scope.md` "목적" vs `devices/hardware_plan.md` §1 |
| 분석 단위 | 시행(trial) — 정해진 시간 창의 존재 여부 | 시간 창(예: 1 s, `hardware_plan.md` §3.4)별 위치 추정 + 시행 | `knowledge/metrics.md` 첫 줄 |
| 입력 | 외부 도구로 만든 CSV 를 손으로 배치 | 센서 어댑터(실기/시뮬레이터/재생) → 수신기 → 저장 | `README.md` "구현 안 됨" 표 |
| 하드웨어 결합 | 펌웨어가 프로토콜·토큰 규칙을 직접 정의 | 펌웨어는 **어댑터 하나**로 격하, 코어는 하드웨어 없이 실행·테스트 | `firmware/README.md` "프로토콜" |
| 서버 | 없음 | ingest·locate·대시보드 (`hardware_plan.md` §3.4 "저장소에 아직 없는 것") | `devices/hardware_plan.md` §3.4 |

## 2. 모듈별 재사용·수정·신규 표

판정: **재사용**(그대로) / **수정**(인터페이스 확장·일반화) / **신규** / **격하**(어댑터 뒤로 이동).

| 파일 | 현재 역할 | 판정 | 이유·필요한 변화 |
|---|---|---|---|
| `tools/aiglass/common.py` | 경로, CSV/JSON, `build_manifest`, `SYNTHETIC_BANNER`, 해시 | 재사용 | 실행 기록·재현성 장치가 새 명령(ingest, locate, simulate)에도 그대로 필요 |
| `tools/aiglass/schema.py` | 관측·시행 컬럼, 금지 컬럼, MAC 형태 값 (ethics 검증은 2026-11-03 제거) | 수정 | (1) 관측 레코드를 시행 독립 형태(절대/세션 시각)로 확장, (2) 센서 좌표(`observers[].position`)·정답 위치 컬럼 검증, (3) `detector.type == "signature_rule"` 고정과 "targets 레이블별 서명" 구조(`validate_config`)를 탐지 전용 구조와 맞춤, (4) 금지 컬럼 검사를 실시간 레코드 검사기로도 재사용 |
| `tools/aiglass/detector.py` | `rule_matches`(AND/OR 필드 일치), `predict_trial`(시행 단위 결정) | 수정 | `rule_matches`·`matching_classes` 는 순수 함수라 규칙 엔진 핵심으로 재사용. `predict_trial` 은 시행 전체 리스트 전제 → 스트림 창 단위 판정 함수 추가 필요. "가장 많이 맞은 클래스 = 예측 레이블" 로직은 분류이므로 새 목표에서는 비활성 대상(미결정 D-09) |
| `tools/aiglass/anonymize.py` | 실험별 키 HMAC 토큰(16 hex), 키 파일 관리 | 재사용(+수정) | 토큰 함수는 재사용. 키 범위(실험/세션/회전)는 미결정(D-03). 실시간 경로에서는 키를 파일이 아닌 세션 수명으로 다룰 인터페이스 필요 |
| `tools/aiglass/preprocess.py` | 원본 검증 → `observations_clean`, `trials_labeled` | 수정 | 시행 레이블링은 유지. 스트림 수신분(세션 로그)을 같은 형식으로 정리하는 경로 추가 |
| `tools/aiglass/datasets.py` | 필터·부분집합·스키마 카탈로그 | 재사용 | 필드 카탈로그만 새 컬럼 반영 |
| `tools/aiglass/metrics.py` | 혼동행렬, Wilson CI, 분위수, 지연 요약 | 재사용(+신규 함수) | `quantile`·`wilson_interval` 은 위치 오차 중앙값·p90, 사분면 정확도 CI 에 재사용. 위치 오차 함수 신규 |
| `tools/aiglass/evaluate.py` | 시행 예측 → 탐지·지연·분류 지표, `DEFINITIONS` | 수정 | 탐지·지연 부분 유지. `classification` 부분 처리 미결정(D-09). 위치 지표는 별도 모듈로 두고 `predictions.csv` 형식처럼 `locations.csv` 형식을 계약으로 정의 |
| `tools/aiglass/example_data.py` | seed 고정 합성 데이터(거리 기반 경로 손실, 포아송 방출) | 수정 → 시뮬레이터 어댑터 씨앗 | 현재 1차원 거리만 있음 → 2D 좌표·4센서·주소 회전·제3자 기기 모델 필요. 합성 표시(`synthetic_example`) 규칙 유지 |
| `tools/aiglass/plot.py`, `svg.py` | 그룹 막대 SVG | 재사용(+신규) | 오차 CDF, 격자 오차 지도 그림 추가 |
| `tools/aiglass/report.py`, `templates/result_report.md` | 보고서 초안 | 수정 | 위치 지표 절 추가. 자리표시자 변경 시 `templates/AGENTS.md` 규칙 따름 |
| `tools/aiglass/new_experiment.py`, `templates/experiment_config.json` | 실험 골격 | 수정 | 센서 좌표, 격자 정답점, 위치 계산 설정 키 추가 |
| `tools/aiglass/__main__.py`, `Makefile` | 하위 명령·인자 전달 | 수정 | `ingest`, `locate`, `simulate`, `replay` 등 하위 명령 추가(이름은 다른 계획 문서와 맞춤) |
| (없음) | — | 신규 | 센서 어댑터 인터페이스, 시뮬레이터·재생·직렬 JSONL·MQTT 어댑터, 시각 정렬, 창 집계, 위치 추정기, 위치 지표, 수신 서버, 대시보드 |
| `firmware/node_ble`, `node_wifi`, `components/aiglass_common` | 수집·토큰화·JSONL 출력 | 격하 | §4 참고 |
| `tests/test_*.py` | 지표 손계산, 파이프라인, CLI | 재사용(+신규) | 시나리오·계약·개인정보 테스트 추가(`detection_privacy_quality.md` §5) |

## 3. 시행 기반 지표 → 위치 지표 전환 영향

| 영향 | 내용 | 근거 |
|---|---|---|
| 정답 형식 | 지금 정답은 시행별 `true_present`/`true_label`(`preprocess.label_trials`). 위치는 시각별 정답 좌표(격자점 25개, `hardware_plan.md` §2.4)가 필요 → `conditions[]` 또는 `trials.csv` 에 정답 위치 필드 신규 | `tools/aiglass/preprocess.py`, `data/README.md` |
| 시간 기준 | `t_rel_s` 는 시행 시작 기준. 4개 센서를 합치려면 센서 간 공통 시각 필요. 펌웨어는 `t_dev_ms`(부팅 후 시간; 현행 펌웨어 이름, 새 이름 `t_device_ms` 로 변경 예정 — 펌웨어 수정 필요, 미구현)만 내보내고 변환기는 미구현 | `firmware/README.md` "프로토콜" |
| 지표 | 오차 중앙값·p90, 사분면 정확도, 위치 산출 가능 시간 비율(`hardware_plan.md` §3.4). 오차 중앙값 CI 산출 방법은 미결정 | `knowledge/metrics.md` 에 없음 |
| 탐지 지표 | 유지 가능. 단 "기종" 대신 "안경 신호 여부" 하나로 묶으면 `class_*` 지표·혼동행렬이 의미를 잃음 | `tools/aiglass/evaluate.py` `classification` |
| 관측 방식 비교 | `modality_sets`(ble/wifi/ble+wifi) 구조는 위치 지표에도 그대로 적용 가능 | `tools/aiglass/evaluate.py` `predict_all` |
| 지식 문서 | `knowledge/metrics.md`·`evaluate.DEFINITIONS` 를 함께 갱신해야 함(`knowledge/AGENTS.md`) | `knowledge/AGENTS.md` |

## 4. 펌웨어와의 경계

- 코어(규칙 엔진·위치 추정·지표)는 **정규화된 관측 레코드**(`observations.csv` 컬럼 + 공통 시각 + observer_id)만 입력으로 받는다. 어디서 왔는지 모른다.
- 펌웨어는 "직렬 JSONL 어댑터"(USB) 또는 "MQTT 어댑터"(`OUTPUT=mqtt`, 미구현) 하나로 취급한다. 어댑터 책임: 줄 파싱(`hello/obs/hb/ack/err`), `t_dev_ms`(현행 펌웨어 이름) → `t_device_ms` 매핑(전환기, 디코더 담당) → 공통 시각 변환, 하트비트로 센서 상태 보고.
- 펌웨어와 코어가 공유해야 하는 계약은 3가지뿐: (1) 레코드 필드명(`data/README.md`), (2) 토큰 규칙(HMAC-SHA256, 소문자 hex 주소, 앞 16자 — `firmware/AGENTS.md`, 테스트 벡터 `29b21ed3e2545eab` in `firmware/README.md`), (3) 명령 프로토콜(`ID/KEY/START/STOP/FILTER`).
- 펌웨어 검증 상태는 빌드·실기 모두 **미검증**(`firmware/README.md`) → 코어 개발이 펌웨어 검증을 기다리지 않게 하는 것이 이 분리의 목적.

## 5. 발견한 불일치·공백 (감사 결과)

| # | 내용 | 근거 |
|---|---|---|
| G1 | 토큰 키: `hardware_plan.md` §3.3 은 "세션 키", 코드·펌웨어는 "실험 키" | `devices/hardware_plan.md`, `tools/aiglass/anonymize.py`, `firmware/components/aiglass_common/include/aiglass_common.h` 38행 |
| G2 | README·research_scope·`evaluate.py` 는 기종 분류 전제, 새 목표·`hardware_plan.md` 는 분류 안 함 | `README.md`, `knowledge/research_scope.md`, `devices/hardware_plan.md` §1 |
| G3 | `detector.signatures` 가 대상 레이블(기종)별로 키를 가짐 → 탐지만 하려 해도 레이블별 규칙 필요. EXP-001 은 모두 빈 목록 | `experiments/EXP-001/config.json` `detector` |
| G4 | `ble_name_pattern` 미구현, BLE `channel` 빈 값 | `firmware/README.md` "알려진 한계" |
| G5 | pcap/JSONL → CSV 변환기(ingest) 없음 | `README.md`, `experiments/EXP-001/README.md` §7.4 |
| G6 | 비일치(제3자) 관측: EXP-001 은 `FILTER ALL` 로 모두 저장. 위치 단계: **결정(2026-10-19, X-04)** 토큰화된 최소 필드로 기록한 뒤 Recorder 뒤에서 분석·표시에서 제외(규칙 변경 후 재분석 가능). 보존 기한 미결정. 0단계 특성 파악 모드(X-05)는 별도 세부 기획 | `firmware/README.md` 명령 표 |
| G7 | 센서 좌표가 `config.json` 스키마에 없음(`hardware_plan.md` §3.1 표에만 있음) | `tools/aiglass/schema.py` |
| G8 | 위치 정보법(위치정보의 보호 및 이용 등에 관한 법률)이 법규 확인 목록에 없음 | `devices/hardware_plan.md` §5 |
| G9 | `tests/test_pipeline.py` 의 결과 구조 테스트는 `results/.../latest` 가 있을 때만 확인(조건부) | `tests/test_pipeline.py` 118행 |

## 6. 마이그레이션 단계 개요

| 단계 | 내용 | 완료 기준(개략) |
|---|---|---|
| M0 | 범위 문서 정리: 분류 제외 방침, 용어(창·세션·귀속) 정의, 위 G1·G2 처리 결정 | 미결정 D-03, D-09 결정 기록 |
| M1 | 관측 레코드 계약·어댑터 인터페이스 정의, 기존 CSV 를 "파일 재생 어댑터"로 감싸기 | 기존 26개 테스트 + 재생 어댑터 계약 테스트 통과 |
| M2 | 규칙 엔진 분리(`detector.rule_matches` 기반, 스트림 창 판정) | 기존 서명 테스트를 새 엔진에서 같은 결과로 통과 |
| M3 | 시뮬레이터 어댑터(2D, 4센서, 주소 회전, 제3자 기기) — `example_data.py` 확장 | seed 고정 시나리오가 결정적으로 재현 |
| M4 | 위치 추정기·위치 지표·보고서 절 | 손계산 테스트, 시나리오 회귀 통과 |
| M5 | 수신 서버(ingest)·시각 정렬·대시보드 | 하드웨어 없이 시뮬레이터 → 서버 → 지표 종단 실행 |
| M6 | 실기 어댑터(직렬 JSONL → MQTT) 연결, 펌웨어 SELFTEST 로 토큰 일치 확인 — **진행 중(2026-11-13)**: `make live … MQTT=호스트:포트 GATEWAY_ID=…` 로 기록 줄을 MQTT `up` 묶음으로 발행(`tools/aiglass/mqtt_out.py`, 팀 저장소 `docs/sensor-mqtt-contract.md` v1 초안, 제안·팀 확인 필요). 가짜 클라이언트 테스트만 통과, 실제 브로커·실기 수신과 SELFTEST 토큰 확인은 미실행 | `firmware/README.md` 검증 상태 갱신 |
