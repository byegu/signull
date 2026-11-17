# LR-04 분석기 전용 토큰을 두면 401

- 심각도: 중간 · 확정 · 해결: 저장소 MR(infra-mqtt-acl-token)
- 증상: 분석기 `sink_auth_failed http_401`, `context_poll_failed http_401`, `/readyz` 503. 401 사건은 재시도 없이 버림(`sink/rest.py:84-85`, `sink/outbox.py:249-252`).
- 근거: api 는 `CONTROL_SERVICE_TOKEN` 하나만 비교(`ControlConfiguration.java:45-46`). compose 는 `GLASSPIPE_API_TOKEN: ${GLASSES_ANALYZER_API_TOKEN:-${CONTROL_SERVICE_TOKEN:-}}`(`infra/compose.server.yml:122`)라 전용 키가 있으면 다른 값을 보냄.
  `docs/infra-setup.md`·`.env.example` 은 "전용 키 우선"이라 적어 api 도 받는 것처럼 보임. `01-pipeline-design.md` §4.11 "401 백오프 재시도"는 코드와 다름.
- 해결 계획: compose 가 api 가 실제로 받는 `CONTROL_SERVICE_TOKEN` 만 넘기게 하고, 전용 키 문구를 문서·`.env.example` 에서 정리(api 가 전용 키를 받게 하는 것은 별도 결정). 설계 문서 §4.11 을 코드 동작(401 버림)에 맞춤.
- 확인(병합 전 서버): `grep -c '^GLASSES_ANALYZER_API_TOKEN=.' .env` → 0.
