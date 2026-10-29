# Sensor placement API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** SENSOR-01 등록 센서 조회와 SENSOR-02 현재 설치 초안 저장을 기존 권한 경계 안에서 제공합니다.

**Architecture:** Spring MVC/JdbcClient와 기존 AccessPolicy를 사용합니다. 센서 행 잠금 후 이전·새 고사실을 ID 순서로 잠그고 재검증합니다. 세션 snapshot/baseline과 장비 상태·capabilities는 수정하지 않습니다.

**Tech Stack:** Java21 / Spring Boot3.5 / PostgreSQL16 / 기존 Flyway V1 / Testcontainers.

**Spec:** 현재 Notion API 목록 SENSOR-01/02, 자료 폴더 Signull_API_20261028/API_상세/SENSOR-01.html·SENSOR-02.html, docs/db/erd.md, 실제 V1, docs/exam-room-api.md.

## Global Constraints

- 기존 담당자 인증, 최소 센서 수, 센서 제외·자동 재포함, 실측 통과 기준은 미정입니다. 이번 API는 readiness를 결정하지 않습니다.
- 센서 nodeId는 DB BIGINT 문자열이며 nodeUid와 구별합니다. 소유권은 현재 인증 주체/DB에서 읽습니다.
- 기존 공통 목록 설정(기본20, 최대100, keyset cursor), 응답 envelope/UTC를 재사용합니다.
- 설치 JSON의 enabled는 현재 설치 초안 값입니다. 세션 센서 제외/교체 명령으로 해석하지 않습니다.
- 기관은 기관 소유 센서 전체와 미설치 센서를 조회합니다. HQ/PROCTOR는 현재 접근 가능한 고사실에 설치된 센서만 조회합니다. 미설치 재고의 담당 시험 귀속이 없으므로 기관만 조회·설치합니다. 담당자의 재고 접근 정책은 미정입니다.
- roomId와 unassigned=true 동시 지정은400, false는 설치된 센서만 필터링합니다. 생략하면 역할 범위 전체입니다.
- 저장 roomId는 필수입니다. null로 철거하는 계약은 미정이므로400이며 자동 철거/이동 허용을 추가하지 않습니다.
- READY/STARTING/RUNNING/STOPPING 세션·교시, RUNNING 시험이 연결된 이전/새 고사실의 변경은409입니다. PREPARING 세션에 snapshot/baseline이 존재해도 재준비 정책이 미정이므로409로 보존합니다. ENDED 이력은 보존하고 현재 초안만 편집합니다.
- 좌표는 schemaVersion1/m/FRONT_LEFT 고사실의 경계 포함 내부이며 z는0..height, label1..30자, reason 선택입니다. 문자열 숫자·비유한 좌표는400입니다.
- 장비 지원과 펌웨어·실측 검증을 분리합니다. C3 2.4GHz/BLE, C5-N8R8 2.4/5GHz/BLE 지원만 공식 문서로 확인합니다. 식별/추론/LED/통신 동작을 새로 보장하지 않습니다.
- 사용자 지시에 따라 반복 승인 없이 현재 공유 checkout에서 직접 구현하며 새 Jira 중복 대신 기존24를 사용합니다. 선행98 미병합으로 임시 MR target98을 사용하고 병합 후 develop으로 정렬합니다.

## Review Focus

- 다른 기관·미배정 방으로 이동하거나 권한 없는 이전 방에서 센서를 가져가지 못해야 합니다.
- 동시 센서 이동·배치 저장이 부분 결과나 기존 센서의 새 좌표 이탈을 만들지 않아야 합니다.
- 오목 경계, 벽면/높이 한계, 잘못된 JSON 타입을 검증해야 합니다.
- 센서 저장으로 상태·수신시각·지원 기능·과거 snapshot/baseline을 위조하거나 초기화하면 안 됩니다.
- 기존 JWT의 배정 변경과 미정 교시 정책을 다음 요청에 반영해야 합니다.

### Task 1: 센서 목록·설치 위치 저장

**Files:** Create sensor/SensorModels.java, SensorController.java, SensorService.java; modify access/Permission.java, config/SecurityConfig.java, room/LayoutValidator.java, room/RoomService.java; create test sensor/SensorApiIntegrationTest.java and docs/sensor-api.md.

**Interfaces:** GET /api/v1/sensors(roomId?,unassigned?,cursor?,limit?) → CursorPage; PUT /api/v1/sensors/{nodeId}/placement(roomId,label,placement{x,y,z,enabled,reason?}) → 저장된 센서. 추가 응답 roomId/placement/capabilities는 현재 상태 재표시용입니다.

- [x] 실제 PostgreSQL HTTP 통합 테스트에 범위·좌표·상태 불변·동시성 실패 사례를 작성합니다.
- [x] `gradlew.bat integrationTest --tests '*SensorApiIntegrationTest'`가 미구현 경로 때문에 실패하는지 확인합니다.
- [x] 센서 DTO/Service/Controller, SENSOR_READ 권한, 고사실 내부 위치 검증과 배치 변경 시 기존 센서 좌표 검증을 구현합니다.
- [x] 같은 테스트 통과 후 `gradlew.bat check bootJar javadoc`로 전체 회귀를 검증합니다.
- [x] 독립 Astra 최종 리뷰: Critical/Important0, Minor1(숫자·boolean label 문자열 변환)은 문서에 후속으로 남깁니다.
- [x] 장비 근거·계약·미정 경계·검증을 문서화하고 명시적 파일만 커밋합니다. Jira24와 Draft MR21을 작성했습니다. 병합·배포·사람 리뷰는 후속입니다.
