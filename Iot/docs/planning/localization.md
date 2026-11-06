# 위치 추정 엔진과 위치 평가: 개략 계획

> 작성 2026-10-18. **개략 계획**이다. 측정값은 없고 어떤 수치도 이 연구실의 성능을 뜻하지 않는다.
> 표기: **[출처]** 원문 확인(§10) / **[추정]** 확인 안 된 판단 / **미확인**. 결정이 필요한 것은 모두 §9 미결정 사항에 두고 채택하지 않았다.
> 관련 문서: [`architecture.md`](architecture.md)(포트 `Windower`·`Localizer`·`GroundTruthSource`·`Evaluator`, 미결정 D-07·D-09·D-10·D-11), [`../../devices/hardware_plan.md`](../../devices/hardware_plan.md) §3.1·§3.4·§4, [`../../knowledge/localization_methods.md`](../../knowledge/localization_methods.md)(근거 정리).

## 1. 목적

- 4 m × 4 m 구역 모서리 센서(C1–C4, `hardware_plan.md` §3.1)의 창(window) 단위 RSSI 요약으로 **연구실 소유 AI 안경 신호원의 위치**(좌표 또는 구역)와 **불확실도**를 낸다.
- 알고리즘은 플러그인으로 교체할 수 있고, **실제 센서 없이**(합성·재생 입력) 같은 코드로 실행·시험·평가할 수 있어야 한다.
- 범위 밖: 사람 식별·추적, 기종 분류, 신호를 내지 않는 안경 탐지, 원본 MAC 저장.

## 2. 입력/출력 계약 (추상)

입력은 `Windower`가 만든 `WindowSummary` 중 탐지 규칙(`DetectionRule`)을 통과한 신호원 몫이다. 위치 엔진은 수집 장비·전송 방식을 모른다.

| 구분 | 항목 (초안) | 설명 |
|---|---|---|
| 입력 | `window`: `t_start`, `t_end` | 서버 시각 기준(정렬은 `TimeAligner` 책임) |
| 입력 | `target_key` | 탐지 규칙이 묶은 신호원 키(토큰 묶는 방법은 D-10). 원본 주소 아님 |
| 입력 | `per_sensor[]`: `observer_id`, `modality`(ble/wifi), `n_obs`, RSSI 요약(예: 중앙값·평균·최대·표준편차), `channel`(있으면) | 요약 통계 종류는 LOC-D-03 |
| 입력 | `layout`: 센서 좌표(x, y, z), 구역 경계 정의 | `config.json` 에서 읽음 |
| 입력 | `calibration_model`(선택) | §4 보정 결과물(버전·해시 포함) |
| 출력 | `LocationEstimate`: `x`, `y`(m, 원점 C1), `uncertainty`(형태는 LOC-D-05), `zone_id`, `n_sensors_used`, `method_id`, `calibration_id`, `status` | `status` ∈ {`ok`, `insufficient_sensors`, `no_detection`, `degenerate`} — 추정을 못 내면 이유를 남긴다 |
| 출력 | `debug`(선택) | 센서별 가중치·잔차 등. 기록 여부는 설정 |

- 구역(`zone_id`)은 좌표를 구역 정의에 대응시키는 **별도 단계**(`ZoneMapper`)로 둔다. 구역 직접 분류 방식(예: 지문 기반)은 좌표 없이 구역만 낼 수 있게 허용한다.
- 추적(시간 평활)은 단일 창 추정 뒤의 **별도 단계**(`Tracker`)로 둔다(§5).

## 3. 알고리즘 후보 비교

| 방법 | 필요 입력 | 보정 필요 | 장점 | 단점·주의 | 근거 |
|---|---|---|---|---|---|
| 근접(최강 센서 = 가장 가까운 모서리) | 센서별 RSSI | 센서 간 수신 편차 보정 정도 | 가장 단순, 사분면 판정 기준선 | 좌표 해상도 없음, 센서 편차·차폐에 민감 | Zafari 2019(근접 기반 개념) [출처] |
| 가중 중심(WCL) | RSSI(dB), 센서 좌표 | 경로손실 지수 추정 불필요; 하한값 `P_min` 설정 필요 | 항상 해를 낸다, 차폐 잡음이 클 때 삼변측량보다 강건 | 경계 근처에서 **중심 쪽으로 편향** — 4 m 구역의 가장자리 격자점 오차가 커질 수 있음 | Wang et al. 2010 [출처] |
| Min-max(경계 상자) | 거리 추정(경로손실 모델) | 경로손실 파라미터 | 계산이 싸고 거리 편향에 둔감, 상자 안으로 제한돼 큰 이상치가 없음 | 거리 오차가 작으면 삼변측량보다 부정확, **앵커 영역 밖 대상** 오차 큼 | Langendoen & Reijers 2003; Booranawong et al. 2020 [출처] |
| 삼변측량(최소제곱) | 거리 추정 3개 이상 | 경로손실 파라미터(A, n) | 모델이 맞으면 정확 | RSSI→거리 변환 오차·다중경로에 민감, 일관성 없는 입력에서 이상치 | Zafari 2019; Langendoen & Reijers 2003 [출처] |
| 베이즈 격자(우도 지도) | RSSI, 신호 모델 또는 지문 분포 | 모델 파라미터 또는 지문 | 불확실도(사후분포)를 자연스럽게 냄, 구역 확률 직접 산출 | 우도 모델 가정(가우시안·독립)이 틀릴 수 있음, 격자 해상도 선택 필요 | Zafari 2019(확률적 방법) [출처] |
| 지문 kNN / 가중 kNN | 센서별 RSSI 벡터 | **현장 지문 수집**(격자점별 오프라인 측정) | 경로손실 모델 불필요, 환경 특성 흡수 | 수집 비용, 환경·배치·신호원 변화 시 재수집; 비컨으로 만든 지도가 안경에 맞는지 **미확인** | Zafari 2019; Faragher & Harle 2015 [출처] |
| 입자 필터(추적) | 창별 관측 또는 단일 창 추정 | 운동 모델·관측 모델 | 시간 정보로 변동 억제, 불확실도 표현 | 난수 사용 → seed 고정 필요, 파라미터 많음 | Shen et al. 2020 [출처] |
| 칼만 평활(RSSI 또는 좌표) | 시계열 | 잡음 분산 설정 | 단순, 지연 작음 | 위치 추정법이 아니라 전처리/후처리; 정지·이동 가정에 따라 지연·과평활 | Shen et al. 2020(칼만 전처리 + PF) [출처] |

공통 주의(근거): BLE RSSI는 빠른 페이딩에 취약하다 [출처: Faragher & Harle 2015]. 광고 채널 37/38/39의 RSSI가 서로 다르고 소비자 장치는 이를 합쳐 보고해 분산이 커진다 [출처: Powar et al. 2017]. 사람 몸 차폐는 세 채널을 함께 떨어뜨리고 다중경로 페이딩은 한 채널만 떨어뜨릴 수 있다 [출처: Naghdi & O'Keefe 2020]. ESP32 스캔 결과에 채널이 붙는지는 **미확인**.

이 구역(4 m, 앵커 4개, 2.4 GHz BLE)에서의 기대 정확도는 **미확인**이다. 문헌 수치(예: 600 m²·비컨 19개에서 95% 오차 < 2.6 m [출처: Faragher & Harle 2015], 중앙값 1.16 m [출처: Shen et al. 2020])는 조건이 달라 목표값으로 옮기지 않는다.

## 4. 보정(calibration) 절차 개요

보정 결과는 `calibration_model`(버전, 생성 시각, 입력 해시, 사용 신호원 종류)로 저장하고 위치 추정·평가 manifest 에 ID를 남긴다.

1. **배치 확인**: 센서 좌표·높이·안테나 방향 기록(`hardware_plan.md` §3.1).
2. **센서 간 수신 편차**: 기준 비컨을 같은 거리·방향에 두고 센서별 RSSI 차이를 측정 → 센서별 오프셋 후보. 필요성 자체는 측정 후 판단(LOC-D-04).
3. **경로손실 파라미터**(거리 기반 방법만): 비컨을 알려진 격자점에 두고 `RSSI = −10 n log10(d) + A` [출처: Zafari 2019]의 A, n을 센서별 또는 공통으로 적합. 적합 오차를 함께 기록.
4. **지문 지도**(지문 방법만): 1 m 격자 25점(`hardware_plan.md` §2.4)에서 창 요약 벡터 수집. 수집 세션과 평가 세션을 분리(같은 세션 재사용 금지).
5. **신호원 차이**: 비컨과 안경은 송신 출력·안테나가 달라 A가 다를 수 있다 [추정]. 안경별 보정 필요 여부, 또는 절대값 대신 센서 간 상대 RSSI를 쓰는 방법은 LOC-D-04.
6. **드리프트 감시**: 고정 위치 기준 비컨을 시행 중에도 관측해 보정 유효성을 점검하는 방안. 참조 태그로 보정하는 선행 사례는 LANDMARC(Ni et al. 2004)이나 내용은 **미확인**(서지만 확인).

## 5. 플러그인 구조

```
WindowSummary ─▶ FeatureExtractor ─▶ Localizer(method) ─▶ Tracker(선택) ─▶ ZoneMapper ─▶ LocationEstimate
                                         ▲
                       CalibrationModel ─┘ (Calibrator가 보정 데이터로 생성)
```

| 인터페이스 | 책임 | 비고 |
|---|---|---|
| `FeatureExtractor` | 창 요약 → 방법이 쓰는 특징(센서별 대표 RSSI, 채널 분리 여부, 결측 표시) | 요약 통계 선택은 설정 |
| `Calibrator` | 보정 데이터(비컨 격자 기록) → `CalibrationModel` | 방법마다 다른 모델 형식, 공통 메타데이터 |
| `Localizer` | `describe()`: `method_id`, 최소 센서 수, 보정 필요 여부, 불확실도 지원 여부 / `locate(features, layout, calib) → LocationEstimate` | 상태 없음(단일 창). 결정적 |
| `Tracker` | 이전 상태 + 새 추정 → 평활된 추정 | 칼만·입자 필터 등. 난수는 seed 설정 필수 |
| `ZoneMapper` | 좌표 → 구역 ID | 구역 정의는 설정 |
| 레지스트리 | `config.json` 의 `localization.method`, 파라미터로 플러그인 선택 | 코드에 임계값·좌표 하드코딩 금지(`tools/AGENTS.md`) |

하드웨어 독립 시험: (1) 손계산 가능한 고정 입력(예: 네 센서 같은 RSSI → 중심)으로 단위 시험, (2) 합성 장면(정답 경로 + 신호 모델로 생성한 창 요약)으로 회귀 시험, (3) 기록 재생으로 실측 재평가. 합성 결과는 `SYNTHETIC_BANNER`를 붙이고 성능 수치로 쓰지 않는다. 합성 신호 모델 선택은 `architecture.md` D-12.

## 6. 평가 지표 정의 초안

기호: 평가 단위 *i*의 정답 위치 **p**ᵢ, 추정 **p̂**ᵢ. 평가 단위(창 또는 시행)는 LOC-D-07. ISO/IEC 18305는 시험점 정답에 대한 **점 오차 통계**를 쓰고, 정확도 외에 지연·갱신률·구역 정답 확률 등을 함께 다룬다 [출처: Moayeri 2021의 설명]. 표준 원문은 유료라 **미확인**.

| 지표 | 정의 | 분모 | 단위 |
|---|---|---|---|
| 점 오차 eᵢ | ‖**p̂**ᵢ − **p**ᵢ‖₂ (수평 2D; z 처리 LOC-D-06) | — | m |
| 오차 중앙값, p75, p90, 최대 | eᵢ 의 분위수(선형 보간, `knowledge/metrics.md` 와 같은 방식) | `status=ok` 인 평가 단위 수 | m |
| 평균 오차, RMS 오차 | (1/N)Σeᵢ, √((1/N)Σeᵢ²) | 같음 | m |
| 오차 CDF | F(r) = #{eᵢ ≤ r}/N | 같음 | 비율 |
| 편향 벡터, 공분산 | mean(**p̂**ᵢ − **p**ᵢ), 오차 벡터 공분산 (설치·좌표 문제 진단용 [출처: Moayeri 2021]) | 같음 | m, m² |
| 구역 정확도(조건부) | #{zone(**p̂**ᵢ) = zone(**p**ᵢ)} / N_ok | `status=ok` 단위 | 비율 |
| 구역 정확도(종단) | #{구역 정답} / N_pos (추정 못 낸 단위는 오답) | 안경이 실제 신호를 낸 단위 수 | 비율 |
| 가용률(availability) | N_ok / N_pos | 안경이 실제 신호를 낸 단위 수 | 비율 |
| 첫 위치 지연 | 첫 `ok` 추정 시각 − 안경 작동 시각 | 위치를 낸 시행 | s |
| 불확실도 적합도 | #{eᵢ ≤ 보고 반경ᵢ}/N_ok 를 명목 수준과 비교 | `status=ok` 단위 | 비율 |
| 오탐 위치율 | 음성(안경 없음) 단위 중 `ok` 추정을 낸 비율 | 음성 단위 수 | 비율 |

- 오차 통계는 반드시 가용률과 함께 보고한다(추정 못 낸 단위를 오차에서 빼면 낙관적이 된다 — 기존 지연 지표와 같은 원칙).
- 격자점별·조건별(방향, 차폐, 안경 상태, 방식 ble/wifi/ble+wifi) 분해 보고. 가장자리·꼭짓점 격자점은 따로 표시(WCL 중심 편향, min-max 영역 밖 오차 [출처]).
- 신뢰구간: 비율은 Wilson(현행). 분위수 구간 방법은 LOC-D-08.

## 7. 요구사항

### 기능 (LOC-FR)
- **LOC-FR-01** `WindowSummary`(탐지 통과분)와 `layout`만으로 `LocationEstimate`를 낸다. 수집 장비·전송 방식에 의존하지 않는다.
- **LOC-FR-02** 위치 방법은 설정의 `method_id`로 선택하고, 같은 입력에 여러 방법을 돌려 비교할 수 있다.
- **LOC-FR-03** 최소 1개의 보정 불필요 방법(근접 또는 WCL)과 1개의 보정 필요 방법(삼변측량·min-max·지문 중)을 지원한다(어느 것을 먼저 할지는 LOC-D-01).
- **LOC-FR-04** 사용 가능한 센서 수가 방법의 최소값 미만이면 추정 대신 `status=insufficient_sensors`를 낸다.
- **LOC-FR-05** 좌표를 구역으로 바꾸는 `ZoneMapper`, 구역 정의는 설정에서 읽는다.
- **LOC-FR-06** 보정 데이터로 `CalibrationModel`을 만들고 ID·입력 해시를 기록한다. 보정 세션과 평가 세션을 분리해 기록한다.
- **LOC-FR-07** 시간 평활(`Tracker`)은 켜고 끌 수 있고, 평가 시 평활 전·후를 모두 계산할 수 있다.
- **LOC-FR-08** §6 지표를 `GroundTruthSource`의 정답과 비교해 계산하고 `run_manifest.json`과 같은 형식으로 남긴다.
- **LOC-FR-09** 방식별(ble, wifi, ble+wifi) 위치·지표를 따로 계산한다(결합 방식은 `architecture.md` D-11).
- **LOC-FR-10** 합성 장면 생성기(정답 경로 → 창 요약)로 실장비 없이 엔진·평가를 끝까지 실행한다.

### 비기능 (LOC-NFR)
- **LOC-NFR-01** 같은 입력·설정·seed 면 같은 결과(결정성).
- **LOC-NFR-02** 창 하나 처리 시간이 창 길이보다 충분히 짧아 실시간 시연에 쓸 수 있다(목표값은 창 길이 결정 후, D-07).
- **LOC-NFR-03** 임계값·좌표·파라미터를 코드에 넣지 않는다.
- **LOC-NFR-04** 원본 주소·페이로드를 입력으로 받지 않으며 결과에 남기지 않는다. 출력은 연구실 소유 대상의 위치만.
- **LOC-NFR-05** 각 플러그인은 손계산 단위 시험을 가진다(`tests/`), 지표 공식은 `tests/test_metrics.py` 방식의 손계산 시험.
- **LOC-NFR-06** 외부 패키지 없이 동작(필요하면 사전 승인, `architecture.md` D-01).
- **LOC-NFR-07** 합성 입력 결과에는 `SYNTHETIC_BANNER`, 결과에 `method_id`·`calibration_id`·설정 해시.

## 8. 필수 조건

- 센서 좌표와 격자 정답 좌표 측정 기록(줄자·마킹, `hardware_plan.md` §2.4).
- 0단계 결과로 안경 신호 판정 규칙 확정(`hardware_plan.md` §4) — 위치 엔진의 입력 전제.
- 기준 비컨(테스트용 Company ID 0xFFFF) 1개 이상.
- 정답 시각 기록(`GroundTruthSource`)과 서버 시각 정렬(`architecture.md` D-06).
- 공간 내 사람 고지·동의, 연구실 소유 기기만 대상(`hardware_plan.md` §1).

## 9. 미결정 사항

| ID | 사항 | 선택지와 장단점 |
|---|---|---|
| LOC-D-01 | 첫 구현 방법 | (a) 근접 + WCL: 보정 없이 바로 시험, 좌표 해상도 낮음·경계 편향. (b) 삼변측량/min-max: 경로손실 보정 필요, 모델 오차에 민감. (c) 지문 kNN: 격자 수집 비용, 환경 변화 시 재수집. (d) 베이즈 격자: 불확실도·구역 확률을 직접 내지만 구현량 큼. **[제안] (a)를 기준선으로 먼저, 나머지는 실측 후 비교** |
| LOC-D-02 | 주 출력 형태 | `architecture.md` D-09와 동일: 좌표 / 구역(사분면) / 둘 다. 지표 선택(오차 m vs 구역 정확도)과 연결 |
| LOC-D-03 | 창 내 RSSI 요약 통계 | (a) 평균(dB): 단순, 이상치 민감. (b) 중앙값: 강건. (c) 최대: 페이딩 깊은 골 회피 가능성 [추정]. (d) 채널별 분리: 채널 정보가 있어야 함(ESP32 제공 여부 미확인). 실측 비교 필요 |
| LOC-D-04 | 보정 범위 | (a) 보정 없음(상대 RSSI만). (b) 센서 오프셋만. (c) 센서별 A, n. (d) 신호원(안경)별 보정. 범위가 넓을수록 정확할 수 있으나 수집 비용·과적합 위험 |
| LOC-D-05 | 불확실도 표현 | (a) 반경(원). (b) 2×2 공분산(타원). (c) 격자 사후확률. (d) 구역별 확률. 방법마다 산출 가능 여부 다름 |
| LOC-D-06 | 높이(z) 처리 | (a) 2D만(센서·안경 높이 차 무시): 단순, 근거리 편향 가능 [추정]. (b) 안경 높이를 상수로 두고 3D 거리 사용. (c) z 추정(앵커 4개가 같은 높이라 불안정 [추정]) |
| LOC-D-07 | 평가 단위 | (a) 창마다(N 큼, 창 간 상관). (b) 시행(격자점×반복)마다 대표 추정: 독립성 좋음, N 작음. `architecture.md` D-05와 연결 |
| LOC-D-08 | 분위수 신뢰구간 | (a) 표시 안 함(N 명시만). (b) 부트스트랩(시행 단위 재표본). (c) 순서통계 기반 구간. N이 작을 때 해석 주의 |
| LOC-D-09 | 정지·이동 시나리오 | (a) 격자 정지만: 평가 단순. (b) 정해진 경로 이동 포함: 추적 평가 가능하나 정답 시각 측정이 어려움. 경로 지표(예: Fréchet) 필요 여부 [출처: Moayeri 2021에 논의] |
| LOC-D-10 | 구역 정의 | (a) 사분면 4개(`hardware_plan.md` §4 가설). (b) 1 m 격자 칸. (c) 사용자 정의 다각형. 세분할수록 정확도 낮아짐 |
| LOC-D-11 | BLE·Wi-Fi 결합 | `architecture.md` D-11과 동일(따로 / 결합 / 하나만). 결합 이득 문헌은 시뮬레이션·프리프린트 위주라 판단 근거 부족 |
| LOC-D-12 | 정답 자료 형식 | (a) 시행 기록(격자점 ID, 시작·끝 시각). (b) 연속 타임라인(시각, x, y). 이동 시나리오 여부(LOC-D-09)에 종속 |

## 10. 출처

- Zafari, F., Gkelias, A., Leung, K. K. (2019). A Survey of Indoor Localization Systems and Technologies. *IEEE Communications Surveys & Tutorials* 21(3), 2568–2599. DOI 10.1109/COMST.2019.2911558. 사전공개본 https://arxiv.org/abs/1709.01015 [확인 2026-10-18]
- Faragher, R., Harle, R. (2015). Location Fingerprinting With Bluetooth Low Energy Beacons. *IEEE JSAC* 33(11), 2418–2428. DOI 10.1109/JSAC.2015.2430281. https://www.cl.cam.ac.uk/~rkh23/site/publication/pub42 [확인 2026-10-18]
- Powar, J., Gao, C., Harle, R. (2017). Assessing the impact of multi-channel BLE beacons on fingerprint-based positioning. IPIN 2017. DOI 10.1109/IPIN.2017.8115871. https://www.repository.cam.ac.uk/handle/1810/297672 [확인 2026-10-18]
- Naghdi, S., O'Keefe, K. (2020). Detecting and Correcting for Human Obstacles in BLE Trilateration Using Artificial Intelligence. *Sensors* 20(5), 1350. DOI 10.3390/s20051350. https://pmc.ncbi.nlm.nih.gov/articles/PMC7085643/ [확인 2026-10-18]
- Wang, J., Urriza, P., Han, Y., Čabrić, D. (2010). Weighted Centroid Localization Algorithm: Theoretical Analysis and Distributed Implementation. arXiv:1011.2313. https://arxiv.org/abs/1011.2313 [확인 2026-10-18]
- Langendoen, K., Reijers, N. (2003). Distributed localization in wireless sensor networks: a quantitative comparison. *Computer Networks* 43(4), 499–518. DOI 10.1016/S1389-1286(03)00356-6. https://www.st.ewi.tudelft.nl/koen/papers/compnw.pdf [확인 2026-10-18]
- Booranawong, A., Sengchuai, K., Jindapetch, N., Saito, H. (2020). An investigation of min-max method problems for RSSI-based indoor localization. *Engineering and Applied Science Research* 47(3), 313–325. https://ph01.tci-thaijo.org/index.php/easr/article/view/234566 [확인 2026-10-18]
- Shen, Y., Hwang, B., Jeong, J. P. (2020). Particle Filtering-Based Indoor Positioning System for Beacon Tag Tracking. *IEEE Access* 8, 226445–226460. DOI 10.1109/ACCESS.2020.3045610 [확인 2026-10-18]
- Moayeri, N. (2021). Response to "Evaluation of Indoor Localisation Systems: Comments on the ISO/IEC 18305 Standard". IPIN 2021 WiP (CEUR-WS). https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=932486 [확인 2026-10-18]
- ISO/IEC 18305:2016 Real time locating systems — Test and evaluation of localization and tracking systems. 목록 https://webstore.iec.ch/publication/26165 [확인 2026-10-18, 서지·범위만; 본문 유료·미확인]
- Ni, L. M., Liu, Y., Lau, Y. C., Patil, A. P. (2004). LANDMARC: Indoor Location Sensing Using Active RFID. *Wireless Networks* 10(6), 701–710. DOI 10.1023/B:WINE.0000044029.06344.dd [확인 2026-10-18, 서지만; 본문 미확인]
