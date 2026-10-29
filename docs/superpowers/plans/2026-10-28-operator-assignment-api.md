# 담당자·고사실 배정 API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** OP-01 목록, OP-02 등록, OP-03 고사실 배정 변경에 현재 DB 권한을 적용합니다.
**Architecture:** 기존 JdbcClient/트랜잭션/AccessPolicy/공통 오류·커서 계약을 재사용합니다. 담당자 행 잠금으로 배정 집합 변경을 직렬화하고 고사실을 ID순으로 잠급니다. 인증 자격은 생성·변경하지 않습니다.
**Tech Stack:** Java21, Boot3.5.16, PostgreSQL16/Flyway V1, JWT Resource Server.
**Spec:** 현재 Notion API-829c59cf09c8832d8feb01b520de3eec OP-01~03(브라우저 대조), 로컬 Signull_API_20261028/API_명세서_MVP.md §3~4 및 API_상세/OP-01~03.html, docs/db/erd.md·V1__create_mvp_schema.sql·docs/organization-auth.md.

## Global Constraints

- /api/v1, 문자열 BIGINT, camelCase, data/meta·error/meta, UTC 유지. V1/seed 변경 없음.
- 등록·배정은 ORG의 같은 기관 시험/고사실만. 목록은 ORG/HQ, HQ는 담당 시험만.
- 역할은 HQ/HALLWAY/PROCTOR만 등록. credential_hash=NULL/default access_policy_json={} 유지. 자격·원시 정책 JSON·토큰을 응답에 노출하지 않음.
- periodIds 생략/null/빈 배열은 추가 교시 제한을 설정하지 않음. 비어 있지 않은 배열과 해석 불가능한 기존 제한은409 POLICY_UNRESOLVED. 저장된 제한을 비우지 않음.
- roomIds는 필수 문자열 ID 배열. 빈 배열은 미배정/전체 배정 해제. 한 요청 안 중복은409 DUPLICATE_ASSIGNMENT. 같은 방의 다른 담당자 중복은 기존 UNIQUE(operator_id,room_id) 외 규칙을 새로 만들지 않음.
- OP-03은 전체 최종 집합 PUT. 동일 방은 배정 ID를 유지하고 제거/추가만 반영. expectedVersion/충돌 승인 정책을 새로 추가하지 않음.
- 커밋 이후 다음 REST 요청의 권한·/me 반영을 검증. 미구현 WebSocket 구독 해제·진행 명령 경합을 완료했다고 주장하지 않음.

## Review Focus

- 부모 시험·등록 기관·배정 고사실이 다를 때 조회·갱신·커서로 정보 유출.
- 비밀 자격·JSON 정책의 입력 주입/응답 노출 또는 미정 정책이 제한 해제로 처리되는 오류.
- 실패·동시 PUT에서 부분 삭제/배정 집합 합쳐짐/미변경 배정 ID가 사라지는 오류.
- 기존 JWT의 roomIds 주장·캐시를 믿어 배정 취소 이후 REST 접근을 허용하는 오류.
- 교시 제한을 임의 스키마로 저장하거나 periodIds를 이미 확정된 권한 목록처럼 응답하는 오류.

### Task 1: 등록·조회·배정 전체 흐름

**Files:** operator/OperatorModels.java·OperatorService.java·OperatorController.java, config/SecurityConfig.java, test/.../operator/OperatorApiIntegrationTest.java, docs/operator-api.md, README.md.
**Interfaces:** AccessPolicy.requireOrganization/requireExam/requireRoom/requireCapability와 AuthStore.scope, ListQuery/CursorPage/ApiProblem 재사용. 목록·배정 결과 periodIds=null, policyStatus=UNRESTRICTED 또는 UNRESOLVED는 빈 정책/미해석 정책의 상태 표시이며 교시 인증 방식을 정하지 않음.

- [x] 실제 PostgreSQL HTTP 테스트 먼저 작성: 기관 등록201·비밀값 제외·NULL 자격, ORG/HQ 목록/필터/페이지·타기관403, 잘못된 역할/ID/배열400, 중복409·미정 정책409·실패 원자성.
- [x] 미구현 API가403으로 실패함을 확인합니다.
- [x] 등록과 배정을 같은 트랜잭션으로 작성하고, 잠금 후 현재 권한·기존 제한을 다시 검사합니다. 새 방은 같은 기관이면 허용하되 시험 세션을 자동 생성하지 않습니다.
- [x] 기존 토큰의 커밋 후 REST 권한 변경, 배정 해제, 재전송 시 동일 배정 ID, 동시 최종 집합 테스트를 실행합니다.
- [x] 전체 check/bootJar/javadoc와 별도 임시 DB/dev JAR 실제 흐름을 검증합니다. FE/WS/인증 방식을 새로 만들지 않습니다.
- [x] 새 리뷰어 한 명의 전체 변경 검토 후 중요 결함을 RED→GREEN으로 보완하고 문서·Jira·검증 결과를 기록합니다.
- [ ] 명시 stage/이슈98 커밋/Draft MR. 임시 target97, 선행 MR17→18→19 병합 후 develop 재정렬·사람 리뷰, 자동 병합/배포 없음.
