# 센서 MQTT 토픽·페이로드 계약 v1

기준 2026-11-13 develop `bfccb63` · [S15P31B104-108](https://ssafy.atlassian.net/browse/S15P31B104-108) · 구현 [23 검증·저장](https://ssafy.atlassian.net/browse/S15P31B104-23)(!137), [77 실측 로그 재생](https://ssafy.atlassian.net/browse/S15P31B104-77)(!151), 110 게이트웨이 발행, 204 브로커, 205 중계기

이 문서는 센서 관측이 MQTT로 서버에 들어오는 경계를 정합니다. 2026-11-10 초안(!101) 뒤 발행·브로커·중계·저장이 모두 이 계약대로 구현돼, 초안의 제안값을 구현값으로 확정했습니다. 표기는 다음과 같습니다.

- **[구현]** develop 코드에 있는 동작. 근거 파일을 함께 적습니다
- **[결정]** `Iot/docs/decisions.md` 또는 팀·사용자 결정(날짜 표기)
- **미정** 근거나 실측이 없어 정하지 않은 것

## 1. 경로

```
센서 C3 (node_ble NET_UPLINK) ──UDP 이진 묶음 1 s──┐
센서 C5 (node_wifi BLE_UPLINK) ──BLE GATT──▶ node_gw ─USB─┤
센서 (USB 직결) ──JSON Lines───────────────────────────┤
                                                      ▼
            현장 게이트웨이 ─ 로컬 JSONL 원본 ─ MQTT 5 over TLS 8883, QoS 1
            (Windows 센서 연결 프로그램 gateway_publish.py · 실험실 make live mqtt_out.py)
                                                      ▼
                                   mosquitto (개발 서버, 204)
                                                      ▼ 1883 (Compose 내부망)
                          sensor-bridge (205) ──PUT /internal/v1/sensor-batches──▶ service-api (23) ─▶ sensor_ingest_*
```

| 사실 | 근거 |
|---|---|
| 센서 펌웨어는 MQTT를 쓰지 않습니다. MQTT 클라이언트는 **게이트웨이 1대**입니다. | [결정] G-21·G-27·G-29 |
| 게이트웨이는 받은 줄을 1초마다 묶어 `up`으로 발행합니다. | [구현] `infra/sensor-forwarder/gateway_publish.py`, `Iot/tools/aiglass/mqtt_out.py`, [결정] G-22 |
| 원본 보존은 발행기마다 다릅니다. Windows 센서 연결 프로그램은 모든 줄을 로컬 JSONL에 **먼저** 쓰고 그 파일에서 발행하므로, 오래 끊겨도 파일에서 이어 보냅니다. 실험실 `make live`는 `LIVE`이고 녹화가 허용된 설정일 때만 같은 줄을 파일로 남기고, `REPLAY`·`SYNTHETIC`은 메모리에만 둡니다. 보내지 못한 줄은 메모리에 20만 줄까지 쌓고 넘치면 오래된 줄부터 버립니다(서버는 `record_from` 틈으로 압니다). | [구현] `gateway_publish.py` 기록 스레드, `mqtt_out.py` `MAX_BUFFER` |
| 브로커는 개발 서버에만 뜹니다. 바깥에는 TLS 8883만 열고 평문 1883은 Compose 내부망용입니다. | [구현] `infra/compose.server.yml`, `infra/mosquitto/`, [infra-setup](infra-setup.md) §11 |
| 중계기가 `up`을 구독해 서비스 서버 내부 REST로 넘기고, 서비스 서버가 검증·저장합니다. | [구현] `infra/sensor-bridge/bridge.py`, [센서 메시지 수신 API](sensor-ingest-api.md) |

### 책임 분담 [결정 2026-11-11, M-01 B-1안]

| 구성 | 책임 |
|---|---|
| 게이트웨이 | 센서 출력 수신, 로컬 JSONL 기록(발행기별 범위는 §1), 개인정보 사전 차단, `up`·`status` 발행, 끊김 뒤 같은 묶음 재발행 |
| MQTT 구독자 | `up` 구독, snake→camel 이름 변환, 서비스 REST 전달·재시도. **지금은 `sensor-bridge`(205)가 맡습니다.** RF 분석 서버가 생기면 분석 서버가 같은 REST를 호출합니다 |
| 서비스 서버 (Spring) | MQTT를 구독하지 않습니다. 내부 REST로 받은 묶음을 검증·저장하고 거부 이유를 남깁니다(23) |

## 2. 토픽 [구현]

```
signull/{env}/v1/gw/{gatewayId}/up       게이트웨이 → 서버, 데이터 묶음 (QoS 1)
signull/{env}/v1/gw/{gatewayId}/status   게이트웨이 상태 (QoS 1, retained, Will)
signull/{env}/v1/gw/{gatewayId}/cmd      서버 → 게이트웨이 (v1에서는 쓰지 않음. 브로커 ACL에도 없음)
```

| 요소 | 값 |
|---|---|
| `{env}` | `local` `dev` `prod` |
| `v1` | 토픽 판. 페이로드 `v`와 같은 값. 호환되지 않는 변경은 `v2` 토픽 |
| `{gatewayId}` | `[A-Za-z0-9_-]{1,32}`. **브로커 사용자 이름 = gatewayId**라 ACL로 자기 토픽에만 발행합니다 |

- 토픽에 세션·시험·고사실 ID를 넣지 않습니다. 게이트웨이와 고사실의 연결은 서버의 센서 배정(`sensor_node.exam_room_id`)으로 정합니다.
- 종류별 토픽(`obs`·`hb`)으로 나누지 않습니다. JSONL 순서를 지키려고 한 토픽에 순서대로 보냅니다.
- [결정 2026-11-11, M-10] 팀 API 명세 v0.2 §9.3의 노드 단위 정규화 토픽(`signull/room/{roomId}/node/{nodeId}/obs`) 대신 이 게이트웨이 원본 묶음안을 씁니다. v0.2는 노드가 MQTT를 직접 쓰던 구조를 전제로 했습니다.

## 3. `up` 페이로드 [구현]

UTF-8 JSON 객체 1개 = PUBLISH 1개. 필드명은 Iot와 같은 snake_case입니다. 서비스 REST의 camelCase 변환은 구독자가 합니다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `v` | int | `1` |
| `gateway_id` | string | 토픽의 `{gatewayId}`와 같아야 함. 다르면 구독자가 버림(`topic_payload_mismatch`) |
| `gw_boot_id` | string(1–32) | 게이트웨이 프로그램 시작마다 새 값. 형식 `YYYYMMDDTHHMMSSZ-<hex4>` |
| `seq` | uint32 | `(gateway_id, gw_boot_id)` 안에서 0부터. PUBACK을 받은 뒤에만 +1 |
| `data_kind` | `LIVE` `REPLAY` `SYNTHETIC` | §6 |
| `record_file` | string | JSONL 파일 이름(경로 없음). 실장비 게이트웨이는 실행마다 유일한 `<gw_boot_id>.jsonl`. 기록 재생(`replay_publish.py`)은 **원본 파일 이름**을 그대로 쓰고 `gw_boot_id`는 `replay-<UTC 시각>-<임의 4자>`입니다(§6) |
| `record_from` | uint | 묶음 첫 줄의 파일 안 줄 번호(0부터) |
| `t_publish_ms` | int64 | 발행 UTC epoch ms |
| `items` | array | JSONL 줄을 **고치지 않고** 순서대로. 연속한 줄만 담습니다 |

`items` 원소는 게이트웨이 Recorder 줄 그대로입니다.

| `src` | 주요 필드 | 의미 |
|---|---|---|
| `session` | `t_host_ms`, 기록 머리말 | 기록 첫 줄 |
| `node` | `t_host_ms`, `msg`, `port`, `boot_id` | 센서가 낸 JSON 줄 1개. `msg.type`은 `hello obs hb dsum traffic slot sync …` 등 펌웨어 출력 그대로 |
| `dgram` | `t_host_ms`, `port`, `observer_id`, `boot_id`(u32 숫자), `seq`, `n_msgs`, `wire_len`, `raw_len`, `bad_lines` | UDP 데이터그램 머리 정보. 내용 없음 |
| `marker`·`pin` | `t_host_ms`, `state`·`pins` | 실험 표시 |
| 그 밖 | `host_cmd`·`udp_stats`·`health` 등 | 게이트웨이 기록 줄. 서버는 `src` 형식(`[a-z][a-z0-9_]{0,19}`)만 검사하고 저장합니다 |

- 묶음 한도 [구현]: **2000줄, 900 KiB**(게이트웨이). 브로커 `message_size_limit` 1 MiB, 서버 원소 한도 2000. 넘으면 게이트웨이가 반씩 나눕니다(M-06).
- 개인정보 [구현]: 게이트웨이와 서버 모두 `Iot/tools/aiglass/schema.py`의 `FORBIDDEN_COLUMNS` 키나 `MAC_RE` 형태 값이 어느 깊이든 있으면 그 줄을 보내지·저장하지 않고 건수만 남깁니다. 주소는 실험 키 HMAC 토큰 16자리(`device_token`)입니다.

### 3.1 `obs`·`hb` 본문 [구현]

필드 정의는 `Iot/firmware/README.md`와 `Iot/docs/data_format.md`를 따릅니다. 단위가 헷갈리는 항목만 적습니다.

| 필드 | 단위 | 주의 |
|---|---|---|
| `t_dev_ms` | ms, 센서 부팅 후 | 절대 시각이 아님. `t_device_ms` 새 이름은 펌웨어 미구현(M-09) |
| `rssi_dbm` | dBm 정수 | |
| `dsum.rssi_mean` | **0.1 dB** | `rssi_dbm`과 단위가 다름 |
| `hb.n_*` | 부팅 후 누적 개수 | 증가분은 수신자가 계산 |
| `device_token` | 소문자 hex 16자 | 서버가 형식을 검사(`bad_token`) |
| `observer_id` | 장치 ID(예 `OBS-B01`) | **서비스 `sensor_node.node_uid`와 같은 값** [결정 2026-11-12, M-02]. 짧은·이진 형식은 게이트웨이가 펼치며 채웁니다 |

## 4. 시각 [구현]

| 시각 | 누가 찍나 | 서버 저장 위치 |
|---|---|---|
| 측정 시각 | 센서 `msg.t_dev_ms`(부팅 후 ms) | `sensor_ingest_message.device_ms` |
| 게이트웨이 수신 시각 | `items[].t_host_ms`(UTC epoch ms) | `sensor_ingest_message.gateway_at` |
| 발행 시각 | `t_publish_ms` | `sensor_ingest_batch.published_at` |
| 서버 수신 시각 | 서비스 서버 | `sensor_ingest_batch.received_at` |

- 추정 측정 시각(UTC) = `t_dev_ms` + 노드별 오프셋. 오프셋은 `sync` 응답으로 추정합니다(`Iot/tools/aiglass/timesync.py`, G-06). 서버는 오프셋을 계산하지 않고 세 시각을 보존만 합니다.
- 서비스 REST로 넘길 때 `t_publish_ms`는 ISO 8601 UTC로 바꿉니다(구독자). `t_host_ms`는 원소 안에 그대로 둡니다.

## 5. heartbeat와 생존

| 항목 | 값 | 상태 |
|---|---|---|
| 센서 `hb` 주기 | 5000 ms | [구현] `CONFIG_AIGLASS_HEARTBEAT_MS=5000` |
| 게이트웨이 → 서버 | 센서 `hb` 줄을 `up` 묶음에 그대로 | [구현] |
| 서버 반영 | `LIVE` 묶음의 `hb`만 `sensor_node.heartbeat_at`을 게이트웨이 수신 시각으로 앞으로만 옮김 | [구현] 23 `SensorIngestService`(`LIVE`일 때만 `heartbeats` 호출) |
| 게이트웨이 생존 | `status` retained `{"v":1,"gateway_id":…,"state":"online"}`, Will `"offline"`, 정상 종료 때 `offline` 직접 발행 | [구현] 110. 중계기는 로그·계수만 남기고 저장하지 않음 |
| 센서 연결 상태(`status`·`last_seen_at`) | 노트북이 판정해 HTTP로 보고 | [구현] [센서 상태 보고](sensor-heartbeat-api.md)(197). MQTT 경로와 별개 |
| stale/offline 기준 | 시작값 stale 3 s · offline 10 s | **미정**, 실측 후 [G-17·G-28] |

## 6. 데이터 출처 (LIVE / REPLAY / SYNTHETIC)

| `data_kind` | 발행 주체 | 서버 |
|---|---|---|
| `LIVE` | 실장비에 연결된 게이트웨이 | 저장, `hb`로 heartbeat 갱신 |
| `REPLAY` | 저장된 JSONL을 원본 그대로 다시 발행(`infra/sensor-forwarder/replay_publish.py`, 77) | 저장, heartbeat 갱신 안 함 |
| `SYNTHETIC` | 시뮬레이터(`make live SOURCE=demo`) | 저장, heartbeat 갱신 안 함 |

- 고장 주입 재생(`real_modified`)은 서비스에 넣지 않습니다. 서버가 `bad_data_kind`로 거부합니다 [구현, M-07].
- 세션 출처와 묶음 출처가 다른지(`data_kind_mismatch`)는 아직 검사하지 않습니다. 게이트웨이와 진행 중 세션을 잇는 규칙이 정해지면 추가합니다.

## 7. 중복·유실·순서 [구현]

| 단계 | 키 | 처리 |
|---|---|---|
| MQTT·REST 재전송 | `(gateway_id, gw_boot_id, seq)` | 게이트웨이는 PUBACK 전 끊기면 **같은 바이트**를 다시 보냄. 서버는 같은 내용이면 처음 결과, 다르면 409 |
| 재발행 겹침 | `(gateway_id, record_file, 줄 번호)` | 서버가 이미 저장한 줄을 버리고 `overlapped`로 셈. 부팅 ID를 넣지 않아 재시작 뒤 이어 보내도 한 번만 저장 |
| 게이트웨이 끊김 | 같은 `gw_boot_id`의 직전 최대 `seq` | 서버가 빠진 묶음 수를 `missingBefore`로 남김 |
| 센서 업링크 | `dgram`의 `(observer_id, boot_id, seq)` | 센서→게이트웨이 유실·재부팅 판정(분석 쪽) |

- 중계기는 서버가 200·400·409로 답한 묶음만 PUBACK합니다. 401·5xx·연결 실패는 지수 백오프로 같은 묶음을 다시 보냅니다(clean start 끔, 세션 만료 3600 s).

## 8. 미정·확정 항목

| ID | 항목 | 결과 |
|---|---|---|
| M-01 | 검증·저장 위치 | **확정** B-1: 구독자(지금 `sensor-bridge`) → 내부 REST → Spring 검증·저장. 2026-11-11 사용자 결정, 23(!137)·205로 구현 |
| M-02 | 센서 식별자 | **확정** `node_uid` = `observer_id`. 2026-11-12 사용자 확인, [센서 상태 보고](sensor-heartbeat-api.md)(197)에 기록 |
| M-03 | 실제 기기 출력 샘플 | **미정**. 저장소에 비식별 실측 줄이 없습니다. HW 담당이 `obs`·`hb`·`dgram` 각 1줄 이상을 비식별로 제공하면 §9에 붙입니다. 합성 예시는 `infra/sensor-forwarder/samples/replay-example.jsonl` |
| M-04 | 브로커 배포·보안 | **구현** 204: 개발 서버 전용, TLS 8883, 게이트웨이별 계정, `%u` 토픽 ACL. 운영은 `MQTT_ENABLED=true`일 때만 |
| M-05 | MQTT 세션 설정 | **구현** keepalive 30 s. 게이트웨이 clean start, 중계기 persistent(세션 만료 3600 s). 메시지 만료는 두지 않음 |
| M-06 | 묶음 크기 한도 | **구현** 2000줄·900 KiB(게이트웨이), 브로커 1 MiB, 서버 2000줄 |
| M-07 | `real_modified` | **확정** 서비스에 넣지 않음 |
| M-08 | 하향 `cmd` | **미정**. v1은 쓰지 않음(ACL 없음) |
| M-09 | 펌웨어 시각 필드 이름 | **미정**. v1은 `t_dev_ms` |
| M-10 | 명세 v0.2 §9.3과의 정합 | **확정** 게이트웨이 원본 묶음안. v0.2 §9.3·§9.2(`status-batches`)는 쓰지 않음. 2026-11-11 사용자 결정(M-01과 함께), 23·205로 구현. 노션 API 명세 v0.2 §9.2·§9.3 정리 필요 |
| — | stale/offline 기준 | **미정** G-28, 실측 후 |
| — | 세션 출처 일치 검사 | **미정** 게이트웨이↔세션 연결 규칙 뒤 |

## 9. 형식 예시 (실측 아님)

형식을 보이기 위한 임의 값입니다. 실제 기기 샘플은 M-03 이후 이 절에 붙입니다. 더 많은 줄 종류와 서버 저장 결과는 [실측 로그 재생](sensor-replay.md)의 추적 예제를 봅니다.

```json
{
  "v": 1,
  "gateway_id": "OBS-GW-1",
  "gw_boot_id": "20261110T050000Z-ab12",
  "seq": 42,
  "data_kind": "LIVE",
  "record_file": "20261110T050000Z-ab12.jsonl",
  "record_from": 1200,
  "t_publish_ms": 1794286861000,
  "items": [
    {"t_host_ms": 1794286860120, "src": "dgram", "port": "udp:7777/OBS-B01", "observer_id": "OBS-B01", "boot_id": 3405691582, "seq": 118, "n_msgs": 2, "wire_len": 41, "raw_len": 41, "bad_lines": 0},
    {"t_host_ms": 1794286860120, "src": "node", "msg": {"type": "obs", "observer_id": "OBS-B01", "t_dev_ms": 512340, "modality": "ble", "device_token": "aaaaaaaaaaaaaaaa", "rssi_dbm": -61, "channel": 37}, "port": "udp:7777/OBS-B01", "boot_id": 3405691582},
    {"t_host_ms": 1794286860125, "src": "node", "msg": {"type": "hb", "observer_id": "OBS-B01", "modality": "ble", "t_dev_ms": 515000, "started": true, "key_set": true}, "port": "udp:7777/OBS-B01", "boot_id": 3405691582}
  ]
}
```

```json
{"v": 1, "gateway_id": "OBS-GW-1", "state": "offline"}
```

## 10. 이 문서가 바꾸지 않는 것

- 펌웨어 출력, `Iot/` 결정 기록, Flyway 스키마는 바꾸지 않습니다. 저장 형식은 [센서 메시지 수신 API](sensor-ingest-api.md)가 정본입니다.
- 실제 기기 → 개발 서버 브로커 → 저장까지의 실측 확인은 M-03 샘플과 함께 별도로 합니다. 로컬 확인 결과는 [실측 로그 재생](sensor-replay.md)에 있습니다.
