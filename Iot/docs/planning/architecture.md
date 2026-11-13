# 전체 아키텍처 개략 계획: 하드웨어 독립 위치 추정 프로그램

> 작성 2026-10-18. 이 문서는 **개략 계획**이다. 세부 설계는 구성요소마다 별도 문서로 나중에 쓴다.
> 표기: **[출처]** 근거 문서(`knowledge/hw_abstraction_prior_art.md`) / **[현행]** 저장소에 이미 있는 것 / **[제안]** 결정 아님. 미결정 사항은 10절에 모았다.
> 측정값은 없다. 성능, 지연, 정확도를 나타내는 수치는 적지 않는다.

## 1. 목적

- 4 m × 4 m 구역 모서리의 센서(BLE: XIAO ESP32-C3, Wi-Fi: ESP32-C5)가 보낸 관측으로 **연구실 소유 AI 안경의 위치**를 추정한다(`devices/hardware_plan.md` §1).
- 기종 분류는 하지 않는다. "안경 신호인지 아닌지"만 규칙으로 판정한다.
- **하드웨어 의존 제거**: 프로그램 전체를 센서 없이 개발·실행·시험할 수 있게 한다. 입력은 시뮬레이터나 기록 재생으로 대신한다. 실제 ESP32는 여러 입력 어댑터 중 하나일 뿐이다.
- 범위 밖: 사람 식별·추적, 통신 내용 수집, 원본 MAC·페이로드·SSID·이름 저장.

## 2. 전체 구성요소 목록 (구현 대상)

| # | 구성요소 | 책임 | 현행 관련 |
|---|---|---|---|
| C01 | **Source 어댑터: sim** | 가상 안경, 대조 기기, 센서 배치로 관측 이벤트를 생성한다. 경로, 잡음, 고장 주입, seed 고정 | `example_data.py`(시행 단위 합성) |
| C02 | **Source 어댑터: replay** | 기록 파일을 실시간, 배속, 최대 속도로 재생한다. 원래 observer_id와 시각을 보존한다 | 없음 |
| C03 | **Source 어댑터: csv-import** | 기존 `observations.csv`와 `trials.csv`를 이벤트 스트림으로 바꾼다 | `datasets.py` |
| C04 | **Source 어댑터: serial** | USB JSON Lines(`hello/obs/hb/ack/err`)를 읽고, 노드에 `ID/KEY/START/STOP` 명령을 보낸다 | 펌웨어 프로토콜(`firmware/README.md`) |
| C05 | **Source 어댑터: mqtt** | 센서 직접 전송 경로(§3.2)의 메시지를 받는다 | 펌웨어 `OUTPUT=mqtt`는 계획만 있음 |
| C06 | Source 어댑터: 기타(예비) | UART 경유, 폰 경유, 기준 수신기(nRF·모니터 모드) 변환기 | 미구현 |
| C07 | **Ingest** | 여러 소스를 하나의 이벤트 버스로 모은다. 연결 상태와 하트비트 감시, 소스 상태 이벤트 발행 | `make ingest` 미구현 |
| C08 | **Normalize / Privacy gate** | 스키마 검증, 금지 필드·MAC 형태 값 차단, 토큰 확인, 단위·채널 정규화 | `schema.py`, `anonymize.py` |
| C09 | **Recorder** | 정규화된 이벤트와 소스 상태를 기록 파일로 남긴다. 이 파일은 C02의 입력이 된다 | 없음 |
| C10 | **Time alignment** | 장치 시각(`t_device_ms`; 현행 펌웨어는 `t_dev_ms`를 내보내며 디코더가 매핑)을 서버 시각으로 옮긴다(노드별 오프셋·드리프트). 시행 기준 `t_rel_s`로도 바꾼다 | 없음 |
| C11 | **Windowing** | 시간 창을 만들고, 창마다 센서×토큰별 RSSI를 요약한다 | `detector.py` `window_s` |
| C12 | **Detection rule** | 관측 또는 창이 "안경 신호"인지 규칙으로 판정한다. 규칙은 설정에서 읽는다 | `detector.py` `signature_rule` |
| C13 | **Localization** | 창 요약과 센서 좌표로 위치를 추정한다. 방법은 플러그인(가중 중심, 삼변측량, RSSI 지도 kNN 등) | `locate` 미구현 |
| C14 | **Evaluation** | 정답 위치(격자점)와 비교해 위치 지표와 기존 탐지 지표를 계산한다 | `evaluate.py`, `metrics.py` (위치 지표 없음) |
| C15 | **Storage** | 원본, 기록, 가공, 결과를 나눠 저장하고 manifest를 남긴다 | `data/`, `results/`, `common.build_manifest` |
| C16 | **API / UI** | 실시간 위치·센서 상태 조회, 대시보드, 재생 제어 | 없음 |
| C17 | **Config** | 실험, 센서 배치, 소스 선택, 규칙, 창, 위치 방법을 설정한다. 코드에 값을 넣지 않는다 | `experiments/<EXP>/config.json` |
| C18 | **Clock** | 실제 시계와 모의 시계(재생·시뮬레이션용)를 같은 인터페이스로 제공한다 | 없음 |
| C19 | **CLI / Test** | `make` 하위 명령, 단위·통합·재생 회귀 시험, 하드웨어 없는 CI | `__main__.py`, `Makefile`, `tests/` |

## 3. 계층과 의존 방향

```
              [구동하는 쪽]                                [구동되는 쪽]
  CLI(make) · API/UI · Test harness              Storage · Recorder · Clock · UI 출력
          │                                                ▲
          ▼                                                │ (포트: Sink/Store/Clock)
 ┌───────────────────────── Application (파이프라인 조립) ─────────────────────────┐
 │  Ingest → Normalize/Privacy → TimeAlign → Window → Detect → Locate → Evaluate  │
 │              ▲ 순수 도메인 로직: 하드웨어·네트워크·파일 형식을 모름              │
 └──────────────┼─────────────────────────────────────────────────────────────────┘
                │ (포트: ObservationSource)
   ┌────────────┼──────────────┬──────────────┬──────────────┬──────────────┐
  sim        replay       csv-import        serial          mqtt        (예비)
 (가상)      (기록 파일)   (기존 CSV)     (USB/ESP32)   (브로커/ESP32)
```

- 의존 방향은 **바깥 → 안쪽**만 허용한다. 도메인(Detect, Locate 등)은 어댑터를 import하지 않는다. [출처: Cockburn, 포트와 어댑터]
- 하드웨어에 닿는 코드는 serial과 mqtt 어댑터뿐이다. 이 둘은 별도 프로세스로 분리할 수 있다. [출처: Kismet 데이터소스]

## 4. 핵심 인터페이스 초안 (이름, 책임, 입출력만)

| 포트 | 책임 | 입력 | 출력 |
|---|---|---|---|
| `ObservationSource` | 열기, 설정, 시작, 중지, 닫기. 이벤트 스트림 제공 | 소스 설정(종류, 대상 observer 목록, 키 참조) | `ObservationEvent` 스트림, `SourceStatusEvent` 스트림 |
| `NodeControl` (선택) | 실장비 명령(ID, KEY, START, STOP, CH, FILTER, SELFTEST). sim은 흉내만 낸다 | 명령 | ack 또는 err |
| `Clock` | 현재 시각, 대기. 재생 시 모의 시각 | — | 서버 시각 |
| `PrivacyGate` | 금지 필드와 MAC 형태 값을 차단하고 토큰 형식을 확인 | `ObservationEvent` | 통과한 이벤트 또는 거부 사유 |
| `TimeAligner` | 노드별 장치 시각을 서버 시각으로 변환 | obs와 hb 이벤트 | `t_event_ms`, 정렬 품질 표시 |
| `Windower` | 창을 나누고 요약 | 정렬된 이벤트, 창 설정 | `WindowSummary`(창 시작·끝, observer별 토큰별 RSSI 통계, 관측 수) |
| `DetectionRule` | 안경 신호 여부 판정 | 이벤트 또는 `WindowSummary`, 규칙 설정 | 판정(참/거짓), 일치한 규칙 ID |
| `Localizer` | 위치 추정 | `WindowSummary`(안경 판정분), 센서 좌표 | `LocationEstimate`(x, y, 불확실도, 사용 센서 수, 방법 ID) |
| `GroundTruthSource` | 정답 위치와 시각 제공 | 시행·격자 기록 또는 sim 경로 | (시각, x, y) |
| `Evaluator` | 지표 계산 | 추정과 정답 | 지표 표, manifest |
| `EventSink` / `Recorder` | 기록, 전달 | 모든 이벤트 | 파일 또는 외부 출력 |
| `ResultStore` | 결과 저장, 조회 | 추정, 지표 | 저장 위치 |

## 5. 관측 이벤트 공통 스키마 초안

공통 머리말은 시각 2종과 센서 ID다. 모달리티별 필드는 확장으로 둔다. [출처: ROS Header, MCAP log/publish time, SensorThings phenomenon/resultTime]

| 필드 | 설명 | `observations.csv` 대응 | 펌웨어 `obs` 대응 |
|---|---|---|---|
| `schema_version` | 이벤트 스키마 판 | 없음(신규) | 없음 |
| `kind` | `obs` / `hb` / `status` / `truth` | (obs만 있음) | `type` |
| `source_id` | 어댑터 인스턴스(sim, replay, serial 포트 등) | 없음(신규, PROVENANCE로 대체 중) | 없음 |
| `observer_id` | 센서 ID(좌표는 설정에서 조회) | `observer_id` | `observer_id` |
| `t_device_ms` | 장치 시각(부팅 기준, ≈phenomenonTime) | 없음 | `t_dev_ms` (현행 펌웨어 이름, 새 이름 `t_device_ms` 로 변경 예정 — 펌웨어 수정 필요, 미구현. 전환기에는 디코더가 `t_device_ms`로 매핑) |
| `t_server_ms` | 서버 수신 시각(UTC epoch ms, Clock 포트가 찍음, ≈resultTime) | `started_at`+`t_rel_s`로 계산 | 수신 측 부여 |
| `trial_id` / `t_rel_s` | 시행 기준 시각(평가용, 정렬 후 부여) | `trial_id`, `t_rel_s` | 없음 |
| `modality` | `ble` / `wifi` | `modality` | `modality` |
| `device_token` | 실험별 HMAC 토큰 | `device_token` | `device_token` |
| `rssi_dbm`, `channel` | 수신 세기, 채널 | 같은 이름 | 같은 이름 |
| `ble_*` | pdu_type, company_id, service_uuids, name_pattern, tx_power_dbm | 같은 이름 | 같은 이름 |
| `wifi_*` | frame_subtype, oui, mac_randomized, ie_signature | 같은 이름 | 같은 이름 |
| `synthetic` | 합성 또는 재생 데이터 표시 | 설정 `data_status`로 표현 | 없음 |

- CSV로 내보낼 때는 현행 `observations.csv` 컬럼만 쓰고, 신규 필드는 `inputs.extra_columns_allowed` 절차를 따른다(`data/README.md`).
- 금지 컬럼과 MAC 형태 값 규칙은 이벤트 단계(C08)에서도 똑같이 적용한다.

## 6. 하드웨어 독립 검증 방법

1. **단위 시험**: 도메인 구성요소(C10~C14)를 고정 입력으로 시험한다. 손계산 기대값을 쓰고 하드웨어나 네트워크는 없다.
2. **시뮬레이션 시험**: sim 어댑터로 시험한다. 좌표를 알고 있는 가상 안경과 seed를 쓰고, 출력에는 "합성" 표시를 붙인다. 여기서 확인하는 것은 **파이프라인이 동작하는지**뿐이고 실제 성능을 뜻하지 않는다.
3. **고장 주입**: 노드 끊김, 하트비트 누락, 큐 넘침(`n_drop`), 시계 드리프트, 중복·역순 이벤트, 금지 필드 섞임을 넣는다. [출처: ros2_control mock `disable_commands`]
4. **계약 시험(contract test)**: 모든 `ObservationSource` 어댑터가 같은 시험 묶음을 통과해야 한다. serial과 mqtt는 가짜 포트, 가짜 브로커, 기록된 JSON Lines로 시험한다.
5. **기록·재생 회귀**: 같은 기록 파일과 같은 설정이면 같은 위치 결과가 나와야 한다(결정성). [출처: rosbag2, Kismet pcapfile realtime]
6. **실장비 단계**: 마지막에 serial과 mqtt 어댑터만 바꿔 같은 시험을 반복한다. 결과는 실측으로 따로 표시한다.

## 7. 요구사항

### 기능 (FR)

- **ARC-FR-01** 모든 입력은 `ObservationSource` 포트를 통해서만 들어온다.
- **ARC-FR-02** sim, replay, csv-import 어댑터만으로 수집 → 판정 → 위치 → 평가 전 과정을 실행할 수 있다.
- **ARC-FR-03** 어댑터 선택과 인자는 설정이나 CLI 인자로만 바꾸고, 도메인 코드는 바꾸지 않는다.
- **ARC-FR-04** 모든 이벤트는 5절 공통 스키마를 따르고, 스키마 판(version)을 가진다.
- **ARC-FR-05** Privacy gate는 금지 필드, MAC 형태 값, 토큰 형식 위반을 저장 전에 차단하고 사유를 기록한다.
- **ARC-FR-06** Recorder 기록은 replay로 재생할 수 있다. 재생 속도는 실시간, 배속, 최대 속도이고 observer_id와 두 시각을 보존한다.
- **ARC-FR-07** 시각은 `Clock` 포트에서만 얻는다. 재생과 시뮬레이션 때는 모의 시계를 쓴다.
- **ARC-FR-08** Time alignment는 노드별 장치 시각을 서버 시각으로 바꾸고 정렬 품질을 함께 낸다.
- **ARC-FR-09** 탐지 규칙, 창 길이, 최소 센서 수, 위치 방법은 설정에서 읽는다(`tools/AGENTS.md`).
- **ARC-FR-10** `Localizer`는 플러그인 방식이다. 같은 입력에 여러 방법을 돌려 비교할 수 있다.
- **ARC-FR-11** 위치 평가는 `GroundTruthSource`로 정답을 받는다. sim은 경로, 실측은 격자 기록을 쓴다.
- **ARC-FR-12** 소스 상태(연결, 하트비트, 버림 수)를 이벤트로 내보내고 UI와 기록에 남긴다.
- **ARC-FR-13** 결과를 쓰는 모든 실행은 manifest를 남긴다(입력, 설정 해시, 소스 종류, 합성 여부).

### 비기능 (NFR)

- **ARC-NFR-01** 하드웨어가 없는 PC에서 전체 시험이 통과한다.
- **ARC-NFR-02** 같은 입력, 설정, seed이면 같은 결과가 나온다(결정성).
- **ARC-NFR-03** 도메인 계층은 하드웨어, 네트워크, 파일 형식 라이브러리에 의존하지 않는다.
- **ARC-NFR-04** 합성·재생 결과에는 "실제 측정 아님" 표시가 빠지지 않는다(`SYNTHETIC_BANNER`).
- **ARC-NFR-05** 원본 MAC, 페이로드, SSID, 이름 원문은 어느 계층에도 남지 않는다. 기록 파일과 로그도 마찬가지다.
- **ARC-NFR-06** 새 어댑터는 도메인 코드를 바꾸지 않고 추가하며, 계약 시험을 통과해야 한다.
- **ARC-NFR-07** 실시간 처리 지연과 처리량 목표는 측정 후 정한다. 지금은 값을 두지 않는다.

## 8. 필수 조건

- 루트, `tools/`, `firmware/`, `data/`, `knowledge/`의 AGENTS.md 규칙을 따른다. 특히 외부 패키지를 추가하려면 먼저 묻고, 실험 값은 코드에 넣지 않으며, make로 실행한다.
- 펌웨어 출력 필드명과 토큰 규칙(HMAC-SHA256, 앞 16자)은 PC 쪽과 같아야 한다.
- 개인 식별, 추적, 통신 내용 저장 기능은 만들지 않는다. 사람 위치는 다루지 않고 안경 신호의 위치만 다룬다.
- 승인은 외부 승인 사이트에서 관리한다. 저장소는 승인 항목(ethics)을 두거나 검사하지 않는다(2026-11-03).

## 9. 단계 (개략, 순서 제안)

1. 공통 스키마, 포트, csv-import, sim 어댑터 → 2. Window, Detect, Locate, Evaluate(위치 지표) → 3. Recorder, replay, Clock → 4. serial 어댑터(가짜 포트로 시험) → 5. mqtt와 API/UI → 6. 실장비 연결.
각 단계의 세부 계획은 별도 문서로 쓴다.

## 10. 미결정 사항

| ID | 사항 | 선택지와 장단점 |
|---|---|---|
| D-01 | 구현 언어와 외부 패키지 | (a) Python 표준 라이브러리만: 현행 규칙과 맞지만 시리얼, MQTT, 웹 UI를 직접 구현해야 한다. (b) Python + 최소 패키지(pyserial, paho-mqtt 등): 구현이 쉽지만 `tools/AGENTS.md`에 따라 사전 승인이 필요하다. (c) 어댑터만 별도 프로세스로 두고 다른 언어 허용: 격리가 좋지만 관리 대상이 둘이 된다. **[제안] (b)를 어댑터 패키지에만 한정** |
| D-02 | 프로세스 구조 | (a) 단일 프로세스: 단순하다. (b) 어댑터를 별도 프로세스로 두고 로컬 IPC나 MQTT로 연결(Kismet 방식): 장애와 권한을 격리하지만 복잡해진다 |
| D-03 | 내부 이벤트 버스 | (a) 메모리 큐: 단순하고 결정적이다. (b) MQTT 브로커를 내부 버스로도 사용: 실장비 경로와 같아지지만 시험에 브로커가 필요하다 |
| D-04 | 기록 파일 형식 | (a) JSON Lines: 펌웨어 출력과 같고 의존성이 없지만 크고 인덱스가 없다. (b) CSV 확장: 현행 도구와 맞지만 이벤트 종류가 섞이면 불편하다. (c) MCAP: 인덱스와 기존 도구가 있지만 외부 패키지가 필요하다. (d) SQLite(표준 라이브러리): 조회가 쉽지만 스트리밍 추가에 제약이 있다 |
| D-05 | 시행(trial) 개념과 연속 스트림의 관계 | (a) 기존 시행 단위 유지(위치 실험도 시행=격자점×반복): 현행 평가를 재사용할 수 있다. (b) 연속 세션과 정답 타임라인: 이동 시연에 맞지만 평가 코드를 새로 써야 한다. (c) 둘 다 지원: 범위가 커진다 |
| D-06 | 시간 기준과 동기화 | (a) 서버 수신 시각만 사용: 단순하지만 네트워크 지연이 섞인다. (b) `t_device_ms`와 hb로 노드별 오프셋 추정: 정확하지만 구현이 필요하다. (c) chrony와 노드 SNTP: 직접 전송 경로에서만 가능하다(§3.4). 정확도는 측정 전이다 |
| D-07 | 창 정책 | (a) 고정 창: §3.4 계획에 1 s 언급이 있지만 확정은 아니다. (b) 슬라이딩 창. (c) 이벤트 수 기반. 길이 값은 실측 후 정한다 |
| D-08 | 판정 단위 | (a) 관측마다 판정 후 창 집계. (b) 창 요약에 판정. 현행 `detector.py`는 시행 단위다 |
| D-09 | 위치 출력 형태 | (a) 연속 좌표(x, y). (b) 구역/사분면. (c) 둘 다. 평가 지표 선택과 연결된다 |
| D-10 | 안경 토큰이 여러 개일 때(주소 랜덤화) 묶는 방법 | (a) 규칙 일치 토큰을 모두 "안경 하나"로 간주: 단순하지만 대상이 둘 이상이면 틀린다. (b) 대상을 한 번에 하나만 두는 실험 설계로 제한. (c) 토큰 연결 기법: 추적 위험이 있어 범위 검토가 필요하다 |
| D-11 | BLE와 Wi-Fi 결합 | (a) 따로 위치를 낸 뒤 비교. (b) 결합 추정. (c) 하나만 사용. 데이터를 보기 전에는 판단할 수 없다 |
| D-12 | 시뮬레이터 신호 모델 | (a) 로그 거리 경로손실 + 가우시안 잡음: 단순하지만 실제와의 차이를 모른다. (b) 실측 기록을 재표본화: 현실적이지만 실측이 필요하다. (c) 둘 다. 어느 쪽이든 결과를 실제 성능으로 쓰지 않는다 |
| D-13 | 키 관리 위치 | (a) 현행 `~/.config/aiglass/keys/<EXP>.key`를 서버에서 노드로 전송. (b) 노드별 키. 시뮬레이터에서 키를 어떻게 처리할지도 포함 |
| D-14 | API/UI 방식 | (a) 정적 SVG/HTML 파일 생성(현행 연장). (b) 표준 라이브러리 HTTP 서버와 폴링. (c) 웹 프레임워크와 WebSocket(외부 패키지). 서버 위치(노트북, 원격)도 미정이다 |
| D-15 | 저장소 배치 | (a) `tools/aiglass/` 아래 하위 패키지로 확장. (b) 새 최상위 패키지로 분리. Makefile과 시험 구조에 영향이 있다 |
| D-16 | 공통 스키마 신규 필드(`source_id`, `t_device_ms`, `t_server_ms`, `schema_version`)의 CSV 반영 | (a) 이벤트 기록에만 두고 CSV에는 넣지 않음. (b) `extra_columns_allowed`로 추가. (c) `data/README.md` 스키마 개정 |

## 11. 출처

선행 사례 요약과 적용 판단: [`knowledge/hw_abstraction_prior_art.md`](../../knowledge/hw_abstraction_prior_art.md)

- A. Cockburn, Hexagonal architecture — https://alistair.cockburn.us/hexagonal-architecture/ [확인 2026-10-18]
- Kismet Datasources (개발 문서) — https://www.kismetwireless.net/docs/dev/datasources/ [확인 2026-10-18]
- Kismet Pcapfile 데이터소스 — https://www.kismetwireless.net/docs/readme/datasources/pcapfile/ [확인 2026-10-18]
- ROS 2 `std_msgs/Header.msg` — https://github.com/ros2/common_interfaces/blob/rolling/std_msgs/msg/Header.msg [확인 2026-10-18]
- ROS 2 `sensor_msgs` README — https://github.com/ros2/common_interfaces/blob/rolling/sensor_msgs/README.md [확인 2026-10-18]
- ros2_control mock components — https://github.com/ros-controls/ros2_control/blob/master/hardware_interface/doc/mock_components_userdoc.rst [확인 2026-10-18]
- rosbag2 — https://github.com/ros2/rosbag2 [확인 2026-10-18]
- MCAP 명세 — https://mcap.dev/spec [확인 2026-10-18]
- OGC SensorThings API Part 1 v1.1 (18-088) — https://docs.ogc.org/is/18-088/18-088.html [확인 2026-10-18]
- OGC SensorThings API v1.0 (15-078r6) — https://docs.ogc.org/is/15-078r6/15-078r6.html [확인 2026-10-18]
- 저장소 내부 근거: `devices/hardware_plan.md` §3.2–3.4, `firmware/README.md`(프로토콜), `data/README.md`, `tools/aiglass/schema.py`, `tools/aiglass/detector.py`
