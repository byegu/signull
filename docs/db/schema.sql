-- 생성 파일: 직접 실행하지 말고 애플리케이션의 Flyway로 적용합니다.
-- python docs/db/generate.py

-- Signull MVP v0.2: 빈 PostgreSQL DB 전용 초기 스키마.
-- 적용된 migration은 수정하지 않고 다음 V 파일을 추가합니다.

CREATE TABLE organization (
    organization_id BIGSERIAL NOT NULL,
    name VARCHAR(100) NOT NULL,
    login_id VARCHAR(100) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE exam (
    exam_id BIGSERIAL NOT NULL,
    organization_id BIGINT NOT NULL,
    name VARCHAR(150) NOT NULL,
    exam_date DATE NOT NULL,
    status VARCHAR(20) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE exam_period (
    period_id BIGSERIAL NOT NULL,
    exam_id BIGINT NOT NULL,
    period_no INTEGER NOT NULL,
    name VARCHAR(100) NOT NULL,
    scheduled_start TIMESTAMPTZ NOT NULL,
    scheduled_end TIMESTAMPTZ NOT NULL,
    status VARCHAR(20) NOT NULL
);

CREATE TABLE exam_room (
    exam_room_id BIGSERIAL NOT NULL,
    organization_id BIGINT NOT NULL,
    name VARCHAR(100) NOT NULL,
    layout_json JSONB NOT NULL,
    layout_version INTEGER NOT NULL DEFAULT 0,
    layout_confirmed BOOLEAN NOT NULL DEFAULT false,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE room_scan (
    scan_id BIGSERIAL NOT NULL,
    exam_room_id BIGINT NOT NULL,
    file_key VARCHAR(500) NOT NULL,
    status VARCHAR(20) NOT NULL,
    base_layout_version INTEGER NOT NULL,
    result_json JSONB,
    error_code VARCHAR(60),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);

CREATE TABLE exam_room_session (
    session_id BIGSERIAL NOT NULL,
    period_id BIGINT NOT NULL,
    exam_room_id BIGINT NOT NULL,
    state VARCHAR(20) NOT NULL,
    config_snapshot JSONB,
    baseline_json JSONB,
    control_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    data_kind VARCHAR(20) NOT NULL,
    version INTEGER NOT NULL DEFAULT 0,
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ
);

CREATE TABLE exam_operator (
    operator_id BIGSERIAL NOT NULL,
    exam_id BIGINT NOT NULL,
    name VARCHAR(60) NOT NULL,
    role VARCHAR(20) NOT NULL,
    contact VARCHAR(150),
    credential_hash VARCHAR(255),
    access_policy_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE operator_room (
    assignment_id BIGSERIAL NOT NULL,
    operator_id BIGINT NOT NULL,
    exam_room_id BIGINT NOT NULL,
    validity_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    assigned_by BIGINT NOT NULL
);

CREATE TABLE sensor_node (
    sensor_node_id BIGSERIAL NOT NULL,
    organization_id BIGINT NOT NULL,
    exam_room_id BIGINT,
    node_uid VARCHAR(100) NOT NULL,
    label VARCHAR(30) NOT NULL,
    placement_json JSONB NOT NULL,
    capabilities_json JSONB NOT NULL,
    status VARCHAR(20) NOT NULL,
    heartbeat_at TIMESTAMPTZ,
    observed_at TIMESTAMPTZ,
    last_seen_at TIMESTAMPTZ
);

CREATE TABLE allowed_device (
    allowed_device_id BIGSERIAL NOT NULL,
    session_id BIGINT NOT NULL,
    signal_key VARCHAR(128) NOT NULL,
    signal_type VARCHAR(20) NOT NULL,
    label VARCHAR(100) NOT NULL,
    reason TEXT NOT NULL,
    registered_by BIGINT,
    actor_json JSONB NOT NULL,
    registered_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);

CREATE TABLE detection_event (
    detection_event_id BIGSERIAL NOT NULL,
    session_id BIGINT NOT NULL,
    source_event_id VARCHAR(100) NOT NULL,
    revision INTEGER NOT NULL,
    signal_key VARCHAR(128) NOT NULL,
    severity VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL,
    field_result VARCHAR(30),
    analysis_json JSONB NOT NULL,
    first_observed_at TIMESTAMPTZ NOT NULL,
    last_observed_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    version BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE event_action (
    event_action_id BIGSERIAL NOT NULL,
    detection_event_id BIGINT NOT NULL,
    request_id UUID NOT NULL,
    action_type VARCHAR(30) NOT NULL,
    recorder_operator_id BIGINT NOT NULL,
    actor_json JSONB NOT NULL,
    result_value VARCHAR(30),
    note TEXT,
    corrects_action_id BIGINT,
    acted_at TIMESTAMPTZ NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE sensor_fault (
    sensor_fault_id BIGSERIAL NOT NULL,
    session_id BIGINT NOT NULL,
    sensor_node_id BIGINT NOT NULL,
    fault_type VARCHAR(30) NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    recovered_at TIMESTAMPTZ,
    acknowledgement_json JSONB,
    detail_json JSONB NOT NULL
);

CREATE TABLE exam_report (
    exam_report_id BIGSERIAL NOT NULL,
    session_id BIGINT NOT NULL,
    revision_no INTEGER NOT NULL,
    status VARCHAR(20) NOT NULL,
    summary_json JSONB NOT NULL,
    pdf_key VARCHAR(500),
    closed_at TIMESTAMPTZ NOT NULL,
    generated_at TIMESTAMPTZ
);

ALTER TABLE organization ADD CONSTRAINT pk_organization PRIMARY KEY (organization_id);
ALTER TABLE exam ADD CONSTRAINT pk_exam PRIMARY KEY (exam_id);
ALTER TABLE exam ADD CONSTRAINT fk_exam_organization_id FOREIGN KEY (organization_id) REFERENCES organization (organization_id);
ALTER TABLE exam_period ADD CONSTRAINT pk_exam_period PRIMARY KEY (period_id);
ALTER TABLE exam_period ADD CONSTRAINT fk_exam_period_exam_id FOREIGN KEY (exam_id) REFERENCES exam (exam_id);
ALTER TABLE exam_room ADD CONSTRAINT pk_exam_room PRIMARY KEY (exam_room_id);
ALTER TABLE exam_room ADD CONSTRAINT fk_exam_room_organization_id FOREIGN KEY (organization_id) REFERENCES organization (organization_id);
ALTER TABLE room_scan ADD CONSTRAINT pk_room_scan PRIMARY KEY (scan_id);
ALTER TABLE room_scan ADD CONSTRAINT fk_room_scan_exam_room_id FOREIGN KEY (exam_room_id) REFERENCES exam_room (exam_room_id);
ALTER TABLE exam_room_session ADD CONSTRAINT pk_exam_room_session PRIMARY KEY (session_id);
ALTER TABLE exam_room_session ADD CONSTRAINT fk_exam_room_session_period_id FOREIGN KEY (period_id) REFERENCES exam_period (period_id);
ALTER TABLE exam_room_session ADD CONSTRAINT fk_exam_room_session_exam_room_id FOREIGN KEY (exam_room_id) REFERENCES exam_room (exam_room_id);
ALTER TABLE exam_operator ADD CONSTRAINT pk_exam_operator PRIMARY KEY (operator_id);
ALTER TABLE exam_operator ADD CONSTRAINT fk_exam_operator_exam_id FOREIGN KEY (exam_id) REFERENCES exam (exam_id);
ALTER TABLE operator_room ADD CONSTRAINT pk_operator_room PRIMARY KEY (assignment_id);
ALTER TABLE operator_room ADD CONSTRAINT fk_operator_room_operator_id FOREIGN KEY (operator_id) REFERENCES exam_operator (operator_id);
ALTER TABLE operator_room ADD CONSTRAINT fk_operator_room_exam_room_id FOREIGN KEY (exam_room_id) REFERENCES exam_room (exam_room_id);
ALTER TABLE sensor_node ADD CONSTRAINT pk_sensor_node PRIMARY KEY (sensor_node_id);
ALTER TABLE sensor_node ADD CONSTRAINT fk_sensor_node_organization_id FOREIGN KEY (organization_id) REFERENCES organization (organization_id);
ALTER TABLE sensor_node ADD CONSTRAINT fk_sensor_node_exam_room_id FOREIGN KEY (exam_room_id) REFERENCES exam_room (exam_room_id);
ALTER TABLE allowed_device ADD CONSTRAINT pk_allowed_device PRIMARY KEY (allowed_device_id);
ALTER TABLE allowed_device ADD CONSTRAINT fk_allowed_device_session_id FOREIGN KEY (session_id) REFERENCES exam_room_session (session_id);
ALTER TABLE detection_event ADD CONSTRAINT pk_detection_event PRIMARY KEY (detection_event_id);
ALTER TABLE detection_event ADD CONSTRAINT fk_detection_event_session_id FOREIGN KEY (session_id) REFERENCES exam_room_session (session_id);
ALTER TABLE event_action ADD CONSTRAINT pk_event_action PRIMARY KEY (event_action_id);
ALTER TABLE event_action ADD CONSTRAINT fk_event_action_detection_event_id FOREIGN KEY (detection_event_id) REFERENCES detection_event (detection_event_id);
ALTER TABLE event_action ADD CONSTRAINT fk_event_action_recorder_operator_id FOREIGN KEY (recorder_operator_id) REFERENCES exam_operator (operator_id);
ALTER TABLE sensor_fault ADD CONSTRAINT pk_sensor_fault PRIMARY KEY (sensor_fault_id);
ALTER TABLE sensor_fault ADD CONSTRAINT fk_sensor_fault_session_id FOREIGN KEY (session_id) REFERENCES exam_room_session (session_id);
ALTER TABLE sensor_fault ADD CONSTRAINT fk_sensor_fault_sensor_node_id FOREIGN KEY (sensor_node_id) REFERENCES sensor_node (sensor_node_id);
ALTER TABLE exam_report ADD CONSTRAINT pk_exam_report PRIMARY KEY (exam_report_id);
ALTER TABLE exam_report ADD CONSTRAINT fk_exam_report_session_id FOREIGN KEY (session_id) REFERENCES exam_room_session (session_id);
ALTER TABLE operator_room ADD CONSTRAINT fk_operator_room_assigned_by FOREIGN KEY (assigned_by) REFERENCES organization (organization_id);
ALTER TABLE allowed_device ADD CONSTRAINT fk_allowed_device_registered_by FOREIGN KEY (registered_by) REFERENCES exam_operator (operator_id);
ALTER TABLE event_action ADD CONSTRAINT fk_event_action_correction FOREIGN KEY (corrects_action_id) REFERENCES event_action (event_action_id);

ALTER TABLE organization ADD CONSTRAINT uq_organization UNIQUE (login_id);
ALTER TABLE sensor_node ADD CONSTRAINT uq_sensor_node UNIQUE (node_uid);
ALTER TABLE exam_period ADD CONSTRAINT uq_exam_period UNIQUE (exam_id, period_no);
ALTER TABLE exam_room_session ADD CONSTRAINT uq_exam_room_session UNIQUE (period_id, exam_room_id);
ALTER TABLE operator_room ADD CONSTRAINT uq_operator_room UNIQUE (operator_id, exam_room_id);
ALTER TABLE detection_event ADD CONSTRAINT uq_detection_event UNIQUE (session_id, source_event_id);
ALTER TABLE event_action ADD CONSTRAINT uq_event_action UNIQUE (detection_event_id, request_id);
ALTER TABLE exam_report ADD CONSTRAINT uq_exam_report UNIQUE (session_id, revision_no);
CREATE UNIQUE INDEX uq_allowed_device_active ON allowed_device (session_id, signal_type, signal_key) WHERE revoked_at IS NULL;

ALTER TABLE exam ADD CONSTRAINT ck_exam_1 CHECK (status IN ('PREPARING','READY','RUNNING','ENDED'));
ALTER TABLE exam_period ADD CONSTRAINT ck_exam_period_1 CHECK (period_no >= 1);
ALTER TABLE exam_period ADD CONSTRAINT ck_exam_period_2 CHECK (scheduled_end > scheduled_start);
ALTER TABLE exam_period ADD CONSTRAINT ck_exam_period_3 CHECK (status IN ('PREPARING','READY','STARTING','RUNNING','STOPPING','ENDED'));
ALTER TABLE exam_room ADD CONSTRAINT ck_exam_room_1 CHECK (layout_version >= 0);
ALTER TABLE room_scan ADD CONSTRAINT ck_room_scan_1 CHECK (status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED'));
ALTER TABLE room_scan ADD CONSTRAINT ck_room_scan_2 CHECK (base_layout_version >= 0);
ALTER TABLE room_scan ADD CONSTRAINT ck_room_scan_3 CHECK (completed_at IS NULL OR completed_at >= created_at);
ALTER TABLE exam_room_session ADD CONSTRAINT ck_exam_room_session_1 CHECK (state IN ('PREPARING','READY','STARTING','RUNNING','STOPPING','ENDED'));
ALTER TABLE exam_room_session ADD CONSTRAINT ck_exam_room_session_2 CHECK (state = 'PREPARING' OR config_snapshot IS NOT NULL);
ALTER TABLE exam_room_session ADD CONSTRAINT ck_exam_room_session_3 CHECK (data_kind IN ('LIVE','REPLAY','SYNTHETIC'));
ALTER TABLE exam_room_session ADD CONSTRAINT ck_exam_room_session_4 CHECK (version >= 0);
ALTER TABLE exam_room_session ADD CONSTRAINT ck_exam_room_session_5 CHECK (ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at);
ALTER TABLE exam_operator ADD CONSTRAINT ck_exam_operator_1 CHECK (role IN ('HQ','HALLWAY','PROCTOR'));
ALTER TABLE sensor_node ADD CONSTRAINT ck_sensor_node_1 CHECK (status IN ('ONLINE','DELAYED','OFFLINE','UNKNOWN'));
ALTER TABLE allowed_device ADD CONSTRAINT ck_allowed_device_1 CHECK (revoked_at IS NULL OR revoked_at >= registered_at);
ALTER TABLE detection_event ADD CONSTRAINT ck_detection_event_1 CHECK (revision >= 1);
ALTER TABLE detection_event ADD CONSTRAINT ck_detection_event_2 CHECK (version >= 0);
ALTER TABLE detection_event ADD CONSTRAINT ck_detection_event_3 CHECK (status IN ('OPEN','REVIEWING','RELAYED','CLOSED'));
ALTER TABLE detection_event ADD CONSTRAINT ck_detection_event_4 CHECK (severity IN ('INFO','SUSPICIOUS','HIGH'));
ALTER TABLE detection_event ADD CONSTRAINT ck_detection_event_5 CHECK (last_observed_at >= first_observed_at);
ALTER TABLE event_action ADD CONSTRAINT ck_event_action_1 CHECK (action_type IN ('HQ_ACK','HALLWAY_ACK','RELAY','FIELD_RESULT','CORRECTION'));
ALTER TABLE event_action ADD CONSTRAINT ck_event_action_2 CHECK (corrects_action_id IS NULL OR corrects_action_id <> event_action_id);
ALTER TABLE sensor_fault ADD CONSTRAINT ck_sensor_fault_1 CHECK (recovered_at IS NULL OR recovered_at >= started_at);
ALTER TABLE exam_report ADD CONSTRAINT ck_exam_report_1 CHECK (revision_no >= 1);
ALTER TABLE exam_report ADD CONSTRAINT ck_exam_report_2 CHECK (status IN ('QUEUED','COMPLETED','FAILED'));
ALTER TABLE exam_room ADD CONSTRAINT ck_exam_room_layout_json_object CHECK (jsonb_typeof(layout_json) = 'object');
ALTER TABLE room_scan ADD CONSTRAINT ck_room_scan_result_json_object CHECK (jsonb_typeof(result_json) = 'object');
ALTER TABLE exam_room_session ADD CONSTRAINT ck_exam_room_session_config_snapshot_object CHECK (jsonb_typeof(config_snapshot) = 'object');
ALTER TABLE exam_room_session ADD CONSTRAINT ck_exam_room_session_baseline_json_object CHECK (jsonb_typeof(baseline_json) = 'object');
ALTER TABLE exam_room_session ADD CONSTRAINT ck_exam_room_session_control_json_object CHECK (jsonb_typeof(control_json) = 'object');
ALTER TABLE exam_operator ADD CONSTRAINT ck_exam_operator_access_policy_json_object CHECK (jsonb_typeof(access_policy_json) = 'object');
ALTER TABLE operator_room ADD CONSTRAINT ck_operator_room_validity_json_object CHECK (jsonb_typeof(validity_json) = 'object');
ALTER TABLE sensor_node ADD CONSTRAINT ck_sensor_node_placement_json_object CHECK (jsonb_typeof(placement_json) = 'object');
ALTER TABLE sensor_node ADD CONSTRAINT ck_sensor_node_capabilities_json_object CHECK (jsonb_typeof(capabilities_json) = 'object');
ALTER TABLE allowed_device ADD CONSTRAINT ck_allowed_device_actor_json_object CHECK (jsonb_typeof(actor_json) = 'object');
ALTER TABLE detection_event ADD CONSTRAINT ck_detection_event_analysis_json_object CHECK (jsonb_typeof(analysis_json) = 'object');
ALTER TABLE event_action ADD CONSTRAINT ck_event_action_actor_json_object CHECK (jsonb_typeof(actor_json) = 'object');
ALTER TABLE sensor_fault ADD CONSTRAINT ck_sensor_fault_acknowledgement_json_object CHECK (jsonb_typeof(acknowledgement_json) = 'object');
ALTER TABLE sensor_fault ADD CONSTRAINT ck_sensor_fault_detail_json_object CHECK (jsonb_typeof(detail_json) = 'object');
ALTER TABLE exam_report ADD CONSTRAINT ck_exam_report_summary_json_object CHECK (jsonb_typeof(summary_json) = 'object');

CREATE INDEX ix_exam_organization ON exam (organization_id, exam_date);
CREATE INDEX ix_room_organization ON exam_room (organization_id);
CREATE INDEX ix_session_room ON exam_room_session (exam_room_id, period_id);
CREATE INDEX ix_scan_room ON room_scan (exam_room_id, created_at DESC);
CREATE INDEX ix_operator_exam ON exam_operator (exam_id, role);
CREATE INDEX ix_assignment_room ON operator_room (exam_room_id);
CREATE INDEX ix_sensor_room_status ON sensor_node (exam_room_id, status);
CREATE INDEX ix_sensor_organization ON sensor_node (organization_id);
CREATE INDEX ix_event_session_time ON detection_event (session_id, last_observed_at DESC, detection_event_id DESC);
CREATE INDEX ix_action_event_time ON event_action (detection_event_id, recorded_at, event_action_id);
CREATE INDEX ix_action_recorder ON event_action (recorder_operator_id);
CREATE INDEX ix_action_correction ON event_action (corrects_action_id) WHERE corrects_action_id IS NOT NULL;
CREATE INDEX ix_allowed_registrar ON allowed_device (registered_by) WHERE registered_by IS NOT NULL;
CREATE INDEX ix_fault_session ON sensor_fault (session_id, started_at DESC);
CREATE INDEX ix_fault_node ON sensor_fault (sensor_node_id);

COMMENT ON TABLE organization IS '기관 계정';
COMMENT ON COLUMN organization.organization_id IS '기관 ID';
COMMENT ON COLUMN organization.name IS '기관명';
COMMENT ON COLUMN organization.login_id IS '기관 로그인 ID. UNIQUE. 시연에서는 사전 생성합니다.';
COMMENT ON COLUMN organization.password_hash IS '비밀번호 해시';
COMMENT ON COLUMN organization.created_at IS '생성 시각';

COMMENT ON TABLE exam IS '시험';
COMMENT ON COLUMN exam.exam_id IS '시험 ID';
COMMENT ON COLUMN exam.organization_id IS '기관 ID';
COMMENT ON COLUMN exam.name IS '시험명';
COMMENT ON COLUMN exam.exam_date IS '시험 일자';
COMMENT ON COLUMN exam.status IS '시험 상태. PREPARING / READY / RUNNING / ENDED (구현 초안). 시험 집계 상태; 교시·세션 상세 상태와 구분. 집계 우선순위는 서비스 계약 참조';
COMMENT ON COLUMN exam.created_at IS '생성 시각';

COMMENT ON TABLE exam_period IS '교시';
COMMENT ON COLUMN exam_period.period_id IS '교시 ID';
COMMENT ON COLUMN exam_period.exam_id IS '시험 ID';
COMMENT ON COLUMN exam_period.period_no IS '교시 순서. UNIQUE(exam_id, period_no)';
COMMENT ON COLUMN exam_period.name IS '교시명';
COMMENT ON COLUMN exam_period.scheduled_start IS '예정 시작';
COMMENT ON COLUMN exam_period.scheduled_end IS '예정 종료';
COMMENT ON COLUMN exam_period.status IS '교시 상태. PREPARING / READY / STARTING / RUNNING / STOPPING / ENDED; 세션 상태 집계';

COMMENT ON TABLE exam_room IS '고사실·현재 배치';
COMMENT ON COLUMN exam_room.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN exam_room.organization_id IS '기관 ID';
COMMENT ON COLUMN exam_room.name IS '고사실명';
COMMENT ON COLUMN exam_room.layout_json IS '공간·좌석·구역 배치. schemaVersion, 단위 m, 원점, 벽·문·책상·좌석·수거함. 좌석 ID는 수정 시 유지';
COMMENT ON COLUMN exam_room.layout_version IS '배치 버전. 낙관적 잠금. 저장할 때 증가';
COMMENT ON COLUMN exam_room.layout_confirmed IS '배치 검토 완료';
COMMENT ON COLUMN exam_room.updated_at IS '수정 시각';

COMMENT ON TABLE room_scan IS '공간 스캔 작업';
COMMENT ON COLUMN room_scan.scan_id IS '스캔 작업 ID';
COMMENT ON COLUMN room_scan.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN room_scan.file_key IS '원본 파일 경로';
COMMENT ON COLUMN room_scan.status IS '분석 상태. QUEUED / RUNNING / SUCCEEDED / FAILED';
COMMENT ON COLUMN room_scan.base_layout_version IS '요청 당시 배치 버전';
COMMENT ON COLUMN room_scan.result_json IS '배치 초안·경고. 사용자 적용 전까지 현재 배치에 자동 반영하지 않음';
COMMENT ON COLUMN room_scan.error_code IS '실패 코드';
COMMENT ON COLUMN room_scan.created_at IS '요청 시각';
COMMENT ON COLUMN room_scan.completed_at IS '완료 시각';

COMMENT ON TABLE exam_room_session IS '고사실 탐지 세션';
COMMENT ON COLUMN exam_room_session.session_id IS '세션 ID';
COMMENT ON COLUMN exam_room_session.period_id IS '교시 ID';
COMMENT ON COLUMN exam_room_session.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN exam_room_session.state IS '진행 상태. PREPARING / READY / STARTING / RUNNING / STOPPING / ENDED';
COMMENT ON COLUMN exam_room_session.config_snapshot IS '시험 당시 배치·센서. PREPARING에서는 NULL 가능. READY 전 확정하고 이후 불변. 배치·좌석·구역·센서 DB ID/UID·좌표·수신 설정·규칙 버전 포함';
COMMENT ON COLUMN exam_room_session.baseline_json IS '기준선 측정·검토 결과. 미측정이면 NULL. 단계별 측정·검토 상태·configVersion·valid 포함. EMPTY_ROOM과 AFTER_COLLECTION은 같은 세션 신호 키 범위 사용';
COMMENT ON COLUMN exam_room_session.control_json IS '분석 제어·동기화 상태. 세션 명령의 commandId→type,payloadHash,state,attempts,ack,error 기록. START/STOP/BASELINE/TEST를 한 lastCommand로 덮어쓰지 않음. 전용 명령 테이블은 검토 후보';
COMMENT ON COLUMN exam_room_session.data_kind IS '실측·재생·합성 구분. LIVE / REPLAY / SYNTHETIC';
COMMENT ON COLUMN exam_room_session.version IS '동시 수정 버전';
COMMENT ON COLUMN exam_room_session.started_at IS '실제 시작';
COMMENT ON COLUMN exam_room_session.ended_at IS '종료 기준 시각';

COMMENT ON TABLE exam_operator IS '시험 운영 담당자';
COMMENT ON COLUMN exam_operator.operator_id IS '담당자 ID';
COMMENT ON COLUMN exam_operator.exam_id IS '시험 ID';
COMMENT ON COLUMN exam_operator.name IS '담당자명';
COMMENT ON COLUMN exam_operator.role IS '업무 역할. HQ / HALLWAY / PROCTOR. 기관 회원과 별개의 시험 담당자';
COMMENT ON COLUMN exam_operator.contact IS '내선·무전 연락';
COMMENT ON COLUMN exam_operator.credential_hash IS '접속 자격 해시. 접속 방식 미정. 개인 코드 채택 시만 사용; 원문 저장 금지';
COMMENT ON COLUMN exam_operator.access_policy_json IS '접속 기간·범위. 교시 제한·폐기 상태·인증 버전. 방식은 미정';
COMMENT ON COLUMN exam_operator.created_at IS '등록 시각';

COMMENT ON TABLE operator_room IS '담당 고사실 배정';
COMMENT ON COLUMN operator_room.assignment_id IS '배정 ID';
COMMENT ON COLUMN operator_room.operator_id IS '담당자 ID';
COMMENT ON COLUMN operator_room.exam_room_id IS '고사실 ID';
COMMENT ON COLUMN operator_room.validity_json IS '교시·기간 제한. 빈 객체면 해당 시험 전체. 교시 제한 형식은 API 계약 참조';
COMMENT ON COLUMN operator_room.assigned_by IS '배정한 기관 ID. 기관 인증 주체; operator와 room은 같은 기관이어야 함';

COMMENT ON TABLE sensor_node IS '센서·현재 설치 위치';
COMMENT ON COLUMN sensor_node.sensor_node_id IS '센서 ID';
COMMENT ON COLUMN sensor_node.organization_id IS '기관 ID';
COMMENT ON COLUMN sensor_node.exam_room_id IS '현재 설치 고사실 ID';
COMMENT ON COLUMN sensor_node.node_uid IS '하드웨어 고유 ID. UNIQUE; 인증된 노드만 등록';
COMMENT ON COLUMN sensor_node.label IS '설치 위치 이름';
COMMENT ON COLUMN sensor_node.placement_json IS '좌표·높이·설정. x,y,z(m), enabled, 제외 사유. 과거 세션은 snapshot 사용';
COMMENT ON COLUMN sensor_node.capabilities_json IS '지원 기능·펌웨어. schemaVersion, boardModel, boardRevision, firmwareVersion, compiledIdfVersion, hardware/validated capabilities 분리. C3 LED 식별 기본 false; BLE 채널은 미제공 시 NULL';
COMMENT ON COLUMN sensor_node.status IS '연결 상태. ONLINE / DELAYED / OFFLINE / UNKNOWN';
COMMENT ON COLUMN sensor_node.heartbeat_at IS '마지막 생존 응답. 노드가 보고한 heartbeat 시각(UTC). 생존 판정은 서버 수신 last_seen_at 사용; 노드 시각을 신뢰하여 온라인 판정하지 않음';
COMMENT ON COLUMN sensor_node.observed_at IS '마지막 실제 관측 시각. 정규화된 실제 신호 관측 시각. 관측이 없어도 heartbeat 수신이면 노드는 생존할 수 있음';
COMMENT ON COLUMN sensor_node.last_seen_at IS '서버 생존 응답 수신 시각. 인증·UID·boot/sequence 검증한 heartbeat를 서버가 받은 UTC 시각. 지연·오프라인 판정 기준';

COMMENT ON TABLE allowed_device IS '세션 허용 신호';
COMMENT ON COLUMN allowed_device.allowed_device_id IS '허용 등록 ID';
COMMENT ON COLUMN allowed_device.session_id IS '세션 ID';
COMMENT ON COLUMN allowed_device.signal_key IS '세션 범위 신호 키';
COMMENT ON COLUMN allowed_device.signal_type IS '관측 프로토콜';
COMMENT ON COLUMN allowed_device.label IS '기기 설명';
COMMENT ON COLUMN allowed_device.reason IS '등록 사유';
COMMENT ON COLUMN allowed_device.registered_by IS '등록한 담당자 ID. 세션 접근 권한 확인. 없으면 등록 주체 스냅샷에 기관 정보 기록';
COMMENT ON COLUMN allowed_device.actor_json IS '등록 주체 기록';
COMMENT ON COLUMN allowed_device.registered_at IS '등록 시각';
COMMENT ON COLUMN allowed_device.revoked_at IS '해제 시각';

COMMENT ON TABLE detection_event IS '의심 신호 사건';
COMMENT ON COLUMN detection_event.detection_event_id IS '사건 ID';
COMMENT ON COLUMN detection_event.session_id IS '세션 ID';
COMMENT ON COLUMN detection_event.source_event_id IS '분석 서버 사건 키. UNIQUE(session_id,source_event_id); 콜백 재전송 중복 방지';
COMMENT ON COLUMN detection_event.revision IS '분석 결과 버전';
COMMENT ON COLUMN detection_event.signal_key IS '세션 범위 신호 키';
COMMENT ON COLUMN detection_event.severity IS '의심 등급. INFO / SUSPICIOUS / HIGH; 기준은 실측 후 확정';
COMMENT ON COLUMN detection_event.status IS '처리 상태. OPEN / REVIEWING / RELAYED / CLOSED';
COMMENT ON COLUMN detection_event.field_result IS '현장 확인 결과. DEVICE_FOUND / NO_DEVICE / INCONCLUSIVE 후보. 부정행위 확정 아님';
COMMENT ON COLUMN detection_event.analysis_json IS '신호 근거·위치 후보. 프로토콜,RSSI,사용 센서,후보 좌석/구역,미산출 이유,rule/model 버전,검증 범위';
COMMENT ON COLUMN detection_event.first_observed_at IS '최초 관측';
COMMENT ON COLUMN detection_event.last_observed_at IS '최근 관측';
COMMENT ON COLUMN detection_event.updated_at IS '수정 시각';
COMMENT ON COLUMN detection_event.version IS '사건 자원 버전. 분석 갱신·운영 조치 때 원자적으로 증가. revision은 분석 전용. DTO eventVersion, WS resourceVersion에 매핑';

COMMENT ON TABLE event_action IS '사건 확인·전달·결과 이력';
COMMENT ON COLUMN event_action.event_action_id IS '조치 ID';
COMMENT ON COLUMN event_action.detection_event_id IS '사건 ID';
COMMENT ON COLUMN event_action.request_id IS '중복 방지 요청 ID. UNIQUE(detection_event_id,request_id)';
COMMENT ON COLUMN event_action.action_type IS '조치 종류. HQ_ACK / HALLWAY_ACK / RELAY / FIELD_RESULT / CORRECTION';
COMMENT ON COLUMN event_action.recorder_operator_id IS '기록한 담당자 ID';
COMMENT ON COLUMN event_action.actor_json IS '실제 수행자·수신자. 이름,역할,담당자 ID(있을 때),전달 채널. 실제 확인자와 기록자를 구분';
COMMENT ON COLUMN event_action.result_value IS '현장 결과';
COMMENT ON COLUMN event_action.note IS '메모·정정 사유';
COMMENT ON COLUMN event_action.corrects_action_id IS '정정 대상 조치 ID. 동일 사건의 기존 조치만 지정; 원본 삭제 금지';
COMMENT ON COLUMN event_action.acted_at IS '실제 수행 시각';
COMMENT ON COLUMN event_action.recorded_at IS '시스템 기록 시각';

COMMENT ON TABLE sensor_fault IS '센서 장애 이력';
COMMENT ON COLUMN sensor_fault.sensor_fault_id IS '장애 ID';
COMMENT ON COLUMN sensor_fault.session_id IS '세션 ID';
COMMENT ON COLUMN sensor_fault.sensor_node_id IS '센서 ID';
COMMENT ON COLUMN sensor_fault.fault_type IS '장애 유형';
COMMENT ON COLUMN sensor_fault.started_at IS '발생 시각';
COMMENT ON COLUMN sensor_fault.recovered_at IS '복구 시각';
COMMENT ON COLUMN sensor_fault.acknowledgement_json IS '확인 주체·시각';
COMMENT ON COLUMN sensor_fault.detail_json IS '장애·제외 근거. 의심 사건 건수에 포함하지 않음';

COMMENT ON TABLE exam_report IS '고사실·교시 리포트';
COMMENT ON COLUMN exam_report.exam_report_id IS '리포트 ID';
COMMENT ON COLUMN exam_report.session_id IS '세션 ID';
COMMENT ON COLUMN exam_report.revision_no IS '리포트 개정 번호. UNIQUE(session_id,revision_no)';
COMMENT ON COLUMN exam_report.status IS '생성 상태. QUEUED / COMPLETED / FAILED. 리포트 JSON 생성 상태. PDF 생성 여부는 pdf_key와 별개; API 예시와 통일';
COMMENT ON COLUMN exam_report.summary_json IS '집계·조건·기록 스냅샷. 의심 사건과 센서 장애 분리. 종료 후 정정은 새 개정판 생성';
COMMENT ON COLUMN exam_report.pdf_key IS 'PDF 파일 경로';
COMMENT ON COLUMN exam_report.closed_at IS '집계 종료 기준';
COMMENT ON COLUMN exam_report.generated_at IS '생성 시각';

CREATE TABLE session_preparation_evidence (
    session_id BIGINT NOT NULL,
    report_id UUID NOT NULL,
    payload_hash VARCHAR(64) NOT NULL,
    config_hash VARCHAR(64) NOT NULL,
    report_json JSONB NOT NULL,
    accepted_version INTEGER NOT NULL,
    prior_baseline_json JSONB,
    accepted_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE period_control_request (
    request_record_id BIGSERIAL NOT NULL,
    period_id BIGINT NOT NULL,
    command_id UUID NOT NULL,
    operation VARCHAR(10) NOT NULL,
    generation BIGINT NOT NULL,
    payload_hash VARCHAR(64) NOT NULL,
    receipt_json JSONB NOT NULL,
    actor_json JSONB NOT NULL,
    accepted_at TIMESTAMPTZ NOT NULL,
    effective_at TIMESTAMPTZ
);
CREATE TABLE session_control_command (
    command_id UUID NOT NULL,
    request_record_id BIGINT NOT NULL,
    session_id BIGINT NOT NULL,
    generation BIGINT NOT NULL,
    config_hash VARCHAR(64) NOT NULL,
    operation VARCHAR(10) NOT NULL,
    state VARCHAR(20) NOT NULL,
    payload_json JSONB NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    round_attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ NOT NULL,
    lease_id UUID,
    lease_until TIMESTAMPTZ,
    last_error VARCHAR(64),
    result_hash VARCHAR(64),
    result_json JSONB,
    created_at TIMESTAMPTZ NOT NULL
);
ALTER TABLE session_preparation_evidence ADD CONSTRAINT pk_preparation_evidence PRIMARY KEY (report_id);
ALTER TABLE session_preparation_evidence ADD CONSTRAINT fk_evidence_session FOREIGN KEY (session_id) REFERENCES exam_room_session (session_id);
ALTER TABLE session_preparation_evidence ADD CONSTRAINT uq_evidence_version UNIQUE (session_id, accepted_version);
ALTER TABLE period_control_request ADD CONSTRAINT pk_control_request PRIMARY KEY (request_record_id);
ALTER TABLE period_control_request ADD CONSTRAINT fk_control_request_period FOREIGN KEY (period_id) REFERENCES exam_period (period_id);
ALTER TABLE period_control_request ADD CONSTRAINT uq_control_request_id UNIQUE (period_id, command_id);
ALTER TABLE period_control_request ADD CONSTRAINT uq_control_generation UNIQUE (period_id, generation);
ALTER TABLE session_control_command ADD CONSTRAINT pk_control_command PRIMARY KEY (command_id);
ALTER TABLE session_control_command ADD CONSTRAINT fk_command_request FOREIGN KEY (request_record_id) REFERENCES period_control_request (request_record_id);
ALTER TABLE session_control_command ADD CONSTRAINT fk_command_session FOREIGN KEY (session_id) REFERENCES exam_room_session (session_id);
ALTER TABLE session_control_command ADD CONSTRAINT uq_command_target UNIQUE (request_record_id, session_id);
ALTER TABLE session_preparation_evidence ADD CONSTRAINT ck_evidence_json CHECK (jsonb_typeof(report_json) = 'object');
ALTER TABLE period_control_request ADD CONSTRAINT ck_request_operation CHECK (operation IN ('START','STOP'));
ALTER TABLE period_control_request ADD CONSTRAINT ck_request_generation CHECK (generation > 0);
ALTER TABLE period_control_request ADD CONSTRAINT ck_request_json CHECK (jsonb_typeof(receipt_json) = 'object' AND jsonb_typeof(actor_json) = 'object');
ALTER TABLE period_control_request ADD CONSTRAINT ck_request_cutoff CHECK ((operation = 'STOP') = (effective_at IS NOT NULL));
ALTER TABLE session_control_command ADD CONSTRAINT ck_command_state CHECK (state IN ('QUEUED','WAITING_ACK','APPLIED','FAILED','SUPERSEDED'));
ALTER TABLE session_control_command ADD CONSTRAINT ck_command_operation CHECK (operation IN ('START','STOP'));
ALTER TABLE session_control_command ADD CONSTRAINT ck_command_counts CHECK (generation > 0 AND attempts >= 0 AND round_attempts >= 0);
ALTER TABLE session_control_command ADD CONSTRAINT ck_command_json CHECK (jsonb_typeof(payload_json) = 'object' AND (result_json IS NULL OR jsonb_typeof(result_json) = 'object'));
CREATE INDEX ix_control_request_period ON period_control_request (period_id, generation DESC);
CREATE INDEX ix_command_pending ON session_control_command (next_attempt_at) WHERE state IN ('QUEUED','WAITING_ACK');
CREATE INDEX ix_command_session ON session_control_command (session_id, generation DESC);
COMMENT ON TABLE session_preparation_evidence IS '분석 서비스 준비 증거의 불변 이력';
COMMENT ON COLUMN session_preparation_evidence.session_id IS '고사실 세션';
COMMENT ON COLUMN session_preparation_evidence.report_id IS '준비 보고 UUID';
COMMENT ON COLUMN session_preparation_evidence.payload_hash IS '보고 내용 정규화 해시';
COMMENT ON COLUMN session_preparation_evidence.config_hash IS '검사한 구성 해시';
COMMENT ON COLUMN session_preparation_evidence.report_json IS '인증된 노드·두 단계 측정·분석 준비 증거';
COMMENT ON COLUMN session_preparation_evidence.accepted_version IS '접수 이후 세션 버전. 최신 증거 선택 기준';
COMMENT ON COLUMN session_preparation_evidence.prior_baseline_json IS '교체 전 기준선 원문 보존. 공개 응답에 포함하지 않음';
COMMENT ON COLUMN session_preparation_evidence.accepted_at IS '서비스 서버 접수 시각';
COMMENT ON TABLE period_control_request IS '교시 제어의 영속 접수';
COMMENT ON COLUMN period_control_request.request_record_id IS '접수 레코드';
COMMENT ON COLUMN period_control_request.period_id IS '대상 교시';
COMMENT ON COLUMN period_control_request.command_id IS '교시 범위 클라이언트 명령 UUID';
COMMENT ON COLUMN period_control_request.operation IS '시작 또는 종료';
COMMENT ON COLUMN period_control_request.generation IS '교시 단조 증가 제어 세대';
COMMENT ON COLUMN period_control_request.payload_hash IS '요청 동일성 해시';
COMMENT ON COLUMN period_control_request.receipt_json IS '최초 접수 영수증. 중복 요청에 재사용';
COMMENT ON COLUMN period_control_request.actor_json IS '접수한 본부 담당자';
COMMENT ON COLUMN period_control_request.accepted_at IS '서비스 서버 접수 시각';
COMMENT ON COLUMN period_control_request.effective_at IS '교시 공통 종료 기준 시각';
COMMENT ON TABLE session_control_command IS '세션별 전송·적용 명령';
COMMENT ON COLUMN session_control_command.command_id IS '고정 세션 명령 UUID';
COMMENT ON COLUMN session_control_command.request_record_id IS '부모 교시 접수';
COMMENT ON COLUMN session_control_command.session_id IS '대상 고사실 세션';
COMMENT ON COLUMN session_control_command.generation IS '명령 제어 세대';
COMMENT ON COLUMN session_control_command.config_hash IS '고정 구성 해시';
COMMENT ON COLUMN session_control_command.operation IS '시작 또는 종료';
COMMENT ON COLUMN session_control_command.state IS '전송·적용 상태. 세션 진행 상태와 구분';
COMMENT ON COLUMN session_control_command.payload_json IS '재전송해도 바뀌지 않는 명령 본문';
COMMENT ON COLUMN session_control_command.attempts IS '전체 전송 시도 횟수';
COMMENT ON COLUMN session_control_command.round_attempts IS '마지막 수동 재시도 이후 횟수';
COMMENT ON COLUMN session_control_command.next_attempt_at IS '다음 전송 또는 ACK 대기 만료';
COMMENT ON COLUMN session_control_command.lease_id IS '전송 작업자 임대 UUID';
COMMENT ON COLUMN session_control_command.lease_until IS '임대 만료. 서버 재시작 후 회수';
COMMENT ON COLUMN session_control_command.last_error IS '안전한 전송·적용 오류 코드';
COMMENT ON COLUMN session_control_command.result_hash IS '확정 적용 결과 동일성 해시';
COMMENT ON COLUMN session_control_command.result_json IS '인증된 결과. 원시 관측과 자격은 제외';
COMMENT ON COLUMN session_control_command.created_at IS '서비스 서버 명령 생성 시각';

CREATE TABLE exam_room_cloud (
    exam_room_id BIGINT NOT NULL,
    point_count INTEGER NOT NULL,
    positions BYTEA NOT NULL,
    colors BYTEA NOT NULL,
    board_json JSONB,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE exam_room_cloud ADD CONSTRAINT pk_exam_room_cloud PRIMARY KEY (exam_room_id);
ALTER TABLE exam_room_cloud ADD CONSTRAINT fk_cloud_room FOREIGN KEY (exam_room_id) REFERENCES exam_room (exam_room_id) ON DELETE CASCADE;
ALTER TABLE exam_room_cloud ADD CONSTRAINT ck_cloud_size CHECK (point_count > 0 AND octet_length(positions) = point_count * 6 AND octet_length(colors) = point_count * 3);
ALTER TABLE exam_room_cloud ADD CONSTRAINT ck_cloud_board CHECK (board_json IS NULL OR jsonb_typeof(board_json) = 'array');

COMMENT ON TABLE exam_room_cloud IS '영상 등록으로 재구성한 고사실 3D 점군 (화면 배경용, 분석 입력 아님)';
COMMENT ON COLUMN exam_room_cloud.exam_room_id IS '고사실';
COMMENT ON COLUMN exam_room_cloud.point_count IS '점 수';
COMMENT ON COLUMN exam_room_cloud.positions IS '점 좌표 int16 little-endian mm (x 오른쪽, y 뒤쪽, z 위) × 점 수';
COMMENT ON COLUMN exam_room_cloud.colors IS '점 색 uint8 RGB × 점 수';
COMMENT ON COLUMN exam_room_cloud.board_json IS '앞 칠판 가운데 [x, y] m (못 찾으면 null)';
COMMENT ON COLUMN exam_room_cloud.updated_at IS '마지막 저장 시각';

-- 기관 계정이 본부이며 기존 담당자 기록은 원본 그대로 유지합니다.
ALTER TABLE event_action ADD COLUMN recorder_organization_id BIGINT;
ALTER TABLE event_action ALTER COLUMN recorder_operator_id DROP NOT NULL;
ALTER TABLE event_action ADD CONSTRAINT fk_event_action_recorder_organization FOREIGN KEY (recorder_organization_id) REFERENCES organization (organization_id);
ALTER TABLE event_action ADD CONSTRAINT ck_event_action_single_recorder CHECK ((recorder_operator_id IS NOT NULL) <> (recorder_organization_id IS NOT NULL));
COMMENT ON COLUMN event_action.recorder_organization_id IS '기록 기관 ID';
COMMENT ON COLUMN event_action.recorder_operator_id IS '기록 담당자 ID';

CREATE TABLE exam_invitation (
    exam_id BIGINT NOT NULL,
    code_digest VARCHAR(64) NOT NULL,
    issued_by BIGINT NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);

CREATE TABLE exam_proctor_registration (
    operator_id BIGINT NOT NULL,
    status VARCHAR(20) NOT NULL,
    code_digest VARCHAR(64) NOT NULL,
    credential_version UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    version INTEGER NOT NULL DEFAULT 0,
    changed_by BIGINT,
    updated_at TIMESTAMPTZ NOT NULL
);

ALTER TABLE exam_invitation ADD CONSTRAINT pk_exam_invitation PRIMARY KEY (exam_id);
ALTER TABLE exam_invitation ADD CONSTRAINT fk_exam_invitation_exam FOREIGN KEY (exam_id) REFERENCES exam (exam_id);
ALTER TABLE exam_invitation ADD CONSTRAINT fk_exam_invitation_issuer FOREIGN KEY (issued_by) REFERENCES organization (organization_id);
ALTER TABLE exam_invitation ADD CONSTRAINT uq_exam_invitation_digest UNIQUE (code_digest);
ALTER TABLE exam_invitation ADD CONSTRAINT ck_exam_invitation_digest CHECK (code_digest ~ '^[0-9a-f]{64}$');
ALTER TABLE exam_proctor_registration ADD CONSTRAINT pk_exam_proctor_registration PRIMARY KEY (operator_id);
ALTER TABLE exam_proctor_registration ADD CONSTRAINT fk_exam_proctor_registration_operator FOREIGN KEY (operator_id) REFERENCES exam_operator (operator_id);
ALTER TABLE exam_proctor_registration ADD CONSTRAINT fk_exam_proctor_registration_actor FOREIGN KEY (changed_by) REFERENCES organization (organization_id);
ALTER TABLE exam_proctor_registration ADD CONSTRAINT uq_exam_proctor_registration_digest UNIQUE (code_digest);
ALTER TABLE exam_proctor_registration ADD CONSTRAINT ck_exam_proctor_registration_digest CHECK (code_digest ~ '^[0-9a-f]{64}$');
ALTER TABLE exam_proctor_registration ADD CONSTRAINT ck_exam_proctor_registration_status CHECK (status IN ('PENDING','APPROVED','REVOKED'));
ALTER TABLE exam_proctor_registration ADD CONSTRAINT ck_exam_proctor_registration_version CHECK (version >= 0);

COMMENT ON TABLE exam_invitation IS '시험별 현재 공용 초대. 원문 대신 SHA-256 다이제스트만 보관';
COMMENT ON COLUMN exam_invitation.exam_id IS '초대를 발급한 시험';
COMMENT ON COLUMN exam_invitation.code_digest IS '정규화한 공용 초대 코드의 SHA-256 다이제스트';
COMMENT ON COLUMN exam_invitation.issued_by IS '현재 초대를 발급한 기관 계정';
COMMENT ON COLUMN exam_invitation.issued_at IS '현재 초대 발급 시각';
COMMENT ON COLUMN exam_invitation.expires_at IS '현재 초대 만료 시각';
COMMENT ON COLUMN exam_invitation.revoked_at IS '현재 초대 폐기 시각. 유효하면 NULL';
COMMENT ON TABLE exam_proctor_registration IS '공개 초대 가입 감독관의 승인 상태와 개인 자격. 동명이인 허용';
COMMENT ON COLUMN exam_proctor_registration.operator_id IS '시험 소속 감독관';
COMMENT ON COLUMN exam_proctor_registration.status IS 'PENDING 승인 대기, APPROVED 승인, REVOKED 해제';
COMMENT ON COLUMN exam_proctor_registration.code_digest IS '정규화한 개인 접속 코드의 SHA-256 다이제스트';
COMMENT ON COLUMN exam_proctor_registration.credential_version IS '코드 재발급과 해제 시 교체하는 JWT 자격 버전';
COMMENT ON COLUMN exam_proctor_registration.created_at IS '최초 등록 시각';
COMMENT ON COLUMN exam_proctor_registration.expires_at IS '현재 개인 자격 만료 시각';
COMMENT ON COLUMN exam_proctor_registration.version IS '본부 관리 요청의 낙관적 잠금 버전';
COMMENT ON COLUMN exam_proctor_registration.changed_by IS '마지막 승인·해제·개인 코드 재발급을 실행한 기관 계정. 최초 가입은 NULL';
COMMENT ON COLUMN exam_proctor_registration.updated_at IS '가입 또는 마지막 관리 변경 시각';

CREATE TABLE sensor_ingest_batch (
    batch_id BIGSERIAL NOT NULL,
    gateway_id VARCHAR(32) NOT NULL,
    gw_boot_id VARCHAR(32) NOT NULL,
    seq BIGINT NOT NULL,
    data_kind VARCHAR(20) NOT NULL,
    record_file VARCHAR(128) NOT NULL,
    record_from BIGINT NOT NULL,
    published_at TIMESTAMPTZ NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    item_count INTEGER NOT NULL,
    accepted_count INTEGER NOT NULL,
    overlapped_count INTEGER NOT NULL,
    rejected_count INTEGER NOT NULL,
    missing_before BIGINT NOT NULL,
    request_hash VARCHAR(64) NOT NULL
);

CREATE TABLE sensor_ingest_message (
    message_id BIGSERIAL NOT NULL,
    batch_id BIGINT NOT NULL,
    gateway_id VARCHAR(32) NOT NULL,
    record_file VARCHAR(128) NOT NULL,
    record_line BIGINT NOT NULL,
    src VARCHAR(20) NOT NULL,
    msg_type VARCHAR(20) NOT NULL,
    sensor_node_id BIGINT,
    node_uid VARCHAR(100),
    device_boot_id VARCHAR(32),
    device_ms BIGINT,
    gateway_at TIMESTAMPTZ NOT NULL,
    body JSONB NOT NULL
);

CREATE TABLE sensor_ingest_rejection (
    rejection_id BIGSERIAL NOT NULL,
    batch_id BIGINT,
    gateway_id VARCHAR(32),
    record_file VARCHAR(128),
    record_line BIGINT,
    reason VARCHAR(40) NOT NULL,
    node_uid VARCHAR(100),
    received_at TIMESTAMPTZ NOT NULL
);

ALTER TABLE sensor_ingest_batch ADD CONSTRAINT pk_sensor_ingest_batch PRIMARY KEY (batch_id);
ALTER TABLE sensor_ingest_batch ADD CONSTRAINT uq_sensor_ingest_batch_key UNIQUE (gateway_id, gw_boot_id, seq);
ALTER TABLE sensor_ingest_batch ADD CONSTRAINT ck_sensor_ingest_batch_kind CHECK (data_kind IN ('LIVE','REPLAY','SYNTHETIC'));
ALTER TABLE sensor_ingest_batch ADD CONSTRAINT ck_sensor_ingest_batch_counts CHECK (seq >= 0 AND record_from >= 0 AND item_count > 0 AND accepted_count >= 0 AND overlapped_count >= 0 AND rejected_count >= 0 AND accepted_count + overlapped_count + rejected_count = item_count AND missing_before >= 0);
ALTER TABLE sensor_ingest_batch ADD CONSTRAINT ck_sensor_ingest_batch_hash CHECK (request_hash ~ '^[0-9a-f]{64}$');
ALTER TABLE sensor_ingest_message ADD CONSTRAINT pk_sensor_ingest_message PRIMARY KEY (message_id);
ALTER TABLE sensor_ingest_message ADD CONSTRAINT fk_sensor_ingest_message_batch FOREIGN KEY (batch_id) REFERENCES sensor_ingest_batch (batch_id);
ALTER TABLE sensor_ingest_message ADD CONSTRAINT fk_sensor_ingest_message_node FOREIGN KEY (sensor_node_id) REFERENCES sensor_node (sensor_node_id);
ALTER TABLE sensor_ingest_message ADD CONSTRAINT uq_sensor_ingest_message_line UNIQUE (gateway_id, record_file, record_line);
ALTER TABLE sensor_ingest_rejection ADD CONSTRAINT pk_sensor_ingest_rejection PRIMARY KEY (rejection_id);
ALTER TABLE sensor_ingest_rejection ADD CONSTRAINT fk_sensor_ingest_rejection_batch FOREIGN KEY (batch_id) REFERENCES sensor_ingest_batch (batch_id);
CREATE INDEX ix_sensor_ingest_message_node_time ON sensor_ingest_message (sensor_node_id, gateway_at);
CREATE INDEX ix_sensor_ingest_rejection_time ON sensor_ingest_rejection (received_at);
CREATE INDEX ix_sensor_ingest_rejection_line ON sensor_ingest_rejection (gateway_id, record_file, record_line);

COMMENT ON TABLE sensor_ingest_batch IS '분석 서버가 넘긴 게이트웨이 MQTT up 묶음 하나. (gateway_id, gw_boot_id, seq) 로 재전송을 한 번만 받는다';
COMMENT ON COLUMN sensor_ingest_batch.gateway_id IS '현장 게이트웨이 ID. MQTT 토픽의 gatewayId';
COMMENT ON COLUMN sensor_ingest_batch.gw_boot_id IS '게이트웨이 프로세스 시작마다 바뀌는 값';
COMMENT ON COLUMN sensor_ingest_batch.seq IS '같은 gw_boot_id 안에서 PUBLISH 마다 1씩 늘어나는 번호';
COMMENT ON COLUMN sensor_ingest_batch.data_kind IS 'LIVE 실장비, REPLAY 저장 로그 재생, SYNTHETIC 시뮬레이터';
COMMENT ON COLUMN sensor_ingest_batch.record_file IS '게이트웨이 로컬 JSONL 파일 이름(경로 없음). 원본 추적용';
COMMENT ON COLUMN sensor_ingest_batch.record_from IS '이 묶음 첫 원소의 JSONL 줄 번호(0부터)';
COMMENT ON COLUMN sensor_ingest_batch.published_at IS '게이트웨이 발행 시각(t_publish_ms)';
COMMENT ON COLUMN sensor_ingest_batch.received_at IS '서비스 서버 수신 시각';
COMMENT ON COLUMN sensor_ingest_batch.overlapped_count IS '재발행 겹침으로 이미 저장된 줄이라 버린 원소 수';
COMMENT ON COLUMN sensor_ingest_batch.missing_before IS '같은 gw_boot_id 의 직전 최대 seq 와 사이에 빠진 묶음 수(게이트웨이 끊김)';
COMMENT ON COLUMN sensor_ingest_batch.request_hash IS '요청 본문 SHA-256. 같은 키에 다른 내용이 오면 거부';
COMMENT ON TABLE sensor_ingest_message IS '검증을 통과한 게이트웨이 JSONL 원소 하나. 측정·게이트웨이·서버 수신 시각을 따로 보존한다';
COMMENT ON COLUMN sensor_ingest_message.record_line IS '게이트웨이 JSONL 줄 번호. 원본 로그 추적·재발행 겹침 판정 키';
COMMENT ON COLUMN sensor_ingest_message.src IS 'session·node·dgram·marker·pin';
COMMENT ON COLUMN sensor_ingest_message.msg_type IS 'src=node 이면 펌웨어 msg.type(obs·hb 등), 아니면 src';
COMMENT ON COLUMN sensor_ingest_message.sensor_node_id IS 'observer_id 가 등록 센서이면 그 센서';
COMMENT ON COLUMN sensor_ingest_message.node_uid IS '원소의 observer_id(장치 ID). 기기 주소 원문이 아님';
COMMENT ON COLUMN sensor_ingest_message.device_boot_id IS '센서 boot_id';
COMMENT ON COLUMN sensor_ingest_message.device_ms IS '측정 시각: 센서 부팅 후 ms(t_dev_ms). 절대 시각이 아님';
COMMENT ON COLUMN sensor_ingest_message.gateway_at IS '게이트웨이 수신 시각(t_host_ms)';
COMMENT ON COLUMN sensor_ingest_message.body IS '게이트웨이 JSONL 원소 원본. 금지 키·MAC 형태 값이 없는 것만 저장';
COMMENT ON TABLE sensor_ingest_rejection IS '저장하지 않은 묶음·원소와 그 이유. 원본 내용은 남기지 않는다';
COMMENT ON COLUMN sensor_ingest_rejection.batch_id IS '원소 거부면 그 묶음, 묶음 전체 거부면 NULL';
COMMENT ON COLUMN sensor_ingest_rejection.gateway_id IS '형식이 맞을 때만 기록';
COMMENT ON COLUMN sensor_ingest_rejection.record_file IS '원소 거부면 그 게이트웨이 JSONL 파일 이름. 원본 줄 추적용';
COMMENT ON COLUMN sensor_ingest_rejection.record_line IS '원소 거부면 JSONL 줄 번호';
COMMENT ON COLUMN sensor_ingest_rejection.reason IS '거부 이유 코드(docs/sensor-ingest-api.md)';
COMMENT ON COLUMN sensor_ingest_rejection.node_uid IS '형식이 맞는 observer_id 만 기록';
COMMENT ON COLUMN sensor_ingest_batch.batch_id IS '묶음 ID';
COMMENT ON COLUMN sensor_ingest_batch.item_count IS '묶음의 원소 수';
COMMENT ON COLUMN sensor_ingest_batch.accepted_count IS '검증을 통과해 새로 저장한 원소 수';
COMMENT ON COLUMN sensor_ingest_batch.rejected_count IS '검증에서 거부한 원소 수';
COMMENT ON COLUMN sensor_ingest_message.message_id IS '저장 원소 ID';
COMMENT ON COLUMN sensor_ingest_message.batch_id IS '처음 이 줄을 받은 묶음';
COMMENT ON COLUMN sensor_ingest_message.gateway_id IS '게이트웨이 ID. 재발행 겹침 판정 키';
COMMENT ON COLUMN sensor_ingest_message.record_file IS '게이트웨이 JSONL 파일 이름. 재발행 겹침 판정 키';
COMMENT ON COLUMN sensor_ingest_rejection.rejection_id IS '거부 기록 ID';
COMMENT ON COLUMN sensor_ingest_rejection.received_at IS '서비스 서버 수신 시각';
