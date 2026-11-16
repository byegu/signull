# 분석기 문맥 연결 — MQTT 관측을 고사실·세션에 붙이는 방법

- 작성 2026-11-16 · Jira S15P31B104-213 · 기획 문서(코드 변경 없음). 확인한 브랜치 HEAD는 `949383d`(develop 위, 197·206·207 병합 포함)입니다.
- 표기: **[있음]** 코드로 확인, **[없음]** 구현 없음, **[제안]** 이 문서의 권장안(팀 확인 전), **[미정]** 아직 정하지 않음.
- AGENTS.md에 따라 명령/context API는 **미정**입니다. 아래 권장안은 확정이 아닙니다.

## 1. 결론 요약

1. MQTT `up` 토픽과 페이로드에는 **고사실·세션 ID가 없습니다**. `gateway_id`만 있고, 자동 발급 ID(`pr<감독관ID>-<기기키8>`)는 감독관과 노트북을 가리킬 뿐 고사실을 가리키지 않습니다.
2. 고사실은 서버 DB에서 정할 수 있습니다. `sensor_node.node_uid`는 **UNIQUE**이고 `exam_room_id`를 가집니다. 또한 READY~STOPPING 세션이 있는 고사실은 센서 위치를 바꿀 수 없습니다(`SensorService.requireMutable`). 그래서 진행 중에는 **관측의 `observer_id` → 고사실** 대응이 고정됩니다.
3. 세션은 그 고사실의 `exam_room_session` 중 `state ∈ {STARTING, RUNNING, STOPPING}`인 행입니다. 고사실·교시 쌍은 UNIQUE이고, 같은 고사실을 다른 교시가 동시에 쓰면 START가 `ROOM_IN_USE`로 막힙니다(`LifecycleService`). 따라서 동시에 활성인 세션은 고사실당 최대 1개입니다.
4. 분석기가 이 대응을 받아 올 **내부 API는 지금 없습니다**. `preparation-context`는 sessionId를 이미 알아야 부를 수 있습니다.
5. 사건 콜백은 roomId가 세션의 고사실과 같아야 저장됩니다. 저장되면 그 고사실을 범위에 가진 모든 SSE 연결로 전달됩니다. 대상은 감독관·복도 담당(배정 고사실), 본부 HQ(담당 시험 고사실), 기관 ORG(기관 전체 고사실)입니다.
6. **권장안 B [제안]**: 읽기 전용 내부 조회 API 하나를 추가하고, 분석기가 몇 초마다 폴링합니다. 정적 파일은 개발·재생용으로 남기고, 명령 수신부(안 A)는 명령/context API가 확정된 뒤로 미룹니다.

## 2. 실제 흐름

```
[웹/노트북]                                                [서비스 서버 api]                         [브로커 mosquitto]
감독관 로그인  POST /api/v1/auth/proctor/login ─────────▶ JWT
고사실 목록    GET /api/v1/me (roomIds) → GET /rooms/{id}
(노트북 agent.py rooms()/choose_room(); 하나면 자동 선택)
센서 목록      GET /api/v1/sensors?roomId=…  ───────────▶ sensor_node WHERE exam_room_id=…  (agent.py room_sensors/sync_nodes,
                                                                                               placement.enabled=false 제외)
센서 상태      PUT /api/v1/rooms/{roomId}/sensor-heartbeats ▶ sensor_node.status 등 갱신(그 고사실 센서만)
MQTT 계정     POST /api/v1/rooms/{roomId}/sensor-gateway-credentials {deviceKey}
                                   └▶ GatewayCredentialService.issue: 배정 확인 → gatewayId=pr<감독관>-<키8>
                                      ─ dynsec createClient(textname="signull exp=<초> room=<roomId>") ──▶ dynsec 계정
관측 발행     agent.py → gateway_publish.GatewayPublisher ─ signull/{env}/v1/gw/{gatewayId}/up ───────▶ ACL: %u 자기 토픽만 쓰기
                 items[0](파일 첫 줄만) = {src:"session", gateway_id, gw_boot_id, data_kind, listen_port, nodes:[room 센서 UID]}
                 items[] = {src:"node", msg:{type:"obs", observer_id, t_dev_ms, device_token, …}}
                                                                                    │
                       sensor-bridge ◀──────────────────────────────────────────────┤ (읽기 계정 sensor-bridge)
                       PUT /internal/v1/sensor-batches → SensorIngestService: node_uid→sensor_node_id 만 해석(고사실·세션 해석 없음)
                       glasses-analyzer ◀───────────────────────────────────────────┘ (읽기 계정 [제안/P2])
                       ── 고사실·세션 문맥: 현재 GLASSPIPE_CONTEXT_FILE(정적) 뿐 ──
                       PUT /internal/v1/sessions/{sid}/events/{track} → AnalysisEventCallbackService
                                   └▶ detection_event 저장 → EventStreamHub.publish(event.roomId) → SSE(감독관·HQ·ORG)
```

## 3. 근거 표

| 질문 | 근거(파일·함수·테이블) | 사실 |
|---|---|---|
| 감독관→고사실 배정 | `operator_room`(V1), `AuthStore.scope` | PROCTOR·HALLWAY는 `operator_room`의 고사실, HQ는 담당 시험의 고사실 |
| 노트북의 고사실 선택 | `infra/sensor-forwarder/agent.py` `ServiceClient.rooms`, `Agent.choose_room`, `cfg["room_id"]` | `/me`의 roomIds 중 하나를 고르고 로컬 설정에 저장합니다. 서버에는 이 선택을 따로 저장하지 않습니다(자격 발급·heartbeat 경로의 `{roomId}`로만 전달) |
| 센서 등록·목록 | `SensorController` `GET /api/v1/sensors`, `PUT /{nodeId}/placement`, `SensorService`(`exam_room_id`, `requireMutable`), `infra/provision-lab-sensors.sql` | 센서↔고사실은 `sensor_node.exam_room_id`이고, `node_uid`는 UNIQUE(`uq_sensor_node`)입니다. 세션 READY~STOPPING 동안에는 위치를 바꿀 수 없습니다 |
| 게이트웨이 자격 | `gateway/GatewayCredentialService.issue`, `DynsecCommands.gatewayId/textname` | ID는 `pr<감독관ID>-<deviceKey 앞 8>`입니다. 고사실은 **브로커 dynsec textname**에만 남고 DB 테이블은 없습니다. 같은 노트북이 다른 고사실로 다시 발급받으면 같은 ID에 textname만 덮어씁니다 |
| ACL | `infra/mosquitto/acl.server` | `pattern write signull/+/v1/gw/%u/up·status`. 토픽에는 고사실·세션 요소가 없습니다 |
| `up` 페이로드 | `docs/sensor-mqtt-contract.md` §3, `gateway_publish.py`(`head` = agent, gateway_id, gw_boot_id, data_kind + `{listen_port, nodes}`) | 고사실·세션 필드가 없습니다. `nodes`(고사실 센서 UID)는 **기록 파일 첫 줄(`record_from=0`) 하나**에만 있어서 늦게 붙은 구독자는 받지 못합니다. 수동 게이트웨이(`OBS-GW-1` 등)와 재생(`REPLAY-*`)에는 감독관 정보도 없습니다 |
| 저장 경로의 매핑 | `control/SensorIngestService`(`nodes(uids)`: `SELECT sensor_node_id,node_uid FROM sensor_node WHERE node_uid IN …`) | 고사실·세션은 해석하지 않습니다. `sensor_ingest_message`에는 `sensor_node_id`·`node_uid`만 저장됩니다 |
| 세션 상태 | `exam_room_session`(V1: `UNIQUE(period_id, exam_room_id)`, state CHECK), `LifecycleService`(START 시 `STARTING`, 분석 APPLIED 시 `RUNNING`, `ROOM_IN_USE`) | 고사실당 활성 세션은 최대 1개입니다. `data_kind`는 세션 열에 있습니다 |
| 기존 내부 조회 | `InternalControlController` `GET /internal/v1/sessions/{id}/preparation-context`(`PreparationEvidenceService.context`), `ControlConfiguration`(허용 경로 목록) | sessionId가 필요합니다. 응답에는 `configuration.sensors[].nodeUid`, `layoutVersion`, `layout`, `dataKind`, `allowedSignals`가 있습니다. "현재 활성 세션 목록" 조회는 없습니다 |
| 서비스→분석 명령 | `docs/service-interface.md` §3–§4, `CommandDispatcher`(`CONTROL_ANALYSIS_BASE_URL` 비면 미전송), `application.yml` `control.dispatch-enabled` | START/STOP에 sessionId·configSnapshot(sensors, layout)이 실립니다. 분석 쪽 수신부는 없습니다(`glasspipe/context/commands.py`는 자리만 둔 상태) |
| 사건 콜백 | `event/internal/AnalysisEventCallbackService.apply` | 세션 state가 STARTING/RUNNING/STOPPING이 아니면 거부하고, `roomId ≠ 세션 고사실`이면 400입니다. 저장 뒤 `event.roomId`로 메시지를 만듭니다 |
| SSE 범위 | `event/EventStreamHub.subscribe/publish`, `AuthStore.scope` | ORG는 기관 전체 고사실, HQ는 담당 시험 고사실, PROCTOR·HALLWAY는 배정 고사실입니다. **roomId가 맞으면 HQ·ORG에도 전달됩니다.** 범위는 연결 시점에 정하고 30분마다 다시 연결합니다 |

## 4. 분석기가 문맥을 얻는 방식

공통 전제: 관측 줄의 `msg.observer_id`(= `node_uid`)로 고사실을 정합니다. `gateway_id`는 보조 확인용으로만 씁니다. 분석기 쪽 인터페이스는 이미 있는 `ContextProvider` / `RoomContext`(`glasspipe/context/static.py`: session_id, room_id, sensor_uids, gateway_ids, layout_version, fpmap_id, data_kind)를 그대로 씁니다.

### 안 A — 기존 계약 재사용: START/STOP 명령 수신 (service-interface §3)

- 방식: 분석기가 `PUT {CONTROL_ANALYSIS_BASE_URL}/internal/v1/sessions/{sid}/commands/{cid}`를 받습니다. `configSnapshot.sensors/layout/layoutVersion/dataKind`로 `RoomContext`를 만들고, 결과는 `/result`로 콜백합니다.
- 장점: 계약이 이미 있습니다. 세션 시작·종료 시점을 정확히 알고, 구성 스냅샷이 READY 때 고정한 사본입니다. 백엔드는 바꾸지 않아도 됩니다(설정만).
- 단점: 세대 fencing, 영속 멱등 저장, 결과 콜백 재시도, 부분 실패 처리를 모두 구현해야 합니다. 분석기가 **세션 RUNNING 전이의 책임자**가 되어, 분석기가 죽으면 STARTING에 머물거나 FAILED가 됩니다. 탐지 품질과 시험 진행이 묶입니다. 분석기를 재시작하면 마지막 START를 다시 받을 방법이 따로 필요합니다(재전송은 미전송 명령에만 해당). 명령/context API가 미정이라 지금 확정할 수 없습니다.
- 변경 파일: `ai/glasses-pipeline/glasspipe/context/commands.py`(+ HTTP 수신, 영속 저장), `glasspipe/app.py`, `infra/compose.*.yml`(`CONTROL_ANALYSIS_BASE_URL`, `CONTROL_OUTBOUND_TOKEN`), 내부망 경로(P2).
- 담당: I4(분석기), I5/P2(설정). 백엔드는 변경 없음.

### 안 B — 읽기 전용 내부 조회 API 추가 [권장]

- 방식(이름·형식은 제안): `GET /internal/v1/analysis/active-rooms`, 인증은 기존 `ANALYSIS_SERVICE` 역할. 분석기는 5 s마다 폴링하고, 바뀐 것이 없으면 전체 `version` 해시로 비교합니다.

```json
{"data": {"version": "sha256…", "generatedAt": "…Z",
  "rooms": [{"sessionId": "101", "roomId": "27", "state": "RUNNING", "dataKind": "LIVE",
             "layoutVersion": 3, "sensors": [{"nodeUid": "OBS-B01", "enabled": true}],
             "startedAt": "…Z"}]},
 "meta": {}}
```

  - 대상: `exam_room_session.state IN ('STARTING','RUNNING','STOPPING')`
  - sensors: `config_snapshot.sensors`를 우선 쓰고, 없으면 `sensor_node WHERE exam_room_id`를 씁니다
  - layoutVersion: snapshot 값
- 장점: 작고 읽기 전용이며 상태를 바꾸지 않습니다. 분석기 장애가 시험 진행에 영향을 주지 않습니다. 재시작해도 다음 폴링에 바로 복구됩니다. DB 사실(UNIQUE `node_uid`, 진행 중 센서 고정)을 그대로 씁니다. 사건 콜백의 "활성 세션" 판정과 같은 집합을 줍니다.
- 단점: 새 API라 팀 승인이 필요합니다. 시작·종료가 최대 폴링 주기만큼 늦게 반영됩니다(STOP 뒤 늦게 보낸 사건은 콜백이 거부하므로 안전함). 세션이 STARTING이 되려면 READY를 거쳐야 하는데, READY는 분석 측 준비 증거를 요구합니다(`PreparationEvidenceService`). 이 선행 경로가 지금 개발 환경에서 어떻게 채워지는지 **확인이 필요합니다**.
- 변경 파일:
  - 백엔드: `backend/src/main/java/com/signull/service/control/`(또는 `event/internal/`)에 컨트롤러·서비스 1쌍, `control/ControlConfiguration.java` 허용 경로·known 경로 추가, 테스트(실제 PostgreSQL), `docs/service-interface.md` 항목 추가
  - 분석기: `glasspipe/context/service.py`(폴링 Provider), `glasspipe/config.py`(URL·주기), `tests/context/`
  - 인프라: `infra/compose.*.yml` 환경변수(토큰은 기존 `CONTROL_SERVICE_TOKEN` 재사용)
- 담당: 백엔드 API는 백엔드 담당 또는 I4(이미 콜백을 `event/internal/`에 둔 전례가 있음). 분석기는 I4, 설정은 I5.

### 안 C — 토픽·페이로드에서 직접

- 방식 1: `gatewayId`의 `pr<감독관ID>`로 감독관을 알아낸 뒤 배정 고사실을 조회합니다. 방식 2: agent가 `up` 또는 `session` 줄에 `room_id`를 넣습니다. 방식 3: 브로커 dynsec textname의 `room=`을 읽습니다.
- 장점: 게이트웨이가 고른 고사실을 바로 알 수 있습니다.
- 단점:
  - **세션(교시)은 어디에도 없어서** 결국 서버 조회가 필요합니다.
  - 감독관은 여러 고사실에 배정될 수 있어 방식 1만으로는 정할 수 없습니다.
  - 방식 2는 `up` v1 계약, agent, 서버 검증을 바꿔야 하고, 클라이언트가 주장하는 값이라 ACL이 검증하지 않습니다.
  - 방식 3은 브로커 관리 권한이 필요하고 DB가 아닌 곳을 진실로 삼게 됩니다.
  - 수동·재생 게이트웨이에는 해당하지 않고, `nodes`는 첫 줄에만 있습니다.
- 쓰임: 단독 안으로는 부족합니다. B의 보조 검증(그 게이트웨이의 관측 센서가 한 고사실에 속하는지, 섞이면 계수)에만 씁니다.
- 변경 파일(방식 2를 고를 때): `infra/sensor-forwarder/agent.py`, `gateway_publish.py`, `docs/sensor-mqtt-contract.md`(v 변경), `control/SensorIngestService.java`.

| 기준 | A 명령 수신 | B 조회 API | C 토픽·페이로드 |
|---|---|---|---|
| 세션 ID 확보 | 예 | 예 | 아니요 |
| 백엔드 변경 | 없음 | 작음(읽기 1개) | 방식 2는 계약 변경 |
| 분석기 장애가 시험 진행에 주는 영향 | 큼 | 없음 | 없음 |
| 재시작 복구 | 별도 설계 | 자동(폴링) | 첫 줄 유실 |
| 결정 상태 | 계약은 있으나 수신부 미정 | 새 제안 | 새 제안 |

## 5. 권장안 [제안]

1. B를 구현합니다. `observer_id → room → 활성 session` 대응을 서버 DB에서 받습니다.
2. 분석기 라우팅 규칙:
   - 관측의 `observer_id`가 활성 고사실 센서 목록에 없으면 버리고 `unknown_receiver`로 셉니다.
   - 묶음의 `data_kind`가 세션 `dataKind`와 다르면 버리고 `data_kind_mismatch`로 셉니다.
   - 한 `gateway_id`의 관측이 여러 고사실에 걸치면 계수·경고만 하고 버리지는 않습니다(센서가 고사실 고유이므로).
3. 정적 파일(`GLASSPIPE_CONTEXT_FILE`)은 개발·재생용으로 유지합니다. 두 Provider를 함께 쓸 때의 우선순위는 [미정]이며, 시작값으로는 서비스 Provider가 설정되면 정적 파일을 무시하는 것을 제안합니다.
4. 명령/context API가 확정되면 A로 옮기거나 A와 B를 함께 쓸 수 있도록 Provider 인터페이스를 유지합니다.
5. 사건 콜백은 지금처럼 `sessionId`와 `roomId`를 보냅니다. 그러면 HQ·ORG 화면에도 별도 작업 없이 전달됩니다.

## 6. 미정·확인 필요

- 명령/context API(AGENTS.md 미정): 안 B의 경로·형식·폴링 주기를 팀이 승인해야 합니다. A 도입 여부와 시점도 정해야 합니다.
- 개발 환경에서 세션이 READY → STARTING으로 가는 경로를 확인해야 합니다. 준비 증거는 분석 측 제출을 요구하는데 제출자가 없습니다. 활성 세션이 없으면 B도 빈 목록을 줍니다.
- "중앙 관리자가 모든 고사실을 본다"는 요구와 코드의 대응: 기관 ORG는 기관 전체, HQ는 **담당 시험**의 고사실만 봅니다. HQ도 전체를 봐야 한다면 범위 정책을 바꿔야 합니다([`organization-headquarters.md`](../organization-headquarters.md) 확인 대상).
- 세션 중 센서 교체·제외(`POST /sessions/{id}/sensor-replacements|sensor-exclusions`)를 B 응답에 어떻게 반영할지(snapshot과 현재 값 중 무엇을 쓸지) 정해야 합니다.
- 게이트웨이↔고사실을 서버에 저장할지(지금은 dynsec textname뿐), `data_kind_mismatch`를 서버 저장 단계에서도 검사할지 정해야 합니다.
- fingerprint 맵 ID를 B 응답에 실을지, 분석기 설정에 둘지 정해야 합니다. 고사실 맵을 관리할 위치도 미정입니다.
