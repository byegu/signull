# 안경 탐지 분석기 glasses-analyzer (S15P31B104-213)

브로커의 게이트웨이 `up`을 **읽기 전용 계정으로 따로 구독**해 안경 탐지·자리 추정을 하고, 결과를 api 내부
사건 콜백(`PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}`)으로 보내는 서비스의 이미지·운영 절차입니다.

- 설계: [`docs/glasses-pipeline/00-decisions.md`](../../docs/glasses-pipeline/00-decisions.md)(우선),
  [`02-deploy-design.md`](../../docs/glasses-pipeline/02-deploy-design.md). 코드는 `ai/glasses-pipeline/`(glasspipe),
  bledetect는 `ai/ble-detect/bledetect`를 라이브러리로만 씁니다.
- 아래 값(자원 상한, readiness 대기 60초, 보관 120 s 등)은 **잠정 시작값**이며 팀 확정이 아닙니다.
- 서버에서 실제로 빌드·기동해 본 적은 아직 **없습니다**(작성 환경에 docker 없음).

```
게이트웨이 ─TLS 8883─▶ mosquitto ─1883─┬─▶ sensor-bridge ─▶ api (원본 저장, 기존)
                                        └─▶ glasses-analyzer ─http://api:8080─▶ api (사건 콜백)
```

| 항목 | 값 |
|---|---|
| Compose 서비스 / profile | `glasses-analyzer` / `glasses` (`infra/compose.server.yml`). 기본 꺼짐 |
| 이미지 | 서버 로컬 빌드 `signull-glasses-analyzer:<env>` (`python:3.10.21-slim-bookworm` + `libgomp1`, 비루트 uid 10090). 레지스트리 없음 |
| 진입점 | `python -m glasspipe` |
| 상태 HTTP | 컨테이너 내부 `8090`: `/healthz`(liveness, Docker healthcheck), `/readyz`(모델 검증·MQTT·전송 준비), `/status`(계수). **호스트 포트 없음** |
| 브로커 계정 | `glasses-analyzer` (ACL: `signull/+/v1/gw/+/up`·`.../status` 읽기만) |
| 마운트 | `./glasses/bundles:/bundles:ro`, `./glasses/config:/config:ro`, 볼륨 `glasses-state:/var/lib/glasspipe`(SQLite 송신함), `tmpfs /tmp`, 루트 FS 읽기 전용 |
| 자원 | `cpus 1.0`, `mem_limit 1g`, `pids_limit 128`, 로그 json-file 10 MB × 5 |
| CI | `glasses-pipeline-test` (`.gitlab-ci.yml`) — 분석기·bledetect·이 폴더가 바뀐 MR·develop·master |

## 이미지

- 빌드 컨텍스트는 저장소 루트와 같은 배치입니다. 들어가는 파일은 `Dockerfile.dockerignore`(허용 목록)가
  정합니다: `ai/glasses-pipeline/requirements.txt`, `ai/glasses-pipeline/glasspipe/`, `ai/ble-detect/bledetect/`.
  `runs/`·`data/`·`.venv`·시험 파일은 들어가지 않습니다.
- 의존성은 `ai/glasses-pipeline/requirements.txt`의 정확한 버전(`==`)만 설치합니다. torch·pytest·scikit-learn은 넣지 않습니다.
- 모델·맵 번들은 이미지에 넣지 않습니다. 코드 배포와 모델 교체를 나눠 롤백을 단순하게 하려는 것입니다.

```sh
# 로컬(저장소 루트)
docker build -f infra/glasses-analyzer/Dockerfile -t signull-glasses-analyzer:local .
```

베이스 태그는 정확한 패치 버전으로 고정했습니다. 서버 첫 빌드 뒤 digest를 확인해 `FROM ...@sha256:<digest>`로
고정하는 것을 권합니다(`docker image inspect --format '{{index .RepoDigests 0}}' python:3.10.21-slim-bookworm`).

## deploy.sh 동작

브로커가 켜지는 배포(`docs/infra-setup.md` 11절)에서만 봅니다.

1. `.env`에 `GLASSPIPE_DETECT_BUNDLE_ID`가 없으면 "띄우지 않습니다" 한 줄만 찍고 건너뜁니다(기본 꺼짐).
2. 있으면 `SIGNULL_ENV`·`GLASSPIPE_DETECT_BUNDLE_SHA256`·`GLASSES_ANALYZER_MQTT_PASSWORD`, API 토큰(`CONTROL_SERVICE_TOKEN` 또는 `GLASSPIPE_API_TOKEN_FILE`)이
   비었는지(값은 출력하지 않음), 번들 ID가 `[A-Za-z0-9._-]`인지,
   `/srv/signull/<env>/glasses/bundles/detect/<ID>/bundle_manifest.json`이 있고 sha256이 `.env` 값과 같은지,
   소스가 있는지 봅니다. 하나라도 어긋나면 **경고만** 찍고 분석기 없이 배포를 계속합니다.
3. 소스를 `/srv/signull/<env>/glasses/src/`로 복사하고 **api를 멈추기 전에** `docker compose build glasses-analyzer`를
   합니다. 빌드 실패도 경고만 합니다.
4. `COMPOSE_PROFILES`에 `glasses`를 더해 `up -d`. 이 서비스 라벨의 옛 dangling 이미지만 정리합니다.
5. api 헬스체크가 통과한 뒤 `/readyz`를 최대 60초 봅니다. 실패해도 **경고 + 로그 50줄**만 내고 배포는 성공입니다
   (readiness를 배포 차단 조건으로 올릴지는 팀 결정).
6. 분석기를 빼는 배포에서는 남은 컨테이너를 `docker compose rm -sf glasses-analyzer`로 치웁니다.

## 서버 1회 준비 (사람 작업, dev 기준)

### 1) 브로커 계정

`infra/mosquitto/README.md` "비밀값"의 수동 발급 절차와 같습니다. 비밀번호 파일 내용은 저장소에 넣지 않습니다.

```sh
openssl rand -hex 24          # 이 값을 아래 프롬프트와 .env 두 곳에 같게 넣습니다($ 없는 hex)
f=/srv/signull/dev/mqtt/passwd
sudo docker run --rm -it -v "$(dirname "$f")":/p eclipse-mosquitto:2 mosquitto_passwd /p/passwd glasses-analyzer
sudo chown 1883:1883 "$f" && sudo chmod 600 "$f"
cd /srv/signull/dev && docker compose kill -s HUP mosquitto   # ACL(acl.server)은 다음 배포 때 복사됩니다
```

### 2) 번들 배치

```
/srv/signull/<env>/glasses/
  bundles/
    detect/<bundle_id>/      bundle_manifest.json, model.txt, detector.json, featurizer.json, alert.json
                             (+ gate.json — 1세션 보정 번들)
    fpmap/<fpmap_id>.json    (선택) 고사실 자리 맵
  config/                    (선택) 맵 매핑 fpmap-map.json, 개발·재생용 정적 문맥 파일
  src/                       deploy.sh 가 채웁니다. 손대지 않습니다
```

- 번들은 연구 PC에서 `ai/glasses-pipeline/tools/export_bundle.py`(여러 세션 학습) 또는 `tools/calibrate_room.py`(1세션 보정, 아래)로
  만들고 사람이 복사합니다. **Git·CI에는 넣지 않습니다.**
- 한 번 둔 번들 디렉터리는 고치지 않습니다(불변). 새 모델은 새 ID로 둡니다. 옛 번들은 롤백용으로 남깁니다.
- 컨테이너(uid 10090)가 읽을 수 있게 디렉터리 755·파일 644로 둡니다. 소유자는 러너(`gitlab-runner`)로 둡니다.
- 현재 연구실 모델(`lab-v0`, `data_status=lab_experiment`)과 연구실 맵은 **dev 확인용**입니다. 정확도·운영 사용은 미확정입니다.

#### 1세션 보정 번들 만들기 (S15P31B104-236, 2026-11-20 운영 채택)

고사실(방) 배치가 바뀌면 그 방에서 보정 녹화 1개만 하고 번들을 새로 만듭니다.

1. 보정 녹화: 운영과 같은 수신기 배치에서 등록 안경 1대를 이름 패턴(x01)으로 잡히게 착용·광고하며 15 분 안팎 `make live`
   녹화(좌석을 옮겨 다니면 범위가 넓어짐, 안경 창 ≥ 20 개 필수). 다른 기기는 평소대로 둡니다.
2. 번들 만들기(연구 PC, 원본은 읽기 전용, 약 30 s):
   ```sh
   cd ai/glasses-pipeline
   ../ble-detect/.venv/bin/python tools/calibrate_room.py \
       --raw ~/aiglass/data/raw/<EXP>/live/<녹화>.jsonl --bundle-id <방>-v7-<날짜>
   ```
   출력 마지막 줄 `manifest_sha256=...` 를 `.env` 의 `GLASSPIPE_DETECT_BUNDLE_SHA256` 에, 번들 ID 를 `GLASSPIPE_DETECT_BUNDLE_ID` 에
   둡니다(번들 지정은 기존과 같은 환경변수 하나 — 고사실별 번들 선택은 미정).
3. 번들 내용: featurizer-1.1.0(광고 주기 P*·방 안 RSSI 순위·수신기 비율), LightGBM, `gate.json`(안경 외형 범위, RSSI 하한 또는
   방 안 순위 ≥ 0.9, 광고 사건 하나뿐인 창은 0.6·P* 조용함), `alert.json` **1/1**, t_hi = 보정 녹화 교차 점수.
   분석기는 1.1.0 번들을 `gate.json` 이 있을 때만 받습니다(특징기 RSSI 는 거르기 전용, 모델 입력 아님).
4. 정확도(연구실 잠금 평가, `ai/ble-detect/docs/ONE_SESSION.md` R16, V20): 경보 정밀도 0.846, 5 초 재현율(D = 1.7 s) 0.880,
   오경보 약 1 건/h — 목표 0.9 미달 상태로 운영 채택(사용자 결정 2026-11-20). gate.json 의 `rotation`(주소 바뀜 이어짐 거르기)은
   v8 번들부터 들어간다.

연구 PC 에 만들어 둔 연구실 번들(Git 밖, `ai/glasses-pipeline/bundles/detect/`):

| 번들 ID | 보정 녹화 | 배치 | manifest sha256 |
|---|---|---|---|
| lab-v7-20261117-083540 | EXP-020 20261117T083540Z | 11-17 시연용 grid4(현재 연구실) | `43059042ead46aac2f5c17c93dc6b1484eb7153dbcdf9df7aa90879c4ad04bad` |
| lab-v7-20261113-081412 | EXP-020 20261113T081412Z | 11-13 grid4(재생 비교용) | `331802ad638c88c2965e69ba3818444cf9f2017afe3e6ed516f2280e24437651` |
| **lab-v8-20261117-083540** | EXP-020 20261117T083540Z | 11-17 시연용 grid4(현재 연구실, V20: 주소 바뀜 거르기) | `7f91633127af10a920da3ed820ffc8d45d3d2fdf6c7c03d48bef457c167d8734` |
| lab-v8-20261113-081412 | EXP-020 20261113T081412Z | 11-13 grid4(재생 비교용, V20) | `3789e48f9d5c54c9db3f4f9963f42953eeb018f7f2153be6cefec5632c627fef` |

```sh
# 연구 PC → 서버 임시 경로로 복사한 뒤(scp 는 기존 접속 절차대로), 서버에서
d=/srv/signull/dev/glasses/bundles/detect
sudo install -d -o gitlab-runner -g gitlab-runner -m 755 /srv/signull/dev/glasses /srv/signull/dev/glasses/bundles "$d" \
  /srv/signull/dev/glasses/bundles/fpmap /srv/signull/dev/glasses/config
sudo cp -r /tmp/lab-v0 "$d/" && sudo chown -R gitlab-runner:gitlab-runner "$d/lab-v0"
sudo chmod 755 "$d/lab-v0" && sudo chmod 644 "$d/lab-v0"/*
sha256sum "$d/lab-v0/bundle_manifest.json"     # 이 값을 .env 의 GLASSPIPE_DETECT_BUNDLE_SHA256 에
(cd "$d/lab-v0" && python3 -c 'import json,hashlib,sys;m=json.load(open("bundle_manifest.json"));bad=[n for n,h in m["files"].items() if hashlib.sha256(open(n,"rb").read()).hexdigest()!=h];print("파일 sha256 불일치:",bad) if bad else print("파일 sha256 일치")')
```

### 3) `.env` (레포에 없음, 600, gitlab-runner 소유)

```sh
# /srv/signull/dev/.env 에 추가. 이름은 .env.example 에도 있습니다.
GLASSPIPE_DETECT_BUNDLE_ID=lab-v0
GLASSPIPE_DETECT_BUNDLE_SHA256=<위 sha256sum 값>
GLASSES_ANALYZER_MQTT_PASSWORD=<1)의 hex 값>
# API 토큰: 기존 CONTROL_SERVICE_TOKEN 을 그대로 넘깁니다(따로 넣을 것 없음). api 가 받는 키는 이것 하나뿐입니다.
# 선택. 안 쓰면 줄을 아예 두지 않습니다(빈 값으로 두면 빈 문자열이 넘어갑니다)
# GLASSPIPE_FPMAP_ID=lab-grid4-20261113
# GLASSPIPE_FPMAP_MAP_FILE=/config/fpmap-map.json   # {"<roomId>": "<fpmapId>"} — 없으면 GLASSPIPE_FPMAP_ID 를 모든 고사실에
# GLASSPIPE_CONTEXT_POLL_S=5
# GLASSPIPE_CONTEXT_FILE=/config/context.json     # 개발·재생용. 두면 문맥이 file 로 바뀝니다
# GLASSPIPE_CONTEXT_SOURCE=api|file               # 비우면 CONTEXT_FILE 있으면 file, 없으면 api
# GLASSPIPE_QUEUE_MAX=...
# GLASSPIPE_BUFFER_SECONDS=120   GLASSPIPE_LOG_LEVEL=INFO   GLASSPIPE_ALLOW_DEV_DETECTOR=false
# GLASSPIPE_BUFFER_SECONDS: 기본 120초. 줄이면 HMM 자리 추정 lookback(맵 L=120 s)보다 짧아질 수 있음
# MQTT 세부: GLASSPIPE_MQTT_CLIENT_ID GLASSPIPE_MQTT_TLS_CA GLASSPIPE_MQTT_KEEPALIVE_S
#            GLASSPIPE_MQTT_CLEAN_START GLASSPIPE_MQTT_SESSION_EXPIRY_S
# 지연·상한: GLASSPIPE_LATENESS_S(기본 1) GLASSPIPE_TICK_S(루프 주기, 기본 0.25) GLASSPIPE_MAX_LAG_S(재생 입력은 0) GLASSPIPE_MAX_SOURCES_PER_ROOM
#            GLASSPIPE_MAX_OBS_PER_SOURCE GLASSPIPE_MAX_TOTAL_OBS GLASSPIPE_STATUS_LOG_S(요약 로그 주기, 기본 60)
# 자리 마감 확정: GLASSPIPE_LOCATE_DEADLINE_S(비우면 7, 0·off 면 끔). 트랙 첫 관측 뒤 이 초까지 임계 미달이면 사후 최고
#            자리로 확정. 1세션 지도(τ30·α1·임계 0.95)와 짝(S15P31B104-237, 연구실 근거 — 시험장 성능 아님)
# 대상 안경 에피소드(S15P31B104-242): GLASSPIPE_TARGET_EPISODE_GAP_S(비우면 30, 0·off 면 끔) — 이름 패턴 대상 안경 광고가
#            이 초 이상 끊겼다가 다시 오면 옛 트랙을 만료하고 새 트랙(새 사건·새 알림·자리 재판정). 주소가 같아도 적용.
#            gap_release_s(경보 해제 30 s)와 별개 값. GLASSPIPE_TARGET_NAME_PATTERNS(비우면 ?P1, 쉼표 구분)
#            GLASSPIPE_TARGET_LOCK_SEAT(비우면 true) — 대상 트랙은 첫 확정 자리를 트랙 동안 고정(자리 바뀜·반복 알림 방지).
#            비대상 송신원은 기존 규칙(15 분 TTL 전까지 같은 트랙, 매 판정 자리 재계산).
# 1세션 지도 반영(코드가 develop 에 머지·배포된 뒤): 2) 번들 배치처럼 fpmap/<id>.json 을 두고 GLASSPIPE_FPMAP_ID(또는 매핑 파일)를
#            새 ID 로 바꾼 뒤 아래 "켜기"의 up -d. 옛 지도 파일은 지우지 않고 남겨 ID 만 되돌리면 롤백됩니다.
#            /status 의 locator describe(fpmap_id·hmm·deadline_confirm_s)로 확인
# 비밀 파일 변형: GLASSPIPE_MQTT_PASSWORD_FILE·GLASSPIPE_API_TOKEN_FILE=/config/<파일> (설정 시 위 비밀 대신 사용)
```

- **세션 문맥**: 서버에서는 `GLASSPIPE_CONTEXT_FILE`을 비워 두면 분석기가 api `GET /internal/v1/analysis/active-rooms`를
  같은 API 토큰으로 `GLASSPIPE_CONTEXT_POLL_S`(기본 5)초마다 폴링해 진행 중 고사실·세션을 받습니다.
  정적 문맥 파일은 개발·재생용입니다. `CONTEXT_SOURCE=api`에 API 주소가 없거나 맵 매핑 파일 형식이 틀리면 exit 2입니다.
  API 주소는 compose에 고정이고, deploy.sh가 맵 매핑 파일(설정된 경우 `/config/` 아래, 문자열 객체 JSON)을 미리 확인합니다.
- 빈 값은 분석기가 "설정 안 함"으로 봅니다. 기본값은 `ai/glasses-pipeline/glasspipe/config.py`가 정합니다.
- prod에서는 API 주소·토큰·MQTT 비밀번호·번들 ID·sha256 중 하나라도 없으면 분석기가 **exit 2로 시작을 거부**합니다.
  deploy.sh는 이 값(비밀은 `_FILE` 변형 포함)이 갖춰졌을 때만 켭니다. 번들 디렉터리가 없으면 분석기는 뜨되 `/readyz`가 503입니다.

- `SIGNULL_ENV`(기존 값)가 분석기의 `GLASSPIPE_ENV`와 토픽 `signull/{env}/v1/gw/+/up`이 됩니다.
- `GLASSPIPE_ALLOW_DEV_DETECTOR=true`는 dev 확인 때만. prod에서는 분석기가 시작을 거부합니다.
- 값 확인은 출력 없이 길이만: `docs/infra-setup.md` 12절의 awk 명령.

그다음 develop 배포(또는 MR의 `deploy-dev` 버튼)가 돌면 분석기가 뜹니다.

## 상태 확인·로그

```sh
cd /srv/signull/dev
docker compose ps glasses-analyzer                    # STATUS 에 (healthy) — liveness
docker compose exec -T glasses-analyzer python -c "import urllib.request as u;print(u.urlopen('http://127.0.0.1:8090/readyz').read().decode())"
docker compose exec -T glasses-analyzer python -c "import urllib.request as u;print(u.urlopen('http://127.0.0.1:8090/status').read().decode())"
docker compose logs --tail=100 -f glasses-analyzer
```

- `/readyz`가 503이면 본문의 이유 코드를 봅니다(번들 sha 불일치·모델 검증 실패·브로커 끊김·전송 실패).
  **관측이 없는 것은 not-ready가 아닙니다**(시험이 없을 때가 정상). 마지막 관측 시각은 `/status`에서 봅니다.
- 브로커 인증 실패가 반복되면 `.env`의 `GLASSES_ANALYZER_MQTT_PASSWORD`와 `mosquitto_passwd`에 넣은 값이 다른 것입니다.
- 사건 전송·문맥 폴링 401(`sink_auth_failed`·`context_poll_failed http_401`)이면 분석기가 보낸 토큰이 api의 `CONTROL_SERVICE_TOKEN`과
  다른 것입니다. `GLASSPIPE_API_TOKEN_FILE`을 쓰면 그 파일 내용이 같아야 합니다. 401 사건은 재시도 없이 버려지고
  다음 전송이 성공할 때까지 `/readyz`가 503(`sink_auth_failed_401`)입니다.

## 시연 모드 (S15P31B104-230)

시연 때 미리 등록한 안경을 더 빨리 잡고, 다른 송신원은 잡히지 않게 하는 분석기 내부 설정입니다. 기본 꺼짐이고
실제 시험 흐름을 볼 때는 끕니다. api의 `SIGNULL_DEMO_OPEN`(세션 잠금 해제)과는 별개입니다.

| 값 | 기본 | 뜻 |
|---|---|---|
| `GLASSPIPE_DEMO_MODE` | false | 켜기 |
| `GLASSPIPE_DEMO_TOKENS` | | 등록 안경 ID(`device_token`, 소문자 hex 16자). 쉼표·공백 구분 |
| `GLASSPIPE_DEMO_TOKENS_FILE` | | 같은 값을 파일로(`/config/demo-tokens.txt`, 줄마다 하나·`#` 주석, 또는 JSON 배열). 두 곳 값을 합칩니다 |
| `GLASSPIPE_DEMO_THRESHOLD_RAISE` | 2.0 | 판정 임계 상승량(로짓) |
| `GLASSPIPE_DEMO_TOKEN_BONUS` | 5.0 | 등록 안경 가중 점수(로짓). 상승량보다 커야 합니다 |

- 판정: 창 점수 p를 로짓 L(p)=ln(p/(1−p))로 바꿉니다. 등록하지 않은 송신원은 L(p) ≥ L(t_hi)+상승량일 때만 안경 후보,
  등록 안경은 L(p)+가중 ≥ L(t_hi)+상승량이면 후보입니다. 결과적으로 등록 안경의 임계는 평소보다 (가중−상승량)만큼 낮아
  k-of-n(3/5) 경보가 빨리 켜집니다. t_hi는 번들 값(확률 0.94~0.9999)이라 확률에 바로 더하지 않고 로짓으로 더합니다.
- 경보 규칙(k-of-n·해제)과 자리 추정은 그대로입니다. 사건의 `maxRawScore`는 모델 원점수입니다.
- 켜졌는지·실제 임계(확률)·보정 건수는 `/status`의 `demo`에서 봅니다(`threshold_other`·`threshold_known`·`counts`).
  ID 원문은 로그·`/status`에 나오지 않고 개수만 나옵니다. 탐지기가 미준비면 `active=false`, `reason`이 붙고 평소 판정입니다.
- 켰는데 ID가 없거나, 형식이 틀리거나, 가중 ≤ 상승량이면 분석기가 exit 2로 시작을 거부합니다.
- 기본값 2.0·5.0은 잠정입니다(실측 근거 없음). 시연 전에 등록 안경으로 `threshold_known`이 적당한지 확인합니다.
- ID는 실험 키 HMAC 의사 ID지만 Git·Jira·채팅에 남기지 않고 서버 `.env`나 `/config` 파일에만 둡니다.

```sh
# /srv/signull/dev/.env 에 추가(또는 GLASSPIPE_DEMO_TOKENS_FILE=/config/demo-tokens.txt)
# GLASSPIPE_DEMO_MODE=true
# GLASSPIPE_DEMO_TOKENS=<안경 device_token>
COMPOSE_PROFILES=mqtt,glasses docker compose up -d --no-deps glasses-analyzer
docker compose exec -T glasses-analyzer python -c "import json,urllib.request as u;print(json.load(u.urlopen('http://127.0.0.1:8090/status'))['demo'])"
```

## 롤백·중지

```sh
cd /srv/signull/dev
docker compose stop glasses-analyzer        # 탐지만 즉시 중단. 원본 저장(sensor-bridge→api)은 계속
# 모델 롤백: .env 의 GLASSPIPE_DETECT_BUNDLE_ID·_SHA256 을 직전 값으로 고친 뒤(직전 값은 주석으로 남겨 두기)
COMPOSE_PROFILES=mqtt,glasses docker compose up -d --no-deps glasses-analyzer   # 환경변수가 바뀌어 컨테이너가 다시 만들어집니다
docker compose logs --tail=50 glasses-analyzer
```

- 분석기를 **다시 만드는**(`up`·`build`) 명령은 프로필을 켜야 합니다. 서버 `.env`에는 `COMPOSE_PROFILES`가 없고 deploy.sh가 배포 때만
  넘기므로, 그냥 `docker compose up -d glasses-analyzer`는 분석기가 의존하는 `mosquitto`(프로필 `mqtt`)를 못 찾아
  `No such service: mosquitto`로 실패하고 컨테이너는 이전 설정 그대로 남습니다. `--no-deps`는 브로커를 다시 만들지 않게 합니다.
  `sudo`로 실행하면 앞의 환경변수가 넘어가지 않으므로 `sudo env COMPOSE_PROFILES=mqtt,glasses docker compose ...`로 씁니다.
  `ps`·`exec`·`logs`·`stop`·`rm`은 이미 있는 컨테이너를 다루므로 프로필 없이 됩니다.

- 코드 롤백은 기존 정책대로 되돌림 커밋 머지 → 재배포입니다.
- 완전히 끄려면 `.env`에서 `GLASSPIPE_DETECT_BUNDLE_ID` 줄을 지웁니다. 다음 배포에서 컨테이너가 제거됩니다
  (즉시는 `docker compose rm -sf glasses-analyzer`). 송신함 볼륨 `signull-<env>_glasses-state`는 남습니다.

## 남은 결정·확인

- api 내부 키: 기존 `CONTROL_SERVICE_TOKEN` 재사용으로 결정됐습니다. compose는 이 값만 분석기에 넘깁니다.
  예전 문서의 전용 키 `GLASSES_ANALYZER_API_TOKEN`은 api가 받지 않아 401이 나므로 없앴습니다(LR-04).
  분석기 전용 키를 api가 받게 할지는 별도 결정입니다.
- prod: 브로커가 꺼져 있어(`MQTT_ENABLED` 없음) 분석기도 뜨지 않습니다. prod 운영 여부는 팀 결정.
- readiness 실패를 배포 실패로 볼지, 자원 상한(1 CPU·1 GiB)·보관 120 s — EC2 실측 뒤 조정.
- 서버 로컬 이미지 빌드는 기존 "전용 이미지 없음" 관례와 다릅니다(00-decisions에서 채택, 팀 확인 필요).
