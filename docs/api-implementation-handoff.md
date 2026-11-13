# 센서·탐지·기준선·사건 API 구현 인수

2026-11-09 · Jira [178](https://ssafy.atlassian.net/browse/S15P31B104-178) · 기준 develop `5089768`

사용자 요청: 기존 구현을 유지하고 없는 API의 라우팅·DTO·권한만 준비합니다. 김민석 담당의 장비/분석/조회 내부 기능을 대신 구현하지 않습니다. **새로 추가한 7개 API는 현재 정상 권한·정상 입력에서도 501이며 사용 가능한 기능으로 표시하면 안 됩니다.**

근거는 사용자가 보낸 Notion 목록 캡처 4장, 현재 Controller/Service/SecurityConfig, Flyway V1~V4, 저장소 기능 문서입니다. 이번 확인에서 Notion 플러그인은 원본 명세 페이지에 404를 반환했습니다. 캡처에서 잘린 필드와 기존 문서에서 합의되지 않은 성공 응답은 아래에서 **인수 초안**으로 구분했습니다. [Jira20 계약 초안 MR86](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/86)은 별도이며 이번 변경에 병합하지 않았습니다.

## 1. 전체 대조표

| ID | 경로 (`/api/v1` 기준) | 현재 코드와 인수 범위 |
|---|---|---|
| SENSOR-01 | GET `/sensors` | 기존 `SensorController/Service.list` 보존. DB 등록 센서·설치·capabilities 조회 |
| SENSOR-02 | PUT `/sensors/{nodeId}/placement` | 기존 `save` 보존. 현재 설치 초안 변경과 경계/잠금 검증 |
| SENSOR-03 | POST `/sensors/{nodeId}/identify` | 신규 경계. `SensorOperationService.executeIdentify` 내부 미구현 |
| SENSOR-04 | POST `/sessions/{sessionId}/sensor-replacements` | 신규 경계. `executeReplacement` 내부 미구현 |
| SENSOR-05 | POST `/sessions/{sessionId}/sensor-exclusions` | 신규 경계. `executeExclusion` 내부 미구현 |
| CONTROL-01/02 | POST `/periods/{periodId}/start`, `/stop` | 기존 `PeriodControlService`·`LifecycleService` 보존. 영속 명령·전송/재시도·콜백 기반 전이 구현. RF 상대 서버/장비 실제 동작은 별도 |
| SESSION-01 | GET `/sessions/{sessionId}` | 기존 `SessionService.detail` 보존 |
| SESSION-02 | POST `/sessions/{sessionId}/ready` | 기존 `PreparationService` 보존. 인증된 준비 증거 검증·불변 snapshot 생성 |
| TEST-01/02 | POST `/sessions/{sessionId}/test/start`, `/test/stop` | 신규 경계. `DetectionTestService.executeStart/executeStop` 내부 미구현 |
| ALLOW-01 | POST `/sessions/{sessionId}/allowed-devices` | 기존 `SignalManagementService` 보존. 허용 기기 DB 등록 |
| ALLOW-02 | DELETE `/sessions/{sessionId}/allowed-devices/{id}` | 기존 해제 이력 보존. 목록 캡처의 잘린 경로와 달리 **대상 id가 필요** |
| BASE-01 | POST `/sessions/{sessionId}/baseline-measurements` | 기존 `BaselineService.request` 보존. 요청 영속 접수이며 실제 측정 자동 실행이 아님 |
| BASE-02 | GET `/sessions/{sessionId}/baseline` | 기존 `BaselineService.detail` 보존. 미산출/검증 증거 구분 |
| BASE-03 | POST `/sessions/{sessionId}/baseline/reviews` | 기존 `SignalManagementService` 보존. 신호 검토·이력/멱등 처리 |
| ACTION-01 | POST `/events/{eventId}/actions` | 기존 `EventActionService` 보존. ORG/HQ_ACK·HALLWAY_ACK·PROCTOR_ACK·FIELD_RESULT(현장 결과→field_result)·메모 구현. RELAY/CORRECTION은 기존 409 POLICY_UNRESOLVED |
| EVENT-01 | GET `/sessions/{sessionId}/events` | 신규 경계. `EventQueryService.fetchList` 내부 미구현 |
| EVENT-02 | GET `/events/{eventId}` | 신규 경계. `fetchDetail` 내부 미구현 |

기존 추가 API도 유지합니다: `GET /events/{eventId}/actions`, `GET /sessions/{sessionId}/allowed-devices`, `POST /periods/{periodId}/sessions`, 교시 명령 조회·재시도, 내부 preparation-context/evidence와 command result. 새 응답 예시를 이유로 기존 계약·데이터를 변경하지 않습니다.

## 2. 공통 처리와 역할

신규 Controller는 정확한 HTTP 메서드·경로만 SecurityConfig에 추가했습니다. 내부 API 전체나 경로 하위 wildcard는 개방하지 않았습니다. 기존 JWT 검증, DB의 현재 주체, 기관·시험·배정, 공통 `data/meta`·`error/meta`와 캐시 금지를 재사용합니다.

| 기능 | 기능 권한 | 자원 범위 |
|---|---|---|
| LED·센서 교체/제외·사전 탐지 테스트 | `PREPARATION_WRITE`: ORG/HQ/PROCTOR | ORG 같은 기관, HQ 담당 시험, PROCTOR 현재 배정·시험/교시/세션 준비 상태. HALLWAY 거부 |
| 사건 목록·상세 | `EVENT_READ`: ORG/HQ/HALLWAY | ORG 같은 기관, HQ 담당 시험, HALLWAY 현재 배정 고사실. PROCTOR 거부 |

- 기관이 본부라는 최신 결정 유지. 기존 HQ/HALLWAY 데이터·권한과 호환하며 별도 로그인 정책을 새로 만들지 않습니다.
- 없는 자원과 권한 밖 자원은 기존 정책대로 403으로 동일하게 처리합니다.
- 센서 제어는 기관 소유권과 현재 설치 방 접근을 확인합니다. 미설치 재고는 기존대로 ORG만 접근 가능합니다.
- 교체는 old/new **둘 다** 검사합니다. oldNode와 제외 node는 대상 세션의 고사실에 현재 설치되어 있어야 합니다. 새 센서를 다른 방에서 옮길 수 있는지/점유 정책은 내부 구현 시 별도 결정합니다. 지금 501이므로 재배치가 허용·실행되지는 않습니다.
- 현재 가드는 준비 권한을 사용하므로 PROCTOR의 시험 진행 중 교체/제외/테스트는 허용하지 않습니다. 운영 중 긴급 교체를 지원하려면 별도 권한·상태 정책부터 합의해야 합니다.

| HTTP | code | 의미 |
|---|---|---|
| 400 | INVALID_REQUEST | 경로 ID·JSON 타입·필수 필드·UUID·버전·쿼리 형식 오류 |
| 401 | AUTH_REQUIRED | 무인증/잘못된 토큰/미지원 인증 주체 정책 |
| 403 | ACCESS_DENIED | 역할·기관·시험·배정·센서/세션 관계 불일치, 없는 자원 |
| 501 | FEATURE_NOT_IMPLEMENTED | 권한·입력 검사 후 도달한 내부 미구현 지점. 작업 접수나 장비 성공이 아님 |

```json
{
  "error": {
    "code": "FEATURE_NOT_IMPLEMENTED",
    "message": "API 입력·권한 경계만 준비되어 있으며 실제 기능은 아직 연결되지 않았습니다.",
    "details": { "feature": "SENSOR-03" }
  },
  "meta": { "requestId": "요청 추적 ID", "serverTime": "2026-11-09T04:00:00Z" }
}
```

## 3. 신규 입력 계약

### LED 식별 / 테스트 시작·종료

```json
{ "commandId": "3ff2e0d6-6252-4cbc-9832-aa3eeb872fc2" }
```

`SensorOperationModels.Identify`, `DetectionTestModels.Command`. UUID는 표준 36자 문자열입니다. 같은 명령 재시도는 같은 ID를 사용할 방향이지만 **이번 구현은 접수/멱등 저장 자체를 하지 않습니다.**

### 센서 교체

```json
{ "oldNodeId": "1", "newNodeId": "2", "reason": "기존 수신 노드 점검", "expectedVersion": 0 }
```

`SensorOperationModels.Replace` → 검증 후 `Replacement(long oldNodeId, long newNodeId, String reason, int expectedVersion)`.

### 센서 제외

```json
{ "nodeId": "1", "reason": "수신 상태 점검", "expectedVersion": 0 }
```

`SensorOperationModels.Exclude` → `Exclusion(long nodeId, String reason, int expectedVersion)`.

ID는 JSON 문자열 양의 BIGINT, 서로 같은 old/new는 400입니다. `expectedVersion`은 세션 INTEGER와 맞춘 0 이상 JSON 정수이며 문자열/소수/boolean은 거부합니다. 사유는 공백이 아닌 최대 4,000자 문자열입니다. 이 두 변경 요청의 필수 필드/길이 제한은 캡처의 필드와 기존 세션 버전·메모 검증에 맞춘 **이번 경계의 구현 기준**이며, 교체의 캡처 밖 세부 계약은 내부 구현 전 검토해야 합니다. 현재 버전과의 비교·기준선 무효화·제외 허용 판정은 아직 하지 않습니다.

### 사건 목록·상세

`GET /api/v1/sessions/1/events?severity=HIGH&status=OPEN&limit=20`

- `severity`: 생략 가능, 제공 시 공백 아닌 20자 이하. 현재 DB/테스트의 HIGH와 계약 초안의 SUSPICIOUS가 혼재하므로 enum을 확정하지 않고 문자열 형식만 검사합니다.
- `status`: 생략 또는 기존 사건 상태 OPEN/REVIEWING/RELAYED/CLOSED.
- `limit`: 기존 목록 기준 기본 20, 1~100.
- `cursor`: 생략 또는 공백 아닌 1,024자 이하 불투명 문자열. 정렬·인코딩을 합의하지 않았으므로 아직 해석하지 않습니다. 내부 구현에서 반드시 유효성/필터 귀속을 검사해야 합니다.
- 상세는 경로의 `eventId`만 받습니다.

## 4. 성공 반환 DTO — 내부 구현 전 검토할 초안

현재 아래 성공 값은 **반환되지 않습니다.** 연결할 때 타입과 null 의미를 확정하고 계약 테스트를 추가합니다. Controller는 식별/테스트에 202, 변경/조회에 200을 준비했지만 내부 함수가 항상 501을 던지므로 가짜 성공은 없습니다.

| 메서드 | 반환 타입과 준비된 필드 |
|---|---|
| `executeIdentify(principal, nodeId, commandId)` | `Identification(nodeId, commandId, state)` |
| `executeReplacement(principal, sessionId, Replacement)` | `Changed(sessionId, version, warnings, requiresPreparation)` |
| `executeExclusion(principal, sessionId, Exclusion)` | 동일 `Changed` |
| `executeStart/executeStop(principal, sessionId, commandId)` | `Accepted(sessionId, commandId, mode, state)` |
| `fetchList(principal, sessionId, Query)` | `CursorPage<Summary>(items, nextCursor)` |
| `fetchDetail(principal, eventId)` | `Detail(event, snapshotVersion, locationCandidates, evidence)` |

`Summary`: eventId, sessionId, eventVersion(정밀도 보존 문자열 초안), revision(int), severity, status, fieldResult, dataKind, firstObservedAt, lastObservedAt.
`SeatCandidate`: seatId, score(Double, 확률 보장 없음). `Evidence`: code, description.

`state`의 명령 상태 값, `requiresPreparation` 판정, `snapshotVersion`의 실제 참조, 미산출 후보 null/빈 배열 구분, 근거 공개 범위, 상세 조치 포함 여부는 미정입니다. 기존 조치 이력 GET이 있으므로 DTO에 무제한 이력을 넣지 않았습니다. DTO를 컴파일 가능하게 마련한 것이 이 정책들을 승인한 뜻은 아닙니다. 성공 예시를 만들기 전에 이 항목부터 26/27/32 담당 범위와 맞춰야 합니다.

## 5. 민석 담당 내부 구현 지점

파일은 `backend/src/main/java/com/signull/service/` 아래입니다.

1. `sensor/SensorOperationService`: `executeIdentify`, `executeReplacement`, `executeExclusion`의 501을 실제 구현으로 대체합니다. 현재 Service는 **readOnly 트랜잭션**입니다. 쓰기 구현 시 트랜잭션·노드→방 잠금 및 기존 lifecycle 잠금 순서를 조정하고, 잠금 뒤 현재 권한·버전을 재검증합니다. 다른 방/교시가 사용 중인 노드 점유, 최소 센서 수, 준비 증거/구성 hash·스냅샷, 재측정과 진행 중 허용 여부가 선행 결정입니다. 현재 설치 초안 갱신만으로 과거 세션 snapshot을 덮으면 안 됩니다.
2. `session/DetectionTestService`: `executeStart`, `executeStop`. TEST 실행 상태/수명·시간 제한·멱등 키·ACK·늦은 응답·실교시와 센서 점유를 정합니다. TEST는 dataKind(LIVE/REPLAY/SYNTHETIC)가 아니며 실교시 `/periods/.../start`를 호출해 대신하면 안 됩니다. 서버 재기동 후 복구가 가능한 명령 저장까지 구현한 뒤에만 202를 반환합니다.
3. `event/EventQueryService`: `fetchList`, `fetchDetail`. Jira26의 저장·조회와 연결합니다. 기관/세션 범위를 SQL에서도 제한하고 안정적 정렬·동점 처리·필터에 묶인 커서·조회 후 권한 검사를 구현합니다. 분석 revision과 운영 자원 version을 구분하고 `analysis_json` 전체나 raw MAC을 그대로 반환하지 않습니다. 좌석은 과거 세션 스냅샷 기준입니다. 없는 자원은 기존 403 정책을 유지합니다.

`BoundaryInput`은 타입 검증과 501 생성만 공통화했습니다. 빈 Repository나 실제 동작이 없는 DB 테이블은 추가하지 않았습니다. 함수 안에 코드를 넣기만 하면 배포 가능하다는 의미는 아니며, 쓰기 트랜잭션·성공/실패 테스트·계약 문서까지 함께 변경해야 합니다.

### 기존 기능에 남아 있는 연동

- 기준선 요청은 접수까지만 제공하며 실제 분석 측정 실행·관측 결과/검토 신호 공급은 후속 작업입니다. `docs/baseline-api.md`, `baseline-signal-api.md`, `service-interface.md`를 따릅니다.
- READY/실교시 lifecycle은 이미 구현되어 있습니다. `docs/control-mvp-policy.md`의 현재 기본값과 증거/명령 계약을 보존합니다. RF 분석 서버의 수신·영속 접수·실측·결과 콜백을 연결하고 실물로 검증하는 작업이 남습니다.
- ACTION-01의 ACK·현장 결과(FIELD_RESULT)와 메모는 이미 저장됩니다. RELAY/CORRECTION은 409 유지. 이것을 신규 501로 바꾸거나 동작하는 ACK를 비우지 않습니다.
- 사건 ingest·실시간 발행/구독은 이번 7개 공개 경로와 별개이며 Jira26/27 소유입니다. SecurityConfig에 내부 wildcard를 추가하지 않습니다.
- 보드 하드웨어 지원과 현재 펌웨어 실측 능력은 다릅니다. LED 식별 가능 여부는 `capabilities.validated.ledIdentify` 및 실제 펌웨어 지원을 확인해야 하며 C3/C5 모델명만 보고 지원한다고 응답하지 않습니다.

## 6. 검증과 완료 경계

`ApiBoundaryIntegrationTest`는 실제 PostgreSQL·JWT로 7개 경로의 401/403/400/501, 기관·시험·고사실 배정/회수, 센서 두 개의 소유권과 미설치 재고, PROCTOR 준비 상태, DB 무변경을 확인합니다. 기존 기능은 전체 `check bootJar javadoc`로 회귀 검증합니다. 장비·RF 서버 실제 연결 검증은 이 작업에 포함하지 않습니다.

검증 결과와 MR 주소는 MR/Jira 및 로컬 개발기록에 남깁니다. 민석 담당 내부 로직이 남아 있다는 사실과 이번 API 경계 작업 완료는 구분합니다.
