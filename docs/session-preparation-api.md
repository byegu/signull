# 고사실 세션 준비 완료 API

S15P31B104-135 · SESSION-02 · 2026-11-04. 기존101의 검증 전용 구현을 확장합니다. 정책의 이유/기본값/수정 조건은 [control-mvp-policy.md](control-mvp-policy.md)에 있습니다.

## 요청

`POST /api/v1/sessions/{sessionId}/ready`

권한: 현재 ORG 또는 해당 시험 HQ, 배정된 PROCTOR. HALLWAY 불가. 담당자 자격 발급 방식은 이번에 결정하지 않습니다.

```json
{"expectedVersion":3}
```

버전은 0 이상 int 정수이며 문자열/소수/불리언을 변환하지 않습니다. ID는 양의 BIGINT 십진 문자열입니다. 클라이언트의 forceReady, minimumSensors는 검사 근거가 될 수 없습니다.

## 성공과 조회

200 공통 `data/meta` 응답의 data는 기존 SessionView입니다.

```json
{
  "sessionId":"1","periodId":"1","roomId":"1","state":"READY","version":4,
  "readiness":{"ready":true,"policyVersion":"control-mvp-v1","reportId":"4548fa2e-fbd1-48da-b051-60ff355f1cb7"},
  "analysisState":"READY","dataKind":"LIVE",
  "configSnapshot":{"schemaVersion":2,"policyVersion":"control-mvp-v1","configHash":"SHA256","layoutVersion":1,"layout":{},"sensors":[],"allowedSignals":[]}
}
```

위 layout/sensors의 빈 값은 필드 구조를 줄여 표시한 것이며 준비 성공 fixture가 아닙니다. 실제 응답은 검증한 전체 구성과 증거입니다. GET session 및 시험 상세도 저장된 readiness/analysisState를 읽습니다. 준비 전 미산출 값은 계속 null입니다. READY 이후 배치/설치/허용 기기 변경은 기존 가드로 막습니다. heartbeat/분석 준비 증거만 동일 configHash와 더 늦은 checkedAt으로 갱신 가능합니다. 인증된 최신 부정 보고는 준비 완료와 구분해 접수하며 readiness.ready=false/analysisState=NOT_READY로 표시합니다. READY 구성 자체는 유지하고 START를 차단합니다.

## 검증·오류

인증401, 권한/소속403, 잘못된 입력400입니다. 검사 순서는 권한→시험/교시/고사실/세션 잠금→권한 재검사→버전→상태→증거/배치입니다. 외부 기관의 상태/버전을 노출하지 않습니다.

- 409 SESSION_STATE_CONFLICT: VERSION_MISMATCH(currentVersion), NOT_PREPARING, SNAPSHOT_ALREADY_EXISTS, VERSION_EXHAUSTED 등.
- 409 PREPARATION_INCOMPLETE: `details={currentVersion,policyResolved:true,blockers:[...]}`. 정책값을 정했어도 실제 증거가 없으면 통과하지 않습니다.
- 주요 blocker: LAYOUT_NOT_CONFIRMED, LAYOUT_INVALID, MINIMUM_SENSOR_COUNT, SENSOR_PLACEMENT_INVALID, SENSOR_POSITIONS_DUPLICATED, SENSOR_POSITIONS_COLLINEAR, SENSOR_CAPABILITY_UNVERIFIED, ANALYSIS_READINESS_UNVERIFIED/STALE, SENSOR_HEARTBEAT_STALE, SENSOR_SET_MISMATCH, CONFIGURATION_CHANGED. 준비 증거가 없으면 서비스는 증거 관련 blocker로 ANALYSIS_READINESS_UNVERIFIED만 추가합니다. 기준선 관련 blocker는 기준선 기능 삭제와 함께 없어졌습니다(S15P31B104-223).

준비 증거의 내부 인증/JSON은 [service-interface.md](service-interface.md)를 확인합니다. 같은 버전으로 동시에 요청하면 성공은 한 번이며 나머지는 버전 충돌입니다.

## 시작 전 재준비

S15P31B104-143 · `POST /api/v1/sessions/{sessionId}/reprepare`

기관 계정 또는 해당 시험의 본부가 READY 세션을 다시 준비하도록 요청합니다.

```json
{"expectedVersion":4,"reason":"센서 재배치"}
```

버전은 0 이상 int 정수입니다. 사유는 공백만 있는 값을 제외한 500자 이하 문자열입니다. READY 세션에서 사용할 수 있습니다. 시험과 교시가 준비 상태이고 교시 제어 명령이 접수되기 전이어야 합니다. 서비스는 기준선 만료 여부를 검사하지 않습니다(S15P31B104-223).

성공 시 HTTP 200의 `data`는 새 버전의 `SessionView`입니다. 상태는 PREPARING이며 `configSnapshot`, `readiness`, `analysisState`는 null입니다. 이전 스냅샷, 준비 판정, 요청자와 사유를 이력으로 보존합니다. 교시와 시험 상태를 재집계합니다.

분석 서버는 반환된 버전 이후 새 `reportId`로 준비 증거를 제출하고, 담당자는 그 뒤 READY를 다시 요청합니다. 이전 `reportId`를 다시 보내면 최초 접수 응답만 반환되므로, 그 응답으로 새 증거가 접수됐다고 판단하면 안 됩니다. 서비스는 재준비 버전 이전의 증거를 현재 준비 검사에서 제외합니다.

- 400 `INVALID_REQUEST`는 필수 입력과 타입 오류입니다.
- 401은 인증 필요, 403은 권한 또는 소속 위반입니다. PROCTOR와 HALLWAY는 재준비 권한이 없습니다.
- 409 `SESSION_STATE_CONFLICT`의 대표 사유는 `VERSION_MISMATCH`, `REPREPARE_NOT_ALLOWED`, `VERSION_EXHAUSTED`입니다. 버전 충돌 뒤에는 세션을 다시 조회합니다.
