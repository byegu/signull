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
| 409 | POLICY_UNRESOLVED | RELAY·CORRECTION 정책 미정 또는 영수증 형식 미지원 |
| 409 | EVENT_STATE_CONFLICT | 사건 버전 포화로 새 조치 저장 불가 |

## 기존 명세에 있으나 구현 전인 계약

| 기능 | 기존 명세 | 합의·검증이 남은 항목 |
| --- | --- | --- |
| EVENT-01 목록 | `GET /api/v1/sessions/{sessionId}/events`, severity/status/cursor/limit. 센서 장애는 별도 리소스 | 필터 허용값과 정렬·동점 기준, 안정적 커서, 빈 목록/권한 오류, 응답 예시 |
| EVENT-02 상세 | `GET /api/v1/events/{eventId}`, 사건·분석 근거·좌석 후보·조치·스냅샷 | 예시의 `id`와 메시지의 `eventId` 통일 여부, 상세의 조치 포함 범위와 독립 이력 API 관계, `snapshotVersion`의 참조·null, 분석 결과 공개 범위 |
| 실시간 전달 | `/ws` STOMP, 교시·세션 구독과 EVENT_CREATED / EVENT_UPDATED / ACTION_RECORDED 제안 | 실제 프로토콜·프록시 경로·토픽, 메시지 유형과 DTO, 구독/재접속/배정 변경 시 권한, 전송 실패 및 재동기화 |
| 운영 정책 | ACK와 전달·현장 결과·정정을 분리 | 조회/버튼 중 어느 시점에 ACK 요청을 보낼지, 전달 채널, 직접 확인 예외, 결과·정정·종결 전이 |

현재 사건 목록·상세는 라우팅·입력·권한 검사까지 구현되어 있습니다. 유효한 요청도 조회 로직에 도달하면 `501 FEATURE_NOT_IMPLEMENTED`를 반환합니다. 확인·메모와 조치 이력은 기존대로 동작합니다.

FE 목업의 `/api/ws`와 명세 제안 `/ws` 모두 현재 nginx 설정에서 WebSocket 프록시가 구성되지 않았습니다. #27에서 경로·Upgrade 헤더·타임아웃·서버 반영 담당자를 정합니다. 본부 고사실의 5초 REST 폴링은 배치 조회에 사용합니다.

## 분석 콜백

S15P31B104-213에서 최소 구현했습니다. 본문과 잠정값의 근거는 [glasses-pipeline/01-pipeline-design.md](glasses-pipeline/01-pipeline-design.md) §4.8~§4.11, [00-decisions.md](glasses-pipeline/00-decisions.md)입니다. 코드는 `backend/.../service/event/internal/`입니다.

| 항목 | 현재 동작 |
| --- | --- |
| 경로·인증 | `PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}`. `ControlConfiguration` 내부 체인에 PUT만 등록했고 `Authorization: Bearer <CONTROL_SERVICE_TOKEN>`→`ANALYSIS_SERVICE` 역할입니다(새 비밀 없음). 사용자 JWT는 401입니다. nginx에는 `/internal/` 프록시가 없으며 분석 서버는 서버 내부망으로 접속합니다. |
| 본문 | 필수: `schemaVersion`(=1), `revision`(1 이상 정수), `roomId`(세션 고사실과 같아야 함), `severity`(`INFO`/`SUSPICIOUS`/`HIGH`), `signalKey`(≤128자), `firstObservedAt`≤`lastObservedAt`(ISO-8601), `seatCandidates`(키 필수, `null`=미산출 / `[]`=후보 없음 / 객체 배열), `analysis`(객체). 선택: `message`(문자열 또는 null). `sourceEventId`는 1~100자. |
| 저장 | `detection_event`의 기존 열을 씁니다(Flyway 추가 없음). `analysis_json`은 `{schemaVersion, seatCandidates, message, analysis}`이며 조회 API가 읽는 `seatCandidates`·`message` 키는 기존과 같습니다. 시각은 마이크로초로 자릅니다. |
| 상태 보존 | `status`·`fieldResult`는 받지 않습니다(있으면 400). 새 사건은 `OPEN`, 갱신은 `status`·`field_result`를 바꾸지 않습니다. |
| 멱등·순서 | 키 `(session_id, source_event_id)`. 없으면 생성(`CREATED`). 저장값보다 높은 revision이면 분석 필드 전체를 갱신하고 `version`+1(`UPDATED`). 같은 revision·같은 내용은 `DUPLICATE`, 같은 revision·다른 내용은 `REVISION_CONFLICT_IGNORED`, 낮은 revision은 `STALE_IGNORED`이며 셋 다 변경·전달 없이 200입니다. |
| 실시간 전달 | `CREATED`·`UPDATED`만 커밋 뒤 기존 SSE 허브로 `EVENT_CREATED`/`EVENT_UPDATED`를 보냅니다(개발 publish와 같은 메시지 모양, `status`는 저장된 감독관 상태). |

성공 응답 `data`: `outcome`, `applied`, `eventId`, `eventVersion`(문자열), `revision`(처리 후 저장값), `sessionId`, `sourceEventId`, `delivered`.

| HTTP | 오류 코드 | 조건 |
| --- | --- | --- |
| 200 | — | 위 다섯 결과와 `SUPPRESSED_MANUAL`(아래 감독관 확인 사건, 확정 중일 때) 모두. 새로 만들어도 201이 아니라 200입니다(01 §4.11의 "200 → 완료"에 맞춤) |
| 400 | INVALID_REQUEST | sessionId 형식, `manual-`로 시작하는 sourceEventId(확인 사건 전용), 필드 누락·형식·허용값, `status`/`fieldResult` 포함, roomId 불일치, 시각 역전. `error.details.field`로 필드를 알립니다 |
| 401 | AUTH_REQUIRED | 토큰 없음·불일치·사용자 JWT |
| 404 | RESOURCE_NOT_FOUND | 세션 없음 |
| 409 | SESSION_STATE_CONFLICT | 세션이 `STARTING`/`RUNNING`/`STOPPING`이 아님(`details.reason=SESSION_NOT_ACTIVE`, `details.state`) |

미정(팀 결정 필요, 현재는 보수적 처리):

- 같은 revision·다른 payload: 거부 대신 무시하고 `REVISION_CONFLICT_IGNORED`로 구분만 합니다. 409로 바꿀지 결정 필요.
- 세션 경계: 시작 전(`PREPARING`/`READY`)·종료(`ENDED`) 세션은 새 사건과 기존 사건 갱신 모두 409로 거부합니다. 종료 직후 늦게 온 갱신을 받을지 결정 필요.
- 404의 재시도: 01 §4.11은 404를 백오프 재시도 대상으로 두었으나 세션이 없는 경우에도 404이므로, 분석기 쪽 재시도 상한을 함께 정해야 합니다.
- severity 대응(경보 ACTIVE=`SUSPICIOUS`)과 `analysis` 객체의 공개 범위는 잠정입니다. 조회 API는 아직 `analysis`를 노출하지 않습니다.

## 감독관 확인 사건 (단축키 자리 확정)

S15P31B104-229. 감독관이 실물(안경)을 직접 확인한 뒤 현장 노트북 프로그램에서 숫자 키를 눌러 자리 확정을 켜고 끕니다. 합성·목업이 아니라 감독관 확인 입력을 위한 별도 경로이며, 새 사건의 저장 행과 실시간 메시지는 분석 사건과 같습니다. 상태는 서버에만 둡니다.

| 항목 | 현재 동작 |
| --- | --- |
| 경로·인증 | 토글 `POST /api/v1/rooms/{roomId}/manual-detections/{seatLabel}`(본문 없음), 상태 `GET /api/v1/rooms/{roomId}/manual-detections`. 감독관 JWT. 그 고사실에 배정된 `PROCTOR`·`HALLWAY`만(`ACTION_WRITE`), 기관·본부·미배정은 403 |
| 세션 | 분석기가 받는 활성 고사실 목록(`/internal/v1/analysis/active-rooms`와 같은 규칙, 시연 모드 포함)에서 그 고사실 세션을 고릅니다. 없으면 409 `SESSION_STATE_CONFLICT`(`details.reason=NO_ACTIVE_SESSION`) |
| 좌석 | 세션 구성 스냅샷 배치(없으면 현재 고사실 배치)의 `seats[].label`과 비교(대소문자·앞뒤 공백 무시). 없으면 404 `RESOURCE_NOT_FOUND`(`details.seatLabel`) |
| 토글 | 세션의 확정 사건은 많아야 하나이고 한 신호는 한 사건으로 둡니다(화면에 예측 자리와 누른 자리가 함께 뜨지 않게, 2026-11-23 사용자 요청). 확정 없음 → 화면에 떠 있는 사건(분석 사건이나 취소 뒤 남은 확인 사건. `CLOSED` 아님·`fieldResult` 없음·`PROCTOR_ACK` 없음, 최근 관측 순 첫 번째)이 있으면 **그 사건의 자리를 누른 자리로 바꿈**, 없으면 새 사건(둘 다 `CONFIRMED`). 같은 자리 확정 중 → 확정 해제, 측정 모드(`CANCELLED`, 알림 없음). 다른 자리 확정 중 → **확정 중인 그 사건의 자리를 옮김**(`SWITCHED`, 새 사건 없음). 취소 뒤 다시 누르면 위 규칙으로 다시 확정 |
| 저장 | 분석 사건의 자리를 바꿀 때: `seatCandidates=[{seatId, seatLabel, score:1.0}]`, `version+1`, `analysis_json.manual`에 `active`, `seatId`, `seatLabel`, `confirmedBy{operatorId, role}`, `confirmedAt`, `originalSeatCandidates`(분석기의 원래 후보), 풀 때 `releasedAt`·`releasedBy`. 분석기의 `revision`·`analysis`는 그대로이고, 취소 뒤 더 높은 revision이 오면 분석 필드는 갱신하되 `manual` 기록은 남깁니다. 같은 revision 비교는 `manual`을 빼고 합니다. 새 사건: `source_event_id=manual-<n>-<seatId>`(n=세션의 확인 사건 순번), `signal_key=manual:<seatId>`, revision 1, `SUSPICIOUS`, `OPEN`, 관측 시각=서버 현재, `seatCandidates=[{seatId, seatLabel, score:1.0}]`, `message=null`. `analysis_json.analysis`에 `source=MANUAL`, `active`, `confirmedBy{operatorId, role}`, 풀 때 `releasedAt`·`releasedBy`. 자리를 옮기면 `seatCandidates`·`signal_key=manual:<새 seatId>`·`version+1`과 `analysis`의 `seatId`·`seatLabel`·`confirmedAt`·`confirmedBy`를 바꿉니다(`source_event_id`는 처음 자리 그대로). 풀 때는 이 분석 필드만 바꾸고 사건 `version`·`status`·SSE는 그대로입니다(조회 API는 `analysis`를 노출하지 않음). 즉 취소해도 이미 뜬 알림 사건은 남고 정리는 웹의 사건 처리로 합니다 |
| 분석 사건 억제 | 확정 중(`analysis.active=true`인 확인 사건 또는 `manual.active=true`인 분석 사건)인 사건이 있는 동안 그 세션의 분석 콜백은 자리와 상관없이 저장·전달하지 않고 200 `SUPPRESSED_MANUAL`(`applied=false`, `eventId`는 확정 사건)로 답합니다. 확정 전에 만든 분석 사건의 갱신도 막습니다. 취소하면 다음 콜백부터 다시 받습니다(사용자 결정 2026-11-17). 두 경로는 세션별 `pg_advisory_xact_lock`으로 순서를 맞춥니다 |
| 실시간 전달 | 커밋 뒤 새 사건이면 `EVENT_CREATED`, 분석 사건의 자리를 바꾸거나 확정 사건을 옮기면 같은 사건의 `EVENT_UPDATED`. `CANCELLED`는 없음 |

토글 응답 `data`: `outcome`, `eventId`(확정한 사건 — 새 사건 또는 자리를 바꾼 사건, 취소면 푼 사건), `sessionId`, `roomId`, `seatId`, `seatLabel`, `previousSeatLabel`(이번에 풀린 자리, 없으면 null), `activeSeatLabel`(처리 후 확정 자리, 측정 모드면 null), `delivered`. 상태 응답 `data`: `sessionId`, `roomId`, `activeSeatLabel`.

주의: 토글은 멱등이 아닙니다. 응답을 받지 못한 요청을 자동으로 다시 보내지 않습니다(노트북은 401 재로그인 1회만).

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
