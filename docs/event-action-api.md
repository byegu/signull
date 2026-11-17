# 사건 확인·메모 이력 API

S15P31B104-28 · ACTION-01 중 확인 기록 범위. 기존 상세 명세 v0.1과 Flyway V1을 기준으로 구현했습니다. 실제 장비·FE·분석 서버 연동과 담당자 인증 발급은 포함하지 않습니다.

## 제공 범위와 미정 사항

- 본부의 `HQ_ACK`, 복도 담당자의 `HALLWAY_ACK`, 배정 고사실 감독관의 `PROCTOR_ACK`(S15P31B104-203)를 서로 다른 이력으로 저장합니다. 메모는 각 확인 이력의 선택 필드이며 별도 `NOTE` 조치나 메모 수정·삭제 API를 추가하지 않습니다. 메모를 추가하려면 새 requestId로 새 확인 기록을 남깁니다.
- 화면 조회는 확인을 기록하지 않습니다. 화면 진입/버튼 중 POST를 호출할 시점은 팀 결정 사항입니다.
- 확인 기록과 사건 상태는 별개입니다. `OPEN → REVIEWING`을 포함한 상태 전이·종결 정책은 아직 적용하지 않습니다. 확인 기록 저장만으로 `CLOSED`, 현장 결과, 부정행위를 확정하지 않습니다.
- `FIELD_RESULT`(S15P31B104-208)는 현장 확인 결과입니다. `result`는 `DEVICE_FOUND`(기기 발견) / `NO_DEVICE`(기기 없음) / `INCONCLUSIVE`(판단 불가) 중 하나가 필수이고, `note`에 "AI 글래스 발견" 같은 내용을 선택으로 적습니다. 저장하면 사건의 `field_result`가 이 값으로 바뀌어 [종료 보고서](report-api.md) 집계(기기 발견·기기 없음·판단 불가·미처리)에 들어갑니다. 다시 기록하면 마지막 기록이 사건 결과가 되고 앞선 기록은 이력으로 남습니다(별도 CORRECTION 없이). 사건 `status`는 바꾸지 않습니다. 결과 값은 무선 신호가 아니라 사람이 현장에서 확인한 내용이며, 부정행위 판정이 아닙니다.
- 본부의 현장 전달은 `HQ_ACK`에 `현장 전달` 메모로 남깁니다. 감독관 화면은 이 메모를 전달로 읽어 알림 종에 보여 주고, 감독관은 거기서 `PROCTOR_ACK`나 `FIELD_RESULT`로 응답합니다. 본부 화면은 결과를 직접 기록하지 않고 감독관이 보낸 마지막 `FIELD_RESULT`를 보여 줍니다(S15P31B104-217).
- 저장된 조치는 커밋 뒤 실시간 전달(SSE) `ACTION_RECORDED`로 그 고사실을 보는 화면에 보냅니다([사건 실시간 전달](event-stream-sse.md)). 교시가 끝난(`ENDED`) 세션 사건에 `FIELD_RESULT`가 들어오면 그 세션 종료 보고서를 다시 만듭니다.
- `RELAY`, `CORRECTION`은 기존 명세의 종류를 보존하되 처리 계약 미정으로 `409 POLICY_UNRESOLVED`입니다. 전달 채널·직접 확인 예외·정정 규칙을 임의로 확정하지 않습니다.
- 사건 수집/분석 콜백·EVENT-01/02 기본 조회는 다른 담당자의 작업입니다. 재조회용 `GET /events/{eventId}/actions`만 추가합니다. 프론트의 기존 mock 타입을 이 계약으로 변경하거나 연동하지 않았습니다.

## 권한

두 경로 모두 Bearer 인증, 현재 DB 역할과 기관·시험·고사실 배정을 확인합니다. **기관 계정이 본부**이며 자기 기관의 사건에 `HQ_ACK`를 기록합니다. 기존 해당 시험 HQ도 호환합니다. `HALLWAY_ACK`는 해당 고사실에 현재 배정된 HALLWAY만 기록합니다. `PROCTOR_ACK`는 해당 고사실에 배정된 PROCTOR만 기록하며 시험 중에도 열려 있습니다(감독관 실시간 탐지 화면의 "확인했어요"). PROCTOR는 `PROCTOR_ACK`와 `FIELD_RESULT` 외의 조치를 기록할 수 없고, 다른 역할은 `PROCTOR_ACK`를 기록할 수 없습니다. `FIELD_RESULT`는 그 사건에 조치를 기록할 수 있는 역할(기관·HQ·배정 HALLWAY·배정 PROCTOR) 누구나 기록합니다. 확인은 이력만 남기며 사건 `status`·분석 결과를 바꾸지 않습니다. PROCTOR는 배정 고사실 사건의 조치 이력을 조회할 수 있습니다.

ACK의 실제 수행자는 로그인한 본인으로 제한합니다. 기관은 `actor.organizationId`, 담당자는 `actor.operatorId`를 사용하며 둘 중 하나만 non-null로 전송합니다. ID와 유형이 인증 주체와 같아야 합니다. `actor.name/role`을 전송했다면 최초 저장 시 현재 DB 값과 같아야 하며 기관의 role은 ORG입니다. 저장 스냅샷과 recorder FK는 서버가 만듭니다. 요청의 `recorderOperatorId/recorderOrganizationId` 같은 추가 필드로 기록자를 지정할 수 없습니다. 알 수 없는 접근/배정 정책은 기존 권한 경계대로 거부합니다. 별도 본부 로그인은 만들지 않습니다.

## POST /api/v1/events/{eventId}/actions

```json
{
  "requestId": "8a6a6264-1fe7-4c5c-9ab2-f81d3cef14a8",
  "actionType": "HQ_ACK",
  "actedAt": "2026-10-29T01:00:00.123456Z",
  "actor": { "organizationId": "1" },
  "note": "본부에서 확인했습니다. 현장 전달 전입니다."
}
```

| 필드 | 계약 |
|---|---|
| eventId, actor.operatorId, actor.organizationId | 양의 BIGINT를 십진 문자열로 전송. 숫자 JSON, 0, 부호, 앞자리 0 거부 |
| requestId | 표준 하이픈 형식 UUID. 같은 사건의 같은 요청 재시도에는 같은 값을 유지 |
| actionType | 현재 저장 가능한 값은 HQ_ACK / HALLWAY_ACK / PROCTOR_ACK / FIELD_RESULT |
| actedAt | 실제 행위 시각. 0001~9999년의 ISO 8601 UTC `Z` 문자열, 소수 초 1~9자리 허용. 기록 시각과 별도로 저장하며 시계 오차/허용 과거·미래 구간 정책은 추가하지 않음 |
| actor | 객체, 기관은 organizationId/담당자는 operatorId 중 정확히 하나가 non-null. name(최대100자)/role(최대30자)은 선택 검증용 값. 서버 DB 값으로 스냅샷 생성 |
| note | 생략/null 가능. 전송하면 비어 있지 않은 문자열, 최대4000 UTF-16 코드 단위. NUL 거부. 문자열 내용을 임의 trim/변경하지 않음 |
| result | FIELD_RESULT에는 필수 문자열 DEVICE_FOUND / NO_DEVICE / INCONCLUSIVE. ACK에는 생략/null만 허용 |
| recipient/channel/correctsActionId | ACK·FIELD_RESULT에는 생략/null만 허용. 무관한 값을 조용히 버리고 성공하지 않음 |

최초 요청과 동일 재시도 모두 HTTP **201**이며 `Cache-Control: no-store`입니다.

```json
{
  "data": {
    "actionId": "701",
    "recordedAt": "2026-10-29T01:00:01.123456Z",
    "eventStatus": "OPEN"
  },
  "meta": {
    "requestId": "응답별 서버 요청 UUID",
    "serverTime": "2026-10-29T01:00:01.123456Z"
  }
}
```

`eventStatus`는 **이 기록을 최초 접수했을 당시의 실제 사건 상태**입니다. 재시도에는 최초 data를 반환하므로 이후 사건의 최신 상태/버전을 뜻하지 않습니다. meta는 HTTP 응답마다 달라질 수 있습니다. 확인한 본부/복도 여부는 조치 이력으로 구분하고 eventStatus만으로 추정하지 않습니다.

### 영속 멱등성과 원본 보존

1. 권한을 검사하고 사건 행을 `FOR UPDATE`로 잠근 뒤 현재 권한/배정을 다시 검사합니다.
2. `(detection_event_id, request_id)`가 있으면 같은 기록자·정규화 요청인지 비교합니다. 일치하면 최초 영수증을 반환하고 버전을 올리지 않습니다. 다른 내용이나 기록자는 `409 COMMAND_PAYLOAD_CONFLICT`입니다. 단, ACK 역할/실제 수행자 본인 검사는 먼저 적용하므로 다른 사람의 actor를 그대로 사칭한 요청은403입니다.
3. 새 기록은 `event_action`에 추가하고 `detection_event.version`을 정확히1 증가시킵니다. 분석 revision·analysis_json·signal_key·severity·status·관측 시각·세션 데이터는 보존합니다. `field_result`는 FIELD_RESULT일 때만 그 `result`로 바꾸고 ACK는 보존합니다. updated_at만 갱신합니다.
4. 잠금 대기 중 배정이 회수되거나 정책이 불명확해지면 저장하지 않습니다. 버전 포화 시 추가 기록과 버전 변경 모두 롤백합니다. 기존 재시도 영수증은 반환할 수 있습니다.

정규화 비교는 UUID의 대소문자와 UTC 시각의 동등한 표기를 정규화하고, actor의 문자열 ID·선택 name/role·메모·조치별 추가 필드를 비교합니다. 선택값 생략/null은 동등합니다. 표시명이 바뀌어도 같은 원 요청의 재시도는 기존 이름 스냅샷과 영수증을 유지합니다. 다른 기록자의 재시도나 권한을 잃은 주체의 재시도는 허용하지 않습니다.

담당자 조치의 `actor_json`은 기존 `schemaVersion:1`, 기관 조치는 `schemaVersion:2`입니다. 서버 `actor`, `canonicalRequest`, `receipt`를 저장하며 기관 actor에는 organizationId, 담당자 actor에는 operatorId가 들어갑니다. 같은 숫자 ID여도 기관과 담당자는 다른 기록자이므로 requestId를 공유한 재시도는409입니다. V4는 기관 FK를 추가하고 두 recorder FK 중 정확히 하나만 허용합니다. 기존 담당자 이력·canonicalRequest는 재작성하지 않습니다. 원 응답은 DB에 보존하며 알려지지 않은 형식은 재시도 시 `409 POLICY_UNRESOLVED`, 조회 시 actor:null입니다. 내부 JSON 전체는 API에 노출하지 않습니다.

## GET /api/v1/events/{eventId}/actions

재조회용 추가 계약입니다. `cursor` 선택, `limit` 기본20/최대100. actionId 오름차순이며 커서는 사건에 귀속됩니다. 다른 사건/자원 커서는400입니다. 기관 본부는 자기 기관 사건, 기존 HQ는 담당 시험 사건, 복도 담당자는 현재 배정 고사실 사건만 조회합니다.

```json
{
  "data": {
    "items": [{
      "actionId": "701",
      "eventId": "301",
      "requestId": "8a6a6264-1fe7-4c5c-9ab2-f81d3cef14a8",
      "actionType": "HQ_ACK",
      "recorderOperatorId": null,
      "recorderOrganizationId": "1",
      "actor": { "operatorId": null, "organizationId": "1", "name": "기관명", "role": "ORG" },
      "result": null,
      "note": "본부에서 확인했습니다. 현장 전달 전입니다.",
      "correctsActionId": null,
      "actedAt": "2026-10-29T01:00:00.123456Z",
      "recordedAt": "2026-10-29T01:00:01.123456Z"
    }],
    "nextCursor": null
  },
  "meta": { "requestId": "응답별 서버 요청 UUID", "serverTime": "2026-10-29T01:00:02Z" }
}
```

과거에 저장된 알 수 없는 수행자 형식은 `actor:null`로 표시하며 현재 DB 이름으로 과거 인물을 만들어내지 않습니다. 원본 이력은 삭제하거나 수정하지 않습니다. `result`는 FIELD_RESULT 기록의 결과 값이고 ACK에서는 null입니다. `correctsActionId`는 기존 이력 조회 필드이며 현재 null입니다. 목록 페이지에 없다는 이유만으로 전체 이력에 확인 기록이 없다고 판단하면 안 됩니다.

## 오류

| HTTP | 코드 | 의미 |
|---|---|---|
| 400 | INVALID_REQUEST | ID/UUID/UTC/필수값/타입/메모/커서·크기 오류, 알 수 없는 조치, ACK에 무관한 값, 최초 수행자 이름/역할 불일치 |
| 401 | AUTH_REQUIRED | 미인증·만료·삭제된 인증 주체·알 수 없는 접근 정책 |
| 403 | ACCESS_DENIED | 역할·시험·기관·현재 배정 위반 또는 존재하지 않는 사건. 존재 여부를 구분해 공개하지 않음 |
| 409 | COMMAND_PAYLOAD_CONFLICT | 동일 사건/requestId의 내용 또는 기록자가 다름 |
| 409 | POLICY_UNRESOLVED | 미정 조치 처리 또는 기존 영수증 형식 미지원/손상 |
| 409 | EVENT_STATE_CONFLICT | 사건 BIGINT 버전 포화. 추가 이력을 롤백 |

## 검증

실제 PostgreSQL16 Testcontainers HTTP 통합 테스트 `EventActionApiIntegrationTest`: 역할별 확인·메모·재조회, 사건 분석/상태 보존, 동시 요청 중복/내용 충돌, 영수증 재사용, 스냅샷 보존, 배정 회수와 잠금 대기, 미정 정책·타입·커서 경계를 확인합니다. 합성 사건은 테스트 전용 fixture이며 실제 안경 탐지나 데이터 수집이 구현되었다는 근거가 아닙니다.

```powershell
.\backend\gradlew.bat -p backend integrationTest --tests '*EventActionApiIntegrationTest'
.\backend\gradlew.bat -p backend check bootJar javadoc
```

2026-10-29 검증: 전체 `check bootJar javadoc --rerun-tasks` 통과. 단위51 + 실제 PostgreSQL 통합283 = **334개**, 실패/오류/건너뜀0. 신규 사건 확인 테스트31개 포함. Javadoc은 UTF-8/DocLint 유지, 기존 기본 생성자 경고6개이며 새 경고는 없습니다. 생성 위치는 `backend/build/docs/javadoc/`이고 생성물을 커밋하지 않습니다. GitLab의 기존 Node relay CI와 로컬 Java/PostgreSQL 실행 결과는 별개입니다.
