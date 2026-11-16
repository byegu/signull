# Mosquitto 브로커 설정

| 파일 | 쓰는 곳 |
|---|---|
| `mosquitto.local.conf` | 로컬 개발 Compose(`compose.local.yml`). 익명, `127.0.0.1:1884` |
| `mosquitto.server.conf` | 서버(개발) Compose(`compose.server.yml`). 인증·ACL·TLS |
| `acl.server` | 서버 브로커 토픽 ACL |
| (서버에만) `dynamic-security.json` | 자동 발급 계정 목록. 데이터 볼륨 `mosquitto-data`의 `/mosquitto/data/`. 저장소에 없음 |

서버 배포 순서와 서버 1회 설정은 [`docs/infra-setup.md`](../../docs/infra-setup.md)의 "MQTT 브로커" 절에 있습니다.
이 문서는 설정 파일이 무엇을 하는지만 적습니다.

> 이 구성은 S15P31B104-204의 **제안**이며 팀 확인이 필요합니다. 토픽·세션 설정은
> 계약 초안(S15P31B104-108, `docs/sensor-mqtt-contract.md`)을 따르고, 계약이 바뀌면 같이 고칩니다.

## 리스너

| 포트 | 대상 | 노출 | 암호화 |
|---|---|---|---|
| 1883 | 중계기 `sensor-bridge`, 안경 분석기 `glasses-analyzer`, api의 계정 관리(`signull-api`) | Compose 네트워크 안에서만. 호스트로 열지 않음 | 없음 |
| 8883 | 게이트웨이(현장 노트북) | 호스트 `8883` | TLS (nginx와 같은 Let's Encrypt 인증서) |

- 익명 접속은 두 리스너 모두 거부합니다(`allow_anonymous false`).
- 클라이언트 인증서는 요구하지 않습니다. 사용자 이름·비밀번호로 인증합니다.
- 한 PUBLISH 최대 1 MiB(`message_size_limit 1048576`). 넘으면 브로커가 버립니다.
- `persistence true`. 중계기의 지속 세션, QoS 1 미전달분, retained `status`가 재시작 뒤에도 남습니다.

## 계정과 토픽

| 계정 | 사용자 이름 | 권한 |
|---|---|---|
| 게이트웨이(수동 발급) | gatewayId (`[A-Za-z0-9_-]{1,32}`, 자동 발급 형식 제외) | `signull/+/v1/gw/<자기 이름>/up`, `.../status` 발행만 |
| 게이트웨이(자동 발급) | `^pr[0-9]{1,19}-[0-9a-f]{8}$` (`pr<감독관 ID>-<노트북 키 앞 8자리>`) | 위와 같음(같은 `%u` 규칙) |
| 중계기 | `sensor-bridge` (고정) | `signull/+/v1/gw/+/up`, `.../status` 구독만 |
| 안경 탐지 분석기 | `glasses-analyzer` (고정, S15P31B104-213) | `signull/+/v1/gw/+/up`, `.../status` 구독만. 발행 없음 |
| dynsec 관리자 | `signull-api` (고정) | 플러그인 `admin` 역할(`dynsec init` 기본값: `$CONTROL/dynamic-security/#` 관리, `#` 구독 가능, 일반 토픽 발행 불가). api 컨테이너만 씀 |

- ACL 파일에는 사용자 이름을 적지 않고 `%u` 패턴만 씁니다. 그래서 게이트웨이를 늘려도
  ACL은 그대로이고 비밀번호 파일에 계정만 추가합니다.
- 게이트웨이는 다른 gatewayId의 토픽에 발행할 수 없고, 어떤 토픽도 구독할 수 없습니다.
- `cmd` 토픽(서버 → 게이트웨이)은 계약상 v1에서 쓰지 않으므로 ACL에 없습니다.
- `sensor-bridge`·`glasses-analyzer`라는 이름의 게이트웨이는 발급하지 않습니다. 패턴 규칙이 모든 사용자에게 적용되기 때문입니다.
- `glasses-analyzer`는 sensor-bridge와 **독립 구독자**입니다. 브로커가 `up` 사본을 각각 보내므로 분석기 장애·지연이
  저장 경로를 막지 않습니다. 계정 발급은 아래 "비밀값"의 수동 발급 절차와 같고, 비밀번호는 `.env`의
  `GLASSES_ANALYZER_MQTT_PASSWORD`와 같은 값입니다(`openssl rand -hex 24` 권장). 절차는
  [`infra/glasses-analyzer/README.md`](../glasses-analyzer/README.md).
- `acl.server`를 고친 뒤 서버 반영: MR이 `develop`에 머지되어 배포되면 `deploy.sh`가 파일을 복사하고 브로커에
  HUP을 보내 ACL을 다시 읽힙니다(`mosquitto.server.conf`가 그대로일 때, 연결 유지). 손으로 할 때는
  `/srv/signull/<env>/mosquitto/acl`을 고친 뒤 `docker compose kill -s HUP mosquitto`. 이미 붙어 있던
  구독자는 거부됐던 구독을 다시 하지 않을 수 있으므로 `docker compose restart glasses-analyzer`로 다시 구독시킵니다.
- 수동 발급 gatewayId는 자동 발급 형식(`pr`+숫자+`-`+16진수 8자리)을 쓰지 않습니다. 서비스 API가
  같은 이름을 만들면 플러그인 계정이 먼저 인증되어 수동 계정 비밀번호가 안 먹습니다.
- 토픽의 `{env}` 자리는 `+`입니다. 이 브로커는 개발 서버에만 뜨므로, 게이트웨이가
  `dev`가 아닌 env로 보내지 않게 하는 것은 게이트웨이 설정과 중계기 쪽 검사에 맡깁니다.

## 자동 발급 계정 (dynamic security, S15P31B104-207)

현장 노트북 프로그램은 감독관 로그인 뒤 서비스 API(`POST /api/v1/rooms/{roomId}/sensor-gateway-credentials`)로
자기 계정을 받습니다. API가 Mosquitto 내장 dynamic security 플러그인에 계정을 만들고, 로그인 토큰이
만료되면 끕니다(`disableClient`). 운영자가 노트북마다 비밀번호 파일 계정을 만들 필요가 없어집니다.

- 플러그인은 `mosquitto.server.conf`의 `plugin`·`plugin_opt_config_file`로 켭니다. 경로
  `/usr/lib/mosquitto_dynamic_security.so`는 **서버 이미지 안에 있는 것을 확인했습니다**(2026-11-13).
  이때 서버 이미지 `eclipse-mosquitto:2`는 **mosquitto 2.1.2**였습니다. 이 문서의 다른 설명이 2.0.22를
  전제한 곳이 있으므로, 버전이 달라 동작이 갈리는 곳은 아래에 따로 적습니다.
- 인증 순서: 플러그인이 먼저 봅니다. 플러그인에 있는 이름은 플러그인이, 없는 이름은 비밀번호 파일이
  판단합니다. 그래서 `sensor-bridge`·수동 게이트웨이는 지금처럼 동작합니다.
- 자동 발급 계정에는 역할(role)을 주지 않습니다. 토픽 권한은 `acl.server`의 `%u` 패턴 하나로만 정해집니다
  (로컬 2.0.22 빌드로 확인: 역할 없는 계정도 자기 토픽만 발행, 남의 토픽은 PUBACK not authorized).
- 계정 파일 `dynamic-security.json`은 데이터 볼륨에 있고 플러그인이 직접 고쳐 씁니다. 브로커를 다시
  시작해도 남습니다.
- **파일이 없을 때의 동작은 브로커 버전에 따라 다릅니다.** 2.0은 로그에
  `Error loading Dynamic security plugin config: File is not readable - check permissions.`만 찍고 계속 돕니다.
  **2.1은 기본 계정 파일을 스스로 만듭니다.** 2026-11-13 dev 서버(2.1.2)에서 `admin`(`super-admin`)과
  `democlient`(`client` 역할 = `#` 전체 발행·구독)가 생성되고, 생성된 `admin` 비밀번호가 같은 폴더
  `dynamic-security.json.pw`에 **평문**으로 남는 것을 확인했습니다. 둘 다 우리가 쓰지 않는 계정이므로
  서버 1회 준비에서 두 파일을 지우고 `signull-api`만 있는 파일을 새로 만듭니다.
- **`mosquitto_ctrl dynsec init`은 파일이 이미 있어도 거부하지 않고 덮어씁니다**(2.1.2 확인). 자동 발급 계정이
  들어 있는 서버에서 이 명령을 치면 그 계정이 전부 사라집니다. 치기 전에 `listClients`로 확인하십시오.
- 어느 경우든 비밀번호 파일 계정은 정상이고, 자동 발급만 안 됩니다(API가 503).
- **`.env`의 `MQTT_ADMIN_PASSWORD`와 브로커의 `signull-api` 비밀번호가 다르면** api가 60초마다
  `Gateway credential sweep skipped reason=broker error reason=5`를 찍습니다(`reason=5` = not authorised).
  맞추는 방법은 `docs/infra-setup.md`의 "자동 발급 준비" 4번에 있습니다. `MQTT_ADMIN_PASSWORD`가
  아예 비어 있어도 같은 증상입니다(기본값이 빈 문자열이라 빈 비밀번호로 붙습니다).
- 관리자 `signull-api`는 api가 내부 리스너 `mosquitto:1883`으로만 씁니다. 리스너별 인증을 나누지 않으므로
  (`per_listener_settings false`) 8883으로 오는 관리자 접속을 브로커가 막지는 않습니다. 비밀번호를
  `.env`에만 두는 것으로 지킵니다.
- 플러그인 줄을 바꾸는 배포는 HUP이 아니라 재시작이 필요합니다. `deploy.sh`가 직전 배포본과 비교해
  `mosquitto.server.conf`가 바뀌었으면 `docker compose restart mosquitto`, 아니면 HUP을 합니다.

### 서버 1회 준비

`docs/infra-setup.md`의 "MQTT 브로커 → 자동 발급 준비"에 명령이 있습니다. 요약하면
① 플러그인 줄이 들어간 배포 뒤 ② 볼륨 안에 `mosquitto_ctrl dynsec init`으로 파일 생성(관리자
`signull-api`, 비밀번호는 프롬프트, 소유 1883·권한 600) ③ 브로커 재시작 1회 ④ `.env`에
`MQTT_ADMIN_PASSWORD`·`MQTT_PUBLIC_HOST` 추가 뒤 api 재기동입니다.

### 자동 발급 계정 회수

```sh
cd /srv/signull/dev
# 비밀번호는 프롬프트로 입력합니다(.env 의 MQTT_ADMIN_PASSWORD).
docker compose exec mosquitto mosquitto_ctrl -h localhost -p 1883 -u signull-api dynsec listClients
docker compose exec mosquitto mosquitto_ctrl -h localhost -p 1883 -u signull-api dynsec disableClient pr12-1a2b3c4d
docker compose exec mosquitto mosquitto_ctrl -h localhost -p 1883 -u signull-api dynsec deleteClient pr12-1a2b3c4d
```

- `disableClient`는 그 계정의 연결을 끊고 재접속을 막습니다. `deleteClient`는 계정을 지웁니다.
- 감독관이 다시 로그인해 발급을 요청하면 API가 같은 이름을 다시 켜거나 만듭니다. 계속 막으려면
  그 감독관의 고사실 배정·계정을 서비스에서 정리합니다.
- `mosquitto_ctrl`이 "without encryption" 경고를 찍는 것은 컨테이너 안 평문 1883이라서입니다.
- 관리자(`signull-api`)·`sensor-bridge` 같은 규칙 밖 계정은 API의 만료 정리가 건드리지 않습니다.

## 비밀값

비밀번호 파일과 TLS 키는 **저장소에 넣지 않습니다.** 서버의 git 밖 경로에만 둡니다.
비밀번호 파일 경로는 `/srv/signull/<env>/.env`의 `MQTT_PASSWD_FILE`로 지정합니다.

아래는 **수동 발급**(비밀번호 파일) 절차입니다. 실험실 노트북처럼 감독관 로그인 없이 쓰는 게이트웨이와
중계기 계정에 씁니다. 현장 노트북은 위의 자동 발급을 씁니다.

```sh
# 서버에서. 비밀번호는 셸 기록에 남지 않게 프롬프트로 입력합니다.
f=/srv/signull/dev/mqtt/passwd
sudo docker run --rm -it -v "$(dirname "$f")":/p eclipse-mosquitto:2 \
  mosquitto_passwd /p/passwd <gatewayId>       # 파일이 없으면 -c 를 붙여 처음 1회 생성
# 브로커(uid 1883)만 읽게 합니다. 파일을 고칠 때마다 다시 합니다.
sudo chown 1883:1883 "$f" && sudo chmod 600 "$f"
```

계정을 추가·삭제한 뒤에는 브로커에 다시 읽게 합니다(연결은 끊기지 않습니다).

```sh
cd /srv/signull/dev && docker compose kill -s HUP mosquitto
```

## TLS 인증서

- 인증서는 nginx(`infra/nginx/signull.conf`)와 같은
  `/etc/letsencrypt/live/k15b104.p.ssafy.io/{fullchain,privkey}.pem`을 읽기 전용으로 마운트합니다.
  경로는 `.env`의 `MQTT_TLS_CERT`, `MQTT_TLS_KEY`로 바꿀 수 있습니다.
- **운영자 확인 필요**: 컨테이너 안 mosquitto는 `mosquitto` 사용자(uid 1883)로 돕니다.
  Let's Encrypt 개인 키는 보통 root만 읽을 수 있어서, 그대로면 브로커가 키를 못 읽고
  멈출 수 있습니다. 첫 배포 뒤 `docker compose logs mosquitto`로 확인하고, 막히면
  certbot deploy hook으로 키를 git 밖 경로에 uid 1883 소유로 복사한 뒤 `MQTT_TLS_KEY`를
  그 경로로 바꿉니다.
- 인증서가 갱신되면 브로커를 다시 띄워야 새 인증서를 씁니다
  (`docker compose restart mosquitto`). 자동화는 아직 없습니다.

## 검증 상태

| 항목 | 상태 |
|---|---|
| 새 `mosquitto.server.conf`(경로·포트만 바꿈) + 로컬 빌드 mosquitto 2.0.22 + 자체 서명 TLS: 비밀번호 파일 `sensor-bridge` 구독·수동 게이트웨이 발행, `signull-api`가 `mosquitto_rr`로 만든 역할 없는 계정의 TLS 자기 토픽 발행 허용·남의 토픽 거부, 틀린 비밀번호·익명 거부, disable/enable/delete, 재시작 뒤 유지, dynsec 파일 없을 때 기동·기존 계정 정상 | **로컬 통과**(S15P31B104-207). 서버 이미지·Let's Encrypt 인증서로는 미실행 |
| 허용 토픽 발행, 다른 gatewayId 발행 거부, 익명 거부, 중계기 구독 수신, TLS 연결 | **미실행** — 작성 환경에 docker·mosquitto가 없음. 서버 첫 배포 때 확인 필요 |
| 서버(dev, 이미지 2.1.2) 1회 준비: 플러그인 경로 존재·오류 없이 적재, 2.1의 기본 계정 파일 자동 생성, `dynsec init`의 덮어쓰기, `signull-api`만 남은 `600`·`1883:1883` 파일, 비밀번호 파일 계정(`sensor-bridge`) 공존 | **서버 통과**(2026-11-13) |
| api가 `signull-api`로 브로커에 접속 | **서버 통과**(2026-11-13). 브로커 로그에 `u'signull-api'`로 연결 |
| 감독관 로그인 → 계정 자동 발급, 그 계정으로 TLS 발행 | **미실행** — 실제 발급 요청을 해본 적이 없음 |

수동 확인 예시(서버에서, 임시 계정으로):

```sh
# 허용: 자기 토픽
mosquitto_pub -h k15b104.p.ssafy.io -p 8883 --capath /etc/ssl/certs \
  -u gw-test -P "$PW" -t signull/dev/v1/gw/gw-test/up -q 1 -m '{}'
# 거부: 다른 gatewayId (MQTT 5에서는 PUBACK 이유 코드 135, 3.1.1에서는 조용히 버려짐)
mosquitto_pub ... -V mqttv5 -t signull/dev/v1/gw/other/up -q 1 -m '{}'
# 거부: 익명
mosquitto_pub -h k15b104.p.ssafy.io -p 8883 --capath /etc/ssl/certs -t x -m x
```
