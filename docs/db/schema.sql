-- Signull 고사실 무선 신호 탐지 시스템 - 데이터 모델
-- 근거: 요구사항 명세서 v0.9 (2026-10-20)
-- DB: PostgreSQL. ERD Cloud 의 DDL Import 에 이 파일을 그대로 붙여넣는다.
--
-- 제약조건은 CREATE TABLE 안에 쓰지 않고 ALTER TABLE 로 분리했다.
-- ERD Cloud 가 인라인 FOREIGN KEY 를 읽지 못해 관계선이 하나도 생기지 않았기 때문이다.
-- PostgreSQL 에서는 두 방식이 동일하게 동작한다.
--
-- 설계 원칙 (명세서 2.4 "공통 처리 원칙" 에서 그대로 옴)
--  1. 알림 확인 / 감독관 전달 / 현장 결과는 서로 다른 행위다
--     -> event_action 에 유형을 나눠 행을 따로 쌓는다. 덮어쓰지 않는다.
--  2. 공용 배치를 고쳐도 과거 시험이 바뀌면 안 된다
--     -> room_layout 을 버전으로 두고, exam_room_session 이 특정 버전을 고정 참조한다.
--  3. 수신되지 않은 RSSI 는 0 이 아니라 결측이다
--     -> rssi 컬럼에 NOT NULL 을 걸지 않는다.
--  4. 근거 없는 좌석을 표시하지 않는다
--     -> position_candidate 행이 없으면 그 사건은 "위치 미확인" 이다.
--  5. 센서 장애는 탐지 의심과 섞이지 않는다
--     -> sensor_fault 를 detection_event 와 분리한다.

-- ============================================================
-- 1. 계정과 조직
-- ============================================================

-- 소속기관. NFR-01 이 "다른 기관의 식별자로 접근" 을 막으라고 해서 별도 테이블로 둔다.
CREATE TABLE organization (
    organization_id   BIGSERIAL    NOT NULL,
    name              VARCHAR(100) NOT NULL,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 사용자. FR-A01~A06
CREATE TABLE app_user (
    user_id           BIGSERIAL    NOT NULL,
    organization_id   BIGINT       NOT NULL,
    login_id          VARCHAR(50)  NOT NULL,  -- FR-A01 아이디 중복 검사
    password_hash     VARCHAR(255) NOT NULL,  -- NFR-02 해시로만 저장
    name              VARCHAR(50)  NOT NULL,
    email             VARCHAR(255) NOT NULL,
    role              VARCHAR(20)  NOT NULL,  -- ADMIN(감독관) | OPERATOR(본부 운영자)
    approval_status   VARCHAR(20)  NOT NULL,  -- PENDING | APPROVED | REJECTED  (D01 미결정)
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ============================================================
-- 2. 고사실과 배치 (재사용 마스터 + 버전)
-- ============================================================

-- 고사실 마스터. FR-C01 다른 시험에서 재사용한다.
CREATE TABLE exam_room (
    exam_room_id      BIGSERIAL    NOT NULL,
    organization_id   BIGINT       NOT NULL,
    name              VARCHAR(100) NOT NULL,
    width_m           NUMERIC(6,2) NOT NULL,  -- FR-C01 치수 단위는 m 로 통일
    depth_m           NUMERIC(6,2) NOT NULL,
    heading_deg       NUMERIC(5,2),           -- 고사실 방향
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 고사실 사진. FR-C02~C04
CREATE TABLE room_photo (
    room_photo_id     BIGSERIAL    NOT NULL,
    exam_room_id      BIGINT       NOT NULL,
    shot_type         VARCHAR(30)  NOT NULL,  -- 촬영 구분 (D03 구도 미결정)
    file_key          VARCHAR(500) NOT NULL,
    content_type      VARCHAR(50)  NOT NULL,  -- NFR-10 JPEG / PNG
    byte_size         BIGINT       NOT NULL,  -- NFR-10 사진당 15MB 이하
    analysis_status   VARCHAR(20)  NOT NULL,  -- FR-C04 PENDING | RUNNING | SUCCEEDED | FAILED
    failure_reason    TEXT,                   -- FR-C04 실패 사유를 보고 재등록
    uploaded_by       BIGINT       NOT NULL,
    uploaded_at       TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 좌석 배치 버전. FR-C10 저장 시 버전 생성 / FR-B05 시험이 이 버전을 고정 참조한다.
CREATE TABLE room_layout (
    room_layout_id    BIGSERIAL    NOT NULL,
    exam_room_id      BIGINT       NOT NULL,
    version_no        INTEGER      NOT NULL,
    status            VARCHAR(20)  NOT NULL,  -- EDITING | REVIEWED | SAVED  (명세 2.4 배치 흐름)
    source            VARCHAR(20)  NOT NULL,  -- PHOTO(자동 초안) | MANUAL
    created_by        BIGINT       NOT NULL,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 좌석. FR-C06~C09. 좌표는 고사실 기준 실측 m.
CREATE TABLE seat (
    seat_id           BIGSERIAL    NOT NULL,
    room_layout_id    BIGINT       NOT NULL,
    label             VARCHAR(30)  NOT NULL,  -- FR-C07 표시명. 배치 안에서 중복 불가
    pos_x_m           NUMERIC(6,2) NOT NULL,
    pos_y_m           NUMERIC(6,2) NOT NULL,
    row_no            INTEGER,                -- FR-C06 행 열 입력으로 생성한 경우
    col_no            INTEGER
);

-- 구역. FR-C11 수거함 구역과 감독관 위치.
CREATE TABLE zone (
    zone_id           BIGSERIAL    NOT NULL,
    room_layout_id    BIGINT       NOT NULL,
    zone_type         VARCHAR(20)  NOT NULL,  -- COLLECTION_BOX(수거함) | PROCTOR(감독관)
    label             VARCHAR(50),
    polygon_json      TEXT         NOT NULL   -- 경계 좌표 목록
);

-- ============================================================
-- 3. 센서 (물리 노드 + 배치 버전별 설치 위치)
-- ============================================================

-- 수신 노드. FR-D01. 물리 장비라 고사실 배치와 수명이 다르다.
CREATE TABLE sensor_node (
    sensor_node_id    BIGSERIAL    NOT NULL,
    node_uid          VARCHAR(100) NOT NULL,  -- FR-D01 미등록 노드 데이터는 사건을 만들지 않는다
    model             VARCHAR(30)  NOT NULL,  -- ESP32_C3 | ESP32_C5
    firmware_version  VARCHAR(50),            -- NFR-15 재현성
    boot_id           VARCHAR(100),           -- FR-J01 재부팅 구분
    capability_json   TEXT,                   -- FR-D06 지원 대역 채널
    status            VARCHAR(20)  NOT NULL,  -- ONLINE | DELAYED | OFFLINE  (NFR-05)
    last_seen_at      TIMESTAMPTZ             -- FR-D04 마지막 수신 시각
);

-- 센서 설치 위치. FR-D02 / FR-D03.
-- 배치 버전에 속한다. 배치가 바뀌면 새 행이 생기고 기존 기준선은 재측정 대상이 된다 (FR-C12).
CREATE TABLE sensor_placement (
    sensor_placement_id  BIGSERIAL    NOT NULL,
    room_layout_id       BIGINT       NOT NULL,
    sensor_node_id       BIGINT       NOT NULL,
    anchor_no            INTEGER      NOT NULL,  -- 수신점 번호 (1실 4점 우선 검증, D06)
    pos_x_m              NUMERIC(6,2) NOT NULL,
    pos_y_m              NUMERIC(6,2) NOT NULL,
    height_m             NUMERIC(5,2) NOT NULL   -- FR-D03 설치 높이
);

-- ============================================================
-- 4. 시험과 탐지 세션
-- ============================================================

-- 시험. FR-B01 / FR-B02
CREATE TABLE exam (
    exam_id           BIGSERIAL    NOT NULL,
    organization_id   BIGINT       NOT NULL,
    name              VARCHAR(200) NOT NULL,
    exam_date         DATE         NOT NULL,
    scheduled_start   TIMESTAMPTZ  NOT NULL,
    scheduled_end     TIMESTAMPTZ  NOT NULL,  -- FR-B02 역전된 시간 거부
    status            VARCHAR(20)  NOT NULL,  -- PREPARING | RUNNING | CLOSED  (명세 2.4)
    created_by        BIGINT       NOT NULL,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 시험 x 고사실. 탐지 세션이기도 하다 (FR-B07 은 시험 고사실 단위로 탐지를 시작한다).
-- FR-B05 가 요구하는 "시험별 고정" 이 여기서 일어난다. room_layout_id 를 박아두면
-- 공용 배치를 나중에 고쳐도 진행 중 시험과 과거 리포트의 좌표가 바뀌지 않는다.
CREATE TABLE exam_room_session (
    session_id             BIGSERIAL    NOT NULL,
    exam_id                BIGINT       NOT NULL,
    exam_room_id           BIGINT       NOT NULL,
    room_layout_id         BIGINT       NOT NULL,  -- 고정된 배치 버전
    proctor_display_name   VARCHAR(50),            -- FR-B03 감독관 연락 정보
    proctor_extension      VARCHAR(30),
    proctor_radio_channel  VARCHAR(30),
    readiness_status       VARCHAR(20)  NOT NULL,  -- FR-B04 / FR-B06 준비 현황
    detection_started_at   TIMESTAMPTZ,            -- FR-B07 실제 시작 시각
    detection_ended_at     TIMESTAMPTZ             -- FR-B08 종료 시각
);

-- ============================================================
-- 5. 기준선과 예외
-- ============================================================

-- 기준선 측정. FR-E01 / FR-E02. 빈 고사실과 입실 수거 후를 유형으로 구분한다.
CREATE TABLE baseline (
    baseline_id        BIGSERIAL    NOT NULL,
    session_id         BIGINT       NOT NULL,
    baseline_type      VARCHAR(20)  NOT NULL,  -- EMPTY_ROOM | AFTER_ENTRY
    measured_from      TIMESTAMPTZ  NOT NULL,  -- FR-E01 측정 기간
    measured_to        TIMESTAMPTZ  NOT NULL,
    anchor_count       INTEGER      NOT NULL,  -- 참여 수신점 수
    capture_config     TEXT,                   -- 설정 버전. FR-E08 유효성 검사의 비교 대상
    observation_count  INTEGER      NOT NULL,
    status             VARCHAR(20)  NOT NULL,  -- MEASURING | REVIEW_NEEDED | APPROVED | INVALID
    approved_by        BIGINT,                 -- FR-E07 측정 완료와 운영 승인은 다른 일이다
    approved_at        TIMESTAMPTZ
);

-- 기준선 대비 신규 관측 신호. FR-E03 후보별 근거와 후속 조치를 연결한다.
CREATE TABLE baseline_signal (
    baseline_signal_id  BIGSERIAL    NOT NULL,
    baseline_id         BIGINT       NOT NULL,
    short_identifier    VARCHAR(100) NOT NULL,  -- NFR-03 시험별 단기 식별자. 원문 MAC 을 두지 않는다
    signal_type         VARCHAR(20)  NOT NULL,  -- BLE_ADV | WIFI_MGMT
    rssi_avg            NUMERIC(5,1),           -- 결측 허용
    observed_count      INTEGER      NOT NULL,
    review_status       VARCHAR(20)  NOT NULL   -- PENDING | ALLOWED | KEPT_AS_SUSPECT
);

-- 허용 기기. FR-E04.
-- 한 시험의 허용이 다른 시험에 자동 승계되지 않아야 해서 exam_id 에 매단다.
CREATE TABLE allowed_device (
    allowed_device_id  BIGSERIAL    NOT NULL,
    exam_id            BIGINT       NOT NULL,
    short_identifier   VARCHAR(100) NOT NULL,
    label              VARCHAR(100),            -- 공유기, 운영 장비 등
    reason             TEXT         NOT NULL,   -- FR-E04 사유
    valid_from         TIMESTAMPTZ  NOT NULL,
    valid_to           TIMESTAMPTZ,
    registered_by      BIGINT       NOT NULL,   -- FR-E04 행위자
    registered_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    revoked_at         TIMESTAMPTZ              -- FR-E06 해제해도 과거 판단 근거는 보존한다
);

-- ============================================================
-- 6. 무선 관측과 분석
-- ============================================================

-- 원시 관측. FR-F01~F03. 가장 많이 쌓이는 테이블.
-- FR-F03: 시각 RSSI 채널 단기 식별자만 둔다. 통신 내용은 저장하지 않는다.
CREATE TABLE observation (
    observation_id     BIGSERIAL    NOT NULL,
    session_id         BIGINT       NOT NULL,
    sensor_node_id     BIGINT       NOT NULL,
    message_id         VARCHAR(100) NOT NULL,  -- FR-J01 중복 입력으로 사건이 늘지 않게 하는 키
    signal_type        VARCHAR(20)  NOT NULL,  -- BLE_ADV | WIFI_MGMT
    short_identifier   VARCHAR(100) NOT NULL,
    observed_at        TIMESTAMPTZ  NOT NULL,  -- NFR-08 노드 관측 시각
    received_at        TIMESTAMPTZ  NOT NULL,  -- NFR-08 서버 수신 시각. 둘을 구분한다
    rssi               NUMERIC(5,1),           -- 결측 허용. 0 으로 채우지 않는다
    band               VARCHAR(10),            -- BAND_2_4GHZ | BAND_5GHZ
    channel            INTEGER,
    boot_id            VARCHAR(100)            -- FR-J01 노드 재부팅 구분
);

-- 추정 기기 묶음. FR-F05 랜덤 MAC 변경 전후를 묶는다.
-- 조건부 기능이라 observation 은 이것 없이도 성립한다.
CREATE TABLE device_track (
    device_track_id    BIGSERIAL    NOT NULL,
    session_id         BIGINT       NOT NULL,
    first_seen_at      TIMESTAMPTZ  NOT NULL,
    last_seen_at       TIMESTAMPTZ  NOT NULL,
    grouping_reason    TEXT,                   -- FR-F05 추정 근거
    confidence         NUMERIC(4,3)            -- FR-G04 검증된 확률이 아니면 점수로만 쓴다
);

-- 위치 추정 모델. FR-G02 당시 모델 보정 버전이 사건에 남아야 한다 (NFR-15).
CREATE TABLE location_model (
    location_model_id  BIGSERIAL    NOT NULL,
    exam_room_id       BIGINT       NOT NULL,
    room_layout_id     BIGINT       NOT NULL,  -- 배치가 바뀌면 호환되지 않는다
    version            VARCHAR(50)  NOT NULL,
    algorithm          VARCHAR(50)  NOT NULL,
    trained_at         TIMESTAMPTZ  NOT NULL
);

-- 분석 시간 창. FR-F04 다중 센서 관측을 제한된 창으로 묶은 결과.
CREATE TABLE analysis_window (
    analysis_window_id  BIGSERIAL   NOT NULL,
    session_id          BIGINT      NOT NULL,
    device_track_id     BIGINT,                 -- 묶이지 않았으면 NULL
    location_model_id   BIGINT,                 -- 위치 계산을 못 했으면 NULL
    window_from         TIMESTAMPTZ NOT NULL,
    window_to           TIMESTAMPTZ NOT NULL,
    anchor_used         INTEGER     NOT NULL,   -- 참여 수신점 수
    anchor_missing      INTEGER     NOT NULL,   -- FR-F04 누락 수신점
    quality             VARCHAR(20) NOT NULL,   -- OK | DEGRADED | INSUFFICIENT  (FR-D08 / FR-G08)
    unresolved_reason   VARCHAR(50)             -- FR-G08 미추정 사유
);

-- 위치 후보. FR-G03 구역 또는 복수 좌석 후보.
-- 행이 하나도 없으면 그 분석 창은 "위치 미확인" 이다. 임의 좌석을 만들지 않는다.
CREATE TABLE position_candidate (
    position_candidate_id  BIGSERIAL    NOT NULL,
    analysis_window_id     BIGINT       NOT NULL,
    rank_no                INTEGER      NOT NULL,
    seat_id                BIGINT,                 -- 좌석 수준 미달이면 NULL
    zone_id                BIGINT,                 -- 구역 단위 후보
    score                  NUMERIC(6,4) NOT NULL   -- FR-G04 보정 안 된 점수. 확률로 표시 금지
);

-- ============================================================
-- 7. 탐지 사건과 조치
-- ============================================================

-- 탐지 사건. FR-F07 / FR-F09.
-- 지속 신호는 새 사건을 만들지 않고 last_observed_at 을 갱신한다.
CREATE TABLE detection_event (
    detection_event_id  BIGSERIAL   NOT NULL,
    session_id          BIGINT      NOT NULL,
    device_track_id     BIGINT,
    severity            VARCHAR(20) NOT NULL,  -- D04 미결정. 3단계 또는 4단계
    rule_version        VARCHAR(50) NOT NULL,  -- FR-F07 같은 입력 규칙이면 같은 결과
    first_observed_at   TIMESTAMPTZ NOT NULL,
    last_observed_at    TIMESTAMPTZ NOT NULL,  -- FR-F09 지속 관측 시 갱신
    status              VARCHAR(20) NOT NULL,  -- NEW | ACKNOWLEDGED | RELAYED | RESOLVED
    field_result        VARCHAR(20)            -- UNHANDLED | CONFIRMED | CLEARED. 사람의 판단만
);

-- 사건의 근거. FR-E03 / FR-F09 "후보별 관측 근거" 를 사건에 연결한다.
CREATE TABLE event_evidence (
    event_evidence_id   BIGSERIAL NOT NULL,
    detection_event_id  BIGINT    NOT NULL,
    analysis_window_id  BIGINT    NOT NULL
);

-- 조치 이력. FR-H03 / FR-H05 / FR-H06 / FR-H07 / FR-H08.
-- 알림 확인, 전달, 결과 입력, 정정은 서로 다른 행위라 행을 따로 쌓는다.
-- 정정도 기존 행을 지우지 않고 CORRECTION 행을 추가한다 (FR-H08 변경 이력).
CREATE TABLE event_action (
    event_action_id     BIGSERIAL   NOT NULL,
    detection_event_id  BIGINT      NOT NULL,
    action_type         VARCHAR(20) NOT NULL,  -- ACKNOWLEDGE | RELAY | FIELD_RESULT | CORRECTION | NOTE
    actor_id            BIGINT      NOT NULL,  -- 행위자
    acted_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    relay_channel       VARCHAR(20),           -- FR-H05 PHONE | EXTENSION | RADIO
    result_value        VARCHAR(20),           -- FIELD_RESULT 일 때의 값
    reason              TEXT,                  -- FR-H08 정정 사유
    memo                TEXT                   -- FR-H07 현장 조치 메모
);

-- 센서 장애. FR-D05 / FR-H09.
-- detection_event 와 분리해서 탐지 의심 건수와 오탐 통계에 섞이지 않게 한다.
CREATE TABLE sensor_fault (
    sensor_fault_id   BIGSERIAL   NOT NULL,
    session_id        BIGINT      NOT NULL,
    sensor_node_id    BIGINT      NOT NULL,
    fault_type        VARCHAR(30) NOT NULL,  -- OFFLINE | DELAYED | CAPTURE_STOPPED
    started_at        TIMESTAMPTZ NOT NULL,
    recovered_at      TIMESTAMPTZ,
    acknowledged_by   BIGINT,
    acknowledged_at   TIMESTAMPTZ
);

-- ============================================================
-- 8. 리포트
-- ============================================================

-- 종료 요약. FR-I01 / FR-I07.
-- 종료 당시 요약과 이후 보완을 구분해야 해서 revision_no 를 둔다. 덮어쓰지 않는다.
CREATE TABLE exam_report (
    exam_report_id    BIGSERIAL   NOT NULL,
    session_id        BIGINT      NOT NULL,
    revision_no       INTEGER     NOT NULL,  -- 1 = 종료 당시. 이후 보완마다 증가
    closed_at         TIMESTAMPTZ NOT NULL,
    event_total       INTEGER     NOT NULL,  -- FR-I01 확인 + 오탐 + 미처리 = 전체
    event_confirmed   INTEGER     NOT NULL,
    event_cleared     INTEGER     NOT NULL,
    event_unhandled   INTEGER     NOT NULL,
    fault_total       INTEGER     NOT NULL,  -- 센서 장애는 별도 집계
    condition_json    TEXT,                  -- FR-I04 기준선 배치 모델 규칙 버전
    generated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ============================================================
-- 기본키
-- ============================================================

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

-- ============================================================
-- 유일키
-- ============================================================

ALTER TABLE app_user           ADD CONSTRAINT uq_user_login   UNIQUE (login_id);           -- FR-A01
ALTER TABLE sensor_node        ADD CONSTRAINT uq_node_uid     UNIQUE (node_uid);           -- FR-D01
ALTER TABLE room_layout        ADD CONSTRAINT uq_layout_ver   UNIQUE (exam_room_id, version_no);
ALTER TABLE seat               ADD CONSTRAINT uq_seat_label   UNIQUE (room_layout_id, label);      -- FR-C07
ALTER TABLE sensor_placement   ADD CONSTRAINT uq_place_anchor UNIQUE (room_layout_id, anchor_no);  -- FR-D02
ALTER TABLE exam_room_session  ADD CONSTRAINT uq_session      UNIQUE (exam_id, exam_room_id);      -- FR-B07
ALTER TABLE observation        ADD CONSTRAINT uq_obs_message  UNIQUE (sensor_node_id, message_id); -- FR-J01
ALTER TABLE position_candidate ADD CONSTRAINT uq_cand_rank    UNIQUE (analysis_window_id, rank_no);
ALTER TABLE event_evidence     ADD CONSTRAINT uq_evidence     UNIQUE (detection_event_id, analysis_window_id);
ALTER TABLE exam_report        ADD CONSTRAINT uq_report_rev   UNIQUE (session_id, revision_no);

-- ============================================================
-- 외래키
-- ============================================================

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

-- ============================================================
-- 검사 제약
-- ============================================================

-- FR-G03 좌석 후보도 구역 후보도 아니면 그건 후보가 아니다.
ALTER TABLE position_candidate ADD CONSTRAINT ck_cand_target CHECK (seat_id IS NOT NULL OR zone_id IS NOT NULL);

-- ============================================================
-- 논리명 (PostgreSQL)
--
-- 이 블록은 generate.py 가 만든다. 직접 고치지 말고 매핑을 고친 뒤 다시 돌릴 것.
-- ERD Cloud 는 이 구문을 읽지 못한다. ERD Cloud 용은 erdcloud-import.sql 을 쓴다.
-- ============================================================

COMMENT ON TABLE organization IS '소속기관';
COMMENT ON COLUMN organization.organization_id IS '소속기관 ID';
COMMENT ON COLUMN organization.name IS '기관명';
COMMENT ON COLUMN organization.created_at IS '생성 일시';

COMMENT ON TABLE app_user IS '사용자';
COMMENT ON COLUMN app_user.user_id IS '사용자 ID';
COMMENT ON COLUMN app_user.organization_id IS '소속기관 ID';
COMMENT ON COLUMN app_user.login_id IS '로그인 아이디';
COMMENT ON COLUMN app_user.password_hash IS '비밀번호 해시';
COMMENT ON COLUMN app_user.name IS '이름';
COMMENT ON COLUMN app_user.email IS '이메일';
COMMENT ON COLUMN app_user.role IS '역할';
COMMENT ON COLUMN app_user.approval_status IS '승인 상태';
COMMENT ON COLUMN app_user.created_at IS '생성 일시';
COMMENT ON COLUMN app_user.updated_at IS '수정 일시';

COMMENT ON TABLE exam_room IS '고사실';
COMMENT ON COLUMN exam_room.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN exam_room.organization_id IS '소속기관 ID';
COMMENT ON COLUMN exam_room.name IS '고사실명';
COMMENT ON COLUMN exam_room.width_m IS '가로(m)';
COMMENT ON COLUMN exam_room.depth_m IS '세로(m)';
COMMENT ON COLUMN exam_room.heading_deg IS '방향(도)';
COMMENT ON COLUMN exam_room.created_at IS '생성 일시';

COMMENT ON TABLE room_photo IS '고사실 사진';
COMMENT ON COLUMN room_photo.room_photo_id IS '사진 ID';
COMMENT ON COLUMN room_photo.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN room_photo.shot_type IS '촬영 구분';
COMMENT ON COLUMN room_photo.file_key IS '파일 키';
COMMENT ON COLUMN room_photo.content_type IS '파일 형식';
COMMENT ON COLUMN room_photo.byte_size IS '파일 크기(byte)';
COMMENT ON COLUMN room_photo.analysis_status IS '분석 상태';
COMMENT ON COLUMN room_photo.failure_reason IS '실패 사유';
COMMENT ON COLUMN room_photo.uploaded_by IS '업로드 사용자';
COMMENT ON COLUMN room_photo.uploaded_at IS '업로드 일시';

COMMENT ON TABLE room_layout IS '좌석 배치 버전';
COMMENT ON COLUMN room_layout.room_layout_id IS '배치 버전 ID';
COMMENT ON COLUMN room_layout.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN room_layout.version_no IS '버전 번호';
COMMENT ON COLUMN room_layout.status IS '상태';
COMMENT ON COLUMN room_layout.source IS '생성 방식';
COMMENT ON COLUMN room_layout.created_by IS '생성자';
COMMENT ON COLUMN room_layout.created_at IS '생성 일시';

COMMENT ON TABLE seat IS '좌석';
COMMENT ON COLUMN seat.seat_id IS '좌석 ID';
COMMENT ON COLUMN seat.room_layout_id IS '배치 버전 ID';
COMMENT ON COLUMN seat.label IS '표시명';
COMMENT ON COLUMN seat.pos_x_m IS 'X 좌표(m)';
COMMENT ON COLUMN seat.pos_y_m IS 'Y 좌표(m)';
COMMENT ON COLUMN seat.row_no IS '행 번호';
COMMENT ON COLUMN seat.col_no IS '열 번호';

COMMENT ON TABLE zone IS '구역';
COMMENT ON COLUMN zone.zone_id IS '구역 ID';
COMMENT ON COLUMN zone.room_layout_id IS '배치 버전 ID';
COMMENT ON COLUMN zone.zone_type IS '구역 유형';
COMMENT ON COLUMN zone.label IS '표시명';
COMMENT ON COLUMN zone.polygon_json IS '경계 좌표';

COMMENT ON TABLE sensor_node IS '수신 노드';
COMMENT ON COLUMN sensor_node.sensor_node_id IS '수신 노드 ID';
COMMENT ON COLUMN sensor_node.node_uid IS '노드 고유 ID';
COMMENT ON COLUMN sensor_node.model IS '모델';
COMMENT ON COLUMN sensor_node.firmware_version IS '펌웨어 버전';
COMMENT ON COLUMN sensor_node.boot_id IS '부팅 ID';
COMMENT ON COLUMN sensor_node.capability_json IS '지원 기능';
COMMENT ON COLUMN sensor_node.status IS '상태';
COMMENT ON COLUMN sensor_node.last_seen_at IS '마지막 수신 일시';

COMMENT ON TABLE sensor_placement IS '센서 설치 위치';
COMMENT ON COLUMN sensor_placement.sensor_placement_id IS '센서 설치 ID';
COMMENT ON COLUMN sensor_placement.room_layout_id IS '배치 버전 ID';
COMMENT ON COLUMN sensor_placement.sensor_node_id IS '수신 노드 ID';
COMMENT ON COLUMN sensor_placement.anchor_no IS '수신점 번호';
COMMENT ON COLUMN sensor_placement.pos_x_m IS 'X 좌표(m)';
COMMENT ON COLUMN sensor_placement.pos_y_m IS 'Y 좌표(m)';
COMMENT ON COLUMN sensor_placement.height_m IS '설치 높이(m)';

COMMENT ON TABLE exam IS '시험';
COMMENT ON COLUMN exam.exam_id IS '시험 ID';
COMMENT ON COLUMN exam.organization_id IS '소속기관 ID';
COMMENT ON COLUMN exam.name IS '시험명';
COMMENT ON COLUMN exam.exam_date IS '시험일';
COMMENT ON COLUMN exam.scheduled_start IS '예정 시작 일시';
COMMENT ON COLUMN exam.scheduled_end IS '예정 종료 일시';
COMMENT ON COLUMN exam.status IS '상태';
COMMENT ON COLUMN exam.created_by IS '생성자';
COMMENT ON COLUMN exam.created_at IS '생성 일시';

COMMENT ON TABLE exam_room_session IS '시험 고사실 세션';
COMMENT ON COLUMN exam_room_session.session_id IS '세션 ID';
COMMENT ON COLUMN exam_room_session.exam_id IS '시험 ID';
COMMENT ON COLUMN exam_room_session.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN exam_room_session.room_layout_id IS '배치 버전 ID';
COMMENT ON COLUMN exam_room_session.proctor_display_name IS '감독관 표시명';
COMMENT ON COLUMN exam_room_session.proctor_extension IS '감독관 내선';
COMMENT ON COLUMN exam_room_session.proctor_radio_channel IS '감독관 무전 채널';
COMMENT ON COLUMN exam_room_session.readiness_status IS '준비 상태';
COMMENT ON COLUMN exam_room_session.detection_started_at IS '탐지 시작 일시';
COMMENT ON COLUMN exam_room_session.detection_ended_at IS '탐지 종료 일시';

COMMENT ON TABLE baseline IS '기준선 측정';
COMMENT ON COLUMN baseline.baseline_id IS '기준선 ID';
COMMENT ON COLUMN baseline.session_id IS '세션 ID';
COMMENT ON COLUMN baseline.baseline_type IS '기준선 유형';
COMMENT ON COLUMN baseline.measured_from IS '측정 시작 일시';
COMMENT ON COLUMN baseline.measured_to IS '측정 종료 일시';
COMMENT ON COLUMN baseline.anchor_count IS '참여 수신점 수';
COMMENT ON COLUMN baseline.capture_config IS '수집 설정 버전';
COMMENT ON COLUMN baseline.observation_count IS '관측 수';
COMMENT ON COLUMN baseline.status IS '상태';
COMMENT ON COLUMN baseline.approved_by IS '승인자';
COMMENT ON COLUMN baseline.approved_at IS '승인 일시';

COMMENT ON TABLE baseline_signal IS '기준선 신규 신호';
COMMENT ON COLUMN baseline_signal.baseline_signal_id IS '기준선 신호 ID';
COMMENT ON COLUMN baseline_signal.baseline_id IS '기준선 ID';
COMMENT ON COLUMN baseline_signal.short_identifier IS '단기 식별자';
COMMENT ON COLUMN baseline_signal.signal_type IS '신호 유형';
COMMENT ON COLUMN baseline_signal.rssi_avg IS '평균 RSSI';
COMMENT ON COLUMN baseline_signal.observed_count IS '관측 횟수';
COMMENT ON COLUMN baseline_signal.review_status IS '검토 상태';

COMMENT ON TABLE allowed_device IS '허용 기기';
COMMENT ON COLUMN allowed_device.allowed_device_id IS '허용 기기 ID';
COMMENT ON COLUMN allowed_device.exam_id IS '시험 ID';
COMMENT ON COLUMN allowed_device.short_identifier IS '단기 식별자';
COMMENT ON COLUMN allowed_device.label IS '표시명';
COMMENT ON COLUMN allowed_device.reason IS '사유';
COMMENT ON COLUMN allowed_device.valid_from IS '유효 시작 일시';
COMMENT ON COLUMN allowed_device.valid_to IS '유효 종료 일시';
COMMENT ON COLUMN allowed_device.registered_by IS '등록자';
COMMENT ON COLUMN allowed_device.registered_at IS '등록 일시';
COMMENT ON COLUMN allowed_device.revoked_at IS '해제 일시';

COMMENT ON TABLE observation IS '무선 관측';
COMMENT ON COLUMN observation.observation_id IS '관측 ID';
COMMENT ON COLUMN observation.session_id IS '세션 ID';
COMMENT ON COLUMN observation.sensor_node_id IS '수신 노드 ID';
COMMENT ON COLUMN observation.message_id IS '메시지 ID';
COMMENT ON COLUMN observation.signal_type IS '신호 유형';
COMMENT ON COLUMN observation.short_identifier IS '단기 식별자';
COMMENT ON COLUMN observation.observed_at IS '노드 관측 일시';
COMMENT ON COLUMN observation.received_at IS '서버 수신 일시';
COMMENT ON COLUMN observation.rssi IS 'RSSI';
COMMENT ON COLUMN observation.band IS '주파수 대역';
COMMENT ON COLUMN observation.channel IS '채널';
COMMENT ON COLUMN observation.boot_id IS '부팅 ID';

COMMENT ON TABLE device_track IS '추정 기기 묶음';
COMMENT ON COLUMN device_track.device_track_id IS '추정 기기 묶음 ID';
COMMENT ON COLUMN device_track.session_id IS '세션 ID';
COMMENT ON COLUMN device_track.first_seen_at IS '최초 관측 일시';
COMMENT ON COLUMN device_track.last_seen_at IS '마지막 수신 일시';
COMMENT ON COLUMN device_track.grouping_reason IS '묶음 근거';
COMMENT ON COLUMN device_track.confidence IS '신뢰도 점수';

COMMENT ON TABLE location_model IS '위치 추정 모델';
COMMENT ON COLUMN location_model.location_model_id IS '위치 모델 ID';
COMMENT ON COLUMN location_model.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN location_model.room_layout_id IS '배치 버전 ID';
COMMENT ON COLUMN location_model.version IS '버전';
COMMENT ON COLUMN location_model.algorithm IS '알고리즘';
COMMENT ON COLUMN location_model.trained_at IS '학습 일시';

COMMENT ON TABLE analysis_window IS '분석 시간 창';
COMMENT ON COLUMN analysis_window.analysis_window_id IS '분석 창 ID';
COMMENT ON COLUMN analysis_window.session_id IS '세션 ID';
COMMENT ON COLUMN analysis_window.device_track_id IS '추정 기기 묶음 ID';
COMMENT ON COLUMN analysis_window.location_model_id IS '위치 모델 ID';
COMMENT ON COLUMN analysis_window.window_from IS '분석 창 시작';
COMMENT ON COLUMN analysis_window.window_to IS '분석 창 종료';
COMMENT ON COLUMN analysis_window.anchor_used IS '참여 수신점 수';
COMMENT ON COLUMN analysis_window.anchor_missing IS '누락 수신점 수';
COMMENT ON COLUMN analysis_window.quality IS '품질';
COMMENT ON COLUMN analysis_window.unresolved_reason IS '미추정 사유';

COMMENT ON TABLE position_candidate IS '위치 후보';
COMMENT ON COLUMN position_candidate.position_candidate_id IS '위치 후보 ID';
COMMENT ON COLUMN position_candidate.analysis_window_id IS '분석 창 ID';
COMMENT ON COLUMN position_candidate.rank_no IS '순위';
COMMENT ON COLUMN position_candidate.seat_id IS '좌석 ID';
COMMENT ON COLUMN position_candidate.zone_id IS '구역 ID';
COMMENT ON COLUMN position_candidate.score IS '점수';

COMMENT ON TABLE detection_event IS '탐지 사건';
COMMENT ON COLUMN detection_event.detection_event_id IS '탐지 사건 ID';
COMMENT ON COLUMN detection_event.session_id IS '세션 ID';
COMMENT ON COLUMN detection_event.device_track_id IS '추정 기기 묶음 ID';
COMMENT ON COLUMN detection_event.severity IS '등급';
COMMENT ON COLUMN detection_event.rule_version IS '판정 규칙 버전';
COMMENT ON COLUMN detection_event.first_observed_at IS '최초 관측 일시';
COMMENT ON COLUMN detection_event.last_observed_at IS '최종 관측 일시';
COMMENT ON COLUMN detection_event.status IS '상태';
COMMENT ON COLUMN detection_event.field_result IS '현장 확인 결과';

COMMENT ON TABLE event_evidence IS '사건 근거';
COMMENT ON COLUMN event_evidence.event_evidence_id IS '사건 근거 ID';
COMMENT ON COLUMN event_evidence.detection_event_id IS '탐지 사건 ID';
COMMENT ON COLUMN event_evidence.analysis_window_id IS '분석 창 ID';

COMMENT ON TABLE event_action IS '조치 이력';
COMMENT ON COLUMN event_action.event_action_id IS '조치 ID';
COMMENT ON COLUMN event_action.detection_event_id IS '탐지 사건 ID';
COMMENT ON COLUMN event_action.action_type IS '조치 유형';
COMMENT ON COLUMN event_action.actor_id IS '행위자';
COMMENT ON COLUMN event_action.acted_at IS '조치 일시';
COMMENT ON COLUMN event_action.relay_channel IS '전달 수단';
COMMENT ON COLUMN event_action.result_value IS '결과 값';
COMMENT ON COLUMN event_action.reason IS '사유';
COMMENT ON COLUMN event_action.memo IS '메모';

COMMENT ON TABLE sensor_fault IS '센서 장애';
COMMENT ON COLUMN sensor_fault.sensor_fault_id IS '센서 장애 ID';
COMMENT ON COLUMN sensor_fault.session_id IS '세션 ID';
COMMENT ON COLUMN sensor_fault.sensor_node_id IS '수신 노드 ID';
COMMENT ON COLUMN sensor_fault.fault_type IS '장애 유형';
COMMENT ON COLUMN sensor_fault.started_at IS '발생 일시';
COMMENT ON COLUMN sensor_fault.recovered_at IS '복구 일시';
COMMENT ON COLUMN sensor_fault.acknowledged_by IS '확인자';
COMMENT ON COLUMN sensor_fault.acknowledged_at IS '확인 일시';

COMMENT ON TABLE exam_report IS '종료 요약 리포트';
COMMENT ON COLUMN exam_report.exam_report_id IS '리포트 ID';
COMMENT ON COLUMN exam_report.session_id IS '세션 ID';
COMMENT ON COLUMN exam_report.revision_no IS '개정 번호';
COMMENT ON COLUMN exam_report.closed_at IS '종료 일시';
COMMENT ON COLUMN exam_report.event_total IS '전체 사건 수';
COMMENT ON COLUMN exam_report.event_confirmed IS '확인 사건 수';
COMMENT ON COLUMN exam_report.event_cleared IS '오탐 사건 수';
COMMENT ON COLUMN exam_report.event_unhandled IS '미처리 사건 수';
COMMENT ON COLUMN exam_report.fault_total IS '센서 장애 수';
COMMENT ON COLUMN exam_report.condition_json IS '측정 조건';
COMMENT ON COLUMN exam_report.generated_at IS '생성 일시';
