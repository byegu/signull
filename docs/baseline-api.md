# 기준선 측정 요청 접수·조회

> 2026-11-04 갱신: 준비 완료·실제 교시 제어의 현재 동작은 [MVP 정책](control-mvp-policy.md), [준비 API](session-preparation-api.md), [교시 API](period-control-api.md), [내부 계약](service-interface.md)을 우선합니다. 아래 초기 검증 단계의 미정/차단 설명과 구분합니다. 기준선 요청 자체는 계속 영속 접수만 제공하며, 인증된 증거가 있는 baseline GET은 VERIFIED를 구분합니다.
Jira S15P31B104-103 · 에픽44 · 강병구 · 검토 목표2026-10-30 · 초기5SP(팀 확정 전).

## 현재 범위

BASE-01/02의 경로·역할·phase/commandId/expectedVersion 계약을 구현합니다. **측정을 실행하는 API가 아니라 영속 요청 접수202와 저장 상태 조회200입니다.** Python/MQTT/장비/FE 연동, 결과 callback·검토·허용 목록·실제 READY 전이는 포함하지 않습니다. V1/seed·ERD 테이블 구조는 변경하지 않습니다.

| API | 권한 | 응답 |
|---|---|---|
| POST /api/v1/sessions/{sessionId}/baseline-measurements | PREPARATION_WRITE: ORG/HQ/PROCTOR, 실제 준비·배정 범위 | 202 접수 receipt |
| GET /api/v1/sessions/{sessionId}/baseline | SESSION_READ: ORG/HQ/HALLWAY/PROCTOR, 실제 세션 범위 | 200 단계별 최신 접수·저장 결과 원문 |

Bearer 주체의 현재 DB 기관·시험·고사실 배정과 미정 접근 정책을 검사합니다. HALLWAY는 읽기만 가능합니다. PROCTOR는 현재 준비 범위에 한정하며 시험/교시/세션 진행 후 접근을 확대하지 않습니다. 담당자 인증 발급 방식은 계속 미정입니다. 두 응답은 Cache-Control:no-store입니다.

## 요청과 접수 응답

```json
{
  "phase": "EMPTY_ROOM",
  "commandId": "38f565f9-60e8-4ab7-9ef5-f80c30b08705",
  "expectedVersion": 0
}
```

- phase는 EMPTY_ROOM/AFTER_COLLECTION만 허용합니다. 실제 측정 선후 순서를 확정한 것이 아니므로 AFTER_COLLECTION 요청 접수에 EMPTY_ROOM 완료를 임의 필수화하지 않습니다.
- commandId는 정식 UUID 문자열입니다. 대소문자는 같은 UUID로 취급하며 축약·공백·숫자/boolean/null은 거부합니다.
- expectedVersion은 JSON 비음수 int 정수입니다. 문자열·소수·boolean·범위 초과를 자동 변환하지 않습니다. ID는 기존 양의 BIGINT 문자열 규칙입니다.
- 최소 센서 수·품질/배치 확정은 측정 실행·통과 정책이 미정이므로 접수 때 임의 필수화하지 않습니다. 센서0개·배치 미확정에서 접수돼도 측정 가능·준비 완료를 뜻하지 않습니다.

```json
{
  "data": {
    "measurementId": "8de94372-39bb-4b05-83d0-2fddc573814f",
    "commandId": "38f565f9-60e8-4ab7-9ef5-f80c30b08705",
    "phase": "EMPTY_ROOM",
    "status": "QUEUED",
    "dispatchStatus": "NOT_DISPATCHED",
    "requestedAt": "2026-10-29T03:00:00Z",
    "version": 1,
    "requestedLayoutVersion": 0,
    "comparisonPerformed": false,
    "comparisonMeasurementId": null
  },
  "meta": {"requestId": "example", "serverTime": "2026-10-29T03:00:00Z"}
}
```

QUEUED는 DB에 접수 기록이 남았다는 뜻입니다. 실행 worker·분석 명령 전송·ACK가 없으므로 NOT_DISPATCHED이며 측정 중/완료 상태나 가짜 관측을 만들지 않습니다. comparisonPerformed=false는 비교가 실제로 수행되지 않았다는 사실이며 비교 대상 선택·단계 통과 정책이 아닙니다. requestedLayoutVersion은 접수 시 현재 배치 버전이고 완전한 센서 구성 버전이나 확정 snapshot이 아닙니다. 접수 뒤 구성이 바뀌어도 실행이 보장되지 않습니다.

## 멱등성·잠금·보존

1. 입력과 현재 세션 쓰기 권한·미정 접근 정책을 확인합니다.
2. 시험/교시 FOR NO KEY UPDATE → 방 FOR UPDATE → 세션 FOR UPDATE 순서로 잠급니다. 기존 FK KEY SHARE와의 잠금 계약을 유지합니다.
3. 잠금 대기 후 현재 배정·권한·문맥을 재검사합니다.
4. 동일 세션/commandId 접수 기록이 있으면 phase/원래 expectedVersion이 같은지 검사해 기존 receipt를202로 반환합니다. 다르면409 COMMAND_PAYLOAD_CONFLICT입니다. 수락 후 상태/버전이 달라져도 같은 요청의 재시도는 새 일을 만들지 않습니다. revoked 권한은 재시도에도 거부됩니다.
5. 새 요청은 expectedVersion 일치, 시험PREPARING/READY·교시PREPARING·세션PREPARING·config_snapshot NULL만 허용합니다. INT_MAX 버전은 자동 overflow 대신409로 차단합니다.
6. 새 receipt만 control_json에 저장하고 세션 version을1 증가시킵니다. 다른 control 키·baseline_json·config_snapshot·세션 state/data_kind·현재 방/센서·허용 기기는 변경하지 않습니다.

접수 저장 위치는 control_json.baselineMeasurementRequests의 schemaVersion1/requests 객체입니다. requests는 canonical command UUID를 키로 원래 expectedVersion, 서버 receipt, 실제 요청자 metadata를 저장합니다. 조회는 이 내부 객체나 다른 control 키를 노출하지 않습니다. 알 수 없는 namespace 버전/형식·손상된 기존 receipt는409 POLICY_UNRESOLVED로 보존하며 추정 복구·삭제하지 않습니다.

한 단계에 여러 접수 이력이 있으면 가장 큰 수락 version을 가진 접수가 latestRequest입니다. JSONB 키 순서를 시간순으로 해석하지 않습니다. 동일 commandId의 동시 요청은 하나만 저장되고 같은 receipt를 반환합니다. 다른 ID가 같은 expectedVersion으로 경쟁하면 하나만 접수되고 다른 요청은409입니다. 현재 멱등성은 세션별 기준선 요청 범위이며, 향후 다른 제어 명령과 UUID 공간을 통합할 때 별도 계약 확인이 필요합니다. 보존기간·상한·취소·timeout·접수 기록의 실행 전환은 아직 확정하지 않습니다.

[재준비](session-preparation-api.md#기준선-만료-후-재준비)를 한 세션의 `latestRequest`에는 재준비 버전 이후의 접수만 표시합니다. 같은 이전 `commandId`를 재전송하면 최초 응답을 돌려주지만 현재 측정으로 채택하지 않습니다.

## 결과 조회

```json
{
  "data": {
    "sessionId": "101",
    "version": 0,
    "phases": [
      {"phase": "EMPTY_ROOM", "latestRequest": null},
      {"phase": "AFTER_COLLECTION", "latestRequest": null}
    ],
    "baseline": null,
    "resultStatus": "NOT_AVAILABLE",
    "signals": null,
    "unresolvedCount": null,
    "configVersion": null,
    "valid": null
  },
  "meta": {"requestId": "example", "serverTime": "2026-10-29T03:00:00Z"}
}
```

phases.latestRequest는 결과가 아닌 최신 **접수 영수증**입니다. baseline은 기존 GET 세션과 같은 범위에서 baseline_json 저장 원문을 반환하며 자동 수정하지 않습니다. 원문이 없으면 resultStatus=NOT_AVAILABLE, 있으면 UNVERIFIED입니다. 결과 수신·검증 계약을 아직 구현하지 않았으므로 signals/unresolvedCount/configVersion/valid는 null입니다. null을 정상0건·통과로 취급하지 않습니다. 예전 원문에 valid=true가 있어도 새 root valid로 승격하거나 실제 통과로 해석하지 않습니다.

POST는 baseline_json을 만들지 않으므로 결과가 없는 세션의 기존 준비 요청에는 BASELINE_REQUIRED가 계속 남습니다. 접수 뒤 version이 증가하므로 준비 요청 등 후속 변경은 최신 세션 version을 재조회해야 합니다. 최소 센서/기준선 통과 등의 미정 blocker도 유지합니다.

## 오류

| HTTP/code | 상황 |
|---|---|
| 400 INVALID_REQUEST | ID·필수 필드·phase·UUID·expectedVersion 형식/범위 오류 |
| 401 AUTH_REQUIRED | 인증 실패·알 수 없는 현재 주체 접근 정책 |
| 403 ACCESS_DENIED | 역할·기관·시험·고사실·현재 배정 범위 밖. 미존재도 동일 |
| 409 COMMAND_PAYLOAD_CONFLICT | 같은 세션/명령 ID에 다른 phase 또는 원래 expectedVersion |
| 409 SESSION_STATE_CONFLICT | currentVersion과 reason: CONTEXT_CHANGED / VERSION_MISMATCH / NOT_PREPARING / SNAPSHOT_ALREADY_EXISTS / VERSION_EXHAUSTED |
| 409 POLICY_UNRESOLVED | 기존 전용 요청 namespace 형식 불명. policy=BASELINE_REQUEST_STORAGE |

권한 밖 요청에는 currentVersion/receipt/저장 원문을 노출하지 않습니다. 새 측정 수신·구성 검증·재측정 비교·통과 조건이 확정되기 전에는 pending 접수를 분석 worker가 자동 재생하는 기능을 붙이지 않습니다.

## 검증·후속

대상 PostgreSQL HTTP53개에서 미구현 경로로48개 실패를 확인한 뒤53개 통과했습니다. UUID 대소문자·동일 단계 최신 접수·새 서비스 인스턴스의 DB 재조회·손상된 receipt 보존4개를 추가해 대상57개입니다. 전체 단위51+실제 PostgreSQL211=262개, 실패/오류/건너뜀0, check/bootJar/Javadoc 성공입니다. Javadoc은 기존 기본 생성자 경고6개이며 생성물은 build/docs/javadoc/에만 있고 Git에는 포함하지 않습니다.

실제 측정·비교, 장비 탐지 성능·연동, 프로세스 전체 재시작, 미정 신뢰 결과 JSON 계약은 검증하지 않았습니다. 새 인스턴스의 지속성은 실제 DB에 저장된 receipt를 다른 BaselineService 인스턴스가 읽는 테스트로 확인했습니다. 후속 결과 연동은 measurementId/commandId/구성 식별/revision과 신호 privacy·통과 기준을 합의한 뒤 기존 결과 보존·역순 응답/중복을 별도로 구현해야 합니다.
