# Signull 센서 연결 (현장 노트북, S15P31B104-197)

센서 OBS-B01~B04 의 연결 상태를 노트북에서 받아 서비스 서버로 보낸다. 감독관은 웹 화면(시험 준비 → 03 센서 연결)에서 확인한다.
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
- 상태 판정은 데이터그램 머리말(observer_id·boot_id·seq)만 읽는다. BLE 관측 내용은 아래 **관측 전송(MQTT)** 을 켰을 때만 해석·기록·발행하고, 화면·로그에는 출력하지 않는다.
- 센서가 처음 보이거나 재부팅하면 `STOP · FILTER ALL · DETAIL OFF · START` 를 보낸다(실험실 live 와 같은 설정, ID·키·Wi-Fi 는 보드 저장값).
  UDP 명령 유실에 대비해 `START` 만 10 s 마다 다시 보낸다(펌웨어는 이미 시작이면 ack 만 함).
- 설정한 센서 ID(기본 OBS-B01~B04)만 다룬다. 데이터그램에는 인증이 없어 같은 핫스팟 기기가 ID 를 흉내 낼 수 있다 — 현장 핫스팟을 신뢰하는 전제이며, 센서당 설정 전송은 2 s 간격·한 번에 하나로 제한한다.
- 경과 시간은 단조 시계로 재서 노트북 시각 보정에 흔들리지 않는다. 창을 닫으면 보고를 먼저 멈춘 뒤 OFFLINE 을 보내 늦은 ONLINE 이 덮어쓰지 않게 한다.
- 마지막 수신 후 3 s 이하 연결됨, 10 s 이하 응답 지연, 그 밖 확인 필요 (실험실 **실측 전 시작값**, G-28 미결정. `sensor-agent.json` 의 `stale_s`·`offline_s`).
- 같은 포트를 쓰므로 **net-relay·make live 와 동시에 켜지 않는다.** 위치 추정 실험을 할 때는 이 창을 닫고 기존 방식으로.

**문제 해결**
| 창 표시 | 확인 |
|---|---|
| 이름 또는 접속 코드가 맞지 않아요 | "로그인 정보 다시 입력" — 웹 로그인에 쓰는 값. 만료됐으면 새 코드 |
| 배정된 고사실이 없어요 | 기관에서 감독관 고사실 배정 확인 |
| 이 고사실에 없는 센서 | 개발 DB 에 `psql -v room='<고사실 이름>' -f infra/provision-lab-sensors.sql` 실행 후 그 고사실 감독관으로 로그인 |
| 포트를 열 수 없어요 | win_relay·net-relay·make live 끄기 (작업 관리자에서 python.exe 확인) |
| 모두 신호 없음 | 핫스팟 켜짐·센서 전원·방화벽 허용(개인/공용) |

## 관측 전송 (MQTT, S15P31B104-110) — 설정했을 때만

센서 관측(데이터그램 본문)을 108 계약 초안([`docs/sensor-mqtt-contract.md`](../../docs/sensor-mqtt-contract.md), MR !101)의 게이트웨이 원본 묶음으로 MQTT 브로커에 보낸다.
**기본은 꺼짐**이고, 꺼져 있으면 `mqtt_lite.py`·`net_decode.py`·`gateway_publish.py` 를 불러오지 않아 지금과 똑같이 동작한다.
토픽·페이로드·브로커 설정은 팀 확인 전 **제안**이다(J-1·J-3·J-5·J-6).

**켜기** — 창의 **관측 전송 설정**에서 운영팀이 알려 준 값을 넣고 저장한 뒤 창을 닫고 다시 연다.

| 설정(`sensor-agent.json` 의 `mqtt`) | 뜻 |
|---|---|
| `host` · `port` · `tls` | 브로커 주소, 포트(기본 8883), TLS 사용(기본 켬). `host` 를 비우면 꺼짐 |
| `env` | `local` `dev` `prod` — 토픽 `signull/{env}/v1/gw/{gateway_id}/up·status` |
| `gateway_id` | 이 노트북의 게이트웨이 ID(영문·숫자·`_`·`-` 1~32자, 예 `OBS-GW-1`). **브로커 사용자명으로도 쓴다** |
| `username` | 비워 둔다(기본). 비면 `gateway_id` 를 사용자명으로 쓴다. 브로커 ACL 이 `signull/+/v1/gw/%u/up·status`(사용자명=게이트웨이 ID)만 허용하므로, 값을 넣었는데 `gateway_id` 와 다르면 설정 오류로 보고 관측 전송을 켜지 않는다(창에 이유 표시). 설정 창에는 입력란이 없고 저장하면 비운다 |
| `password` | 게이트웨이별 브로커 비밀번호. **이 파일에만 평문 저장**되고 창·로그에 표시하지 않는다(접속 코드와 같은 주의) |
| `record_dir`(최상위) | 관측 원본 JSONL 폴더. 비면 `%APPDATA%\Signull\records` |

**동작**
- 받은 데이터그램을 `make live` 기록과 같은 줄(`src` `dgram` 머리 정보 + `node` 메시지)로 바꿔 `<gw_boot_id>.jsonl` 에 덧붙인다. 첫 줄은 `src` `session`. 프로그램을 열 때마다 새 파일.
- 1초마다 아직 확인 안 된 줄을 최대 2000줄(900 KiB 이하)씩 `up` 으로 보낸다(QoS 1). `seq` 는 PUBACK 을 받은 뒤에만 오르고, 끊기면 다시 연결해 같은 묶음부터 다시 보낸다.
- `status` 토픽: 연결되면 retained `online`, 비정상 종료 시 브로커가 Will `offline`, 창을 닫으면 `offline` 을 보내고 끊는다.
- 금지 키(`mac` `name` `ssid` `payload` 등, `Iot/tools/aiglass/schema.py`)나 MAC 형태 값이 든 줄은 기록·발행하지 않고 건수만 센다.
- 브로커가 없거나 느려도 서버 상태 보고(heartbeat)는 그대로 간다(기록·발행은 별도 스레드·큐). 그동안 줄은 파일에 쌓이고 다시 연결되면 이어서 보낸다.
- 기록 파일은 자동으로 지우지 않는다(보존 기간 미정). 실측 원본이므로 git·메신저에 올리지 않는다.

**확인(브로커가 있을 때, 수동)** — 예: `mosquitto_sub -h <브로커> -p 8883 --capath /etc/ssl/certs -u <확인용 계정> -P <비밀번호> -t 'signull/dev/v1/gw/+/status' -v`.
비밀번호는 명령 기록에 남지 않게 입력한다. 2026-11-13 기준 실제 브로커·실기 확인은 하지 않았다(가짜 브로커 테스트만).

**설치본 주의** — 웹 zip 에는 세 파일이 들어가지만 `install.ps1` 의 복사 목록에는 아직 없다(197 아이콘 MR 병합 뒤 추가 예정). 그 전에는 설치본에서 관측 전송을 켜도 "관측 전송을 시작하지 못했어요"만 나오고 상태 보고는 그대로 동작한다.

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
