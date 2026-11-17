# LR-10 탐지 시험 화면이 dev 에서 목업

- 심각도: 높음 · 확정 · 해결: 저장소 MR(fe-live-sensors-mock-label)
- 근거: `.gitlab-ci.yml:159` 는 `VITE_SERVICE_API` 만 켬 → `frontend/src/api/index.ts:6` USE_MOCK true → `DetectTestPage.tsx:33,61` 가 목업 `api` 사용, 목업은 4초 뒤 임의 좌석 "높음"(`mock/index.ts:280-290`). 서버 구현은 501.
- 증상: 실측과 무관한 무작위 결과가 진짜처럼 보임.
- 해결 계획: 서비스 API 모드(`VITE_SERVICE_API=true`)에서는 탐지 시험 화면에 "연습(목업) 결과 — 실측은 실시간 탐지 화면(/live)에서 확인"을 분명히 표시하고 결과를 실측처럼 보이지 않게 함. 서버 기능 구현은 범위 밖.
