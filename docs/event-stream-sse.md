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
- `ACTION_RECORDED`의 메모(`note`)·기록자 이름도 같은 범위로 갑니다. 이 범위는 조치 이력 조회(`GET /events/{eventId}/actions`, EVENT_READ)와 같아서, 이력을 볼 수 없는 사람에게 메모가 가지 않습니다.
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
| `ACTION_RECORDED` | 사건 조치가 저장되면 커밋 뒤에 보냅니다(`EventActionService`). `event`에 `fieldResult`를 더하고 `"action": { "actionId", "actionType", "result", "note", "actedAt", "actor": { "role", "name" } }`를 붙입니다. 같은 요청의 재시도(멱등 응답)는 다시 보내지 않습니다 |

## FE 처리 (`frontend/src/lib/signalAlerts.ts`)

- `SseSignalSource`가 읽고 `ServerEventParser`가 해석합니다. 서버 계정 감독관과 본부·기관 화면이 연결합니다. 본부·기관은 서버가 범위를 정하므로 화면에서 고사실을 다시 거르지 않습니다.
- 메시지를 받을 때마다 `window`에 `signull:event-received`를 보내고, 기관 고사실 상세가 이를 듣고 사건 목록을 바로 다시 읽습니다.
- 처음 받은 사건이거나 severity가 올라간 갱신만 토스트·알림음을 냅니다. 처음 받았는데 `CLOSED`면 띄우지 않습니다.
- `ACTION_RECORDED`는 신호 알림으로 다시 띄우지 않고 조치 알림으로 따로 다룹니다(`lib/relayNotices.ts`).
  - 감독관: 본부 현장 전달(`HQ_ACK` + `현장 전달` 메모)이 오면 토스트와 함께 화면 오른쪽 위 알림 종에 응답 대기 수가 붙습니다. 종을 누르면 전달 목록이 뜨고, 고르면 "확인했어요"(`PROCTOR_ACK`)나 현장 결과(`FIELD_RESULT`)를 본부에 보냅니다.
  - 본부·기관: 현장 감독관의 `FIELD_RESULT`·`PROCTOR_ACK`가 오면 토스트를 띄우고, 누르면 그 사건의 실시간 탐지 화면으로 갑니다. 본부 화면은 결과를 직접 기록하지 않고 감독관이 보낸 마지막 결과를 보여 줍니다. 전달 뒤 감독관이 확인했거나 결과를 보냈으면 재전달을 묻지 않습니다.
- 끊기면 3초 뒤 다시 연결하고, 계속 실패하면 1분까지 간격을 늘립니다.

## 개발 서버에서 직접 넣어 보기

`POST /api/v1/dev/events/publish`는 받은 사건을 고사실 세션의 `detection_event`에 저장하고, 커밋 뒤 연결된 화면에 보냅니다(`EventStore`). `signull.dev-proctor.enabled=true`(개발 Compose, dev 서버 8443)에서만 열리는 **임시 API**입니다. 분석 서버가 쓸 정식 내부 콜백(`PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}`, [event-api-contract](event-api-contract.md#분석-콜백))은 백엔드에 구현되어 있으며(S15P31B104-213), 반영(CREATED·UPDATED)된 경우에만 커밋 뒤 같은 `EVENT_CREATED`/`EVENT_UPDATED` 메시지로 이 스트림에 보냅니다. 로그인한 주체와 같은 기관의 고사실에만 넣을 수 있고, 보는 화면이 없어도 저장됩니다.

화면에서는 이렇게 보입니다.
- 본부 실시간 탐지(`/hq/live`)와 감독관 실시간 탐지(`/live`, 배정 고사실만)가 고사실 사건 목록(`GET /api/v1/rooms/{roomId}/events`)을 읽습니다. 목록은 현재 세션(진행 중 세션 → 지금이 교시 예정 시간 안인 세션 → 6시간 안에 끝난 세션 → 가장 최근 세션) 사건만 줍니다. 교시가 끝난 뒤 다음 교시 전까지는 끝난 교시의 미처리 사건이 보입니다(S15P31B104-217). 시연 모드의 분석기 문맥(active-rooms)도 같은 규칙(`RoomCurrentSession`)으로 세션을 골라 분석기가 쓴 사건이 이 목록에 보입니다(S15P31B104-241).
- 끝나지 않은 사건의 첫 좌석 후보에 빨간 신호를 그리고, 같은 좌석은 하나로 합쳐 사건 수를 씁니다.
- 감독관은 배정 고사실을 시험 중에도 조회(ROOM_READ·EVENT_READ)할 수 있습니다. 준비 쓰기(배치 편집 등)는 시험 중에 계속 막힙니다(`AccessPolicy.PROCTOR_LIVE`).

### 순서

1. 토큰: 아래 중 하나의 `data.accessToken`을 `Authorization: Bearer`로 씁니다. 로그인 요청에는 예전 토큰을 붙이지 않습니다(만료 토큰이 붙으면 로그인도 401).
   - 기관: `POST /api/v1/auth/organization/login` `{"loginId","password"}`
   - 감독관: `POST /api/v1/auth/proctor/login` `{"name","personalCode"}`. 초대로 등록한 개인 코드와 dev 서버의 8자리 개발 계정 코드를 모두 받습니다.
2. 고사실: `GET /api/v1/rooms`(기관) 또는 `GET /api/v1/me`의 `roomIds`(감독관)에서 고릅니다. 그 고사실에 교시 세션이 있어야 합니다(`POST /api/v1/periods/{periodId}/sessions`).
3. 보내기:

```
POST https://k15b104.p.ssafy.io:8443/api/v1/dev/events/publish
Content-Type: application/json
Authorization: Bearer <accessToken>
```

```json
{
  "event": {
    "eventId": "devX-20261113T011200Z",
    "roomId": "27",
    "severity": "HIGH",
    "signalKey": "ble:3f9a1c",
    "lastObservedAt": "2026-11-13T01:12:00Z",
    "seatCandidates": [{ "seatLabel": "A1", "score": 0.7 }, { "seatLabel": "A2", "score": 0.2 }],
    "message": null
  }
}
```

### 요청 필드 (`event` 안)

문자열 필드는 **문자열 타입**이어야 합니다. ID를 숫자로 보내면(`"roomId": 27`) 400입니다.

| 필드 | 타입 | 필수 | 규칙 |
| --- | --- | --- | --- |
| `eventId` (또는 `sourceEventId`) | string | 필수 | 보내는 쪽이 정하는 원본 사건 ID, 100자 이하. **같은 세션에서 같은 값이면 새 사건이 아니라 갱신**(revision·version +1, `EVENT_UPDATED`). 서버가 대신 만들어 주지 않습니다. 언제 새 ID를 쓸지는 팀 결정 전 |
| `roomId` | string | 필수 | 고사실 ID (`"27"`) |
| `severity` | string | 필수 | `INFO` / `SUSPICIOUS` / `HIGH` |
| `signalKey` | string | 선택 | 기기를 구분하는 키, 128자 이하. 없으면 `"dev"`. 같은 기기는 같은 값. 무엇으로 만들지(MAC·무작위 MAC 대응)는 팀 결정 전 |
| `lastObservedAt` | string | 선택 | 감지 시각, ISO-8601 UTC(`...Z`). 없으면 서버 시각 |
| `seatCandidates` | array | 선택 | `[{ "seatLabel": string, "score": number }]`, 점수 높은 순. 화면은 **첫 후보**를 신호 위치로 쓰고 후보 전부를 빨간 책상으로 칠합니다. `score`는 0~1(화면에 ×100 표시, 확률 아님). 배치에 없는 `seatLabel`은 평면도에 그리지 않고 목록에만 남습니다. 서버는 내용을 검사하지 않고 그대로 저장합니다 |
| `message` | string \| null | 선택 | 알림·목록에 그대로 보여 줄 문구. null이면 화면이 좌석으로 문구를 만듭니다("A1번 좌석 주변을 확인해 주세요"). 서버는 그대로 저장합니다 |
| `sessionId` | string | 선택 | 보통 넣지 않습니다. 없으면 그 고사실의 진행 중 세션 → 끝나지 않았고 지금이 교시 예정 시간 안인 세션 → 끝나지 않은 세션 → 가장 최근 세션. 끝난 세션에 들어가면 그 세션 보고서를 다시 만듭니다 |
| `status` | string | 선택 | 기본 `OPEN`. **장비·분석 쪽은 넣지 않습니다.** 같은 ID로 다시 보내면 이 값이 본부가 정한 상태를 덮어씁니다(종료한 사건이 다시 열림) |

### 응답과 오류

```json
{ "data": { "messageId": "…", "type": "EVENT_CREATED", "eventId": "12", "eventVersion": "1", "sessionId": "43", "delivered": 2 }, "meta": { … } }
```

- `type`: 새 사건이면 `EVENT_CREATED`, 같은 원본 ID 갱신이면 `EVENT_UPDATED`
- `eventId`: 서버가 매긴 DB 사건 ID(요청의 `eventId`와 다름). 사건 조회·조치 API에 씁니다
- `delivered`: 실시간으로 받은 화면 연결 수. 0이어도 저장은 됩니다

| 상태 | 코드 | 원인 |
| --- | --- | --- |
| 400 | `INVALID_REQUEST` | `event` 없음, 필수 값 누락, 문자열이 아닌 값, `severity`·`status` 값 오류, 길이 초과, 시각 형식 오류 |
| 401 | `AUTH_REQUIRED` | 토큰 없음·만료·잘못됨 |
| 403 | `ACCESS_DENIED` | 다른 기관의 고사실 |
| 409 | `SESSION_REQUIRED` | 그 고사실에 교시 세션이 없음 |

알림(토스트·알림음)은 처음 저장된 사건이거나 severity가 올라간 갱신일 때만 뜹니다. 같은 등급 갱신·`CLOSED`는 목록만 바뀝니다(FE 표시 규칙).

## nginx

`infra/nginx/signull.conf`의 `/api/v1/events/stream` 위치가 버퍼링을 끄고 읽기 제한을 1시간으로 둡니다. 설정은 CD가 반영하지 않으므로 서버에 직접 적용합니다([infra-setup](infra-setup.md)). 적용 전에도 응답 헤더로 버퍼링이 꺼지고, 20초 ping이 기본 읽기 제한(60초)보다 짧아 연결이 유지됩니다.
