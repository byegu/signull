# Session preparation validation and merge plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement task-by-task. Steps use checkbox syntax.

**Goal:** SESSION-02의 준비 완료 요청 검증을 구현하고, 미정 기준을 확정하지 않으며, 검증된 선행 MR을 사용자 요청대로 develop에 순서대로 병합합니다.

**Architecture:** 준비 요청은 기존 권한과 시험/교시 NO KEY UPDATE→방 UPDATE→세션 UPDATE 잠금 뒤 버전·상태·확정 배치·기준선 존재를 검사합니다. 미정 정책 blockers로409를 반환하고 상태/snapshot/baseline/version을 변경하지 않습니다. FE/Python/센서 연동은 구현하지 않습니다.

**Tech Stack:** 기존 Java21/Spring Boot/PostgreSQL16/Flyway V1/Testcontainers. 프론트 코드는 읽기·회귀 확인만 합니다.

**Spec:** Notion SESSION-02, 로컬 API_명세서_MVP.md의 PREPARATION_INCOMPLETE, docs/db/erd.md와 V1, docs/session-api.md, docs/sensor-api.md. develop287298c와 현재3284be3를 직접 대조합니다.

## Global Constraints

- 사용자 최신 지시: develop에 병합된 팀원 코드를 확인하되 연동은 진행하지 않고 필요한 요구사항을 구현합니다.
- POST /api/v1/sessions/{sessionId}/ready, body expectedVersion. ORG/HQ/PROCTOR 준비 범위만. 현재 DB 기관/시험/배정/미정 정책 차단을 재사용합니다.
- expectedVersion은 JSON 비음수 int 정수만. 불일치는409 SESSION_STATE_CONFLICT/currentVersion/reason VERSION_MISMATCH입니다.
- 시험 PREPARING/READY, 교시와 세션 PREPARING, 기존 config_snapshot NULL만 요청 검증합니다. 다른 상태의 재준비/멱등 READY 성공은 미정이므로409이며 기존 데이터를 보존합니다.
- 준비 기준의 미정: 최소 센서 수, 센서 기능·품질, 기준선 통과·검토, 분석 준비 계약. 임의 기본값/클라이언트 forceReady/정책 JSON으로 통과시키지 않습니다.
- 현재 API는409 PREPARATION_INCOMPLETE와 details.blockers/currentVersion/policyResolved=false를 반환합니다. 실제200 READY 전환과 불변 snapshot 생성은 신뢰할 수 있는 기준·증거 계약 확정 뒤 구현합니다. 성공처럼 표시하거나 무조건 READY로 저장하지 않습니다.
- 확정·유효 배치와 baseline 존재 여부는 확인된 사실만 blockers로 제공합니다. valid=true 같은 임의 baseline JSON을 성공 증거로 인정하지 않습니다.
- 기존 V1/seed·현재 방/센서·baseline·snapshot·version에 쓰지 않습니다. 분석 호출·WS·MQTT·담당자 인증 발급도 없습니다.
- 사용자 '문제 없으면 다 merge' 요청은 검증 후 병합에 대한 조건부 승인입니다. 제3자의 사람 리뷰를 받았다고 표시하지 않습니다. CI 실패/열린 스레드를 우회하지 않고 실제 MR 상태를 확인합니다. squash/develop/source삭제 규칙을 따릅니다.

## Review Focus

- 권한 밖 자원/배정 변경/미정 정책에서 버전·blockers를 노출하지 않아야 합니다.
- stale 또는 비정수 expectedVersion으로 동작하거나 기존 READY/종료 데이터를 덮어쓰면 안 됩니다.
- FE mock '1개 제외/12초/새 신호0'와 임의 baseline.valid/forceReady를 기준으로 승격하면 안 됩니다.
- 준비 요청의 시험/교시/방 잠금이 담당자 생성 FK·센서/방 편집과 교착하면 안 됩니다.
- 선행 MR squash 후 하위 MR의 원본 선행 커밋이 다시 병합되지 않도록 원본 base를 지정해 rebase해야 합니다.

### Task 1: SESSION-02 검증 경계

**Files:** Create session/PreparationService.java; modify SessionModels/SessionController/SecurityConfig/LayoutValidator; create test/session/PreparationApiIntegrationTest.java; docs/session-preparation-api.md and docs/backend-requirements-audit.md.

**Interfaces:** requestReady(principal,sessionId,Ready{expectedVersion}) → 검증 후409 PREPARATION_INCOMPLETE; 미정 기준을 해결하는 입력/200 우회 경로 없음.

- [x] PostgreSQL HTTP 테스트로 권한·입력·버전·상태·정책 보존·동시 요청·FK 잠금 회귀를 작성하고 미구현 실패를 확인합니다.
- [x] 준비 검증·blockers 구현 후 동일 테스트와 전체 check/bootJar/javadoc171개를 통과했습니다.
- [x] 별도 JAR로409/400/401과 보존을 확인했고 독립 Astra 최종 리뷰 지적0건입니다.
- [ ] Jira101 계획·검증·미정 경계를 저장하고 Draft MR·증빙을 만듭니다.

### Task 2: 선행 MR17~22 및 이번 MR develop 병합

**Interfaces:** 각 MR의 원본 base/HEAD를 먼저 고정하고, 직전 squash 병합 결과의 최신 origin/develop 위로 해당 MR 변경만 rebase합니다.

- [ ] 선행 MR CI·리뷰/스레드와 전체 backend/현재 FE 회귀를 확인하고, 준비 기준이 미정임을 문서·MR에 명시합니다.
- [ ] 17→18→19→20→21→22→이번 MR 순으로 develop target/squash/실제 범위를 확인해 병합합니다. 재정렬 후 검증하며 CI 실패/열린 스레드를 우회하지 않습니다.
- [ ] 각 단계 merge SHA와 develop 포함 여부를 확인하고 최종 통합 검증·Git/Jira/MR 상태를 기록합니다. 연동·배포는 하지 않습니다.
