# Period session API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** EXAM-04 교시별 고사실 세션 생성과 SESSION-01 상세 조회를 현재 소유권·배정 권한으로 제공합니다.

**Architecture:** 기존 Spring MVC/JdbcClient/AccessPolicy를 사용합니다. 생성은 기관만, 시험→교시→고사실 ID 순서 행 잠금 후 전체 검증·일괄 삽입합니다. 시험·교시는 FK KEY SHARE 호환을 위해 FOR NO KEY UPDATE, 방은 FOR UPDATE입니다. 시험 상세와 단독 조회는 공통 SessionView를 사용합니다.

**Tech Stack:** Java21 / Spring Boot3.5 / PostgreSQL16 / Flyway V1 / Testcontainers.

**Spec:** 현재 Notion EXAM-04/SESSION-01 목록, 자료 폴더 Signull_API_20261028/API_상세/EXAM-04.html·SESSION-01.html, docs/db/erd.md, 실제 V1, docs/exam-room-api.md, docs/sensor-api.md.

## Global Constraints

- 요청 범위는 POST /api/v1/periods/{periodId}/sessions, GET /api/v1/sessions/{sessionId}. 교시별 조회는 기존 GET /api/v1/exams/{examId}의 periods[].sessions를 유지합니다.
- 현재 명세 roomIds만으로 V1 필수 data_kind를 정할 수 없습니다. 기본 종류/nullable migration/새 TEST 종류를 추가하지 않습니다. 명시적 dataKind LIVE/REPLAY/SYNTHETIC만 저장하고 누락/null은409 POLICY_UNRESOLVED, 잘못된 타입·코드는400입니다. 운영 상황별 선택 정책은 미정입니다.
- 생성은 PREPARING/version0/configSnapshot null/baseline null입니다. readiness/analysisState는 미산출 null이며 준비 완료·최소 센서 수·통과 기준·자동 전이는 추가하지 않습니다.
- 같은 교시/고사실 중복 및 요청 내 중복은409 DUPLICATE_ASSIGNMENT, 오류 시 전부 롤백합니다. 재요청을 임의 upsert/멱등 성공으로 바꾸지 않습니다.
- 기관만 소유 시험의 교시·동일 기관 방으로 생성합니다. 조회는 SESSION_READ O/H/F/P + 실제 시험/고사실 및 기존 감독관 준비 상태입니다. unknown access policy/validity는 기존 차단을 유지합니다.
- 생성은 시험 PREPARING/READY, 대상 교시 PREPARING에서만 허용합니다. READY 이후 추가 세션/재준비 정책은 미정이므로409입니다. 다른 교시의 독립 PREPARING 초안 생성은 센서 점유·시험 시작을 뜻하지 않습니다.
- 미확정 배치·센서0개도 초안 생성은 가능합니다. 배치/센서/기준선을 복사·확정하거나 담당자를 자동 배정하지 않습니다.
- ID는 실제 JSON 양의 BIGINT 문자열, 데이터 출처는 선택한 값 그대로입니다. 요청 organization/state/version/snapshot 필드는 믿지 않습니다.
- 현재 사용자 요청·AGENTS에 따라 공유 IntelliJ checkout에서 계속 구현하며 반복 승인 없이 검증합니다. Jira100, 선행24 기반, 임시 MR target24. 모든 push에 명시적 target을 유지하고 UI target·diff 범위를 확인합니다.

## Review Focus

- 다른 기관 교시·방과 동일 기관 다른 시험 세션을 혼합해 조회/생성하지 못해야 합니다.
- 동일/부분 중첩 방 목록의 동시 생성·역순 입력이 중복·부분 저장·교착을 만들지 않아야 합니다.
- 누락/부정확한 dataKind를 자동 LIVE·SYNTHETIC·TEST로 바꾸면 안 됩니다.
- 초안 생성이 방·센서·기준선·스냅샷·준비 상태를 덮어쓰면 안 됩니다.
- 기존 JWT 배정/역할 변경과 알 수 없는 교시 제한을 다음 요청에 반영해야 합니다.

### Task 1: 세션 생성·조회와 공통 읽기 DTO

**Files:** Create session/SessionModels.java, SessionView.java, SessionController.java, SessionService.java, test/session/SessionApiIntegrationTest.java; modify access/Permission.java, config/SecurityConfig.java, exam/ExamModels.java, exam/ExamService.java; create docs/session-api.md; update docs/exam-room-api.md and README.

**Interfaces:** Create(roomIds JSON array,dataKind JSON scalar?) →201 {sessions: SessionView[]}; detail(sessionId) →200 SessionView. SessionView는 sessionId/periodId/roomId/state/version/readiness/configSnapshot/baseline/analysisState/dataKind입니다.

- [x] 실제 PostgreSQL HTTP 테스트로 범위·원자성·동시성·미정 값·조회 일관성을 작성합니다.
- [x] `gradlew.bat integrationTest --tests '*SessionApiIntegrationTest'`의 미구현 실패를 확인합니다.
- [x] 잠금·권한·입력·중복·상태 검증과 공통 읽기 DTO를 구현하고 동일 테스트 통과를 확인합니다.
- [x] `gradlew.bat check bootJar javadoc` 전체149개 성공. 별도 DB/JAR에서 종류 누락409·명시적 생성201·조회200·중복409·무인증401을 확인하고 검증 앱·DB를 종료했습니다.
- [x] 독립 Astra 최종 리뷰1회 후 FK 교착을 RED→GREEN으로 수정하고 전체149개를 재검증했습니다.
- [x] 관련 파일만 커밋하고 Jira100·Draft MR22를 작성합니다. 임시 target24·squash·실제 저장 상태를 인수 시 확인하며 사람 리뷰·병합·배포는 후속으로 남깁니다.
