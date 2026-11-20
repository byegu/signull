# 안경 탐지·자리 안내 파이프라인 — 기능·데이터 흐름·계약 설계 (P1)

- 작성 2026-11-16 · Jira S15P31B104-213 · 브랜치 `feature/S15P31B104-213-ble-detect-compare`
- 상태: **기획 초안**. 코드·모델·git 변경 없음. 기준 문서 [`../glasses-detection-pipeline.md`](../glasses-detection-pipeline.md). 배포·운영 구성은 P2 [`02-deploy-design.md`](02-deploy-design.md)(병렬 작성)가 정하며 여기서는 경계만 적는다.
- 표기: **[있음]** 저장소/`~/aiglass` 코드로 확인, **[없음]** 구현 없음, **[제안]** 이 문서의 제안(팀 확인 전), **[미정]** 근거가 없어 정하지 않음.
- 수치는 연구실 실험값이다. 안경 1종 1대, 착용자 1–2명, 연구실 방 1곳. 시험장 성능으로 쓰지 않는다.

---

## 1. 현재 구현과 목표의 차이

### 1.1 이미 있는 것

| 단계 | 근거(파일·함수) | 사실 |
|---|---|---|
| 수신기 펌웨어 | `Iot/firmware/node_ble`, `Iot/firmware/README.md` §명령·출력 | C3 `node_ble` 이 BLE 광고를 듣기만 하고 `obs` 줄(`observer_id, t_dev_ms, device_token, rssi_dbm, channel, ble_pdu_type, ble_company_id, ble_service_uuids, ble_tx_power_dbm, ble_name_pattern` …)을 낸다. 주소는 보드 RAM 의 실험 키로 만든 **HMAC 토큰 16 hex**(`device_token`). 원본 주소·이름·광고 바이트는 내보내지 않는다. `hb` 5 s, `SYNC <t_ref>` 명령에 `sync` 줄로 답함 |
| 센서→노트북 | `infra/sensor-forwarder/agent.py`(`SETUP_COMMANDS = STOP, FILTER ALL, DETAIL OFF, START`), `net_decode.py`(`parse`, `decode_bin`, `datagram_lines`) | 센서가 **UDP 이진 묶음(1 s)** 을 노트북 핫스팟 UDP 7777 로 보낸다. Windows 프로그램이 받아 `make live` 와 같은 JSONL 줄(`src: session/dgram/node`)로 바꾼다. **노트북은 `SYNC` 를 보내지 않는다**(grep 결과 없음) → 운영 경로에는 `sync` 줄이 없다 |
| 노트북→서버 | `infra/sensor-forwarder/gateway_publish.py`, [`sensor-mqtt-contract.md`](../sensor-mqtt-contract.md) §2–§7 | 로컬 JSONL 에 먼저 쓰고 1 s 마다 최대 2000줄 묶음을 `signull/{env}/v1/gw/{gatewayId}/up` (MQTT 5, TLS 8883, QoS 1) 로 발행. 키 `(gateway_id, gw_boot_id, seq)`, 줄 키 `(gateway_id, record_file, 줄 번호)` |
| 브로커 | `infra/mosquitto/acl.server` | 게이트웨이는 자기 토픽 쓰기만, `sensor-bridge` 사용자만 읽기. **분석용 읽기 계정 없음** |
| 서버 저장 | `infra/sensor-bridge/bridge.py`(`convert`, `Relay`) → `PUT /internal/v1/sensor-batches` → `backend/.../control/InternalSensorController.java`, Flyway `V6__sensor_ingest.sql` | 원본 줄 저장만 한다. 분석 없음. 중계기는 "분석 서버가 생기면 없앤다"고 적힌 임시 구성 |
| 사건 저장·전달 | `backend/.../event/EventStore.java`, `DevEventPublishController.java`, `EventStreamHub.java`, [`event-stream-sse.md`](../event-stream-sse.md) | `detection_event`(V1: `source_event_id`, `revision`, `signal_key`, `severity`, `analysis_json` JSONB, `UNIQUE(session_id, source_event_id)`)와 SSE 전달은 있다. 입력은 **개발용** `POST /api/v1/dev/events/publish`(사용자 JWT, 서버가 revision +1, `status` 덮어씀)뿐 |
| 탐지 공통 코드 | `ai/ble-detect/bledetect/features.py` `Featurizer`(`transform_at`, `transform_session`, `_compute`), `alert.py` `AlertTracker`, `interface.py` `Detector/Prediction`, `stream.py` `StreamEngine`·`OnlineClock`·`run_live`, `adapter.py` `SessionContext.obs_row` | 같은 JSONL 줄을 받아 1 s 마다 10 s 창 특징을 만들고(오프라인==replay 비트 일치, CONTRACT §6) 모델별 제한 큐로 추론, 3/5 경보 후처리 |
| 학습된 LightGBM | `ai/ble-detect/runs/lgbm/LATEST` → `20261114T145800` (default 분할), `LATEST_lodo_2026-11-13` → `20261114T160109` | `model/model.txt`(LightGBM 텍스트, 607,308 B, 트리 137), `model/detector.json`(features 순서, 범주 어휘, `t_hi=0.99911`, `t_lo=0.77743`, `score_type=uncalibrated_lgbm_prob`), `run_manifest.json`(`data_version=ce69c687…0b96b0`, `model_version 0.1.0`, featurizer 경로). 특징기 `data/windows/default/featurizer.json`(`featurizer-1.0.0`, 31 수치 + 3 범주, 어휘) — **run 폴더 밖**에 있다 |
| 짧은 노출 변형 | `ai/ble-detect/docs/FA_EXPERIMENTS.md` §6·§9, `runs/fa/models/B0/lodo_*.txt` | 권고: 실전 기본 = **B0**(창 10 s, 3/5, RSSI 없음, 이력 특징 끔). B0 은 폴드별 부스터 6개뿐(전체 데이터 최종 모델 아님) |
| HMM 자리 필터 | `~/aiglass/tools/aiglass/live_classify.py`(`hmm_fit`, `hmm_probs`, `decide_hmm`), 기준 함수 `~/aiglass/results/EXP-020-wknn-map/hmm_threshold/hmm_threshold.py:hmm_probs`, 설정 `~/aiglass/experiments/EXP-020-wknn-map/config.json` `live.classify.hmm` | τ 20 s, α 1.0, lookback 120 s, 임계 0.85(**사후 완화 기준**), 보류 = 최근 20 s 관측 센서 < 2. 학습 = 자리 s·센서 k 별 RSSI 평균 μ[s,k], 센서별 σ[k]=max(2, std) |
| fingerprint 맵 | 위 `hmm_fit` 이 **실행 때 학습 녹화(raw JSONL)에서 바로 계산**. 저장 산출물은 `hmm_threshold/report.json` `equivalence_dump.model`(μ 4×4, σ 4, τ, α, L) 하나 | 연구실 배치 `grid4_20261113_room2`, 자리 P1–P4(4개), 센서 OBS-B01·B02·B04·B05. **시험장 맵 없음** |

### 1.2 없는 것

1. 서버에서 상시 도는 분석 프로세스(MQTT 구독 → 탐지 → 위치 → 사건 전송). `bledetect live` 는 stdin/로컬 소켓 실험 도구이고, `StreamEngine` 은 세션 1개용이며 예측 프레임·트래커를 메모리에 계속 쌓는다(`ModelWorker.frames`, `trackers`). 장시간 운영용이 아니다.
2. 모델 배포 묶음: 모델·특징기·임계값·k-of-n 을 해시로 묶은 산출물과 로딩 시 검증.
3. 운영용 최종 모델(전체 귀속 세션으로 재학습한 B0) — 팀 결정 필요.
4. track_id 관리(생성·만료·주소 변경 정책) 코드.
5. HMM 의 저장 가능한 맵 형식, 맵 생성(보정) 도구, 고사실 배치·센서 ID 와 맵을 잇는 검증.
6. 확정/보류/연결 추정 상태 기계.
7. 분석 → 서비스 사건 콜백 `PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}` (명세만 있음, [`event-api-contract.md`](../event-api-contract.md) "분석 콜백": **구현 전**).
8. 분석 서버가 고사실·세션·배치·센서 목록을 얻는 구현. 계약은 [`service-interface.md`](../service-interface.md) §3 START/STOP 명령(분석 쪽 수신부 **구현 전**)에 있다.
9. 분석용 브로커 읽기 계정·ACL, 컨테이너(P2).

---

## 2. 데이터 흐름

```
[교실]                         [현장 노트북: Windows]                      [개발/운영 서버: Compose]
C3 node_ble ×4 ──UDP 1 s 묶음──▶ signull_sensor.pyw                        mosquitto(TLS 8883)
 (HMAC 토큰, t_dev_ms)          agent.py + gateway_publish.py ──MQTT up──▶   │ 1883 내부망
                                 로컬 JSONL 원본                             ├─▶ sensor-bridge ─▶ api /internal/v1/sensor-batches (원본 저장, 기존)
                                                                             └─▶ glasses-analyzer [제안, 신규 구독자]
                                                                                  ① 수집·정규화(I1)  ② 탐지·트랙(I2)
                                                                                  ③ 위치(I3)        ④ 사건 전송(I4)
                                                                                         └─▶ api PUT /internal/v1/sessions/{sid}/events/{track}
                                                                                              → detection_event → SSE → 감독관 화면
```

| 경계 | 현재 코드 근거 | 제안 |
|---|---|---|
| 센서↔노트북 | UDP 7777, 핫스팟 신뢰 전제(인증 없음) | 변경 없음 |
| 노트북↔서버 | MQTT up 묶음 1 s | 변경 없음. 분석은 **서버에서만** 한다(노트북에 모델·맵을 두지 않음) [제안] |
| 서버 내부 | bridge 가 원본 저장 담당 | 분석기는 **별도 읽기 전용 구독자**로 시작한다. bridge 를 대체하지 않는다(저장 경로 회귀 위험 분리). 대체 여부는 팀 결정 [미정] |

분석기 내부(고사실 세션마다 엔진 1개, [제안]):

```
MQTT 수신 스레드 → up 파싱·검증 → 줄 정규화(obs_row 호환) → 시계 정렬 → 중복 제거
   → 고사실 엔진 큐(observer_id → room → session)
고사실 엔진: 관측 버퍼(≥120 s) ─1 s 틱─▶ Featurizer.transform_at ─▶ LGBM 큐(제한) ─▶ k-of-n ─▶ 트랙
                                                                            └─▶ 경보 트랙만 HMM(버퍼에서 그 토큰 관측 꺼냄) ─▶ 상태 기계 ─▶ 사건 송신함(outbox) ─▶ REST
```

수집 스레드는 추론·전송 때문에 막히지 않는다. 추론이 밀리면 탐지 묶음을 버리고(drop_oldest) 센다.

---

## 3. 구성요소 책임·코드 위치·세션별 소유

새 파이썬 패키지 `ai/glasses-pipeline/`(패키지명 `glasspipe`) [제안]. `bledetect` 는 **라이브러리로 가져다 쓰고 고치지 않는다**(특징 계산 단일 경로 유지). 필요한 공통 변경은 ble-detect 공통 담당에게 요청한다.

| 세션 | 책임 | 소유 경로(이 세션만 수정) |
|---|---|---|
| I1 수집·전처리 | MQTT 구독(분석 계정), `up` 검증·파싱, 줄 정규화(`SessionContext.obs_row` 와 같은 컬럼), 시계 정렬, 중복·지연 판정, observer→고사실 라우팅, 관측 버퍼 | `ai/glasses-pipeline/glasspipe/ingest/`, `glasspipe/contract/`(공통 스키마, **단일 소유**), `tests/ingest/`, `tests/contract/` |
| I2 탐지·트랙 | 모델 묶음 내보내기·로딩·검증, 1 s 틱 특징·추론, k-of-n(`bledetect.alert.AlertTracker` 재사용), 트랙 관리 | `glasspipe/detect/`, `glasspipe/track/`, `tools/export_bundle.py`, `tests/detect/`, `tests/track/` |
| I3 위치 | 맵 형식·로더·검증, HMM 필터(`hmm_probs` 등가), 확정/보류/연결 추정 판정, 맵 생성(보정) 도구 | `glasspipe/locate/`, `tools/build_fpmap.py`, `tests/locate/` |
| I4 서비스 통합 | 세션 문맥(START/STOP 명령 수신 또는 대안), 결과→사건 변환·송신함·재시도, 백엔드 내부 사건 콜백 구현 | `glasspipe/context/`, `glasspipe/sink/`, `glasspipe/app.py`(엔진 조립·health), `tests/sink/`, `tests/context/`, `backend/src/main/java/com/signull/service/event/internal/`(신규 하위 패키지)와 그 테스트, `docs/event-api-contract.md`·`docs/service-interface.md` 갱신 |
| I5 인프라 | 이미지·Compose 서비스·브로커 계정/ACL·볼륨(모델·맵)·비밀값 주입. P2 설계 따름 | `infra/glasses-analyzer/`, `infra/compose.server.yml`·`infra/compose.local.yml` 의 해당 서비스 블록, `infra/mosquitto/acl.server` 분석 계정 줄, `ai/glasses-pipeline/pyproject.toml`·`requirements*.txt`(**의존성 lock 단일 소유**) |

- 공유 파일 규칙: `glasspipe/contract/` 는 I1 만 고친다(다른 세션은 MR 로 요청, 스키마 버전 올림). 의존성 lock 은 I5 만 고친다. `glasspipe/config.py`(설정 로딩)는 I4 소유.
- `bledetect` 의존: 서비스 이미지에는 `numpy/pandas/pyarrow/lightgbm/pyyaml` 만 필요하다(`features.py`·`alert.py`·`interface.py`·`schema.py` import 확인). `bledetect.stream`·`runner` 는 학습·평가 도구를 끌어오므로 서비스에서 import 하지 않는다. torch 는 넣지 않는다 [제안, I5 가 이미지에서 확인].
- 백엔드 Flyway: 기존 `detection_event` 컬럼으로 충분하다고 본다(위치·근거는 `analysis_json`). 새 migration 이 필요해지면 I4 가 다음 번호로 추가하고 적용된 migration 은 고치지 않는다.

---

## 4. 공통 계약 v1 초안 (`glasspipe.contract`, `schema_version = "gp-1"`) [제안]

### 4.1 식별자·시각

| 항목 | 정의 |
|---|---|
| `receiver_id` | 펌웨어 `msg.observer_id` = `sensor_node.node_uid`(M-02 확정). 짧은/이진 형식은 게이트웨이가 펼친다 |
| `receiver_boot` | `(receiver_id, boot_id)`. `boot_id` 는 `dgram`/`node` 줄의 u32. 바뀌면 시계 오프셋을 새로 추정 |
| `t_dev_ms` | 수신기 부팅 후 ms(측정 시각, 절대 시각 아님). `-1` 등 음수·누락이면 그 줄은 **관측 시각 없음** → 버림·계수(`bad_time`) |
| `t_host_ms` | 노트북이 데이터그램을 받은 UTC epoch ms(`items[].t_host_ms`) |
| `t_publish_ms` / `t_server_ms` | 묶음 발행 시각 / 분석기 수신 시각. **위치·탐지 계산에 쓰지 않는다**(지연 측정용) |
| `t_obs_ms` (관측 시각) | `t_dev_ms − offset(receiver_boot)` 을 노트북 UTC 로 옮긴 값. offset 은 `bledetect.stream.OnlineClock` 규칙: `sync` 표본 ≥3 이면 min(t_dev − t_ref), 아니면 지금까지의 max(t_dev − t_host)(상한 포락선). 운영 노트북은 SYNC 를 안 보내므로 **포락선이 기본**. `clock_source ∈ {sync, envelope}` 을 결과에 남긴다 |
| 엔진 시간축 | 고사실 엔진마다 `t0` = 첫 관측의 `t_obs_ms`. 특징기에는 `t_aligned_ms = t_obs_ms − t0` 를 넣는다(학습 세션 상대 시각과 같은 의미) |

### 4.2 관측(Observation) — 특징기 입력과 같은 열

`bledetect.stream.BUF_COLUMNS` 에 맞춘다: `receiver_id, boot_id, t_rx_dev_ms, t_host_ms, t_aligned_ms, src_key(=device_token), rssi_dbm, pdu_type, company_id, service_uuids, tx_power_dbm, …(DETAIL 열은 null), is_exact_dup=False`.
- 결측은 `null`(채우지 않음). 문자열 빈 값은 `SessionContext.obs_row` 의 `_s()` 규칙대로 null.
- RSSI 는 dBm 정수. **탐지 모델 입력 아님**(`use_rssi=false`), 위치(HMM)만 쓴다.
- `name_pattern_id` 는 들어와도 탐지 입력에 쓰지 않는다(정답 근거 필드, 특징 금지).
- 정확한 반복 보고(같은 수신기·토큰·`t_dev_ms`·내용·RSSI)는 하나만 남긴다(`run_live` 의 `dup_last` 규칙).
- 금지 키·MAC 형태 값이 든 줄은 이미 게이트웨이·서버가 막지만, 분석기도 `Iot/tools/aiglass/schema.py` 규칙을 다시 적용해 버리고 센다.

### 4.3 송신원 묶음과 track_id

- **묶음 키 = `(room_session_id, src_key)`**. 다른 고사실·세션 관측은 같은 토큰이어도 섞지 않는다. 같은 광고를 여러 수신기가 받은 것은 한 송신원의 여러 보고다(CONTRACT §5).
- 토큰이 같다고 같은 물리 기기라는 보장은 없다(키·주소 회전). 토큰이 다르면 다른 송신원으로 본다.
- `track_id` = 경보가 처음 켜진 `(room_session_id, src_key)` 에 붙는 불투명 ID(`trk-<UUIDv4>`). 수명·만료는 §5.
- 서비스로는 `src_key` 를 보내지 않는다. `signalKey = "ble:" + track_id`, `sourceEventId = track_id` [제안] — 토큰을 화면·DB 사건에 노출하지 않음.

### 4.4 관측 창·갱신 주기

| 항목 | 값 | 출처 |
|---|---|---|
| bin / 창 / hop | 1 s / 10 s / 1 s | 모델 묶음의 `featurizer.json.window_cfg` 에서 읽는다(코드 상수 금지) |
| 늦음 허용 `lateness` | 학습 설정 1.5 s(C3 UDP 묶음). 운영은 게이트웨이 1 s 묶음·네트워크가 더해지므로 **3 s 시작값** [제안, 실측 전] | 틱 E 는 `max(t_host) − t0 − lateness ≥ E` 일 때 처리(`run_live` 규칙) |
| 관측 버퍼 | **≥ 120 s** (탐지 창 10 s + tsl cap 10 s, HMM lookback 120 s 중 큰 값) | 기준 문서의 "1분 보관"과 HMM 구현(L=120 s)이 다르다 → §8 미정 1 |
| 위치 틱 | 1 s, horizon 20 s, min_sensors 2 | `live.classify.hmm`·`decide_hmm` |

### 4.5 모델 입력 특징·순서와 학습/운영 일치

- 입력 = `Featurizer(featurizer.json).transform_at(buffer_df, E)["tabular"]` 를 `detector.json.features` 순서로 고른 표. 범주형 3개는 `detector.json.categories` 의 어휘로 `pandas.Categorical`(어휘 밖 `__UNK__`, 결측 `__NA__`). 이 변환은 `bledetect.models.lgbm.detector.Detector._X` 를 그대로 쓴다.
- 일치 보장: (1) 운영도 `bledetect.features._compute` 단일 경로를 쓴다(복제 금지). (2) 묶음 manifest 에 `feature_schema_sha256 = sha256(json(features, categorical_features, vocab, window_cfg, include_detail_features, use_rssi))` 을 넣고 로딩 때 다시 계산해 비교한다. (3) 수용 시험: 녹화 1개를 분석기 수집부로 재생해 만든 창 특징이 `transform_session` 오프라인 창과 **비트 단위로 같다**(시계는 `--order aligned` 조건).
- 남는 차이(문서화): 운영은 포락선 시계 누적 추정이라 초반 정렬이 오프라인과 다를 수 있다. 수신기 4대(C3)와 학습 데이터(C3/C5 혼합, 실험별 배치)의 분포 차이는 정확도 검증 대상이다.

### 4.6 탐지 결과(DetectionResult)

| 필드 | 의미 |
|---|---|
| `room_session_id, src_key, window_end_ms(t_obs 기준 UTC), n_obs, n_receivers` | 창 식별 |
| `pred_class` | `GLASSES-X01ULTRA` / `OTHER` / `ABSTAIN`(t_lo ≤ score < t_hi) |
| `raw_score`, `score_type="uncalibrated_lgbm_prob"` | **보정 전 점수**. 확률·신뢰도라 부르지 않는다 |
| `alert_state` | `NONE` / `ACTIVE` / `RELEASED`(k-of-n, `AlertTracker` 규칙: 3/5 시작, 연속 비후보 5 또는 공백 > 30 s 해제) |
| `model_id, model_version, bundle_id` | 아래 §6 |

- 창이 없는 시간(관측 없음)은 **음성이 아니다**. 투표에 넣지 않는다(기존 규칙).
- 탐지 = "등록 안경 모델(X01 ULTRA 1종)과 광고 모양이 닮은 송신원". 다른 안경 모델 탐지, 촬영·AI 사용 여부는 주장하지 않는다.

### 4.7 위치 결과(LocationResult)

| 필드 | 의미 |
|---|---|
| `track_id, t_decision_ms` | 판정 시각(엔진 t_obs 기준 UTC) |
| `last_obs_ms` | 그 트랙의 마지막 관측 시각 |
| `seat_posterior` | `[{fp_seat_id, layout_seat_id, seat_label, p}]` — HMM 자리 사후확률. **모델 내부 확률이며 보정되지 않았다.** 탐지 `raw_score` 와 곱하거나 같은 척도로 비교하지 않는다 |
| `state` | `CONFIRMED`(max p ≥ 임계, 최근 20 s 관측 센서 ≥ 2) / `HOLD`(조건 미달, 사유 `few_sensors`·`below_threshold`·`clock_unaligned`) / `PRESUMED_CONNECTED`(아래) / `UNAVAILABLE`(맵 없음·불일치) |
| `seat` | `CONFIRMED` 일 때 argmax, `PRESUMED_CONNECTED` 일 때 마지막 `CONFIRMED` 자리, 그 밖 null |
| `n_sensors_recent, n_events_window, clock_source, fpmap_id` | 품질 근거 |

- `PRESUMED_CONNECTED`: 트랙이 한 번 이상 `CONFIRMED` 였고, 그 토큰 관측이 `gap_release_s`(30 s) 넘게 끊긴 경우. 뜻은 "신호가 끊겨 폰 연결로 **추정**". 전원 끔·퇴실·전파 차단과 구분할 수 없다는 점을 문구에 함께 적는다. 신호 미관측 ≠ 기기 부재.
- 한 번도 확정되지 않고 끊긴 트랙은 `HOLD`(사유 `signal_lost_unconfirmed`)로 남긴다.

### 4.8 서비스로 보내는 사건 [제안, 기존 명세에 맞춤]

`PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}` (명세 존재, **구현 전** — I4 가 백엔드에 구현). 인증 `Authorization: Bearer <CONTROL_SERVICE_TOKEN>`(기존 내부 키, `ANALYSIS_SERVICE` 역할). 본문은 개발 publish API 의 `event` 필드와 맞춘다.

```json
{
  "schemaVersion": 1,
  "revision": 7,
  "roomId": "27",
  "severity": "SUSPICIOUS",
  "signalKey": "ble:trk-3b1e…",
  "firstObservedAt": "2026-11-20T01:12:00.000Z",
  "lastObservedAt": "2026-11-20T01:12:31.000Z",
  "seatCandidates": [{"seatId": "aaf4…", "seatLabel": "12", "score": 0.91}],
  "message": null,
  "analysis": {
    "pipeline": "gp-1",
    "detection": {"modelId": "lgbm", "bundleId": "lgbm-B0-…", "scoreType": "uncalibrated_lgbm_prob", "maxRawScore": 0.9995, "alertStartedAt": "…"},
    "location": {"state": "CONFIRMED", "posteriorType": "hmm_seat_posterior_uncalibrated", "threshold": 0.85, "nSensorsRecent": 3, "clockSource": "envelope", "fpmapId": "…"},
    "dataKind": "LIVE",
    "claims": "등록 안경 모델과 비슷한 BLE 광고 송신원. 촬영·AI 사용·부정행위 판단 아님"
  }
}
```

- `seatCandidates`: `null` = 위치 미산출(`UNAVAILABLE`), `[]` = 후보 없음(`HOLD`). `CONFIRMED`·`PRESUMED_CONNECTED` 는 1개 이상. 기존 FE 규칙상 `score` 는 "상대 점수, 확률 아님"으로 표시되므로 사후확률을 넣되 `analysis.location.posteriorType` 으로 성격을 밝힌다.
- `status` 는 보내지 않는다(감독관이 정한 상태 보존).
- 전송 시점: 경보 시작, 위치 상태 변화, 확정 자리 변화, 연결 추정 전환, 그리고 같은 상태라도 `lastObservedAt` 갱신은 **최대 10 s 에 1번** [제안]. 매 틱 전송 금지.
- severity 대응은 [미정]. 시작값 제안: 경보 ACTIVE = `SUSPICIOUS`, `HIGH` 는 쓰지 않음.

### 4.9 중복·순서·지연

| 상황 | 처리 |
|---|---|
| MQTT 재전송·같은 묶음 | `(gateway_id, gw_boot_id, seq)` 로 무시. 줄 키 `(gateway_id, record_file, line)` 로 겹침 무시 |
| 묶음 빠짐(`seq` 건너뜀) | 계수·health 표시. 채워 넣지 않음 |
| 늦은 관측(이미 처리한 틱 E 이하) | 탐지 창은 다시 만들지 않고 `late_obs` 로 센다(기존 규칙). **버퍼에는 넣는다** → HMM 은 매 틱 lookback 을 처음부터 다시 계산하므로 다음 판정에 반영(W2/W5 규칙) |
| 오래된 묶음(분석기 재연결 후 backlog) | `t_server − t_host > 120 s` 인 관측은 탐지·경보에 쓰지 않고 센다 [제안]. 원본 저장은 bridge 가 계속함 |
| 사건 재전송 | 같은 `(sessionId, sourceEventId, revision)` + 같은 본문 = 같은 결과(멱등). 서버는 **더 높은 revision 만** 분석 필드를 갱신, 낮은 것은 무시(기존 명세 제안) |
| revision 단조성 | 분석기 상태 저장소(SQLite, 볼륨)에 트랙별 마지막 revision 저장. 상태를 잃으면 `revision = 세션 시작 이후 경과 초` 로 다시 시작해 감소를 막는다 [제안]. DB `revision INTEGER` 범위 안 |

### 4.10 버전

| 이름 | 값 | 확인 시점 |
|---|---|---|
| 파이프라인 계약 | `gp-1` | 사건 `analysis.pipeline` |
| MQTT 페이로드 | `v=1` | 1 이 아니면 묶음 거부·계수 |
| 특징기 | `featurizer-1.0.0` + `feature_schema_sha256` | 묶음 로딩 |
| 어댑터(학습 데이터) | `adapter-1.0.0`, `data_version` | 묶음 manifest 기록용(운영에서 대조 대상 없음) |
| 모델 | `model_id/model_version/bundle_id` | 로딩·사건 |
| 맵 | `fpmap_id`, `layout_version`, `sensor_uids` | 세션 시작 시 고사실 구성과 대조 |

### 4.11 오류·재시도·타임아웃 (기존 bridge 관례를 따름)

| 대상 | 규칙 |
|---|---|
| 사건 REST | 타임아웃 10 s. 200 → 완료. 400 → 로그(이유 코드만)·버림. 409 → 로그·버림(더 높은 revision 으로 다음 갱신). 401 → 재시도 없이 버림(`sink_auth_failed` 로그·`dropped_auth` 계수), 다음 전송이 성공할 때까지 `/readyz` 미준비(`sink_auth_failed_401`). 404 → 백오프로 최대 5회 시도 뒤 버림. 5xx·408·429·연결 실패 → 1 s→60 s 지수 백오프. 트랙별 최신 1건만 송신함에 유지(이전 미전송분은 최신으로 대체) |
| MQTT | 분석 전용 계정, 읽기만. keepalive 30 s. clean start 켬(backlog 재생 없음) [제안 — 운영 시 오래된 경보 방지] |
| 묶음/줄 형식 오류 | 줄 단위로 버리고 이유별 계수(`bad_json`, `bad_time`, `bad_token`, `unknown_receiver`, `forbidden_key`). 관측 내용·토큰은 로그에 남기지 않음 |
| 미준비 | §6 |

---

## 5. 트랙 규칙

| 규칙 | 내용 |
|---|---|
| 생성 | `(room_session_id, src_key)` 의 k-of-n 경보가 처음 ACTIVE 가 될 때. 경보 전 송신원은 트랙 없이 버퍼에만 있다 |
| 갱신 | 같은 키의 경보가 다시 켜지면 같은 트랙(병합 간격 제한 없음, 만료 전까지). 위치 계산은 트랙 생성 시점 이전 버퍼 관측(최대 120 s)까지 쓴다(기준 문서 §2) |
| 경보 해제 | `AlertTracker` 해제(연속 비후보 5 또는 공백 30 s). 트랙은 남고 위치 상태는 `PRESUMED_CONNECTED` 또는 `HOLD` |
| 만료 | 트랙 마지막 관측 후 `track_ttl`(시작값 15 분 [제안, 근거 없음]) 또는 세션 STOP/종료. 만료 뒤 같은 토큰이 다시 오면 **새 트랙** |
| 대상 안경 에피소드(S15P31B104-242) | 이름 패턴 대상(`name_pattern_id` ?P1, 수신기 NAMEPAT x01) 송신원만: 관측이 `GLASSPIPE_TARGET_EPISODE_GAP_S`(기본 30 s, 경보 gap_release 와 별개) 이상 끊겼다가 다시 오면 경보 상태와 관계없이 옛 트랙을 만료하고 **새 트랙**(새 사건·자리 재판정, first_obs = 재등장). 주소가 그대로여도 적용(실측 안경은 고정 PUBLIC 주소). 대상 트랙은 첫 확정 자리를 트랙 동안 고정(`GLASSPIPE_TARGET_LOCK_SEAT`). 감독관 종결(CLOSED)로 새 트랙을 강제하는 것은 API→분석기 상태가 필요해 후속 |
| 주소(토큰) 변경 | v1 은 **잇지 않는다**(기준 문서 §4 "애매하면 합치지 않음"). 새 토큰 = 새 트랙 = 새 사건. 연결 후보 표시(같은 자리·시간 인접)는 v2 에서 `analysis.linkCandidates` 로만 제안, 자동 병합 금지 |
| 재시작 | SQLite 에 `(room_session_id, src_key) → track_id, revision, last_confirmed_seat, state` 저장. 재시작 뒤 같은 키면 같은 track_id 를 다시 쓴다(사건 중복 방지) |
| 허용 기기 | `allowedSignals`(세션 등록 기기)와의 대조는 signalKey 생성 규칙이 정해질 때까지 하지 않는다 [미정] |

---

## 6. 모델·맵 로딩과 추론 인터페이스

### 6.1 탐지 모델 묶음 `bundles/detect/<bundle_id>/` [제안]

| 파일 | 출처 |
|---|---|
| `model.txt`, `detector.json` | `runs/lgbm/<stamp>/model/` 그대로 |
| `featurizer.json` | 그 run 의 `run_manifest.json.featurizer` 경로의 파일(현재 run 폴더 밖 → 묶음에 복사) |
| `alert.json` | 학습 때 쓴 `alert`(k 3, n 5, release 5, gap 30 s, merge 10 s) |
| `bundle_manifest.json` | `bundle_id, created_at, source_run, model_id, model_version, featurizer_version, adapter_version, data_version, split, feature_schema_sha256, files{name: sha256}, thresholds{t_hi, t_lo, criterion}, data_status, notes` |

- 생성: `tools/export_bundle.py --run runs/lgbm/<stamp>`(I2). `data_status != real` 이면 거부.
- 로딩 검증: 파일 해시 → `featurizer.version` 지원 목록 → `feature_schema_sha256` 재계산 → `detector.json.features` ⊆ 특징기 출력, 금지 목록(`schema.FEATURE_DENYLIST`) 위반 없음 → 합성 창 1개 예측 성공. 하나라도 실패하면 `detector_ready=false`.
- 인터페이스: `DetectorRuntime.load(path) -> DetectorRuntime`, `.predict(batch: WindowBatch) -> list[Prediction]`(기존 `Detector.predict` 위임), `.describe()`.
- 미준비 시: 수집·버퍼·원본 저장(bridge)은 계속, 탐지·위치·사건 전송은 멈추고 health 에 `detector_ready=false` 와 이유. **대체 규칙으로 몰래 넘어가지 않는다.**
- 묶음은 git 에 넣지 않는다(`runs/` gitignore 정책 유지, 특징기 `fit_info` 에 세션 ID 포함). 배포 경로·볼륨은 P2.
- 어떤 run 을 운영 묶음으로 쓸지 [미정]: 후보 (a) `runs/lgbm/20261114T145800`(default, 바로 사용 가능, VAL 기준 FA 예산 1/h), (b) B0 설정으로 전체 귀속 세션 재학습(아직 없음). 실전 OOF 오경보는 @5/h 예산에서도 약 36/h(`FA_EXPERIMENTS.md` §6) — 운영 전 팀이 받아들일지 결정.

### 6.2 위치 맵 `bundles/fpmap/<fpmap_id>.json` [제안]

```json
{"fpmap_id": "…", "schema": "fpmap-1", "room_id": "27", "layout_version": 3,
 "seats": [{"fp_seat_id": "P1", "layout_seat_id": "aaf4…", "label": "1"}],
 "sensors": ["OBS-B01", "OBS-B02", "OBS-B03", "OBS-B04"],
 "mu": [[-58.6, …]], "sigma": [5.4, …],
 "hmm": {"tau_s": 20, "alpha": 1.0, "lookback_s": 120, "threshold": 0.85, "horizon_s": 20, "min_sensors": 2},
 "basis": {"recordings": ["<파일 이름만>"], "fit": "hmm_fit 등가", "data_status": "real", "threshold_basis": "…"},
 "sha256": "…"}
```

- 로딩 검증: 세션 구성(START 명령의 `layoutVersion`·`sensors[].nodeUid`)과 `room_id`·`layout_version`·`sensors` 집합이 같고, 모든 `layout_seat_id` 가 배치에 있어야 한다. 다르면 그 고사실은 `UNAVAILABLE`(탐지 사건은 `seatCandidates: null` 로 계속 보냄).
- 현재 맵 상태: **연구실 맵만 있다**(`grid4_20261113_room2`, 4자리 P1–P4, 센서 B01·B02·B04·B05, 착용자 1명, 하루). 운영 노트북 기본 센서 B01–B04 와도 구성이 다르다. 시험장에 쓰지 않는다. 개발 확인용으로 `report.json` 의 μ·σ 를 `fpmap-1` 로 옮긴 `lab-grid4-20261113` 을 만들 수 있으나 `data_status=lab`, 운영 거부.
- 운영 보정 절차(필요, [미정] 담당·시간): (1) 고사실 배치·센서 위치 확정(`layout_version` 고정) → (2) 자리마다 안경 착용 광고를 일정 시간 녹화(권장: 자리당 여러 회차·착용자 2명 이상, 녹화 시작 직후 지연 구간 제외 — W0) → (3) `tools/build_fpmap.py` 가 정렬 시각으로 μ·σ 계산(`hmm_fit` 등가), τ·α·임계는 학습 녹화 안 교차검증으로만 → (4) 확인 녹화 1개로 정밀·인식 보고 → (5) 맵 승인 후 배포. 자리 수가 4를 넘으면 `hmm_probs` 의 고정 4(`np.full(4, 0.25)`, `(1−λ)/4`)를 자리 수 S 로 일반화해야 한다(I3, 등가 시험 필수).
- 인터페이스: `SeatLocator.load(fpmap, session_ctx)`, `.decide(track_obs: list[(t_obs_ms, receiver_id, rssi)], t_ms) -> LocationResult`. `hmm_probs` 와 같은 입력에서 확률 차이 ≤ 1e-9 시험.

### 6.3 개발용 대체 구현

- 위치: `glasspipe/dev/strongest_seat.py`(가장 센 수신기 → 가장 가까운 자리), 탐지: `bledetect.models._dummy`.
- 둘 다 `GLASSPIPE_DEV_FAKES=1` 이고 `env ∈ {local, dev}` 일 때만 켜진다. `prod` 에서 켜지면 시작 거부. 사건 `analysis.detection.modelId = "dev-fake"`, `message` 에 "개발용 대체 구현" 표시. 기본 꺼짐.

---

## 7. 수용 기준과 검증 시나리오

기능 검증(코드가 계약대로 움직이는가)과 정확도 검증(실제로 맞히는가)을 나눈다. 정확도 기준은 [미정](실측 성공 기준 미결정, CONTRACT §0).

### 7.1 기능 검증 (합성·재생 입력, CI 가능)

| # | 시나리오 | 통과 조건 |
|---|---|---|
| F1 | 정상 흐름: 합성 `up` 묶음(안경형 토큰 1 + 주변 토큰 N) → 분석기 → 가짜 서비스 | 경보 시작 후 사건 1건 생성, revision 증가, 상태 전이 순서 기록 |
| F2 | 특징 일치: 실측 녹화 재생(`--order aligned` 조건) | 분석기 창 특징 == `transform_session` 창(비트 일치), 예측 == 오프라인 예측 |
| F3 | 송신원 혼합 방지: 두 고사실·두 게이트웨이에 같은 토큰 | 서로 다른 엔진·트랙, 버퍼 섞임 0 |
| F4 | 같은 기종 여러 대: 안경형 토큰 2개 동시 | 트랙 2개, 위치 계산에 상대 토큰 관측 0건 |
| F5 | 일부 수신기 미관측(1–2대 침묵) | 탐지 계속, 최근 20 s 센서 < 2 면 `HOLD(few_sensors)`, 경보 해제 유발 안 함 |
| F6 | 잘못된·누락 입력: 비JSON, `v≠1`, 토픽/페이로드 ID 불일치, `t_dev_ms<0`, 토큰 형식 오류, 금지 키, 모르는 수신기 | 줄/묶음 버림, 이유별 계수, 프로세스 계속, 로그에 토큰 없음 |
| F7 | 지연·중복·역순: 같은 묶음 2회, seq 건너뜀, 3 s 늦은 관측, 역순 묶음 | 중복 무시, `missing` 계수, 늦은 관측은 탐지 `late_obs`·HMM 다음 틱 반영, 결과가 순서대로 넣은 경우와 같음(HMM) |
| F8 | 주소 변경·만료: 토큰 A 끊김 → 토큰 B 같은 위치 | 트랙·사건 2개(병합 없음). TTL 뒤 A 재등장 → 새 트랙 |
| F9 | 연결 추정: 확정 뒤 관측 끊김 30 s | `PRESUMED_CONNECTED`, 마지막 자리 유지, 문구에 "추정" |
| F10 | 모델 누락·해시 불일치·특징 스키마 불일치·금지 특징 | `detector_ready=false`, 사건 0, 수집 계속, health 에 이유 |
| F11 | 맵 없음·센서 집합 불일치·layout_version 불일치 | 그 고사실만 `UNAVAILABLE`, `seatCandidates: null` 사건 |
| F12 | 추론 지연(가짜 모델 sleep) | 수집 스레드 처리율 유지, 탐지 큐 drop 계수 증가, 메모리 상한 내 |
| F13 | 재시작(분석기 kill → 재기동) | 같은 키는 같은 track_id, revision 감소 없음, 서버에 중복 사건 없음 |
| F14 | 사건 REST 장애: 503 반복 → 복구 | 트랙별 최신 1건만 재전송, 복구 후 최신 상태 일치 |
| F15 | 개발 대체 구현이 `prod` 에서 켜짐 | 시작 거부 |
| F16 | 장시간: 3시간 합성 스트림 | 메모리·트래커 수가 활성 송신원 수에 비례하고 증가 추세 없음 |

### 7.2 정확도 검증 (실측, 다음 수집 필요)

| # | 시나리오 | 보고 |
|---|---|---|
| A1 | 안경 없는 기록(시험장 같은 주변 기기 환경) | 시간당 사건 수(오경보), 원인 송신원 유형 집계. **안경 부재 대조 세션은 아직 없다**(RESULTS/FA §5) |
| A2 | 전원 → 짧은 광고 → 폰 연결 실제 순서 | 첫 경보까지 시간, 탐지율, 연결 추정 전환 시각 |
| A3 | 시험장 맵 보정 후 자리 확정 정밀·인식 비율·첫 확정 시간 | 4대/6대 비교(기준 문서 §1 규칙) |
| A4 | 운영 경로 지연(노트북→서버) 분포 | lateness 3 s 시작값 재확인, 늦은 관측 비율 |

---

## 8. 미정 사항·근거 없는 가정

### 8.1 팀 결정 필요

1. 관측 보관 길이: 기준 문서 "1분" vs HMM 구현 lookback 120 s. 120 s 로 맞출지, HMM L 을 60 s 로 줄여 다시 검증할지.
2. 운영 탐지 모델: 기존 default run 그대로 vs B0 전체 재학습. 실전 오경보(약 36/h, 연구실 OOF) 수용 여부와 임계 다시 고르기.
3. HMM 임계 0.85 는 사후 완화 기준 — 다음 녹화 확인 전 운영 사용 여부. 기본 모델(aiglass 화면은 아직 `gnb@3`)과의 관계.
4. 세션 문맥 획득: START/STOP 명령 수신부(service-interface §3, 세대 fencing 필요) 구현 vs 다른 내부 조회 API 신설. 개발 단계 정적 설정 허용 범위.
5. 사건 콜백 구현 주체·시점, severity 대응, 사건 갱신 빈도, `signalKey` 생성 규칙(현재 `ble:<track_id>` 제안), 허용 기기 대조.
6. bridge 유지(분석기 병행) vs 분석기가 저장 중계까지 흡수(M-01 문구는 "분석 서버가 같은 REST 호출").
7. 시계: 노트북에 SYNC 송신 추가 여부(infra/sensor-forwarder 변경, 담당 별도). 미추가 시 포락선 정렬만 쓴다.
8. 수신기 HMAC 키 관리: 같은 고사실 수신기들이 같은 키를 가져야 토큰이 맞는다. 현재 키는 보드 저장값이며 노트북은 KEY 를 보내지 않는다 — 운영 키 배포·교체 주체.
9. 트랙 TTL, 오래된 묶음 버림 기준(120 s), MQTT clean start 여부.
10. 시험장 맵 보정 절차의 담당·소요 시간·최소 녹화량, 자리 수 > 4 일반화.
11. 최소 센서 수, 실측 성공 기준(기존 미결정 유지).

### 8.2 근거 없는 가정(이 문서가 둔 것, 검증 전)

- 운영 lateness 3 s, 사건 갱신 10 s 간격, 트랙 TTL 15 분, backlog 버림 120 s — 모두 시작값.
- 서비스 이미지에 torch 없이 `bledetect` 일부만 import 가능 — import 확인만 했고 실행 확인은 안 함.
- 기존 `detection_event` 컬럼만으로 충분 — 콜백 구현 시 확인.
- 학습 데이터(C3/C5 혼합 실험실)로 만든 모델이 운영 C3 4대·`FILTER ALL · DETAIL OFF` 설정에서 같은 특징 분포를 낸다 — 미검증.
- 실제 안경의 연결 전 광고 길이(FA §9.8, burst_seat 한계) — 미측정. 짧으면 자리 확정 전에 연결 추정으로 넘어간다.
- 연결 중에도 다른 주소로 광고하는지 — 미확인.

### 8.3 하지 않는 것

- 다른 안경 모델·부정행위·촬영 여부를 판정하지 않는다. 정확한 좌석을 검증 없이 확정 표시하지 않는다.
- 토큰 원문·실측 녹화·비밀값을 문서·사건·로그에 넣지 않는다.
- 연구실 맵·연구실 임계값을 시험장 성능으로 쓰지 않는다.
