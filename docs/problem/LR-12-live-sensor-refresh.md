# LR-12 `/live` 센서 상태가 처음 읽은 값에서 멈춤

- 심각도: 중간 · 확정 · 해결: 저장소 MR(fe-live-sensors-mock-label)
- 근거: `ProctorLivePage.tsx:24` `useAsync` 1회 읽기 → `SilentSensorBanner` 가 그 값을 씀.
- 해결 계획: 사건처럼 주기적으로(예: 5초) 센서 상태를 다시 읽음. 화면을 떠나면 멈춤. 테스트 추가.
