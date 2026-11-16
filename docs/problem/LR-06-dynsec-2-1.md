# LR-06 자동 발급(dynsec) 계정 발행이 브로커 2.1.2 에서 미검증

- 심각도: 높음(의심, 미검증) · 해결: 서버 검증 절차
- 근거: 역할 없는 dynsec 계정은 acl_file `%u` 규칙에 맡김(`infra/mosquitto/mosquitto.server.conf:20-36`, `acl.server:15-16`). 로컬 2.0.22 에서만 검증, 서버 이미지 2.1.2.
  "로그인 → 자동 발급 → TLS 발행"은 미실행(`infra/mosquitto/README.md:150,154`).
- 예상 증상: 연결은 되나 PUBACK not authorized → 같은 seq 재전송 반복, 분석기 batches 0, 브로커 `Denied PUBLISH`.
- 해결 계획
  1. (서버, 측정 전) README 156행 이후 절차로 임시 `pr…` 계정을 만들어 TLS 발행 1회 → 분석기 `gateway_session` 확인 → 계정 삭제.
  2. 막히면: up·status 발행 역할을 dynsec 에 만들고 발급 계정에 붙이는 코드 변경(GatewayCredentialService) — 검증 결과를 보고 별도 MR.
