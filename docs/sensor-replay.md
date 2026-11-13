# 실측 로그 재생 → 서버 저장 추적

Jira **S15P31B104-77**. 현장 게이트웨이가 남긴 JSONL 기록을 MQTT `up`(`data_kind=REPLAY`)으로 다시 발행해, 실장비와 같은 수신·저장 경로로 넣는 방법과 원본 줄에서 저장 행까지 추적하는 방법입니다.

```
원본 JSONL ─replay_publish.py─▶ 브로커 ─sensor-bridge─▶ PUT /internal/v1/sensor-batches ─▶ sensor_ingest_*
            (줄을 고치지 않음)        (205)              (23, docs/sensor-ingest-api.md)
```

계약은 [센서 MQTT 계약](sensor-mqtt-contract.md)(108) §3·§6·§7, 저장 규칙은 [센서 메시지 수신 API](sensor-ingest-api.md)(23)입니다.

## 두 가지 재생

| | `infra/sensor-forwarder/replay_publish.py` (이 문서) | `make live SOURCE=replay` (Iot) |
|---|---|---|
| 용도 | 원본 로그를 서버에 저장·추적 | 실시간 화면 점검 |
| 줄 내용 | 원본 그대로 | 현재 시각으로 다시 찍음 |
| `record_file`·줄 번호 | 원본 파일 이름·원본 줄 번호 | 새 기록 파일·새 번호 |
| 속도 | PUBACK 받는 대로 | 기록 간격대로 |

원본 추적이 필요하면 `replay_publish.py`를 씁니다.

## 실행

표준 라이브러리만 씁니다(Python 3.10 이상).

```bash
cd infra/sensor-forwarder
python3 replay_publish.py <기록>.jsonl --broker 127.0.0.1:1884 --env local --gateway-id REPLAY-OBS-GW-1
```

개발 서버 브로커(TLS 8883)는 게이트웨이 ID와 같은 이름의 브로커 계정이 있어야 합니다([infra-setup](infra-setup.md) MQTT 절). 비밀번호는 `MQTT_PASS` 환경변수로만 줍니다.

```bash
MQTT_PASS=… python3 replay_publish.py <기록>.jsonl --broker <서버>:8883 --tls --env dev --gateway-id REPLAY-OBS-GW-1 --username REPLAY-OBS-GW-1
```

| 규칙 | 이유 |
|---|---|
| `--gateway-id`는 원래 게이트웨이마다 `REPLAY-<원래 게이트웨이 ID>`(예 `REPLAY-OBS-GW-1`) | 저장 겹침 키가 `(게이트웨이, 파일, 줄)`입니다. 실장비 ID로 재생하면 이미 올라간 줄로 보고 버리고, 서로 다른 게이트웨이의 같은 이름 파일을 한 ID로 재생하면 뒤 파일을 버립니다. `REPLAY`로 시작하지 않으면 거부합니다(일부러라면 `--allow-non-replay-id`) |
| `--env`는 `local`·`dev`만 | 운영 서버에는 재생 데이터를 넣지 않습니다 |
| 파일 이름은 `[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}` | 서버 `recordFile` 규칙. 한글·공백 이름은 실행 전에 거부합니다 |
| 실패하면 처음부터 다시 실행 | 실행마다 `gw_boot_id`가 새로 생겨도 같은 파일·줄은 서버가 한 번만 저장합니다(`overlapped`) |
| JSON이 아닌 줄·개인정보 의심 줄은 보내지 않음 | `gateway_publish.py`와 같은 기준. UTF-8이 아닌 줄, `NaN`·`Infinity`가 든 줄(서버가 묶음 전체를 거부)도 JSON이 아닌 줄로 셉니다 |
| 줄 번호는 `
` 기준 | 게이트웨이 기록과 같습니다. 빈 줄·건너뛴 줄 앞에서 묶음을 끊어 줄 번호가 원본과 어긋나지 않게 합니다. 첫 줄 BOM은 떼고, 줄 안의 단독 ``은 줄바꿈으로 보지 않습니다 |

- `data_kind`는 항상 `REPLAY`입니다. 서버는 `REPLAY` 묶음으로 센서 heartbeat를 갱신하지 않습니다(센서를 살아 있는 것으로 만들지 않음).
- 고장 주입 재생(`real_modified`)은 서비스에 넣지 않습니다(108 M-07).

## 추적 예제

[`infra/sensor-forwarder/samples/replay-example.jsonl`](../infra/sensor-forwarder/samples/replay-example.jsonl)은 기록 형식에 맞춘 **합성 예시**입니다(실측 아님, 토큰은 임의 값). 2026-11-13 로컬(Compose의 PostgreSQL·Mosquitto, `bootRun` dev 프로필, `sensor-bridge`)에서 `OBS-B01`·`OBS-B02`만 등록하고 `--gateway-id REPLAY-1`로 두 번 실행한 결과입니다.

| 줄 | 원본 | 결과 |
|---|---|---|
| 0 | `session` 머리말 | 저장 |
| 1 | `dgram` OBS-B01, `boot_id` 3405691582(u32) | 저장, 등록 센서 연결, `device_boot_id`='3405691582' |
| 2 | `obs` OBS-B01, `t_dev_ms` 512340 | 저장, `device_ms`=512340, `gateway_at`=원본 `t_host_ms` |
| 3 | `hb` OBS-B01 | 저장. REPLAY라 `sensor_node.heartbeat_at`은 그대로 NULL |
| 4 | `hello`(센서 ID 없음) | 저장, 센서 없음 |
| 5 | `host_cmd` | 저장 |
| 6 | `obs` OBS-X99(미등록) | 거부 `unknown_node` |
| 7 | `obs` `t_dev_ms` −1 | 거부 `bad_device_time` |
| 8 | `marker` | 저장 |
| 9 | `obs` OBS-B02 | 저장 |
| 10 | `obs`에 `ssid` 키 | 발행 전에 건너뜀(서버로 가지 않음) |

| 실행 | 중계기 로그 | `sensor_ingest_batch` |
|---|---|---|
| 1회 | `accepted=8 overlapped=0 rejected=2` | 원소 10 / 받음 8 / 거부 2 |
| 2회(같은 파일) | `accepted=0 overlapped=8 rejected=2` | 원소 10 / 겹침 8 / 거부 2 — 새 행 없음 |

원본 줄에서 저장 행으로:

```sql
-- 원본 파일의 줄 2 가 어디에 어떻게 저장됐는지
SELECT m.record_line, m.msg_type, m.node_uid, m.device_ms, m.gateway_at, b.received_at, b.data_kind, m.body
FROM sensor_ingest_message m JOIN sensor_ingest_batch b USING (batch_id)
WHERE m.gateway_id = 'REPLAY-1' AND m.record_file = 'replay-example.jsonl' AND m.record_line = 2;

-- 저장되지 않은 줄과 이유(내용은 남기지 않음)
SELECT record_line, reason, node_uid FROM sensor_ingest_rejection
WHERE gateway_id = 'REPLAY-1' AND record_file = 'replay-example.jsonl' ORDER BY record_line;
```

거부 기록은 묶음마다 남으므로 2회 실행 뒤에는 줄 6·7이 두 번씩 보입니다(`batch_id`가 다름).

## 확인

- 단위: `python3 -m unittest -v test_replay_publish` (`infra/sensor-forwarder`) — 원본 줄·파일 이름·줄 번호 유지, 건너뛴 줄·빈 줄에서 묶음 끊기, UTF-8 아닌 줄·BOM·CRLF·단독 ``·`NaN` 처리, 원소 수·바이트 한도 나누기, 서버가 거부할 이름 사전 차단, `--env prod` 거부
- 로컬 끝까지: 위 추적 예제
- 실제 실측 기록 재생은 HW 담당의 비식별 기록(108 M-03)을 받은 뒤 같은 절차로 확인합니다
