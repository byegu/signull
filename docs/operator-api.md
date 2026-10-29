# 담당자 등록·조회·고사실 배정 API

작업 S15P31B104-98 · 강병구 · 에픽44 · High · 4주차 · 검토 목표2026-10-30 · 초기 추정3SP.
현재 Notion OP-01~03 목록을 브라우저에서 확인하고 상세 예시·Flyway V1/ERD v0.2·기존 AccessPolicy와 대조했습니다. 커넥터는 Notion404/Jira재인증 오류여서 로그인된 브라우저로 확인·기록했습니다.

## API와 권한

| ID | Method / URL | 접근 | 결과 |
|---|---|---|---|
| OP-01 | GET /api/v1/exams/{examId}/operators | ORG/HQ | 현재 기관·시험 범위의 담당자/배정 목록,200 |
| OP-02 | POST /api/v1/exams/{examId}/operators | ORG | 담당자와 고사실 배정의 원자적 생성,201/operatorId |
| OP-03 | PUT /api/v1/operators/{operatorId}/rooms | ORG | 담당자 최종 고사실 배정 집합 교체,200 |

ORG는 자신의 기관 시험·고사실만 관리합니다. HQ는 자신의 한 시험의 담당자 목록만 조회할 수 있고 등록·배정 변경은 할 수 없습니다. HALLWAY/PROCTOR는 이 관리 API에 접근하지 못합니다. 역할 입력값을 인증 역할로 취급하지 않으며 기관 ID·배정한 사람은 로그인 주체에서 결정합니다. SERVICE·미구현 경로는 계속 기본 거부합니다.

data/meta·error/meta·문자열 BIGINT·UTC 계약을 유지합니다. OP-01은 role(HQ/HALLWAY/PROCTOR), cursor, limit를 지원합니다. 기존 목록 계약인 기본20/최대100, operatorId 오름차순 keyset이며 마지막 nextCursor는 null입니다. 커서를 바꿔도 부모 시험·기관 SQL 범위를 넘지 못합니다.

## 등록

```json
{
  "name":"복도 담당자",
  "role":"HALLWAY",
  "contact":"무전 3",
  "roomIds":["1","2"]
}
```

name은 공백이 아닌 최대60자, role은 위 세 가지 **문자열 코드**, contact는 선택·최대150자입니다. 숫자0/1/2나 문자열 "0"/"1"/"2"를 enum 순서로 변환하지 않고400으로 거부합니다. 이름의 유일성·고사실당 담당자 수·HQ 최소 인원 등 명세에 없는 규칙은 추가하지 않았습니다. roomIds는 필수 문자열 BIGINT 배열이며 빈 배열은 미배정 등록입니다. 같은 기관 고사실이면 세션이 없는 재사용 방도 배정할 수 있고, 시험 세션은 자동으로 만들지 않습니다.

응답 data는 `{"operatorId":"22"}`입니다. 역할·contact·고사실 소유권을 검증한 뒤 담당자와 배정을 같은 트랜잭션으로 저장합니다. 실패하면 일부 담당자/배정을 남기지 않습니다. assigned_by는 기관 ID, validity_json은 기존 스키마의 기본 빈 객체입니다.

**등록은 로그인 자격 발급이 아닙니다.** credential_hash는 NULL, access_policy_json은 기본 `{}`로 둡니다. 코드·비밀번호·토큰을 만들거나 응답하지 않고 AUTH-02도 열지 않습니다. 기존 담당자의 자격 해시·접속 정책을 이 관리 API로 바꾸지 않습니다. 테스트의 담당자 JWT는 테스트 코드만 서명한 fixture이며 제품의 발급 경로가 아닙니다.

## 조회와 교시 제한 표시

```json
{
  "data":{
    "items":[{
      "operatorId":"22","name":"복도 담당자","role":"HALLWAY","contact":"무전 3",
      "roomIds":["1","2"],"periodIds":null,"policyStatus":"UNRESTRICTED"
    }],
    "nextCursor":null
  },
  "meta":{"requestId":"<서버 UUID>","serverTime":"<UTC>"}
}
```

roomIds는 현재 설정된 배정 목록입니다. 특히 HQ의 실제 시험 전체 권한과 동일한 목록이라는 뜻은 아닙니다. API 소비자는 `/me`와 자원별 가드를 따라야 합니다. 자격·정책 JSON 원문·코드·해시를 조회 SELECT나 응답에 포함하지 않습니다. 접속 정책 비교는 DB에서 빈 객체 여부만 가져옵니다.

교시 제한의 표현·발급 정책이 미정이므로 periodIds는 **null**입니다. 시험의 모든 교시를 제한 목록인 것처럼 채우거나 미정 JSON의 키를 추측하지 않습니다. policyStatus는 이번 구현의 구성 상태 표시입니다.

- `UNRESTRICTED`: 담당자 접속 정책 및 배정 제한 JSON이 모두 `{}`. 추가 JSON 제한을 설정하지 않은 기존 상태입니다. 기관·시험·역할·방 배정 권한은 여전히 적용됩니다.
- `UNRESOLVED`: 하나라도 비어 있지 않아 해석 계약이 없는 상태. 행에 저장된 배정은 표시하지만 실제 접근 허용/차단을 확정하는 상태는 아닙니다. 이 관리 API는 해당 담당자의 배정 변경을 거부합니다.

실제 접근은 기존 가드와 구분합니다. 본인의 access_policy_json이 비어 있지 않으면 인증 단계에서 거부하고, HALLWAY/PROCTOR는 비어 있지 않은 배정 제한을 범위 검사에서 거부합니다. HQ는 현재 시험 전체 권한 경로를 사용하여 개별 validity_json만으로 접근을 거부하지 않습니다. HQ의 시험 전체 권한과 미래 교시 제한의 관계는 이번에 새로 정하지 않았습니다.

이 상태 필드는 교시별 인증 방식을 새로 정한 것이 아닙니다. 형식이 확정되면 DTO와 정책 검증을 함께 수정해야 합니다. 배정의 소유 기관/assigned_by가 다른 비정상 연결은 외부 방 ID를 노출하지 않고 조회·변경 모두403으로 거부합니다.

## 배정 변경·해제

```json
{"roomIds":["2","4"]}
```

PUT은 전체 최종 집합을 받습니다. `{"roomIds":[]}`는 전체 배정 해제입니다. 그대로 남는 방은 assignment_id와 assigned_by를 유지하고 제거/추가한 방만 반영합니다. 같은 요청을 다시 보내도 배정 행을 모두 지웠다가 재생성하지 않습니다. 서로 다른 담당자가 같은 방을 맡는 것은 기존 UNIQUE(operator_id,exam_room_id) 범위 밖의 새 금지 규칙으로 만들지 않았습니다.

응답 data 예시는 `{"operatorId":"22","roomIds":["2","4"],"periodIds":null,"policyStatus":"UNRESTRICTED"}`입니다. roomIds는 숫자 ID순으로 정렬합니다.

담당자 행 FOR UPDATE → 권한/기존 제한 재확인 → 현재/새 고사실을 ID순 잠금 → 차집합 삭제·추가 순서입니다. 동시 PUT은 직렬화되어 최종 결과가 한 요청의 완전한 집합이고, 두 요청의 일부가 합쳐지지 않습니다. 명세에 없는 expectedVersion·동시 편집 승인 흐름은 추가하지 않았으므로 뒤에 커밋한 유효 요청이 최종 집합이 됩니다.

비어 있지 않은 periodIds를 보내면409 POLICY_UNRESOLVED입니다. 생략·null·빈 배열은 새 교시 제한을 설정하지 않습니다. 이 경우에도 기존 담당자/배정 정책 JSON이 비어 있지 않으면 **변경 자체를 거부**하여 저장된 제한을 제거하지 않습니다. 요청이 빈 roomIds라고 해서 제한을 지우는 우회 경로가 되지 않습니다.

시험 상태에 따른 별도 등록/배정 금지 정책은 확정하지 않았습니다. 현재 서비스는 배정 커밋 이후 **같은 기존 JWT의 다음 REST 요청**과 `/me`에서 DB의 새 배정을 검사합니다. 이미 진행 중인 요청을 취소하거나 WebSocket 구독을 해제하는 구현은 아닙니다. WebSocket은 아직 없으며, 구현 시 CONNECT/SUBSCRIBE·재연결·배정 변경 후 기존 구독 재검증/해제를 이 데이터와 연결해야 합니다. 탐지 명령/시작과 동시 변경의 잠금 순서도 후속 API에서 맞춰야 합니다.

## 오류

| HTTP / code | 상황 |
|---|---|
| 400 INVALID_REQUEST | 잘못된 역할·이름/연락 길이·roomIds 타입·문자열 ID·필터·커서·필수값 |
| 401 AUTH_REQUIRED | 인증 없음/잘못된 JWT. 미해석 본인 접속 정책은 기존 인증 단계에서도 차단 |
| 403 ACCESS_DENIED | 역할/기관/시험 범위 밖, 없는 담당자·방, 비정상 기관 연결 |
| 409 DUPLICATE_ASSIGNMENT | 한 요청에 같은 방 중복 |
| 409 POLICY_UNRESOLVED | 비어 있지 않은 교시 제한 요청 또는 미해석 기존 정책. details.policy는 PERIOD_RESTRICTION/EXISTING_POLICY |

## 실행·인수

Docker 실행 후 service-api에서 `gradlew.bat check bootJar javadoc`를 실행합니다. 실제 PostgreSQL 통합 테스트이며 H2로 대체하지 않습니다. FE mock·기관/담당자 인증 화면은 이번 작업에서 변경하지 않습니다. Flyway V1·seed·ERD 구조도 변경하지 않습니다.

브랜치 feature/S15P31B104-98-operator-assignment-api, base846f154. 선행 MR17→18→19가 미병합이므로 임시 target은 feature/S15P31B104-97-exam-room-api입니다. 선행 병합 뒤 새 develop 위로 이번 커밋만 정렬·target 변경하고 사람 리뷰1명·파이프라인·최종 검증을 거쳐야 합니다. 자동 병합/배포하지 않습니다.

2026-10-28 검증 결과: `check bootJar javadoc` 성공, **단위24 + 실제 PostgreSQL 통합79 = 103개**, 실패·오류·건너뜀0. 새 담당자 API 통합24개는 권한/기관/시험/비밀값, 중복·미정 정책·실패 원자성, 재전송 ID 보존, 동시 최종 집합, 같은 기존 JWT의 REST 배정 변경을 포함합니다. 독립 리뷰의 숫자 role→enum 변환 문제를 HTTP 실패로 재현하고 FAIL_ON_NUMBERS_FOR_ENUMS로 보완했으며 정상 문자열 세 역할의 생성도 확인했습니다.

별도 일회용 DB/dev JAR에서 기관 로그인 → 담당자 등록201 → 목록200 → 배정 변경200 → 비어 있지 않은 교시 요청409/기존 배정 보존 → 전체 배정 해제200과 NULL 자격/기본 접속 정책 유지까지 확인했습니다. 테스트 앱과 임시 DB를 종료했고 기존 개발 DB를 변경하지 않았습니다. Javadoc은 `service-api/build/docs/javadoc/index.html`에 생성했으며 기존 기본 생성자 설명 경고6개가 남습니다. UTF-8/DocLint를 유지하고 생성물은 커밋하지 않습니다.
