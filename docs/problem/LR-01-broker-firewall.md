# LR-01 브로커 8883 방화벽 발신지 제한

- 심각도: 높음 · 확정(설정) · 해결: 서버 작업 + 점검 도구(lab-readiness MR)
- 증상: 노트북 `[경고] MQTT … 연결 실패: … TimeoutError`, 분석기에 `gateway_session` 없음. 2026-11-17 노트북 preflight P5 FAIL(8883·1883 시간 초과, 443·8443 열림).
- 근거: `docs/infra-setup.md:733` DOCKER-USER `--dport 8883 ! -s 14.50.47.0/24 -j DROP`(DROP 이라 거부가 아닌 시간 초과). `:749` "다른 건물·테더링이면 /24 밖".
  1883 은 compose 에서 호스트로 열지 않음(`infra/compose.server.yml:84-85`) → 1883 시간 초과는 정상. AWS 보안 그룹은 미확인.
- 확인: 실험실 망에서 노트북 공인 IP 가 14.50.47.x 인지. 서버 `sudo iptables -S DOCKER-USER | grep 8883`.
- 해결 계획
  1. (서버) 실험실 공인 IP 대역을 유닛 두 곳(ExecStart·ExecStop)에 추가 → `systemctl restart signull-mqtt-firewall`.
  2. (도구) `lab_check.py preflight` P5 실패 때 노트북 공인 IP 와 허용 대역 포함 여부를 보여 주고, 조치 문구를 "테더링 시험"이 아니라 "허용 대역 추가"로 바꿈. **테더링은 허용 대역 밖이라 오히려 막힘.**
- 담당: 서버 담당(방화벽), AI(도구).
