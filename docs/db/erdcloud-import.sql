-- ERDCloud 전용 생성 파일. 실행용 SQL이 아닙니다.
-- python docs/db/generate.py 로 재생성합니다. 직접 수정하지 않습니다.
-- CHECK, 부분 UNIQUE, PostgreSQL 기본값/인덱스는 Flyway 원본을 확인합니다.

CREATE TABLE `organization` (
    `organization_id` BIGINT NOT NULL COMMENT '기관 ID',
    `name` VARCHAR(100) NOT NULL COMMENT '기관명',
    `login_id` VARCHAR(100) NOT NULL COMMENT '기관 로그인 ID. UNIQUE. 시연에서는 사전 생성합니다.',
    `password_hash` VARCHAR(255) NOT NULL COMMENT '비밀번호 해시',
    `created_at` DATETIME NOT NULL COMMENT '생성 시각'
) COMMENT = '기관 계정';

CREATE TABLE `exam` (
    `exam_id` BIGINT NOT NULL COMMENT '시험 ID',
    `organization_id` BIGINT NOT NULL COMMENT '기관 ID',
    `name` VARCHAR(150) NOT NULL COMMENT '시험명',
    `exam_date` DATE NOT NULL COMMENT '시험 일자',
    `status` VARCHAR(20) NOT NULL COMMENT '시험 상태. PREPARING / READY / RUNNING / ENDED (구현 초안). 시험 집계 상태; 교시·세션 상세 상태와 구분. 집계 우선순위는 서비스 계약 참조',
    `created_at` DATETIME NOT NULL COMMENT '생성 시각'
) COMMENT = '시험';

CREATE TABLE `exam_period` (
    `period_id` BIGINT NOT NULL COMMENT '교시 ID',
    `exam_id` BIGINT NOT NULL COMMENT '시험 ID',
    `period_no` INTEGER NOT NULL COMMENT '교시 순서. UNIQUE(exam_id, period_no)',
    `name` VARCHAR(100) NOT NULL COMMENT '교시명',
    `scheduled_start` DATETIME NOT NULL COMMENT '예정 시작',
    `scheduled_end` DATETIME NOT NULL COMMENT '예정 종료',
    `status` VARCHAR(20) NOT NULL COMMENT '교시 상태. PREPARING / READY / STARTING / RUNNING / STOPPING / ENDED; 세션 상태 집계'
) COMMENT = '교시';

CREATE TABLE `exam_room` (
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실 ID',
    `organization_id` BIGINT NOT NULL COMMENT '기관 ID',
    `name` VARCHAR(100) NOT NULL COMMENT '고사실명',
    `layout_json` JSON NOT NULL COMMENT '공간·좌석·구역 배치. schemaVersion, 단위 m, 원점, 벽·문·책상·좌석·수거함. 좌석 ID는 수정 시 유지',
    `layout_version` INTEGER NOT NULL COMMENT '배치 버전. 낙관적 잠금. 저장할 때 증가',
    `layout_confirmed` BOOLEAN NOT NULL COMMENT '배치 검토 완료',
    `updated_at` DATETIME NOT NULL COMMENT '수정 시각'
) COMMENT = '고사실·현재 배치';

CREATE TABLE `room_scan` (
    `scan_id` BIGINT NOT NULL COMMENT '스캔 작업 ID',
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실 ID',
    `file_key` VARCHAR(500) NOT NULL COMMENT '원본 파일 경로',
    `status` VARCHAR(20) NOT NULL COMMENT '분석 상태. QUEUED / RUNNING / SUCCEEDED / FAILED',
    `base_layout_version` INTEGER NOT NULL COMMENT '요청 당시 배치 버전',
    `result_json` JSON NULL COMMENT '배치 초안·경고. 사용자 적용 전까지 현재 배치에 자동 반영하지 않음',
    `error_code` VARCHAR(60) NULL COMMENT '실패 코드',
    `created_at` DATETIME NOT NULL COMMENT '요청 시각',
    `completed_at` DATETIME NULL COMMENT '완료 시각'
) COMMENT = '공간 스캔 작업';

CREATE TABLE `exam_room_session` (
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `period_id` BIGINT NOT NULL COMMENT '교시 ID',
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실 ID',
    `state` VARCHAR(20) NOT NULL COMMENT '진행 상태. PREPARING / READY / STARTING / RUNNING / STOPPING / ENDED',
    `config_snapshot` JSON NULL COMMENT '시험 당시 배치·센서. PREPARING에서는 NULL 가능. READY 전 확정하고 이후 불변. 배치·좌석·구역·센서 DB ID/UID·좌표·수신 설정·규칙 버전 포함',
    `baseline_json` JSON NULL COMMENT '기준선 측정·검토 결과. 미측정이면 NULL. 단계별 측정·검토 상태·configVersion·valid 포함. EMPTY_ROOM과 AFTER_COLLECTION은 같은 세션 신호 키 범위 사용',
    `control_json` JSON NOT NULL COMMENT '분석 제어·동기화 상태. 세션 명령의 commandId→type,payloadHash,state,attempts,ack,error 기록. START/STOP/BASELINE/TEST를 한 lastCommand로 덮어쓰지 않음. 전용 명령 테이블은 검토 후보',
    `data_kind` VARCHAR(20) NOT NULL COMMENT '실측·재생·합성 구분. LIVE / REPLAY / SYNTHETIC',
    `version` INTEGER NOT NULL COMMENT '동시 수정 버전',
    `started_at` DATETIME NULL COMMENT '실제 시작',
    `ended_at` DATETIME NULL COMMENT '종료 기준 시각'
) COMMENT = '고사실 탐지 세션';

CREATE TABLE `exam_operator` (
    `operator_id` BIGINT NOT NULL COMMENT '담당자 ID',
    `exam_id` BIGINT NOT NULL COMMENT '시험 ID',
    `name` VARCHAR(60) NOT NULL COMMENT '담당자명',
    `role` VARCHAR(20) NOT NULL COMMENT '업무 역할. HQ / HALLWAY / PROCTOR. 기관 회원과 별개의 시험 담당자',
    `contact` VARCHAR(150) NULL COMMENT '내선·무전 연락',
    `credential_hash` VARCHAR(255) NULL COMMENT '접속 자격 해시. 접속 방식 미정. 개인 코드 채택 시만 사용; 원문 저장 금지',
    `access_policy_json` JSON NOT NULL COMMENT '접속 기간·범위. 교시 제한·폐기 상태·인증 버전. 방식은 미정',
    `created_at` DATETIME NOT NULL COMMENT '등록 시각'
) COMMENT = '시험 운영 담당자';

CREATE TABLE `operator_room` (
    `assignment_id` BIGINT NOT NULL COMMENT '배정 ID',
    `operator_id` BIGINT NOT NULL COMMENT '담당자 ID',
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실 ID',
    `validity_json` JSON NOT NULL COMMENT '교시·기간 제한. 빈 객체면 해당 시험 전체. 교시 제한 형식은 API 계약 참조',
    `assigned_by` BIGINT NOT NULL COMMENT '배정한 기관 ID. 기관 인증 주체; operator와 room은 같은 기관이어야 함'
) COMMENT = '담당 고사실 배정';

CREATE TABLE `sensor_node` (
    `sensor_node_id` BIGINT NOT NULL COMMENT '센서 ID',
    `organization_id` BIGINT NOT NULL COMMENT '기관 ID',
    `exam_room_id` BIGINT NULL COMMENT '현재 설치 고사실 ID',
    `node_uid` VARCHAR(100) NOT NULL COMMENT '하드웨어 고유 ID. UNIQUE; 인증된 노드만 등록',
    `label` VARCHAR(30) NOT NULL COMMENT '설치 위치 이름',
    `placement_json` JSON NOT NULL COMMENT '좌표·높이·설정. x,y,z(m), enabled, 제외 사유. 과거 세션은 snapshot 사용',
    `capabilities_json` JSON NOT NULL COMMENT '지원 기능·펌웨어. schemaVersion, boardModel, boardRevision, firmwareVersion, compiledIdfVersion, hardware/validated capabilities 분리. C3 LED 식별 기본 false; BLE 채널은 미제공 시 NULL',
    `status` VARCHAR(20) NOT NULL COMMENT '연결 상태. ONLINE / DELAYED / OFFLINE / UNKNOWN',
    `heartbeat_at` DATETIME NULL COMMENT '마지막 생존 응답. 노드가 보고한 heartbeat 시각(UTC). 생존 판정은 서버 수신 last_seen_at 사용; 노드 시각을 신뢰하여 온라인 판정하지 않음',
    `observed_at` DATETIME NULL COMMENT '마지막 실제 관측 시각. 정규화된 실제 신호 관측 시각. 관측이 없어도 heartbeat 수신이면 노드는 생존할 수 있음',
    `last_seen_at` DATETIME NULL COMMENT '서버 생존 응답 수신 시각. 인증·UID·boot/sequence 검증한 heartbeat를 서버가 받은 UTC 시각. 지연·오프라인 판정 기준'
) COMMENT = '센서·현재 설치 위치';

CREATE TABLE `allowed_device` (
    `allowed_device_id` BIGINT NOT NULL COMMENT '허용 등록 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `signal_key` VARCHAR(128) NOT NULL COMMENT '세션 범위 신호 키',
    `signal_type` VARCHAR(20) NOT NULL COMMENT '관측 프로토콜',
    `label` VARCHAR(100) NOT NULL COMMENT '기기 설명',
    `reason` TEXT NOT NULL COMMENT '등록 사유',
    `registered_by` BIGINT NULL COMMENT '등록한 담당자 ID. 세션 접근 권한 확인. 없으면 등록 주체 스냅샷에 기관 정보 기록',
    `actor_json` JSON NOT NULL COMMENT '등록 주체 기록',
    `registered_at` DATETIME NOT NULL COMMENT '등록 시각',
    `revoked_at` DATETIME NULL COMMENT '해제 시각'
) COMMENT = '세션 허용 신호';

CREATE TABLE `detection_event` (
    `detection_event_id` BIGINT NOT NULL COMMENT '사건 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `source_event_id` VARCHAR(100) NOT NULL COMMENT '분석 서버 사건 키. UNIQUE(session_id,source_event_id); 콜백 재전송 중복 방지',
    `revision` INTEGER NOT NULL COMMENT '분석 결과 버전',
    `signal_key` VARCHAR(128) NOT NULL COMMENT '세션 범위 신호 키',
    `severity` VARCHAR(20) NOT NULL COMMENT '의심 등급. INFO / SUSPICIOUS / HIGH; 기준은 실측 후 확정',
    `status` VARCHAR(20) NOT NULL COMMENT '처리 상태. OPEN / REVIEWING / RELAYED / CLOSED',
    `field_result` VARCHAR(30) NULL COMMENT '현장 확인 결과. DEVICE_FOUND / NO_DEVICE / INCONCLUSIVE 후보. 부정행위 확정 아님',
    `analysis_json` JSON NOT NULL COMMENT '신호 근거·위치 후보. 프로토콜,RSSI,사용 센서,후보 좌석/구역,미산출 이유,rule/model 버전,검증 범위',
    `first_observed_at` DATETIME NOT NULL COMMENT '최초 관측',
    `last_observed_at` DATETIME NOT NULL COMMENT '최근 관측',
    `updated_at` DATETIME NOT NULL COMMENT '수정 시각',
    `version` BIGINT NOT NULL COMMENT '사건 자원 버전. 분석 갱신·운영 조치 때 원자적으로 증가. revision은 분석 전용. DTO eventVersion, WS resourceVersion에 매핑'
) COMMENT = '의심 신호 사건';

CREATE TABLE `event_action` (
    `event_action_id` BIGINT NOT NULL COMMENT '조치 ID',
    `detection_event_id` BIGINT NOT NULL COMMENT '사건 ID',
    `request_id` VARCHAR(36) NOT NULL COMMENT '중복 방지 요청 ID. UNIQUE(detection_event_id,request_id)',
    `action_type` VARCHAR(30) NOT NULL COMMENT '조치 종류. HQ_ACK / HALLWAY_ACK / RELAY / FIELD_RESULT / CORRECTION',
    `recorder_operator_id` BIGINT NULL COMMENT '기록 담당자 ID',
    `actor_json` JSON NOT NULL COMMENT '실제 수행자·수신자. 이름,역할,담당자 ID(있을 때),전달 채널. 실제 확인자와 기록자를 구분',
    `result_value` VARCHAR(30) NULL COMMENT '현장 결과',
    `note` TEXT NULL COMMENT '메모·정정 사유',
    `corrects_action_id` BIGINT NULL COMMENT '정정 대상 조치 ID. 동일 사건의 기존 조치만 지정; 원본 삭제 금지',
    `acted_at` DATETIME NOT NULL COMMENT '실제 수행 시각',
    `recorded_at` DATETIME NOT NULL COMMENT '시스템 기록 시각',
    `recorder_organization_id` BIGINT NULL COMMENT '기록 기관 ID'
) COMMENT = '사건 확인·전달·결과 이력';

CREATE TABLE `sensor_fault` (
    `sensor_fault_id` BIGINT NOT NULL COMMENT '장애 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `sensor_node_id` BIGINT NOT NULL COMMENT '센서 ID',
    `fault_type` VARCHAR(30) NOT NULL COMMENT '장애 유형',
    `started_at` DATETIME NOT NULL COMMENT '발생 시각',
    `recovered_at` DATETIME NULL COMMENT '복구 시각',
    `acknowledgement_json` JSON NULL COMMENT '확인 주체·시각',
    `detail_json` JSON NOT NULL COMMENT '장애·제외 근거. 의심 사건 건수에 포함하지 않음'
) COMMENT = '센서 장애 이력';

CREATE TABLE `exam_report` (
    `exam_report_id` BIGINT NOT NULL COMMENT '리포트 ID',
    `session_id` BIGINT NOT NULL COMMENT '세션 ID',
    `revision_no` INTEGER NOT NULL COMMENT '리포트 개정 번호. UNIQUE(session_id,revision_no)',
    `status` VARCHAR(20) NOT NULL COMMENT '생성 상태. QUEUED / COMPLETED / FAILED. 리포트 JSON 생성 상태. PDF 생성 여부는 pdf_key와 별개; API 예시와 통일',
    `summary_json` JSON NOT NULL COMMENT '집계·조건·기록 스냅샷. 의심 사건과 센서 장애 분리. 종료 후 정정은 새 개정판 생성',
    `pdf_key` VARCHAR(500) NULL COMMENT 'PDF 파일 경로',
    `closed_at` DATETIME NOT NULL COMMENT '집계 종료 기준',
    `generated_at` DATETIME NULL COMMENT '생성 시각'
) COMMENT = '고사실·교시 리포트';

CREATE TABLE `session_preparation_evidence` (
    `session_id` BIGINT NOT NULL COMMENT '고사실 세션',
    `report_id` VARCHAR(36) NOT NULL COMMENT '준비 보고 UUID',
    `payload_hash` VARCHAR(64) NOT NULL COMMENT '보고 내용 정규화 해시',
    `config_hash` VARCHAR(64) NOT NULL COMMENT '검사한 구성 해시',
    `report_json` JSON NOT NULL COMMENT '인증된 노드·두 단계 측정·분석 준비 증거',
    `accepted_version` INTEGER NOT NULL COMMENT '접수 이후 세션 버전. 최신 증거 선택 기준',
    `prior_baseline_json` JSON NULL COMMENT '교체 전 기준선 원문 보존. 공개 응답에 포함하지 않음',
    `accepted_at` DATETIME NOT NULL COMMENT '서비스 서버 접수 시각'
) COMMENT = '분석 서비스 준비 증거의 불변 이력';

CREATE TABLE `period_control_request` (
    `request_record_id` BIGINT NOT NULL COMMENT '접수 레코드',
    `period_id` BIGINT NOT NULL COMMENT '대상 교시',
    `command_id` VARCHAR(36) NOT NULL COMMENT '교시 범위 클라이언트 명령 UUID',
    `operation` VARCHAR(10) NOT NULL COMMENT '시작 또는 종료',
    `generation` BIGINT NOT NULL COMMENT '교시 단조 증가 제어 세대',
    `payload_hash` VARCHAR(64) NOT NULL COMMENT '요청 동일성 해시',
    `receipt_json` JSON NOT NULL COMMENT '최초 접수 영수증. 중복 요청에 재사용',
    `actor_json` JSON NOT NULL COMMENT '접수한 본부 담당자',
    `accepted_at` DATETIME NOT NULL COMMENT '서비스 서버 접수 시각',
    `effective_at` DATETIME NULL COMMENT '교시 공통 종료 기준 시각'
) COMMENT = '교시 제어의 영속 접수';

CREATE TABLE `session_control_command` (
    `command_id` VARCHAR(36) NOT NULL COMMENT '고정 세션 명령 UUID',
    `request_record_id` BIGINT NOT NULL COMMENT '부모 교시 접수',
    `session_id` BIGINT NOT NULL COMMENT '대상 고사실 세션',
    `generation` BIGINT NOT NULL COMMENT '명령 제어 세대',
    `config_hash` VARCHAR(64) NOT NULL COMMENT '고정 구성 해시',
    `operation` VARCHAR(10) NOT NULL COMMENT '시작 또는 종료',
    `state` VARCHAR(20) NOT NULL COMMENT '전송·적용 상태. 세션 진행 상태와 구분',
    `payload_json` JSON NOT NULL COMMENT '재전송해도 바뀌지 않는 명령 본문',
    `attempts` INTEGER NOT NULL COMMENT '전체 전송 시도 횟수',
    `round_attempts` INTEGER NOT NULL COMMENT '마지막 수동 재시도 이후 횟수',
    `next_attempt_at` DATETIME NOT NULL COMMENT '다음 전송 또는 ACK 대기 만료',
    `lease_id` VARCHAR(36) NULL COMMENT '전송 작업자 임대 UUID',
    `lease_until` DATETIME NULL COMMENT '임대 만료. 서버 재시작 후 회수',
    `last_error` VARCHAR(64) NULL COMMENT '안전한 전송·적용 오류 코드',
    `result_hash` VARCHAR(64) NULL COMMENT '확정 적용 결과 동일성 해시',
    `result_json` JSON NULL COMMENT '인증된 결과. 원시 관측과 자격은 제외',
    `created_at` DATETIME NOT NULL COMMENT '서비스 서버 명령 생성 시각'
) COMMENT = '세션별 전송·적용 명령';

CREATE TABLE `exam_room_cloud` (
    `exam_room_id` BIGINT NOT NULL COMMENT '고사실',
    `point_count` INTEGER NOT NULL COMMENT '점 수',
    `positions` LONGBLOB NOT NULL COMMENT '점 좌표 int16 little-endian mm (x 오른쪽, y 뒤쪽, z 위) × 점 수',
    `colors` LONGBLOB NOT NULL COMMENT '점 색 uint8 RGB × 점 수',
    `board_json` JSON NULL COMMENT '앞 칠판 가운데 [x, y] m (못 찾으면 null)',
    `updated_at` DATETIME NOT NULL COMMENT '마지막 저장 시각'
) COMMENT = '영상 등록으로 재구성한 고사실 3D 점군 (화면 배경용, 분석 입력 아님)';

CREATE TABLE `exam_invitation` (
    `exam_id` BIGINT NOT NULL COMMENT '초대를 발급한 시험',
    `code_digest` VARCHAR(64) NOT NULL COMMENT '정규화한 공용 초대 코드의 SHA-256 다이제스트',
    `issued_by` BIGINT NOT NULL COMMENT '현재 초대를 발급한 기관 계정',
    `issued_at` DATETIME NOT NULL COMMENT '현재 초대 발급 시각',
    `expires_at` DATETIME NOT NULL COMMENT '현재 초대 만료 시각',
    `revoked_at` DATETIME NULL COMMENT '현재 초대 폐기 시각. 유효하면 NULL'
) COMMENT = '시험별 현재 공용 초대. 원문 대신 SHA-256 다이제스트만 보관';

CREATE TABLE `exam_proctor_registration` (
    `operator_id` BIGINT NOT NULL COMMENT '시험 소속 감독관',
    `status` VARCHAR(20) NOT NULL COMMENT 'PENDING 승인 대기, APPROVED 승인, REVOKED 해제',
    `code_digest` VARCHAR(64) NOT NULL COMMENT '정규화한 개인 접속 코드의 SHA-256 다이제스트',
    `credential_version` VARCHAR(36) NOT NULL COMMENT '코드 재발급과 해제 시 교체하는 JWT 자격 버전',
    `created_at` DATETIME NOT NULL COMMENT '최초 등록 시각',
    `expires_at` DATETIME NOT NULL COMMENT '현재 개인 자격 만료 시각',
    `version` INTEGER NOT NULL COMMENT '본부 관리 요청의 낙관적 잠금 버전',
    `changed_by` BIGINT NULL COMMENT '마지막 승인·해제·개인 코드 재발급을 실행한 기관 계정. 최초 가입은 NULL',
    `updated_at` DATETIME NOT NULL COMMENT '가입 또는 마지막 관리 변경 시각'
) COMMENT = '공개 초대 가입 감독관의 승인 상태와 개인 자격. 동명이인 허용';

CREATE TABLE `sensor_ingest_batch` (
    `batch_id` BIGINT NOT NULL COMMENT '묶음 ID',
    `gateway_id` VARCHAR(32) NOT NULL COMMENT '현장 게이트웨이 ID. MQTT 토픽의 gatewayId',
    `gw_boot_id` VARCHAR(32) NOT NULL COMMENT '게이트웨이 프로세스 시작마다 바뀌는 값',
    `seq` BIGINT NOT NULL COMMENT '같은 gw_boot_id 안에서 PUBLISH 마다 1씩 늘어나는 번호',
    `data_kind` VARCHAR(20) NOT NULL COMMENT 'LIVE 실장비, REPLAY 저장 로그 재생, SYNTHETIC 시뮬레이터',
    `record_file` VARCHAR(128) NOT NULL COMMENT '게이트웨이 로컬 JSONL 파일 이름(경로 없음). 원본 추적용',
    `record_from` BIGINT NOT NULL COMMENT '이 묶음 첫 원소의 JSONL 줄 번호(0부터)',
    `published_at` DATETIME NOT NULL COMMENT '게이트웨이 발행 시각(t_publish_ms)',
    `received_at` DATETIME NOT NULL COMMENT '서비스 서버 수신 시각',
    `item_count` INTEGER NOT NULL COMMENT '묶음의 원소 수',
    `accepted_count` INTEGER NOT NULL COMMENT '검증을 통과해 새로 저장한 원소 수',
    `overlapped_count` INTEGER NOT NULL COMMENT '재발행 겹침으로 이미 저장된 줄이라 버린 원소 수',
    `rejected_count` INTEGER NOT NULL COMMENT '검증에서 거부한 원소 수',
    `missing_before` BIGINT NOT NULL COMMENT '같은 gw_boot_id 의 직전 최대 seq 와 사이에 빠진 묶음 수(게이트웨이 끊김)',
    `request_hash` VARCHAR(64) NOT NULL COMMENT '요청 본문 SHA-256. 같은 키에 다른 내용이 오면 거부'
) COMMENT = '분석 서버가 넘긴 게이트웨이 MQTT up 묶음 하나. (gateway_id, gw_boot_id, seq) 로 재전송을 한 번만 받는다';

CREATE TABLE `sensor_ingest_message` (
    `message_id` BIGINT NOT NULL COMMENT '저장 원소 ID',
    `batch_id` BIGINT NOT NULL COMMENT '처음 이 줄을 받은 묶음',
    `gateway_id` VARCHAR(32) NOT NULL COMMENT '게이트웨이 ID. 재발행 겹침 판정 키',
    `record_file` VARCHAR(128) NOT NULL COMMENT '게이트웨이 JSONL 파일 이름. 재발행 겹침 판정 키',
    `record_line` BIGINT NOT NULL COMMENT '게이트웨이 JSONL 줄 번호. 원본 로그 추적·재발행 겹침 판정 키',
    `src` VARCHAR(20) NOT NULL COMMENT 'session·node·dgram·marker·pin',
    `msg_type` VARCHAR(20) NOT NULL COMMENT 'src=node 이면 펌웨어 msg.type(obs·hb 등), 아니면 src',
    `sensor_node_id` BIGINT NULL COMMENT 'observer_id 가 등록 센서이면 그 센서',
    `node_uid` VARCHAR(100) NULL COMMENT '원소의 observer_id(장치 ID). 기기 주소 원문이 아님',
    `device_boot_id` VARCHAR(32) NULL COMMENT '센서 boot_id',
    `device_ms` BIGINT NULL COMMENT '측정 시각: 센서 부팅 후 ms(t_dev_ms). 절대 시각이 아님',
    `gateway_at` DATETIME NOT NULL COMMENT '게이트웨이 수신 시각(t_host_ms)',
    `body` JSON NOT NULL COMMENT '게이트웨이 JSONL 원소 원본. 금지 키·MAC 형태 값이 없는 것만 저장'
) COMMENT = '검증을 통과한 게이트웨이 JSONL 원소 하나. 측정·게이트웨이·서버 수신 시각을 따로 보존한다';

CREATE TABLE `sensor_ingest_rejection` (
    `rejection_id` BIGINT NOT NULL COMMENT '거부 기록 ID',
    `batch_id` BIGINT NULL COMMENT '원소 거부면 그 묶음, 묶음 전체 거부면 NULL',
    `gateway_id` VARCHAR(32) NULL COMMENT '형식이 맞을 때만 기록',
    `record_file` VARCHAR(128) NULL COMMENT '원소 거부면 그 게이트웨이 JSONL 파일 이름. 원본 줄 추적용',
    `record_line` BIGINT NULL COMMENT '원소 거부면 JSONL 줄 번호',
    `reason` VARCHAR(40) NOT NULL COMMENT '거부 이유 코드(docs/sensor-ingest-api.md)',
    `node_uid` VARCHAR(100) NULL COMMENT '형식이 맞는 observer_id 만 기록',
    `received_at` DATETIME NOT NULL COMMENT '서비스 서버 수신 시각'
) COMMENT = '저장하지 않은 묶음·원소와 그 이유. 원본 내용은 남기지 않는다';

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
ALTER TABLE exam_room_cloud ADD CONSTRAINT pk_exam_room_cloud PRIMARY KEY (exam_room_id);
ALTER TABLE exam_room_cloud ADD CONSTRAINT fk_cloud_room FOREIGN KEY (exam_room_id) REFERENCES exam_room (exam_room_id) ON DELETE CASCADE;
ALTER TABLE event_action ADD CONSTRAINT fk_event_action_recorder_organization FOREIGN KEY (recorder_organization_id) REFERENCES organization (organization_id);
ALTER TABLE exam_invitation ADD CONSTRAINT pk_exam_invitation PRIMARY KEY (exam_id);
ALTER TABLE exam_invitation ADD CONSTRAINT fk_exam_invitation_exam FOREIGN KEY (exam_id) REFERENCES exam (exam_id);
ALTER TABLE exam_invitation ADD CONSTRAINT fk_exam_invitation_issuer FOREIGN KEY (issued_by) REFERENCES organization (organization_id);
ALTER TABLE exam_invitation ADD CONSTRAINT uq_exam_invitation_digest UNIQUE (code_digest);
ALTER TABLE exam_proctor_registration ADD CONSTRAINT pk_exam_proctor_registration PRIMARY KEY (operator_id);
ALTER TABLE exam_proctor_registration ADD CONSTRAINT fk_exam_proctor_registration_operator FOREIGN KEY (operator_id) REFERENCES exam_operator (operator_id);
ALTER TABLE exam_proctor_registration ADD CONSTRAINT fk_exam_proctor_registration_actor FOREIGN KEY (changed_by) REFERENCES organization (organization_id);
ALTER TABLE exam_proctor_registration ADD CONSTRAINT uq_exam_proctor_registration_digest UNIQUE (code_digest);
ALTER TABLE sensor_ingest_batch ADD CONSTRAINT pk_sensor_ingest_batch PRIMARY KEY (batch_id);
ALTER TABLE sensor_ingest_batch ADD CONSTRAINT uq_sensor_ingest_batch_key UNIQUE (gateway_id, gw_boot_id, seq);
ALTER TABLE sensor_ingest_message ADD CONSTRAINT pk_sensor_ingest_message PRIMARY KEY (message_id);
ALTER TABLE sensor_ingest_message ADD CONSTRAINT fk_sensor_ingest_message_batch FOREIGN KEY (batch_id) REFERENCES sensor_ingest_batch (batch_id);
ALTER TABLE sensor_ingest_message ADD CONSTRAINT fk_sensor_ingest_message_node FOREIGN KEY (sensor_node_id) REFERENCES sensor_node (sensor_node_id);
ALTER TABLE sensor_ingest_message ADD CONSTRAINT uq_sensor_ingest_message_line UNIQUE (gateway_id, record_file, record_line);
ALTER TABLE sensor_ingest_rejection ADD CONSTRAINT pk_sensor_ingest_rejection PRIMARY KEY (rejection_id);
ALTER TABLE sensor_ingest_rejection ADD CONSTRAINT fk_sensor_ingest_rejection_batch FOREIGN KEY (batch_id) REFERENCES sensor_ingest_batch (batch_id);
