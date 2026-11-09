-- 기관 계정이 본부이며 기존 담당자 기록은 원본 그대로 유지합니다.
ALTER TABLE event_action ADD COLUMN recorder_organization_id BIGINT;
ALTER TABLE event_action ALTER COLUMN recorder_operator_id DROP NOT NULL;
ALTER TABLE event_action ADD CONSTRAINT fk_event_action_recorder_organization FOREIGN KEY (recorder_organization_id) REFERENCES organization (organization_id);
ALTER TABLE event_action ADD CONSTRAINT ck_event_action_single_recorder CHECK ((recorder_operator_id IS NOT NULL) <> (recorder_organization_id IS NOT NULL));
COMMENT ON COLUMN event_action.recorder_organization_id IS '기록 기관 ID';
COMMENT ON COLUMN event_action.recorder_operator_id IS '기록 담당자 ID';
