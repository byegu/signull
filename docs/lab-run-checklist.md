# 실험실 실측 당일 체크리스트 (2026-11-17, S15P31B104-213)

실험실에서 실전과 같은 경로(노트북 창 프로그램 → 서비스 API·MQTT 브로커 → 안경 분석기)로 측정하는 날의 운영 점검표입니다.
각 항목은 **명령 하나와 기계 판정(PASS/WARN/FAIL)** 으로 확인합니다. AI는 이 문서와
[`infra/sensor-forwarder/lab_check.py`](../infra/sensor-forwarder/lab_check.py)만으로 스스로 점검·보고할 수 있습니다.

> 진행 순서·구간 계획·AI 파이프라인(`lab_run.py`, Claude Code `/lab-run`)은 [측정 계획](lab-run-plan.md)에 있습니다.
> 파이프라인은 아래 점검 ID를 그대로 써서 단계마다 판정합니다.

> 이 문서가 정하지 않는 것: 실험 시나리오·안경 위치·측정 시간·탐지/위치 **성공 기준**(미정, G-28 등).
> 아래 임계값은 "프로그램이 제대로 돌고 있는가"를 보는 **운영 점검 시작값**이며 실험 결과 판정에 쓰지 않습니다.
> 시나리오는 5절 표에 당일 사람이 채웁니다.

## AI 실행 규칙

1. 명령은 WSL 저장소 루트에서 실행합니다. `--json` 을 붙이면 `{"exit", "facts", "checks":[{id,status,check,detail,fix}]}` 한 덩어리로 나옵니다.
2. 종료 코드 `0`=모두 PASS, `2`=WARN 있음(진행 가능, 사람에게 알림), `1`=FAIL 있음(**그 단계에서 멈추고** `fix` 를 사람에게 제시).
3. 항목을 완료로 표시하려면 그 항목의 명령 출력이 있어야 합니다. 출력 없이 "됐을 것"으로 넘기지 않습니다. `SKIP` 은 통과가 아닙니다.
4. AI가 직접 볼 수 없는 것은 **사람에게 요청**합니다: 서버 컨테이너 로그(SSH 없음), 웹 화면, 센서 전원·배치, 안경 상태.
   서버 로그는 사람이 4절 명령으로 받아 붙여 넣으면 AI가 파일로 저장해 `server` 판정을 돌립니다.
5. 접속 코드·토큰·브로커 비밀번호·감독관 이름·BLE 토큰 원문을 출력·기록하지 않습니다(스크립트도 개수만 냅니다).
   관측 기록(records/*.jsonl)은 실측 원본이므로 git·메신저에 올리지 않습니다.
6. 점검마다 시각·명령·종료 코드·FAIL/WARN 항목을 7절 형식으로 남깁니다. 노트북 로그와 서버 로그는
   `gateway_id`·`gw_boot_id`·`seq` 로 맞춰 봅니다(`facts` 에 나옴).

## 0. 전날까지 (막히면 당일 측정 불가)

| # | 항목 | 확인 방법 | 기대 결과 | 2026-11-16 상태 |
|---|---|---|---|---|
| 0-1 | MR !168(NAMEPAT) → 운영 로그 MR 순서로 develop 병합·dev 배포 | GitLab 파이프라인 deploy-dev 성공(사람) | 서버 분석기 로그에 `gateway_summary` 이벤트가 나옴(4절) | 운영 로그 MR 미생성(브랜치 push 만) |
| 0-2 | **브로커 포트 8883 이 노트북에서 열림** | `python3 infra/sensor-forwarder/lab_check.py preflight` 의 **P5** | PASS | **FAIL** — 이 노트북 망에서 8883·1883 시간 초과(443·8443 은 열림). 원인 후보: 서버 방화벽이 14.50.47.0/24 밖을 DROP([LR-01](problem/LR-01-broker-firewall.md)) — 실험실 공인 IP 를 허용 대역에 추가 요청(테더링은 대역 밖) |
| 0-3 | 노트북 설치본을 새 버전으로 | `powershell.exe -ExecutionPolicy Bypass -File "$(wslpath -w infra/sensor-forwarder/install.ps1)"` 뒤 preflight **P1** | PASS | FAIL(구버전 설치) |
| 0-4 | 서버 요약 로그 주기 단축(선택) | 서버 `.env` 에 `GLASSPIPE_STATUS_LOG_S=15` → `docker compose up -d glasses-analyzer`(서버 담당) | 4절 로그에 15 s 마다 `gateway_summary` | 미적용 |
| 0-5 | 실험용 고사실·센서 등록, 감독관 배정 | preflight **P2·P3** + 웹 센서·구역 지정(사람) | roomId 확인, 사용 센서 ≥ 4 | roomId 21, B1·B2·B4·B5 |
| 0-6 | 분석 대상 시험 세션을 시작할 수 있음 | 웹에서 교시 시작 권한·절차 확인(사람) | 4절 로그에 `room_started` | 미확인 |

## 1. 현장 도착 — 창을 켜기 전

- [ ] 노트북 전원 연결, 절전(화면·무선 어댑터) 끔 — 사람
- [ ] 노트북 인터넷 연결 후 모바일 핫스팟 켜기: `make -C Iot hotspot`
- [ ] `python3 infra/sensor-forwarder/lab_check.py preflight` → **exit 0**

| ID | 판정 | FAIL 때 |
|---|---|---|
| P1 | 설치본에 운영 로그 기능(`def file_logger`) 있음 | 0-3 다시 설치 |
| P2 | 서버 https·roomId·자동 발급(`mqtt.host` 비어 있음)·로그인 정보·NAMEPAT x01 | 창에서 로그인 정보 다시 입력 |
| P3 | 사용 센서 ≥ 4(`--min-nodes`) | 웹 센서·구역 지정 |
| P4 | API 응답(`/api/v1/health` 401 AUTH_REQUIRED = 살아 있음) | 서버 담당 |
| P5 | 브로커 8883 TCP 연결 | 0-2 |
| P6 | 핫스팟 `hotspot=On` | `make -C Iot hotspot` |
| P7 | UDP 7777 이 비어 있음(창 켠 뒤에는 pythonw 면 INFO) | win_relay·net-relay·make live 종료 |
| P9 | 노트북·서버 시계 차이 ≤ 2 s(5 s 초과 FAIL) | 관리자 PowerShell `w32tm /resync` ([LR-14](problem/LR-14-clock.md)) |
| P8 | 디스크 여유 ≥ 10 GB(기록 약 0.7 GB/시간) | 오래된 기록을 옮김(삭제 전 백업) |

## 2. 창 켜기·센서 연결 (켠 뒤 2분 안)

- [ ] 바탕화면 **Signull 센서 연결** 실행 → 고사실 선택(여럿이면) — 사람
- [ ] 센서 전원 켜기 — 사람
- [ ] summary_s(60 s) 지나서 `python3 infra/sensor-forwarder/lab_check.py laptop` → **L1–L7 PASS**
- [ ] `python3 infra/sensor-forwarder/lab_check.py records` → **R1·R2·R4 PASS**

| ID | 판정 | FAIL 때 |
|---|---|---|
| L1 | 마지막 로그가 요약 주기 2배(≈125 s) 안 — 창이 살아 있음 | 작업 관리자에서 pythonw 확인, 다시 열기 |
| L2 | 감독관 로그인 성공(이후 실패 없음) | 로그인 정보 다시 입력 |
| L3 | 고사실 선택됨 | 창에서 선택 |
| L4 | 마지막 서버 보고 상태 "서버 연결됨" | README 문제 해결 표 |
| L5 | 마지막 요약에서 모든 사용 센서 ONLINE | 센서 전원·핫스팟 접속 수(최대 8) |
| L6 | 센서별 수신 ≥ 1.0/s(`--min-rate`), 0건 센서 없음 | 0건 센서 전원·Wi-Fi, 낮으면 창 재시작(START 재전송) |
| L7 | 서버 보고 실패 0 | L4 이유 확인 |
| R1 | 관측 기록 파일이 30 s 안에 갱신됨 | 관측 전송(L8) 확인 |
| R2 | 최근 2분 모든 사용 센서의 관측이 기록됨 | 그 센서 재부팅·창 재시작 |
| R4 | 기록에 금지 키·MAC 형태 값 0 | 기록 공유 중지, 담당자 확인 |

## 3. 관측 전송·서버 수신

- [ ] `laptop` 의 **L8–L10 PASS**(관측 전송 연결, seq 증가, 밀린 줄 ≤ 2000, 차단·버림·해석 오류 0)
- [ ] 웹 화면(시험 준비 → 03 센서 연결)에서 센서 연결됨 — 사람
- [ ] 분석 대상이 되도록 시험 세션(교시) 시작 — 사람
- [ ] 서버 로그 받기(4절) → `python3 infra/sensor-forwarder/lab_check.py server <파일>` → **S1–S9 PASS**

| ID | 판정 | FAIL 때 |
|---|---|---|
| L8 | 관측 전송 "연결", 마지막 구간 묶음 +N > 0 | 로그의 `[경고] MQTT` 이유, 0-2 |
| L9 | 밀린 줄 ≤ 2000(`--max-backlog`, 1만 초과 FAIL) | 업로드 대역·브로커 지연 → 서버 담당 |
| L10 | 차단·버림·해석 오류 0 | 차단=펌웨어, 버림=큐 넘침 |
| S1 | 분석기가 이 노트북 `gw_boot_id` 의 첫 묶음 받음(`gateway_session`) | 로그 구간 늘리기 / L8 |
| S2 | 마지막 `gateway_summary` 에 묶음·관측 > 0 | S4 사유 |
| S3 | 사용 센서 모두 `receivers` 에 있음 | 고사실·센서 등록, 세션 문맥 |
| S4 | 거부 사유 없음(`unknown_receiver`·`stale_backlog` 등은 FAIL) | unknown_receiver=세션 미시작·센서 미등록 |
| S5 | seq 빈칸 없음 | 노트북 재연결 이력 확인 |
| S6 | 노트북 seq 와 서버 last_seq 차이 ≤ 200 | 두 로그를 받은 시각 차이 고려 |
| S7 | 게이트웨이 status online | L8 |
| S8 | 분석기 구성요소 모두 준비(`status.components`) | 번들·맵 설정(서버 담당) |
| S9 | `room_started`(분석 고사실 시작) | 교시 시작 |
| S10 | 경보(alert) 수 — 정보 | — |
| S13 | 분석기 분석 대상 고사실 ≥ 1(`context_changed`) | 서버 `SIGNULL_DEMO_OPEN=true`([LR-02](problem/LR-02-demo-mode.md)) |
| S14 | 분석기 → API 401·사건 버림 없음 | 분석기 토큰 = `CONTROL_SERVICE_TOKEN`([LR-04](problem/LR-04-analyzer-token.md)) |
| S11·S12 | API 센서 마지막 전이 ONLINE, 미등록 센서 없음 | `provision-lab-sensors.sql` |

## 4. 서버 로그 받는 명령 (서버 담당·SSH 가능한 사람)

```bash
cd /srv/signull/dev     # 운영이면 prod
docker compose logs --no-color --since 15m glasses-analyzer api > ~/lab-$(date +%H%M).log
```
파일 내용을 AI에게 붙여 넣으면 AI는 스크래치 폴더에 저장한 뒤 `lab_check.py server <그 파일>` 을 실행합니다.
게이트웨이·seq·센서 목록은 노트북 로그에서 자동으로 가져옵니다(다르면 `--gateway --boot --seq --nodes`).
실시간으로 보려면:
```bash
docker compose logs -f glasses-analyzer | grep -E 'gateway_(session|status|seq_gap|summary)|room_started|"event": "(status|alert)"'
docker compose logs -f api | grep -E 'Sensor heartbeat|Gateway credential'
```

## 5. 측정 중 (구간마다 + 10분마다)

- [ ] 10분마다 `python3 infra/sensor-forwarder/lab_check.py all --json` (서버 로그를 받았으면 `--server <파일>`) → FAIL 이면 그 구간을 표에 "무효 후보"로 적고 사람에게 알림
- [ ] 안경을 켜서 광고가 보여야 하는 구간: `records --expect-glasses` → **R3 PASS**(NAMEPAT 관측 > 0)
- [ ] 안경이 없어야 하는 구간(대조): `records --expect-no-glasses` → R3 PASS(0), WARN 이면 주변 X01 확인
- [ ] `laptop` 의 **L11**: 최근 10분 같은 센서 끊김 3회 미만, **L12**: `[오류]` 없음

시나리오 표(당일 사람이 채움, 비어 있는 값을 AI가 추측해 채우지 않음). 8절 결과 검증은 이 표를 CSV
(`id,start,end,glasses,seat,note`, 예시 [`lab-run-segments.example.csv`](lab-run-segments.example.csv))로 옮겨 씁니다.
`glasses` 는 `on`(광고 중·폰 미연결) `off`(꺼짐·없음) `phone`(폰 연결, 광고 멈춤 기대) 중 하나, 시각은 노트북 현지 시각입니다:

| 구간 | 시작–끝(현지 시각) | 안경 상태(켬·폰 연결·끔) | 안경 위치/자리 | 기대 R3 | 점검 결과(exit, FAIL ID) | 메모 |
|---|---|---|---|---|---|---|
| 1 |  |  |  |  |  |  |
| 2 |  |  |  |  |  |  |
| 3 |  |  |  |  |  |  |

## 6. 종료

- [ ] 창 닫기(센서 STOP·서버 OFFLINE·관측 전송 정리) — 사람
- [ ] `laptop` → **L1 이 INFO("창이 닫힘")**, 로그 마지막에 `[요약·종료]`·`[종료]`
- [ ] 서버 로그(4절)에서 `gateway_status` offline(S7 이 FAIL 로 바뀌는 것이 정상)
- [ ] `facts.record_file` 의 기록 파일을 외장 저장소로 복사(원본 유지, git 금지) — 사람
- [ ] `%APPDATA%\Signull\logs\sensor-agent.log` 와 서버 로그 파일을 같은 폴더에 보관(비밀값 없음, 감독관 이름 없음)
- [ ] 핫스팟 끄기: `make -C Iot hotspot OFF=1`
- [ ] 측정 전체 구간을 덮는 서버 로그 받기(4절 명령의 `--since` 를 첫 구간 시작 전까지로) — 8절 G7 에 필요

## 8. 결과 검증 (측정 뒤, AI가 결과 체크리스트 작성)

```bash
python3 infra/sensor-forwarder/lab_check.py result <구간표.csv> --date 2026-11-17 \
    --server <서버 로그 파일> --out <결과 폴더>/lab-result-20261117.md
```
관측 기록 전체(시간당 약 0.7 GB, 1.2 GB 에 약 1분 반)를 한 번 읽어 구간마다 아래를 판정하고, 구간별 **유효 / 확인 필요 / 무효**
표와 체크박스 목록을 Markdown 으로 씁니다(`[x]` PASS·INFO, `[~]` WARN, `[ ]` FAIL, `[-]` SKIP — SKIP 은 통과 아님).
판정은 **실험 데이터로 쓸 수 있는가(유효성)** 만 봅니다. 탐지·자리 정확도는 성공 기준이 정해지지 않아 판정하지 않고 G8 에 기록만 합니다.

| ID | 판정 | 근거 자료 | 시작값 |
|---|---|---|---|
| G0 | 구간과 겹치는 기록 파일·센서 목록 일치 | records, 설정 | — |
| G1 | 기록이 구간 처음부터 끝까지 덮음 | records | — |
| G2 | 모든 사용 센서의 관측 공백(구간 시작·끝 포함) ≤ 10초 | records | `--max-gap 10`(offline_s 와 같음) |
| G3 | 센서별 관측 ≥ 1/s (WARN) | records | `--min-obs-rate 1` |
| G4 | `on`: NAMEPAT 관측이 10초 칸의 80% 이상(0이면 FAIL) / `off`·`phone`: 0(있으면 WARN) | records | `--bin-s 10 --min-glasses-cover 0.8` |
| G5 | 금지 키·MAC 형태 값 0 | records | — |
| G6 | 구간 안 센서 끊김·재부팅·창 재시작·`[오류]` 없음(FAIL), MQTT 끊김은 WARN(재전송으로 복구) | sensor-agent.log | — |
| G7 | 분석기가 구간 관측을 받음, `unknown_receiver`·`stale_backlog`·offline 없음(FAIL), seq 빈칸 WARN | 서버 로그 | `--server-lag-s 90` |
| G8 | 구간 안 분석 경보 수·종류(INFO, 정확도 판정 아님) | 서버 로그 | — |

### 성능 체크리스트 (값만 출력, 판정 없음)

같은 `result` 명령이 구간마다 아래 값을 `[i]` 로 출력하고, 파일 끝에 **성능 요약** 표(구간 × M1·M2·M3)를 붙입니다.
상태는 `MEASURE` 이며 **구간 판정과 종료 코드에 영향을 주지 않습니다**(합격·불합격 기준 미정). 서버 로그(`--server`)가 있어야 나옵니다.

| ID | 값 | 근거 로그(분석기) |
|---|---|---|
| M1 | 경보 트랙 수, 구간 시작→첫 경보 초, 최대 탐지 점수, 경보 처리 지연 p95. `off`·`phone` 구간에서는 "오경보 후보"·"폰 연결 구간 경보"로 이름만 바꿔 같은 값을 냄 | `alert`(max_raw_score·lag_ms) |
| M2 | 보낸 사건의 위치 상태 분포(CONFIRMED·HOLD·PRESUMED_CONNECTED…), 첫 확정까지 초, 마지막 확정 자리·확률, 구간표 `seat` 와 일치 수/확정 수, 결정 지연 p95 | `event_sent`(loc_state·seat_*·top_p·decision_lag_ms) |
| M3 | 수집 지연(노트북 t_host → 서버 수신, **두 시계 차이 포함**) p95·최대, 분석기 추론·대기 시간 p95, 노트북 밀린 줄 최대 | `gateway_summary.ingest_lag_ms`, `status.inference_ms·queue_wait_ms`, 노트북 `[요약] 관측 전송` |

- 구간표 `seat` 는 맵의 자리 ID(`P2`)·배치 자리 ID·표시 라벨 중 어느 것으로 적어도 대조합니다. 비우면 일치 수를 내지 않습니다.
- 무효 구간의 성능 값도 출력하지만 참고만 합니다. 정확도 결론(예: 탐지율, 자리 정확도)은 유효 구간 값을 사람이 모아 판단합니다.
- 분석기가 이 브랜치 버전이어야 `event_sent`·`ingest_lag_ms`·추론 시간이 로그에 있습니다(0-1).

구간 판정: FAIL 이 하나라도 있으면 **무효**, WARN·SKIP 이 있으면 **확인 필요**, 모두 PASS·INFO 면 **유효**.
AI는 결과 파일과 함께 구간별 판정·무효 원인·SKIP(자료 없음)을 7절 형식으로 보고하고, 무효 구간을 다시 측정할지는 사람이 정합니다.
결과 Markdown 에는 개수·비율만 있고 토큰·주소 원문은 없지만 실측 기록에서 만든 것이므로 공유 범위는 팀 결정에 따릅니다.

## 7. 점검 기록 형식 (AI)

```
[HH:MM] 단계 <번호> · 명령 lab_check.py <하위 명령> · exit <0|1|2>
  FAIL: <ID> <detail> → 조치 <fix> / 사람 요청: <무엇>
  WARN: <ID> <detail>
  facts: gateway_id=<…> gw_boot_id=<…> seq=<…> sensors=<label:state:rx/s …>
```
하루 끝에 FAIL/WARN 이 있었던 구간·원인·조치·미확인 항목(SKIP, 사람이 확인 못 한 것)을 구분해 요약합니다.

## 부록: 명령 요약

| 하위 명령 | 읽는 것 | 주요 인자 |
|---|---|---|
| `preflight` | `%APPDATA%\Signull\sensor-agent.json`, 설치본 `%LOCALAPPDATA%\Signull\sensor-agent`, API·브로커 포트, 핫스팟, UDP 7777, 디스크 | `--min-nodes 4 --broker-port 8883 --min-disk-gb 10` |
| `laptop` | `%APPDATA%\Signull\logs\sensor-agent.log` 의 마지막 실행 | `--log --min-rate 1.0 --max-backlog 2000 --max-flaps 3 --minutes 10` |
| `records` | 가장 최근 `records/*.jsonl` 끝 40 MB 중 최근 구간 | `--minutes 2 --expect-glasses / --expect-no-glasses --file` |
| `server` | 사람이 받은 `docker compose logs` 출력 | `--gateway --boot --seq --nodes --max-seq-gap 200` |
| `all` | laptop + records (+ server) | `--server <파일> --record-minutes 2` |
| `result` | 구간표 CSV + 관측 기록 전체 + 노트북 로그 (+ 서버 로그) → 결과 체크리스트 + 성능 값(판정 없음) | `--date --server --out --max-gap --min-glasses-cover` |

판정 로직 시험: `cd infra/sensor-forwarder && python3 -m unittest test_lab_check`(실제 Agent 가 쓴 로그 형식으로 판정을 확인).
