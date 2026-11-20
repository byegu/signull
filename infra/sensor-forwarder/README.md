# Signull 센서 연결 (현장 노트북, S15P31B104-197)

고사실에서 쓰는 센서의 연결 상태를 노트북에서 받아 서비스 서버로 보낸다. 감독관은 웹 화면(시험 준비 → 03 센서 연결)에서 확인한다.

다루는 센서는 서버의 그 고사실 **"사용" 센서 목록**(웹 센서·구역 지정)을 따른다. 로그인·고사실 선택 뒤와 10 s(`sensor_sync_s`)마다 `GET /api/v1/sensors?roomId=` 로 받아 창의 줄과 보고 대상을 바꾸고 설정 파일 `nodes` 에 남긴다. 서버에 닿기 전·목록을 못 받을 때는 설정 파일 `nodes`(처음 기본 OBS-B01~B04)를 쓴다. "사용" 센서가 하나도 없으면 상태 보고를 보내지 않는다.
계약: [`docs/sensor-heartbeat-api.md`](../../docs/sensor-heartbeat-api.md). Python 3 표준 라이브러리만 쓴다(MQTT 도 `mqtt_lite.py` 로 직접 구현).

## Windows 노트북 (기본) — 바탕화면 아이콘

`signull_sensor.pyw` 가 Windows 핫스팟 주소의 UDP 7777 에서 센서 데이터그램을 **직접** 받는다. `make live`·WSL·net-relay 는 필요 없다.

**설치 (한 번)** — 웹 화면(시험 준비 → 03 센서 연결)의 **노트북 프로그램 받기** → `signull-sensor.zip` 압축 풀기 → `install.cmd` 더블클릭.
zip 은 FE 빌드 때 이 폴더 파일로 만들어진다(`frontend/sensor-agent-zip.ts`, 로그인 정보는 넣지 않음). SmartScreen 경고가 뜨면 "추가 정보 → 실행".
저장소가 있으면 직접 설치해도 된다:
```powershell
powershell -ExecutionPolicy Bypass -File infra\sensor-forwarder\install.ps1
# WSL 에서: powershell.exe -ExecutionPolicy Bypass -File "$(wslpath -w infra/sensor-forwarder/install.ps1)"
```
→ 바탕화면에 **Signull 센서 연결** 아이콘. 처음 열 때 서버 주소(기본 `https://k15b104.p.ssafy.io:8443`)와 **웹 로그인과 같은 이름·개인 접속 코드**를 넣으면
`%APPDATA%\Signull\sensor-agent.json` 에 저장된다. Windows 방화벽 창이 뜨면 **허용**.
접속 코드는 이 파일에 **평문**으로 저장되고 Windows 사용자 폴더 기본 권한으로만 보호된다(만료 시 토큰을 다시 받으려고 저장한다). 여러 사람이 같은 Windows 계정으로 쓰는 노트북이면 쓰지 말고, 코드가 새면 기관에서 코드를 다시 발급한다.
로그인한 감독관이 볼 수 있는 고사실의 센서만 서버에 반영된다(`PUT /api/v1/rooms/{roomId}/sensor-heartbeats`). 배정 고사실이 여럿이면 창에서 고른다. 서버 전용 키는 노트북에 두지 않는다.

**매번**
1. 노트북 인터넷 연결 + 모바일 핫스팟 켜기 (센서에 저장된 핫스팟 그대로)
2. 아이콘 더블클릭 → 창에 서버 연결과 S1~S4 상태 표시. 창은 켜 둔 채 최소화
3. 센서 전원 켜기 → 몇 초 안에 "연결됨"
4. 웹 화면에서 확인. 끝나면 창을 닫는다(센서 STOP, 서버에 OFFLINE 알림)

**동작**
- 상태 판정은 데이터그램 머리말(observer_id·boot_id·seq)만 읽는다. BLE 관측 내용은 아래 **관측 전송(MQTT)** 이 켜졌을 때만 해석·기록·발행하고, 화면·로그에는 출력하지 않는다.
- 센서가 처음 보이거나 재부팅하면 `STOP · FILTER ALL · DETAIL OFF · NAMEPAT x01 · START` 를 보낸다(실험실 live 와 같은 설정, ID·키·Wi-Fi 는 보드 저장값).
  `NAMEPAT` 은 설정 `name_patterns`(기본 `["x01"]`, X01 Ultra)이다. 펌웨어가 Local Name 에 패턴이 든 광고에 `ble_name_pattern: "P<번호>"` 만 붙이고 이름 원문은 지운다.
  기록·발행 줄에는 헤더가 없어 분석기 쪽 `name_pattern_id` 는 `?P1` 로 보인다. 탐지 특징이 아니라 확인용 표시다. 바꾼 패턴은 프로그램을 다시 켜면(센서 재설정) 반영된다.
  UDP 명령 유실에 대비해 `START` 만 10 s 마다 다시 보낸다(펌웨어는 이미 시작이면 ack 만 함).
- 위 목록의 센서 ID 만 다룬다. 데이터그램에는 인증이 없어 같은 핫스팟 기기가 ID 를 흉내 낼 수 있다 — 현장 핫스팟을 신뢰하는 전제이며, 센서당 설정 전송은 2 s 간격·한 번에 하나로 제한한다.
- 경과 시간은 단조 시계로 재서 노트북 시각 보정에 흔들리지 않는다. 창을 닫으면 보고를 먼저 멈춘 뒤 OFFLINE 을 보내 늦은 ONLINE 이 덮어쓰지 않게 한다.
- 마지막 수신 후 3 s 이하 연결됨, 10 s 이하 응답 지연, 그 밖 확인 필요 (실험실 **실측 전 시작값**, G-28 미결정. `sensor-agent.json` 의 `stale_s`·`offline_s`).
- 같은 UDP 7777 을 쓰므로 **net-relay(win_relay)와 동시에 켜지 않는다.** 실험실 수집 화면(`make live`)은 7777 대신
  이 프로그램이 복사해 주는 포트로 받아 **동시에** 쓴다 → 아래 "실측 수집 화면과 같이 쓰기".

**문제 해결**
| 창 표시 | 확인 |
|---|---|
| 이름 또는 접속 코드가 맞지 않아요 | "로그인 정보 다시 입력" — 웹 로그인에 쓰는 값. 만료됐으면 새 코드 |
| 배정된 고사실이 없어요 | 기관에서 감독관 고사실 배정 확인 |
| 이 고사실에 없는 센서 | 개발 DB 에 `psql -v room='<고사실 이름>' -f infra/provision-lab-sensors.sql` 실행 후 그 고사실 감독관으로 로그인 |
| 포트를 열 수 없어요 | win_relay·net-relay 끄기, `make live PORT=udp:7777`(Windows 에서 7777 직접) 끄기 (작업 관리자에서 python.exe 확인). 수집 화면은 `PORT=udp:17777` + 복사로 |
| 모두 신호 없음 | 핫스팟 켜짐·센서 전원·방화벽 허용(개인/공용) |

## 감독관 확인 단축키 — 자리 확정 알림 (S15P31B104-229)

실물(안경)을 직접 확인한 뒤 이 창이 **앞에 있을 때** 숫자 키를 누르면 그 자리로 확정되어, 서버가 안경을 포착했을 때와 같은 알림이 웹에 뜬다.
계약: [`docs/event-api-contract.md`](../../docs/event-api-contract.md) "감독관 확인 사건".

| 키 | 기본 자리 (test01 · 제 1 고사실) |
|---|---|
| 1 | A1 |
| 2 | A2 |
| 3 | B2 |
| 4 | B1 |

| 지금 상태 | 누른 키 | 결과 |
|---|---|---|
| 측정 모드 | 아무 자리 | 그 자리 확정 · 알림 · 안경 알림 멈춤 |
| A1 고정 중 | A1 | 확정 취소 · **측정 모드로 돌아감**(안경 알림 다시 받음) |
| A1 고정 중 | B2 | B2 로 바꿔 고정 · B2 알림 · 안경 알림 계속 멈춤 |

- 창 위쪽 굵은 줄이 지금 상태다(`● A1 자리 고정 중` / `○ 측정 모드`). 상태는 서버가 가지며 창은 10 s(`sensor_sync_s`)마다 서버 상태를 다시 읽는다. 창을 다시 열어도 서버 상태를 따른다.
- 취소해도 이미 뜬 알림(사건)은 웹에 남는다. 정리는 웹의 사건 처리로 한다.
- 누를 때마다 상태가 바뀌므로 응답을 못 받으면 자동으로 다시 보내지 않는다. "결과를 받지 못했어요" 가 뜨면 웹 화면과 창 상태를 보고 누른다. 보내는 중에는 다음 키를 받지 않는다.
- 진행 중인 시험(세션)이 있어야 한다(시연 모드면 활성 고사실 목록이 고른 세션). 없으면 "진행 중인 시험(세션)이 없어요".
- 키 매핑은 `sensor-agent.json` 의 `hotkey_seats`(`{"키": "좌석 번호"}`). 좌석 번호는 웹 배치의 번호와 같아야 한다. 로그인·고사실 선택 창에서는 동작하지 않는다.
- 운영 로그: `[확정] A1 outcome=CONFIRMED active=A1 …`, `CANCELLED`, `SWITCHED`, 서버 상태 반영(토큰·코드는 남기지 않음).

## 운영 로그 — 실측 진행 확인 (S15P31B104-213)

창 프로그램은 `%APPDATA%\Signull\logs\sensor-agent.log` 에 운영 로그를 남긴다(5 MiB × 10개 회전, UTF-8). 창의 **로그 폴더 열기** 로 연다.
바뀐 것만 남기고(1초 보고마다 반복하지 않음) `summary_s`(기본 60 s)마다 요약을 남긴다. 접속 코드·토큰·브로커 비밀번호·BLE 관측 내용은 남기지 않는다(관측 원본은 `records` 의 JSONL).

| 태그 | 남는 때 |
|---|---|
| `[시작]` `[종료]` | 서버 주소·UDP 포트·관측 전송 모드·센서 목록·NAMEPAT·판정값·기록 폴더 / STOP·OFFLINE 보고 끝 |
| `[서버]` | 로그인 성공, 고사실(roomId), 서버 보고 상태 변화(연결됨 ↔ 실패 이유), 센서 목록 갱신 |
| `[센서]` | 센서 처음 수신·재부팅(boot 변화)과 주소, 설정·START 전송, 상태 전이(`시작→ONLINE`, `ONLINE→DELAYED→OFFLINE` 은 WARNING) |
| `[관측]` | 자격 증명 받음, 관측 전송 시작(`gateway_id`·`gw_boot_id`·기록 파일), MQTT 연결(이어 보낼 seq), 끊김·연결 실패 이유 |
| `[요약]` | 구간 길이·서버 보고 성공/실패 수, 센서별 `rx`(데이터그램 수·초당)·누적·boot·마지막 수신, 관측 전송 seq·묶음 수·기록/보낸/밀린 줄·재전송·차단·버림·해석 오류 |
| `[경고]` `[오류]` | WARNING 으로 남는다. 처리되지 않은 예외(스레드 포함)도 남는다 |

실측 당일 점검표와 자동 판정: [`docs/lab-run-checklist.md`](../../docs/lab-run-checklist.md), `lab_check.py`(PASS/WARN/FAIL).
측정 계획과 AI 진행 파이프라인: [`docs/lab-run-plan.md`](../../docs/lab-run-plan.md), `lab_run.py`(단계 진행·구간 기록·하루 보고서), Claude Code `/lab-run`.

**서버 쪽과 맞춰 보기** — 노트북 로그의 `gateway_id`·`gw_boot_id`·`seq` 가 서버 로그 키와 같다. 서버(`/srv/signull/<env>`)에서:
```bash
# 분석기: 게이트웨이 새 세션·online/offline·seq 빈칸은 바로, 게이트웨이별 구간 요약은 GLASSPIPE_STATUS_LOG_S(기본 60 s)마다
docker compose logs -f --since 10m glasses-analyzer | grep -E 'gateway_(session|status|seq_gap|summary)|room_started|"event": "(status|alert)"'
# API: 센서 heartbeat 상태 전이·미등록 센서, 노트북 MQTT 계정 발급
docker compose logs -f --since 10m api | grep -E 'Sensor heartbeat|Gateway credential'
```
- `gateway_summary`: `batches`·`items`·`obs_accepted`(구간), `receivers`(수신기별 받은 관측), `rejected`(사유별: `unknown_receiver` 면 고사실·센서 등록 확인, `stale_backlog` 면 밀린 줄), `last_seq`·`last_batch_age_s`. 구간에 묶음이 없고 offline 이 아니면 WARNING.
- 실측 중 요약을 자주 보려면 서버 `.env` 에 `GLASSPIPE_STATUS_LOG_S=15` 를 넣고 `docker compose up -d glasses-analyzer`.
- API 의 heartbeat 전이 비교값은 프로세스 메모리라 API 재시작 직후 첫 보고는 모두 전이로 찍힌다.

## 관측 전송 (MQTT, S15P31B104-110·207)

센서 관측(데이터그램 본문)을 108 계약 초안([`docs/sensor-mqtt-contract.md`](../../docs/sensor-mqtt-contract.md))의 게이트웨이 원본 묶음으로 MQTT 브로커에 보낸다.
토픽·페이로드·브로커 설정은 팀 확인 전 **제안**이다(J-1·J-3·J-5·J-6). 켜지기 전에는 `mqtt_lite.py`·`net_decode.py`·`gateway_publish.py` 를 불러오지 않는다.

**자동 발급 (기본, S15P31B104-207)** — 입력할 것이 없다. 로그인·고사실 선택이 끝나면 프로그램이
`POST /api/v1/rooms/{roomId}/sensor-gateway-credentials` 로 이 노트북 전용 브로커 계정을 받아 바로 보낸다.
- 서버가 감독관·노트북 기준으로 게이트웨이 ID(`pr<감독관 번호>-<8자리>`)를 만든다. 노트북 구분값은 처음 켤 때 만든 `sensor-agent.json` 의 `device_key`(16자리, 비밀값 아님).
- 브로커 비밀번호는 **메모리에만** 둔다. 설정 파일·로그·창에 쓰지 않는다. 창을 닫으면 사라지고 다음에 열 때 다시 받는다.
- 만료(로그인 토큰 수명과 같음) `max(60 s, 수명의 10%)` 전에 다시 받는다. 같은 기록 파일·`gw_boot_id`·`seq` 를 그대로 이어 가고 자격 증명만 바꿔 다시 연결한다
  (서버가 비밀번호를 바꾸면 브로커가 기존 연결을 끊는다. 확인 안 된 묶음은 같은 `seq` 로 다시 간다).
- 브로커가 인증을 거부하면 바로 다시 받는다(최소 30 s 간격). 다른 감독관으로 다시 로그인해 게이트웨이 ID 가 바뀌면 새 `gw_boot_id`·새 기록 파일로 다시 시작한다.
- 발급 전(로그인·고사실 확인 중·서버 준비 중)에 받은 관측은 기록·발행하지 않는다. 센서 상태 보고(heartbeat)는 발급과 무관하게 계속된다(별도 스레드).

| 창의 관측 전송 줄 | 뜻 |
|---|---|
| 관측 전송 켜짐 · `pr12-1a2b3c4d` | 브로커에 연결되어 보내는 중 |
| 관측 전송: 서버 준비 중 | 발급 API 가 없거나(404) 서버 설정·브로커가 준비되지 않음(503)·연결 실패. 5분마다 다시 시도 |
| 관측 전송: 권한이 없거나 서버 준비 중이에요 | 403 — 고사실 배정이 있는 감독관(PROCTOR·HALLWAY) 계정이 아니거나, 서버에 발급 API 가 아직 배포되지 않음(미등록 경로도 403). 구분할 수 없어 5분마다 다시 시도 |
| 관측 전송 꺼짐 · … | 받은 계정으로 브로커 연결이 안 됨(이유 표시). 줄은 기록 파일에 쌓이고 연결되면 이어서 보냄 |

**수동 모드 (실험실·로컬 전용)** — `sensor-agent.json` 의 `mqtt.host` 가 비어 있지 않으면 자동 발급을 하지 않고 이 값으로 보낸다(창에는 입력 칸이 없다. 파일을 직접 고친다).

| 설정(`mqtt`) | 뜻 |
|---|---|
| `host` · `port` · `tls` | 브로커 주소, 포트(기본 8883), TLS 사용(기본 켬). `host` 를 비우면 자동 발급 |
| `env` | `local` `dev` `prod` — 토픽 `signull/{env}/v1/gw/{gateway_id}/up·status` |
| `gateway_id` | 게이트웨이 ID(영문·숫자·`_`·`-` 1~32자, 예 `OBS-GW-1`). **브로커 사용자명으로도 쓴다**. 자동 발급 형식 `pr<숫자>-<8자리 hex>` 는 쓰지 않는다 |
| `username` | 비워 둔다. 비면 `gateway_id` 를 쓴다. 브로커 ACL 이 사용자명=게이트웨이 ID 만 허용하므로 다르면 켜지 않는다(창에 이유) |
| `password` | 브로커 비밀번호. **이 파일에만 평문 저장**되고 창·로그에 표시하지 않는다(접속 코드와 같은 주의) |
| `record_dir`(최상위) | 관측 원본 JSONL 폴더. 비면 `%APPDATA%\Signull\records` |

**동작 (공통)**
- 받은 데이터그램을 `make live` 기록과 같은 줄(`src` `dgram` 머리 정보 + `node` 메시지)로 바꿔 `<gw_boot_id>.jsonl` 에 덧붙인다. 첫 줄은 `src` `session`. 발행기를 시작할 때마다 새 파일.
- 0.25초마다(S15P31B104-237, 1 s → 0.25 s: 자리 확정 벽시계 지연 단축) 아직 확인 안 된 줄을 최대 2000줄(900 KiB 이하)씩 `up` 으로 보낸다(QoS 1). `seq` 는 PUBACK 을 받은 뒤에만 오르고, 끊기면 다시 연결해 같은 묶음부터 다시 보낸다.
- `status` 토픽: 연결되면 retained `online`, 비정상 종료 시 브로커가 Will `offline`, 창을 닫으면 `offline` 을 보내고 끊는다.
- 금지 키(`mac` `name` `ssid` `payload` 등, `Iot/tools/aiglass/schema.py`)나 MAC 형태 값이 든 줄은 기록·발행하지 않고 건수만 센다.
- 브로커가 없거나 느려도 서버 상태 보고(heartbeat)는 그대로 간다(기록·발행은 별도 스레드·큐).
- 기록 파일은 자동으로 지우지 않는다(보존 기간 미정). 실측 원본이므로 git·메신저에 올리지 않는다.

**확인(브로커가 있을 때, 수동)** — 예: `mosquitto_sub -h <브로커> -p 8883 --capath /etc/ssl/certs -u <확인용 계정> -P <비밀번호> -t 'signull/dev/v1/gw/+/status' -v`.
비밀번호는 명령 기록에 남지 않게 입력한다.
2026-11-13 로컬 mosquitto 2.0.22(dynamic security, TLS 끔)와 발급 API 흉내 서버로 자동 발급·30 s 갱신(비밀번호 변경으로 끊김 → 재연결, seq 이어짐·줄 유실 없음)·503 을 확인했다. 실제 서버·운영 브로커(TLS 8883)와 Windows 창 확인은 하지 않았다.

## 실측 수집 화면과 같이 쓰기 (S15P31B104-238)

분석(이 프로그램 → MQTT → 서버 분석기)을 그대로 돌리면서, 같은 데이터그램을 실험실 수집 화면에 넘겨 녹화·라벨(시행 시작/끝·자리·안경 상태)을 단다.

```
센서 C3 ─UDP 7777→ Signull 센서 연결(Windows) ─┬→ 기록 <gw_boot_id>.jsonl · MQTT 0.25 s 묶음 → 분석기(경보·자리 확정)
                                              └→ 복사(원본 그대로) 127.0.0.1:17777 → WSL make live PORT=udp:17777 (녹화·라벨)
```

**켜기 (한 번)** — WSL 저장소 루트에서 `python3 infra/sensor-forwarder/lab_collect.py mirror on` (설정 `mirror_to` 만 바꿈,
`status`·`off` 도 있음) → 센서 프로그램 창을 닫고 다시 켠다. 설치본이 이 기능 전이면 `install.ps1` 을 다시 실행한다.
**매번** — 센서 프로그램(창)을 켠 뒤, 실험실 저장소(`~/aiglass`, 지문 수집 패널이 있는 쪽)에서
`make live EXP=<실험> PORT=udp:17777` → http://127.0.0.1:8765/ 에서 [녹화 시작] → 지문 패널 [세션 시작]·[시행 시작]/[시행 끝].
`make net-relay` 는 켜지 않는다(7777 충돌). 수집 화면이 없어도 분석 경로는 그대로 돈다(복사 실패만 센다).

| 항목 | 동작 |
|---|---|
| 같은 데이터 | 설정한 센서(`nodes`)의 데이터그램을 **받은 바이트 그대로** 복사. 분석 경로(해석·기록 큐)에 넣은 **뒤** 보내므로 분석 지연은 늘지 않음(시험: 복사 1회 중앙 약 0.1 ms, 수신 루프 안 `send` 한 번) |
| 손실 | 복사는 루프백 UDP — 같은 노트북 안이라 유실은 드물지만 보장하지 않는다. `lab_collect.py compare` 가 두 파일의 (observer_id·boot_id·seq)를 맞춰 `mirror_delivery` 와 빠진 수를 낸다. WSL2 mirrored 루프백은 1472 B 넘는 UDP 를 버리는 것을 봤다(펌웨어 데이터그램은 ≤ 1400 B 라 해당 없음, 넘으면 요약 `1472 B 초과` 로 셈) |
| 중복 | 복사는 한 번만. 센서가 같은 seq 를 다시 보내면 두 쪽 모두 같은 중복을 받는다(`compare` 의 dups) |
| 수집 화면 명령 | 센서 설정은 이 프로그램이 한다(STOP·FILTER ALL·DETAIL OFF·NAMEPAT·START). 수집 화면이 보내는 명령은 **SYNC 만** 그 센서로 넘기고 나머지(STOP·DETAIL ON·SELFTEST 등)는 버린다. 그래서 수집 녹화도 DETAIL OFF 관측이다(분석기가 보는 것과 같음). 수집 화면 녹화의 `host_cmd` 줄은 보내려 한 기록일 뿐 센서에 가지 않은 것도 있다 |
| 시각 기준 | 수집 화면 녹화 `t_host_ms` = WSL 시계, 센서 프로그램 기록 = Windows 시계, 분석기 로그 `ts` = 서버 시계(UTC). 수집 화면 SYNC 답(sync 줄)은 복사본에만 남고 **분석 경로에서는 뺀다**(분석기가 WSL 시계 기준 sync 로 정렬하지 않게 — 분석기가 받는 줄은 복사를 켜기 전과 같음). 두 녹화의 시계 차는 같은 데이터그램 수신 시각 차의 중앙값으로 `lab_collect.py` 가 잰다 |

**측정** (수집 녹화 `<EXP>/live/<run>.jsonl`, 같은 시간대 센서 프로그램 기록 `%APPDATA%\Signull\records\<gw_boot_id>.jsonl`, 서버 분석기 로그):
```bash
python3 infra/sensor-forwarder/lab_collect.py compare --collect <수집 녹화> --agent <기록>        # 손실·중복·시계 차
python3 infra/sensor-forwarder/lab_collect.py latency --collect <수집 녹화> --agent <기록> --server <분석기 로그> \
    [--server-offset-ms <서버−노트북>] [--marker <상태>] [--json out.json]
```
- 시행 시작 = 지문 패널 `trial` start(자리·안경 상태 포함), 또는 `--marker` 로 고른 상태 표시. 취소한 시행은 뺀다.
- 시행마다 첫 경보(`alert` CREATED/ALERT_ACTIVE)·첫 자리 확정(`event_sent` CONFIRMED)까지 시간과 자리 일치. `alert_data_s` 는 경보 창 끝(게이트웨이 시계)
  기준이라 서버 시계와 무관하고, `*_wall_s` 는 서버 로그 시각 기준이라 서버−노트북 시계 차(`--server-offset-ms`, 모르면 0 — lab_check P9 는 1 s 단위)가 그대로 들어간다.
- 시행 밖(녹화 구간 안) 경보는 `outside_alerts`·`outside_alerts_per_hour` — 안경 없는 대조 세션이면 오경보 후보다.

## make live 를 쓰는 경우 (실험실, 서버 전용 키)

`make live` 가 이미 센서를 받고 있으면 `/health` 를 읽어 보내는 `forward.py` 를 쓴다.
```bash
read -rs CONTROL_SERVICE_TOKEN && export CONTROL_SERVICE_TOKEN
python3 infra/sensor-forwarder/forward.py --live http://127.0.0.1:8765 --service https://k15b104.p.ssafy.io:8443
```

서버 준비(1회): 서버 `.env` 의 `CONTROL_SERVICE_TOKEN`(32자 이상), 개발 DB 에 `infra/provision-dev-proctors.sql` → `infra/provision-lab-sensors.sql`.

## 저장된 기록 재생 (S15P31B104-77)

게이트웨이 JSONL 을 고치지 않고 `REPLAY` 묶음으로 다시 발행해 서버에 저장한다. 원본 파일 이름·줄 번호가 그대로 서버 저장 행의 키가 된다.
```bash
cd infra/sensor-forwarder
python3 replay_publish.py <기록>.jsonl --broker 127.0.0.1:1884 --env local --gateway-id REPLAY-OBS-GW-1
```
`--gateway-id` 는 원래 게이트웨이마다 `REPLAY-<원래 게이트웨이 ID>`. `--env` 는 `local`·`dev` 만 받는다(운영에는 재생을 넣지 않음).
절차·추적 예제: [docs/sensor-replay.md](../../docs/sensor-replay.md). 합성 예시 파일: `samples/replay-example.jsonl`(실측 아님).

테스트: `python3 -m unittest discover -s infra/sensor-forwarder`
