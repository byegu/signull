# Mosquitto 브로커 설정

| 파일 | 쓰는 곳 |
|---|---|
| `mosquitto.local.conf` | 로컬 개발 Compose(`compose.local.yml`). 익명, `127.0.0.1:1884` |
| `mosquitto.server.conf` | 서버(개발) Compose(`compose.server.yml`). 인증·ACL·TLS |
| `acl.server` | 서버 브로커 토픽 ACL |

서버 배포 순서와 서버 1회 설정은 [`docs/infra-setup.md`](../../docs/infra-setup.md)의 "MQTT 브로커" 절에 있습니다.
이 문서는 설정 파일이 무엇을 하는지만 적습니다.

> 이 구성은 S15P31B104-204의 **제안**이며 팀 확인이 필요합니다. 토픽·세션 설정은
> 계약 초안(S15P31B104-108, `docs/sensor-mqtt-contract.md`)을 따르고, 계약이 바뀌면 같이 고칩니다.

## 리스너

| 포트 | 대상 | 노출 | 암호화 |
|---|---|---|---|
| 1883 | 중계기 `sensor-bridge` | Compose 네트워크 안에서만. 호스트로 열지 않음 | 없음 |
| 8883 | 게이트웨이(현장 노트북) | 호스트 `8883` | TLS (nginx와 같은 Let's Encrypt 인증서) |

- 익명 접속은 두 리스너 모두 거부합니다(`allow_anonymous false`).
- 클라이언트 인증서는 요구하지 않습니다. 사용자 이름·비밀번호로 인증합니다.
- 한 PUBLISH 최대 1 MiB(`message_size_limit 1048576`). 넘으면 브로커가 버립니다.
- `persistence true`. 중계기의 지속 세션, QoS 1 미전달분, retained `status`가 재시작 뒤에도 남습니다.

## 계정과 토픽

| 계정 | 사용자 이름 | 권한 |
|---|---|---|
| 게이트웨이 | gatewayId (`[A-Za-z0-9_-]{1,32}`) | `signull/+/v1/gw/<자기 이름>/up`, `.../status` 발행만 |
| 중계기 | `sensor-bridge` (고정) | `signull/+/v1/gw/+/up`, `.../status` 구독만 |

- ACL 파일에는 사용자 이름을 적지 않고 `%u` 패턴만 씁니다. 그래서 게이트웨이를 늘려도
  ACL은 그대로이고 비밀번호 파일에 계정만 추가합니다.
- 게이트웨이는 다른 gatewayId의 토픽에 발행할 수 없고, 어떤 토픽도 구독할 수 없습니다.
- `cmd` 토픽(서버 → 게이트웨이)은 계약상 v1에서 쓰지 않으므로 ACL에 없습니다.
- `sensor-bridge`라는 이름의 게이트웨이는 발급하지 않습니다. 패턴 규칙이 모든 사용자에게 적용되기 때문입니다.
- 토픽의 `{env}` 자리는 `+`입니다. 이 브로커는 개발 서버에만 뜨므로, 게이트웨이가
  `dev`가 아닌 env로 보내지 않게 하는 것은 게이트웨이 설정과 중계기 쪽 검사에 맡깁니다.

## 비밀값

비밀번호 파일과 TLS 키는 **저장소에 넣지 않습니다.** 서버의 git 밖 경로에만 둡니다.
비밀번호 파일 경로는 `/srv/signull/<env>/.env`의 `MQTT_PASSWD_FILE`로 지정합니다.

계정 발급 API는 만들지 않습니다(담당자 인증 정책 미정). 서버 운영자가 직접 만듭니다.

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
| 허용 토픽 발행, 다른 gatewayId 발행 거부, 익명 거부, 중계기 구독 수신, TLS 연결 | **미실행** — 작성 환경에 docker·mosquitto가 없음. 서버 첫 배포 때 확인 필요 |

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
