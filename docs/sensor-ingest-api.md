# 센서 메시지 수신·검증·저장 API

Jira **S15P31B104-23**. 분석 서버가 MQTT로 받은 게이트웨이 `up` 묶음을 서비스 서버(Spring)에 넘겨 검증·저장하는 내부 계약입니다.
MQTT 토픽·페이로드는 [센서 MQTT 계약 초안](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/101)(S15P31B104-108)을 따릅니다. 그 초안의 M-01은 B-1안으로 정했습니다. 분석 서버가 MQTT를 구독하고, Spring은 MQTT를 구독하지 않고 이 내부 REST만 받습니다.

```
게이트웨이(make live) ─MQTT up─▶ 분석 서버 ─PUT /internal/v1/sensor-batches─▶ service-api ─▶ sensor_ingest_*
```

[현장 수집기 센서 상태 보고](sensor-heartbeat-api.md)(197, 노트북이 판정한 연결 상태)와는 별개입니다. 이 API는 센서가 낸 원본 줄을 저장하고, 실장비 `hb` 줄로 `sensor_node.heartbeat_at`만 갱신합니다. `status`·`last_seen_at`은 건드리지 않습니다.

## 요청

```http
PUT /internal/v1/sensor-batches
Authorization: Bearer <CONTROL_SERVICE_TOKEN>
Content-Type: application/json
```

- 인증: 분석 서비스 전용 키(`control.service-token`). 사용자 JWT로는 접근할 수 없습니다. `/internal/` 경로라 nginx 밖에서는 열리지 않습니다.
- MQTT `up` 페이로드의 머리말을 camelCase로 바꾸고, `items`는 게이트웨이 JSONL 줄을 **고치지 않고** 그대로 넣습니다.

| 필드 | MQTT `up` | 규칙 |
|---|---|---|
| `schemaVersion` | `v` | `1` |
| `gatewayId` | `gateway_id` | `[A-Za-z0-9_-]{1,32}` |
| `gwBootId` | `gw_boot_id` | `[A-Za-z0-9_.:-]{1,32}` |
| `seq` | `seq` | 0 ~ 2³²−1 |
| `dataKind` | `data_kind` | `LIVE` `REPLAY` `SYNTHETIC` |
| `recordFile` | `record_file` | 경로 없는 파일 이름 `[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}` |
| `recordFrom` | `record_from` | 0 이상 |
| `publishedAt` | `t_publish_ms` | ISO 8601(UTC 권장). 서버 시각 + `control.clock-skew`(기본 5 s)보다 미래면 거부 |
| `items` | `items` | 1 ~ 2000개. M-06(묶음 크기 한도)이 정해지면 맞춥니다 |

```json
{
  "schemaVersion": 1, "gatewayId": "OBS-GW-1", "gwBootId": "20261112T025900Z", "seq": 42,
  "dataKind": "LIVE", "recordFile": "20261112T025900Z.jsonl", "recordFrom": 1200,
  "publishedAt": "2026-11-12T02:59:59.000Z",
  "items": [
    {"t_host_ms": 1794286860120, "src": "node", "port": "udp:17777", "boot_id": "3f2a",
     "msg": {"type": "obs", "observer_id": "OBS-B01", "t_dev_ms": 512340, "modality": "ble", "device_token": "aaaaaaaaaaaaaaaa", "rssi_dbm": -61, "channel": 37}}
  ]
}
```

값은 형식 예시입니다. 실제 기기 샘플은 108 M-03 이후 붙입니다.

## 검증

머리말이 틀리면 **아무것도 저장하지 않고** 400 `INVALID_REQUEST`, `error.details.reason`에 이유 코드를 줍니다. 이유는 `sensor_ingest_rejection`에 `batch_id = NULL`로 남습니다.

| 머리말 이유 | 상황 |
|---|---|
| `not_object` · `unknown_version` | 객체가 아님 · `schemaVersion ≠ 1` |
| `bad_gateway` · `bad_boot_id` · `bad_seq` | 키 형식 오류 |
| `bad_data_kind` | 세 값 밖(`real_modified` 등. M-07) |
| `bad_record_file` · `bad_record_from` | 경로가 들어간 파일 이름, 음수 줄 번호 |
| `bad_published_at` · `future_published_at` | 시각 형식 오류 · 미래 시각 |
| `no_items` · `too_many_items` | 빈 묶음 · 2000개 초과 |

원소는 하나씩 검사해 통과한 것만 저장합니다. 거부 원소는 **원본 내용 없이** 줄 번호·이유(형식이 맞는 `observer_id`만)를 남기고 응답 `rejected`에 돌려줍니다.

| 원소 이유 | 상황 |
|---|---|
| `forbidden_field` | 어느 깊이든 금지 키가 있음. `Iot/tools/aiglass/schema.py` `FORBIDDEN_COLUMNS`와 같은 목록(`mac` `bd_addr` `payload` `ssid` `local_name` `name` 등) |
| `mac_like_value` | 어느 깊이든 MAC 형태 문자열(`aa:bb:…`, 12자리 hex). 같은 파일의 `MAC_RE` |
| `bad_src` | `src`가 `[a-z][a-z0-9_]{0,19}`이 아님. 게이트웨이는 계약 표의 `session` `node` `dgram` `marker` `pin` 외에도 `host_cmd` `udp_stats` `health` 등을 쓰므로 목록으로 막지 않음 |
| `bad_host_time` · `future_host_time` | `t_host_ms`가 0 이상 정수가 아님 · 미래 |
| `bad_message` | `src=node`인데 `msg.type`이 없거나 형식 오류 |
| `bad_device_time` | `msg.t_dev_ms`가 0 이상 정수가 아님 |
| `bad_token` | `msg.device_token`이 소문자 hex 16자가 아님 |
| `bad_node` · `unknown_node` | `observer_id` 형식 오류 · 등록되지 않은 센서(`sensor_node.node_uid`). `dgram`은 `observer_id` 필수, 그 밖의 줄은 있을 때만 검사(`hello`처럼 센서 ID 없는 줄도 저장) |

## 저장

| 테이블 | 내용 |
|---|---|
| `sensor_ingest_batch` | 머리말, 서버 수신 시각, 원소 집계(받음·겹침·거부), 직전 seq와 사이에 빠진 묶음 수, 본문 SHA-256 |
| `sensor_ingest_message` | 통과한 원소 원본(`body` JSONB)과 줄 번호, `msg_type`, 등록 센서, 센서 `boot_id`(UDP 데이터그램의 u32 숫자도 문자열로) |
| `sensor_ingest_rejection` | 거부 이유 코드와 원본 파일·줄 번호. 원본 내용 없음. 묶음마다 기록하므로 거부된 줄이 다른 seq로 재발행되면 그 묶음에도 다시 남음 |

**시각 세 가지를 따로 보존합니다.**

| 시각 | 컬럼 | 의미 |
|---|---|---|
| 측정 시각 | `sensor_ingest_message.device_ms` | 센서 `t_dev_ms`. 부팅 후 ms라 절대 시각이 아님. UTC 추정은 분석 서버의 SYNC 오프셋으로 |
| 게이트웨이 수신 시각 | `sensor_ingest_message.gateway_at` | `t_host_ms` |
| 서버 수신 시각 | `sensor_ingest_batch.received_at` | 서비스 서버가 받은 시각 |

발행 시각(`publishedAt`)은 `sensor_ingest_batch.published_at`에 둡니다.

## 중복·유실

| 상황 | 키 | 처리 |
|---|---|---|
| MQTT·REST 재전송 | `(gatewayId, gwBootId, seq)` | 같은 내용이면 처음 결과를 `duplicate: true`로 다시 돌려줌. 내용이 다르면 409 `SENSOR_BATCH_CONFLICT`. 내용 비교는 키 순서를 정렬한 본문 해시 |
| 끊김 뒤 재발행 겹침 | `(gatewayId, recordFile, recordFrom + 순번)` | 이미 저장한 줄은 버리고 `overlapped`로 셈 |
| 게이트웨이 끊김 | 같은 `gwBootId`의 직전 최대 `seq` | 사이에 빠진 묶음 수를 `missingBefore`로 남김. 늦게 도착한 작은 seq는 0(빠진 수를 다시 빼지 않음) |

- 겹침 키에 `gwBootId`를 넣지 않습니다. 게이트웨이를 다시 켠 뒤 같은 파일의 미전송 줄부터 다시 보내도 한 번만 저장하기 위해서입니다. 그래서 **`recordFile`은 게이트웨이 실행마다 유일해야 합니다**(실장비 게이트웨이는 `<gwBootId>.jsonl`). 기록 재생은 원본 파일 이름을 그대로 쓰므로 원래 게이트웨이마다 다른 `gatewayId`(`REPLAY-<원래 ID>`)로 보냅니다([실측 로그 재생](sensor-replay.md)). 고정 파일 이름을 쓰면 새 데이터가 `overlapped`로 버려집니다.
- `dataKind = LIVE`인 묶음의 센서 `hb`만 `sensor_node.heartbeat_at`을 게이트웨이 수신 시각으로 **앞으로만** 옮깁니다. 재생·시뮬레이터 묶음은 센서를 살아 있는 것으로 만들지 않습니다.
- 세션 출처와 묶음 출처가 다른지(`data_kind_mismatch`)는 아직 검사하지 않습니다. 게이트웨이와 진행 중 세션을 잇는 규칙이 정해지면 추가합니다.

## 응답

```json
{"data": {"batchId": "12", "duplicate": false, "accepted": 58, "overlapped": 0, "missingBefore": 0,
          "rejected": [{"line": 1257, "reason": "unknown_node"}], "receivedAt": "2026-11-12T03:00:00.120Z"},
 "meta": {"requestId": "…", "serverTime": "…"}}
```

| HTTP / code | 상황 |
|---|---|
| 200 | 저장(일부 원소 거부 포함 가능) 또는 같은 묶음 재전송 |
| 400 INVALID_REQUEST | 머리말 오류. `details.reason` |
| 401 AUTH_REQUIRED | 키 없음·불일치·사용자 JWT |
| 409 SENSOR_BATCH_CONFLICT | 같은 `(gatewayId, gwBootId, seq)`에 다른 내용 |

## 남은 것

- 분석 서버의 MQTT 구독자·이 API 호출부(분석 서버 담당), 브로커 배포(M-04)
- 실측 로그 재생(S15P31B104-77): 저장된 게이트웨이 JSONL을 `REPLAY`로 다시 발행하면 같은 경로로 들어옵니다. 절차·추적 예제는 [실측 로그 재생](sensor-replay.md)
- 보존 기간: 원소 1줄 = 1행이라 실측 후 양을 보고 정리 정책을 정합니다. 머리말 거부(`batch_id = NULL`)도 인증된 호출마다 1행이라 같은 정책에 포함합니다
- 오탐 확인: 실제 게이트웨이 샘플(M-03)로 `mac_like_value`가 정상 줄을 막지 않는지 봅니다. 12자리 hex 문자열이면 어떤 필드든 MAC으로 봅니다(`schema.py`와 같은 기준). 숫자 `boot_id`는 해당 없습니다
