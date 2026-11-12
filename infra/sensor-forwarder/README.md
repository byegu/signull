# Signull 센서 연결 (현장 노트북, S15P31B104-197)

센서 OBS-B01~B04 의 연결 상태를 노트북에서 받아 서비스 서버로 보낸다. 감독관은 웹 화면(시험 준비 → 03 센서 연결)에서 확인한다.
계약: [`docs/sensor-heartbeat-api.md`](../../docs/sensor-heartbeat-api.md). Python 3 표준 라이브러리만 쓴다.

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
- 데이터그램 머리말(observer_id·boot_id·seq)만 읽는다. BLE 관측 내용은 해석·저장·출력하지 않는다.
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

## make live 를 쓰는 경우 (실험실, 서버 전용 키)

`make live` 가 이미 센서를 받고 있으면 `/health` 를 읽어 보내는 `forward.py` 를 쓴다.
```bash
read -rs CONTROL_SERVICE_TOKEN && export CONTROL_SERVICE_TOKEN
python3 infra/sensor-forwarder/forward.py --live http://127.0.0.1:8765 --service https://k15b104.p.ssafy.io:8443
```

서버 준비(1회): 서버 `.env` 의 `CONTROL_SERVICE_TOKEN`(32자 이상), 개발 DB 에 `infra/provision-dev-proctors.sql` → `infra/provision-lab-sensors.sql`.

테스트: `python3 -m unittest discover -s infra/sensor-forwarder`
