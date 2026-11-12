# 센서 상태 전달기 (S15P31B104-197)

현장 노트북에서 실험실 `make live` 의 `/health` 를 1초마다 읽어 service-api 로 보낸다. 계약: [`docs/sensor-heartbeat-api.md`](../../docs/sensor-heartbeat-api.md).
Python 3.10+ 표준 라이브러리만 쓴다.

```bash
# 1) 실험실 저장소에서 수신기 실행 (예: UDP 센서)
make live PORT=udp:17777          # → http://127.0.0.1:8765/health

# 2) 본문만 확인
python3 infra/sensor-forwarder/forward.py --dry-run --once

# 3) 전송 (키는 환경변수로만. 셸 기록에 남기지 않으려면 read -s 로 넣는다)
read -rs CONTROL_SERVICE_TOKEN && export CONTROL_SERVICE_TOKEN
python3 infra/sensor-forwarder/forward.py --live http://127.0.0.1:8765 --service https://k15b104.p.ssafy.io:8443   # 개발 서버
```

서버 준비(1회): 개발 서버 `/srv/signull/dev/.env` 에 `CONTROL_SERVICE_TOKEN`(32자 이상)이 있어야 하고, 개발 DB 에
`infra/provision-dev-proctors.sql` → `infra/provision-lab-sensors.sql` 순서로 실행해 둔다 (docs/dev-proctor-login.md 와 같은 방식).

- 기본 대상은 모서리 4대 `OBS-B01`~`B04`. 바꾸려면 `--nodes OBS-B01,OBS-B02`.
- 상태가 바뀔 때만 한 줄 출력한다. 서버에 없는 UID 는 `(서버 미등록: …)` 로 보인다 → `infra/provision-lab-sensors.sql` 확인.
- 테스트: `python3 -m unittest discover -s infra/sensor-forwarder`
