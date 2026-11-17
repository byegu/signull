# LR-15 분석기가 status 토픽을 구독하지만 ACL 읽기 권한 없음

- 심각도: 낮음 · 확정(재확인 완료) · 해결: 저장소 MR(infra-mqtt-acl-token)
- 근거: 분석기 구독 `signull/{env}/v1/gw/+/up`·`/status`(`glasspipe/ingest/config.py:67`), `infra/mosquitto/acl.server` 의 glasses-analyzer 는 up 읽기만.
- 증상: `gateway_status` 로그 없음·요약 state null(2.0), 2.1 에서 구독 거부 시 `/readyz` 503(의심).
- 해결 계획: `acl.server` glasses-analyzer 에 `topic read signull/+/v1/gw/+/status` 추가, 주석·README 갱신. 서버 반영은 브로커 ACL 재적재 필요(배포 절차 확인).
