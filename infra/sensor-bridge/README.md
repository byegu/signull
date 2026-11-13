# 센서 MQTT → 서비스 REST 임시 중계기 (S15P31B104-205)

브로커의 게이트웨이 `up` 묶음을 받아 서비스 서버 `PUT /internal/v1/sensor-batches`로 넘깁니다.
분석 서버가 생기기 전까지 쓰는 **임시** 구성입니다. 분석 서버가 MQTT 구독을 맡으면 없앱니다.

```
게이트웨이(agent.py · make live) ─MQTT up─▶ mosquitto ─▶ sensor-bridge ─PUT /internal/v1/sensor-batches─▶ api ─▶ sensor_ingest_*
```

- 토픽·페이로드: 센서 MQTT 계약 초안([S15P31B104-108](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/101))
- 서비스 API: `docs/sensor-ingest-api.md`([S15P31B104-23](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/137))
- 검증·저장·중복 제거는 서비스 서버가 합니다. 중계기는 **이름 변환·전달·재시도만** 합니다.

> 아래 구성값(clean start 끔, 세션 만료 3600 s, keepalive 30 s, 응답별 ACK 규칙)은 작업자 제안이며 팀 확인이 필요합니다.

## 동작

| 항목 | 값 |
|---|---|
| 구독 | `signull/{env}/v1/gw/+/up`, `signull/{env}/v1/gw/+/status` (QoS 1) |
| MQTT | 5, clean start 끔, 세션 만료 3600 s, keepalive 30 s, Receive Maximum 20, 수동 ACK |
| 브로커 계정 | `sensor-bridge` (ACL: `up`·`status` 읽기만) |
| 서비스 인증 | `Authorization: Bearer $CONTROL_SERVICE_TOKEN` (서비스 서버 `control.service-token`과 같은 값) |

`up` 머리말 변환 — `items`는 게이트웨이 JSONL 줄 그대로 넘깁니다.

| MQTT `up` | 서비스 묶음 |
|---|---|
| `v` | `schemaVersion` |
| `gateway_id` | `gatewayId` |
| `gw_boot_id` | `gwBootId` |
| `seq` | `seq` |
| `data_kind` | `dataKind` |
| `record_file` | `recordFile` |
| `record_from` | `recordFrom` |
| `t_publish_ms` | `publishedAt` (UTC ISO 8601, ms) |
| `items` | `items` |

응답별 처리

| 서비스 응답 | 처리 |
|---|---|
| 200 (`duplicate: true` 포함) | PUBACK |
| 400 | `error.details.reason`을 로그에 남기고 PUBACK. 다시 보내지 않음 |
| 409 | 경고 로그 후 PUBACK |
| 401 · 404 · 5xx · 그 밖 · 연결 실패 | PUBACK 하지 않고 같은 묶음을 1 s → 60 s 지수 백오프로 다시 보냄 |

- 묶음은 한 번에 하나씩 받은 순서대로 처리합니다. 재시도 중에는 뒤 묶음도 기다립니다(Receive Maximum만큼 브로커가 더 보내지 않음).
- 재시도 중 연결이 끊기면 브로커가 세션에 남긴 묶음을 다음 연결에 다시 보냅니다. 같은 묶음이 두 번 가도 서비스 서버가 `(gatewayId, gwBootId, seq)`로 한 번만 저장합니다.
- 토픽의 `{gatewayId}`와 페이로드 `gateway_id`가 다르면 버리고 `topic_payload_mismatch`로 셉니다. JSON 객체가 아닌 메시지도 버리고 셉니다.
- `status`(online/offline)는 로그와 계수로만 남기고 저장하지 않습니다.
- 계수는 `BRIDGE_STATS_INTERVAL_S`(기본 60 s)마다 로그 한 줄로 냅니다.
- 토큰·비밀번호, `items` 내용(센서 관측)은 로그에 남기지 않습니다. 게이트웨이 ID·seq·이유 코드·건수만 남깁니다.

## 설정 (환경변수만)

| 이름 | 기본 | 설명 |
|---|---|---|
| `SIGNULL_ENV` | (필수) | 토픽의 `{env}`: `local` `dev` `prod` |
| `CONTROL_SERVICE_TOKEN` / `_FILE` | (필수) | 서비스 서버 내부 키. `_FILE`이면 파일에서 읽음 |
| `SERVICE_BASE_URL` | `http://api:8080` | 서비스 서버 주소(Compose 내부망) |
| `MQTT_HOST` · `MQTT_PORT` | `mosquitto` · `1883` | 브로커 내부 listener |
| `MQTT_USERNAME` | `sensor-bridge` | 빈 값이면 익명 |
| `MQTT_PASSWORD` / `_FILE` | 없음 | 브로커 비밀번호 |
| `MQTT_CLIENT_ID` | `signull-sensor-bridge-{env}` | 세션 유지 키라 고정값이어야 함 |
| `MQTT_TLS_CA` | 없음 | TLS listener에 붙을 때 CA 파일 |
| `MQTT_KEEPALIVE_S` · `MQTT_SESSION_EXPIRY_S` · `MQTT_RECEIVE_MAXIMUM` | `30` · `3600` · `20` | |
| `BRIDGE_HTTP_TIMEOUT_S` | `10` | |
| `BRIDGE_RETRY_INITIAL_S` · `BRIDGE_RETRY_MAX_S` | `1` · `60` | 재시도 간격 |
| `BRIDGE_STATS_INTERVAL_S` · `BRIDGE_LOG_LEVEL` | `60` · `INFO` | |

## 실행·시험

```bash
cd infra/sensor-bridge
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest -v          # 브로커 없이: 변환, 응답 코드별 ACK·재시도(가짜 http.server)

# 로컬 브로커(compose.local 의 mosquitto, 127.0.0.1:1884, 익명)와 로컬 서비스 서버로
SIGNULL_ENV=local MQTT_HOST=127.0.0.1 MQTT_PORT=1884 MQTT_USERNAME= \
SERVICE_BASE_URL=http://127.0.0.1:8080 CONTROL_SERVICE_TOKEN=... .venv/bin/python bridge.py
```

## 한계·남은 것

- 서비스 서버에 `/internal/v1/sensor-batches`가 없으면(!137 병합 전) 404가 나고 중계기는 재시도만 반복합니다.
- 세션 출처와 묶음 출처 비교(`data_kind_mismatch`), 게이트웨이↔세션 연결, 게이트웨이 상태 저장, 보존 기간은 정책이 정해지지 않아 하지 않습니다.
- 계수는 프로세스 안에만 있고 재시작하면 0부터입니다. 메트릭 수집기는 붙이지 않았습니다.
- 서버가 계속 401·5xx를 내면 그 묶음에서 멈춰 있습니다. 로그의 `up_retry` 계수로 확인합니다.
