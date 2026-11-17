# LR-14 노트북 시계 차이

- 심각도: 중간 · 의심 · 해결: 현장 작업 + 점검 도구(lab-readiness MR)
- 근거: 노트북이 +5 s 넘게 빠르면 heartbeat 400(`application.yml:83` clock-skew PT5S, `SensorHeartbeatService.java:112`), 원본 저장 `future_host_time`.
  −120 s 넘게 느리면 분석기가 전부 `stale_backlog`(`ingest/pipeline.py`, 기본 MAX_LAG 120 s).
- 해결 계획: (현장) 측정 전 `w32tm /resync`. (도구) `lab_check.py preflight` 에 서버 `Date` 헤더와 노트북 시계 차이 점검(P9: |차이| ≤ 2 s PASS, ≤ 5 s WARN, 초과 FAIL).
