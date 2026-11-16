# BLE 안경 탐지 서비스 배포·운영 설계 (P2)

- 작성일: 2026-11-16 · 관련 이슈: S15P31B104-213 · branch `feature/S15P31B104-213-ble-detect-compare` (기준 HEAD `52c3ca5`)
- 상태: **설계 제안**. 서버 설정·코드는 바꾸지 않았습니다. 팀 확인 전 확정값이 아닙니다.
- 기준 문서: [`../glasses-detection-pipeline.md`](../glasses-detection-pipeline.md). 기능·계약은 P1 [`01-pipeline-design.md`](01-pipeline-design.md)(작성 중)가 정하고, 이 문서는 그 서비스를 **어디서·어떻게 띄우고 지키는지**만 다룹니다. P1과 겹치는 항목(입력 해석·출력 계약)은 "P1 결정"으로 표시합니다.

표기: **[코드]** 저장소 파일을 읽어 확인 · **[문서]** 저장소 문서에 적힌 서버 상태(이번에 서버에서 재확인하지 않음) · **[미확인]** 근거 없음 · **[제안]** 이 문서의 제안.

---

## 1. 서버·런타임·포트·기존 서비스 현황

### 1.1 이번에 서버에서 직접 확인한 것

**없음.** 로컬 `~/.ssh/config`에는 GPU 장비(`gpu`, 배포 대상 아님)만 있고 배포 EC2(`k15b104.p.ssafy.io`)용 항목이 없습니다. 문서의 접속 방법은 `K15B104T.pem` 키 파일을 직접 지정하는 방식이라 지시 범위(비밀번호 없이 이미 설정된 접속) 밖으로 보고 **접속을 시도하지 않았습니다.** 아래 서버 값은 모두 문서 기준이며 I5 착수 전에 읽기 전용으로 다시 확인해야 합니다(§9 B-1).

### 1.2 문서·코드상 정보

| 항목 | 값 | 근거 |
|---|---|---|
| 서버 | AWS EC2 **t3.xlarge 1대**(문서상 GPU 없음). 4 vCPU·16 GiB는 인스턴스 타입 사양이고 실측은 아님. t3는 **CPU 크레딧 버스트형** | [문서] `docs/infra-setup.md` §10 |
| OS·사용자 | Ubuntu(`ubuntu@`), Docker + `docker-compose-v2`, nginx, certbot | [문서] §9 |
| 환경 | **dev·prod가 같은 EC2**. `/srv/signull/{dev,prod}/`, Compose 프로젝트 `signull-dev`·`signull-prod` | [문서] §9, [코드] `infra/deploy.sh` |
| CI/CD | GitLab 러너 `ec2-shell`이 **같은 EC2에서** shell executor로 동작. 레지스트리·scp 없음. Gradle 빌드와 Testcontainers PostgreSQL도 이 서버에서 돌아감 | [코드] `.gitlab-ci.yml`, [문서] §8·§9 |
| 러너 호스트 Python | `python3`, `python3-venv`는 있음(2026-11-13). 버전 미기록 | [문서] §8 |
| 디스크·실제 메모리 여유·Docker 로그 드라이버 설정(`daemon.json`) | — | **[미확인]** |

### 1.3 포트

| 포트 | 바인드 | 용도 | 근거 |
|---|---|---|---|
| 80 / 443 / 8443 | 0.0.0.0 | nginx (prod / dev) | [코드] `infra/nginx/signull.conf` |
| 8080 / 8081 | 127.0.0.1 | api prod / dev | [문서] §9 |
| 8787 | 127.0.0.1 | GitLab→Mattermost 중계기 `relay.service` | [코드] nginx |
| 8883 | 0.0.0.0 (`DOCKER-USER`로 제한) | mosquitto TLS (dev 전용) | [코드] `compose.server.yml`, [문서] §11 |
| 1883 | Compose 내부망만 | mosquitto 평문 (sensor-bridge, api 계정 관리) | [코드] `mosquitto.server.conf` |
| 5432 | Compose 내부망만 | postgres | [코드] |
| (원격) 8100 | Tailscale | GPU 장비 `ai/layout-api`. EC2에서 돌지 않음 | [문서] §10 |

### 1.4 기존 서비스 (2026-11-13 dev 기준, [문서] §11·§12)

`signull-dev`: postgres, api(`eclipse-temurin:21-jre` + 바인드 jar), mosquitto(profile `mqtt`), sensor-bridge(profile `sensor-bridge`, `python:3.12-slim` + 시작 시 pip). **prod는 브로커가 꺼져 있습니다**(`MQTT_ENABLED` 없음). 그래서 탐지 서비스도 처음에는 **dev에서만** 띄울 수 있습니다. 게이트웨이가 실제로 발행해 본 적은 아직 없습니다(문서상 중계기 계수 비어 있음).

---

## 2. 수집 장치 → 서버 연결 경로 (현재 코드)

클라우드 EC2는 수신기(C3)나 USB 장치에 **직접 닿지 않습니다.** 서버가 받을 수 있는 입력은 현장 노트북(게이트웨이)이 MQTT로 올린 묶음뿐입니다.

```
ESP32-C3 수신기 (OBS-B01~B04, 펌웨어 node_ble NET_UPLINK)
   │ 노트북 모바일 핫스팟 Wi-Fi, UDP 7777, 1 s 이진 묶음, 인증 없음
   ▼
현장 Windows 노트북  infra/sensor-forwarder/signull_sensor.pyw
   ├─ heartbeat: HTTPS PUT /api/v1/rooms/{roomId}/sensor-heartbeats  (별도 경로)
   ├─ net_decode.py: 데이터그램 → make live와 같은 JSONL 줄(src=dgram/node, msg.type=obs/hb…)
   ├─ 로컬 <gw_boot_id>.jsonl에 먼저 기록 (MAC·이름 등 금지 키는 기록·발행 안 함)
   └─ gateway_publish.py: 1 s마다 ≤2000줄/900 KiB → MQTT 5, TLS 8883, QoS 1
        계정: 로그인 뒤 POST /api/v1/rooms/{roomId}/sensor-gateway-credentials로 자동 발급(pr<id>-<8hex>)
   ▼  signull/{env}/v1/gw/{gatewayId}/up  (+ status retained/Will)
EC2 mosquitto (signull-dev, 8883 외부 / 1883 내부)
   ▼  1883, 계정 sensor-bridge (ACL: up·status read)
sensor-bridge ── PUT /internal/v1/sensor-batches (Bearer CONTROL_SERVICE_TOKEN) ──▶ api ──▶ sensor_ingest_*
```

근거: [코드] `infra/sensor-forwarder/README.md`·`gateway_publish.py`, `infra/mosquitto/*`, `infra/sensor-bridge/README.md`, `docs/sensor-mqtt-contract.md` §1~§7.
대안 경로(USB 직결 `node_gw`, 실험실 `make live` + `mqtt_out.py`)도 같은 `up` 형식으로 들어옵니다.

탐지 서비스와 관련된 사실:
- `up.items`는 게이트웨이 JSONL 줄 그대로이고, `ai/ble-detect`의 `live` 입력(`make live` JSONL)과 **같은 줄 형식**입니다([코드] `bledetect/cli.py` `live --source udp|tcp|stdin`, `stream.py`). 따라서 같은 특징기 경로를 재사용할 수 있습니다. 실제 필드 호환(예: `t_aligned_ms` 계산, 수신기 칩 정보)은 **P1 결정**입니다.
- 센서 측정 시각은 `t_dev_ms`(부팅 후 ms)이고 서버는 시각 보정을 하지 않습니다. 탐지 서비스가 정렬해야 합니다(P1).
- 게이트웨이 장애 시 로컬 파일에서 이어 보내므로 **늦게 도착한 오래된 묶음**이 올 수 있습니다. 실시간 판정에서 버릴 기준이 필요합니다(§3.3).

---

## 3. 프로세스 경계와 서비스 구성

### 3.1 결정 제안: `compose.server.yml`에 서비스 `ble-detect` 1개 추가

| 항목 | 제안 |
|---|---|
| 형태 | 상시 실행 Python 프로세스 1개(컨테이너 1개). 새 플랫폼(K8s, 별도 큐, Prometheus 등) 도입 없음 |
| Compose | 기존 `signull-<env>` 프로젝트에 profile **`ble-detect`**로 추가. 브로커와 같은 프로젝트·네트워크여야 `mosquitto:1883`, `api:8080`에 닿음 |
| 켜는 조건 | `deploy.sh`가 **브로커가 켜진 배포**이고 `.env`·모델 번들이 갖춰졌을 때만 profile 추가(sensor-bridge와 같은 방식). 빠지면 경고만, API 배포는 막지 않음 |
| 이미지 | **전용 이미지를 서버에서 로컬 빌드**(`docker compose build`, 레지스트리 없음). 이유: LightGBM 리눅스 휠은 `libgomp1`이 필요한데 `python:*-slim`에 없고, sensor-bridge처럼 시작할 때마다 numpy·pandas·pyarrow·lightgbm(수백 MB)을 받으면 재시작마다 느리고 외부망에 의존함. 베이스 `python:3.10-slim`(pyproject `>=3.10,<3.11`) + `apt-get install libgomp1` + **런타임 전용** 고정 의존성 |
| 런타임 의존성 | `requirements.runtime.txt`(신규, I4): numpy·pandas·pyarrow·lightgbm·pyyaml·psutil + MQTT 클라이언트(paho-mqtt 2.1.0, sensor-bridge와 같은 판). **torch·pytest·scikit-learn 제외**(LightGBM 실시간 경로에서 import하지 않음 [코드]; sklearn은 학습 지표에서만 지연 import). 버전은 `requirements.lock.txt`와 같게 |
| 사용자 | 비루트(`65534` 또는 이미지 안 전용 uid), 루트 FS 읽기 전용 가능하면 `read_only: true` + `tmpfs: /tmp` |

### 3.2 입력 후보

| 안 | 내용 | 판단 |
|---|---|---|
| **A. MQTT 직접 구독 (권장)** | 새 브로커 계정 `ble-detect`로 `signull/{env}/v1/gw/+/up`(+`status`) 구독. sensor-bridge와 **독립 구독**(브로커가 사본을 각각 보냄) | 지연 최소. 저장 경로(sensor-bridge→api)와 장애가 분리됨. 계약 M-01의 "분석 서버가 구독자" 방향과 일치 |
| B. sensor-bridge가 탐지 서비스에도 전달 | 중계기 수정 | 중계기는 "임시, 이름 변환·전달만"이라 범위를 넘음. 탐지가 느리면 저장도 막힘 → 비권장 |
| C. DB(`sensor_ingest_message`) 폴링 | api 저장 뒤 읽기 | 지연·DB 부하 추가, 판단 3초 목표와 충돌 → 비권장 |

A안 세부 [제안]:
- MQTT 5, QoS 1, 고정 client id `signull-ble-detect-{env}`. **세션 만료는 짧게(예: 120 s)**: 잠깐 끊긴 동안의 묶음만 받고, 오래 끊긴 뒤 쌓인 과거 묶음으로 실시간 알림을 내지 않음. sensor-bridge(3600 s, 저장 목적)와 목적이 다르므로 값도 다름.
- 수동 ACK 불필요(자동 ACK). 처리 큐가 넘치면 **오래된 것부터 버리고 계수**(`replay.drop_policy: drop_oldest`와 같은 정책).
- `data_kind` 필터: prod는 `LIVE`만, dev는 `LIVE`(+필요 시 `REPLAY` 시연)만 처리. `SYNTHETIC`은 기본 거부. 환경변수로 지정.
- 토픽 `{gatewayId}` ≠ 페이로드 `gateway_id`면 버림(sensor-bridge와 같은 규칙).

### 3.3 출력 후보 (P1 결정, 배포 관점 의견만)

| 안 | 내용 | 배포 관점 |
|---|---|---|
| **A. api 내부 REST (권장 방향)** | `PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}` (문서상 "분석 콜백", **아직 미구현** [코드] `docs/event-api-contract.md` §52·58). api가 저장 후 기존 SSE(`/api/v1/events/stream`)로 감독관 화면에 전달 | Compose 내부망 `http://api:8080`, nginx 노출 불필요. 인증은 내부 키(Bearer). 새 포트 없음 |
| B. MQTT 결과 토픽 | `signull/{env}/v1/detect/...` 발행 | Spring은 MQTT를 구독하지 않는다는 계약(M-01)과 충돌 → 비권장 |

- A안에는 **게이트웨이/observer → 고사실 → 진행 중 세션** 매핑이 필요합니다. 서버의 `sensor_node.exam_room_id`가 근거이지만 탐지 서비스가 그것을 어떻게 얻을지(context API)는 AGENTS.md상 **미정**이므로 임의로 정하지 않습니다(§9 D-2).
- 재시도: api 5xx·연결 실패는 지수 백오프(1→60 s)로 재전송, `sourceEventId`(=track_id 기반) 멱등. 400·409는 로그 후 버림(sensor-bridge 규칙과 같게) [제안].
- 내부 키: 기존 `CONTROL_SERVICE_TOKEN`을 재사용할지, 분석 전용 키(`ANALYSIS_SERVICE` 인증 검토 문서 언급)를 둘지 **결정 필요**(§9 D-3).

---

## 4. 모델 아티팩트 공급·버전·롤백

### 4.1 런타임에 필요한 파일 [코드]

| 파일 | 출처 | 크기 |
|---|---|---|
| `model.txt` | `runs/lgbm/<stamp>/model/` (LightGBM 부스터) | 약 121 KiB |
| `detector.json` | 같은 폴더 (특징 목록·임계치·설정) | 약 3.6 KiB |
| `featurizer.json` | `data/windows/<split>/featurizer.json` (창 설정·범주 vocab·정규화) | 약 3.8 KiB |
| 알림·HMM 설정 | `configs/base.yaml`의 `alert`·`window` 절 + HMM 임계치(0.85) | 작음 |
| **고사실별 자리 지문(μ·σ)** | 자리×수신기 RSSI 학습값. HMM 코드는 현재 **저장소 밖** `~/aiglass/tools/aiglass/live_classify.py` | 고사실마다 다름 |

- `runs/`, `data/`는 `.gitignore` 대상(기기 토큰 포함 생성물)이라 **저장소·CI 아티팩트로는 모델이 오지 않습니다.**
- 위 세 모델 파일을 간이 검사(16자리 hex 토큰·MAC 패턴)했을 때 매치는 모두 숫자 오탐이었고 vocab은 company ID·서비스 UUID·PDU 종류뿐이었습니다. 정식 개인정보 검사는 아닙니다(§9 B-4).
- `runs/lgbm/LATEST*` 포인터는 학습할 때마다 바뀌므로 배포 기준으로 쓰지 않습니다. 현재 `run_manifest.json`에 파일 sha256이 없습니다.

### 4.2 제안: 이미지와 모델을 분리, 서버 볼륨에 **불변 번들** 디렉터리

```
/srv/signull/<env>/ble-detect/models/
  lgbm-20261114T160109-lodo/        # 번들 ID = 모델-학습시각-분할. 한 번 만들면 고치지 않음
    model.txt  detector.json  featurizer.json  runtime.yaml
    MANIFEST.json                    # 각 파일 sha256, model_id, run stamp, split, data_version, created_at, 작성자
  current -> lgbm-20261114T160109-lodo   (선택. 기본은 .env 의 BLE_DETECT_MODEL_BUNDLE 값)
/srv/signull/<env>/ble-detect/rooms/<roomId>/fingerprint.json   # 고사실별 자리 지문(번들과 별도 버전)
```

- **이미지에 넣지 않는 이유**: 레지스트리가 없고 이미지는 서버에서 빌드하므로 모델을 넣으려면 모델 파일이 저장소·CI에 있어야 하는데 `runs/`는 커밋 금지입니다. 또 모델 교체가 코드 배포와 분리되어야 롤백이 단순합니다.
- 컨테이너에는 `models/`를 **읽기 전용**으로 마운트하고 `BLE_DETECT_MODEL_BUNDLE`(번들 ID)과 `BLE_DETECT_MODEL_SHA256`(MANIFEST.json의 sha256)을 `.env`로 고정합니다.
- 시작 시 검증: ① MANIFEST.json sha256 = 환경변수 값 ② 각 파일 sha256 = MANIFEST ③ `detector.json`의 특징 목록 = `featurizer.json` 출력 특징 ④ 코드가 지원하는 `version`. 하나라도 틀리면 **not ready로 대기**(종료 반복 루프를 만들지 않음, §6).
- 공급 방법: 연구 PC에서 번들을 만들고(I4가 `bledetect export-bundle` 같은 명령 제공 제안) 사람이 서버에 복사합니다(현재 서버 접속 절차와 같은 scp, 사람 작업). CI 자동 공급은 모델 저장소가 정해진 뒤 결정(§9 D-4).
- 자리 지문은 고사실 설치·보정 때마다 바뀌므로 모델 번들과 **별도 버전·sha256**으로 관리합니다. 공급 주체(파일 vs api의 baseline/준비 데이터)는 P1 결정.

### 4.3 롤백

| 대상 | 방법 |
|---|---|
| 모델 | 옛 번들 디렉터리는 지우지 않으므로 `.env`의 `BLE_DETECT_MODEL_BUNDLE`·`_SHA256`을 직전 값으로 되돌리고 `docker compose up -d ble-detect`(환경변수 변경이라 재생성됨). `.env`에 직전 값을 주석으로 남겨 둠 |
| 코드 | 기존 정책대로 **되돌림 커밋 머지 → 파이프라인 재배포**. 급하면 `docker compose stop ble-detect`(탐지만 멈추고 저장 경로는 계속) |
| 완전 비활성 | `.env`에서 `BLE_DETECT_ENABLED`를 `true`가 아니게 → 다음 배포에서 profile 제외·컨테이너 제거 |

---

## 5. 환경변수·설정 분리·비밀·볼륨·네트워크

### 5.1 환경변수 (이름만) [제안]

| 이름 | 비밀 | 설명 |
|---|---|---|
| `BLE_DETECT_ENABLED` | | `true`일 때만 deploy.sh가 profile 추가 |
| `SIGNULL_ENV` | | 기존 값 재사용. 토픽 `{env}` |
| `MQTT_HOST`·`MQTT_PORT`·`MQTT_USERNAME` | | Compose에서 고정(`mosquitto`·`1883`·`ble-detect`) |
| `BLE_DETECT_MQTT_PASSWORD` | **비밀** | 브로커 `ble-detect` 계정. `.env`에만, hex 권장(`$` 금지 — Compose 치환) |
| `MQTT_CLIENT_ID`·`MQTT_SESSION_EXPIRY_S`·`MQTT_KEEPALIVE_S` | | 기본 `signull-ble-detect-{env}`·120·30 |
| `SERVICE_BASE_URL` | | `http://api:8080` |
| `BLE_DETECT_SERVICE_TOKEN` (또는 `CONTROL_SERVICE_TOKEN` 재사용) | **비밀** | api 내부 REST 키(§9 D-3). `_FILE` 변형 지원 권장 |
| `BLE_DETECT_MODEL_BUNDLE`·`BLE_DETECT_MODEL_SHA256` | | 번들 ID·MANIFEST sha256 |
| `BLE_DETECT_ACCEPT_DATA_KINDS` | | 예 `LIVE` / `LIVE,REPLAY` |
| `BLE_DETECT_MAX_LAG_S` | | 게이트웨이 수신 시각 기준 이보다 오래된 관측은 실시간 판정 제외(계수) |
| `BLE_DETECT_QUEUE_MAX` | | 처리 큐 상한(넘치면 drop_oldest) |
| `BLE_DETECT_HTTP_PORT` | | 상태 HTTP(컨테이너 내부 전용, 예 8090) |
| `BLE_DETECT_STATS_INTERVAL_S`·`BLE_DETECT_LOG_LEVEL` | | 60·INFO |
| `OMP_NUM_THREADS`·`BLE_DETECT_LGBM_THREADS` | | 1~2. `detector.json`의 `predict_n_jobs: 4`를 덮어씀 |

알림 k/n(3/5)·HMM 임계치(0.85)·창 길이 같은 **알고리즘 값은 환경변수가 아니라 번들의 `runtime.yaml`**에 둡니다. 모델과 함께 검증·롤백되어야 하는 값이기 때문입니다.

### 5.2 환경 분리·비밀 주입

- dev/prod는 `/srv/signull/<env>/.env`로 나뉩니다(기존 방식). 비밀은 `.env`(600, gitlab-runner 소유)에만 두고 저장소·CI 변수·로그에 넣지 않습니다. `.env.example` 류에는 이름과 설명만.
- 브로커 계정은 `mosquitto_passwd`로 비밀번호 파일에 수동 추가(sensor-bridge와 같은 절차). **dynamic security 자동 발급 이름 형식(`pr…`)과 겹치지 않는 고정 이름** `ble-detect`.
- api 컨테이너는 `env_file: .env` 전체를 읽으므로 탐지 전용 비밀이 api 환경에도 보입니다(기존 sensor-bridge 비밀도 같음). 문제 되면 `_FILE` + 별도 파일 마운트로 좁힘.

### 5.3 볼륨·네트워크

| 마운트 | 모드 | 비고 |
|---|---|---|
| `./ble-detect/models:/models` | ro | §4.2 |
| `./ble-detect/rooms:/rooms` | ro | 자리 지문 |
| `tmpfs:/tmp` | rw | 런타임 임시 |
| 영속 상태 볼륨 | 없음(제안) | 버퍼(약 1분)·track 상태는 메모리. 재시작 시 최대 1분 판단 재료와 track 연속성을 잃는 것을 허용. 확정 결과는 api DB에 있음. 필요하면 후속 |

- 네트워크: Compose 기본 네트워크만. **호스트 포트를 열지 않음.** nginx 경로 추가 없음.
- 원본 관측(예측 parquet 등)을 서버에 쌓지 않음. 연구용 `runs/` 출력 기능은 서비스 모드에서 끔(디스크·개인정보).

---

## 6. 헬스체크·로그·재시작·자원·메트릭

### 6.1 liveness vs readiness [제안]

| 엔드포인트(컨테이너 내부 HTTP, 표준 라이브러리) | 200 조건 |
|---|---|
| `GET /healthz` (liveness) | 메인 루프·틱 스레드가 최근 N초(예 15 s) 안에 돌았음 |
| `GET /readyz` (readiness) | 모델 번들 sha256·호환성 검증 완료 **그리고** MQTT 연결·구독 성공 **그리고** api 결과 전송이 연속 실패 중이 아님. 모델 미준비·sha 불일치·브로커 끊김이면 **503 + 이유 코드** |
| `GET /status` | §6.4 계수 JSON |

- **관측이 없는 것은 not ready가 아닙니다**(시험이 없을 때가 정상). 마지막 관측 시각은 `/status`로만 봅니다.
- Docker `healthcheck`는 `/readyz`를 `python -c urllib…`로 호출(curl 미설치 이미지). Docker는 unhealthy여도 재시작하지 않으므로, **루프가 멈추면 프로세스 스스로 종료(exit 1)** 하는 워치독을 두어 `restart` 정책이 살리게 합니다. 모델 검증 실패는 종료하지 않고 not ready로 남아 재시작 폭주를 막습니다.
- `start_period`는 모델 로드·pandas import 시간을 고려해 30~60 s.

### 6.2 로그

- 기존 compose에는 `logging` 옵션이 없고 서버 `daemon.json`도 [미확인]이므로 서비스 단위로 `logging: {driver: json-file, options: {max-size: "10m", max-file: "5"}}`를 둡니다(최대 약 50 MB).
- 남길 것: 연결·구독, 모델 번들 ID·sha256, 60 s 계수 한 줄, 알림 발생(track_id·자리·확신도·room/session ID), 오류 이유 코드.
- **남기지 않을 것**: 비밀값, `items` 원문, `device_token`(가명이지만 sensor-bridge와 같이 제외), 수신기별 RSSI 원본.

### 6.3 재시작·자원

| 항목 | 제안 | 근거 |
|---|---|---|
| `restart` | `unless-stopped` (기존 서비스와 같음) | [코드] |
| `cpus` | `1.0`(시작값) | t3.xlarge 4 vCPU를 dev/prod api·postgres 2벌, 러너 Gradle·Testcontainers가 같이 씀. 크레딧 소진 시 전체가 느려짐 |
| `mem_limit` | `1g`(시작값) | 연구 PC live/replay 실측 peak RSS 364~547 MB(**torch import 포함**, 20코어 노트북) [코드 `runs/*/stream_stats.json`]. torch 제외 시 더 작을 것으로 예상, EC2 실측 필요 |
| 스레드 | `OMP_NUM_THREADS=1~2`, LightGBM 예측 1~2 스레드 | 같은 노트북에서 1 s 틱당 특징 계산 p50 130~290 ms. EC2에서 1 s를 넘으면 지연 누적 → 실측 필수(§9 B-3) |
| `pids_limit` | 128 | 폭주 방지 |

### 6.4 메트릭·상태 노출 (새 수집기 없이 `/status` JSON + 60 s 로그)

| 분류 | 항목 |
|---|---|
| 입력량 | 게이트웨이별 `up` 묶음 수·줄 수·`obs` 수, `data_kind`별 수, 버린 묶음(형식 오류·토픽 불일치·data_kind 거부) |
| 지연 | 도착 지연(now − `t_host_ms`) p50/p95, 틱당 특징 계산 ms, 추론 ms, 관측→알림 전송 종단 지연 |
| 드롭 | 큐 최대 깊이, drop_oldest 버림 수, `BLE_DETECT_MAX_LAG_S` 초과 버림, late 관측 수 |
| 오류 | api 전송 성공/실패/재시도 대기 수(상태 코드별), MQTT 재연결 수, 예외 수 |
| 마지막 관측 시각 | 게이트웨이별·observer별 마지막 관측·`status`(online/offline) 시각, 마지막 알림 시각 |
| 버전 | 번들 ID·sha256, 코드 버전(git 커밋, 빌드 인자), 시작 시각 |

계수는 프로세스 메모리에만 있고 재시작하면 0부터입니다(sensor-bridge와 같은 한계).

---

## 7. 배포 절차·롤백·기존 서비스 영향

### 7.1 deploy.sh 연동 [제안]

기존 sensor-bridge 블록 다음에 같은 패턴으로 추가합니다.

1. 브로커가 켜진 배포(`$mqtt` 비어 있지 않음)이고 `.env`의 `BLE_DETECT_ENABLED=true`일 때만 진행.
2. `.env` 필수 키(`BLE_DETECT_MQTT_PASSWORD`, 서비스 토큰, `BLE_DETECT_MODEL_BUNDLE`, `BLE_DETECT_MODEL_SHA256`)가 있는지 **값을 출력하지 않고** 확인.
3. `$dir/ble-detect/models/$BUNDLE/MANIFEST.json`이 있고 `sha256sum`이 `.env` 값과 같은지 확인. 다르면 경고 후 탐지 없이 배포 계속.
4. `ai/ble-detect/`의 빌드 컨텍스트(코드·Dockerfile·runtime requirements만, `data/`·`runs/`·`.venv` 제외 — `.dockerignore`)로 `docker compose build ble-detect` (서버 로컬 빌드, 의존성 레이어 캐시).
   - 주의: deploy.sh는 지금 `infra/` 파일만 `/srv/signull/<env>/`로 복사합니다. 빌드 컨텍스트 경로는 **러너 체크아웃 경로를 compose에 직접 쓸 수 없으므로**(배포 후 사라짐) `$dir/ble-detect/src/`로 rsync한 뒤 `build.context: ./ble-detect/src`로 지정합니다.
5. `COMPOSE_PROFILES`에 `ble-detect` 추가 → `docker compose up -d --remove-orphans` → 코드가 바뀌었을 수 있으므로 `docker compose up -d --force-recreate ble-detect`(빌드한 새 이미지면 자동 재생성되지만 명시).
6. readiness 확인: `docker inspect`의 health가 60~90 s 안에 `healthy`가 되는지 봄. **실패해도 API 배포를 실패로 만들지 않고 경고 + `logs --tail=50 ble-detect`**(브로커·중계기와 같은 정책). 탐지가 배포 차단 요건이 되는 시점은 팀 결정(§9 D-5).
7. 탐지를 끄는 배포에서는 `docker compose rm -sf ble-detect`.

CI: `ai/ble-detect/**` 변경 MR·develop·master에서 `ble-detect-test` 잡(러너 호스트 python3로 venv + `pytest`, 합성 데이터만) 추가. 러너 호스트 Python 버전이 3.10이 아닐 수 있으므로(`pyproject`가 `<3.11`) **컨테이너 안에서 테스트**(`docker run python:3.10-slim …`)하는 쪽을 권장합니다.

### 7.2 롤백 명령 (서버, 사람 작업)

```sh
cd /srv/signull/dev
docker compose stop ble-detect                 # 탐지만 즉시 중단. 저장 경로(sensor-bridge→api)는 유지
# 모델 롤백: .env 의 BLE_DETECT_MODEL_BUNDLE·BLE_DETECT_MODEL_SHA256 을 직전 값으로 고친 뒤
docker compose up -d ble-detect
docker compose logs --tail=50 ble-detect
```
코드 롤백은 되돌림 MR 머지로 재배포합니다(기존 §9 정책). 손으로 고치면 반드시 뒤에 되돌림 MR.

### 7.3 기존 서비스 영향

| 대상 | 영향 | 대응 |
|---|---|---|
| 포트 | 없음(호스트 포트 미사용) | — |
| mosquitto | 구독자 1개 추가 → `up` 사본 1벌 추가 전송. 게이트웨이당 약 1 msg/s·최대 900 KiB라 dev 규모에서는 작음. 탐지가 오래 꺼져도 세션 만료 120 s 뒤 큐가 사라짐(기본 `max_queued_messages` 1000) | 세션 만료 짧게 |
| ACL | `acl.server`에 `user ble-detect` 블록 추가 → **HUP만으로 반영**(conf 파일 불변이면 재시작 없음, 게이트웨이 연결 유지) | `mosquitto.server.conf`는 건드리지 않음 |
| sensor-bridge·저장 | 독립 구독이라 탐지 장애·지연이 저장 경로를 막지 않음 | — |
| api | 결과 REST 호출 추가(알림 단위라 소량). 출력 API는 신규 구현 필요 | BE 작업 |
| CPU·메모리 | `cpus 1.0`·`1g` 상한으로 api·postgres·러너와 경합 제한. 이미지 빌드(첫 회 수 분)가 배포 시간에 추가 | 의존성 레이어 캐시, CPU 크레딧 모니터링 |
| 디스크 | 이미지 수백 MB + 옛 이미지 누적 | 배포 후 dangling 이미지 정리 정책(I5) |
| prod | 브로커가 꺼져 있어 영향 없음. prod에서 켜려면 브로커 위치 결정 선행 | §9 D-1 |

---

## 8. I5(인프라) 수정 파일 제안과 I4(서비스 코드) 경계

### 8.1 I5가 수정할 파일

| 파일 | 내용 |
|---|---|
| `infra/compose.server.yml` | `ble-detect` 서비스(profile, build context, ro 마운트, env, healthcheck, logging, cpus/mem_limit, user, tmpfs) |
| `infra/deploy.sh` | §7.1 1~7단계 |
| `infra/mosquitto/acl.server` | `user ble-detect` + `topic read signull/+/v1/gw/+/up`·`…/status` |
| `infra/mosquitto/README.md` | 계정 표에 `ble-detect` 추가 |
| `.gitlab-ci.yml` | `ble-detect-test` 잡(변경 경로 조건) |
| `docs/infra-setup.md` | 새 절 "13. BLE 탐지 서비스": 서버 1회 설정(계정·`.env` 키·번들 디렉터리 권한), 확인·롤백 |
| `infra/compose.local.yml` (선택) | 로컬 브로커와 함께 탐지 서비스 실행 |

### 8.2 I4가 소유할 파일 (`ai/ble-detect/**`)

`Dockerfile`, `.dockerignore`, `requirements.runtime.txt`, 서비스 진입점(예: `python -m bledetect serve`), MQTT 구독·api 전송 어댑터, `/healthz`·`/readyz`·`/status`, 번들 내보내기·검증 명령, HMM 자리 추정 코드 이식(`~/aiglass` → 저장소), 단위 시험.

### 8.3 I4↔I5 인터페이스 (이것만 맞추면 서로 독립)

진입 명령 · 환경변수 이름(§5.1) · 상태 포트/경로(§6.1) · `/models/<bundle>/` 레이아웃과 MANIFEST 형식(§4.2) · 비루트 실행 가능 · 종료 코드 의미(워치독 exit 1, 모델 실패는 종료 안 함).

### 8.4 공유 파일 단일 소유자 제안

| 파일 | 소유자 | 다른 세션 |
|---|---|---|
| `infra/**`, `.gitlab-ci.yml`, `docs/infra-setup.md` | **I5** | I4는 요청만 |
| `ai/ble-detect/**` (Dockerfile 포함) | **I4** | I5는 요청만 |
| `docs/glasses-pipeline/01-pipeline-design.md` | P1 | |
| `docs/glasses-pipeline/02-deploy-design.md` | P2(이 문서) → 이후 I5가 갱신 | |
| `backend/**`(출력 내부 API·필터 체인 등록), Flyway | 별도 BE 담당(이번 I4/I5 범위 밖) | |
| `docs/sensor-mqtt-contract.md` | 계약 담당(108) — 구독자 추가 기록만 요청 | |

---

## 9. 미확인·차단 요인·필요한 결정

### 차단·미확인

| ID | 내용 |
|---|---|
| B-1 | 배포 EC2 접속이 이 환경에 설정돼 있지 않아 **서버 실측 0건**. I5 착수 전 읽기 전용 확인 필요: `nproc`, `free -h`, `df -h /srv /var/lib/docker`, `docker ps`, `docker compose ls`, `ss -ltnp`, `/etc/docker/daemon.json` 로그 설정, 러너 `python3 --version`, CPU 크레딧 잔량 |
| B-2 | 게이트웨이 → 서버 MQTT 경로를 **실제 데이터로 통과시킨 적이 없음**(문서상 계수 비어 있음). 탐지 서비스 검증 전에 이 경로부터 확인 필요 |
| B-3 | EC2(t3, 공유 자원)에서 1 s 틱 특징 계산·추론 시간 미측정. 연구 PC 기준 p50 130~290 ms |
| B-4 | 모델 번들 개인정보 검사가 간이 패턴 검사뿐. 배포 번들 공급 전 정식 확인 |
| B-5 | HMM 자리 추정 코드가 저장소 밖(`~/aiglass`). 이식 전에는 서버에서 자리 추정 불가 |
| B-6 | 출력 내부 API(`PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}`) 미구현, nginx `/internal/` 없음(내부망 호출이라 불필요할 것으로 판단) |
| B-7 | `make live` JSONL과 `net_decode.py` 출력의 필드 호환(특히 정렬 시각·수신기 칩 정보 `devices/collectors` 의존)이 미확인 — P1 |

### 필요한 결정

| ID | 결정 | 이 문서의 제안 |
|---|---|---|
| D-1 | 운영(prod) 브로커·탐지 위치 | 당분간 dev만. prod는 브로커 결정 뒤 |
| D-2 | 게이트웨이/observer → 고사실 → 세션 매핑 획득 방식(context API) | 미정 유지. P1·BE 결정 |
| D-3 | 탐지 → api 인증 키: `CONTROL_SERVICE_TOKEN` 재사용 vs 분석 전용 키 | 분석 전용 키(권한 분리) |
| D-4 | 모델 번들 보관·공급 경로(수동 scp vs 별도 저장소) | 초기 수동 + sha256 고정 |
| D-5 | 탐지 readiness 실패를 배포 실패로 볼지 | 초기엔 경고만 |
| D-6 | `REPLAY` 데이터를 dev 탐지에 흘려 시연할지 | dev만 허용 옵션 |
| D-7 | 이미지 빌드 방식(서버 로컬 빌드) 승인 — 기존 "전용 이미지 없음" 관례와 다름 | libgomp·대형 의존성 때문에 필요 |
| D-8 | 자원 상한 시작값(`cpus 1.0`, `mem 1g`), MQTT 세션 만료 120 s, `MAX_LAG_S` | 실측 후 조정 |

### 이 문서가 하지 않은 것

서버 설정 변경, 코드·compose·ACL 수정, 커밋 없음. 수치(자원·지연·세션 만료)는 검증되지 않은 시작값입니다.
