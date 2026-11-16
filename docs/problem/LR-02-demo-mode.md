# LR-02 시연 모드가 꺼지면 활성 고사실 0

- 심각도: 높음 · 확정(코드) · 해결: 서버 작업 + 점검 도구, 근본 해결은 팀 결정
- 증상: 분석기 `/status` rooms 0, `room_started`·`event_sent` 없음. 사건 콜백도 409.
- 근거: 활성 고사실은 STARTING/RUNNING/STOPPING 세션만(`ActiveRoomsService.java`), 교시 시작은 READY 필요(`LifecycleService.java:58`),
  READY 는 `PUT /internal/v1/sessions/{id}/preparation-evidence`(`InternalControlController.java:14`)로만 되는데 이 요청을 보내는 코드가 저장소에 없음(재확인 완료).
  `AnalysisEventCallbackService.java:95-97` 은 시연 모드가 아니면 비활성 세션 사건을 409.
- 확인: 서버 `grep -c '^SIGNULL_DEMO_OPEN=true$' .env` → 1, 분석기 로그 `context_changed` 의 rooms ≥ 1.
- 해결 계획
  1. (서버, 측정 전) `.env` 에 `SIGNULL_DEMO_OPEN=true` → `docker compose up -d api`.
  2. (도구) `lab_check.py server` 에 분석기 문맥 고사실 수(context_changed/status rooms) 점검 추가 — 0 이면 FAIL, 조치 "SIGNULL_DEMO_OPEN".
  3. (팀 결정) 준비 증거를 누가 보낼지(분석기가 센서·맵 준비를 확인해 PUT?) — 실전 경로의 빈칸. 별도 이슈로 설계.
