# 하드웨어 독립 위치 특정 프로그램 — 기획 문서

> 작성 2026-10-18. **개략 기획**이다. 세부 기획은 구성요소별로 따로 진행한다. 측정값은 없다.

## 목표

모서리 센서의 BLE·Wi-Fi 관측으로 연구실 소유 AI 안경의 **위치(좌표/구역)** 를 추정한다. 기종 분류는 하지 않는다.
모든 입력을 추상 포트(`ObservationSource`)로 받아, **실장비 없이 시뮬레이터·재생 데이터만으로 전 과정이 동작**하고 실장비는 어댑터 하나로 끼운다.

## 구현 대상과 문서

| 영역 | 내용 | 문서 | 근거 노트 |
|---|---|---|---|
| 아키텍처·추상화 | 구성요소 C01~C19, 포트 12개, 공통 이벤트 스키마, 계층 의존 방향 | [planning/architecture.md](planning/architecture.md) | `knowledge/hw_abstraction_prior_art.md` |
| 가상 센서 | 시뮬레이터, 재생기, 고장 주입(손실·지연·시계 오차·탈락) | [planning/simulation_replay.md](planning/simulation_replay.md) | `knowledge/rf_simulation_models.md` |
| 수집·서버·UI | 전송 어댑터(serial/mqtt/http/폰), 봉투 v1, 시간 정렬, 창(워터마크), 저장, API, 대시보드, 배포 | [planning/ingest_server_ui.md](planning/ingest_server_ui.md) | `knowledge/transport_timesync.md` |
| 위치 추정·평가 | Localizer 플러그인(후보 8종), 보정, 추적, 구역, 위치 지표 | [planning/localization.md](planning/localization.md) | `knowledge/localization_methods.md` |
| 탐지·개인정보·품질 | 설정 기반 서명 규칙, 토큰·주소 랜덤화, 금지 필드, 테스트 전략 | [planning/detection_privacy_quality.md](planning/detection_privacy_quality.md) | — |
| 기존 코드 차이 | 모듈별 재사용/수정/신규, 이전 단계 | [planning/repo_gap.md](planning/repo_gap.md) | — |
| 미결정 사항 | 통합·중복 제거 목록, 문서 간 정합성 이슈 | [decisions.md](decisions.md) | — |
| 실험실 당일 순서표 | 보드 세팅(make usb-attach·board-setup) → 동작 확인(SYNC) → 배치·수집 → 문제 대처 (EXP-015, 2026-11-05) | [planning/lab_day_setup.md](planning/lab_day_setup.md) | — |
| 팀 공유 요약 | 파이프라인·하드웨어·화면 구성을 쉽게 풀어 쓴 러프 초안(노션 복사용) | [planning/team_overview.md](planning/team_overview.md) | — |

### 세부 기획 (`detail/`, 2026-10-19)

| 문서 | 내용 |
|---|---|
| [01_core_contracts](detail/01_core_contracts.md) | 이벤트 스키마 v1.0, 포트 16개, Privacy gate G1~G7, 공간·구역·실험 설정, origin(real/synthetic/real_modified) |
| [02_source_adapters_transport](detail/02_source_adapters_transport.md) | 어댑터 9종(csv·replay·sim·serial·mqtt·http·폰 3종), 봉투 L0~L2, 노드 상태, 손실·중복 판정 |
| [03_simulator_replay](detail/03_simulator_replay.md) | 시나리오 JSON, 전파 모델 4종, 고장 주입 17종, 재생 4속도, 시뮬레이터 검증 보고 |
| [04_time_window_detection](detail/04_time_window_detection.md) | 노드·부팅별 오프셋 추정, 워터마크 창, WindowSummary, 2단계 탐지 규칙, 시행 연결 |
| [05_localization](detail/05_localization.md) | 방법 6종 수식, 단독·결합 모드, 보정 4종, 추적기, 구역 매핑, 상태 코드 |
| [06_evaluation_reporting](detail/06_evaluation_reporting.md) | 시행 단위 위치 지표 공식, 비교 축, CI 옵션, 산출물·합성 표시, 손계산 테스트 |
| [07_storage_server_ui_ops](detail/07_storage_server_ui_ops.md) | JSONL 기록·SQLite 색인, 프로세스 3후보 매핑, API v1, 대시보드 F-01~08, 운영·QA |

## 데이터 흐름

```
[sim | replay | csv | serial | mqtt | http | 폰]  ← 어댑터 (하드웨어 의존은 여기만)
        │ ObservationSource
        ▼
 Decode → Privacy gate → Time align(Clock) → Window(watermark) → Detect → Locate → Track/Zone
        │                                                                     │
        └──────────── Recorder(원시 이벤트 기록) ────────────┐                   ▼
                                                         Store ──► Evaluate(위치 지표) / API·대시보드
```

## 결정됨 (2026-10-18)

- 위치 실험·평가는 **시행 단위**(G-05). 출력은 **좌표+구역**(G-09). 배포는 **원격 서버+폰 릴레이**(G-13). 기획 단계 언어 제약 없음(G-01).

## 필수 조건 (모든 구성요소 공통)

1. **하드웨어 없이 전체 시험 통과**: sim·replay·csv 어댑터만으로 수집→탐지→위치→평가→UI가 돈다(ARC-FR-02, ING-FR-02).
2. **실시간과 재분석은 같은 코드 경로**: Source와 Clock만 교체. 같은 입력·설정·seed면 같은 결과(ARC-NFR, ING-FR-11, SIM-NFR-01).
3. **도메인 계층은 하드웨어·네트워크 무의존**. 기획 단계에서 언어·패키지 제약은 없다(G-01, 2026-10-18). 구현 위치가 `tools/` 이면 그 규칙(표준 라이브러리만)을 따른다.
4. **개인정보**: 원본 MAC·페이로드·SSID·기기 이름 저장 금지, 저장 전 Privacy gate가 거부. 사람 위치가 아닌 안경 신호 위치만 다룸. 토큰 규칙(HMAC-SHA256 앞 16자)은 펌웨어와 동일.
5. **합성 표시**: 시뮬레이터 산출물과 그것으로 낸 모든 지표·그래프·보고서에 "실제 측정 아님" 표시. 실측에 고장 주입한 결과는 "실측 변형".
6. **값 하드코딩 금지**: 창 길이, 임계값, 전파 모델 계수, 센서 좌표는 설정 파일에서 읽는다.
7. **수치 목표는 측정 후 결정**: 지연·처리량·정확도 목표는 비워 둔다(ARC-NFR-07, ING-NFR-03).
8. 법규(통신비밀보호법·전파법·개인정보 보호법·위치정보법) 적용 여부는 **기관 확인 필요**. 승인은 외부 승인 사이트에서 관리한다(저장소는 승인 항목을 검사하지 않음, 2026-11-03).

## 구현 단계 (개략)

1. 공통 스키마·포트·csv/sim 어댑터 → 2. 창·탐지·위치·위치 지표 → 3. Recorder·replay·Clock → 4. serial 어댑터(가짜 포트로 시험) → 5. mqtt·API·대시보드 → 6. 실장비 연결.

## 기존 문서와의 불일치 (정리 필요)

- `devices/hardware_plan.md` 는 토큰 키를 "세션 키"로, 코드·펌웨어는 "실험 키"로 적음 → decisions.md G-07.
- `README.md`·`tools/aiglass/evaluate.py`·`detector.signatures` 는 기종 분류 전제 → decisions.md G-14.
