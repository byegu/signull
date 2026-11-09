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
