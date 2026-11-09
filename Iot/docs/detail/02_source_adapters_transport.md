# 세부 기획 02 — 소스 어댑터·전송·봉투 v1

> 작성 2026-10-19. **세부 기획**(구현 전). 측정값 없음. 언어·코드 위치 독립(G-01, G-02) — 타입은 의사 타입으로 적는다.
> 상위 문서: [`planning/ingest_server_ui.md`](../planning/ingest_server_ui.md) §2·3·5·10, [`planning/architecture.md`](../planning/architecture.md) §2·4·5·6, [`planning/simulation_replay.md`](../planning/simulation_replay.md) §2·6.
> 근거: [`firmware/README.md`](../../firmware/README.md)(프로토콜), 펌웨어 소스 `firmware/components/aiglass_common/aiglass_common.c`·`node_ble/main/main.c`·`node_wifi/main/main.c`(현행 출력 형식), [`devices/hardware_plan.md`](../../devices/hardware_plan.md) §3.2, [`knowledge/transport_timesync.md`](../../knowledge/transport_timesync.md).
> 표기: **[결정]** decisions.md 결정 사항 / **[제안]** 채택 아님 / **실측 후** 값 비움 / **[현행]** 저장소에 있는 것.

---

## 1. 범위·책임

### 포함

| 항목 | 내용 |
|---|---|
| `ObservationSource` 포트 | 모든 입력의 단일 입구(ARC-FR-01). 열기·시작·중지·닫기, 프레임 스트림, 링크 상태 |
| 어댑터 9종 | `csv-import`, `replay`, `sim`(시뮬레이터 연결부만), `serial`(펌웨어 USB JSONL), `mqtt`, `http`, 폰 릴레이 3종(`relay-hotspot`, `relay-otg`, `relay-ble`) |
| 봉투 v1 | 펌웨어·릴레이·시뮬레이터가 보내는 메시지 형식, 버전 규칙, `seq`·`boot_id`, 배치 |
| 공통 디코더 | 프레임 → 봉투 파싱 → 구조 검증 → (PrivacyGate 호출) → 정규화 → `ObservationEvent`/`HeartbeatEvent`/… |
| 중복 제거·유실 검출 | `(observer_id, boot_id, seq)` 기반, 펌웨어 현행(seq 없음) 대체 경로 포함(ING-FR-08) |
| 하트비트·생존 판정 | 노드 상태 `unknown/online/idle/stale/offline` + 재부팅 감지(ING-FR-09) |
| 재연결 | 어댑터별 링크 상태기계, 백오프, 재연결 후 노드 재설정 절차 |
| 하드웨어 없는 시험 | 가짜 시리얼 포트·가짜 노드, 프로세스 내 가짜 브로커, HTTP 핸들러 직접 호출, 기록 고정 입력, 계약 시험 |
| 펌웨어 경계 | 펌웨어가 내야 할 최소 출력 정의와 변경 **제안**(결정 아님, G-16) |

### 제외 (다른 세부 문서)

- PrivacyGate 규칙 목록 자체(금지 키·MAC 형태·토큰 형식)와 제3자 관측 제외 판정(결정 X-04: Recorder 뒤에서 분석·표시 제외) → 탐지·개인정보 문서. 이 문서는 **호출 시점과 계약**만 정한다.
- 시각 정렬(오프셋 추정), 창·워터마크 → 시간 정렬 문서. 이 문서는 정렬기에 넘길 입력만 정한다.
- 시뮬레이터 내부(전파 모델·궤적·고장 주입 모델) → 시뮬레이터 문서. 이 문서는 시뮬레이터 출력이 어댑터에 들어오는 접점만.
- Recorder/저장 형식 상세(JSONL+SQLite [결정 G-04]) → 저장 문서. 이 문서는 무엇을 넘기는지만.
- 폰 앱 구현(Android 등), 펌웨어 코드 수정.

---

## 2. 관련 요구사항 ID

| ID | 이 문서에서의 반영 |
|---|---|
| ARC-FR-01, ARC-FR-03, ARC-NFR-06 | §3.1 포트, §5 `sources[]` 설정, §7 계약 시험 |
| ARC-FR-02, ING-FR-02, ARC-NFR-01, QA-FR-01 | csv/replay/sim 만으로 동작, §7 전 시험 하드웨어 없음 |
| ARC-FR-04, ING-FR-01 | 모든 어댑터 → 같은 디코더 → 같은 이벤트 |
| ARC-FR-05, ING-FR-04, PRV-FR-01·02, ARC-NFR-05, ING-NFR-06 | §4.3 PrivacyGate 를 저장·기록 **전** 호출, 원문 로그 금지 |
| ARC-FR-06, ING-FR-11, SIM-FR-09 | §3.6 replay |
| ARC-FR-07, ING-NFR-07 | 모든 `t_server_ms` 는 `Clock` 포트에서, 시험은 FakeClock |
| ARC-FR-12, ING-FR-09 | §4.6 링크 상태·노드 생존 이벤트 |
| ING-FR-03 | §4.2 버전 검사, 거부 사유별 계수 |
| ING-FR-05 | `t_server_ms`, `transport` 서버 부여 |
| ING-FR-08 | §4.5 중복 제거·유실 |
| ING-FR-12 | csv-import 역방향(내보내기)은 저장 문서. 필드명은 `observations.csv` 와 동일 유지 |
| ING-NFR-02, ARC-NFR-03 | 외부 라이브러리(시리얼·MQTT·HTTP 서버)는 어댑터 안에만. 디코더 이후는 무의존 |
| ING-NFR-04 | 센서 하나·링크 하나의 탈락이 다른 소스를 멈추지 않음(§4.7) |
| SIM-FR-02, SIM-FR-10 | §3.6 sim 연결: 실장비와 같은 봉투, 실시간/일괄 |
| QA-FR-02 | §7.1 공통 계약 시험 |

---

## 3. 인터페이스·데이터 정의

### 3.1 계층

```
 [전송 어댑터]  ──RawFrame──▶ [EnvelopeDecoder] ──▶ PrivacyGate ──▶ [Normalizer] ──▶ [SeqTracker] ──▶ IngestEvent ─▶ 버스
  serial/mqtt/http/relay/                (공통 1개)      (외부 계약)       (공통)         (중복·유실)
  sim/replay(raw)/csv
        └──LinkStatus──────────────────────────────────────────────────▶ [LivenessTracker] ─▶ NodeStatusEvent
```

- 어댑터는 **전송만** 한다: 바이트를 받아 프레임으로 자르고 `t_server_ms`·전송 메타데이터를 붙인다. 해석·필터·시각 보정은 하지 않는다(ingest_server_ui §2).
- `ObservationSource` = 어댑터 + 공통 디코더 체인. 아키텍처의 "출력: `ObservationEvent` 스트림"을 만족하면서 디코더는 하나만 존재한다.
- 프로세스 구조 3후보 모두 유지 [결정 G-03]: `RawFrame` 과 `LinkStatus` 는 **직렬화 가능한 값**으로 정의한다 → (a) 같은 프로세스 메모리 큐, (b) 어댑터 별도 프로세스가 표준출력/로컬 소켓으로 JSONL 송출, (c) 내부 MQTT 토픽 발행 중 무엇이든 같은 값이 오간다.

### 3.2 `ObservationSource` 포트 (의사 타입)

| 연산 | 입력 | 출력 | 규칙 |
|---|---|---|---|
| `open(cfg: SourceConfig, clock: Clock, rng: Rng)` | §5 설정 1건 | — | 하드웨어 접근은 여기부터. 실패 시 `LinkStatus(failed, reason)` |
| `start()` | — | — | 프레임 송출 시작. 두 번 호출해도 무해(멱등) |
| `stop()` | — | — | 송출 중지, 링크는 유지 가능. 멱등 |
| `close()` | — | — | 자원 해제. `closed` 상태를 마지막으로 1회 낸다. 멱등 |
| `frames()` | — | `Stream<RawFrame>` | 끝이 있는 소스(csv/replay/sim 일괄)는 `end_of_stream` 표지로 끝 |
| `link_status()` | — | `Stream<LinkStatus>` | 상태 변화마다 1건 |
| `capabilities()` | — | `SourceCaps` | 아래 표 |
| `control()` (선택) | — | `NodeControl` 또는 없음 | serial·mqtt(명령 토픽)·relay-otg 만 가능 |

`SourceCaps`: `kind`(enum), `live: bool`(실시간 소스 여부), `bounded: bool`(끝 있음), `supports_control: bool`, `observers_static: list<string>|null`(설정상 받을 observer 목록), `data_status: real|synthetic|real_modified`.

### 3.3 `RawFrame` (어댑터 → 디코더)

| 필드 | 타입 | 단위 | 필수 | 설명 |
|---|---|---|---|---|
| `source_id` | string | | ✓ | 설정 `sources[].id` |
| `transport` | enum `serial|mqtt|http|relay|replay|sim|csv` | | ✓ | ING-FR-05 |
| `relay_mode` | enum `hotspot|otg|ble` | | 릴레이일 때 | |
| `frame_no` | uint64 | | ✓ | 어댑터 인스턴스 내 단조 증가(부팅·재연결과 무관). 디버그·재생 순서용 |
| `t_server_ms` | int64 | ms (UTC epoch) | ✓ | **`Clock` 에서** 얻은 서버 수신 시각 |
| `t_server_kind` | enum `wall|virtual|recorded` | | ✓ | 실시계 / 시뮬·csv 가상 시각 / 기록 재생 원값 |
| `channel_ref` | string | | | 전송 경로 식별(시리얼 포트 안정 ID, MQTT 토픽, HTTP 경로). 사람·기기 정보 금지 |
| `relay_id` | string | | 릴레이일 때 | 릴레이 기기 ID(설정값, 전화번호·IMEI 금지) |
| `t_relay_ms` | int64 | ms | | 릴레이가 받은 시각(릴레이 시계). 보조 정보 |
| `payload` | string(UTF-8) | | ✓ | JSON 객체 1개(봉투 또는 배치). 시리얼은 1줄 |
| `payload_bytes` | uint32 | byte | ✓ | 크기 검사용 |
| `decode_hint` | enum `envelope|csv_row|legacy_line` | | ✓ | 디코더 분기 |

- `payload` 는 PrivacyGate 통과 전 상태다 → **디스크·로그에 쓰지 않는다**. 오류 시에도 사유 코드와 크기만 기록(ING-FR-04 "원문 로그 금지").

### 3.4 봉투 v1 (펌웨어·릴레이·시뮬레이터 → 서버)

준수 수준을 3단계로 정의해, 펌웨어 변경 범위(미결정 G-16) 결과와 무관하게 서버가 동작하게 한다.

| 수준 | 내용 | 해당 |
|---|---|---|
| **L0 (현행)** | `v`·`boot_id`·`seq` 없음. 줄당 메시지 1개 | [현행] 펌웨어 출력 |
| **L1** | L0 + `v`, `boot_id`, `seq` | [제안] 펌웨어 변경 D3(b) |
| **L2** | L1 + 배치(`type:"batch"`, `items[]`) | [제안] 펌웨어 변경 D3(c), 릴레이 |

공통 머리말:

| 필드 | 타입 | 단위 | L0 | L1/L2 | 설명 |
|---|---|---|---|---|---|
| `v` | int | | 없음 → 서버가 `0` 부여 | ✓ | 주 버전. 허용 목록(`decoder.accepted_versions`) 밖이면 거부 `unknown_version` |
| `type` | enum | | ✓ | ✓ | `hello obs hb status ack err pong selftest batch` |
| `observer_id` | string | | ✓(ack/err 제외) | ✓ | 설정 `observers[].id` 에 있어야 함 |
| `boot_id` | string(1–32, `[0-9a-zA-Z_-]`) | | 없음 → 서버 합성(§4.4) | ✓ | 부팅마다 새 값. 생성 방법은 미결정(§9 U-03) |
| `seq` | uint32 | | 없음 | ✓ | `(observer_id, boot_id)` 안에서 데이터 메시지(`obs hb status hello`)마다 +1, 부팅 시 0. 명령 응답(`ack err pong selftest`)은 seq 없음 |
| `t_device_ms` | uint64 | ms(부팅 후) | ✓(obs/hb/pong), 키 이름은 `t_dev_ms` | ✓ | [현행] `ag_now_ms()`. L0 키 `t_dev_ms` 는 현행 펌웨어 이름, 새 이름 `t_device_ms` 로 변경 예정(펌웨어 수정 필요, 미구현). 전환기 동안 디코더가 `t_dev_ms` → `t_device_ms` 로 매핑 [결정 X-01] |
| `t_device_utc_ms` | int64 | ms | | 선택 | SNTP 동기 시. G-06 결정상 보조 정보 |

`type` 별 본문 (필드명은 `observations.csv`·현행 펌웨어와 동일):

| type | 필드 | 비고 |
|---|---|---|
| `obs` | `modality`(ble|wifi), `device_token`(16 소문자 hex), `rssi_dbm`(int), `channel`(int 또는 [현행 BLE] 빈 문자열), `ble_pdu_type, ble_company_id, ble_service_uuids, ble_name_pattern, ble_tx_power_dbm` / `wifi_frame_subtype, wifi_oui, wifi_mac_randomized, wifi_ie_signature` | [현행] BLE `ble_tx_power_dbm` 은 문자열, Wi-Fi `wifi_mac_randomized` 는 0/1 정수 |
| `hb` | `modality, started(bool), key_set(bool)` + 노드별 `mode/filter`(BLE) 또는 `channel/filter`(Wi-Fi), 카운터 `n_rx, n_out, n_drop, n_filtered, q_free` (+Wi-Fi `n_nonmgmt`) | [현행] 소스 확인: 카운터는 부팅 후 누적값 |
| `hello` | `fw, modality, idf` | [현행] **부팅 시 1회만** 나온다 → 부팅 후 접속하면 못 받는다 |
| `status` | `state`(online|offline), `reason` | MQTT retained·Will 전용 [제안] |
| `pong` | `observer_id, t_dev_ms, started, key_set` | [현행] 재연결 후 상태 확인에 사용. `t_dev_ms` 는 현행 펌웨어 이름(→ `t_device_ms` 매핑) |
| `ack`/`err` | `cmd`, (`msg`) | [현행] 인자는 되울리지 않음(KEY 보호) |
| `selftest` | `token, expected, ok` | 토큰 테스트 벡터 확인용 |
| `batch` (L2) | `items: list<object>` — 각 item 은 `type, seq, t_device_ms` + 본문. 머리말 `v, observer_id, boot_id` 는 batch 에만 두고 item 이 상속 | [제안]. item 별 독립 검증(부분 거부 허용) |

봉투 키 금지 규칙: 봉투에 새 키를 추가할 때 PrivacyGate 금지 키 목록(`tools/aiglass/schema.py` `FORBIDDEN_COLUMNS`: `data, raw, message, name, address, content` 등)과 겹치는 이름을 쓰지 않는다. (예: 배치 키를 `data` 로 하면 전부 거부된다 → `items` 사용.)

### 3.5 릴레이 프레임 (폰 릴레이 → 서버) [제안 형식]

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `relay_v` | int | ✓ | 릴레이 형식 버전 |
| `relay_id` | string | ✓ | 설정에 등록된 릴레이 ID |
| `relay_mode` | `hotspot|otg|ble` | ✓ | |
| `frames` | list | ✓ | 각 원소 `{t_relay_ms:int64, link_ref:string, line:string}` — `line` 은 노드가 낸 **원문 줄 그대로**(L0/L1/L2) |

- 릴레이는 줄을 **고치거나 거르지 않는다**(제3자 제외는 서버 쪽 [결정 G-16·X-04: Recorder 뒤에서 분석·표시 제외]). 릴레이도 줄을 로그·저장하지 않고 전송 버퍼에만 둔다.
- 서버 측에서 `frames[i]` 하나가 `RawFrame` 하나가 된다(`transport=relay`, `t_server_ms` 는 서버가 릴레이 프레임을 받은 시각으로 모두 같음, `t_relay_ms` 는 원소별).

### 3.6 어댑터별 정의

| 어댑터 | 입력 | 프레임 단위 | `t_server_kind` | 제어 | 외부 의존 |
|---|---|---|---|---|---|
| `csv-import` | `observations.csv` + `trials.csv` + config | 행 1개 → `decode_hint=csv_row` | `virtual` 또는 `derived` | 없음 | 없음 |
| `replay` | Recorder JSONL | 기록 1줄 | `recorded` | 없음 | 없음 |
| `sim` | 시뮬레이터 출력(봉투 L0/L1/L2 객체 스트림) | 메시지 1개 | `virtual`(일괄) / `wall`(실시간) | 흉내(NodeControl 가짜) | 없음 |
| `serial` | USB CDC(USB Serial/JTAG) 바이트 | `\n` 로 끝나는 줄 | `wall` | ✓ | 시리얼 라이브러리 |
| `mqtt` | 브로커 구독 | PUBLISH 1개 | `wall` | 명령 토픽 [제안] | MQTT 클라이언트 |
| `http` | `POST` 요청 본문 | 봉투 1개 / 배치 / NDJSON 줄 / 릴레이 프레임 원소 | `wall` | 없음(응답만) | HTTP 서버 |
| `relay-hotspot` | 폰이 AP 역할만, 노드가 서버로 직접 MQTT/HTTP | = `mqtt` 또는 `http` 와 동일, `relay_mode=hotspot` 표시만 추가 | `wall` | mqtt 와 같음 | 같음 |
| `relay-otg` | 폰 앱이 USB 로 노드 줄을 읽어 릴레이 프레임으로 HTTP/MQTT 전송 | 릴레이 프레임 원소 | `wall` | 앱 경유(§9 U-08) | 같음 |
| `relay-ble` | 노드 → BLE → 폰 앱 → 릴레이 프레임 | 릴레이 프레임 원소 | `wall` | 미정 | 같음 |

세부:

- **csv-import**: `trial_id` 마다 `boot_id = "csv-" + trial_id`, `seq` = 시행 내 행 순서, `t_device_ms = round(t_rel_s × 1000)`, `t_server_ms = started_at + t_rel_s`(started_at 있으면, 시간대는 설정 `csv.timezone`; `t_server_kind=derived`) 아니면 `csv.virtual_epoch_ms + t_rel_s×1000`(`virtual`). `data_status` 는 실험 config 에서 승계. hb 가 없으므로 생존 판정은 "시행 구간 동안 online" 으로 간주하는 `csv.assume_online=true`.
- **replay**: 시작 전 기록 SHA-256 을 manifest 와 대조(SIM-FR-09), 불일치 시 `failed(hash_mismatch)`. 속도 `realtime|speed:<배수>|max`. `max` 에서도 순서는 기록 순서. FakeClock 을 기록 `t_server_ms` 로 진행 → 하류 생존 판정·워터마크가 실시간과 같은 코드로 재현(ING-FR-11). `data_status` 는 원 기록 승계, 고장 주입이 끼면 `real_modified`. 재생 대상이 "게이트 통과 봉투"인지 "정규화 이벤트"인지는 G-04 미결정 → 두 형태 모두 `decode_hint` 로 받을 수 있게 한다(§9 U-01).
- **sim**: 시뮬레이터가 노드별 봉투 객체를 내면 어댑터가 JSON 문자열로 직렬화해 `RawFrame` 으로 만든다 → **실장비와 같은 디코더를 지난다**. 시나리오 설정 `envelope_level: L0|L1|L2` 로 현행·제안 펌웨어를 모두 흉내(디코더 시험 겸용). 고장 주입기는 이 어댑터와 디코더 사이(`RawFrame` 단계)에 끼워 유실·중복·역순·잘린 줄·비JSON 줄·재부팅을 넣는다. 정답 위치는 이 경로로 보내지 않는다(별도 `GroundTruthSource`).
- **serial**: 포트는 **안정 식별자**(USB 일련번호 또는 OS의 by-id 경로)로 찾는다(`ttyACM` 번호는 재연결 시 바뀔 수 있음 [추정]). 보율 무관(USB Serial/JTAG, firmware/README). UTF-8 아닌 바이트·`{` 로 시작하지 않는 줄은 로그 줄로 보고 **내용 없이** `non_json_line` 계수만. 한 줄 최대 `serial.max_line_bytes` 넘으면 버리고 다음 `\n` 까지 건너뜀. 포트 1개 = 노드 1개가 원칙이나 observer_id 는 줄에서 읽는다(설정과 다르면 `observer_mismatch`).
- **mqtt**: 토픽 초안 `aiglass/<session>/<observer_id>/obs|hb|status` (ingest_server_ui §3). 토픽의 observer_id ≠ 본문 observer_id → `topic_payload_mismatch` 거부. `status` 는 retained + Will(`offline`) [제안]. 구독 시 받은 retained `status` 는 `t_server_ms` 를 받은 시각으로 하되 `retained=true` 표시(오래된 상태일 수 있음). QoS 는 미결정(§9 U-05) — QoS 1 이면 중복이 정상적으로 오므로 seq 중복 제거 필수.
- **http**: `POST /api/ingest`(ingest_server_ui §8). Content-Type `application/json`(봉투·배치·릴레이 프레임) 또는 `application/x-ndjson`(줄 여러 개). 응답(§4.8). 인증 방식은 G-15 미결정 → 어댑터는 `Authenticator` 훅만 두고 기본은 설정으로 고른다.
- **relay-hotspot**: 폰은 네트워크만 제공하므로 서버에는 mqtt/http 어댑터가 그대로 쓰이고 `relay_mode=hotspot`, `relay_id` 만 설정으로 덧붙인다. C5 관측 채널이 AP 채널에 묶이는 문제(hardware_plan §3.2)가 핫스팟에도 해당하는지는 미확인.
- **relay-otg**: 앱이 노드 시리얼 프로토콜을 그대로 다룬다(줄 읽기, PING/ID/KEY/START). 앱 내부 버퍼 → 릴레이 프레임 묶음 업로드. 이동통신 끊김 동안 쌓인 프레임은 늦게 도착 → 워터마크 문서의 `late` 처리 대상. XIAO USB-Serial-JTAG 와 Android USB 호스트 호환은 미확인(knowledge §6).
- **relay-ble**: 노드가 폰에 BLE 로 보내려면 노드가 **송신**(광고/연결)해야 하며, 이는 "엿듣기 노드는 송신하지 않는 구성"(firmware/AGENTS.md)과 충돌하고 관측 무선과 섞인다(ingest D10(c)). 후보로는 유지 [결정 G-13]하되 서버 측 형식은 OTG 와 동일하게 두고, 펌웨어·윤리 검토 전에는 구현하지 않는다.

### 3.7 디코더 출력 (`IngestEvent`, 버스로 나감)

공통 머리말은 아키텍처 §5 스키마와 맞춘다.

| 필드 | 타입 | 필수 | 출처 |
|---|---|---|---|
| `schema_version` | int | ✓ | 이벤트 스키마 판 |
| `kind` | `obs|hb|status|hello|ctrl` | ✓ | 봉투 `type`(ack/err/pong/selftest → `ctrl`) |
| `source_id`, `transport`, `relay_mode`, `relay_id` | | ✓/선택 | RawFrame |
| `observer_id` | string | ✓ | 봉투 |
| `boot_id` | string | ✓ | 봉투 또는 합성 |
| `boot_id_synth` | bool | ✓ | L0 합성 여부 |
| `seq` | uint32 \| null | | 봉투(L0 은 null) |
| `t_device_ms` | uint64 | obs/hb ✓ | 봉투 `t_device_ms`(L0 현행 키 `t_dev_ms` 는 디코더가 매핑, X-01) |
| `t_device_utc_ms`, `t_relay_ms` | int64 | | 봉투·릴레이 |
| `t_server_ms` | int64 | ✓ | RawFrame |
| `t_server_kind` | enum | ✓ | RawFrame |
| `envelope_level` | `L0|L1|L2` | ✓ | 디코더 판정 |
| `data_status` | `real|synthetic|real_modified` | ✓ | SourceCaps |
| `seq_flags` | set<`dup_suspect|reordered|beyond_window|gap_before`> | ✓ | SeqTracker |
| obs 본문 | `modality, device_token, rssi_dbm(int|null), channel(int|null), ble_*, wifi_*` | obs | 정규화(§4.3) |
| hb 본문 | `started, key_set, mode, filter, channel, n_rx, n_out, n_drop, n_filtered, q_free, n_nonmgmt` | hb | 허용 목록 |

`LinkStatus`: `{source_id, t_ms, state: connecting|connected|degraded|disconnected|backoff|closed|failed, reason: code, attempt: int}`.
`NodeStatusEvent`: `{observer_id, boot_id, t_ms, state: unknown|online|idle|stale|offline, prev_state, reason: code, counters_snapshot}`.
`IngestStats`(관측 대상별 누적): `frames_in, accepted, rejected_by_reason{}, duplicates, lost_seq, lost_est_hb, reordered, non_json_line, backpressure_drop, node_drop(n_drop 증가분), reboots`.

---

## 4. 동작 상세

### 4.1 정상 흐름

1. 설정의 `sources[]` 마다 어댑터 생성 → `open` → `start`.
2. 어댑터가 바이트를 프레임으로 자르고 `Clock.now()` 로 `t_server_ms` 부여 → `RawFrame` 을 유한 큐에 넣는다.
3. 디코더: 크기 검사 → JSON 파싱 → 수준(L0/L1/L2) 판정 → `batch` 면 item 단위로 펼침 → **PrivacyGate(원본 객체 전체)** → 구조·타입 검증 → 정규화 → SeqTracker → `IngestEvent` 발행.
4. hb·obs·status·링크 상태는 LivenessTracker 에 들어가 노드 상태 이벤트를 낸다.
5. 버스 소비자: Recorder(저장), TimeAligner(정렬), Windower(창), API 통계.

### 4.2 디코딩·검증 순서와 거부 사유

검사는 아래 순서로 하고 **첫 실패에서 멈춘다**. 거부는 사유 코드와 `source_id/observer_id(읽힌 경우)/payload_bytes` 만 계수·기록한다.

| 순서 | 검사 | 거부 사유 코드 |
|---|---|---|
| 1 | `payload_bytes ≤ decoder.max_frame_bytes` | `oversize` |
| 2 | UTF-8 디코딩 | `bad_encoding` |
| 3 | JSON 파싱, 최상위가 객체 | `malformed_json` / `not_object` (시리얼에서 `{` 로 시작 안 하면 `non_json_line` 으로 따로 계수, 거부 아님) |
| 4 | `v` 있으면 허용 버전 / 없으면 `decoder.accept_legacy_l0` | `unknown_version` / `legacy_not_allowed` |
| 5 | `type` 이 알려진 값 | `unknown_type` |
| 6 | PrivacyGate (외부 계약 §6) — 금지 키, MAC 형태 값, 64-hex 키 형태 값, 토큰 형식 | gate 의 사유 코드 그대로(`forbidden_key` 등) |
| 7 | 필수 필드 존재(§3.4 표) | `missing_field:<name>` |
| 8 | 타입·범위: `seq` uint32, `t_device_ms`(L0 키 `t_dev_ms`) 0 이상 정수, `rssi_dbm` int8 범위 정수, `modality` enum | `bad_value:<name>` |
| 9 | `observer_id` 가 설정 observers 에 있음, modality 일치 | `observer_unknown` / `modality_mismatch` |
| 10 | 전송 일관성: MQTT 토픽·HTTP 경로·릴레이 등록 | `topic_payload_mismatch` / `relay_unknown` |

- 배치: 머리말(1~5, 9) 실패 → 배치 전체 거부. item 실패 → 그 item 만 거부(`batch_item:<사유>`), 나머지 통과.
- PrivacyGate 는 **필드 매핑 전 원본 객체**에 적용한다(알 수 없는 키라도 금지 키면 거부가 먼저). 게이트 통과 후 허용 목록 밖 키는 버리고 `unknown_field_dropped` 계수(ingest_server_ui §3).
- 현행 펌웨어는 512바이트 버퍼(`AG_LINE_MAX`)에서 `vsnprintf` 로 잘라 출력하므로 긴 BLE UUID 목록 등에서 줄이 잘리면 JSON 이 깨진다 → `malformed_json` 으로 계수(내용 기록 없음). 발생 빈도는 실측 후.

### 4.3 정규화

| 입력 | 규칙 |
|---|---|
| `channel: ""`(현행 BLE) | `null` |
| `ble_tx_power_dbm: ""`/`"-4"` | `null` / 정수 |
| `wifi_mac_randomized: 0/1` | bool |
| `rssi_dbm` ∈ `decoder.rssi_missing_sentinels` | `null` (sim 문서의 "127 = 없음" 표현 수용) |
| `device_token` | 소문자화 후 형식 검사는 게이트 몫 |
| `ble_company_id` | `0x` + 대문자 4자리로 통일 |
| L0 | `v=0`, `seq=null`, `boot_id` 합성(§4.4), 키 `t_dev_ms` → `t_device_ms`(X-01) |

### 4.4 부팅(boot) 판정

- L1/L2: `boot_id` 가 바뀌면 새 부팅. 같은 observer 의 이전 부팅 스트림은 닫고 `NodeStatusEvent(reason=reboot)` 발행 → TimeAligner 가 오프셋 재추정(G-06 결정과 연결).
- L0(합성): observer 별로 다음 중 하나가 일어나면 새 합성 boot_id = `syn-<observer_id>-<n>`(n 은 실행 내 순번, 재생해도 같은 값이 나오도록 입력 순서만으로 결정):
  1. `hello` 수신,
  2. `t_device_ms` 가 지금까지 최댓값보다 `boot.legacy_rewind_ms` 이상 작아짐,
  3. hb 누적 카운터(`n_rx`/`n_out`)가 감소,
  4. `pong`/`hb` 의 `key_set` 이 true → false (KEY 는 RAM 에만 있어 재부팅 시 사라짐, firmware/README).
- 시리얼 재연결만 일어나고 `t_device_ms` 가 이어지면 같은 부팅으로 본다.

### 4.5 중복 제거·유실 검출 (SeqTracker)

키: `(observer_id, boot_id)` 별 상태 `{max_seq, recent: 최근 decoder.dedupe_window 개 seq 집합, gaps: 열린 구간 목록}`.

| 상황 (L1/L2) | 처리 |
|---|---|
| 첫 메시지 | `max_seq=seq`. seq>0 이면 `gap_before`(부팅 직후 앞부분 못 받음) 표시, `lost_seq` 에는 넣지 않고 `missed_head` 로 따로 계수 |
| `seq == max_seq+1` | 통과 |
| `seq > max_seq+1` | 통과, `[max_seq+1, seq-1]` 을 열린 구간으로 기록, `lost_seq += 길이`(잠정) |
| `seq ≤ max_seq`, `recent` 에 있음 | 중복 → 버림, `duplicates++` |
| `seq ≤ max_seq`, 열린 구간 안 | 늦게 온 것 → 통과, `reordered` 표시, 구간 메우고 `lost_seq--` |
| `seq < max_seq − dedupe_window` | `beyond_window`: 정책 `dedupe.beyond_window_policy` 에 따름(§9 U-04) |

- 비교는 uint32 순환 고려(차이가 2³¹ 이상이면 감소로 봄). 부팅 내 2³² 메시지 초과는 현실적으로 없다고 보되 규칙은 둔다.
- 유실 최종 확정: 구간이 `dedupe.gap_close_ms`(서버 시각) 동안 안 메워지면 확정 → `lost_seq` 확정치로 이동.

L0(seq 없음) 대체:

- 중복: `(observer_id, boot_id, type, t_device_ms, device_token, rssi_dbm, channel)` 해시가 최근 창 안에 있으면 중복 의심 → 정책 `dedupe.legacy_hash_policy`(`drop|flag`). 같은 광고를 같은 ms 에 두 번 받는 정상 경우와 구분 불가 → 기본값은 §9 U-04.
- 유실 추정(hb 기반): 연속 hb 두 개 사이 `Δn_out` (노드가 실제 출력한 obs 수, [현행] 소스상 obs 출력 직후 증가) − 그 구간 `t_device_ms` 범위에 받은 obs 수 = `lost_est_hb`. hb 자체가 유실되면 다음 hb 와 합쳐 계산. `Δn_drop` 은 노드 큐 넘침(전송 전 손실)으로 따로 `node_drop` 계수.
- 이 hb 기반 추정은 L1 에서도 교차 검증용으로 계속 계산한다.

### 4.6 하트비트·생존 판정 (LivenessTracker)

상태: `unknown → online | idle → stale → offline`, 재부팅은 상태가 아니라 사건(`reason=reboot`).

| 전이 | 조건 |
|---|---|
| → `online` | 데이터 메시지 수신, 마지막 hb(또는 pong)의 `started=true` 이고 `key_set=true` (관측 노드) |
| → `idle` | 수신은 되지만 `started=false` 또는 `key_set=false` — 연결됐지만 관측하지 않음. **사용 가능 센서 목록에서 제외** |
| → `stale` | 마지막 수신 후 `liveness.stale_after_ms` 경과 (서버 Clock 기준) |
| → `offline` | `liveness.offline_after_ms` 경과, 또는 MQTT `status=offline`(Will), 또는 그 노드가 붙은 링크 `disconnected/failed`(시리얼 포트 분리) |
| `offline/stale` → `online` | 새 데이터 수신 |

- 판정 시각은 항상 `Clock`(FakeClock 이면 재생 시각) → 재생에서 같은 상태 전이가 재현된다(ING-FR-09 "재분석 시 같은 판단").
- hb 주기 기본은 펌웨어 Kconfig `AIGLASS_HEARTBEAT_MS` 기본값 5000 ms [현행]. 서버 설정 `liveness.hb_interval_ms` 는 이 펌웨어 설정과 같게 맞추는 값이며, stale/offline 기준은 G-17 에 따라 **실측 후**.
- 링크 상태(`LinkStatus`)와 노드 상태(`NodeStatusEvent`)는 분리: MQTT 브로커 연결이 살아 있어도 노드 하나는 offline 일 수 있고, 시리얼 포트 하나가 끊기면 그 포트의 노드만 offline.
- 노드 상태 변화는 `IngestEvent(kind=status)` 로 버스에 내보내 Recorder 가 저장, Windower 는 창별 사용 가능 센서 목록을 여기서 얻는다(ingest_server_ui §5).

### 4.7 링크 상태기계와 재연결

```
 closed ─open→ connecting ─성공→ connected ─오류/EOF→ disconnected → backoff ─타이머→ connecting
                   │실패                     │부분 오류(줄 깨짐 반복 등)          │시도 한도 초과
                   └────────→ backoff        └→ degraded → (정상화) connected   └→ failed
```

- 백오프: `reconnect.initial_ms × reconnect.multiplier^attempt`, 상한 `reconnect.max_ms`, 지터 비율 `reconnect.jitter_ratio`. 지터 난수는 주입된 `Rng`(seed) 사용 → 시험 결정적.
- `degraded` 진입 기준(예: 최근 N 프레임 중 malformed 비율)은 실측 후 설정.
- 소스 간 격리: 어댑터 하나의 오류·차단이 다른 어댑터의 읽기를 막지 않는다(어댑터마다 독립 작업 단위). 디코더 앞 큐가 차면 해당 소스 프레임만 `backpressure_drop`(정책 `queue.overflow_policy`).
- 시리얼 주의: [현행] 펌웨어는 USB 쓰기에 50 ms 시간 제한을 두므로 호스트가 읽기를 멈추면 노드 쪽에서 바이트가 버려지고 줄이 깨질 수 있다(소스 `ag_emit_line`). → serial 어댑터는 하류가 막혀도 **읽기를 멈추지 않고** 큐 단계에서 버린다.

어댑터별 재연결 후 절차:

| 어댑터 | 재연결 후 |
|---|---|
| serial | 안정 ID 로 포트 재탐색 → 열기 → `PING` → `pong` 의 `observer_id/started/key_set/t_device_ms`(현행 키 `t_dev_ms` 매핑) 로 부팅 판정(§4.4) → 재부팅이고 `serial.auto_reprovision=true` 면 세션 설정 재전송(`ID`, `KEY`, `MODE/CH/FILTER`, `START`), 아니면 `idle` 유지·운영자 알림 |
| mqtt | 클라이언트 재접속 → 토픽 재구독 → retained `status` 수신. 세션 유지(clean/persistent)·QoS 는 U-05 |
| http | 서버라 재연결 없음. 송신 측 재전송은 seq 로 중복 제거. 생존은 도착 여부로만 |
| relay-* | 서버 쪽은 http/mqtt 와 같음. 릴레이는 store-and-forward → 늦은 도착 다량 가능 |
| replay/csv/sim(일괄) | 재연결 개념 없음. 파일 오류 → `failed` |

### 4.8 HTTP 응답 계약

| 상황 | 상태 코드 | 본문 |
|---|---|---|
| 정상(일부 거부 포함) | 200 | `{accepted, duplicates, rejected:{사유:건수}, max_contiguous_seq:{observer_id: {boot_id: n}}}` — 송신 측이 버퍼를 비우는 기준 |
| 본문 전체 파싱 불가 | 400 | `{error:"malformed"}` |
| 크기 초과 | 413 | |
| 인증 실패(인증 사용 시) | 401/403 | |
| 큐 포화 | 503 + 재시도 지연 헤더 | 송신 측 재전송 → seq 중복 제거로 안전 |

### 4.9 명령 채널(NodeControl) 경계

- `KEY <64hex>` 는 어댑터가 **로그·기록·화면에 쓰지 않는다**. 송신 줄 자체를 기록하는 디버그 기능을 두지 않는다. 키 출처·배포 방식은 G-07 미결정.
- 명령 응답(`ack/err/pong/selftest`)은 `kind=ctrl` 로 버스에 내보내되 seq·중복 판정 대상이 아니다.
- sim·replay 의 NodeControl 은 가짜(명령을 받아 ack 만 흉내, 상태 반영).

---

## 5. 설정 키 (JSON)

값이 "실측 후"인 키는 기본값을 두지 않는다. "[현행]"은 펌웨어 설정값과 맞추는 값이지 측정값이 아니다.

```json
{
  "sources": [
    {"id": "string", "kind": "csv|replay|sim|serial|mqtt|http|relay-hotspot|relay-otg|relay-ble",
     "enabled": true, "data_status": "real|synthetic|real_modified", "observers": ["OBS-C1-BLE"]}
  ],
  "decoder": {
    "accepted_versions": [1],
    "accept_legacy_l0": "미결정(§9 U-02)",
    "max_frame_bytes": "실측 후",
    "rssi_missing_sentinels": [127],
    "unknown_field_policy": "drop_and_count"
  },
  "boot": {"legacy_rewind_ms": "실측 후"},
  "dedupe": {
    "window": "실측 후",
    "gap_close_ms": "실측 후",
    "beyond_window_policy": "미결정(U-04)",
    "legacy_hash_policy": "미결정(U-04)"
  },
  "liveness": {
    "hb_interval_ms": "[현행] 펌웨어 AIGLASS_HEARTBEAT_MS 와 동일",
    "stale_after_ms": "실측 후",
    "offline_after_ms": "실측 후"
  },
  "reconnect": {"initial_ms": "미정", "max_ms": "미정", "multiplier": "미정", "jitter_ratio": "미정", "max_attempts": "미정(없음=무한)"},
  "queue": {"capacity": "실측 후", "overflow_policy": "drop_newest|drop_oldest (미결정)"},
  "serial": {"port_match": {"usb_serial": "string", "by_id_path": "string"}, "max_line_bytes": "실측 후",
             "auto_reprovision": "미결정(U-07)", "provision": {"mode": "SCAN|BEACON", "filter": "string", "ch": "int"}},
  "mqtt": {"url": "string", "topic_root": "aiglass", "session": "string", "qos": "미결정(U-05)",
           "clean_session": "미결정(U-05)", "keepalive_s": "실측 후", "auth_ref": "미결정(G-15)"},
  "http": {"bind": "string", "path": "/api/ingest", "max_body_bytes": "실측 후", "auth_ref": "미결정(G-15)"},
  "relay": {"registered": [{"relay_id": "string", "mode": "hotspot|otg|ble"}]},
  "replay": {"file": "path", "expected_sha256": "hex", "speed": "realtime|max|speed:<float>"},
  "csv": {"observations": "path", "trials": "path", "timezone": "IANA 이름", "virtual_epoch_ms": "int", "assume_online": true},
  "sim": {"scenario": "path", "envelope_level": "L0|L1|L2", "mode": "batch|realtime"}
}
```

- `rssi_missing_sentinels: [127]` 은 simulation_replay §2 표현을 따른 것이며 실장비 보고 형식은 펌웨어 검증 시 확인.
- 비밀값(KEY, 브로커·API 자격)은 설정 파일에 넣지 않고 참조(`*_ref`)만 둔다.

---

## 6. 다른 구성요소와의 계약

| 상대 | 이 문서가 주는 것 | 받는 것 / 조건 |
|---|---|---|
| PrivacyGate (탐지·개인정보 문서) | 파싱된 원본 객체(배치면 item), `source_id` | `pass` 또는 `reject(reason_code)`. 게이트 전 데이터는 어디에도 기록 안 함. 제3자 관측 제외(G-16 서버 처리, X-04: 게이트 통과·토큰화된 최소 필드는 기록하고 Recorder 뒤에서 분석·표시 제외)는 탐지 쪽 책임 — 어댑터·릴레이는 거르지 않음 |
| Recorder / Storage (G-04 JSONL+SQLite) | 게이트 통과 `IngestEvent` + `LinkStatus` + `NodeStatusEvent` + `IngestStats` 스냅샷 | 추가 전용 기록. `RawFrame.payload` 는 받지 않음(게이트 통과 봉투 기록 여부는 U-01) |
| ReplaySource ← Recorder | 기록 파일 형식 소비 | 기록 1줄 = 프레임 1개, `t_server_ms` 보존, manifest 에 SHA-256 |
| TimeAligner (G-06 기기 시각+노드별 오프셋) | `(observer_id, boot_id, t_device_ms, t_server_ms, t_server_kind, transport, relay_mode, t_relay_ms, t_device_utc_ms)`, 재부팅 사건 | 정렬은 어댑터 밖에서 한 번만 |
| Windower | `NodeStatusEvent` 로 창별 online 센서 목록, offline 센서 워터마크 제외 근거 | — |
| Simulator | `envelope_level` 별 봉투 객체 스트림, `data_status=synthetic`, `SIM-` 접두 기기 | 정답은 별도 `GroundTruthSource` |
| Clock | `now()` 만 사용(어댑터 내부 시계 직접 호출 금지) | FakeClock 은 재생·시험에서 진행 |
| Config (JSON, G-12) | §5 키 | 실험 config `observers[]` 와 교차 검사 |
| API·대시보드 | `IngestStats`, 링크·노드 상태 | `/api/sensors` 유실률·오프셋 표시 원천 |
| 펌웨어 | §6.1 최소 출력 | 변경은 제안만 |

### 6.1 펌웨어 경계 — 서버가 요구하는 최소 출력과 변경 제안

**지금(L0) 그대로도 서버는 동작한다.** 아래는 `firmware/README.md`·소스 기준 현행이 이미 충족하는 것:

- 줄당 JSON 객체 1개, `type` 구분, 비JSON 줄은 로그.
- `obs`: `observer_id, t_dev_ms, modality, device_token` 필수(`t_dev_ms` 는 현행 펌웨어 이름, 새 이름 `t_device_ms` 로 변경 예정(펌웨어 수정 필요, 미구현). 그때까지 디코더가 매핑) + 측정 필드(observations.csv 이름).
- `hb`: 누적 카운터 `n_out, n_drop`(유실·큐 넘침 추정의 근거), `started, key_set`.
- 원본 주소·페이로드·이름 미출력, 토큰 = HMAC-SHA256 앞 16 hex.

변경 제안(모두 **제안**, G-16 "펌웨어 봉투" 미결정. 채택 시 firmware/README 프로토콜 표·`SELFTEST`·PC 쪽 디코더 시험 함께 수정):

| ID | 제안 | 서버 효과 | 비용·위험 |
|---|---|---|---|
| FW-P1 | `v`, `boot_id`, `seq` 추가(L1) | 정확한 유실·중복·재부팅 판정. MQTT QoS1 중복 처리 필수 | 줄 길이 증가(512 B 한도 압박), 메시지마다 카운터 |
| FW-P2 | 배치(L2) `type:"batch", items[]` | 업로드 효율(hardware_plan 의 0.3~0.5 s 배치 계획과 연결) | 512 B 버퍼 초과 → 버퍼 확대 또는 분할 규칙 필요, 부분 실패 처리 |
| FW-P3 | `hello` 를 `PING`/신규 `HELLO` 명령으로 재요청 가능하게 | 부팅 후 접속해도 fw·modality 확인 | 명령 추가 |
| FW-P4 | `hb` 에 `boot_id`, `seq_last`(마지막 데이터 seq) | hb 만으로 유실 확인 | 작음 |
| FW-P5 | 출력이 잘린 줄 표시(`trunc` 카운터를 hb 에) | `malformed_json` 원인 구분 | 작음 |
| FW-P6 | `OUTPUT=mqtt`: 토픽 규칙, `status` retained + Will(`offline`) | 브로커만으로 탈락 감지(지연은 Keep Alive×1.5, knowledge §1) | ESP-MQTT 포함 방식 v5.5 미확인, RAM outbox 재부팅 시 소실 |
| FW-P7 | `t_device_utc_ms`(SNTP 동기 시) | 정렬 보조(G-06 결정은 기기 시각+오프셋이 주) | NTP 서버 필요 |

---

## 7. 테스트 케이스 (하드웨어·네트워크·외부 서비스 없이)

### 7.1 시험 도구(테스트 더블)

| 더블 | 대체 대상 | 내용 |
|---|---|---|
| `FakeClock` | Clock | 수동 진행, 재생 시 기록 시각으로 진행 |
| `SeededRng` | 백오프 지터 | 고정 seed |
| `FakeSerialPort` | 시리얼 라이브러리 | 메모리 바이트 큐. 읽기 조각 크기 임의 지정(줄이 쪼개져 도착), 분리(읽기 오류)·재등장, 쓰기 기록 |
| `FakeNode` | 펌웨어 | 프로토콜 흉내: `PING/ID/KEY/KEYCLEAR/START/STOP/MODE/CH/FILTER/SELFTEST` 처리, 고정 입력 또는 sim 에서 `hello/obs/hb` 생성, 수준 L0/L1/L2 선택, 재부팅(`t_device_ms`=0, L0 은 키 `t_dev_ms`, `key_set=false`, `hello`), 잘린 줄·비UTF-8·로그 줄 주입 |
| `FakeBroker` | MQTT 클라이언트 포트 | 프로세스 내 구독·발행, retained, Will(강제 끊김 시 발행), QoS1 중복 재전송 흉내 |
| HTTP 핸들러 직접 호출 | HTTP 서버 | 요청 객체 → 응답 객체. (선택 계층: 127.0.0.1 실제 소켓 시험은 `make test` 필수 대상에서 제외) |
| 고정 입력(fixtures) | 실장비 출력 | 펌웨어 소스의 출력 형식대로 손으로 쓴 JSONL(실장비 캡처 아님 → `synthetic` 표시). 실기 캡처는 게이트 통과·검토 후 추가 |
| 릴레이 프레임 고정 입력 | 폰 앱 | hotspot/otg/ble 3종 JSON |

### 7.2 계약 시험 (모든 어댑터 공통, QA-FR-02)

| # | 입력 | 기대 결과 |
|---|---|---|
| C-01 | `open→start→stop→close`, 각 연산 2회 | 예외 없음, `closed` LinkStatus 정확히 1회 |
| C-02 | 같은 고정 입력 F(obs 10, hb 2)를 csv/replay/sim/serial(FakeSerial)/mqtt(FakeBroker)/http/relay-otg 로 주입 | `IngestEvent` 열이 `source_id, transport, relay_*, t_server_ms, t_server_kind` 를 빼면 **모두 동일** |
| C-03 | FakeClock=T 고정 상태에서 프레임 수신 | 모든 `t_server_ms == T`(어댑터가 다른 시계 안 씀) |
| C-04 | 끝 있는 소스 | `end_of_stream` 후 프레임 없음 |
| C-05 | 금지 키 `"mac"` 포함 1건 섞은 F | 그 1건 `forbidden_key` 거부, 기록·로그 어디에도 값 문자열 없음(출력 전체 문자열 검색) |

### 7.3 디코더·검증

| # | 입력 | 기대 결과 |
|---|---|---|
| D-01 | 현행 BLE obs 줄(`channel:""`, L0) | 통과, `envelope_level=L0, v=0, seq=null, channel=null, boot_id_synth=true` |
| D-02 | 현행 Wi-Fi obs 줄(`wifi_mac_randomized:1`) | `wifi_mac_randomized=true`, `channel` 정수 |
| D-03 | `{"v":2,...}` (허용 [1]) | `unknown_version` 거부, 계수 1 |
| D-04 | 512 B 에서 잘린 줄 | `malformed_json`, 내용 미기록 |
| D-05 | `I (123) wifi: ...` 로그 줄 | `non_json_line` +1, 거부 계수 아님, 이벤트 없음 |
| D-06 | 비UTF-8 바이트 | `bad_encoding` |
| D-07 | obs 에 `device_token` 없음 | `missing_field:device_token` |
| D-08 | `rssi_dbm: -300` | `bad_value:rssi_dbm` |
| D-09 | `rssi_dbm: 127` | 통과, `rssi_dbm=null` |
| D-10 | 설정에 없는 `observer_id` | `observer_unknown` |
| D-11 | BLE 노드 ID 로 `modality:"wifi"` | `modality_mismatch` |
| D-12 | 배치 items 3개 중 1개 금지 키 | 2개 통과, `batch_item:forbidden_key` 1 |
| D-13 | 배치 머리말 `observer_id` 없음 | 배치 전체 거부 |
| D-14 | 허용 목록 밖 키 `"foo":1` | 통과, `foo` 제거, `unknown_field_dropped` +1 |
| D-15 | 값에 `AA:BB:CC:DD:EE:FF` | 게이트 거부(`mac_like_value`) |
| D-16 | 값에 64 hex 문자열 | 게이트 거부(키 유출 의심) |
| D-17 | MQTT 토픽 `.../OBS-C2-BLE/obs` + 본문 `OBS-C1-BLE` | `topic_payload_mismatch` |

### 7.4 중복·유실·부팅

| # | 입력 (L1, 한 observer) | 기대 결과 |
|---|---|---|
| S-01 | seq 0,1,2,3 | 4 통과, lost 0, dup 0 |
| S-02 | 0,1,1,2 | dup 1, 통과 3 |
| S-03 | 0,1,4 | lost_seq 2(잠정), 4 에 `gap_before` 없음, 구간 [2,3] 열림 |
| S-04 | 0,1,4,2,3 | 최종 lost 0, reordered 2 |
| S-05 | 0,1,4 후 FakeClock `gap_close_ms` 진행 | lost 2 확정 |
| S-06 | 첫 메시지 seq 7 | `missed_head` 7, lost_seq 0 |
| S-07 | boot A seq 0..5, boot B seq 0..2 | 두 스트림 독립, reboot 사건 1, dup 0 |
| S-08 | seq 2³²−2, 2³²−1, 0, 1 (같은 boot) | 순환으로 정상 연속 처리 |
| S-09 | L0: hb(n_out=10), obs 3건, hb(n_out=15) | `lost_est_hb = 2` |
| S-10 | L0: hb(n_drop=0) → hb(n_drop=4) | `node_drop += 4` |
| S-11 | L0: 입력 키 `t_dev_ms` 90000 이후 1200 (rewind 설정 초과) | 새 합성 boot `syn-…-2`, reboot 사건 |
| S-12 | L0: `hello` 수신 | 새 합성 boot |
| S-13 | 같은 입력을 2회 재생 | 합성 boot_id·통계 동일(결정성) |
| S-14 | FakeBroker QoS1 재전송(같은 seq 2회) | dup 1, 이벤트 1 |

### 7.5 생존·재연결

| # | 입력 | 기대 결과 |
|---|---|---|
| L-01 | hb(started,key_set) 수신 | `unknown→online` |
| L-02 | hb(started=false) | `idle`, 사용 가능 목록에서 빠짐 |
| L-03 | 수신 후 FakeClock 을 stale, offline 기준만큼 진행 | `online→stale→offline` 순서, 각 1회 |
| L-04 | FakeBroker 에서 노드 강제 끊김 → Will `offline` | 시간 경과 없이 `offline(reason=will)` |
| L-05 | FakeSerialPort 분리 | 링크 `disconnected→backoff`, 그 포트 노드만 `offline`, 다른 포트 노드 상태 불변 |
| L-06 | 분리 후 같은 USB 일련번호로 다른 경로에 재등장 | 재연결 성공, `PING` 송신 기록 |
| L-07 | 재연결 시 FakeNode 가 재부팅 상태(`key_set=false`), `auto_reprovision=true` | `ID, KEY, …, START` 순서 송신, 이후 `online`. 기록·로그에 KEY 값 없음 |
| L-08 | 같은 상황, `auto_reprovision=false` | 명령 송신 없음, `idle` |
| L-09 | 연결 계속 실패, SeededRng | 백오프 간격 열이 seed 로 결정되고 상한 넘지 않음, `max_attempts` 후 `failed` |
| L-10 | 시리얼 소스 하류 큐 포화 | 시리얼 읽기 계속, `backpressure_drop` 증가, 다른 소스 처리 지속 |
| L-11 | 재생으로 L-03 기록을 다시 돌림 | 같은 상태 전이·시각 |

### 7.6 어댑터 개별

| # | 입력 | 기대 결과 |
|---|---|---|
| A-01 | csv: trials.started_at 있음 | `t_server_kind=derived`, `t_server_ms = started_at + t_rel_s` |
| A-02 | csv: started_at 없음 | `t_server_kind=virtual`, `boot_id=csv-<trial_id>` |
| A-03 | replay: SHA-256 불일치 | `failed(hash_mismatch)`, 프레임 0 |
| A-04 | replay `max` vs `realtime`(FakeClock) | 이벤트 열 동일 |
| A-05 | sim `envelope_level=L0/L1/L2` 같은 시나리오·seed | 세 경우 obs 이벤트 본문 동일, L0 만 seq null |
| A-06 | serial: 한 줄이 3조각으로 도착 | 이벤트 1 |
| A-07 | serial: `max_line_bytes` 초과 줄 뒤 정상 줄 | 초과 줄 `oversize`, 다음 줄 정상 |
| A-08 | http: 정상 배치 | 200, `max_contiguous_seq` 정확 |
| A-09 | http: 큐 포화 | 503, 같은 요청 재전송 시 dup 로 처리 |
| A-10 | relay-otg 프레임(줄 5개, t_relay 포함) | 이벤트 5, `transport=relay, relay_mode=otg, t_relay_ms` 보존 |
| A-11 | 미등록 `relay_id` | `relay_unknown` 전체 거부 |
| A-12 | relay-hotspot(=mqtt 경로 + 설정 표시) | 이벤트에 `relay_mode=hotspot`, 그 외 mqtt 와 동일 |

---

## 8. 완료 기준

1. §7 전 시험이 하드웨어·네트워크·브로커 없이 `make` 대상 하나로 통과(QA-FR-01).
2. 계약 시험 C-02(같은 입력 → 어댑터 무관 같은 이벤트)를 csv/replay/sim/serial/mqtt/http/relay-otg 가 통과(QA-FR-02).
3. 출력 전체(이벤트·기록·로그·통계) 문자열 검사에서 금지 값·KEY 값 0건(QA-FR-06).
4. 같은 기록 재생 2회의 이벤트·노드 상태·통계가 바이트 단위 동일(ING-NFR-01).
5. 디코더 이후 코드가 시리얼·MQTT·HTTP 라이브러리를 참조하지 않음(의존성 검사, ING-NFR-02).
6. 세 프로세스 구조 후보(G-03)에서 `RawFrame`/`LinkStatus` 직렬화 왕복 시험 통과.
7. 펌웨어 제안 FW-P1~P7 은 이 문서에 제안으로만 존재하고 펌웨어 코드는 변경 없음.
8. 이 문서의 "실측 후" 키는 실측 결과(실험 ID 기록) 전까지 기본값 없이 설정 누락 시 명확한 오류(종료 코드 규칙은 구현 위치 결정 후 따름).

---

## 9. 미결정

| ID | 사항 | 선택지와 트레이드오프 | 제안(채택 아님) |
|---|---|---|---|
| U-01 | 기록·재생 대상(G-04 하위) | (a) 정규화 `IngestEvent` 만 — 단순, 디코더 회귀는 별도 고정 입력 필요 / (b) 게이트 통과 봉투(원 수준 L0~L2)도 — 디코더·SeqTracker 까지 재생으로 재현, 저장량 증가 | 두 형태 모두 `decode_hint` 로 받을 수 있게만 구현 |
| U-02 | L0(현행 펌웨어) 계속 허용 여부 | (a) 허용 — 지금 장비로 바로 사용, 유실은 hb 추정뿐 / (b) L1 이상만 — 판정 정확, 펌웨어 변경 선행 | 펌웨어 변경 전까지 허용 |
| U-03 | `boot_id` 생성 방법(FW-P1 채택 시) | (a) 부팅 시 하드웨어 난수 — 비휘발 저장 불필요, 충돌 확률 낮음 / (b) NVS 부팅 카운터 — 순서 알 수 있음, 플래시 쓰기·초기화 시 겹침 / (c) (a)+(b) | — |
| U-04 | 창 밖 seq, L0 해시 중복 정책 | 버림(중복 위험 0, 정상 데이터 손실 가능) / 표시 후 통과(데이터 보존, 하류가 판단) | 표시 후 통과 |
| U-05 | MQTT QoS·세션 | QoS0 — 유실 가능, 부담 적음 / QoS1 — 중복(seq 로 처리), outbox RAM 한도 / QoS2 — 부담 큼. clean vs persistent 세션 | 실측(유실률) 후 |
| U-06 | 주 전송(G-13 하위 "주 전송 미결정") | MQTT / HTTP / 둘 다(어댑터는 둘 다 구현, 시연 기본만 선택) | ingest D1 제안과 같음 |
| U-07 | 재부팅 후 자동 재설정(KEY 재전송) | 자동 — 무중단, 키가 서버·릴레이 메모리에 상주 / 수동 — 안전, 시연 중 끊김. relay-otg 면 키가 폰에 있어야 함 | G-07 키 배포 결정에 종속 |
| U-08 | 폰 릴레이 앱 범위 | hotspot 은 앱 불필요 / otg 는 USB 권한·호환 미확인, 앱이 명령 채널까지 담당하는지 / ble 는 노드 송신 필요 → 펌웨어 규칙·관측 무선 충돌 | hotspot·otg 먼저 서버 측 시험, ble 는 펌웨어·윤리 검토 후 |
| U-09 | 릴레이 프레임 형식 | §3.5 JSON 묶음 / NDJSON 줄 그대로 + 헤더 / MQTT 릴레이 토픽 재발행 | §3.5 |
| U-10 | 배치(FW-P2)와 512 B 줄 한도 | 버퍼 확대 / 배치 크기 제한 / 배치 미도입 | 줄 잘림 실측 후 |
| U-11 | 큐 포화 정책 | 최신 버림 / 오래된 것 버림 / 소스별 차등 | — |
| U-12 | HTTP·MQTT 인증·TLS | G-15 보안 미결정에 종속 | — |
| U-13 | 시리얼 포트 식별 | USB 일련번호 / OS 경로 / 노드 `observer_id` 응답으로 매칭 — XIAO·C5 의 USB 일련번호 노출 여부 미확인 | 실기 확인 후 |
| U-14 | 핫스팟 사용 시 C5 관측 채널 제약 | 폰 AP 채널 고정 가능 여부 미확인 | 0단계 시험 |
| 기타 | stale/offline 기준, 큐 용량, dedupe 창, rewind 한계, keepalive, 최대 프레임 크기 | G-17 실측 후 | — |

---

## 10. 참고

- 저장소 문서: `docs/decisions.md`(G-01·02·03·04·06·07·12·13·15·16·17), `docs/planning/ingest_server_ui.md` §2·3·5·8·10·11(D1·D2·D3·D8·D10), `docs/planning/architecture.md` §2·4·5·6, `docs/planning/simulation_replay.md` §2·6·7, `docs/planning/detection_privacy_quality.md`(PRV-FR, QA-FR), `docs/planning/repo_gap.md`(어댑터 이전 단계).
- 펌웨어: `firmware/README.md`(프로토콜·한계), `firmware/AGENTS.md`(송신 금지·출력 필드), `firmware/components/aiglass_common/aiglass_common.c`(`ag_emit_line` 50 ms 쓰기 제한, `hb_task`, `hello`), `.../include/aiglass_common.h`(`AG_LINE_MAX 512`), `.../Kconfig`(`AIGLASS_HEARTBEAT_MS` 기본 5000), `firmware/node_ble/main/main.c`·`firmware/node_wifi/main/main.c`(obs·hb 필드).
- 하드웨어: `devices/hardware_plan.md` §2.2(릴레이 폰 ≠ 페어링 폰), §3.2(연결 방식), §3.3(배치 업로드 계획).
- 근거 노트: `knowledge/transport_timesync.md` §1(MQTT QoS·Keep Alive·Will·Retained, ESP-MQTT outbox), §2(SNTP·RFC 5905), §3(워터마크), §6(Android 포그라운드 서비스).
- 개인정보 규칙 원천: `tools/aiglass/schema.py`(`FORBIDDEN_COLUMNS`, `MAC_RE`), `data/README.md`(observations·trials 컬럼).
