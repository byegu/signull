# 시험·고사실 API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** EXAM-01~03, ROOM-01~04를 기관·담당자 권한과 연결합니다.
**Architecture:** 기존 JdbcClient 저장·조회 방식과 Spring 트랜잭션, AccessPolicy를 재사용합니다. 목록 SQL도 기관/시험/배정으로 제한하며 배치 쓰기는 고사실 행 잠금과 expectedVersion을 함께 사용합니다.
**Tech Stack:** Java21, Boot3.5.16, PostgreSQL16, Flyway V1, Resource Server JWT.
**Spec:** Notion API-829c59cf09c8832d8feb01b520de3eec의 현재 EXAM/ROOM 목록, 로컬 Signull_API_20261028/API_명세서_MVP.md §2~5, API_상세/EXAM-01~03·ROOM-01~04.html, docs/db/erd.md, V1__create_mvp_schema.sql, docs/organization-auth.md.

## Global Constraints

- /api/v1, camelCase, data/meta·error/meta, BIGINT 문자열, UTC Instant 유지.
- ORG 자신의 기관, HQ 담당 시험, HALLWAY 배정 상세만, PROCTOR 배정·준비 단계만.
- 담당자 인증·가입·코드·발급, 센서 최소 수·준비 판정·스캔 입력은 미정 유지.
- EXAM-04 세션 생성은 dataKind 연결 계약이 없으므로 후속. 준비 판정/분석 상태를 임의 성공·IDLE로 계산하지 않음.
- READY 이후 배치 재설정 정책이 없으므로 READY/STARTING/RUNNING/STOPPING 세션이 연결된 방의 저장 거부. ENDED snapshot은 수정하지 않음.
- V1/seed 수정·삭제 API·시험 수정·자동 세션/담당자 생성·FE 교체 없음.
- 목록 기본20/최대100과 ID 오름차순 keyset은 명세 제안의 이번 구현 선택이며 운영 확정 정책과 구분.

## Review Focus

- 필터/커서 및 상세 중첩 세션을 통한 타기관·미배정 정보 누출.
- nullable 시각·readiness·analysisState를 정상 상태로 추정하는 오류.
- 동시 expectedVersion 저장이 둘 다 성공하거나 과거 snapshot을 변경하는 오류.
- 미정 권한 JSON·진행 상태·다른 기관 부모 연결을 무시하는 권한 우회.
- JSON 좌표/중복/참조·교시 시간 검증 누락 및 검증 실패 후 일부 행 잔존.

### Task 1: 시험 생성·조회와 공통 계약

**Files:** common/ApiProblem.java·CursorPage.java·ListQuery.java, exam/ExamModels.java·ExamService.java·ExamController.java, ApiExceptionHandler.java·SecurityConfig.java, test/.../management/ManagementApiIntegrationTest.java.
**Interfaces:** AccessPolicy.requireExam/requireOrganization + 새 requireCapability 및 AuthStore.Scope(현재 DB 범위); ListQuery는 limit·cursor·ID 검증, ApiProblem은 안전한 코드/상태/details 전달.

- [x] HTTP/PostgreSQL 테스트 먼저 작성: ORG 생성201/교시 저장, 잘못된 기간·중복 번호400/원자성, 기관·시험별 목록·상세 제한, 허용되지 않은 생성403, malformed 입력400.
- [x] integrationTest --tests '*ManagementApiIntegrationTest' 실행, 미구현 403으로 실패 확인.
- [x] 검증된 DTO→서비스 트랜잭션→JdbcClient 구현. name/date/periods 필수, positive periodNo/시간 순서/번호 유일성. 시험·교시 PREPARING만 생성.
- [x] 목록의 SQL 범위·keyset 필터 및 상세 교시/세션 범위를 구현. readiness/analysisState 미산출 null, snapshot은 저장된 값만 반환.
- [x] 전체 check 실행 후 관련 파일 명시 stage, 이슈97 커밋.

### Task 2: 수동 고사실 CRUD·배치 저장

**Files:** room/RoomModels.java·LayoutValidator.java·RoomService.java·RoomController.java, test/.../room/LayoutValidatorTest.java, ManagementApiIntegrationTest.java.
**Interfaces:** ListQuery/CursorPage/ApiProblem, AccessPolicy requireRoom(PREPARATION_WRITE/ROOM_READ)·ROOM_LIST. 배치 schemaVersion1/m/FRONT_LEFT, objects/seats/zones 검증 후 원형 JSON 보존.

- [x] HTTP·단위 테스트: 역할별 목록/상세/생성, 현재 센서·스캔 상태, 배치 저장200→버전증가, stale409/currentVersion, invalid400, 동시 두 저장 중 하나만200, READY/진행409, ENDED snapshot 불변.
- [x] 테스트 실패 확인 후 타입·finite/경계·번호/ID/좌표 중복·deskId 참조 검증 및 room 행 잠금 저장 구현.
- [x] 전체 check/bootJar/javadoc 실행, 실제 dev JAR에서 로그인→시험생성→고사실등록/수정 흐름 확인. 테스트용 운영 데이터는 만들지 않음.
- [x] 한국어 인수 문서·API 예시·미정 항목 기록, 한 명의 새 전체 변경 리뷰 후 중요한 문제 RED→GREEN 보완.
- [x] 명시 stage/커밋/의존 Draft MR 작성. MR18 미병합이므로 임시 target은95 브랜치, 선행17→18 병합 후 develop 재정렬. 자동 병합·배포 없음.
