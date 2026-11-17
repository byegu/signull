-- 센서 묶음을 저장한 뒤 실제로 들어간 줄 수를 batch_id 로 세는데(SensorIngestService) 인덱스가 없어
-- 묶음마다 표 전체를 훑었다(개발 서버 약 1,000만 행·7.5GB, 1회 약 3.7초) (S15P31B104-228).
-- CONCURRENTLY 는 Flyway 의 트랜잭션 잠금과 서로 기다려 멈추므로 쓰지 않는다. 큰 개발 DB 는 같은 이름으로
-- CREATE INDEX CONCURRENTLY 를 먼저 손으로 만들어 두었고 여기서는 IF NOT EXISTS 로 건너뛴다.
CREATE INDEX IF NOT EXISTS ix_sensor_ingest_message_batch ON sensor_ingest_message (batch_id);
