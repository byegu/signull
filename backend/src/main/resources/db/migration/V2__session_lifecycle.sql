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
