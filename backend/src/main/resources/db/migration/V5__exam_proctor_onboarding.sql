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
