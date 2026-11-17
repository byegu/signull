# Signull MVP 데이터 모델

기준: 2026-10-28 API/ERD v0.2 + 2026-11-09 기관 본부 기록자·시험 초대 확장 · **V1~V6: 23개 테이블 / 212개 컬럼**.

현재 구현 기준은 [Copy of 자율 pjt](https://www.erdcloud.com/d/K6DRYoJQjYxnrS8hJ)와 [API 명세서](https://app.notion.com/p/API-829c59cf09c8832d8feb01b520de3eec)의 v0.2 검토 내용입니다. 이전 24개 테이블·191개 컬럼 모델은 Git 이력에 남으며 새 DB에 적용하지 않습니다.

| 파일 | 용도 |
|---|---|
| [`V1__create_mvp_schema.sql`](../../backend/src/main/resources/db/migration/V1__create_mvp_schema.sql) | **실행 원본**. 앱이 Flyway로 적용합니다. 한글 논리명은 COMMENT ON에 있습니다. |
| [`R__development_seed.sql`](../../backend/src/main/resources/db/devmigration/R__development_seed.sql) | dev 전용 초기 데이터. 운영 location에 포함하지 않습니다. |
| [`schema.sql`](schema.sql) | V1~V6 누적 참조용 복사본. DB에 별도로 실행하지 않습니다. |
| [`erdcloud-import.sql`](erdcloud-import.sql) | ERDCloud MySQL 파서용. 실제 PostgreSQL 실행용이 아닙니다. |
| [`generate.py`](generate.py) | Flyway에서 위 참조 파일을 생성합니다. `--check`로 최신 여부를 확인합니다. |

```bash
python docs/db/generate.py
python docs/db/generate.py --check
```

ERDCloud용은 PK/FK/UNIQUE를 ALTER TABLE로 분리하고 논리명을 인라인 COMMENT로 옮깁니다. PostgreSQL의 JSONB/TIMESTAMPTZ/UUID는 시각화용 타입으로 변환합니다. CHECK·부분 UNIQUE·일반 인덱스·기본값은 변환하지 않으므로 **실제 제약은 Flyway를 기준으로 확인**합니다. 생성기는 누적 CREATE/COMMENT·제약 추가·단순 ADD COLUMN·DROP NOT NULL을 지원하며 그 밖의 변환은 명시적으로 실패합니다.

V4는 사건 조치 기록자에 기관 FK `recorder_organization_id`를 추가합니다. 담당자 FK와 기관 FK 중 정확히 하나만 존재하도록 CHECK를 적용하며 기존 담당자 이력은 그대로 보존합니다. 실제 ERDCloud 화면은 별도 갱신 전까지 이 생성 파일과 다를 수 있습니다.

V5는 [시험 초대·등록 계약](../exam-proctor-onboarding.md)에 따라 `exam_invitation`과 `exam_proctor_registration`을 추가합니다. 공용 초대와 개인 코드는 서로 다른 무작위 자격이며 원문 대신 SHA-256 다이제스트만 저장합니다. 등록 상태, JWT 자격 UUID 버전, 낙관적 잠금 버전, 발급·변경 기관과 시각을 보관합니다. 기존 exam_operator와 operator_room을 그대로 재사용하며 기존 개발 계정은 신규 등록으로 자동 전환하지 않습니다.

V6([S15P31B104-23](https://ssafy.atlassian.net/browse/S15P31B104-23))는 센서 수신 테이블 3개를 추가합니다. 분석 서버가 MQTT로 받은 게이트웨이 묶음을 [내부 수신 API](../sensor-ingest-api.md)로 넘기면 묶음(`sensor_ingest_batch`), 검증을 통과한 원소(`sensor_ingest_message`), 거부 이유(`sensor_ingest_rejection`)로 나눠 저장합니다. 측정 시각(센서 부팅 후 ms)·게이트웨이 수신 시각·서버 수신 시각을 따로 보존하고, 거부한 원소는 원본 내용 없이 이유 코드만 남깁니다.

V7([S15P31B104-203](https://ssafy.atlassian.net/browse/S15P31B104-203))은 `event_action.action_type` CHECK에 감독관 확인 `PROCTOR_ACK`를 더합니다. 테이블·컬럼은 그대로입니다. 생성기가 `DROP CONSTRAINT`를 아직 변환하지 못해 `schema.sql`·`erdcloud-import.sql`의 이 CHECK·COMMENT는 V6 기준으로 남아 있습니다. 실제 제약은 V7 파일을 확인합니다.

V8([S15P31B104-223](https://ssafy.atlassian.net/browse/S15P31B104-223))은 기준선 기능 삭제에 따라 `exam_room_session.baseline_json`과 `session_preparation_evidence.prior_baseline_json`을 삭제합니다. 생성기가 `DROP COLUMN`을 아직 변환하지 못해 `schema.sql`·`erdcloud-import.sql`에는 두 컬럼과 관련 CHECK·COMMENT가 남아 있습니다. 실제 스키마는 V8 파일을 확인합니다.

V2는 기존 V1과 데이터를 수정하지 않고 제어용 테이블3개만 추가합니다. [MVP 정책](../control-mvp-policy.md)과 [내부 연동 계약](../service-interface.md)을 함께 확인합니다.

V3([S15P31B104-157](https://ssafy.atlassian.net/browse/S15P31B104-157))는 영상 등록 점군 테이블 `exam_room_cloud`만 추가합니다. 고사실마다 1행이며 화면 3D 배경용입니다. 세션 snapshot·분석 입력에 쓰지 않습니다. ERDCloud 다이어그램에는 생성된 `erdcloud-import.sql`을 다시 가져와야 반영됩니다.

## 영역별 테이블

| 영역 | 테이블 | 역할 |
|---|---|---|
| 기관·시험 | organization | 기관 계정과 BCrypt 비밀번호 해시 |
| 기관·시험 | exam / exam_period | 시험과 실제 교시 |
| 고사실·배치 | exam_room | 현재 편집 배치 JSON·배치 버전·확정 여부 |
| 고사실·배치 | exam_room_cloud | 영상 등록으로 재구성한 3D 점군(int16 mm 좌표·RGB BYTEA). 고사실 삭제 시 함께 삭제 |
| 고사실·배치 | room_scan | 사진 분석 작업과 적용 전 결과. 배치를 자동 덮어쓰지 않습니다. |
| 운영 | exam_room_session | 교시×고사실. 확정 배치·설정 snapshot, 명령 기록, 데이터 출처 |
| 제어 | session_preparation_evidence | 인증된 준비 증거의 불변 이력 |
| 제어 | period_control_request | 교시 범위 UUID·generation·최초 접수 영수증·종료 cutoff |
| 제어 | session_control_command | 고정 세션 명령·전송 임대·재시도·적용 결과 |
| 운영 | exam_operator / operator_room | HQ/HALLWAY/PROCTOR 담당자와 고사실 배정. 기관 회원과 별도입니다. |
| 인증·등록 | exam_invitation | 시험별 현재 초대 다이제스트·유효기간·폐기 시각·발급 기관 |
| 인증·등록 | exam_proctor_registration | 감독관 승인 상태, 개인 자격 다이제스트·만료·JWT 버전·관리 버전·최종 변경자 |
| 센서 | sensor_node | 현재 기관·고사실·설치 위치·실측 검증 기능·서버 수신 시각 |
| 센서 | sensor_ingest_batch | 분석 서버가 넘긴 게이트웨이 MQTT 묶음. 재전송 키·출처·끊김 수·원소 집계 |
| 센서 | sensor_ingest_message | 검증을 통과한 게이트웨이 JSONL 원소. 측정·게이트웨이 수신 시각과 원본 줄 번호 |
| 센서 | sensor_ingest_rejection | 거부한 묶음·원소의 이유 코드. 원본 내용은 남기지 않음 |
| 신호 | allowed_device | 세션별 허용 신호와 해제 이력 |
| 사건 | detection_event | 분석 사건 revision과 운영 변경까지 포함하는 resource version |
| 사건 | event_action | 기록자·실제 수행자·정정 관계를 남기는 조치 이력 |
| 장애 | sensor_fault | 센서 장애. 의심 사건 집계와 분리합니다. |
| 결과 | exam_report | 종료 snapshot의 개정별 보고서. PDF 생성 여부와 JSON 보고서 상태는 별개입니다. |

## 관계와 삭제

- organization → exam / exam_room / sensor_node
- exam → exam_period / exam_operator
- exam_period + exam_room → exam_room_session
- exam_operator + exam_room → operator_room (assigned_by는 organization)
- exam → exam_invitation (issued_by는 organization), exam_operator → exam_proctor_registration (changed_by는 organization)
- exam_room → room_scan / sensor_node(미배정이면 NULL)
- session → allowed_device / detection_event / sensor_fault / exam_report
- event → event_action (corrects_action_id로 같은 테이블의 원본 조치 참조)
- sensor_node → sensor_fault
- sensor_ingest_batch → sensor_ingest_message / sensor_ingest_rejection, sensor_node → sensor_ingest_message(등록 센서일 때)

FK는 기본 NO ACTION이며 연쇄 삭제를 구성하지 않습니다. 기관·시험·세션 삭제 정책과 기록 보존 정책은 후속 서비스에서 결정합니다. FK가 존재한다고 다른 기관의 고사실·담당자를 연결해도 되는 것은 아닙니다.

## SQL에 반영한 제약

| 구분 | 실제 제약 |
|---|---|
| 유일성 | organization.login_id, sensor_node.node_uid |
| 복합 유일성 | 교시(exam_id,period_no), 세션(period_id,exam_room_id), 배정(operator_id,exam_room_id), 사건(session_id,source_event_id), 조치(detection_event_id,request_id), 리포트(session_id,revision_no) |
| 부분 유일성 | allowed_device(session_id,signal_type,signal_key) WHERE revoked_at IS NULL. 해제 후 재허용은 새 행으로 보존 |
| 추가 FK | assigned_by→organization, registered_by→exam_operator, corrects_action_id→event_action |
| 준비 상태 | PREPARING에서 snapshot NULL 허용. READY 이후 상태에서는 config_snapshot 필수 |
| 시각·버전 | 교시 종료>시작, 관측 최종>=최초, 버전>=0, 분석/보고서 revision>=1, 해제·복구·종료 시각 순서 |
| 상태 코드 | 교시·세션·사진 작업·센서·사건·조치·보고서 상태 및 역할. field_result 후보 코드는 아직 CHECK로 고정하지 않음 |
| JSON | JSONB 필드는 객체를 저장. 선택 객체는 SQL NULL 허용. JSON literal null/배열/스칼라는 거부 |
| 조회 인덱스 | 기관별 시험·고사실, 고사실별 세션·스캔·센서, 세션별 사건(시각/ID), 사건별 조치, 세션/센서별 장애 |

## SQL만으로 보장하지 않는 규칙

아래는 미구현인 서비스/API 트랜잭션에서 반드시 검증해야 합니다.

- 고사실·담당자·시험·센서가 같은 기관에 속하는지, 담당자가 해당 시험/교시/고사실에 배정되어 있는지.
- corrects_action_id가 **동일 사건**의 조치인지. 실제 수행자와 기록자가 권한 범위에 있는지.
- READY 스냅샷은 불변입니다. 시작 전 재준비할 때는 기존 사본을 이력에 남기고 활성 스냅샷을 비웁니다. 진행 중 배치 변경 및 활성 세션 간 센서 사용 충돌은 서비스에서 막습니다.
- config_snapshot/analysis_json의 JSON Schema와 schemaVersion. DB의 객체 타입 CHECK만으로는 필드 구조를 검증하지 않습니다.
- 상태의 허용 전이. 상태 CHECK는 값의 오타만 막으며 READY→RUNNING 등 전이 순서를 보장하지 않습니다.
- 동일 콜백 revision 재전송, 낮은 revision 무시, 현장 결과 보존. revision과 version의 원자적 증가.
- 명령별 requestId/payloadHash 보존·재시도·ACK 순서. control_json을 마지막 명령 하나로 덮어쓰지 않습니다.
- 사건이 스마트안경·부정행위라고 확정하지 않으며 위치 미산출·품질 부족도 정상 결과로 처리합니다.

## 데이터 형식

- PK는 BIGSERIAL/BIGINT, request_id는 UUID입니다. 브라우저 DTO에서 큰 ID를 안전하게 전달하는 직렬화 계약은 API 구현 전 FE와 맞춥니다.
- 모든 시각은 TIMESTAMPTZ입니다. Java에서는 Instant를 기본으로 사용하고 화면 표시 시 Asia/Seoul로 변환합니다.
- signal_key는 세션 범위 가명 키입니다. 원시 MAC·접속 비밀키를 업무 DB·일반 응답에 저장하지 않습니다.
- C3 BLE와 C5 Wi-Fi RSSI를 같은 거리 공식으로 해석하지 않습니다. 분석 결과에 사용 노드·설정/교정 버전·미추정 사유를 보존합니다.
- 원시 관측은 분석 서버의 보관 정책 대상이며 이 14개 테이블에 수신 패킷마다 행을 만들지 않습니다.

## 마이그레이션 주의

V1은 **빈 PostgreSQL DB**를 대상으로 합니다. 기존 24개 테이블 DB 위에서 자동 baseline·DROP·CASCADE 변환을 실행하지 않습니다. 이미 적용한 V1은 수정하지 않고 다음 V 파일로 변경합니다. 개발 seed 재실행은 기존 편집 값을 유지합니다. 상세 실행/검증은 [`backend-bootstrap.md`](../backend-bootstrap.md)를 참고합니다.
