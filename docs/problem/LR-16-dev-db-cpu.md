# LR-16 센서 수신이 표 전체를 훑어 개발 DB가 CPU를 차지, 분석기 판정이 느림

- 심각도: 높음 · 확정(측정) · 해결: 개발 DB 인덱스(서버 작업, 2026-11-17) + 저장소 MR !192 (S15P31B104-228) · 상태: 해결, 판정 속도 재측정은 센서 재가동 때
- 증상
  - 개발 서버(4코어) 부하 평균 6~9.
  - 개발 postgres CPU 120~236%.
  - 안경 분석기 판정 시간 `inference_ms` p50 582 ms·p95 1,057 ms, 판정 대기 중 버린 묶음 `detect_dropped` 91.
- 근거
  - 센서 묶음을 저장할 때마다 `SensorIngestService` 가 `SELECT count(*) FROM sensor_ingest_message WHERE batch_id=?` 를 실행한다(`backend/.../control/SensorIngestService.java:104`). 드라이버가 일괄 저장 결과를 `SUCCESS_NO_INFO` 로 줄 수 있어 실제로 들어간 줄을 센다.
  - `sensor_ingest_message` 의 인덱스는 `message_id`·`(gateway_id, record_file, record_line)`·`(sensor_node_id, gateway_at)` 셋뿐이었다(V6). `batch_id` 인덱스가 없었다.
  - 개발 DB 의 이 표는 약 1,000만 행·7.5 GB였다. 쿼리 1회에 약 3.7초 걸렸고, 표 전체를 51,527번 훑어 약 920억 행을 읽었다(`pg_stat_user_tables.seq_tup_read`).
  - 분석기는 `cpus: 1.0`·`OMP_NUM_THREADS=1` 이었다. LightGBM 예측은 번들 기본값 `predict_n_jobs=4` 로 스레드 4개를 띄워, CPU 1개 몫 안에서 서로 밀렸다.
  - 같은 서버의 GitLab 러너가 통합 테스트용 postgres 컨테이너를 띄워 각각 CPU 76~89% 를 썼다(측정 시점).
- 해결
  1. (서버, 2026-11-17) 개발 DB 에 쓰기를 막지 않게 인덱스를 먼저 만들었다(34초).
     ```sql
     CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_sensor_ingest_message_batch ON sensor_ingest_message (batch_id);
     ```
  2. (MR !192) `V9__sensor_ingest_batch_index.sql`: 같은 인덱스를 `CREATE INDEX IF NOT EXISTS` 로 만든다. 개발 DB 는 1에서 만들어 건너뛴다.
     - 마이그레이션에 `CONCURRENTLY` 를 쓰면 Flyway 의 트랜잭션 잠금과 서로 기다려 멈춘다(로컬 통합 테스트가 10분 넘게 멈춤). 그래서 쓰지 않는다. 큰 표에 인덱스를 더할 때는 1처럼 서버에서 먼저 만든다.
     - 운영 DB 의 이 표 크기는 확인하지 못했다(조회 권한 없음).
  3. (MR !192) `infra/compose.server.yml`: postgres `cpus: 1.5`(운영 postgres 도 같은 파일), 분석기 `cpus: 1.0 → 2.0`·`OMP_NUM_THREADS: 1 → 2`.
  4. (MR !192) 분석기가 LightGBM 예측 스레드를 `OMP_NUM_THREADS` 에 맞춘다(`ai/glasses-pipeline/glasspipe/app.py` `_default_detector`). 값이 없으면 번들 설정을 쓴다.
- 결과(2026-11-17, MR !192 develop 배포 뒤)

  | 항목 | 이전 | 이후 |
  |---|---|---|
  | `count(*) … WHERE batch_id=?` 1회 | 약 3.7초(표 전체 훑기) | 약 1 ms(`Index Only Scan using ix_sensor_ingest_message_batch`, 218줄 묶음) |
  | 표 전체 훑기 횟수 | 51,527 | 그대로(늘지 않음). 인덱스 사용 565회 |
  | 개발 postgres CPU | 120~236% | 0.7~1.6% |
  | 서버 부하 평균 | 6~9 | 2.5 |
  | 분석기 CPU 한도·스레드 | 1.0·1 | 2.0·2 |
  | 분석기 판정 시간 | p50 582 ms·p95 1,057 ms | **미측정**(배포 뒤 센서 신호 없음) |

- 확인 방법
  ```bash
  cd /srv/signull/dev
  # 분석기 판정 시간·버린 묶음(1분마다 상태 로그). inference_ms p50·p95 가 위 이전 값보다 낮고 detect_dropped 가 늘지 않는지
  sudo -u gitlab-runner docker compose logs --since 10m glasses-analyzer | grep '"status"' | tail -3
  # CPU 한도·스레드
  sudo docker inspect -f '{{.HostConfig.NanoCpus}}' signull-dev-glasses-analyzer-1 signull-dev-postgres-1   # 2000000000, 1500000000
  sudo docker stats --no-stream --format '{{.Name}} cpu={{.CPUPerc}}'
  ```
  ```sql
  -- 인덱스를 쓰는지(Index Only Scan) · 표 전체 훑기가 늘지 않는지
  EXPLAIN (ANALYZE) SELECT count(*) FROM sensor_ingest_message WHERE batch_id=(SELECT max(batch_id) FROM sensor_ingest_batch);
  SELECT idx_scan, last_idx_scan FROM pg_stat_user_indexes WHERE indexrelname='ix_sensor_ingest_message_batch';
  SELECT seq_scan FROM pg_stat_user_tables WHERE relname='sensor_ingest_message';
  ```
- 남은 일
  - 센서를 다시 켜면 분석기 판정 시간을 위 이전 값과 비교한다.
  - CI 러너가 같은 서버에서 통합 테스트용 postgres 를 띄우는 부하는 그대로다. 분석기가 계속 느리면 러너 동시 실행 수를 줄이거나 러너를 다른 서버로 옮긴다(팀 결정).
  - `sensor_ingest_message` 는 보관 기간 없이 계속 쌓인다. 보관·정리 정책은 아직 없다(팀 결정).
- 담당: 서버(인덱스·배포 확인), BE·인프라(MR !192).
