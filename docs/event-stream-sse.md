# 사건 실시간 전달 (SSE)

기준 2026-11-10 · [S15P31B104-32](https://ssafy.atlassian.net/browse/S15P31B104-32) · [사건 API 계약](event-api-contract.md)의 "실시간 전달" 행을 SSE로 정한 형식입니다.

## 결정

- STOMP 대신 SSE를 씁니다. 서버 → 화면 한 방향이고, Spring MVC `SseEmitter`와 nginx 위치 하나로 끝납니다.
- 감독관(PROCTOR)도 배정 고사실의 사건을 받습니다.
- severity는 DB CHECK와 같은 `INFO / SUSPICIOUS / HIGH`로 확정입니다.
- 토큰은 URL에 넣지 않습니다. FE는 `EventSource` 대신 `fetch`로 스트림을 읽고 `Authorization` 헤더를 붙입니다.

## 연결

```
GET /api/v1/events/stream
Authorization: Bearer <token>
Accept: text/event-stream
```

| 주체 | 받는 사건 |
| --- | --- |
| PROCTOR | 배정 고사실 (시험 중에도 받음) |
| HALLWAY | 배정 고사실 |
| HQ | 담당 시험 고사실 |
| ORG | 기관 전체 고사실 |

- 승인 대기 감독관은 403, 토큰이 없으면 401입니다. FE는 4xx(408·429 제외)면 다시 연결하지 않습니다.
- 고사실 범위는 연결할 때 계산합니다. 서버가 30분마다 연결을 닫고 FE가 다시 연결하므로 배정 변경·권한 회수는 그때 반영됩니다.
- 응답에 `X-Accel-Buffering: no`를 붙여 nginx 설정을 바꾸기 전에도 버퍼링 없이 전달됩니다.

## 프레임

```
retry: 3000

event: EVENT_CREATED
id: 2f1c0a9e-6c1b-4b7e-9f3a-0d6a1c2e9b11
data: {"messageId":"2f1c0a9e-...","type":"EVENT_CREATED",...}

: ping
```

- 서버는 20초마다 `: ping` 주석을 보냅니다. FE는 60초 동안 아무것도 오지 않으면 끊긴 것으로 보고 다시 연결합니다.
- 놓친 메시지 재전송(`Last-Event-ID`)은 하지 않습니다. 재연결 후 사건 목록(EVENT-01)으로 다시 맞춥니다.
- 사건이 저장·변경된 트랜잭션이 커밋된 **뒤에** 보냅니다.

## 메시지 (`data`)

```json
{
  "messageId": "2f1c0a9e-6c1b-4b7e-9f3a-0d6a1c2e9b11",
  "type": "EVENT_CREATED",
  "occurredAt": "2026-11-10T01:55:10Z",
  "event": {
    "eventId": "301",
    "eventVersion": "4",
    "revision": 3,
    "examId": "1",
    "periodId": "3",
    "sessionId": "101",
    "roomId": "1",
    "roomName": "연동 테스트 A실",
    "severity": "SUSPICIOUS",
    "status": "OPEN",
    "dataKind": "SYNTHETIC",
    "firstObservedAt": "2026-11-10T01:55:02Z",
    "lastObservedAt": "2026-11-10T01:55:10Z",
    "seatCandidates": [
      { "seatId": "s-12", "seatLabel": "C3", "score": 0.7 },
      { "seatId": "s-11", "seatLabel": "C2", "score": 0.35 }
    ],
    "message": null
  }
}
```

| 필드 | 규칙 |
| --- | --- |
| `type` | `EVENT_CREATED` / `EVENT_UPDATED` / `ACTION_RECORDED` |
| `event` | 매번 사건 전체. FE는 받은 뒤 다시 조회하지 않습니다 |
| ID | 양의 BIGINT 십진 문자열 |
| `eventVersion` | `detection_event.version` 십진 문자열. 같은 `eventId`에서 같거나 낮으면 FE가 무시합니다 |
| `revision` | 분석 결과 버전. `eventVersion`과 따로 움직입니다 |
| `roomId` | 필수. 감독관 화면이 배정 고사실인지 이 값으로 봅니다 |
| `severity` | `INFO` / `SUSPICIOUS` / `HIGH` |
| `status` | `OPEN` / `REVIEWING` / `RELAYED` / `CLOSED` |
| `seatCandidates` | `null`은 위치 미산출, `[]`은 후보 없음. `score`는 상대 점수이고 확률이 아닙니다 |
| `message` | 감독관에게 그대로 보여 줄 문구(선택) |
| `ACTION_RECORDED` | `"action": { "actionId": "701", "actionType": "HQ_ACK" }`를 더 붙입니다 |

## FE 처리 (`frontend/src/lib/signalAlerts.ts`)

- `SseSignalSource`가 읽고 `ServerEventParser`가 해석합니다. 서버 계정 감독관 화면에서만 연결합니다.
- 처음 받은 사건이거나 severity가 올라간 갱신만 토스트·알림음을 냅니다. 처음 받았는데 `CLOSED`면 띄우지 않습니다.
- 끊기면 3초 뒤 다시 연결하고, 계속 실패하면 1분까지 간격을 늘립니다.

## 개발 서버에서 직접 보내 보기

`POST /api/v1/dev/events/publish`는 받은 메시지를 DB에 저장하지 않고 연결된 화면에 그대로 보냅니다. `signull.dev-proctor.enabled=true`(개발 Compose)에서만 열리고, 로그인한 주체와 같은 기관의 고사실에만 보낼 수 있습니다.

1. 화면: 개발 서버 감독관 계정으로 로그인해 둡니다. 감독관 화면이 스트림에 연결됩니다.
2. 토큰: `POST /api/v1/auth/organization/login`(기관) 또는 `POST /api/v1/auth/dev/proctor/login`(감독관)의 `data.accessToken`을 Bearer로 씁니다.
3. 보내기: body는 위 메시지 형식입니다. `messageId`·`type`·`occurredAt`은 빼면 서버가 채웁니다. `event.roomId`는 화면 감독관의 배정 고사실이어야 합니다.

```json
{"event":{"eventId":"301","eventVersion":"1","roomId":"1","severity":"HIGH","status":"OPEN",
 "lastObservedAt":"2026-11-10T09:00:00Z","seatCandidates":[{"seatLabel":"C3","score":0.7}],"message":null}}
```

응답 `data.delivered`는 받은 연결 수입니다. 0이면 그 고사실을 보는 화면이 없습니다. 같은 `eventId`를 다시 띄우려면 `eventVersion`을 올리고 `severity`를 높이거나 `eventId`를 바꿉니다(FE 표시 규칙). 400은 `event.roomId` 형식, 403은 다른 기관 고사실입니다.

## nginx

`infra/nginx/signull.conf`의 `/api/v1/events/stream` 위치가 버퍼링을 끄고 읽기 제한을 1시간으로 둡니다. 설정은 CD가 반영하지 않으므로 서버에 직접 적용합니다([infra-setup](infra-setup.md)). 적용 전에도 응답 헤더로 버퍼링이 꺼지고, 20초 ping이 기본 읽기 제한(60초)보다 짧아 연결이 유지됩니다.
