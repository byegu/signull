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
- 놓친 메시지 재전송(`Last-Event-ID`)은 하지 않습니다. 저장된 사건은 사건 목록(EVENT-01, 사건 ID 오름차순)으로 다시 읽습니다.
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

- `SseSignalSource`가 읽고 `ServerEventParser`가 해석합니다. 서버 계정 감독관과 본부·기관 화면이 연결합니다. 본부·기관은 서버가 범위를 정하므로 화면에서 고사실을 다시 거르지 않습니다.
- 메시지를 받을 때마다 `window`에 `signull:event-received`를 보내고, 기관 고사실 상세가 이를 듣고 사건 목록을 바로 다시 읽습니다.
- 처음 받은 사건이거나 severity가 올라간 갱신만 토스트·알림음을 냅니다. 처음 받았는데 `CLOSED`면 띄우지 않습니다.
- 끊기면 3초 뒤 다시 연결하고, 계속 실패하면 1분까지 간격을 늘립니다.

## 개발 서버에서 직접 넣어 보기

`POST /api/v1/dev/events/publish`는 받은 사건을 고사실 세션의 `detection_event`에 저장하고, 커밋 뒤 연결된 화면에 보냅니다(`EventStore`). `signull.dev-proctor.enabled=true`(개발 Compose)에서만 열리고, 로그인한 주체와 같은 기관의 고사실에만 넣을 수 있습니다. 보는 화면이 없어도 저장되며, 기관 대시보드 고사실 상세가 고사실 사건 목록(`GET /api/v1/rooms/{roomId}/events`, 시험 선택 불필요, 저장과 같은 규칙의 현재 세션 — 진행 중 세션, 없으면 가장 최근 세션 — 사건만)을 읽고 끝나지 않은 사건의 첫 좌석 후보를 평면도에 번호로 표시합니다. 목록 항목에는 `roomId`·`seatCandidates`·`message`가 함께 옵니다. 감독관도 배정 고사실은 시험 중에도 배치(ROOM_READ)·사건 목록(EVENT_READ)을 읽을 수 있고, 감독관 홈의 "실시간 탐지"가 같은 목록과 평면도를 보여 줍니다. 준비 쓰기(배치 편집 등)는 시험 중에 계속 막힙니다(`AccessPolicy.PROCTOR_LIVE`).

1. 토큰: `POST /api/v1/auth/organization/login`(`{"loginId","password"}`) 또는 `POST /api/v1/auth/dev/proctor/login`(`{"name","accessCode"}`)의 `data.accessToken`을 Bearer로 씁니다.
2. 고사실: `GET /api/v1/rooms`(기관) 또는 `GET /api/v1/me`의 `roomIds`(감독관)에서 고릅니다. 그 고사실에 교시 세션이 있어야 합니다(`POST /api/v1/periods/{periodId}/sessions`).
3. 보내기:

```json
{"event":{"eventId":"a-301","roomId":"1","severity":"HIGH","status":"OPEN",
 "lastObservedAt":"2026-11-10T09:00:00Z","seatCandidates":[{"seatLabel":"C3","score":0.7}],"message":null}}
```

| 입력 | 규칙 |
| --- | --- |
| `eventId` (또는 `sourceEventId`) | 분석 쪽 원본 사건 ID, 100자 이하. 같은 세션에서 같은 값이면 새 사건이 아니라 갱신(revision·version +1, `EVENT_UPDATED`) |
| `roomId` | 필수 |
| `sessionId` | 선택. 없으면 그 고사실의 진행 중 세션, 없으면 가장 최근 세션 |
| `severity` | 필수, `INFO` / `SUSPICIOUS` / `HIGH` |
| `status` | 선택, 기본 `OPEN` |
| `lastObservedAt` | 선택, 기본 서버 시각 |
| `seatCandidates`·`message` | 그대로 `analysis_json`에 저장하고 메시지에 싣습니다 |

응답 `data`는 `messageId`·`type`·`eventId`(DB 사건 ID)·`eventVersion`·`sessionId`·`delivered`(받은 연결 수)입니다. 400은 입력 형식, 403은 다른 기관 고사실, 409 `SESSION_REQUIRED`는 고사실에 세션이 없는 경우입니다. 감독관 화면 알림은 처음 저장된 사건이거나 severity가 올라간 갱신일 때만 뜹니다(FE 표시 규칙).

## nginx

`infra/nginx/signull.conf`의 `/api/v1/events/stream` 위치가 버퍼링을 끄고 읽기 제한을 1시간으로 둡니다. 설정은 CD가 반영하지 않으므로 서버에 직접 적용합니다([infra-setup](infra-setup.md)). 적용 전에도 응답 헤더로 버퍼링이 꺼지고, 20초 ping이 기본 읽기 제한(60초)보다 짧아 연결이 유지됩니다.
