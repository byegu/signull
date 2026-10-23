-- ERD Cloud 전용 import 파일. 손으로 고치지 말 것.
-- docs/db/schema.sql 에서 generate.py 가 만든다:  python docs/db/generate.py
--
-- ERD Cloud 는 MySQL 파서라서 PostgreSQL 의 COMMENT ON 과
-- CREATE TABLE 안의 CONSTRAINT 를 버린다. 그래서
--   - 논리명을 컬럼 뒤 인라인 COMMENT 로 옮기고
--   - PK / UNIQUE / FK 를 ALTER TABLE 로 분리했다.
-- 실제 DB 에 적용할 것은 schema.sql 이다.

CREATE TABLE `organization` (
    `organization_id` BIGSERIAL NOT NULL COMMENT '소속기관 ID',
    `name` VARCHAR(100) NOT NULL COMMENT '기관명',
    `created_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '생성 일시'
) COMMENT = '소속기관';

CREATE TABLE `app_user` (
    `user_id` BIGSERIAL NOT NULL COMMENT '사용자 ID',
    `organization_id` BIGINT NOT NULL COMMENT '소속기관 ID',
    `login_id` VARCHAR(50) NOT NULL COMMENT '로그인 아이디',
    `password_hash` VARCHAR(255) NOT NULL COMMENT '비밀번호 해시',
    `name` VARCHAR(50) NOT NULL COMMENT '이름',
    `email` VARCHAR(255) NOT NULL COMMENT '이메일',
    `role` VARCHAR(20) NOT NULL COMMENT '역할',
    `approval_status` VARCHAR(20) NOT NULL COMMENT '승인 상태',
    `created_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '생성 일시',
    `updated_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '수정 일시'
) COMMENT = '사용자';

CREATE TABLE `exam_room` (
    `exam_room_id` BIGSERIAL NOT NULL COMMENT '고사실 ID',
    `organization_id` BIGINT NOT NULL COMMENT '소속기관 ID',
    `name` VARCHAR(100) NOT NULL COMMENT '고사실명',
    `width_m` NUMERIC(6,2) NOT NULL COMMENT '가로(m)',
    `depth_m` NUMERIC(6,2) NOT NULL COMMENT '세로(m)',
    `heading_deg` NUMERIC(5,2) NULL COMMENT '방향(도)',
    `created_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '생성 일시'
) COMMENT = '고사실';

CREATE TABLE `room_photo` (
    `room_photo_id` BIGSERIAL NOT NULL COMMENT '사진 ID',
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실 ID',
    `shot_type` VARCHAR(30) NOT NULL COMMENT '촬영 구분',
    `file_key` VARCHAR(500) NOT NULL COMMENT '파일 키',
    `content_type` VARCHAR(50) NOT NULL COMMENT '파일 형식',
    `byte_size` BIGINT NOT NULL COMMENT '파일 크기(byte)',
    `analysis_status` VARCHAR(20) NOT NULL COMMENT '분석 상태',
    `failure_reason` TEXT NULL COMMENT '실패 사유',
    `uploaded_by` BIGINT NOT NULL COMMENT '업로드 사용자',
    `uploaded_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '업로드 일시'
) COMMENT = '고사실 사진';

CREATE TABLE `room_layout` (
    `room_layout_id` BIGSERIAL NOT NULL COMMENT '배치 버전 ID',
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실 ID',
    `version_no` INTEGER NOT NULL COMMENT '버전 번호',
    `status` VARCHAR(20) NOT NULL COMMENT '상태',
    `source` VARCHAR(20) NOT NULL COMMENT '생성 방식',
    `created_by` BIGINT NOT NULL COMMENT '생성자',
    `created_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '생성 일시'
) COMMENT = '좌석 배치 버전';

CREATE TABLE `seat` (
    `seat_id` BIGSERIAL NOT NULL COMMENT '좌석 ID',
    `room_layout_id` BIGINT NOT NULL COMMENT '배치 버전 ID',
    `label` VARCHAR(30) NOT NULL COMMENT '표시명',
    `pos_x_m` NUMERIC(6,2) NOT NULL COMMENT 'X 좌표(m)',
    `pos_y_m` NUMERIC(6,2) NOT NULL COMMENT 'Y 좌표(m)',
    `row_no` INTEGER NULL COMMENT '행 번호',
    `col_no` INTEGER NULL COMMENT '열 번호'
) COMMENT = '좌석';

CREATE TABLE `zone` (
    `zone_id` BIGSERIAL NOT NULL COMMENT '구역 ID',
    `room_layout_id` BIGINT NOT NULL COMMENT '배치 버전 ID',
    `zone_type` VARCHAR(20) NOT NULL COMMENT '구역 유형',
    `label` VARCHAR(50) NULL COMMENT '표시명',
    `polygon_json` TEXT NOT NULL COMMENT '경계 좌표'
) COMMENT = '구역';

CREATE TABLE `sensor_node` (
    `sensor_node_id` BIGSERIAL NOT NULL COMMENT '수신 노드 ID',
    `node_uid` VARCHAR(100) NOT NULL COMMENT '노드 고유 ID',
    `model` VARCHAR(30) NOT NULL COMMENT '모델',
    `firmware_version` VARCHAR(50) NULL COMMENT '펌웨어 버전',
    `boot_id` VARCHAR(100) NULL COMMENT '부팅 ID',
    `capability_json` TEXT NULL COMMENT '지원 기능',
    `status` VARCHAR(20) NOT NULL COMMENT '상태',
    `last_seen_at` TIMESTAMPTZ NULL COMMENT '마지막 수신 일시'
) COMMENT = '수신 노드';

CREATE TABLE `sensor_placement` (
    `sensor_placement_id` BIGSERIAL NOT NULL COMMENT '센서 설치 ID',
    `room_layout_id` BIGINT NOT NULL COMMENT '배치 버전 ID',
    `sensor_node_id` BIGINT NOT NULL COMMENT '수신 노드 ID',
    `anchor_no` INTEGER NOT NULL COMMENT '수신점 번호',
    `pos_x_m` NUMERIC(6,2) NOT NULL COMMENT 'X 좌표(m)',
    `pos_y_m` NUMERIC(6,2) NOT NULL COMMENT 'Y 좌표(m)',
    `height_m` NUMERIC(5,2) NOT NULL COMMENT '설치 높이(m)'
) COMMENT = '센서 설치 위치';

CREATE TABLE `exam` (
    `exam_id` BIGSERIAL NOT NULL COMMENT '시험 ID',
    `organization_id` BIGINT NOT NULL COMMENT '소속기관 ID',
    `name` VARCHAR(200) NOT NULL COMMENT '시험명',
    `exam_date` DATE NOT NULL COMMENT '시험일',
    `scheduled_start` TIMESTAMPTZ NOT NULL COMMENT '예정 시작 일시',
    `scheduled_end` TIMESTAMPTZ NOT NULL COMMENT '예정 종료 일시',
    `status` VARCHAR(20) NOT NULL COMMENT '상태',
    `created_by` BIGINT NOT NULL COMMENT '생성자',
    `created_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '생성 일시'
) COMMENT = '시험';

CREATE TABLE `exam_room_session` (
    `session_id` BIGSERIAL NOT NULL COMMENT '세션 ID',
    `exam_id` BIGINT NOT NULL COMMENT '시험 ID',
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실 ID',
    `room_layout_id` BIGINT NOT NULL COMMENT '배치 버전 ID',
    `proctor_display_name` VARCHAR(50) NULL COMMENT '감독관 표시명',
    `proctor_extension` VARCHAR(30) NULL COMMENT '감독관 내선',
    `proctor_radio_channel` VARCHAR(30) NULL COMMENT '감독관 무전 채널',
    `readiness_status` VARCHAR(20) NOT NULL COMMENT '준비 상태',
    `detection_started_at` TIMESTAMPTZ NULL COMMENT '탐지 시작 일시',
    `detection_ended_at` TIMESTAMPTZ NULL COMMENT '탐지 종료 일시'
) COMMENT = '시험 고사실 세션';

CREATE TABLE `baseline` (
    `baseline_id` BIGSERIAL NOT NULL COMMENT '기준선 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `baseline_type` VARCHAR(20) NOT NULL COMMENT '기준선 유형',
    `measured_from` TIMESTAMPTZ NOT NULL COMMENT '측정 시작 일시',
    `measured_to` TIMESTAMPTZ NOT NULL COMMENT '측정 종료 일시',
    `anchor_count` INTEGER NOT NULL COMMENT '참여 수신점 수',
    `capture_config` TEXT NULL COMMENT '수집 설정 버전',
    `observation_count` INTEGER NOT NULL COMMENT '관측 수',
    `status` VARCHAR(20) NOT NULL COMMENT '상태',
    `approved_by` BIGINT NULL COMMENT '승인자',
    `approved_at` TIMESTAMPTZ NULL COMMENT '승인 일시'
) COMMENT = '기준선 측정';

CREATE TABLE `baseline_signal` (
    `baseline_signal_id` BIGSERIAL NOT NULL COMMENT '기준선 신호 ID',
    `baseline_id` BIGINT NOT NULL COMMENT '기준선 ID',
    `short_identifier` VARCHAR(100) NOT NULL COMMENT '단기 식별자',
    `signal_type` VARCHAR(20) NOT NULL COMMENT '신호 유형',
    `rssi_avg` NUMERIC(5,1) NULL COMMENT '평균 RSSI',
    `observed_count` INTEGER NOT NULL COMMENT '관측 횟수',
    `review_status` VARCHAR(20) NOT NULL COMMENT '검토 상태'
) COMMENT = '기준선 신규 신호';

CREATE TABLE `allowed_device` (
    `allowed_device_id` BIGSERIAL NOT NULL COMMENT '허용 기기 ID',
    `exam_id` BIGINT NOT NULL COMMENT '시험 ID',
    `short_identifier` VARCHAR(100) NOT NULL COMMENT '단기 식별자',
    `label` VARCHAR(100) NULL COMMENT '표시명',
    `reason` TEXT NOT NULL COMMENT '사유',
    `valid_from` TIMESTAMPTZ NOT NULL COMMENT '유효 시작 일시',
    `valid_to` TIMESTAMPTZ NULL COMMENT '유효 종료 일시',
    `registered_by` BIGINT NOT NULL COMMENT '등록자',
    `registered_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '등록 일시',
    `revoked_at` TIMESTAMPTZ NULL COMMENT '해제 일시'
) COMMENT = '허용 기기';

CREATE TABLE `observation` (
    `observation_id` BIGSERIAL NOT NULL COMMENT '관측 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `sensor_node_id` BIGINT NOT NULL COMMENT '수신 노드 ID',
    `message_id` VARCHAR(100) NOT NULL COMMENT '메시지 ID',
    `signal_type` VARCHAR(20) NOT NULL COMMENT '신호 유형',
    `short_identifier` VARCHAR(100) NOT NULL COMMENT '단기 식별자',
    `observed_at` TIMESTAMPTZ NOT NULL COMMENT '노드 관측 일시',
    `received_at` TIMESTAMPTZ NOT NULL COMMENT '서버 수신 일시',
    `rssi` NUMERIC(5,1) NULL COMMENT 'RSSI',
    `band` VARCHAR(10) NULL COMMENT '주파수 대역',
    `channel` INTEGER NULL COMMENT '채널',
    `boot_id` VARCHAR(100) NULL COMMENT '부팅 ID'
) COMMENT = '무선 관측';

CREATE TABLE `device_track` (
    `device_track_id` BIGSERIAL NOT NULL COMMENT '추정 기기 묶음 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `first_seen_at` TIMESTAMPTZ NOT NULL COMMENT '최초 관측 일시',
    `last_seen_at` TIMESTAMPTZ NOT NULL COMMENT '마지막 수신 일시',
    `grouping_reason` TEXT NULL COMMENT '묶음 근거',
    `confidence` NUMERIC(4,3) NULL COMMENT '신뢰도 점수'
) COMMENT = '추정 기기 묶음';

CREATE TABLE `location_model` (
    `location_model_id` BIGSERIAL NOT NULL COMMENT '위치 모델 ID',
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실 ID',
    `room_layout_id` BIGINT NOT NULL COMMENT '배치 버전 ID',
    `version` VARCHAR(50) NOT NULL COMMENT '버전',
    `algorithm` VARCHAR(50) NOT NULL COMMENT '알고리즘',
    `trained_at` TIMESTAMPTZ NOT NULL COMMENT '학습 일시'
) COMMENT = '위치 추정 모델';

CREATE TABLE `analysis_window` (
    `analysis_window_id` BIGSERIAL NOT NULL COMMENT '분석 창 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `device_track_id` BIGINT NULL COMMENT '추정 기기 묶음 ID',
    `location_model_id` BIGINT NULL COMMENT '위치 모델 ID',
    `window_from` TIMESTAMPTZ NOT NULL COMMENT '분석 창 시작',
    `window_to` TIMESTAMPTZ NOT NULL COMMENT '분석 창 종료',
    `anchor_used` INTEGER NOT NULL COMMENT '참여 수신점 수',
    `anchor_missing` INTEGER NOT NULL COMMENT '누락 수신점 수',
    `quality` VARCHAR(20) NOT NULL COMMENT '품질',
    `unresolved_reason` VARCHAR(50) NULL COMMENT '미추정 사유'
) COMMENT = '분석 시간 창';

CREATE TABLE `position_candidate` (
    `position_candidate_id` BIGSERIAL NOT NULL COMMENT '위치 후보 ID',
    `analysis_window_id` BIGINT NOT NULL COMMENT '분석 창 ID',
    `rank_no` INTEGER NOT NULL COMMENT '순위',
    `seat_id` BIGINT NULL COMMENT '좌석 ID',
    `zone_id` BIGINT NULL COMMENT '구역 ID',
    `score` NUMERIC(6,4) NOT NULL COMMENT '점수'
) COMMENT = '위치 후보';

CREATE TABLE `detection_event` (
    `detection_event_id` BIGSERIAL NOT NULL COMMENT '탐지 사건 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `device_track_id` BIGINT NULL COMMENT '추정 기기 묶음 ID',
    `severity` VARCHAR(20) NOT NULL COMMENT '등급',
    `rule_version` VARCHAR(50) NOT NULL COMMENT '판정 규칙 버전',
    `first_observed_at` TIMESTAMPTZ NOT NULL COMMENT '최초 관측 일시',
    `last_observed_at` TIMESTAMPTZ NOT NULL COMMENT '최종 관측 일시',
    `status` VARCHAR(20) NOT NULL COMMENT '상태',
    `field_result` VARCHAR(20) NULL COMMENT '현장 확인 결과'
) COMMENT = '탐지 사건';

CREATE TABLE `event_evidence` (
    `event_evidence_id` BIGSERIAL NOT NULL COMMENT '사건 근거 ID',
    `detection_event_id` BIGINT NOT NULL COMMENT '탐지 사건 ID',
    `analysis_window_id` BIGINT NOT NULL COMMENT '분석 창 ID'
) COMMENT = '사건 근거';

CREATE TABLE `event_action` (
    `event_action_id` BIGSERIAL NOT NULL COMMENT '조치 ID',
    `detection_event_id` BIGINT NOT NULL COMMENT '탐지 사건 ID',
    `action_type` VARCHAR(20) NOT NULL COMMENT '조치 유형',
    `actor_id` BIGINT NOT NULL COMMENT '행위자',
    `acted_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '조치 일시',
    `relay_channel` VARCHAR(20) NULL COMMENT '전달 수단',
    `result_value` VARCHAR(20) NULL COMMENT '결과 값',
    `reason` TEXT NULL COMMENT '사유',
    `memo` TEXT NULL COMMENT '메모'
) COMMENT = '조치 이력';

CREATE TABLE `sensor_fault` (
    `sensor_fault_id` BIGSERIAL NOT NULL COMMENT '센서 장애 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `sensor_node_id` BIGINT NOT NULL COMMENT '수신 노드 ID',
    `fault_type` VARCHAR(30) NOT NULL COMMENT '장애 유형',
    `started_at` TIMESTAMPTZ NOT NULL COMMENT '발생 일시',
    `recovered_at` TIMESTAMPTZ NULL COMMENT '복구 일시',
    `acknowledged_by` BIGINT NULL COMMENT '확인자',
    `acknowledged_at` TIMESTAMPTZ NULL COMMENT '확인 일시'
) COMMENT = '센서 장애';

CREATE TABLE `exam_report` (
    `exam_report_id` BIGSERIAL NOT NULL COMMENT '리포트 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `revision_no` INTEGER NOT NULL COMMENT '개정 번호',
    `closed_at` TIMESTAMPTZ NOT NULL COMMENT '종료 일시',
    `event_total` INTEGER NOT NULL COMMENT '전체 사건 수',
    `event_confirmed` INTEGER NOT NULL COMMENT '확인 사건 수',
    `event_cleared` INTEGER NOT NULL COMMENT '오탐 사건 수',
    `event_unhandled` INTEGER NOT NULL COMMENT '미처리 사건 수',
    `fault_total` INTEGER NOT NULL COMMENT '센서 장애 수',
    `condition_json` TEXT NULL COMMENT '측정 조건',
    `generated_at` TIMESTAMPTZ NOT NULL DEFAULT now() COMMENT '생성 일시'
) COMMENT = '종료 요약 리포트';


ALTER TABLE organization       ADD CONSTRAINT pk_organization       PRIMARY KEY (organization_id);
ALTER TABLE app_user           ADD CONSTRAINT pk_app_user           PRIMARY KEY (user_id);
ALTER TABLE exam_room          ADD CONSTRAINT pk_exam_room          PRIMARY KEY (exam_room_id);
ALTER TABLE room_photo         ADD CONSTRAINT pk_room_photo         PRIMARY KEY (room_photo_id);
ALTER TABLE room_layout        ADD CONSTRAINT pk_room_layout        PRIMARY KEY (room_layout_id);
ALTER TABLE seat               ADD CONSTRAINT pk_seat               PRIMARY KEY (seat_id);
ALTER TABLE zone               ADD CONSTRAINT pk_zone               PRIMARY KEY (zone_id);
ALTER TABLE sensor_node        ADD CONSTRAINT pk_sensor_node        PRIMARY KEY (sensor_node_id);
ALTER TABLE sensor_placement   ADD CONSTRAINT pk_sensor_placement   PRIMARY KEY (sensor_placement_id);
ALTER TABLE exam               ADD CONSTRAINT pk_exam               PRIMARY KEY (exam_id);
ALTER TABLE exam_room_session  ADD CONSTRAINT pk_exam_room_session  PRIMARY KEY (session_id);
ALTER TABLE baseline           ADD CONSTRAINT pk_baseline           PRIMARY KEY (baseline_id);
ALTER TABLE baseline_signal    ADD CONSTRAINT pk_baseline_signal    PRIMARY KEY (baseline_signal_id);
ALTER TABLE allowed_device     ADD CONSTRAINT pk_allowed_device     PRIMARY KEY (allowed_device_id);
ALTER TABLE observation        ADD CONSTRAINT pk_observation        PRIMARY KEY (observation_id);
ALTER TABLE device_track       ADD CONSTRAINT pk_device_track       PRIMARY KEY (device_track_id);
ALTER TABLE location_model     ADD CONSTRAINT pk_location_model     PRIMARY KEY (location_model_id);
ALTER TABLE analysis_window    ADD CONSTRAINT pk_analysis_window    PRIMARY KEY (analysis_window_id);
ALTER TABLE position_candidate ADD CONSTRAINT pk_position_candidate PRIMARY KEY (position_candidate_id);
ALTER TABLE detection_event    ADD CONSTRAINT pk_detection_event    PRIMARY KEY (detection_event_id);
ALTER TABLE event_evidence     ADD CONSTRAINT pk_event_evidence     PRIMARY KEY (event_evidence_id);
ALTER TABLE event_action       ADD CONSTRAINT pk_event_action       PRIMARY KEY (event_action_id);
ALTER TABLE sensor_fault       ADD CONSTRAINT pk_sensor_fault       PRIMARY KEY (sensor_fault_id);
ALTER TABLE exam_report        ADD CONSTRAINT pk_exam_report        PRIMARY KEY (exam_report_id);
ALTER TABLE app_user           ADD CONSTRAINT uq_user_login   UNIQUE (login_id);
ALTER TABLE sensor_node        ADD CONSTRAINT uq_node_uid     UNIQUE (node_uid);
ALTER TABLE room_layout        ADD CONSTRAINT uq_layout_ver   UNIQUE (exam_room_id, version_no);
ALTER TABLE seat               ADD CONSTRAINT uq_seat_label   UNIQUE (room_layout_id, label);
ALTER TABLE sensor_placement   ADD CONSTRAINT uq_place_anchor UNIQUE (room_layout_id, anchor_no);
ALTER TABLE exam_room_session  ADD CONSTRAINT uq_session      UNIQUE (exam_id, exam_room_id);
ALTER TABLE observation        ADD CONSTRAINT uq_obs_message  UNIQUE (sensor_node_id, message_id);
ALTER TABLE position_candidate ADD CONSTRAINT uq_cand_rank    UNIQUE (analysis_window_id, rank_no);
ALTER TABLE event_evidence     ADD CONSTRAINT uq_evidence     UNIQUE (detection_event_id, analysis_window_id);
ALTER TABLE exam_report        ADD CONSTRAINT uq_report_rev   UNIQUE (session_id, revision_no);
ALTER TABLE app_user           ADD CONSTRAINT fk_user_org      FOREIGN KEY (organization_id)   REFERENCES organization (organization_id);
ALTER TABLE exam_room          ADD CONSTRAINT fk_room_org      FOREIGN KEY (organization_id)   REFERENCES organization (organization_id);
ALTER TABLE exam               ADD CONSTRAINT fk_exam_org      FOREIGN KEY (organization_id)   REFERENCES organization (organization_id);
ALTER TABLE exam               ADD CONSTRAINT fk_exam_user     FOREIGN KEY (created_by)        REFERENCES app_user (user_id);
ALTER TABLE room_photo         ADD CONSTRAINT fk_photo_room    FOREIGN KEY (exam_room_id)      REFERENCES exam_room (exam_room_id);
ALTER TABLE room_photo         ADD CONSTRAINT fk_photo_user    FOREIGN KEY (uploaded_by)       REFERENCES app_user (user_id);
ALTER TABLE room_layout        ADD CONSTRAINT fk_layout_room   FOREIGN KEY (exam_room_id)      REFERENCES exam_room (exam_room_id);
ALTER TABLE room_layout        ADD CONSTRAINT fk_layout_user   FOREIGN KEY (created_by)        REFERENCES app_user (user_id);
ALTER TABLE seat               ADD CONSTRAINT fk_seat_layout   FOREIGN KEY (room_layout_id)    REFERENCES room_layout (room_layout_id);
ALTER TABLE zone               ADD CONSTRAINT fk_zone_layout   FOREIGN KEY (room_layout_id)    REFERENCES room_layout (room_layout_id);
ALTER TABLE sensor_placement   ADD CONSTRAINT fk_place_layout  FOREIGN KEY (room_layout_id)    REFERENCES room_layout (room_layout_id);
ALTER TABLE sensor_placement   ADD CONSTRAINT fk_place_node    FOREIGN KEY (sensor_node_id)    REFERENCES sensor_node (sensor_node_id);
ALTER TABLE exam_room_session  ADD CONSTRAINT fk_sess_exam     FOREIGN KEY (exam_id)           REFERENCES exam (exam_id);
ALTER TABLE exam_room_session  ADD CONSTRAINT fk_sess_room     FOREIGN KEY (exam_room_id)      REFERENCES exam_room (exam_room_id);
ALTER TABLE exam_room_session  ADD CONSTRAINT fk_sess_layout   FOREIGN KEY (room_layout_id)    REFERENCES room_layout (room_layout_id);
ALTER TABLE baseline           ADD CONSTRAINT fk_base_sess     FOREIGN KEY (session_id)        REFERENCES exam_room_session (session_id);
ALTER TABLE baseline           ADD CONSTRAINT fk_base_user     FOREIGN KEY (approved_by)       REFERENCES app_user (user_id);
ALTER TABLE baseline_signal    ADD CONSTRAINT fk_bsig_base     FOREIGN KEY (baseline_id)       REFERENCES baseline (baseline_id);
ALTER TABLE allowed_device     ADD CONSTRAINT fk_allow_exam    FOREIGN KEY (exam_id)           REFERENCES exam (exam_id);
ALTER TABLE allowed_device     ADD CONSTRAINT fk_allow_user    FOREIGN KEY (registered_by)     REFERENCES app_user (user_id);
ALTER TABLE observation        ADD CONSTRAINT fk_obs_sess      FOREIGN KEY (session_id)        REFERENCES exam_room_session (session_id);
ALTER TABLE observation        ADD CONSTRAINT fk_obs_node      FOREIGN KEY (sensor_node_id)    REFERENCES sensor_node (sensor_node_id);
ALTER TABLE device_track       ADD CONSTRAINT fk_track_sess    FOREIGN KEY (session_id)        REFERENCES exam_room_session (session_id);
ALTER TABLE location_model     ADD CONSTRAINT fk_model_room    FOREIGN KEY (exam_room_id)      REFERENCES exam_room (exam_room_id);
ALTER TABLE location_model     ADD CONSTRAINT fk_model_layout  FOREIGN KEY (room_layout_id)    REFERENCES room_layout (room_layout_id);
ALTER TABLE analysis_window    ADD CONSTRAINT fk_win_sess      FOREIGN KEY (session_id)        REFERENCES exam_room_session (session_id);
ALTER TABLE analysis_window    ADD CONSTRAINT fk_win_track     FOREIGN KEY (device_track_id)   REFERENCES device_track (device_track_id);
ALTER TABLE analysis_window    ADD CONSTRAINT fk_win_model     FOREIGN KEY (location_model_id) REFERENCES location_model (location_model_id);
ALTER TABLE position_candidate ADD CONSTRAINT fk_cand_win      FOREIGN KEY (analysis_window_id) REFERENCES analysis_window (analysis_window_id);
ALTER TABLE position_candidate ADD CONSTRAINT fk_cand_seat     FOREIGN KEY (seat_id)           REFERENCES seat (seat_id);
ALTER TABLE position_candidate ADD CONSTRAINT fk_cand_zone     FOREIGN KEY (zone_id)           REFERENCES zone (zone_id);
ALTER TABLE detection_event    ADD CONSTRAINT fk_evt_sess      FOREIGN KEY (session_id)        REFERENCES exam_room_session (session_id);
ALTER TABLE detection_event    ADD CONSTRAINT fk_evt_track     FOREIGN KEY (device_track_id)   REFERENCES device_track (device_track_id);
ALTER TABLE event_evidence     ADD CONSTRAINT fk_ev_evt        FOREIGN KEY (detection_event_id) REFERENCES detection_event (detection_event_id);
ALTER TABLE event_evidence     ADD CONSTRAINT fk_ev_win        FOREIGN KEY (analysis_window_id) REFERENCES analysis_window (analysis_window_id);
ALTER TABLE event_action       ADD CONSTRAINT fk_act_evt       FOREIGN KEY (detection_event_id) REFERENCES detection_event (detection_event_id);
ALTER TABLE event_action       ADD CONSTRAINT fk_act_user      FOREIGN KEY (actor_id)          REFERENCES app_user (user_id);
ALTER TABLE sensor_fault       ADD CONSTRAINT fk_fault_sess    FOREIGN KEY (session_id)        REFERENCES exam_room_session (session_id);
ALTER TABLE sensor_fault       ADD CONSTRAINT fk_fault_node    FOREIGN KEY (sensor_node_id)    REFERENCES sensor_node (sensor_node_id);
ALTER TABLE sensor_fault       ADD CONSTRAINT fk_fault_user    FOREIGN KEY (acknowledged_by)   REFERENCES app_user (user_id);
ALTER TABLE exam_report        ADD CONSTRAINT fk_report_sess   FOREIGN KEY (session_id)        REFERENCES exam_room_session (session_id);
