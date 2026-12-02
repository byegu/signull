# 개발자 사용법

센서 탐지 쪽(현장 게이트웨이·ESP32·기록 재생)을 먼저 다루고, 이어서 서버·웹 로컬 실행, 테스트, 배포·로그를 정리합니다. 자세한 내용은 각 절의 원본 문서를 따릅니다. 비밀값(토큰·비밀번호·접속 코드·`.env` 값)은 문서·명령 기록·메신저에 남기지 않습니다.

## 0. 준비물

| 대상 | 필요한 것 | 근거 |
|---|---|---|
| 현장 노트북 프로그램 | Windows, Python 3(tkinter 포함, python.org 설치본) | `infra/sensor-forwarder/install.ps1` |
| ESP32 펌웨어·실험실 도구 | WSL2 Ubuntu, Python 3.10 이상, `make`, `gcc`, ESP-IDF v5.5, Windows의 usbipd-win | [`Iot/README.md`](../../Iot/README.md) |
| 백엔드 | Java 21, Docker Desktop(실행 상태) | [`docs/backend-bootstrap.md`](../backend-bootstrap.md) |
| 프런트엔드 | Node 22.15 이상 | `frontend/package.json` `engines` |
| 안경 분석기 | Python 3.10(`ai/ble-detect`가 `>=3.10,<3.11`), 또는 Docker | `.gitlab-ci.yml` `glasses-pipeline-test` |
| layout-api | Python 3.12 이상, NVIDIA GPU 권장 | [`ai/layout-api/README.md`](../../ai/layout-api/README.md) |

## 1. 센서 탐지 쪽 실행

### 1-1. 현장 게이트웨이: "Signull 센서 연결" 프로그램 (Windows 노트북)

감독관 노트북에서 돌며 ESP32-C3 센서의 UDP 데이터그램을 받아, 센서 상태는 HTTPS로 서비스 서버에 보고하고 관측은 MQTT로 브로커에 보냅니다. 표준 라이브러리만 씁니다. 원본: [`infra/sensor-forwarder/README.md`](../../infra/sensor-forwarder/README.md).

**설치(노트북마다 1회)**

1. 감독관이 웹 "센서 연결" 화면(`/setup/sensors`)에서 노트북 프로그램(`signull-sensor.zip`)을 받습니다. zip은 FE 빌드 때 `frontend/sensor-agent-zip.ts`가 `infra/sensor-forwarder/` 파일로 만듭니다.
2. 압축을 풀고 `install.cmd`를 더블클릭합니다. SmartScreen 경고가 뜨면 "추가 정보 → 실행"을 고릅니다.
3. 저장소가 있으면 직접 설치해도 됩니다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File infra\sensor-forwarder\install.ps1
   ```

4. 설치 스크립트가 프로그램을 `%LOCALAPPDATA%\Signull\sensor-agent`에 복사하고 바탕화면에 "Signull 센서 연결" 아이콘을 만듭니다.

**매번**

1. 노트북을 인터넷에 연결하고 모바일 핫스팟(센서에 저장된 이름, 2.4 GHz)을 켭니다.
2. 아이콘을 더블클릭합니다. 처음에는 서버 주소(기본 `https://k15b104.p.ssafy.io:8443`)와 웹 로그인과 같은 이름·개인 접속 코드를 넣습니다. Windows 방화벽 창이 뜨면 허용합니다.
3. 센서 전원을 켭니다. 프로그램이 UDP 7777에서 센서를 받고, 처음 보이는 센서에 `STOP · FILTER ALL · DETAIL OFF · NAMEPAT … · START`를 보냅니다.
4. 웹 "센서 연결" 화면에서 연결 상태를 확인합니다. 끝나면 창을 닫습니다(센서 STOP, 서버에 OFFLINE 보고).

| 항목 | 값 |
|---|---|
| 설정 파일 | `%APPDATA%\Signull\sensor-agent.json` (접속 코드가 평문 저장됨. 공용 Windows 계정 노트북에서는 쓰지 않음) |
| 운영 로그 | `%APPDATA%\Signull\logs\sensor-agent.log` (창의 "로그 폴더 열기") |
| 관측 원본 | `%APPDATA%\Signull\records\<gw_boot_id>.jsonl` (자동 삭제 없음, git·메신저에 올리지 않음) |
| 다루는 센서 | 서버의 그 고사실 "사용" 센서 목록(`GET /api/v1/sensors?roomId=`)을 10초마다 받아 따름 |
| 브로커 계정 | 로그인·고사실 선택 뒤 `POST /api/v1/rooms/{roomId}/sensor-gateway-credentials`로 자동 발급. 비밀번호는 메모리에만 둠 |

- 같은 UDP 포트를 쓰므로 `make live`·`make net-relay`와 동시에 켜지 않습니다.
- 이 프로그램은 ESP32-C5 → `node_gw` → USB 경로를 받지 않습니다. 그 경로는 1-3의 `make live`만 받습니다.
- 연결 판정값(3 s 연결됨, 10 s 응답 지연)은 실측 전 시작값입니다.
- 감독관 확인 단축키(숫자 키 → 자리 확정 사건)와 오류 표시별 확인 방법은 원본 README를 봅니다.

### 1-2. ESP32 보드 굽기·연결

`Iot/`는 실험실 저장소에서 `make export-iot`로 내보낸 폴더입니다. 여기서 고친 내용은 다음 내보내기 때 덮이므로 원본 담당자에게 알립니다. 원본: [`Iot/README.md`](../../Iot/README.md), 당일 순서 [`Iot/docs/planning/lab_day_setup.md`](../../Iot/docs/planning/lab_day_setup.md).

```bash
cd Iot
make check          # 폴더·파이썬·보드 도구 점검
make setup-idf      # ESP-IDF v5.5.6 설치 확인(~/esp/esp-idf)
make fw-build       # ROLE=c3|c5|gw|all (기본 all)
make usb-attach     # 보드를 WSL 에 붙임(usbipd). 처음이면 관리자 bind 명령을 안내
```

| 보드 | 명령 | 결과 |
|---|---|---|
| ESP32-C3 BLE 센서 | `make board-setup EXP=<실험> PORT=/dev/ttyACM0 ROLE=c3 SSID=<핫스팟 이름> HOST=192.168.137.1` (비밀번호는 입력창) | 굽기 → ID(`OBS-B0n`) 저장 → 실험 키 → Wi-Fi UDP 업링크 |
| ESP32-C5 Wi-Fi 센서 | `make board-setup EXP=<실험> PORT=/dev/ttyACM0 ROLE=c5` | ID `OBS-W0n`, 실험 키 |
| ESP32-C5 게이트웨이 | `make board-setup EXP=<실험> PORT=/dev/ttyACM0 ROLE=gw` | ID `OBS-GW-1` |
| 기준 비컨 | `make board-setup EXP=<실험> PORT=/dev/ttyACM0 ROLE=beacon` | ID `REF-BEACON` |

- 보드 확인: `make board-id PORT=/dev/ttyACM0`. 핫스팟: `make hotspot`(`OFF=1` 끄기).
- `192.168.137.1`은 Windows 모바일 핫스팟의 노트북 주소입니다. 현장 프로그램은 이 주소의 UDP 7777에서 받습니다.
- 펌웨어 명령 프로토콜과 보드별 검증 상태는 [`Iot/firmware/README.md`](../../Iot/firmware/README.md)에 있습니다. 실기 확인이 남은 항목이 있으니 표의 "미확인"을 함께 봅니다.
- 커밋 전 `make privacy-check`로 제3자 기기 토큰이 든 파일이 없는지 확인합니다.

### 1-3. 실험실 수집(`make live`)

실험·위치 추정 실측용입니다. 브라우저 화면 `http://127.0.0.1:8765/`에서 실시간 관측을 보고 녹화합니다.

```bash
# Windows 창에서 계속: 핫스팟(192.168.137.1:7777) → WSL 중계
make net-relay UDP=1
# WSL: C3 센서들(UDP), C5 게이트웨이를 같이 받을 때는 PORT=/dev/ttyACM0,udp:17777 ID=-,- CH=<채널>
make live EXP=<실험> PORT=udp:17777
```

실험실 당일 점검·자동 판정은 [`docs/lab-run-checklist.md`](../lab-run-checklist.md)(`infra/sensor-forwarder/lab_check.py`)를 봅니다.

### 1-4. 저장된 기록 재생

현장 게이트웨이가 남긴 JSONL을 고치지 않고 `REPLAY` 묶음으로 다시 발행해 실장비와 같은 경로로 저장합니다. 원본: [`docs/sensor-replay.md`](../sensor-replay.md).

```bash
cd infra/sensor-forwarder
# 로컬 브로커(2-1)와 sensor-bridge(2-3)가 떠 있을 때
python3 replay_publish.py <기록>.jsonl --broker 127.0.0.1:1884 --env local --gateway-id REPLAY-OBS-GW-1
```

- `--gateway-id`는 `REPLAY-<원래 게이트웨이 ID>`로 둡니다. `--env`는 `local`·`dev`만 받습니다(운영에는 재생을 넣지 않음).
- 개발 서버 브로커(TLS 8883)로 보낼 때는 같은 이름의 브로커 계정이 필요하고, 비밀번호는 `MQTT_PASS` 환경변수로만 줍니다.
- 합성 예시: `infra/sensor-forwarder/samples/replay-example.jsonl`(실측 아님).
- 실시간 화면 점검만 할 때는 `Iot`의 `make live SOURCE=replay FILE=…`를 씁니다(시각을 다시 찍음).

## 2. 서버·웹 로컬 실행

### 2-1. DB·브로커

저장소 루트에서 실행합니다.

```powershell
docker compose -f infra/compose.local.yml up -d --wait
```

| 서비스 | 호스트 주소 | 비고 |
|---|---|---|
| PostgreSQL 16 | `127.0.0.1:5433/signull` | 개발 전용 계정은 [`docs/backend-bootstrap.md`](../backend-bootstrap.md) 1절 |
| Mosquitto 2 | `127.0.0.1:1884` | 로컬 전용 익명 연결 |

포트가 겹치면 `SIGNULL_DB_PORT`·`SIGNULL_MQTT_PORT`로 바꿉니다.

### 2-2. 백엔드(service-api)

```powershell
cd backend
.\gradlew.bat bootRun --args='--spring.profiles.active=dev'
# 확인
Invoke-RestMethod http://localhost:8080/actuator/health
```

- `dev` 프로필에서만 개발 seed(`db/devmigration/R__development_seed.sql`)가 들어갑니다. 기관 계정과 로그인은 [`docs/organization-auth.md`](../organization-auth.md)를 봅니다.
- 내부 API(sensor-bridge·분석기 콜백)를 쓰려면 `CONTROL_SERVICE_TOKEN`(32자 이상)을 환경변수로 줍니다. 값은 각자 만들고 저장소에 넣지 않습니다. 이름 목록은 루트 `.env.example`.

### 2-3. sensor-bridge (MQTT → REST 중계)

```bash
cd infra/sensor-bridge
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
SIGNULL_ENV=local MQTT_HOST=127.0.0.1 MQTT_PORT=1884 MQTT_USERNAME= \
SERVICE_BASE_URL=http://127.0.0.1:8080 CONTROL_SERVICE_TOKEN=... .venv/bin/python bridge.py
```

설정 전체: [`infra/sensor-bridge/README.md`](../../infra/sensor-bridge/README.md).

### 2-4. 안경 분석기(glasses-analyzer)

로컬 확인용 블록이 `infra/compose.local.yml`에 있고 기본으로 뜨지 않습니다.

```bash
docker compose -f infra/compose.local.yml --profile glasses up --build glasses-analyzer
```

| 환경변수 | 뜻 |
|---|---|
| `GLASSPIPE_LOCAL_BUNDLES` | 모델·맵 번들이 있는 저장소 밖 경로(기본 `/tmp/signull-glasses-bundles`). 번들은 커밋하지 않음 |
| `GLASSPIPE_DETECT_BUNDLE_ID` · `GLASSPIPE_DETECT_BUNDLE_SHA256` | 쓸 탐지 번들과 manifest sha256 |
| `GLASSPIPE_LOCAL_API_BASE_URL` · `GLASSPIPE_LOCAL_API_TOKEN` | 호스트 bootRun 주소(기본 `http://host.docker.internal:8080`)와 그 API의 `CONTROL_SERVICE_TOKEN` |
| `GLASSPIPE_ALLOW_DEV_DETECTOR` | 개발용 대체 탐지기 허용(기본 false) |

- 진입점은 `python -m glasspipe`이고 설정은 모두 `GLASSPIPE_*` 환경변수로 받습니다. 설정 오류면 종료 코드 2입니다.
- 번들 준비·서버 운영·시연 모드: [`infra/glasses-analyzer/README.md`](../../infra/glasses-analyzer/README.md). 설계: [`docs/glasses-pipeline/`](../glasses-pipeline/00-decisions.md).
- 로컬에서 쓸 번들을 어디서 받는지는 문서에 정해져 있지 않습니다(확인 필요, 분석기 담당자에게 문의).

### 2-5. 프런트엔드

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

기본은 목업 API입니다. 목업 계정은 [`frontend/README.md`](../../frontend/README.md)를 봅니다. 서버에 붙일 때는 `frontend/.env.local`에 다음을 둡니다(예시: `frontend/.env.example`).

| 이름 | 뜻 |
|---|---|
| `VITE_USE_MOCK` | `false`면 서버(service-api)만 씀. 서버에 없는 기능은 501 |
| `VITE_SERVICE_API` | `true`면 로그인 화면에 "시험장 본부·기관" 탭이 생기고 `/api/v1`과 통신 |
| `SERVICE_API_PROXY` | 개발 서버 프록시 대상(기본 `http://127.0.0.1:8080`). Windows에서 BE를 `::1`에 띄웠으면 `http://[::1]:8080` |
| `VITE_LAYOUT_API` | layout-api 주소. 개발 모드 기본 `http://127.0.0.1:8100/api`, 배포 빌드는 CI가 `/layout/api`로 넣음 |

### 2-6. layout-api (고사실 영상·사진 분석)

```powershell
cd ai/layout-api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn server:app --host 127.0.0.1 --port 8100
```

SAM 3 가중치(`python fetch_sam3.py`, Hugging Face 승인 필요), MapAnything 설치, GPU 메모리 설정은 [`ai/layout-api/README.md`](../../ai/layout-api/README.md)를 따릅니다. 서버와 연결하는 GPU PC 구성(Tailscale, 작업 스케줄러 `infra/layout-api-task.ps1`)은 [`docs/infra-setup.md`](../infra-setup.md) 10장입니다.

## 3. 테스트

| 모듈 | 명령 | 비고 |
|---|---|---|
| backend | `cd backend; .\gradlew.bat check bootJar` | Docker가 필요한 PostgreSQL 통합 테스트 포함. CI는 `clean check jacocoTestReport bootJar javadoc` |
| frontend | `npm run lint`, `npm run typecheck`, `npm test`, `npm run build` | CI는 `npm run coverage` |
| sensor-forwarder | `python3 -m unittest discover -s infra/sensor-forwarder` | 표준 라이브러리만 |
| sensor-bridge | `cd infra/sensor-bridge && .venv/bin/python -m unittest -v` | 브로커 없이 |
| glasses-pipeline | `PYTHONPATH=ai/glasses-pipeline:ai/ble-detect python -m pytest ai/glasses-pipeline/tests` | Python 3.10, `ai/glasses-pipeline/requirements.txt` + pytest. CI는 Docker `python:3.10.21-bookworm`에서 실행 |
| ble-detect | `cd ai/ble-detect && make test` | |
| layout-api | `.\.venv\Scripts\python -m pytest -q test_markers.py test_video.py`, `python test_synthetic.py`, `python test_desk_fit.py` | 폴더 전체 `pytest`는 수집 단계에서 멈춤 |
| Iot | `cd Iot && make test` | 합성 예시 데이터를 자동 생성 |

건너뛴 테스트는 통과로 보고하지 않습니다.

## 4. CI·배포

| 단계 | 동작 |
|---|---|
| MR | `backend-test`, `frontend-test`, `worker-test`와 자동 리뷰(`review`, 실패해도 MR을 막지 않음)가 돕니다. `sensor-bridge-test`·`glasses-pipeline-test`는 해당 경로가 바뀔 때만 돕니다. `deploy-dev`는 버튼으로 수동 실행할 수 있습니다 |
| `develop`·`master` 푸시 | MR과 같은 테스트를 다시 돌립니다. 배포 잡은 `backend-test`가 만든 jar를 받아 실행합니다 |
| `develop` 머지 | `deploy-dev` → 개발 서버 `https://k15b104.p.ssafy.io:8443` (API `127.0.0.1:8081`) |
| `master` 머지 | `deploy-prod` → 운영 서버 `https://k15b104.p.ssafy.io` (API `127.0.0.1:8080`) |

- 러너가 배포 대상 EC2 안에서 돌고, `infra/deploy.sh <dev|prod>`가 jar·웹 파일·Compose 파일을 `/srv/signull/<env>/`로 복사해 `docker compose`로 띄웁니다. 비밀값은 그 폴더의 `.env`에만 있습니다.
- 헬스체크가 실패하면 `deploy.sh`가 직전 jar(`app.jar.prev`)로 되돌리고 파이프라인은 실패로 끝납니다. Flyway 스키마는 되돌아가지 않습니다.
- 서버 1회 설정, 운영 첫 기관 계정 만들기, 운영 배포 상태: [`docs/infra-setup.md`](../infra-setup.md) 8~9장.

## 5. 로그 보기

**서버**(EC2, 배포 폴더에서)

배포 폴더는 러너 계정(`gitlab-runner`) 소유라, 실제 서버에서는 명령 앞에 `sudo -u gitlab-runner`를 붙입니다(예: `sudo -u gitlab-runner docker compose ps`).

```bash
cd /srv/signull/<env>          # dev 또는 prod
docker compose ps
docker compose logs -f --since 10m api
docker compose logs -f --since 10m sensor-bridge
docker compose logs --tail=100 -f glasses-analyzer
docker compose logs -f --since 10m mosquitto
```

- 현장 노트북 로그와 맞춰 볼 때는 `gateway_id`·`gw_boot_id`·`seq`를 기준으로 봅니다. 필터 예시는 [`infra/sensor-forwarder/README.md`](../../infra/sensor-forwarder/README.md) "운영 로그"에 있습니다.
- 분석기 상태: `/healthz`·`/readyz`·`/status`(컨테이너 안 8090). 확인 명령은 [`infra/glasses-analyzer/README.md`](../../infra/glasses-analyzer/README.md) "상태 확인·로그".
- 분석기를 다시 띄울 때는 profile이 필요합니다: `COMPOSE_PROFILES=mqtt,glasses docker compose up -d --no-deps glasses-analyzer`.
- nginx는 Compose 밖 EC2 호스트에서 돕니다. 설정 원본은 `infra/nginx/signull.conf`입니다.

**현장 노트북**: `%APPDATA%\Signull\logs\sensor-agent.log`.

**GPU PC(layout-api)**: `ai\layout-api\out\layout-api.log`(작업 스케줄러로 띄운 경우).
