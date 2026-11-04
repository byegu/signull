# 기준선 신호 검토·세션 허용 기기 관리

> 2026-11-04 갱신: 준비 완료·실제 교시 제어의 현재 동작은 [MVP 정책](control-mvp-policy.md), [준비 API](session-preparation-api.md), [교시 API](period-control-api.md), [내부 계약](service-interface.md)을 우선합니다. 아래 초기 검증 단계의 미정/차단 설명과 구분합니다. 기준선 요청 자체는 계속 영속 접수만 제공하며, 인증된 증거가 있는 baseline GET은 VERIFIED를 구분합니다.
기준: BASE-03 / ALLOW-01·02 초안, 현재 Flyway V1과 기존 [기준선 접수·조회](baseline-api.md). **실제 분석/센서/FE 연동은 포함하지 않습니다.** 추적: [S15P31B104-104](https://ssafy.atlassian.net/browse/S15P31B104-104), 에픽44 / 강병구 / High / 현재4주차 / 검토 목표2026-10-30 / 초기3SP(팀 확정 전).

## 구현 범위

| API | 역할·범위 | 현재 동작 |
|---|---|---|
| POST `/api/v1/sessions/{sessionId}/baseline/reviews` | PREPARATION_WRITE: ORG/HQ/PROCTOR | 입력·현재 권한·준비 상태·버전 검증. 검토 정책/결과 계약이 미정이므로409. **200 검토 성공은 아직 제공하지 않음** |
| POST `/api/v1/sessions/{sessionId}/allowed-devices` | PREPARATION_WRITE: ORG/HQ/PROCTOR | 201: 세션 범위의 수동 허용 기록 |
| DELETE `/api/v1/sessions/{sessionId}/allowed-devices/{id}` | PREPARATION_WRITE: ORG/HQ/PROCTOR | 200: 행 삭제 없이 해제, 원본과 주체 이력 보존 |
| GET `/api/v1/sessions/{sessionId}/allowed-devices` | SESSION_READ: ORG/HQ/HALLWAY/PROCTOR | 200: 활성·해제 이력의 커서 목록. 관리 결과 조회를 위해 이번에 추가한 읽기 계약 |

Bearer 주체의 현재 DB 기관·시험·고사실 배정 및 접근 정책을 검사합니다. PROCTOR는 기존 사전 준비 범위만 접근합니다. 타 기관·다른 시험·배정 밖 또는 미존재 자원은 기존403 ACCESS_DENIED 방식이며 내부 ID/버전을 공개하지 않습니다. 담당자 자격 발급 방식은 계속 미정입니다. 응답은 기존 data/meta, BIGINT 문자열, UTC Instant, Cache-Control:no-store를 사용합니다.

## 허용 등록

```http
POST /api/v1/sessions/101/allowed-devices
Authorization: Bearer <accessToken>
Content-Type: application/json
```

```json
{
  "signalKey": "session-scoped-hmac",
  "signalType": "BLE_ADV",
  "label": "현장 확인한 고정 설비",
  "reason": "담당자가 현장에서 확인하였습니다."
}
```

```json
{
  "data": {
    "allowedDeviceId": "201",
    "sessionId": "101",
    "scope": "SESSION",
    "signalKey": "session-scoped-hmac",
    "signalType": "BLE_ADV",
    "label": "현장 확인한 고정 설비",
    "reason": "담당자가 현장에서 확인하였습니다.",
    "registeredAt": "2026-10-29T04:30:00Z",
    "revokedAt": null,
    "version": 4
  },
  "meta": {"requestId": "example", "serverTime": "2026-10-29T04:30:00Z"}
}
```

- signalKey / signalType / label / reason은 필수 문자열이며 숫자·boolean을 자동 변환하지 않습니다. signalKey 최대128자, signalType20자, label100자이며 DB 제약에 맞춘 Unicode 코드 포인트 기준입니다. reason은 공백뿐인 값을 허용하지 않는 TEXT입니다. NUL은 거부합니다.
- signalKey·signalType의 공백/제어문자는 거부하며 대소문자·내용을 변경하지 않습니다. signalType은 불투명 관측 코드로 보관합니다. BLE_ADV는 예시이며 Wi-Fi/장비별 최종 enum이나 지원 기능을 이 API가 확정하지 않습니다.
- 명백한 MAC 표기(콜론·하이픈·12자리16진수·점 구분)는 signalKey로 받지 않습니다. 이는 원시 MAC의 오입력을 막는 검증이며 **HMAC 생성·세션 소속·실제 송신기 식별을 증명하는 기능이 아닙니다.** 가명 키 생성/회전/검증은 분석·명령 계약에서 합의해야 합니다.
- 등록은 권한 있는 사용자의 수동 확인 기록입니다. 측정 결과에서 자동 승격하거나 송신기 관측·스마트안경/부정행위 여부·기준선 통과를 판정하지 않습니다. HMAC 검증·키 provenance 확인·실제 분석 필터 적용은 연동 전 후속 사항입니다.
- 기관 등록은 registered_by=NULL이며 actor_json에 기관 주체를 기록합니다. 담당자 등록은 실제 현재 담당자 ID를 registered_by로 기록합니다. 요청의 등록자·기관·역할·valid 등 추가 주장을 등록 근거로 사용하지 않습니다.
- 동일 세션/프로토콜/신호 키의 활성 중복은409 ALLOWED_DEVICE_CONFLICT이며 label/reason/주체를 덮어쓰지 않습니다. 다른 세션은 별도 범위입니다. 해제 뒤 재등록은 **새 ID**이며 기존 행은 남습니다.
- 새 등록은 세션 version을1 증가시킵니다. 본문에 expectedVersion이 없는 기존 ALLOW 계약을 유지하며 세션 행 잠금과 활성 UNIQUE로 직렬화합니다. 응답 유실 시 새 행 생성으로 간주하고 무조건 자동 재시도하지 말고 목록을 재조회합니다. 이 API에는 commandId 기반 멱등성이 없습니다.

## 해제와 이력

`DELETE /api/v1/sessions/101/allowed-devices/201`은 본문이 없습니다. data에 allowedDeviceId/sessionId/scope/revokedAt/version만 포함해200으로 반환하며 신호 키를 다시 노출하지 않습니다. 같은 ID를 다시 해제하면 저장된 revokedAt을 그대로 반환하고 버전·주체·시각을 바꾸지 않습니다. 재해제 응답 version은 현재 세션 버전이므로 그 사이 다른 변경이 있으면 달라질 수 있습니다. 재해제에도 현재 권한과 준비 상태를 검사하며 시험 진행 이후의 조작을 임의 허용하지 않습니다.

등록 주체 actor_json은 보존하고, 최초 해제 시 전용 `revocation` 키에 schemaVersion1 / at / 서버에서 읽은 actor를 추가합니다. 이 metadata는 일반 응답에 노출하지 않습니다. 활성 행에 알 수 없는 기존 revocation 키가 있으면409 POLICY_UNRESOLVED로 보존합니다. 등록 시각이 서버 현재보다 미래라면409 ALLOWED_DEVICE_STATE_CONFLICT로 시각을 임의 보정하지 않습니다.

등록/최초 해제만 version+1이며 INT_MAX는409로 막습니다. 해제 이력 보존기간·영구 허용·자동 매칭·실시간 분석 반영은 확정하지 않습니다.

## 목록 조회

`GET /api/v1/sessions/101/allowed-devices?limit=20&cursor=<nextCursor>`

```json
{
  "data": {
    "items": [
      {"allowedDeviceId":"201","sessionId":"101","scope":"SESSION","signalKey":"session-scoped-hmac","signalType":"BLE_ADV","label":"확인한 설비","reason":"현장 확인","registeredAt":"2026-10-29T04:30:00Z","revokedAt":null}
    ],
    "nextCursor": null
  },
  "meta": {"requestId":"example","serverTime":"2026-10-29T04:30:00Z"}
}
```

등록 ID 오름차순, limit 기본20/최대100이며 해제 이력도 포함합니다. 활성 행은 revokedAt=null로 구분합니다. 커서는 대상 세션에 묶이며 다른 세션의 커서·잘못된 형식은400입니다. actor_json/registered_by는 응답하지 않으며 목록 항목에 세션 version을 넣지 않습니다. 후속 expectedVersion은 GET 세션/기준선의 최상위 version을 확인합니다. 기존 행에 원시 MAC 등 공개할 수 없는 신호 키/프로토콜 형식이 있으면409 POLICY_UNRESOLVED(policy=ALLOWED_DEVICE_SIGNAL_STORAGE)를 반환하고 원본을 노출·변조하지 않습니다. 해당 행의 ID 해제는 키를 반환하지 않는 응답으로 별도 처리할 수 있습니다.

## 신호 검토: 아직 성공 처리하지 않는 이유

```json
{
  "measurementId": "measurement-1",
  "signalKey": "session-scoped-hmac",
  "decision": "ALLOW",
  "reason": "확인 기록",
  "expectedVersion": 4
}
```

위 decision은 **초안의 예시**입니다. ALLOW/ALLOWED/PENDING/COLLECTED/RECHECK의 최종 값 집합·전이와 측정 결과 JSON은 미정이므로, 어떤 정상 문자열도 임의 검토 성공으로 저장하지 않습니다. measurementId는 초안대로 불투명 필수 문자열이며 기존 접수 UUID로 임의 제한하지 않습니다. reason은 생략/null 가능, 제공하면 비어 있지 않은 문자열입니다. expectedVersion은 비음수 JSON int 정수입니다.

현재 입력·권한·준비 상태·버전이 유효하면 다음409를 반환하며 **DB 변경이 없습니다**.

```json
{
  "error": {
    "code": "POLICY_UNRESOLVED",
    "message": "신호 검토 결정과 측정 결과 계약을 먼저 확정해야 합니다.",
    "details": {
      "currentVersion": 4,
      "policyResolved": false,
      "blockers": ["BASELINE_REVIEW_DECISIONS_UNRESOLVED", "BASELINE_RESULT_SCHEMA_UNRESOLVED"]
    }
  },
  "meta": {"requestId":"example","serverTime":"2026-10-29T04:30:00Z"}
}
```

기존 baseline 원문에 valid=true나 같은 signalKey가 있어도 신뢰된 측정·검토 완료로 승격하지 않습니다. 허용 등록 성공만으로 baseline/reviews의 ALLOW를 성공시키거나 unresolvedCount0을 만들지 않습니다. 수거 기록으로 신호 소멸을 단정하지 않습니다. 해당200 성공 경로는 decision 합의, 신뢰 결과의 measurementId/신호 키/프로토콜/구성 버전/revision·신선도 계약, 허용 등록과 검토의 원자성·정정 정책 합의 후 후속 구현합니다.

## 동시성·보존

쓰기 잠금은 시험/교시 FOR NO KEY UPDATE → 방 FOR UPDATE → 세션 FOR UPDATE → 대상 허용 행 FOR UPDATE 순서입니다. 잠금 뒤 현재 DB 권한·배정·문맥을 재검사합니다. 시험은 PREPARING/READY, 교시·세션은 PREPARING, snapshot은 NULL에서만 변경합니다. 새 기준선 접수와도 같은 세션 버전·잠금 순서를 사용합니다.

현재 방/센서, baseline_json, control_json, config_snapshot, state, data_kind는 변경하지 않습니다. 허용 조작은 READY 자동 전이·기준선 재판정·설정 전달을 하지 않습니다. GET baseline의 미산출 null/원문 UNVERIFIED 및 준비 완료 API의 미정 blocker는 유지합니다.

## 오류

| HTTP/code | 내용 |
|---|---|
| 400 INVALID_REQUEST | 필수값·문자열·길이·경로 ID·커서·expectedVersion 형식 오류, 원시 MAC 표기 |
| 401 AUTH_REQUIRED | 인증 실패 또는 현재 인증 주체의 미정 접근 정책 |
| 403 ACCESS_DENIED | 역할/기관/시험/현재 배정 범위 밖, 해당 세션에 없는 허용 ID |
| 409 ALLOWED_DEVICE_CONFLICT | 동일 세션/프로토콜/키의 활성 중복 |
| 409 ALLOWED_DEVICE_STATE_CONFLICT | 등록 시각이 현재보다 미래. reason=REGISTRATION_TIME_IN_FUTURE |
| 409 SESSION_STATE_CONFLICT | currentVersion과 reason=CONTEXT_CHANGED/NOT_PREPARING/SNAPSHOT_ALREADY_EXISTS/VERSION_MISMATCH/VERSION_EXHAUSTED |
| 409 POLICY_UNRESOLVED | 신호 검토 정책·결과 스키마 또는 기존 해제 metadata 계약 미정 |

503 분석 장애나429 제한 동작은 구현하지 않았습니다. 실제 외부 호출을 하지 않는 API에서 분석 연결 장애를 꾸며내지 않습니다. 기준선 통과·최소 센서·분석 준비·담당자 인증·운영 시간 규정은 여전히 미정입니다.
