# 현장 노트북 MQTT 계정 자동 발급 API

Jira **S15P31B104-207**. 현장 노트북 프로그램이 감독관 로그인 토큰으로 센서 게이트웨이용 MQTT 계정을 받아, 사람이 브로커 계정을 미리 만들지 않아도 관측 전송을 시작하게 한다.
공통 계약(브로커·서버·노트북)은 오케스트레이터 문서 `207-contract.md`를 따른다. 브로커 설정은 `infra/mosquitto/`(S15P31B104-207 브로커 작업)에서 다룬다.

```
노트북 프로그램 ─POST /api/v1/rooms/{roomId}/sensor-gateway-credentials (감독관 JWT)─▶ service-api
service-api ─MQTT $CONTROL/dynamic-security/v1 (관리자 signull-api, 내부 1883)─▶ mosquitto dynamic security
노트북 ─MQTT 8883 TLS (발급 계정)─▶ signull/{env}/v1/gw/{gatewayId}/up|status 에만 발행 (acl_file %u 규칙)
```

## 결정(사용자 확정, 팀 리뷰 필요)

- 발급 대상: 배정 고사실이 있는 감독관(`OPERATOR`이고 역할 `PROCTOR`·`HALLWAY`)만. 기관·본부·승인 대기는 403.
- 게이트웨이 ID: 서버가 감독관·노트북 기준으로 만든다. `pr{담당자ID}-{deviceKey 앞 8자리}`, 정규식 `^pr[0-9]{1,19}-[0-9a-f]{8}$`.
  **수동(비밀번호 파일) 게이트웨이 ID는 이 형식을 쓰면 안 된다.** 만료 정리가 이 형식만 골라 끈다.
- 만료: 로그인 토큰 수명(`auth.jwt.access-token-ttl`, 환경변수 `AUTH_ACCESS_TOKEN_TTL`)과 같다.

## 요청

```http
POST /api/v1/rooms/{roomId}/sensor-gateway-credentials
Authorization: Bearer <감독관 접근 토큰>   # POST /api/v1/auth/proctor/login 결과
Content-Type: application/json

{"deviceKey": "1a2b3c4d5e6f7a8b"}
```

- `deviceKey`: 노트북이 처음 한 번 만들어 설정 파일에 보관하는 16자리 소문자 hex(`^[0-9a-f]{16}$`). 비밀값이 아니다.
- 권한: 센서 상태 보고(`PUT /api/v1/rooms/{roomId}/sensor-heartbeats`)와 같은 고사실 규칙(`ROOM_READ`, 현재 배정)에 더해 역할을 `PROCTOR`·`HALLWAY`로 제한한다. 시험 중에도 발급한다.

## 응답 200

`Cache-Control: no-store`. 비밀번호는 이 응답에만 있고 서버 DB·로그에는 남지 않는다.

```json
{
  "data": {
    "host": "k15b104.p.ssafy.io", "port": 8883, "tls": true, "env": "dev",
    "gatewayId": "pr12-1a2b3c4d", "username": "pr12-1a2b3c4d",
    "password": "<43자 base64url>", "expiresAt": "2026-11-13T12:00:00Z"
  },
  "meta": {"requestId": "…", "serverTime": "…"}
}
```

- 처음이면 dynsec `createClient`(역할 없음). 이미 있으면(`Client already exists`) 한 요청으로 `setClientPassword` → `modifyClient{textname}` → `enableClient`.
  비밀번호를 바꾸면 **브로커가 그 계정의 기존 연결을 끊는다.** 노트북은 새 값으로 다시 접속한다.
- 비밀번호: SecureRandom 32바이트 base64url(패딩 없음).
- `expiresAt` = 서버 시각 + 토큰 수명(초 단위로 자름). dynsec `textname`에 `signull exp=<epoch초> room=<roomId>`로 남긴다.

## 오류

| 상태 | `error.code` | 경우 |
|---|---|---|
| 400 | `INVALID_REQUEST` | `deviceKey` 형식, 본문 없음, `roomId`가 숫자 ID가 아님 |
| 401 | `AUTH_REQUIRED` | 토큰 없음·만료 |
| 403 | `ACCESS_DENIED` | 감독관·복도가 아님, 배정되지 않은 고사실, **없는 고사실**(다른 고사실 API처럼 존재를 드러내지 않음) |
| 503 | `MQTT_CREDENTIAL_UNAVAILABLE` | 설정 비어 있음(아래 세 값 중 하나), 브로커 연결 실패·시간 초과·dynsec 오류 응답 |

## 만료 정리

`MQTT_CREDENTIAL_SWEEP`(기본 60 s)마다 `listClients verbose` → 이름이 위 형식이고, textname의 `exp`가 지금보다 이전이고, 꺼지지 않은 계정만 `disableClient`.
꺼진 계정은 연결이 끊기고 다시 접속할 수 없다. 같은 노트북이 다시 발급받으면 켜진다.
관리자·수동 계정·형식 밖 textname은 건드리지 않는다. 설정이 비어 있으면 아무것도 하지 않는다. 브로커 장애면 다음 주기에 다시 한다.
계정은 지우지 않는다(감독관·노트북 수만큼만 남음). 지울 필요가 생기면 별도로 정한다.

## 설정

서버 `/srv/signull/<env>/.env` → api 컨테이너는 `env_file`로 받는다. 비밀값은 커밋하지 않는다.

| 환경변수 | 기본 | 뜻 |
|---|---|---|
| `MQTT_ADMIN_URL` | `tcp://mosquitto:1883` | dynsec 관리 접속(내부망 평문 리스너만) |
| `MQTT_ADMIN_USERNAME` | `signull-api` | dynsec 관리자 |
| `MQTT_ADMIN_PASSWORD` | (빈 값 → 기능 꺼짐, 503) | 비밀값 |
| `MQTT_PUBLIC_HOST` | (빈 값 → 503) | 노트북이 접속할 주소 |
| `MQTT_PUBLIC_PORT` | `8883` | |
| `MQTT_PUBLIC_TLS` | `true` | 응답 `tls`. 로컬 평문 브로커 시험용으로만 `false` (계약 표 밖 추가 항목) |
| `SIGNULL_ENV` | (빈 값 → 503) | `local`·`dev`·`prod`. 토픽 `{env}`, 센서 중계기와 같은 값. 다른 값이면 서버가 기동하지 않는다 |
| `MQTT_ADMIN_TIMEOUT` | `PT3S` | 관리 연결·구독·발행·응답 대기 각 단계 한도 |
| `MQTT_CREDENTIAL_SWEEP` | `PT60S` | 만료 정리 주기 |

## 구현 메모

- MQTT 클라이언트: Eclipse Paho `org.eclipse.paho.client.mqttv3:1.2.5`(EPL-2.0/EDL-1.0, 전이 의존성 없음). 관리 요청 몇 개만 보내므로 직접 MQTT 구현보다 검증된 라이브러리를 택했다.
- 요청마다 짧은 관리자 연결(MQTT 3.1.1, clean session, 임의 client ID)을 열고 닫는다. 브로커는 `$CONTROL` 응답을 요청한 클라이언트에게만 보낸다.
  3.1.1에는 상관 ID가 없어 명령마다 dynsec `correlationData`를 붙여 대조하고, 한 서버 안에서는 관리 요청을 하나씩만 보낸다.
  발급과 만료 정리도 서로 직렬화해 정리 작업이 방금 갱신한 계정을 옛 목록으로 끄지 않게 한다. **api 서버가 여러 대가 되면 이 직렬화는 서버 간에 적용되지 않는다.**
- 브로커 로그의 dynsec 명령 기록은 비밀번호를 `*****`로 가린다(mosquitto 2.0.22 로컬 확인).
- 코드: `backend/src/main/java/com/signull/service/gateway/`.

## 검증

- 단위: `./gradlew test --tests 'com.signull.service.gateway.*'` — ID·기기 키 검증, 역할(PROCTOR·HALLWAY 허용, ORG·HQ·승인 대기 403), 명령 JSON·이미 있음 경로, 503, 만료 계정 선택.
- 통합(Docker 필요, `integrationTest`): `GatewayCredentialBrokerIntegrationTest`(eclipse-mosquitto:2, 서버와 같은 `infra/mosquitto/acl.server`), `GatewayCredentialApiIntegrationTest`(PostgreSQL + mosquitto, HTTP).
- Docker 없이 직접 띄운 mosquitto 2.0.x: `SIGNULL_TEST_MQTT_URL=tcp://127.0.0.1:<port> ./gradlew test --tests '*GatewayCredentialLocalBrokerTest'`.
  브로커는 `src/test/resources/mosquitto/`의 dynsec 파일(시험 전용 관리자 비밀번호, 쓰기 가능한 복사본)·`passwd`(시험 전용 `sensor-bridge`)와 `infra/mosquitto/acl.server`를 쓴다.
