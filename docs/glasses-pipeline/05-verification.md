# 안경 탐지 파이프라인 — 독립 검증 보고 (V1)

- 작성 2026-11-16 · Jira S15P31B104-213 · 브랜치 `feature/S15P31B104-213-ble-detect-compare`(미커밋 작업 트리 기준)
- 검증자: V1(독립 검증 세션). 제품 코드·배포 설정은 고치지 않았고, 결함은 아래에 기록만 했습니다.
- 범위: **기능 파이프라인 검증**(계약대로 움직이는가)입니다. **정확도 검증이 아닙니다.** 합성 입력, 계약만 따르는 시험용
  탐지기(`ScriptedDetector`), 연구실 녹화·연구실 모델(`lab-v0`, `data_status=lab_experiment`)·연구실 맵으로 얻은 결과는
  탐지율·오경보율·자리 정확도의 근거가 아닙니다.

## 1. 시험 자산 (V1 소유)

| 경로 | 내용 |
|---|---|
| `ai/glasses-pipeline/tests/fixtures/fake_mqtt.py` | 최소 MQTT 브로커(3.1.1·5, QoS 0/1, `+`/`#`, 연결 끊기·접속 거부 흉내). 표준 라이브러리만 |
| `tests/fixtures/fake_service.py` | 가짜 api `PUT /internal/v1/sessions/{sid}/events/{seid}`. 백엔드 결과 규칙(CREATED/UPDATED/DUPLICATE/REVISION_CONFLICT_IGNORED/STALE_IGNORED, 400/401/404/409) 흉내, 강제 503 |
| `tests/fixtures/backend_dto.py` | 백엔드 `AnalysisEventCallbackService.parse()` 규칙의 파이썬 사본 + 01 §4.8 계약 검사. 원본 규칙 문자열이 사라지면 시험이 알림 |
| `tests/fixtures/synth.py` | 합성 `up` 묶음·합성 fpmap-1 맵 생성기(`data_status=synthetic`, 가짜 토큰) |
| `tests/fixtures/fakes.py` | 계약 `Detector` 를 따르는 시험용 탐지기(토큰 앞 글자로 판정, 지연 주입) |
| `tests/fixtures/replay_raw.py` | 실측 raw JSONL(`~/aiglass/data/raw`, 읽기 전용) → `up` 묶음(REPLAY). 실행 때 원본에서 읽음, 저장소 안 출력 거부, 원본 없으면 skip |
| `tests/integration/inproc.py`, `procutil.py` | 같은 프로세스 조립(`app.Engine`+`Components`) / `python -m glasspipe` 프로세스 도우미 |
| `tests/integration/test_*.py` | 통합 시험 52개(아래 §2) |

블랙박스 원칙과 예외: 공개 진입점(계약 타입, `GlasspipeConfig`, `app.Engine`/`Components`/`tick()`/`readiness()`/`status()`,
`MqttObservationSource(client_factory=…)`, 프로세스 env + `/healthz` `/readyz` `/status`)만 씁니다. 예외 1건 — 한 틱의 탐지 작업이
끝났는지 알려고 `Engine._jobs`·`Engine._job_started` 를 읽습니다(공개 상태로는 "처리 중"을 알 수 없음).

## 2. 실행 결과

### 2.1 Python (WSL, Python 3.10.21)

| 명령 | 결과 |
|---|---|
| `cd ai/glasses-pipeline && ../ble-detect/.venv/bin/python -m pytest tests` | 수집 244 · **통과 235 · 실패 0 · skip 9** |
| └ skip 내역 | 8 = `test_process_e2e.py`(이 venv 에 paho-mqtt 없음), 1 = `tests/locate/test_locate.py:365`(I3, `GLASSPIPE_AIGLASS_ROOT` 미설정) |
| `GP_IT_PYTHON=<scratch venv: requirements.txt + pytest> … -m pytest tests/integration/test_process_e2e.py` | **통과 8 · 실패 0 · skip 0** (실제 paho-mqtt 2.1.0 ↔ 가짜 브로커) |
| 통합 시험만(`tests/integration`, 52개) | ble-detect venv: 통과 44 · skip 8(위 paho) / paho 있는 venv 로 8개 별도 통과 → 52/52 |

paho 없는 ble-detect venv 에서는 프로세스 경로가 skip 으로 남습니다(통과로 세지 않음). scratch venv 는 저장소 밖 임시 경로이며 저장소·공유 venv 는 바꾸지 않았습니다.

### 2.2 시나리오별 (01 §7.1 대응)

| # | 시나리오 | 시험 | 결과 |
|---|---|---|---|
| F1 | 정상 관측→탐지→트랙→위치→사건 PUT | `test_f1_normal_flow_event_put` | 통과(사건 1건, revision 단조, 합성 자리 P2 CONFIRMED, 본문 §4.8·백엔드 규칙 일치, 토큰 미노출) |
| F3 | 두 고사실·두 게이트웨이 같은 토큰 | `test_f3_same_token_two_rooms_not_mixed` | 통과(세션별 다른 track, 탐지 입력 혼합 0) |
| F4 | 같은 기종 2대 | `test_f4_two_glasses_two_tracks_separate_seats` | 통과(트랙 2, 확정 자리 P1·P4 분리) |
| F5 | 수신기 3대 침묵 | `test_f5_receivers_silent_hold_few_sensors_no_release` | 통과(HOLD few_sensors, 연결 추정으로 안 넘어감) |
| F6 | 잘못된·누락 입력 | `test_bad_inputs_counted_process_survives`(프로세스), `test_f6_malformed_inputs_engine_survives` | 통과(bad_json·bad_version·topic_payload_mismatch·bad_time·bad_token·forbidden_key·unknown_receiver·duplicate_batch 계수, 프로세스 생존, 로그에 토큰 없음) |
| F7 | 중복·역순·seq 건너뜀 | `test_f7_duplicate_and_reordered_batches`, `test_f7_missing_seq_counted` | 통과(duplicate_batch ≥3, 결과 상태·자리 = 순서대로 넣은 경우, missing 계수) |
| F8 | 주소 변경·TTL 만료 | `test_f8_token_change_new_track`, `test_f8_ttl_expiry_then_same_token_new_track`, `test_f8_ttl_expiry_after_quiet_room` | 통과(새 토큰=새 사건, TTL 16 분 뒤 같은 토큰=새 트랙, 조용한 고사실 공백 뒤도 새 트랙) |
| F9 | 연결 추정 | `test_f9_presumed_connected_after_signal_loss` | 통과(PRESUMED_CONNECTED, 마지막 자리 유지, 문구 "추정") |
| F10 | 번들 누락·sha 불일치·파일 변조·파일 누락 | `test_f10_*`(같은 프로세스 4), `test_bundle_problem_not_ready_but_ingest_continues`(프로세스 3) | 통과(readyz 503+이유, 수집 계속, 사건 0, healthz 200) |
| F11 | 맵 없음·파일 없음·센서 불일치·layout 불일치 | `test_f11_map_unavailable_seat_candidates_null`(4) | 통과(UNAVAILABLE, `seatCandidates: null`, readiness 무영향) |
| F12 | 추론 지연(0.3 s/창, 큐 2) | `test_f12_slow_inference_queue_drop_ingest_continues` | 통과(수집 ≥95% 유지, detect_dropped > 0, 큐 상한 지킴) |
| F13 | 재시작 | `test_f13_restart_same_track_revision_monotonic` | 통과(같은 track_id, revision 증가, STALE_IGNORED 0) |
| F14 | REST 503 15회 → 복구 | `test_f14_rest_outage_then_recovery_latest_state` | 통과(복구 후 서버 revision = 최신) |
| F15 | prod 에서 dev 탐지기 | `test_prod_refuses_dev_detector`(프로세스), `test_f15_prod_refuses_dev_detector_config` | 통과(시작 거부, 비정상 종료) |
| — | prod 에서 비실측 맵 | `test_prod_refuses_non_real_map_unavailable` | 통과(UNAVAILABLE) |
| — | 안경 없는 기록 | `test_no_glasses_no_events` | 통과 — **기능 수준**(합성 규칙 탐지기라 오경보율 근거 아님) |
| — | 상태 엔드포인트 | `test_ready_with_valid_bundle`, `test_broker_disconnect_not_ready_then_recovers` | 통과(readyz 200, 브로커 끊김 503 → 재연결 200, /status·로그에 비밀값 없음) |
| — | REPLAY 원래 시각 | `test_replay_old_recording_counted_as_stale_without_lag_override` | 통과(stale_backlog 계수) — D-02 참조 |
| — | 사건 JSON 계약 | `test_event_contract.py`(10) | 통과(4개 위치 상태 × §4.8·백엔드 규칙, null/[]/목록 규칙, revision 범위, 백엔드 사본 최신성) |
| F2 | 특징 비트 일치 | V1 미실행 | I2 `tests/detect`·I3 `tests/locate` 단위 시험 소관. 통합 시험으로는 확인하지 않음 |
| F16 | 3시간 장시간 | **미실행** | 시간 제약. 배포 전 조건 |

### 2.3 실측 녹화 재생 end-to-end (기능 확인, 정확도 아님)

`test_replay_e2e.py` — `EXP-020-wknn-map/live/20261113T030943Z.jsonl` 앞 200 s, SYNC 줄 제외(운영과 같은 포락선 시계),
REPLAY, backlog 판정 끔(`max_lag_s=0`), 실제 수집·`lab-v0` 번들·트랙·위치·REST sink, 가짜 api.

| 항목 | 연구실 맵 그대로 | 연구실 맵을 시험 안에서만 고사실 27·가짜 seatId 로 옮김 |
|---|---|---|
| 관측 수용 / 녹화 관측 | 232,577 / 232,577 (수신기 4: OBS-B01·B02·B04·B05) | 같음 |
| 틱 / catch-up 건너뜀 / 추론 오류 | 201 / 0 / 0 | 201 / 0 / 0 |
| 틱당 처리 시간(이 노트북) | p50 282 ms · p95 486 ms · max 561 ms | 비슷 |
| 생성 트랙 / 사건 PUT 200 / 400 | 1 / 105 / 0 | 1 / 134 / 0 |
| 위치 상태 분포(사건 기준) | UNAVAILABLE 105 | CONFIRMED 78 · HOLD 56 |
| 걸린 시간 | 약 70 s | 약 70 s |

- 파이프라인이 실측 형식 입력으로 끝까지 돌고, 사건 본문이 계약·백엔드 규칙을 지키는지만 확인했습니다. 트랙 1개가 실제 안경인지,
  확정 자리가 맞는지는 대조하지 않았습니다(정답 대조 = 정확도 검증 범위).
- 처리 시간은 개발 노트북 값이며 EC2(t3.xlarge, cpus 1.0) 값이 아닙니다.

### 2.4 백엔드·인프라

| 항목 | 결과 |
|---|---|
| `cd backend && ./gradlew check bootJar` | **BUILD FAILED** — `:integrationTest` 26개 전부 `initializationError`(Testcontainers: Docker 없음, `DockerClientProviderStrategy`). `AnalysisEventCallbackIntegrationTest` 포함. → **skip(Docker 없음)으로 분류, 통과 아님**. 단위 `test`: 71개 · 실패 0 · skip 3(이번 실행에서 up-to-date, 직전 결과) |
| `docker compose -f infra/compose.server.yml --profile glasses config` | **skip** — WSL 에 docker 명령 없음 |
| 이미지 빌드·컨테이너 기동·healthz/readyz/status | **skip** — Docker 없음. 대신 같은 진입점(`python -m glasspipe`)을 호스트 프로세스로 띄워 확인(§2.2) |
| compose 정적 비교(YAML 파싱) | glasses-analyzer 호스트 포트 없음, 8090 은 컨테이너 내부만, 기존 서비스(api 127.0.0.1:API_PORT, mosquitto 8883, 로컬 5433/1884)와 포트 충돌 없음. 자원 상한 cpus 1.0·mem 1g·pids 128. compose 의 `GLASSPIPE_*` 이름이 모두 `config.py` 가 읽는 이름과 일치 |

### 2.5 재검증(수정 라운드 뒤, 2026-11-16)

| 명령 | 결과 |
|---|---|
| `GP_IT_PYTHON=<저장소 밖 paho venv> GP_IT_REPORT=… ../ble-detect/.venv/bin/python -m pytest tests` | 수집 252 · 통과 250 · **실패 1** · skip 1(I3 원본 비교, `GLASSPIPE_AIGLASS_ROOT` 미설정). 실패 1은 새로 넣은 V1 프로세스 재생 시험의 계수 합산 오류(`obs_accepted` 를 /status 두 곳에서 중복 합산 196,966 = 2×98,483) — 시험 도우미 결함, 제품 결함 아님 |
| 위 시험 수정 후 `… -m pytest tests/integration/test_process_e2e.py` | **통과 9 · 실패 0 · skip 0**(프로세스 시험 전부 실제로 실행) |
| F8 5회 반복(`-k f8`, 3개×5) | **15/15 통과**(5회 모두 3 passed) |

실측 녹화 재생(20261113T030943Z, SYNC 제외, 기능 확인만 — 정확도 아님):

| 경로 | 관측 수용 | 틱 / 건너뜀 / 추론 오류 | 틱당 처리(노트북) | 트랙 / PUT 200 / 400 | 위치 상태 |
|---|---|---|---|---|---|
| 같은 프로세스, 200 s, 연구실 맵 그대로 | 232,577 / 232,577 | 201 / 0 / 0 | p50 259 · p95 599 ms | 1 / 105 / 0 | UNAVAILABLE 105 |
| 같은 프로세스, 200 s, 맵을 시험 안에서 고사실 27·가짜 seatId 로 옮김 | 232,577 / 232,577 | 201 / 0 / 0 | p50 264 · p95 625 ms | 1 / 134 / 0 | CONFIRMED 78 · HOLD 56 |
| **프로세스(`python -m glasspipe`, 실제 paho↔가짜 브로커), 75 s, `GLASSPIPE_MAX_LAG_S=0`, 약 1배속** | 98,483 / 98,483, stale_backlog 0 | 78 / 0 / 0 | p50 298 · p95 701 ms | 1 / 6 / 0 | (맵 없음) |

- 프로세스 경로 PUT 이 6건인 것은 같은 상태 10 s 억제(D-05 수정) 때문이며 정상입니다(같은 프로세스 시험은 억제 간격 0 으로 조립).
- p95 가 첫 측정보다 높게 나온 것은 같은 노트북에서 다른 시험과 함께 돈 영향으로 보이며, EC2 값은 여전히 미측정입니다.
- Docker 가 필요한 항목(백엔드 통합 시험, compose config, 이미지 빌드·기동)은 이번에도 skip(Docker 없음)입니다.

### 2.6 세션 문맥 안 B(계약 ar-1, active-rooms 폴링) 재검증 (2026-11-16)

코드 대조(백엔드 `ActiveRoomsService`/`ActiveRoomsController` ↔ `glasspipe/context/service.py` `parse_active_rooms`):
- 응답 envelope `{"data":{"version","generatedAt","rooms":[…]},"meta":{…}}`, room 키 7개(`sessionId` `roomId` `state` `dataKind` `layoutVersion` `sensors` `startedAt`), ID 문자열, `layoutVersion` 정수 또는 null(Jackson 기본 설정이라 null 키 유지), `sensors[].enabled` 불리언 — 파서와 **일치, 불일치 없음**.
- enabled 규칙: 스냅샷 `enabled` 불리언 → `placement.enabled` → 둘 다 없으면 true. 스냅샷에 센서 배열이 없으면 `sensor_node.placement_json.enabled == true`만 true. 파서는 `enabled is True`만 라우팅 — 일치. 백엔드 규칙 사본은 `fixtures/fake_service.py` `active_rooms_doc()`이고, 가짜 api가 `GET /internal/v1/analysis/active-rooms`를 이 함수로 응답합니다.
- 파서는 `state`·`startedAt`·`gateway_ids`를 쓰지 않습니다(observer_id 단독 라우팅). 같은 nodeUid가 두 활성 고사실에 나오면 그 수신기는 라우팅하지 않습니다(`ambiguous_sensors`, 시험 통과).
- 백엔드 `ActiveRoomsIntegrationTest`는 Docker가 없어 **미실행(skip)**.

블랙박스 시험 `tests/integration/test_context_api.py`(11개: 통과 10, xfail 1):

| 시나리오 | 결과 |
|---|---|
| 응답 구조·enabled·null·ID 규칙(백엔드 모양 → 파서) | 통과 |
| 활성 고사실 센서만 처리. enabled=false 센서·목록에 없는 고사실 센서는 `unknown_receiver` | 통과 |
| 세션 종료(목록에서 빠짐) → 트랙 만료(`track_events.expired`), 이후 사건 0건 | 통과. 종료 처리는 추론 스레드가 다음 루프(최대 약 0.5 s)에 함 |
| 같은 고사실 sessionId 101→103 교체 → 새 세션으로 새 트랙 사건, 옛 세션 전송 없음 | 통과 |
| 조회 503·401·형식 오류 → 직전 목록 유지, 라우팅 계속, status `last_error`·`consecutive_failures`, 401은 `auth_error`/`context_auth_error_401`, ready 무영향 | 통과(3) |
| 프로세스 모드(`GLASSPIPE_CONTEXT_FILE` 없이 API URL만) → status context version 일치, 라우팅·unknown_receiver, 토큰 교체 시 auth_error·목록 유지, 토큰 미노출 | 통과 |
| `/status processing.live_tracks`가 세션 종료 뒤 0이 되는가 | xfail(strict, D-06) → I4 수정 뒤 **통과**(`rooms_ended ≥ 1` 단언 추가) |

전체 실행:

| 명령 | 결과 |
|---|---|
| `GP_IT_PYTHON=<paho venv> … -m pytest tests` | 수집 272 · **통과 270 · 실패 0 · skip 1 · xfail 1**. skip은 I3 원본 비교(`GLASSPIPE_AIGLASS_ROOT` 미설정), xfail은 D-06 |
| paho 없는 ble-detect venv | 통과 260 · skip 11 · xfail 1 |

skip이 9→10으로 는 이유: 지난 라운드에 V1이 프로세스 재생 시험(`test_process_e2e.py::test_process_replay_real_recording_with_max_lag_off`)을 추가했기 때문입니다. paho가 없는 인터프리터에서는 프로세스 시험이 8→9개 skip되고, 여기에 I3 원본 비교 1개가 더해져 10입니다. 이번에 추가한 프로세스 문맥 시험까지 넣으면 paho 없이 11입니다. 제품 쪽 원인이 아니며, `GP_IT_PYTHON`을 쓰면 skip은 1입니다.

D-06 수정 뒤 재실행: `GP_IT_PYTHON=<paho venv> … -m pytest tests` → 수집 273 · **통과 272 · 실패 0 · skip 1**(I3 원본 비교, `GLASSPIPE_AIGLASS_ROOT` 미설정) · xfail 0.

## 3. 결함·관찰 목록

심각도: 높음(배포 차단) / 중간(기능 결함, 우회 가능) / 낮음(문서·운영 불편) / 정보.

| ID | 소유 | 심각도 | 내용 |
|---|---|---|---|
| D-01 | I3 (맵) · 팀 결정 | 낮음 · **미해결(알려진 보정 공백)** | 연구실 맵 `lab-grid4-20261113` 의 `room_id`="lab-room2"(숫자 아님), 자리 `layout_seat_id`=null. 백엔드는 roomId 를 숫자 ID 로만 받으므로(400) 실제 api 에 맞춘 문맥과는 늘 고사실 불일치 → UNAVAILABLE, 맞춰도 seatId 가 없어 app 이 UNAVAILABLE 로 낮춤(`seat_unmapped`). dev 배포에서 연구실 맵으로 자리 표시 시연은 불가(맵을 고사실·seatId 에 옮긴 별도 맵 필요). 설계상 dev 확인용이라 차단 아님 |
| D-02 | I4 (config) / I1 · 팀 결정 D-6 | 낮음 · **해결(재검증)** — `GLASSPIPE_MAX_LAG_S` 가 이미 있었고 V1 시험이 넘기지 않았던 것(제품 결함 아님). `=0` 으로 프로세스 경로 재생 확인(§2.5) | 프로세스 env 에 수집부 `max_lag_s`(backlog 상한)를 바꾸는 이름이 없음(`GlasspipeConfig.ingest_config()` 가 넘기지 않음). 원래 `t_host` 를 유지하는 REPLAY 녹화는 모두 `stale_backlog` 로 버려져 배포 경로로 기록 재생 시연이 불가. 같은 프로세스 조립에서는 우회 가능 |
| D-03 | I4 (app) / I1 (계약) | 낮음 · **해결(재검증)** — 계약 gp-1.1 `Detector.alert_params`, 없으면 readyz `tracker:detector_missing_alert_params`(`test_d03_*` 통과) | app 기본 트랙 관리자 생성이 탐지기의 `alert_params`(계약 `Detector` Protocol 에 없음)를 요구. 계약만 따르는 탐지기를 넣으면 `tracker_init_failed` → not ready. `hop_ms`·`keep_ms` 도 Protocol 밖(없으면 기본값). 계약 gp-1.x 에 넣거나 app 이 기본값을 쓰도록 정리 필요 |
| D-04 | I1 (ingest config) | 정보 · **해결** — `IngestConfig.from_env` 삭제 | `IngestConfig.from_env` 는 `SIGNULL_ENV`·`MQTT_*`·`GLASSPIPE_BUFFER_S` 등 compose 와 다른 이름을 읽지만 app 경로에서는 쓰이지 않음(`ingest_config()` 사용). 혼동 방지를 위해 정리 권장 |
| D-05 | I4 (app/sink) | 정보 · **해결(재검증)** — 실제 전송 때만 revision 증가(F1 에 '보낸 revision 연속' 단언 추가, 통과) | 같은 상태여도 `lastObservedAt` 이 바뀌면 틱마다 revision 을 하나씩 씀(재생 200 s 동안 트랙 1개 revision 100 이상). INT 범위상 문제는 없고 sink 가 전송을 10 s 1회로 줄이지만, 서버 저장 revision 이 건너뛰는 것이 정상임을 문서화 권장 |
| D-06 | I4 (app) | 낮음 · **해결(재검증)** — live_tracks 재계산, /status processing 에 rooms_started·rooms_ended·rooms_reconfigured 추가. 시험이 xfail 표시 없이 통과(rooms_ended ≥1 단언 포함). 원래 내용: | 고사실이 목록에서 빠져 트랙이 만료돼도 `/status processing.live_tracks`가 마지막 작업 값(1)으로 남습니다(`_live_tracks`는 `process_job`에서만 갱신). 사건 전송·트랙 정리는 정상이고 상태 표시만 틀립니다. `rooms_ended` 계수도 /status에 나오지 않습니다. 재현: `test_context_api.py::test_status_live_tracks_zero_after_session_end`(strict xfail) |

재현 명령(공통): `cd ai/glasses-pipeline && ../ble-detect/.venv/bin/python -m pytest tests/integration -rs`
- D-01: `GP_IT_REPORT=/tmp/x.json … -m pytest tests/integration/test_replay_e2e.py -s`(원본·번들 필요). 기대: 맵 그대로도 자리 산출 / 실제: UNAVAILABLE 105건, 옮긴 맵에서만 CONFIRMED.
- D-02: `GP_IT_PYTHON=<paho 있는 python> … -m pytest tests/integration/test_process_e2e.py -k stale`. 기대(시연 시): 재생 관측 처리 / 실제: 전부 stale_backlog.
- D-03: `fixtures/fakes.py` 의 `ScriptedDetector.alert_params` 를 지우고 `test_pipeline_inproc.py::test_f1_normal_flow_event_put` 실행 → readiness 에 `tracker:tracker_init_failed:AttributeError`.

검증 중 1건 이상 실패로 보였던 F14(503 뒤 복구)·F8(TTL)은 V1 시험 도우미의 대기 조건 오류였고, 고친 뒤 제품 코드 변경 없이 통과했습니다(결함 아님).

## 4. 배포 전 남은 조건

1. Docker 가 있는 환경에서: `./gradlew check bootJar` 통합 시험(콜백 포함) 통과, `docker compose … --profile glasses config`, 이미지 빌드·기동 후 `/healthz` `/readyz` `/status` 확인, 실제 mosquitto(ACL `glasses-analyzer` 읽기 전용) 구독 확인.
2. EC2 실측: 틱당 처리 시간(이 노트북 p95 약 0.5 s, cpus 1.0 에서 1 s 넘는지), 메모리, F16 장시간(3시간) 메모리·트래커 수 추세.
3. 실제 게이트웨이 → 브로커 → 분석기 경로를 실데이터로 한 번 통과(02 B-2).
4. 정확도 검증(01 §7.2 A1–A4)은 아직 없음: 안경 없는 대조 세션 오경보, 실제 연결 순서, 시험장 맵 보정. `lab-v0`·연구실 맵은 dev 확인용.
5. 팀 결정: D-01(dev 시연용 맵), D-02(REPLAY 시연·backlog 상한 env), api 내부 키, 위 잠정값(TTL 15 분, lateness 3 s, 사건 갱신 10 s).
