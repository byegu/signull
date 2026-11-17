# LR-09 교시 중 감독관 센서 조회 권한이 빠짐

- 심각도: 높음(시연 모드 꺼짐일 때) · 확정 · 해결: 시연 모드로 회피, 권한 변경은 팀 결정
- 근거: 진행 중이면 `AccessPolicy.java:123-126,152-158` 가 PREPARATION_WRITE·SENSOR_READ 를 뺌(남는 권한 `:22` PROCTOR_LIVE). 센서 목록은 SENSOR_READ 요구(`SensorService.java:41`).
  FE `PreparationGate.tsx:15-26` 이 `/setup/sensors` 를 막고, `proctorHome.ts:179` 는 403 을 빈 목록으로 삼킴.
- 증상: 센서 화면 "지금은 시험 준비 내용을 바꿀 수 없어요", `/live` 에 센서 없음.
- 해결 계획: 측정은 시연 모드(LR-02)로 진행해 회피. 진행 중 감독관에게 SENSOR_READ 를 줄지(`PROCTOR_LIVE` 에 추가)는 권한 정책이라 팀 결정 후 별도 MR.
