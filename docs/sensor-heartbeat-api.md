# 현장 수집기 센서 상태 보고 API

Jira **S15P31B104-197**. 실험실 핸드오프(2026-11-12) 기준, 현장 노트북이 모은 센서 연결 상태를 서비스 서버에 올리고 감독관 센서 연결 화면(B-07)에 표시한다.
MQTT 수집(S15P31B104-23·108)이 준비되기 전의 **HTTP 중계 경로**이며, MQTT 계약이 정해지면 대체·병행 여부를 다시 정한다.

```
센서 OBS-B01~B04 ─UDP─▶ 노트북 make live (GET /health)
   └ infra/sensor-forwarder/forward.py (1초) ─PUT /api/v1/collector/sensor-heartbeats─▶ service-api ─▶ sensor_node
센서 ─UDP─▶ Windows 바탕화면 프로그램(signull_sensor.pyw, 감독관 로그인) ─PUT /api/v1/rooms/{roomId}/sensor-heartbeats─▶ service-api
frontend 센서 연결 화면 ─GET /api/v1/sensors?roomId= (1초 폴링)─▶ service-api
```

## 결정(사용자 확인, 2026-11-12)

- `nodeUid` = 실험실 `observer_id`(예: `OBS-B01`). 받침 `S1`~ 마다 BLE `OBS-B0k`(라벨 `Bk`)와 와이파이 `OBS-W0k`(라벨 `Wk`). 화면은 라벨 숫자를 받침 번호로 읽어 같은 받침으로 묶는다(`installNo`·`groupByStand`).
- 개발 DB 정리: `psql -v room='<고사실 이름>' -f infra/provision-lab-sensors.sql` — 장부 보드(B·W)를 지정 고사실에 `Bk`·`Wk` 로, 장부 밖 센서는 고사실에서 뺌(2026-11-12 결정).
- 노트북이 판정한 상태를 그대로 저장한다. 저장 시 서버는 지연·오프라인 임계값을 계산하지 않는다(조회 응답의 만료 처리는 아래 "전달기가 멈추면" 항목 참고. live `live.health` 의 stale 3 s·offline 10 s 는 **실측 전 시작값**, G-28 미결정).
- 재연결·센서 제외는 서버 계약이 없어 화면 상태로만 처리한다(세션 센서 제외 API는 501).

## 요청

```http
PUT /api/v1/collector/sensor-heartbeats
Authorization: Bearer <CONTROL_SERVICE_TOKEN>
Content-Type: application/json
```

```json
{
  "schemaVersion": 1,
  "reportedAt": "2026-11-12T03:00:00.000Z",
  "nodes": [
    {"nodeUid": "OBS-B01", "status": "ONLINE", "lastReceivedAt": "2026-11-12T02:59:59.500Z"},
    {"nodeUid": "OBS-B03", "status": "OFFLINE", "lastReceivedAt": null}
  ]
}
```

- 경로: 노트북이 서버 밖에 있어 nginx 가 여는 `/api/` 아래에 둔다. 사용자 JWT 체인이 아닌 내부 서비스 체인(`ControlConfiguration`)이 처리한다.
- 인증: 분석 서비스와 같은 `control.service-token`(32자 이상, 환경변수 `CONTROL_SERVICE_TOKEN`). 사용자 JWT 로는 접근할 수 없다. 키 값은 문서·커밋·로그에 남기지 않는다.
- `status`: `ONLINE`(live online) / `DELAYED`(live stale) / `OFFLINE`(live offline, `/health` 에 없음, live 조회 실패).
- `nodeUid`: `[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}`. MAC·기기 이름 원문을 넣지 않는다. 한 요청에 1~100개, 중복 불가.
- 시각: ISO8601 오프셋 포함. `reportedAt` 필수, `lastReceivedAt` 은 null 가능. 서버 시각 + `control.clock-skew`(기본 5 s)보다 미래면 거부.

## 감독관 로그인 경로 (현장 노트북 프로그램)

```http
PUT /api/v1/rooms/{roomId}/sensor-heartbeats
Authorization: Bearer <감독관 접근 토큰>   # POST /api/v1/auth/proctor/login {name, personalCode} 결과
```

- 서버 전용 키를 현장 노트북에 두지 않으려고 둔 경로다(2026-11-12 사용자 요청). 본문·검증·저장 규칙은 위와 같다.
- 권한: `ROOM_READ` 로 그 고사실에 접근할 수 있는 주체(기관·배정 본부·배정 감독관·복도). 상태 보고는 배치·설정을 바꾸지 않는 연결 관측 전달이라 시험 중에도 받는다.
- 범위: 그 고사실·기관의 등록 센서만 갱신한다. 다른 고사실의 같은 UID 는 `unknown` 으로 돌려준다. 접근 불가 고사실 403, 토큰 없음·만료 401.
- 같은 감독관 토큰으로 MQTT 관측 전송 계정도 받는다: [현장 노트북 MQTT 계정 자동 발급 API](sensor-gateway-credential-api.md)(S15P31B104-207).
- 프로그램은 `/me` 의 `roomIds` 가 하나면 자동으로, 여럿이면 감독관이 고른 고사실로 보낸다. 토큰이 만료되면(개발 서버 15분) 저장된 이름·코드로 다시 로그인하고, 이름·코드가 틀리면 다시 입력할 때까지 로그인을 반복하지 않는다.

## 저장 규칙

| 컬럼 | 값 |
|---|---|
| `status` | 보고 값 |
| `observed_at` | `lastReceivedAt`(노트북이 마지막으로 데이터를 받은 시각). null 이면 기존 값 유지 |
| `last_seen_at` | `ONLINE`·`DELAYED` 이면 서버 수신 시각, `OFFLINE` 이면 기존 값 유지 |
| `heartbeat_at` | 변경하지 않음(노드 자체 heartbeat 계약 아님) |

- 등록되지 않은 `nodeUid` 는 만들지 않고 응답 `unknown` 에 돌려준다. 기관 범위는 `node_uid` UNIQUE 로 정해진다.
- 형식 오류가 하나라도 있으면 400 `INVALID_REQUEST` 이고 아무것도 저장하지 않는다.
- 같은 노드의 보고 순서 역전(fencing)은 다루지 않는다. 전달기 1개가 순서대로 보내는 것을 전제로 한다.

## 응답

```json
{"data": {"updated": ["OBS-B01"], "unknown": [], "receivedAt": "2026-11-12T03:00:00.120Z"}, "meta": {"requestId": "…", "serverTime": "…"}}
```

| HTTP / code | 상황 |
|---|---|
| 200 | 반영(일부 `unknown` 포함 가능) |
| 400 INVALID_REQUEST | 스키마·상태·UID·시각 오류 |
| 401 AUTH_REQUIRED | 키 없음·불일치·사용자 JWT |

## 알려진 한계·후속

- 전달기가 멈추면 DB에는 마지막 상태(예: ONLINE)가 그대로 남는다. 센서 목록(`GET /api/v1/sensors`)과 고사실 상세(`GET /api/v1/rooms/{roomId}`)는 `last_seen_at`이 `signull.sensor.heartbeat-stale`(기본 `PT15S`)보다 오래된 `ONLINE`·`DELAYED`를 `OFFLINE`으로 응답한다(LR-11, S15P31B104-213). 기본값 근거: 노트북 보고 주기 `report_s=1s`의 15배이고, 노트북 자체 `offline_s=10s`와 한 주기 최악 지연(HTTP 제한 5 s × 2 + 1 s)보다 길다. 실측 후 조정 가능한 시작값이며, 준비 증거 신선도 `control.heartbeat-max-age`와는 별개다.
- MQTT 운영 보안(TLS·계정·ACL), 최소 센서 수, 좌표계 변환은 이번 범위에서 정하지 않았다.
- 실측·합성·재생 구분: 이 경로는 실물 센서 연결 상태만 다룬다. `make live SOURCE=replay` 로 보낸 상태는 실측이 아니다.
