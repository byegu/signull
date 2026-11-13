# 사건 조회·실시간 전달·확인 API 계약

기준 2026-11-09 develop `c6310a7` · 합의용 초안 · [S15P31B104-20](https://ssafy.atlassian.net/browse/S15P31B104-20)

기존 [API 명세 v0.2](https://app.notion.com/p/API-829c59cf09c8832d8feb01b520de3eec)의 §7·§9.2·§10과 현재 Spring 라우팅, Flyway V1~V4, FE 호출 경로를 대조했습니다. 기관이 본부라는 결정은 [기관 본부 권한](organization-headquarters.md), 현재 ACK의 상세 요청과 응답은 [조치 API](event-action-api.md)를 따릅니다.

## 구현된 계약

| 항목 | 현재 동작 |
| --- | --- |
| 확인·메모 저장 | `POST /api/v1/events/{eventId}/actions`. 기관 ORG와 기존 담당 시험 HQ는 `HQ_ACK`, 현재 배정 고사실의 HALLWAY는 `HALLWAY_ACK`, 배정 고사실의 PROCTOR는 `PROCTOR_ACK`(시험 중 포함, 상태 변경 없음)만 기록합니다. |
| 조치 이력 조회 | `GET /api/v1/events/{eventId}/actions?limit=20&cursor=…`. 같은 기관·시험·고사실 권한을 적용합니다. actionId 오름차순, 최대 100개, 사건에 귀속된 커서입니다. |
| 인증과 기록자 | 기관의 `actor.organizationId` 또는 담당자의 `actor.operatorId`를 문자열로 보내며 둘 중 하나만 지정합니다. 서버가 현재 DB 주체를 확인하고 기록자 FK와 이름·역할 스냅샷을 저장합니다. 기관과 담당자의 숫자 ID가 같아도 다른 주체입니다. |
| 재시도 | 같은 사건의 같은 `requestId`·기록자·정규화 요청이면 최초 201 영수증을 재사용합니다. 새 조치만 사건 자원 버전을 올립니다. 영수증의 `eventStatus`는 최초 기록 당시 상태입니다. |
| 사건과 조치의 분리 | ACK는 조치 이력을 추가합니다. 사건의 상태·현장 결과·분석 revision은 유지됩니다. 화면 진입으로 ACK가 자동 생성되는 동작은 현재 없습니다. |
| DB 식별자 | 내부 수집 키는 `(session_id, source_event_id)`입니다. `revision`은 분석 결과 버전이고 `detection_event.version`은 운영 조치를 포함한 사건 자원 버전입니다. |

기관 본부의 확인 요청 예시입니다. UUID는 같은 요청을 재전송할 때 유지합니다.

```json
{
  "requestId": "8a6a6264-1fe7-4c5c-9ab2-f81d3cef14a8",
  "actionType": "HQ_ACK",
  "actedAt": "2026-11-09T01:55:10Z",
  "actor": { "organizationId": "1" },
  "note": "본부에서 확인했습니다."
}
```

```json
{
  "data": { "actionId": "701", "recordedAt": "2026-11-09T01:55:11Z", "eventStatus": "OPEN" },
  "meta": { "requestId": "43d42a6c-03a8-48d0-98bb-b2726196f37e", "serverTime": "2026-11-09T01:55:11Z" }
}
```

| HTTP | 오류 코드 | 현재 발생 조건 |
| --- | --- | --- |
| 400 | INVALID_REQUEST | ID·필수 필드·actor 형식·커서 오류 |
| 401 | AUTH_REQUIRED | 인증 없음 또는 유효하지 않은 인증 |
| 403 | ACCESS_DENIED | 범위·역할·실제 수행자 불일치 또는 접근할 수 없는 사건 |
| 409 | COMMAND_PAYLOAD_CONFLICT | 같은 사건/requestId에 기록자 또는 요청 내용이 다름 |
| 409 | POLICY_UNRESOLVED | RELAY·FIELD_RESULT·CORRECTION 정책 미정 또는 영수증 형식 미지원 |
| 409 | EVENT_STATE_CONFLICT | 사건 버전 포화로 새 조치 저장 불가 |

## 기존 명세에 있으나 구현 전인 계약

| 기능 | 기존 명세 | 합의·검증이 남은 항목 |
| --- | --- | --- |
| EVENT-01 목록 | `GET /api/v1/sessions/{sessionId}/events`, severity/status/cursor/limit. 센서 장애는 별도 리소스 | 필터 허용값과 정렬·동점 기준, 안정적 커서, 빈 목록/권한 오류, 응답 예시 |
| EVENT-02 상세 | `GET /api/v1/events/{eventId}`, 사건·분석 근거·좌석 후보·조치·스냅샷 | 예시의 `id`와 메시지의 `eventId` 통일 여부, 상세의 조치 포함 범위와 독립 이력 API 관계, `snapshotVersion`의 참조·null, 분석 결과 공개 범위 |
| 분석 콜백 | `PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}`. 동일 키에 더 높은 revision만 분석 필드 갱신, 낮은 revision 무시 제안 | 같은 revision의 다른 payload 처리, 인증·세션 상태·종료 경계, 변경 커밋 후 전달. 기존 운영 상태/현장 결과 보존 |
| 실시간 전달 | `/ws` STOMP, 교시·세션 구독과 EVENT_CREATED / EVENT_UPDATED / ACTION_RECORDED 제안 | 실제 프로토콜·프록시 경로·토픽, 메시지 유형과 DTO, 구독/재접속/배정 변경 시 권한, 전송 실패 및 재동기화 |
| 운영 정책 | ACK와 전달·현장 결과·정정을 분리 | 조회/버튼 중 어느 시점에 ACK 요청을 보낼지, 전달 채널, 직접 확인 예외, 결과·정정·종결 전이 |

현재 사건 목록·상세는 라우팅·입력·권한 검사까지 구현되어 있습니다. 유효한 요청도 조회 로직에 도달하면 `501 FEATURE_NOT_IMPLEMENTED`를 반환합니다. 확인·메모와 조치 이력은 기존대로 동작합니다.

분석 콜백은 아직 없습니다. 추가할 때 `ControlConfiguration`의 내부 전용 필터 체인에 정확한 메서드와 경로를 등록하고 `ANALYSIS_SERVICE` 인증을 검토합니다. 저장소의 nginx 설정에는 `/internal/` 프록시가 없으므로 분석 서버의 접속 경로와 담당자를 합의해야 합니다.

FE 목업의 `/api/ws`와 명세 제안 `/ws` 모두 현재 nginx 설정에서 WebSocket 프록시가 구성되지 않았습니다. #27에서 경로·Upgrade 헤더·타임아웃·서버 반영 담당자를 정합니다. 본부 고사실의 5초 REST 폴링은 배치 조회에 사용합니다.

## 구현 전에 맞출 기준

- 기존 DB 매핑은 REST `eventVersion`, 실시간 `resourceVersion`에 같은 사건 버전을 전달하는 방향입니다. BIGINT 범위를 손실 없이 전달할 직렬화 형식은 합의가 필요합니다. 분석 revision과 사건 버전은 독립적으로 유지합니다. 좌석 후보는 스냅샷의 seatId에 연결하고 상대 점수와 확률을 구분합니다. 세션의 `LIVE / REPLAY / SYNTHETIC`를 표시할 기준과 위치 미산출·누락의 null 표현을 응답 예시에서 확인합니다.
- 기존 명세는 재연결 시 REST에서 최신 상태를 다시 읽고 실시간 메시지를 버전으로 병합하는 방향입니다. 제안 검증은 **동일 eventId의 낮거나 같은 버전 무시**, 구독과 REST 사이 수신 메시지 보관, 최신 응답 반영 후 비교 적용입니다. 서로 다른 사건의 버전을 전역 순서로 비교하지 않습니다. 필터를 벗어난 사건의 제거, 버전 누락 시 재조회, 메시지별 알림 중복 키를 27·32에서 함께 결정합니다.
- 사건 권한은 같은 기관의 ORG, 담당 시험의 기존 HQ, 현재 배정 고사실의 HALLWAY를 기준으로 설계합니다. CONNECT/SUBSCRIBE와 REST 재조회에서 범위를 재검증하고, 권한 회수 시 기존 구독을 종료할 방법을 합의합니다. URL 쿼리에 토큰을 넣지 않는 기존 명세의 방향을 따릅니다.
- [26](https://ssafy.atlassian.net/browse/S15P31B104-26)은 콜백·저장·목록/상세의 DTO와 실패 예시, [27](https://ssafy.atlassian.net/browse/S15P31B104-27)은 전달·인증·복구 계약, [32](https://ssafy.atlassian.net/browse/S15P31B104-32)는 화면 중복·재연결 처리를 확인합니다. 20의 완료 기준은 이 경계와 요청·응답·오류 예시가 합의되는 것입니다.

## 합의용 예시

아래는 목록과 갱신 알림이 같은 사건·버전을 참조하는지 검토할 예시입니다. 이름·버전 표현·공개 필드·알림 본문의 최종 DTO는 26·27·32에서 합의합니다.

```json
{
  "data": {
    "items": [
      {
        "eventId": "301",
        "sessionId": "101",
        "eventVersion": "4",
        "revision": 3,
        "severity": "SUSPICIOUS",
        "status": "OPEN",
        "fieldResult": null,
        "dataKind": "SYNTHETIC",
        "lastObservedAt": "2026-11-09T01:55:10Z"
      }
    ],
    "nextCursor": null
  },
  "meta": { "requestId": "4e1bd40e-23f4-4b79-bba9-3c0fa12d0a65", "serverTime": "2026-11-09T01:55:11Z" }
}
```

```json
{
  "messageId": "fdcf0812-0b26-40da-9888-0c823b98b694",
  "type": "ACTION_RECORDED",
  "sessionId": "101",
  "resourceVersion": "5",
  "occurredAt": "2026-11-09T01:55:12Z",
  "data": { "eventId": "301", "actionId": "701" }
}
```

이 예시에서 알림 수신 후 사건·조치 이력을 다시 읽으면 분석 revision은 3을 유지하고 사건 버전만 5로 증가합니다. 검증할 사례는 같은 알림 중복 수신, 5 이후 4 도착, 재접속 중 5 도착, 배정 해제 후 구독·REST 거부, 분석 재전송과 ACK가 겹칠 때 현장 상태 보존입니다.
