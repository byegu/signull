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
