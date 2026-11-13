-- 배정 고사실 감독관이 사건을 현장에서 확인했다는 기록(PROCTOR_ACK)을 남길 수 있게 합니다.
-- 확인은 이력만 추가하며 사건 상태·분석 결과를 바꾸지 않습니다(HQ_ACK·HALLWAY_ACK와 같음).
ALTER TABLE event_action DROP CONSTRAINT ck_event_action_1;
ALTER TABLE event_action ADD CONSTRAINT ck_event_action_1 CHECK (action_type IN ('HQ_ACK','HALLWAY_ACK','PROCTOR_ACK','RELAY','FIELD_RESULT','CORRECTION'));
COMMENT ON COLUMN event_action.action_type IS '조치 종류. HQ_ACK / HALLWAY_ACK / PROCTOR_ACK / RELAY / FIELD_RESULT / CORRECTION';
