# 교시 시작·종료와 명령 상태 API

S15P31B104-136 · CONTROL-01/02 · 2026-11-04. 기존105 검증 전용 경계를 영속 접수/전송/적용 ACK로 확장합니다. [정책·기본값·제약](control-mvp-policy.md), [분석 서버 계약](service-interface.md)을 함께 확인합니다.

## 경로와 권한

| 메서드·경로 | 내용 | 성공 |
|---|---|---|
| POST /api/v1/periods/{periodId}/start | 모든 고사실 시작 접수 | 202 |
| POST /api/v1/periods/{periodId}/stop | 공통 cutoff로 종료 접수 | 202 |
| GET /api/v1/periods/{periodId}/commands/{commandId} | 최초 영수증+현재 세션 명령 상태 | 200 |
| POST /api/v1/periods/{periodId}/commands/{commandId}/retry | 전송/타임아웃 실패 명령만 재큐잉 | 202 |

모두 해당 시험을 소유한 기관(ORG=본부)과 기존 해당 시험 HQ가 가능합니다. 타기관·HALLWAY·PROCTOR·다른 시험 담당자는403입니다. 별도 본부 로그인은 만들지 않습니다. 교시 명령 actor에는 DB에서 재확인한 실제 type/id/role을 저장합니다. 기관은 ORG이며 HQ로 위장하지 않습니다.

```json
{"commandId":"8a6a6264-1fe7-4c5c-9ab2-f81d3cef14a8"}
```

STOP은 생략/null 가능한 reason(비어 있지 않은 문자열, 최대4000 UTF-16 코드 단위, NUL 금지)을 추가할 수 있습니다. UUID는 표준 하이픈 문자열, 대문자도 허용합니다. 같은 교시 UUID를 다른 동작/다른 reason으로 재사용하면409입니다. reason 생략과 null은 같은 의미입니다.

## 접수 응답

202는 DB에 저장됐다는 뜻입니다. 실제 시작/종료 완료가 아닙니다.

```json
{
  "data":{
    "periodId":"1","commandId":"8a6a6264-1fe7-4c5c-9ab2-f81d3cef14a8","state":"STARTING",
    "acceptedAt":"2026-11-04T01:00:00Z","generation":1,
    "sessions":[{"sessionId":"1","commandId":"65696c57-8cc2-3280-a51d-619b41ec484c","generation":1,"configHash":"SHA256","state":"STARTING"}],
    "failures":[]
  },
  "meta":{"requestId":"...","serverTime":"..."}
}
```

STOP은 state=STOPPING, generation 증가, effectiveAt을 추가합니다. 같은 요청 재호출은 처음 receipt를 그대로 반환하므로 최신 state 조회를 대신하지 않습니다. failures는 접수 시점의 빈 배열이며 이후 실패는 명령 상태 조회에서 봅니다. 모든 방의 준비 검사가 끝나기 전에는 명령을 하나도 저장하지 않습니다.

GET command data는 `{receipt:{위 최초 영수증},sessions:[{sessionId,commandId,generation,state,attempts,errorCode?}]}`입니다. state는 QUEUED/WAITING_ACK/APPLIED/FAILED/SUPERSEDED 중 하나이며 세션 state와 다릅니다. 내부 payload/actor/인증키는 반환하지 않습니다. 알림 연동 없이 조회로 확인 가능합니다.

## 분석 서버가 없는 환경 (종료 S15P31B104-217, 시작 S15P31B104-222)

`control.analysis-base-url`이 비어 있고 `control.apply-without-analysis`(기본 `true`, 환경변수 `CONTROL_APPLY_WITHOUT_ANALYSIS`)가 켜져 있으면 서버가 START·STOP을 접수와 동시에 적용합니다. 지금 개발·운영 서버가 이 상태입니다.

시작(START):

- 본부가 시작하면 서버가 모든 세션을 바로 `RUNNING`으로 바꾸고 `started_at`을 접수 시각으로 둡니다. 교시·시험 상태도 다시 계산합니다. 응답 영수증의 `state`와 세션 `state`는 `RUNNING`입니다.
- 준비 증거를 낼 분석 서버가 없으므로 서버는 준비 검사(READY·준비 증거)를 하지 않습니다. 교시 예정 시각도 보지 않습니다. 교시가 `PREPARING`·`READY`이고 세션이 시작·종료된 적이 없어야 하며, 같은 고사실의 다른 교시가 진행 중이면 409 `ROOM_IN_USE`입니다.
- 스냅샷이 없는 세션은 서버가 시작 시점의 배치와 켠 센서로 READY와 같은 모양의 구성 스냅샷(`schemaVersion` 2, `configHash`, `frozenBy=SERVICE_WITHOUT_ANALYSIS`)을 고정합니다. 분석기 활성 고사실 목록은 이 스냅샷의 센서를 씁니다.
- 세션 명령은 `APPLIED`, `result_json.appliedBy=SERVICE_WITHOUT_ANALYSIS`로 저장해 전송·재시도 대상에서 뺍니다.

종료(STOP):

- 시작 명령을 적용할 분석 서버가 없으므로 `PREPARING`·`READY`·`STARTING`·`RUNNING`·`STOPPING` 교시를 모두 종료할 수 있고, 새 제어 계약으로 시작하지 않은 세션도 이관 없이 끝냅니다.
- 다만 **시작하지 않은(`PREPARING`·`READY`) 교시가 예정 시작 전이면 409 `SESSION_STATE_CONFLICT`(`PERIOD_NOT_STARTED`)** 로 거부합니다. 시작 명령을 받은 교시(`STARTING` 이후)는 예정 시각과 상관없이 끝낼 수 있습니다. 앞 교시를 끝낸 직후 다음 교시를 잘못 눌러 탐지 전에 잠그지 않게 합니다. 본부 화면도 예정 시작 전에는 시험 종료 버튼을 막습니다.
- 이 모드로 뜨면 기동 로그에 WARN을 남깁니다. 운영에서 `CONTROL_ANALYSIS_BASE_URL`이 빠진 실수를 알아채기 위해서입니다.
- 끝나지 않은 세션을 `ENDED`로 바꾸고 `ended_at`을 접수 시각으로 둡니다(이미 `STOPPING`이던 세션은 처음 종료 시각 유지). 시작 시각이 없는 세션은 교시 예정 시작 시각(종료보다 늦으면 종료 시각)을 `started_at`으로 남겨 보고서 시간 범위가 비지 않게 합니다. 실제 장비 시작 시각이 아니며, 이렇게 끝난 세션은 `control_json.lifecycle.appliedBy`와 세션 명령 `result_json.appliedBy`가 `SERVICE_WITHOUT_ANALYSIS`라 구분할 수 있습니다. 세션 명령은 `APPLIED`로 저장하고 `result_json.appliedBy=SERVICE_WITHOUT_ANALYSIS`를 남겨 전송·재시도 대상에서 뺍니다.
- 응답 영수증의 `state`와 세션 `state`는 `ENDED`입니다. 교시·시험 상태를 다시 계산하고, 고사실마다 [종료 보고서](report-api.md)를 만듭니다.
- 분석 서버 주소를 설정하면 아래 기존 흐름(분석 결과 ACK 뒤 ENDED)으로 돌아갑니다. 그때도 STOP이 `APPLIED`되면 종료 보고서를 자동으로 만듭니다.

## 상태 전이

- READY → STARTING: START 영속 접수.
- STARTING → RUNNING: 인증된 APPLIED START. 모든 방이 적용돼야 교시 RUNNING.
- STARTING 또는 RUNNING → STOPPING. STOP 접수 시 분석 결과가 확정되지 않은 이전 START를 SUPERSEDED로 바꿉니다. 이미 받은 FAILED 결과와 오류 코드는 계속 조회할 수 있습니다.
- STOPPING → ENDED: APPLIED STOP. 모든 방이 적용돼야 교시 ENDED.
- FAILED 명령은 세션을 RUNNING/ENDED로 바꾸지 않습니다. 이전 generation의 ACK는 무시합니다.

분석 서버가 있는 환경에서 START는 신선한 동일 구성의 분석 준비 증거와 전 방 READY를 요구합니다(없는 환경은 위 절). 같은 방의 다른 활성 교시가 있으면409입니다. 종료는 서버 접수 시각을 논리적 cutoff로 고정하며 실제 장비의 물리적 정지 시각과 구별합니다. 사건은 자동 변경하지 않고, 세션이 `ENDED`가 되면 종료 보고서를 자동으로 만듭니다.

## 오류

- 400 INVALID_REQUEST: ID/UUID/reason 타입·범위 오류.
- 401 AUTH_REQUIRED, 403 ACCESS_DENIED: 현재 권한 재검사를 포함합니다.
- 409 PREPARATION_INCOMPLETE: details에 periodId, operation, policyResolved=true, sessions[{sessionId,blockers}]를 반환합니다. JSON valid=true나 임의 READY만으로 우회할 수 없습니다.
- 409 COMMAND_PAYLOAD_CONFLICT: 같은 UUID의 다른 요청/상충 결과.
- 409 SESSION_STATE_CONFLICT: NO_SESSIONS, EXAM_ENDED, PERIOD_NOT_STARTED(분석 서버 없는 환경), START_NOT_ALLOWED, STOP_NOT_ALLOWED, STOP_ALREADY_REQUESTED, CONTEXT_CHANGED, ROOM_IN_USE, COMMAND_NOT_FOUND, COMMAND_SUPERSEDED, COMMAND_RESULT_FINAL, VERSION_EXHAUSTED 등.
- 409 POLICY_UNRESOLVED + policy=LEGACY_CONTROL_MIGRATION: 새 계약으로 시작되지 않은 레거시 세션의 종료 이관이 필요합니다.

retry는 현재 generation의 전송/ACK 타임아웃 FAILED만 재큐잉합니다. 분석이 확정한 FAILED는 결과를 뒤집지 않습니다. 이미 진행/적용 중인 명령은 중복 전송하지 않고 현재 상태를 반환합니다. STOPPING에 새 UUID STOP을 추가하지 말고 최초 UUID 조회/재시도를 사용합니다.
