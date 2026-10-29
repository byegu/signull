# 교시 시작·종료 요청 검증 API

S15P31B104-105 · CONTROL-01/02. 현재 API 상세 초안 v0.1·MVP 명세·Flyway V1과 기존 권한/준비 검증을 기준으로 작성했습니다.

## 제공 범위

| 경로 | 요청 | 현재 결과 |
|---|---|---|
| POST /api/v1/periods/{periodId}/start | commandId | 본부 권한·입력·교시/세션/준비 저장 사실 검증 후409 |
| POST /api/v1/periods/{periodId}/stop | commandId, reason? | 본부 권한·입력·교시/세션 경계 검증 후409 |

**현재는 검증·차단 경계만 제공합니다. 202 접수나 실제 시작/종료 성공은 제공하지 않습니다.** 명세의202는 접수이고 최종 완료는 분석 서버 ACK가 필요합니다. 현재 READY 성공 조건과 신뢰 자료 출처, 명령 저장/식별 범위·ACK·재시도·부분 성공 계약이 미정입니다. 임의의 QUEUED 영수증이나 `STARTING/RUNNING/STOPPING/ENDED` 상태를 만들지 않습니다.

종료 시 서버가 기준 시각을 저장한다는 명세의 방향은 유지합니다. 다만 접수 트랜잭션이 미확정이므로 이번에는 `ended_at`이나 기준 시각을 쓰거나 응답하지 않습니다. 분석 서버에 연결하지 않았으므로503 ANALYSIS_UNAVAILABLE을 추정 반환하지도 않습니다. 사건 자동 종결·리포트 생성·가짜 ACK·타임아웃은 없습니다.

## 요청과 권한

Bearer 인증 후 **현재 DB의 HQ**만 허용합니다. 기관 계정·HALLWAY·PROCTOR는403, 같은 기관의 다른 시험 담당자도403입니다. 역할/기관/담당 시험은 본문이 아니라 기존 인증/AccessPolicy로 확인하며 담당자 자격 발급은 계속 미정입니다.

```json
{"commandId":"8a6a6264-1fe7-4c5c-9ab2-f81d3cef14a8"}
```

```json
{"commandId":"47675482-4bb4-4476-a9ae-0805f4546514","reason":"교시 종료"}
```

- periodId는 양의 BIGINT 십진 문자열입니다. 0·부호·앞자리0·범위 초과는400입니다.
- commandId는 표준 하이픈 UUID 문자열 필수, 대문자 표기는 허용합니다. 숫자/null/누락/축약 UUID는400입니다.
- stop reason은 생략/null 가능, 값이 있으면 비어 있지 않은 문자열/최대4000 UTF-16 코드 단위/NUL 금지입니다. trim·저장하지 않습니다.
- 교시에 version이 없고 요청 명세에도 expectedVersion이 없어 새 필드를 강제하지 않았습니다. 세션별 버전/구성의 명령 바인딩은 후속 계약입니다.
- forceReady/acknowledged/minimumSensors 같은 추가 필드로 미정 기준을 우회할 수 없습니다.

## 잠금과 검사

1. HQ 기능 권한과 실제 시험·기관 범위/미정 접근 정책을 확인하고 입력을 검증합니다.
2. 시험·교시 FOR NO KEY UPDATE → 고사실 ID 오름차순 FOR UPDATE → 세션 ID 오름차순 FOR UPDATE로 잠급니다. 기존 생성/준비/기준선과 순서를 맞추고 담당자 FK KEY SHARE와 충돌하지 않도록 합니다.
3. 잠금 후 현재 권한과 모든 세션의 실제 시험·기관·고사실을 다시 검사합니다. 다른 기관 세션이 섞이면 상태/blocker를 공개하지 않고403입니다.
4. 처음 읽은 세션·고사실 참조와 잠금 후 목록이 다르면409 CONTEXT_CHANGED입니다. 외부 DB 변경으로 대상이 사라진 것을 정상 검증으로 보지 않습니다.
5. 빈 교시와 종료 시험을 차단합니다. start는 PREPARING/READY 교시를 검사하고, 세션이 진행/종료됐거나 시작/종료 시각이 있으면 재시작하지 않습니다. stop은 STARTING/RUNNING/STOPPING 교시에서만 다음 검증으로 진행합니다.
6. start의 READY/snapshot/baseline 저장 사실 부족을 확인하고 미정 정책을 반환합니다. JSON 존재나 valid=true를 통과 판정으로 보지 않습니다. stop의 혼합·부분 진행 상태는 ACK/순서 계약을 정하지 않고 미정으로 차단합니다.

시험이 RUNNING이라는 이유만으로 다음 교시를 일괄 금지하거나 동시 교시를 허용하는 정책은 추가하지 않았습니다. 실제 접수 경로가 닫혀 있으므로 동시 교시/센서 점유/중복 시작을 허용하는 기능도 아닙니다.

## 오류 예시

```json
{
  "error": {
    "code":"PREPARATION_INCOMPLETE",
    "message":"교시 제어에 필요한 준비·명령 처리 계약을 확인해야 합니다.",
    "details":{
      "periodId":"1","periodState":"PREPARING","operation":"START","policyResolved":false,
      "blockers":["COMMAND_PERSISTENCE_CONTRACT_UNRESOLVED","COMMAND_ACK_POLICY_UNRESOLVED","COMMAND_RETRY_POLICY_UNRESOLVED","READINESS_POLICY_UNRESOLVED","PARTIAL_START_POLICY_UNRESOLVED"],
      "sessions":[{"sessionId":"101","state":"PREPARING","blockers":["SESSION_NOT_READY","CONFIG_SNAPSHOT_REQUIRED","BASELINE_REQUIRED"]}]
    }
  },
  "meta":{"requestId":"응답별 서버 UUID","serverTime":"2026-10-29T08:00:00Z"}
}
```

sessions는 알려진 준비 자료 부족이 있는 세션만 ID 순으로 포함합니다. 원시 신호·baseline/snapshot/control JSON·담당자 정보는 공개하지 않습니다. 정책만 미정이면 POLICY_UNRESOLVED와 빈 sessions 배열입니다. stop에는 공통 명령 blocker3개와 IN_FLIGHT_COMMAND_ORDER_UNRESOLVED를 반환합니다.

| HTTP / code | 의미 |
|---|---|
| 400 INVALID_REQUEST | 경로ID/commandId/reason 타입·형식·범위 오류 |
| 401 AUTH_REQUIRED | 미인증·유효하지 않은 주체·알 수 없는 접근 정책 |
| 403 ACCESS_DENIED | HQ 아님·기관/시험/고사실 범위 밖·미존재 자원. 상태/blocker 비공개 |
| 409 SESSION_STATE_CONFLICT | 빈 교시·종료 시험·불가 상태·문맥 변경 |
| 409 PREPARATION_INCOMPLETE | start의 세션 READY/snapshot/baseline 저장 사실 부족 및 미정 정책 |
| 409 POLICY_UNRESOLVED | 저장 사실이 있어도 제어·준비·ACK 계약 미확정 |

SESSION_STATE_CONFLICT details는 periodId/periodState/reason입니다. reason은 NO_SESSIONS, EXAM_ENDED, START_NOT_ALLOWED, STOP_NOT_ALLOWED, SESSION_STATE_MISMATCH, CONTEXT_CHANGED입니다.

## 보존과 후속 구현

시험·교시·세션 상태/시각/버전, 배치, 기준선, snapshot, control_json, 센서, 허용 기기, 사건·조치·보고서를 변경하지 않습니다. 기존 JSON을 ACK/성공으로 해석하거나 정리·덮어쓰기하지 않습니다. V1/seed/ERD 구조 변경도 없습니다.

commandId 형식만 검증하며 접수/저장하지 않으므로 **영속 멱등 접수·원 영수증 반환·COMMAND_PAYLOAD_CONFLICT 성공 계약은 아직 미구현**입니다. 같은 요청도 현재 권한/상태를 다시 검증하며, 저장된 접수 영수증처럼 같은 응답을 보장하지 않습니다.

성공 경로 전에 READY/불변 snapshot/기준선의 신뢰 자료, 교시·세션별 명령 ID/payloadHash/구성 버전·영속 조회/재전송, ACK·역순/부분 실패·시작 중 종료, 종료 기준 시각의 원자적 저장·지연 데이터/리포트 계약을 확정해야 합니다. FE/Python/MQTT/WS/장비 연동은 하지 않았습니다.

## 검증

실제 PostgreSQL16 Testcontainers HTTP 테스트 `PeriodControlApiIntegrationTest`로 권한·입력·상태·정책, 원본 보존·동시 UUID, 잠금 대기 중 역할 회수/세션 이동/교차기관 삽입 및 room-first 담당자 FK 교착 회귀를 확인합니다.

```powershell
.\service-api\gradlew.bat -p service-api integrationTest --tests '*PeriodControlApiIntegrationTest'
.\service-api\gradlew.bat -p service-api check bootJar javadoc --rerun-tasks
```

2026-10-29 기본 전체 명령 검증: 단위51+실제PostgreSQL 통합321=**372개**, 실패/오류/건너뜀0. 신규 교시 검증38개 포함. 독립 코드·문서 검토 Important 이상0. Javadoc은 UTF-8/DocLint 유지, 기존 기본 생성자 경고6개이며 생성물은 `service-api/build/docs/javadoc/`에만 두고 Git에 올리지 않습니다. 원격 Node relay CI와 로컬 Java/DB 실행은 구분합니다.
