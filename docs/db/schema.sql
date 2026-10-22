-- Signull 고사실 무선 신호 탐지 시스템 - 데이터 모델
-- 근거: 요구사항 명세서 v0.9 (2026-10-20)
-- DB: PostgreSQL. ERD Cloud 의 DDL Import 에 이 파일을 그대로 붙여넣는다.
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
    organization_id   BIGSERIAL    PRIMARY KEY,
    name              VARCHAR(100) NOT NULL,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 사용자. FR-A01~A06
CREATE TABLE app_user (
    user_id           BIGSERIAL    PRIMARY KEY,
    organization_id   BIGINT       NOT NULL,
    login_id          VARCHAR(50)  NOT NULL UNIQUE,  -- FR-A01 아이디 중복 검사
    password_hash     VARCHAR(255) NOT NULL,         -- NFR-02 해시로만 저장
    name              VARCHAR(50)  NOT NULL,
    email             VARCHAR(255) NOT NULL,
    role              VARCHAR(20)  NOT NULL,         -- ADMIN(감독관) | OPERATOR(본부 운영자)
    approval_status   VARCHAR(20)  NOT NULL,         -- PENDING | APPROVED | REJECTED  (D01 미결정)
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT fk_user_org FOREIGN KEY (organization_id) REFERENCES organization (organization_id)
);

-- ============================================================
-- 2. 고사실과 배치 (재사용 마스터 + 버전)
-- ============================================================

-- 고사실 마스터. FR-C01 다른 시험에서 재사용한다.
CREATE TABLE exam_room (
    exam_room_id      BIGSERIAL    PRIMARY KEY,
    organization_id   BIGINT       NOT NULL,
    name              VARCHAR(100) NOT NULL,
    width_m           NUMERIC(6,2) NOT NULL,  -- FR-C01 치수 단위는 m 로 통일
    depth_m           NUMERIC(6,2) NOT NULL,
    heading_deg       NUMERIC(5,2),           -- 고사실 방향
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT fk_room_org FOREIGN KEY (organization_id) REFERENCES organization (organization_id)
);

-- 고사실 사진. FR-C02~C04
CREATE TABLE room_photo (
    room_photo_id     BIGSERIAL    PRIMARY KEY,
    exam_room_id      BIGINT       NOT NULL,
    shot_type         VARCHAR(30)  NOT NULL,  -- 촬영 구분 (D03 구도 미결정)
    file_key          VARCHAR(500) NOT NULL,
    content_type      VARCHAR(50)  NOT NULL,  -- NFR-10 JPEG / PNG
    byte_size         BIGINT       NOT NULL,  -- NFR-10 사진당 15MB 이하
    analysis_status   VARCHAR(20)  NOT NULL,  -- FR-C04 PENDING | RUNNING | SUCCEEDED | FAILED
    failure_reason    TEXT,                   -- FR-C04 실패 사유를 보고 재등록
    uploaded_by       BIGINT       NOT NULL,
    uploaded_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT fk_photo_room FOREIGN KEY (exam_room_id) REFERENCES exam_room (exam_room_id),
    CONSTRAINT fk_photo_user FOREIGN KEY (uploaded_by)  REFERENCES app_user (user_id)
);

-- 좌석 배치 버전. FR-C10 저장 시 버전 생성 / FR-B05 시험이 이 버전을 고정 참조한다.
CREATE TABLE room_layout (
    room_layout_id    BIGSERIAL    PRIMARY KEY,
    exam_room_id      BIGINT       NOT NULL,
    version_no        INTEGER      NOT NULL,
    status            VARCHAR(20)  NOT NULL,  -- EDITING | REVIEWED | SAVED  (명세 2.4 배치 흐름)
    source            VARCHAR(20)  NOT NULL,  -- PHOTO(자동 초안) | MANUAL
    created_by        BIGINT       NOT NULL,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT fk_layout_room FOREIGN KEY (exam_room_id) REFERENCES exam_room (exam_room_id),
    CONSTRAINT fk_layout_user FOREIGN KEY (created_by)   REFERENCES app_user (user_id),
    CONSTRAINT uq_layout_version UNIQUE (exam_room_id, version_no)
);

-- 좌석. FR-C06~C09. 좌표는 고사실 기준 실측 m.
CREATE TABLE seat (
    seat_id           BIGSERIAL    PRIMARY KEY,
    room_layout_id    BIGINT       NOT NULL,
    label             VARCHAR(30)  NOT NULL,  -- FR-C07 표시명. 배치 안에서 중복 불가
    pos_x_m           NUMERIC(6,2) NOT NULL,
    pos_y_m           NUMERIC(6,2) NOT NULL,
    row_no            INTEGER,                -- FR-C06 행 열 입력으로 생성한 경우
    col_no            INTEGER,
    CONSTRAINT fk_seat_layout FOREIGN KEY (room_layout_id) REFERENCES room_layout (room_layout_id),
    CONSTRAINT uq_seat_label UNIQUE (room_layout_id, label)
);

-- 구역. FR-C11 수거함 구역과 감독관 위치.
CREATE TABLE zone (
    zone_id           BIGSERIAL    PRIMARY KEY,
    room_layout_id    BIGINT       NOT NULL,
    zone_type         VARCHAR(20)  NOT NULL,  -- COLLECTION_BOX(수거함) | PROCTOR(감독관)
    label             VARCHAR(50),
    polygon_json      TEXT         NOT NULL,  -- 경계 좌표 목록
    CONSTRAINT fk_zone_layout FOREIGN KEY (room_layout_id) REFERENCES room_layout (room_layout_id)
);

-- ============================================================
-- 3. 센서 (물리 노드 + 배치 버전별 설치 위치)
-- ============================================================

-- 수신 노드. FR-D01. 물리 장비라 고사실 배치와 수명이 다르다.
CREATE TABLE sensor_node (
    sensor_node_id    BIGSERIAL    PRIMARY KEY,
    node_uid          VARCHAR(100) NOT NULL UNIQUE,  -- FR-D01 미등록 노드 데이터는 사건을 만들지 않는다
    model             VARCHAR(30)  NOT NULL,         -- ESP32_C3 | ESP32_C5
    firmware_version  VARCHAR(50),                   -- NFR-15 재현성
    boot_id           VARCHAR(100),                  -- FR-J01 재부팅 구분
    capability_json   TEXT,                          -- FR-D06 지원 대역 채널
    status            VARCHAR(20)  NOT NULL,         -- ONLINE | DELAYED | OFFLINE  (NFR-05)
    last_seen_at      TIMESTAMPTZ                    -- FR-D04 마지막 수신 시각
);

-- 센서 설치 위치. FR-D02 / FR-D03.
-- 배치 버전에 속한다. 배치가 바뀌면 새 행이 생기고 기존 기준선은 재측정 대상이 된다 (FR-C12).
CREATE TABLE sensor_placement (
    sensor_placement_id  BIGSERIAL    PRIMARY KEY,
    room_layout_id       BIGINT       NOT NULL,
    sensor_node_id       BIGINT       NOT NULL,
    anchor_no            INTEGER      NOT NULL,  -- 수신점 번호 (1실 4점 우선 검증, D06)
    pos_x_m              NUMERIC(6,2) NOT NULL,
    pos_y_m              NUMERIC(6,2) NOT NULL,
    height_m             NUMERIC(5,2) NOT NULL,  -- FR-D03 설치 높이
    CONSTRAINT fk_place_layout FOREIGN KEY (room_layout_id) REFERENCES room_layout (room_layout_id),
    CONSTRAINT fk_place_node   FOREIGN KEY (sensor_node_id) REFERENCES sensor_node (sensor_node_id),
    CONSTRAINT uq_place_anchor UNIQUE (room_layout_id, anchor_no)  -- FR-D02 중복 배정 검증
);

-- ============================================================
-- 4. 시험과 탐지 세션
-- ============================================================

-- 시험. FR-B01 / FR-B02
CREATE TABLE exam (
    exam_id           BIGSERIAL    PRIMARY KEY,
    organization_id   BIGINT       NOT NULL,
    name              VARCHAR(200) NOT NULL,
    exam_date         DATE         NOT NULL,
    scheduled_start   TIMESTAMPTZ  NOT NULL,
    scheduled_end     TIMESTAMPTZ  NOT NULL,  -- FR-B02 역전된 시간 거부
    status            VARCHAR(20)  NOT NULL,  -- PREPARING | RUNNING | CLOSED  (명세 2.4)
    created_by        BIGINT       NOT NULL,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT fk_exam_org  FOREIGN KEY (organization_id) REFERENCES organization (organization_id),
    CONSTRAINT fk_exam_user FOREIGN KEY (created_by)      REFERENCES app_user (user_id)
);

-- 시험 x 고사실. 탐지 세션이기도 하다 (FR-B07 은 시험 고사실 단위로 탐지를 시작한다).
-- FR-B05 가 요구하는 "시험별 고정" 이 여기서 일어난다. room_layout_id 를 박아두면
-- 공용 배치를 나중에 고쳐도 진행 중 시험과 과거 리포트의 좌표가 바뀌지 않는다.
CREATE TABLE exam_room_session (
    session_id             BIGSERIAL    PRIMARY KEY,
    exam_id                BIGINT       NOT NULL,
    exam_room_id           BIGINT       NOT NULL,
    room_layout_id         BIGINT       NOT NULL,  -- 고정된 배치 버전
    proctor_display_name   VARCHAR(50),            -- FR-B03 감독관 연락 정보
    proctor_extension      VARCHAR(30),
    proctor_radio_channel  VARCHAR(30),
    readiness_status       VARCHAR(20)  NOT NULL,  -- FR-B04 / FR-B06 준비 현황
    detection_started_at   TIMESTAMPTZ,            -- FR-B07 실제 시작 시각
    detection_ended_at     TIMESTAMPTZ,            -- FR-B08 종료 시각
    CONSTRAINT fk_sess_exam   FOREIGN KEY (exam_id)        REFERENCES exam (exam_id),
    CONSTRAINT fk_sess_room   FOREIGN KEY (exam_room_id)   REFERENCES exam_room (exam_room_id),
    CONSTRAINT fk_sess_layout FOREIGN KEY (room_layout_id) REFERENCES room_layout (room_layout_id),
    CONSTRAINT uq_sess UNIQUE (exam_id, exam_room_id)  -- FR-B07 중복 요청으로 활성 세션이 늘지 않는다
);

-- ============================================================
-- 5. 기준선과 예외
-- ============================================================

-- 기준선 측정. FR-E01 / FR-E02. 빈 고사실과 입실 수거 후를 유형으로 구분한다.
CREATE TABLE baseline (
    baseline_id        BIGSERIAL    PRIMARY KEY,
    session_id         BIGINT       NOT NULL,
    baseline_type      VARCHAR(20)  NOT NULL,  -- EMPTY_ROOM | AFTER_ENTRY
    measured_from      TIMESTAMPTZ  NOT NULL,  -- FR-E01 측정 기간
    measured_to        TIMESTAMPTZ  NOT NULL,
    anchor_count       INTEGER      NOT NULL,  -- 참여 수신점 수
    capture_config     TEXT,                   -- 설정 버전. FR-E08 유효성 검사의 비교 대상
    observation_count  INTEGER      NOT NULL,
    status             VARCHAR(20)  NOT NULL,  -- MEASURING | REVIEW_NEEDED | APPROVED | INVALID
    approved_by        BIGINT,                 -- FR-E07 측정 완료와 운영 승인은 다른 일이다
    approved_at        TIMESTAMPTZ,
    CONSTRAINT fk_base_sess FOREIGN KEY (session_id)  REFERENCES exam_room_session (session_id),
    CONSTRAINT fk_base_user FOREIGN KEY (approved_by) REFERENCES app_user (user_id)
);

-- 기준선 대비 신규 관측 신호. FR-E03 후보별 근거와 후속 조치를 연결한다.
CREATE TABLE baseline_signal (
    baseline_signal_id  BIGSERIAL    PRIMARY KEY,
    baseline_id         BIGINT       NOT NULL,
    short_identifier    VARCHAR(100) NOT NULL,  -- NFR-03 시험별 단기 식별자. 원문 MAC 을 그대로 두지 않는다
    signal_type         VARCHAR(20)  NOT NULL,  -- BLE_ADV | WIFI_MGMT
    rssi_avg            NUMERIC(5,1),           -- 결측 허용
    observed_count      INTEGER      NOT NULL,
    review_status       VARCHAR(20)  NOT NULL,  -- PENDING | ALLOWED | KEPT_AS_SUSPECT
    CONSTRAINT fk_bsig_base FOREIGN KEY (baseline_id) REFERENCES baseline (baseline_id)
);

-- 허용 기기. FR-E04.
-- 한 시험의 허용이 다른 시험에 자동 승계되지 않아야 해서 exam_id 에 매단다.
CREATE TABLE allowed_device (
    allowed_device_id  BIGSERIAL    PRIMARY KEY,
    exam_id            BIGINT       NOT NULL,
    short_identifier   VARCHAR(100) NOT NULL,
    label              VARCHAR(100),            -- 공유기, 운영 장비 등
    reason             TEXT         NOT NULL,   -- FR-E04 사유
    valid_from         TIMESTAMPTZ  NOT NULL,
    valid_to           TIMESTAMPTZ,
    registered_by      BIGINT       NOT NULL,   -- FR-E04 행위자
    registered_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    revoked_at         TIMESTAMPTZ,             -- FR-E06 해제해도 과거 판단 근거는 보존한다
    CONSTRAINT fk_allow_exam FOREIGN KEY (exam_id)       REFERENCES exam (exam_id),
    CONSTRAINT fk_allow_user FOREIGN KEY (registered_by) REFERENCES app_user (user_id)
);

-- ============================================================
-- 6. 무선 관측과 분석
-- ============================================================

-- 원시 관측. FR-F01~F03. 가장 많이 쌓이는 테이블.
-- FR-F03: 시각 RSSI 채널 단기 식별자만 둔다. 통신 내용은 저장하지 않는다.
CREATE TABLE observation (
    observation_id     BIGSERIAL    PRIMARY KEY,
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
    boot_id            VARCHAR(100),           -- FR-J01 노드 재부팅 구분
    CONSTRAINT fk_obs_sess FOREIGN KEY (session_id)     REFERENCES exam_room_session (session_id),
    CONSTRAINT fk_obs_node FOREIGN KEY (sensor_node_id) REFERENCES sensor_node (sensor_node_id),
    CONSTRAINT uq_obs_msg UNIQUE (sensor_node_id, message_id)
);

-- 추정 기기 묶음. FR-F05 랜덤 MAC 변경 전후를 묶는다.
-- 조건부 기능이라 observation 은 이것 없이도 성립한다.
CREATE TABLE device_track (
    device_track_id    BIGSERIAL    PRIMARY KEY,
    session_id         BIGINT       NOT NULL,
    first_seen_at      TIMESTAMPTZ  NOT NULL,
    last_seen_at       TIMESTAMPTZ  NOT NULL,
    grouping_reason    TEXT,                   -- FR-F05 추정 근거
    confidence         NUMERIC(4,3),           -- FR-G04 검증된 확률이 아니면 점수로만 쓴다
    CONSTRAINT fk_track_sess FOREIGN KEY (session_id) REFERENCES exam_room_session (session_id)
);

-- 위치 추정 모델. FR-G02 당시 모델 보정 버전이 사건에 남아야 한다 (NFR-15).
CREATE TABLE location_model (
    location_model_id  BIGSERIAL    PRIMARY KEY,
    exam_room_id       BIGINT       NOT NULL,
    room_layout_id     BIGINT       NOT NULL,  -- 배치가 바뀌면 호환되지 않는다
    version            VARCHAR(50)  NOT NULL,
    algorithm          VARCHAR(50)  NOT NULL,
    trained_at         TIMESTAMPTZ  NOT NULL,
    CONSTRAINT fk_model_room   FOREIGN KEY (exam_room_id)   REFERENCES exam_room (exam_room_id),
    CONSTRAINT fk_model_layout FOREIGN KEY (room_layout_id) REFERENCES room_layout (room_layout_id)
);

-- 분석 시간 창. FR-F04 다중 센서 관측을 제한된 창으로 묶은 결과.
CREATE TABLE analysis_window (
    analysis_window_id  BIGSERIAL   PRIMARY KEY,
    session_id          BIGINT      NOT NULL,
    device_track_id     BIGINT,                 -- 묶이지 않았으면 NULL
    location_model_id   BIGINT,                 -- 위치 계산을 못 했으면 NULL
    window_from         TIMESTAMPTZ NOT NULL,
    window_to           TIMESTAMPTZ NOT NULL,
    anchor_used         INTEGER     NOT NULL,   -- 참여 수신점 수
    anchor_missing      INTEGER     NOT NULL,   -- FR-F04 누락 수신점
    quality             VARCHAR(20) NOT NULL,   -- OK | DEGRADED | INSUFFICIENT  (FR-D08 / FR-G08)
    unresolved_reason   VARCHAR(50),            -- FR-G08 미추정 사유
    CONSTRAINT fk_win_sess  FOREIGN KEY (session_id)        REFERENCES exam_room_session (session_id),
    CONSTRAINT fk_win_track FOREIGN KEY (device_track_id)   REFERENCES device_track (device_track_id),
    CONSTRAINT fk_win_model FOREIGN KEY (location_model_id) REFERENCES location_model (location_model_id)
);

-- 위치 후보. FR-G03 구역 또는 복수 좌석 후보.
-- 행이 하나도 없으면 그 분석 창은 "위치 미확인" 이다. 임의 좌석을 만들지 않는다.
CREATE TABLE position_candidate (
    position_candidate_id  BIGSERIAL    PRIMARY KEY,
    analysis_window_id     BIGINT       NOT NULL,
    rank_no                INTEGER      NOT NULL,
    seat_id                BIGINT,                 -- 좌석 수준 미달이면 NULL
    zone_id                BIGINT,                 -- 구역 단위 후보
    score                  NUMERIC(6,4) NOT NULL,  -- FR-G04 보정 안 된 점수. 확률로 표시 금지
    CONSTRAINT fk_cand_win  FOREIGN KEY (analysis_window_id) REFERENCES analysis_window (analysis_window_id),
    CONSTRAINT fk_cand_seat FOREIGN KEY (seat_id)            REFERENCES seat (seat_id),
    CONSTRAINT fk_cand_zone FOREIGN KEY (zone_id)            REFERENCES zone (zone_id),
    CONSTRAINT uq_cand_rank UNIQUE (analysis_window_id, rank_no),
    CONSTRAINT ck_cand_target CHECK (seat_id IS NOT NULL OR zone_id IS NOT NULL)
);

-- ============================================================
-- 7. 탐지 사건과 조치
-- ============================================================

-- 탐지 사건. FR-F07 / FR-F09.
-- 지속 신호는 새 사건을 만들지 않고 last_observed_at 을 갱신한다.
CREATE TABLE detection_event (
    detection_event_id  BIGSERIAL   PRIMARY KEY,
    session_id          BIGINT      NOT NULL,
    device_track_id     BIGINT,
    severity            VARCHAR(20) NOT NULL,  -- D04 미결정. 3단계 또는 4단계
    rule_version        VARCHAR(50) NOT NULL,  -- FR-F07 같은 입력 규칙이면 같은 결과
    first_observed_at   TIMESTAMPTZ NOT NULL,
    last_observed_at    TIMESTAMPTZ NOT NULL,  -- FR-F09 지속 관측 시 갱신
    status              VARCHAR(20) NOT NULL,  -- NEW | ACKNOWLEDGED | RELAYED | RESOLVED
    field_result        VARCHAR(20),           -- UNHANDLED | CONFIRMED | CLEARED. 사람의 판단만 들어간다
    CONSTRAINT fk_evt_sess  FOREIGN KEY (session_id)      REFERENCES exam_room_session (session_id),
    CONSTRAINT fk_evt_track FOREIGN KEY (device_track_id) REFERENCES device_track (device_track_id)
);

-- 사건의 근거. FR-E03 / FR-F09 "후보별 관측 근거" 를 사건에 연결한다.
CREATE TABLE event_evidence (
    event_evidence_id   BIGSERIAL PRIMARY KEY,
    detection_event_id  BIGINT    NOT NULL,
    analysis_window_id  BIGINT    NOT NULL,
    CONSTRAINT fk_ev_evt FOREIGN KEY (detection_event_id) REFERENCES detection_event (detection_event_id),
    CONSTRAINT fk_ev_win FOREIGN KEY (analysis_window_id) REFERENCES analysis_window (analysis_window_id),
    CONSTRAINT uq_ev UNIQUE (detection_event_id, analysis_window_id)
);

-- 조치 이력. FR-H03 / FR-H05 / FR-H06 / FR-H07 / FR-H08.
-- 알림 확인, 전달, 결과 입력, 정정은 서로 다른 행위라 행을 따로 쌓는다.
-- 정정도 기존 행을 지우지 않고 CORRECTION 행을 추가한다 (FR-H08 변경 이력).
CREATE TABLE event_action (
    event_action_id     BIGSERIAL   PRIMARY KEY,
    detection_event_id  BIGINT      NOT NULL,
    action_type         VARCHAR(20) NOT NULL,  -- ACKNOWLEDGE | RELAY | FIELD_RESULT | CORRECTION | NOTE
    actor_id            BIGINT      NOT NULL,  -- 행위자
    acted_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    relay_channel       VARCHAR(20),           -- FR-H05 PHONE | EXTENSION | RADIO
    result_value        VARCHAR(20),           -- FIELD_RESULT 일 때의 값
    reason              TEXT,                  -- FR-H08 정정 사유
    memo                TEXT,                  -- FR-H07 현장 조치 메모
    CONSTRAINT fk_act_evt  FOREIGN KEY (detection_event_id) REFERENCES detection_event (detection_event_id),
    CONSTRAINT fk_act_user FOREIGN KEY (actor_id)           REFERENCES app_user (user_id)
);

-- 센서 장애. FR-D05 / FR-H09.
-- detection_event 와 분리해서 탐지 의심 건수와 오탐 통계에 섞이지 않게 한다.
CREATE TABLE sensor_fault (
    sensor_fault_id   BIGSERIAL   PRIMARY KEY,
    session_id        BIGINT      NOT NULL,
    sensor_node_id    BIGINT      NOT NULL,
    fault_type        VARCHAR(30) NOT NULL,  -- OFFLINE | DELAYED | CAPTURE_STOPPED
    started_at        TIMESTAMPTZ NOT NULL,
    recovered_at      TIMESTAMPTZ,
    acknowledged_by   BIGINT,
    acknowledged_at   TIMESTAMPTZ,
    CONSTRAINT fk_fault_sess FOREIGN KEY (session_id)      REFERENCES exam_room_session (session_id),
    CONSTRAINT fk_fault_node FOREIGN KEY (sensor_node_id)  REFERENCES sensor_node (sensor_node_id),
    CONSTRAINT fk_fault_user FOREIGN KEY (acknowledged_by) REFERENCES app_user (user_id)
);

-- ============================================================
-- 8. 리포트와 감사
-- ============================================================

-- 종료 요약. FR-I01 / FR-I07.
-- 종료 당시 요약과 이후 보완을 구분해야 해서 revision_no 를 둔다. 덮어쓰지 않는다.
CREATE TABLE exam_report (
    exam_report_id    BIGSERIAL   PRIMARY KEY,
    session_id        BIGINT      NOT NULL,
    revision_no       INTEGER     NOT NULL,  -- 1 = 종료 당시. 이후 보완마다 증가
    closed_at         TIMESTAMPTZ NOT NULL,
    event_total       INTEGER     NOT NULL,  -- FR-I01 확인 + 오탐 + 미처리 = 전체
    event_confirmed   INTEGER     NOT NULL,
    event_cleared     INTEGER     NOT NULL,
    event_unhandled   INTEGER     NOT NULL,
    fault_total       INTEGER     NOT NULL,  -- 센서 장애는 별도 집계
    condition_json    TEXT,                  -- FR-I04 기준선 배치 모델 규칙 버전
    generated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT fk_rep_sess FOREIGN KEY (session_id) REFERENCES exam_room_session (session_id),
    CONSTRAINT uq_rep UNIQUE (session_id, revision_no)
);

-- 감사 추적. NFR-09 시작 종료 권한 설정 예외 결과 정정을 남긴다.
CREATE TABLE audit_log (
    audit_log_id   BIGSERIAL    PRIMARY KEY,
    actor_id       BIGINT,
    action         VARCHAR(50)  NOT NULL,
    entity_type    VARCHAR(50)  NOT NULL,
    entity_id      BIGINT,
    reason         TEXT,
    detail_json    TEXT,
    occurred_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT fk_audit_user FOREIGN KEY (actor_id) REFERENCES app_user (user_id)
);
