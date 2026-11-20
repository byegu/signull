# 서버 1세션 보정 파이프라인 — 보정 세션 → 학습 → 검증 → 활성(버전·롤백)

- 작성일: 2026-11-20, 관련 이슈: S15P31B104-240 (선행: S15P31B104-237 자리 1세션, S15P31B104-236 탐지 1세션)
- 상태: **분석기 코어 구현(설정으로 기본 꺼짐)**. FE 보정 모드·BE 보정 세션 API·이미지 변경·dev 배포는 하지 않았다(9절).
  아래 '결정'은 이 작업의 제안이며 팀 확정이 아니다. 팀이 정할 항목은 **미정**으로 표시했다.
- 근거: [07-one-session-calibration.md](07-one-session-calibration.md) 6–7절(수작업 절차),
  [`ai/ble-detect/docs/ONE_SESSION.md`](../../ai/ble-detect/docs/ONE_SESSION.md)(탐지 1세션 보정).

## 1. 목표와 지금의 수작업

목표(2026-11-19 사용자): 방·배치가 바뀌면 그 방에서 보정 세션 1회만 하고 바로 쓴다. 기기 찾기 ≥ 0.9 / 5 s, 자리 확정 ≥ 0.8 / 15 s.
학습 세션과 평가 세션은 **다른 세션**이어야 한다.

지금은 사람이 한다: 연구실 수집 화면으로 라벨 시행 녹화(`make fp-collect`) → `fp-prep` → `tools/build_fpmap.py --settle-s 0 --tau-s 30
--alpha 1 --threshold 0.95` → (탐지) `tools/calibrate_room.py` → 서버에 파일 복사·`GLASSPIPE_FPMAP_ID` 변경·분석기 재시작.
이 문서는 이 중 **자리 지도**를 서버가 스스로 하게 만들고(구현), 탐지 보정을 어떻게 붙일지 정한다(설계).

## 2. 흐름

```
감독관(웹 보정 모드 또는 센서 에이전트 단축키) ── 시행 라벨(자리, 시작/끝) ──▶ [BE 보정 세션 API: 미구현]
                                                                                │ (임시·개발: 직접 호출)
BLE 수신기 → UDP → 센서 에이전트 → MQTT → glasses-analyzer ─┬─ 평소 처리(탐지·트랙·위치·사건)
                                                            └─ CalibrationManager (보정 중 고사실)
                                                                 ① 관측 기록 rows.csv(토큰 없음)
                                                                 ② finish → 작업 스레드 학습(build_doc = build_fpmap 경로)
                                                                 ③ 품질 게이트 → ④ 버전 맵 기록 → ⑤ 활성(active.json 원자 교체)
                                                                 ⑥ 다음 루프에서 문맥 fpmap_id 교체 → 맵 재로딩(재시작 없음)
```

## 3. 라벨 — 시행 자리 라벨은 어디서 오나

| 안 | 장점 | 단점 |
|---|---|---|
| A. 기존 감독관 확인 단축키(`hotkey_seats`, `POST /api/v1/rooms/{roomId}/manual-detections/{seatLabel}`) | 이미 있음, 자리 번호 = 웹 배치 번호 | 뜻이 다름(실물 확인 → 웹 알림·안경 알림 멈춤). 시행 끝이 '토글 해제'라 시행·확정 기록이 섞임. 시험 중 기능을 보정에 쓰면 사건 기록이 오염됨 |
| B. 센서 에이전트에 보정 모드 단축키(같은 숫자 키 → 시작/끝) | 노트북 시계 = 관측 시각 기준이라 시계 변환 불필요. 연구실 수집 화면과 같은 조작 | 에이전트 변경, 라벨이 서버 DB 에 남지 않음(분석기로 직접 보내야 함 — 경로 없음) |
| C. **감독관 웹 보정 모드 → BE 보정 세션 API → 분석기** | 진실 원천이 BE(감독관 권한·고사실·배치 좌석 ID 검증, 이력 저장). 사람이 앉을 자리를 시스템이 안내 | FE·BE 작업 필요 |
| D. 분석기 HTTP 로 직접(이번 구현) | 최소 변경, 시험·재생·연구실에서 바로 씀 | 내부 망 전용·토큰 필요, 감독관 화면 없음 |

**제안**: 제품 경로는 C, 분석기 쪽 입력은 D 의 계약을 그대로 쓴다. BE 가 시행을 받으면 분석기에 전달(push)하거나,
분석기가 이미 폴링하는 `GET /internal/v1/analysis/active-rooms` 응답에 보정 블록을 더해 가져간다(pull). **push/pull 미정** —
pull 은 기존 방향·인증(CONTROL_SERVICE_TOKEN)을 그대로 쓰고 라벨에 시각이 있으므로 폴링 지연(5 s)이 문제되지 않아 더 단순하다.
A 는 쓰지 않기를 권한다(시험 중 기능의 뜻을 바꿈). B 는 웹이 없을 때의 대안(**미정**).

라벨 시계: 관측 시각(t_obs)은 노트북(게이트웨이) 시계 기반이고 BE·분석기 시각은 서버 시계다. 서버 시각 라벨(`clock=server`,
시각을 안 주면 분석기 수신 시각)은 기록한 관측의 `median(t_server − t_obs)` 를 빼서 관측 시각으로 바꾼다(시계 차 + 전송 지연 중앙값,
lateness 1 s·묶음 0.25 s 설정에서 약 1 s 안팎). 시행 30 s 중 1 s 안팎이라 학습 영향은 작지만 실측 확인이 필요하다(**미검증**).
노트북 시각 라벨(B 안, 녹화 재생)은 `clock=obs` 로 그대로 쓴다.

## 4. 저장과 학습

- **관측**: 분석기는 모든 관측을 이미 받는다. 보정 중인 고사실은 메인 루프가 틱마다 버퍼에서 (커서, 워터마크] 구간을 꺼내
  `<GLASSPIPE_CALIB_DIR>/sessions/<calib_id>/rows.csv` 에 `t_obs,t_server,receiver,rssi,src` 로 쓴다. `src` 는 세션 안에서만 쓰는 번호이고
  **토큰(src_key) 원문은 디스크·로그·status 에 남기지 않는다**(번호↔토큰 표는 메모리, 기록이 끝나면 버림). 15 분 세션 약 80만 관측 ≈ 25 MB.
  기본 폴더 `GLASSPIPE_STATE_DIR/calibration`(compose 의 `glasses-state` 볼륨, 이미 쓰기 가능).
- **대상(안경)**: 세션 동안 `name_pattern_id` 가 `GLASSPIPE_CALIB_TARGET_PATTERNS`(기본 `?P1` — 헤더 없는 실시간 관측에서 수신기 이름 패턴 1번 x01)와
  한 번이라도 맞은 송신원 전부(주소 교체로 여럿이면 합침). 수작업 경로(`fp_charz.recording_sources`)와 같은 규칙.
  등록 안경을 패턴 번호로 고르는 방식은 수신기 펌웨어 패턴 목록 순서에 묶인다(**미정**: 장비 등록과 연결할지).
- **학습 시점·위치**: `finish` 뒤 마지막 시행 끝까지 관측이 들어오면(또는 30 s) **분석기 프로세스 안 작업 스레드**에서 학습한다.
  지도 학습은 시행 구간 대상 관측(세션당 약 1천 건)의 평균·표준편차라 가볍다(재생 시험에서 학습+게이트 수 초 이내 — 6절 결과).
  추론 스레드·메인 루프를 막지 않는다. 탐지 보정(8절)은 무거워서 별도 프로세스로 둔다.
- **같은 코드 경로**: 맵 문서는 `glasspipe.locate.build.build_doc` 하나로 만든다. `tools/build_fpmap.py` 도 이 함수를 import 하도록 바꿨다
  (학습 계산 `fit_hmm` 동일). 시행 구간 규칙도 수작업과 같다: [t0 + settle(0), min(t1, t0 + 30 s)), 30 s 로 자른 길이 < 20 s 이면 제외.
  hmm 값 τ30·α1·임계 0.95·lookback 120·horizon 20·최소 센서 2(07 문서 결정값, `CalParams`).

## 5. 활성 전 품질 게이트(값은 잠정, **미정**)

| 게이트 | 기본값 | 실패 시 |
|---|---|---|
| 자리마다 쓸 수 있는 시행(구간 안 대상 관측 센서 ≥ 2) 수 | ≥ 3 | REJECTED |
| 고사실 센서마다 대상 관측 ≥ 1 | 모든 센서 | REJECTED (맵 센서 집합이 문맥과 달라져 분석기가 거부하기 때문) |
| 시행 하나 빼기 검사: 남은 시행으로 다시 학습 → 뺀 시행을 시작부터(cold) 1 s 마다 서버 `HmmLocator`(임계·마감 7 s)로 판정 → 15 s 안 첫 확정 정답 비율 | ≥ 0.6 | REJECTED |
| prod 에서 실측 아닌 맵(재생 관측 → `lab_experiment`) | — | CANDIDATE 로만 둠 |

- 세 번째 게이트는 **같은 세션 안 검사라 낙관적**이다. 운영 정확도 근거가 아니며 '라벨이 뒤바뀜·센서 빠짐·대상 못 잡음'을 거르는 용도다.
  다른 세션 평가(목표 판정)는 사람이 따로 한다(9절).
- 기본값 0.6 은 오늘 재생(6절)에서 통과하는 값으로 고른 잠정값이다. 팀 결정 필요.

## 6. 활성·버전·롤백

- 맵 ID `cal-<roomId>-v<layoutVersion>-<UTC 시작 시각>-<4hex>`, 파일 `<CALIB_DIR>/fpmap/<id>.json`(불변, 같은 ID 재기록 거부, 내용 sha256 포함).
- 활성 기록 `<CALIB_DIR>/active.json`: `(roomId, layoutVersion)` 마다 `active`(맵 ID·파일 sha256·시각·calib_id·by) + `history`(최근 20).
  쓰기는 임시 파일 → fsync → `os.replace`(원자 교체). 읽기 실패면 '활성 없음'으로 동작하고 `/status` 에 남긴다.
- 교체: 엔진이 매 루프 문맥(active-rooms)의 `fpmap_id` 를 활성 맵으로 바꾼다. 문맥이 바뀌면 기존 `reconfigure` 경로가 그 고사실 트랙의
  확정 자리 기억을 비우고 맵을 다시 읽는다 — **재시작 없음**. 배포 번들 폴더(`/bundles/fpmap`)에 같은 ID 가 있으면 그쪽이 우선.
  다른 layoutVersion 이 되면 활성 맵이 없으므로 기존 설정 맵(대개 불일치 → UNAVAILABLE) → 새 보정 필요.
- 우선순위: 활성 보정 맵 > `GLASSPIPE_FPMAP_MAP_FILE` > `GLASSPIPE_FPMAP_ID`.
- 롤백: `history` 마지막을 다시 활성. 비면 활성 없음 = 기존 설정 맵으로 돌아감. 수동 활성(이전 후보 ID 지정)도 된다.
- 자동 활성(`GLASSPIPE_CALIB_AUTO_ACTIVATE`, 기본 true — 게이트 통과 즉시) vs 사람 승인 후 활성: **미정**. finish 요청에서 `activate:false` 로 끌 수 있다.
- 분석기가 보정 중 재시작되면 그 세션은 사라진다(다시 해야 함). 활성 기록·맵 파일은 볼륨에 남는다.

## 7. 분석기 계약(이번 구현, 기본 꺼짐)

설정: `GLASSPIPE_CALIB_ENABLED`(false) · `GLASSPIPE_CALIB_TOKEN`(켜면 필수, 16자 이상, `_FILE` 변형) · `GLASSPIPE_CALIB_DIR` ·
`GLASSPIPE_CALIB_TARGET_PATTERNS`(`?P1`) · `GLASSPIPE_CALIB_AUTO_ACTIVATE`(true). compose 에는 아직 넘기지 않는다(9절).

HTTP(분석기 8090, 호스트에 포트를 열지 않음 — 컨테이너 망 안에서만). 모두 `Authorization: Bearer <CALIB_TOKEN>`, 꺼져 있으면 404.

| 요청 | 본문 | 응답 |
|---|---|---|
| `POST /calibration/sessions` | `{sessionId, roomId, seats?: [{seatId, seatLabel}], dataStatus?}` — 진행 중 세션 문맥이어야 함(layoutVersion·센서 필요) | 201 세션 요약(`calib_id`, state RECORDING). 없는 세션 404, 진행 중 보정 409 |
| `POST /calibration/sessions/{calibId}/trials` | `{action: start\|end\|cancel, seat?, tMs?, clock?: server\|obs, trialId?}` 또는 `{clock, trials: [{trialId?, seat, t0Ms, t1Ms}]}` | 200. 끝내지 않은 시행이 있는데 start 하면 그 시행은 취소 |
| `POST /calibration/sessions/{calibId}/finish` | `{activate?: bool}` | 202. FINISHING → TRAINING → ACTIVE \| CANDIDATE \| REJECTED \| FAILED |
| `POST /calibration/sessions/{calibId}/abort` | — | 200 ABORTED |
| `POST /calibration/rooms/{roomId}/layouts/{layoutVersion}/activate` | `{fpmapId}` | 200 `{active}`. 맵 고사실·배치버전 불일치 409 |
| `POST /calibration/rooms/{roomId}/layouts/{layoutVersion}/rollback` | — | 200 `{active \| null}` |
| `GET /calibration`, `GET /calibration/sessions/{calibId}` | — | 상태·보고(게이트·시행별 결과·시행 하나 빼기 행) |

- 자리: `seats` 를 주면 그 목록이 맵 행(fp_seat_id = seatLabel, layout_seat_id = seatId → 사건 좌석 매핑)이고 목록 밖 자리 라벨은 400.
  안 주면 라벨에 나온 자리만(layout_seat_id 없음 → 사건 좌석 매핑 안 됨).
- `/status` 에 `calibration`(설정·세션 요약·활성 기록)과 `processing.events_suppressed_calibration` 이 추가됐다(기존 필드 변경 없음).
- 보정 중(RECORDING·FINISHING) 고사실은 서비스 사건을 보내지 않는다(착용자 이동이 경보·자리 사건으로 가지 않게).
- 사건 와이어 계약(gp-1)·`fpmap-1` 형식·active-rooms(ar-1)는 바뀌지 않는다.

## 8. 탐지 보정(V20)은 어떻게 붙이나 — 설계만, 미구현

- 같은 보정 세션으로 학습할 수 있다(`bledetect.oneshot.calibrate` 는 시행 라벨이 아니라 이름 패턴으로 안경 토큰 1개를 귀속).
  다만 ① 입력이 원본 녹화 줄 전체(관측 모든 열, ingest·`is_exact_dup` 계산)라 지금 `rows.csv`(RSSI 만)로는 안 되고,
  ② 계산이 무겁다(15 분 녹화 ingest 약 17 s + 학습 약 19 s CPU, 07·ONE_SESSION 기록), ③ 분석기 이미지에 `ai/ble-detect/configs`·`tools/calibrate_room.py` 가 없다.
- 제안: 보정 중 그 고사실 게이트웨이의 MQTT `items`(원본 줄 그대로)를 세션 폴더에 JSONL 로도 기록 → finish 뒤 **별도 프로세스**(nice, `OMP_NUM_THREADS=1`)에서
  `calibrate_room.build_calibrated_bundle` 실행 → 후보 번들 `<CALIB_DIR>/detect/<id>/`.
- **자동 활성은 하지 않는다**: 탐지기는 분석기 전체에 하나(`GLASSPIPE_DETECT_BUNDLE_ID`)이고 고사실별 탐지기 선택이 미정이다(ONE_SESSION 7절).
  고사실별 탐지기를 정하면 같은 active.json 구조(`detect` 항목)로 넣는다. 그때까지 사람이 후보 번들을 검토해 기존 절차로 바꾼다.

## 9. 사람에게 남는 일·후속

- **평가는 별도 세션**: 학습에 쓴 세션으로 목표(0.9/5 s·0.8/15 s)를 판정하지 않는다. 같은 배치 다른 세션(시행 20 이상)을 사람이 하고
  `site_eval.py`·실시간 재생으로 판정한다. 시행 하나 빼기 게이트는 '명백히 잘못된 보정'만 거른다.
- FE(후속): 감독관 웹 보정 모드 — 시작/끝, 다음 앉을 자리 안내(자리마다 N회, 순서 무작위), 진행·게이트 결과·활성/롤백 버튼. **미정**: 화면 위치·권한.
- BE(후속): 보정 세션·시행 저장(Flyway), 분석기 전달(push 또는 active-rooms 보정 블록 pull — **미정**), 감독관 권한 검사, 보정 중 세션 표시.
  보정을 '시험 세션' 위에서 할지 별도 세션 종류로 할지 **미정**(지금 분석기는 active-rooms 에 있는 세션만 관측을 라우팅하므로 진행 중 세션이 필요).
- 인프라(후속): compose 에 `GLASSPIPE_CALIB_*` 전달(값 없이 이름만), `.env.example`·README. 이번 MR 에서는 바꾸지 않았다(dev 배포 작업과 겹치지 않게).
- 미정 목록: 라벨 출처(C/B), push/pull, 자동 활성 여부, 게이트 기준값, 대상 기기 지정 방식, 탐지 번들 고사실별 선택, 보정 세션의 BE 형태.

## 10. 검증(2026-11-20, 이 브랜치)

- 단위·엔진 시험 `tests/calibrate/test_calibration.py`: 학습 결과가 같은 샘플의 `fit_hmm`·`build_doc` 와 같음, 시행 구간 규칙, 게이트 실패
  (시행 부족·센서 빠짐·라벨 뒤섞음), 저장소 활성·이력·롤백·깨진 기록, 설정(토큰 필수·마스킹), 엔진 끝에서 끝(HTTP 계약 → 기록 → 학습 → 활성 →
  재시작 없는 맵 교체 → 롤백 → 수동 재활성), 토큰 원문이 파일에 없음, 서버 시각 라벨 변환, 인증 401·꺼짐 404.
- 실측 재생 `tests/integration/test_calibration_replay.py`: 녹화 `20261120T042213Z`(새 장소, 4자리 × 5시행, 수신기 4대)를 MQTT 묶음으로 실제 수집부에 넣고
  녹화의 시행 줄을 라벨로 보내(`clock=obs`) 학습·활성. 녹화가 없는 환경은 skip(통과로 세지 않음). 결과(연구 PC, 시험 1건 약 1분 45초):

| 항목 | 값 |
|---|---|
| 상태 | ACTIVE(게이트 3개 통과), 기록 관측 906,145 건, 대상 송신원 1 |
| 자리별 시행·관측 | 5·5·5·5 시행, 관측 185·236·221·253 |
| 수작업 지도(`site-grid4-20261120-1s-042213`, build_fpmap settle 0)와 차이 | μ·σ 최대 차 0.0 dB, 자리별 관측 수 같음 — **수치 동일** |
| 시행 하나 빼기(cold, 15 s, 마감 7 s) | 18/20 = 0.90 (같은 세션, 낙관적) |
| 학습+게이트 시간 | 0.93 s |
| 맵 교체 | 재시작 없이 문맥 fpmap_id 가 새 맵으로(`/status rooms.fpmap`) |

  재생은 관측의 t_server 가 '지금'이라 `clock_offset_ms` 가 크게(약 28 분) 나온다 — 재생 고유 현상이며 이 시험은 `clock=obs` 라벨이라 영향 없다.
  서버 시각 라벨 변환(`clock=server`)의 실측 정확도는 아직 확인하지 않았다(라이브 보정 세션 필요).
