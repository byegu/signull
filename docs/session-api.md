# 교시별 고사실 세션 생성·조회 API

> 2026-11-04 갱신: 준비 완료·실제 교시 제어의 현재 동작은 [MVP 정책](control-mvp-policy.md), [준비 API](session-preparation-api.md), [교시 API](period-control-api.md), [내부 계약](service-interface.md)을 우선합니다. 아래 초기 검증 단계의 미정/차단 설명과 구분합니다. 기준선 요청 자체는 계속 영속 접수만 제공하며, 인증된 증거가 있는 baseline GET은 VERIFIED를 구분합니다.
Jira S15P31B104-100 · 담당 강병구 · 에픽44 · High · 현재4주차 · 리뷰 목표2026-10-30 · 초기 추정3SP(팀 확정 전).

## 적용 명세와 범위

현재 Notion의 EXAM-04/SESSION-01 목록과 로컬 상세 예시, docs/db/erd.md의 ERD v0.2, 실제 Flyway V1, 기존 기관·배정·센서 API를 대조했습니다. Notion 커넥터404와 Jira 재인증 오류는 로그인된 Chrome으로 확인했습니다. 실행 스키마·개발 seed는 변경하지 않았습니다.

| 명세 | HTTP | 접근 | 결과 |
|---|---|---|---|
| EXAM-04 | POST /api/v1/periods/{periodId}/sessions | ORG | 교시×고사실 초안 일괄 생성,201 |
| SESSION-01 | GET /api/v1/sessions/{sessionId} | ORG/HQ/HALLWAY/PROCTOR·현재 범위 | 저장된 세션 상태·출처·확정 구성·기준선,200 |
| 기존 EXAM-03 | GET /api/v1/exams/{examId} | 기존 권한 유지 | periods[].sessions에 같은 공통 세션 DTO 제공 |

교시별 조회는 기존 시험 상세를 사용합니다. GET /periods/{periodId}/sessions나 세션 수정·삭제·READY·시작/종료 API는 추가하지 않았습니다. 모든 업무 요청은 Bearer 인증과 기존 data/meta·error/meta를 사용하며 ID는 BIGINT 문자열, 응답 시각은 UTC입니다.

## 생성 요청과 데이터 구분

기존 명세의 요청은 roomIds뿐이지만 V1의 exam_room_session.data_kind는 NOT NULL이고 CHECK가 **LIVE/REPLAY/SYNTHETIC**만 허용합니다. 기본값도 없습니다. 이 필드를 비우거나 TEST라는 새 데이터 종류를 만들거나 LIVE/SYNTHETIC를 자동 선택하지 않습니다.

**이번 구현 계약 보완:** `dataKind`를 명시한 요청만 저장합니다. 생략·null은409 POLICY_UNRESOLVED(policy=SESSION_DATA_KIND), 잘못된 코드·타입은400 INVALID_REQUEST입니다. 어떤 운영 상황에서 어떤 종류를 선택할지는 여전히 미정이며 프론트가 자동 기본값을 넣으면 안 됩니다. 입력값 검증이 해당 데이터의 실제 출처를 증명하는 것은 아닙니다. 분류 규칙·입력 주체·변경 가능 여부·시연 기본값은 별도 결정입니다.

```http
POST /api/v1/periods/2/sessions
Authorization: Bearer <organization token>
Content-Type: application/json
```

```json
{
  "roomIds": ["11", "12"],
  "dataKind": "SYNTHETIC"
}
```

위 SYNTHETIC는 합성 fixture를 명시한 예시일 뿐 실제 시험·시연의 기본값이 아닙니다. 한 요청의 모든 세션은 같은 명시적 종류를 사용합니다. 종류를 섞어 저장할 때는 각 종류가 확인된 별도 요청을 사용해야 합니다. roomIds는 하나 이상의 실제 JSON 양의 BIGINT 문자열 배열이고 같은 ID를 중복 넣을 수 없습니다. 입력 순서대로 결과를 반환하며 잠금 순서는 별도로 정렬합니다.

기관은 자신의 시험에 속한 교시와 같은 기관 고사실만 연결합니다. HQ도 생성할 수 없습니다. 모든 방을 먼저 검증한 뒤 저장하며 한 방이라도 권한 밖·미존재·중복이면 전체를 저장하지 않습니다. 기존 교시와 방의 조합을 재전송하면409 DUPLICATE_ASSIGNMENT이며 기존 레코드를 upsert하거나 데이터 종류를 바꾸지 않습니다.

생성은 대상 시험 PREPARING/READY, 교시 PREPARING에서만 허용합니다. 기준선 만료 후 재준비로 교시가 PREPARING이 된 경우에도 기관 계정에 같은 생성 조건을 적용합니다. 다른 교시의 같은 방에 별도 PREPARING 초안을 만드는 것은 가능하지만 센서 점유·기준선 공유·동시 시험 진행을 허용하는 정책이 아닙니다.

배치 미확정·센서0개도 초안은 만들 수 있습니다. 생성 때 준비 완료 기준을 적용하지 않습니다. 요청의 state/version/configSnapshot/baseline/organizationId 등을 넣어도 실제 생성 상태와 소속으로 사용하지 않습니다. 생성 결과는 항상 PREPARING/version0/configSnapshot null/baseline null입니다. 부모 시험·교시 상태, 현재 방/센서, 다른 세션 기준선은 변경하지 않습니다.

## 생성·조회 공통 응답

```json
{
  "data": {
    "sessions": [
      {
        "sessionId": "101",
        "periodId": "2",
        "roomId": "11",
        "state": "PREPARING",
        "version": 0,
        "readiness": null,
        "configSnapshot": null,
        "baseline": null,
        "analysisState": null,
        "dataKind": "SYNTHETIC"
      }
    ]
  },
  "meta": {"requestId": "example", "serverTime": "2026-10-28T07:00:00Z"}
}
```

POST는 위처럼 data.sessions 배열을 반환합니다. GET /sessions/101의 data는 배열 안의 단일 세션 객체입니다. 시험 상세의 periods[].sessions도 같은 SessionView를 사용합니다. 기존 응답 필드는 유지하며 저장된 **dataKind를 추가**했습니다.

로컬 초기 상세 예시의 version3·readiness.ready=false/BASELINE_REQUIRED·analysisState=IDLE은 새 세션의 실제 산출 근거가 아닙니다. 초기 버전은 V1 기본값과 일치하는0이고, readiness/analysisState는 아직 계산하지 않아null입니다. false나 IDLE을 만들어 준비 실패 또는 정상 분석 대기로 단정하지 않습니다. READY/ENDED 기존 세션을 조회해도 저장된 state/version/snapshot/baseline은 그대로 반환하고 미산출 readiness는null입니다.

## 권한과 동시성

- 기관은 소유 시험·고사실의 세션, HQ는 담당 시험, HALLWAY는 담당 시험의 현재 배정 방, PROCTOR는 같은 배정 범위의 기존 준비 상태에서 조회합니다. 기존 감독관의 시험 진행 중 제한은 유지합니다.
- 이전 JWT도 현재 DB 역할·배정·정책을 다시 확인합니다. 담당자 인증 발급은 추가하지 않았습니다. 비어 있지 않은 미정 access_policy_json은 기존401, HALLWAY/PROCTOR의 미정 배정 validity_json은403으로 차단합니다. HQ의 배정 범위는 기존 시험 전체 규칙을 유지합니다.
- 교시가 속한 시험과 실제 고사실의 기관이 다르면 FK가 존재해도403입니다. 다른 기관·동일 기관의 담당 외 시험·없는 세션을 구분해 노출하지 않습니다.
- 생성 잠금 순서는 시험 행 → 교시 행 → 고사실 ID 오름차순입니다. 시험·교시는 **FOR NO KEY UPDATE**, 고사실은 FOR UPDATE를 사용합니다. 잠금 대기 후 권한·소유권·대상 상태를 재검사하고 중복을 검사합니다. 같은 교시의 동일·부분 중첩 일괄 요청은 직렬화되고 하나의 완전한 묶음만 저장됩니다. V1 UNIQUE(period_id,exam_room_id)도 유지합니다.
- 담당자 생성은 방을 먼저 잠근 뒤 exam_operator INSERT의 시험 FK 검사로 KEY SHARE를 얻습니다. 시험을 FOR UPDATE로 잠그면 시험↔방 교착이 생기므로, 키를 변경하지 않는 이번 상태 보호는 KEY SHARE와 호환되는 FOR NO KEY UPDATE로 제한합니다. 이 순서는 실제 PostgreSQL 회귀 테스트로 재현·검증합니다. 근거: [PostgreSQL16 행 잠금](https://www.postgresql.org/docs/16/explicit-locking.html#LOCKING-ROWS). 향후 세션 시작·확정도 잠금 순서와 FK의 암묵 잠금을 함께 고려해야 합니다. 외부 SQL 변경이나 미구현 제어 API와의 원자성까지 보장하지 않습니다.
- 새 세션 참여 방은 기존 HQ의 시험 범위 조회에 반영됩니다. HALLWAY/PROCTOR 배정은 자동 생성하지 않습니다.

## 오류와 미정 사항

| HTTP / code | 상황 |
|---|---|
| 400 INVALID_REQUEST | 빈 방 목록·잘못된 ID/배열·지원하지 않는 dataKind 코드/타입 |
| 401 AUTH_REQUIRED | 무인증·JWT 실패·미정 주체 접근 정책 |
| 403 ACCESS_DENIED | 역할·기관·교시·시험·고사실 범위 밖, 미존재 자원도 동일 |
| 409 POLICY_UNRESOLVED | dataKind 생략/null; details.policy=SESSION_DATA_KIND |
| 409 DUPLICATE_ASSIGNMENT | 요청 내 방 중복 또는 기존 교시×방 세션; 전체 롤백 |
| 409 SESSION_STATE_CONFLICT | 생성 허용 범위를 벗어난 시험/교시 상태 |

준비 완료 기준, 최소 센서 수·품질, 기준선 유효성·미검토 신호 조건, 분석 서버 연결 판정, 데이터 출처 운영 분류·변경, 담당자 인증, 교시 제한, READY 재설정, 명령/ACK는 미정/후속으로 유지합니다. 세션 생성이 준비 완료나 탐지 가능성을 보증하지 않습니다. 내부 제어 정보 control_json은 일반 응답에 추가하지 않았습니다.

## 검증·병합·인수

기준 커밋1c88642, 브랜치 feature/S15P31B104-100-period-session-api. 선행 MR21이 미병합이므로 임시 target은 feature/S15P31B104-24-sensor-placement-api입니다. 현재 checkout의 기본 push 옵션이 기존 MR target도 develop으로 바꿀 수 있으므로 **매 push에** `-o merge_request.target=feature/S15P31B104-24-sensor-placement-api`를 명시합니다. GitLab UI의 target·실제 변경 파일·커밋 목록도 확인합니다. 선행 MR17→18→19→20→21 병합 후 최신 develop으로 이번 변경만 정렬하고 target 변경·사람 리뷰·최종 CI를 진행합니다. 자동 병합·배포하지 않습니다.

검증 명령은 service-api에서 `gradlew.bat integrationTest --tests '*SessionApiIntegrationTest'`와 전체 `gradlew.bat check bootJar javadoc`입니다. 최종 결과·후속 항목은 아래에 기록합니다.

2026-10-28 최종 전체 검증: **단위24 + 실제 PostgreSQL 통합125 =149개**, 실패·오류·건너뜀0. 신규 세션25개가 포함됩니다. Javadoc은 service-api/build/docs/javadoc/index.html에 생성되며 기존 기본 생성자 설명 경고6개가 유지됩니다. UTF-8/DocLint는 유지했습니다.

독립 Astra 리뷰에서 담당자 동시 생성의 FK 암묵 잠금과 새 시험 FOR UPDATE의 교착1건을 발견했습니다. 실제 PostgreSQL에서 방 우선 잠금→세션의 방 대기→담당자 FK INSERT 순서를 강제해 HTTP500과 deadlock을 재현한 뒤, 시험·교시 보호를 FOR NO KEY UPDATE로 변경하여 같은 테스트를 통과시켰습니다. 수정 후 전체149개를 재검증했습니다. 미해결 Critical/Important 또는 후속 Minor는 없습니다. 이는 이번 변경 리뷰 범위이며 사람 리뷰를 대체하지 않습니다.

별도 일회용 PostgreSQL의 dev JAR에서 기관 로그인 → 새 시험/교시 생성 → 데이터 종류 생략409/POLICY_UNRESOLVED → 명시적 SYNTHETIC fixture의 방2개 세션 생성201 → 단독 조회와 시험 상세의 세션2개 확인 → 중복409/DUPLICATE_ASSIGNMENT → 무인증401을 확인했습니다. PREPARING/version0/readiness null/configSnapshot null을 유지했습니다. 검증 앱·DB는 종료했으며 공유 개발 DB는 수정하지 않았습니다.

`docs/db/generate.py --check`로 참조 SQL과 ERDCloud import의 최신 상태도 확인했습니다. V1/seed와 실제 ERD 구조를 바꾸지 않았으므로 14테이블/119컬럼을 유지합니다. [Jira100](https://ssafy.atlassian.net/browse/S15P31B104-100)의 에픽44·강병구·High·4주차·기한10/30·초기 추정3SP·선행24 연결·진행 중 상태가 실제 저장되어 있음을 확인했습니다.

기능8980dc2 / FK 교착 보완be4e2ef / [Draft MR22](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/22). 사람 리뷰와 선행 MR 병합은 남아 있습니다.
