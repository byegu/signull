# RF 분석 서버 ↔ 서비스 서버 제어 계약

2026-11-04 · schemaVersion1 · S15P31B104-135/136. 현재 RF 분석 수신부는 별도 구현 대상입니다. `ai/layout-api`에 아래 기능이 있다고 가정하지 않습니다. HTTP 실제 상대 서버를 띄운 통합 테스트로 서비스 서버 쪽 계약을 검증합니다.

## 인증과 공통 규칙

- 분석→서비스: `Authorization: Bearer <CONTROL_SERVICE_TOKEN>`.
- 서비스→분석: `Authorization: Bearer <CONTROL_OUTBOUND_TOKEN>`.
- 각 방향 키는 별도32자 이상 비밀값입니다. 사용자 JWT로 내부 API를 호출할 수 없습니다. 키 미설정은 차단됩니다. 내부망/TLS 배포가 전제이며 리다이렉트로 키를 전달하지 않습니다.
- ID는 양의 BIGINT 문자열, UUID는 표준 문자열, 시각은 UTC ISO8601, 구성 hash는 SHA-256입니다. 정수/boolean을 문자열에서 추정하지 않습니다.
- 서비스 서버 응답은 기존 `{data,meta}` 또는 `{error,meta}`입니다. 내부 응답 Cache-Control:no-store. 알 수 없는 내부 경로는 닫힙니다.

## 1. 현재 준비 문맥 조회 (분석→서비스)

`GET /internal/v1/sessions/{sessionId}/preparation-context`

```json
{
  "data":{
    "sessionId":"1","configHash":"64자리 구성 해시",
    "configuration":{
      "dataKind":"LIVE","layoutVersion":1,"layout":{},
      "sensors":[{"nodeId":"1","nodeUid":"노드 UID","placement":{"x":1,"y":1,"z":2,"enabled":true},"capabilities":{}}],
      "allowedSignals":[{"signalKey":"불투명 신호 키","signalType":"BLE"}]
    },
    "measurementRequests":{
      "EMPTY_ROOM":{"measurementId":"4548fa2e-fbd1-48da-b051-60ff355f1cb7","commandId":"83208199-575c-4665-a91c-b201e18aa6c3","phase":"EMPTY_ROOM","status":"QUEUED","dispatchStatus":"NOT_DISPATCHED","requestedAt":"2026-11-04T01:00:00Z","version":1,"requestedLayoutVersion":1,"comparisonPerformed":false,"comparisonMeasurementId":null}
    }
  },
  "meta":{}
}
```

예시의 빈 layout/capabilities는 축약 표시이며 실제 검증 가능한 데이터는 아닙니다. measurementRequests는 기존 영속 접수에서 각 단계의 최신 receipt이며 없으면 해당 키가 없습니다. 분석은 이 measurementId/구성으로 실제 관측을 수행해야 합니다. configHash는 서비스가 만든 문맥 바인딩이며 직접 다른 기준으로 재해석하지 않습니다. 구성/허용 목록이 변경됐으면 문맥을 다시 읽고 다시 측정합니다.

재준비 이후에는 `measurementRequests`에 새 준비의 접수만 표시합니다. 구성 해시가 같아도 이전 측정 ID는 현재 증거에서 거절되므로 문맥을 다시 읽고 두 단계의 새 ID로 측정합니다.

## 2. 준비 증거 제출 (분석→서비스)

`PUT /internal/v1/sessions/{sessionId}/preparation-evidence`

```json
{
  "reportId":"c101d20b-363e-4bbc-a75a-ded95c411bd8",
  "configHash":"문맥에서 받은 64자리 해시",
  "checkedAt":"2026-11-04T01:00:20Z","analysisReady":true,
  "nodes":[{"nodeUid":"선택된 노드 UID","heartbeatAt":"2026-11-04T01:00:20Z"}],
  "phases":[
    {"phase":"EMPTY_ROOM","measurementId":"4548fa2e-fbd1-48da-b051-60ff355f1cb7","startedAt":"2026-11-04T01:00:00Z","completedAt":"2026-11-04T01:00:10Z","valid":true,"unresolvedCount":0},
    {"phase":"AFTER_COLLECTION","measurementId":"d8900ffc-a6c5-4bbe-94c7-68805ac62d2f","startedAt":"2026-11-04T01:00:10Z","completedAt":"2026-11-04T01:00:20Z","valid":true,"unresolvedCount":0}
  ]
}
```

nodes에는 활성 센서 **전체와 정확히 동일한 UID 집합**을 넣고 중복/추가 노드는 금지합니다. 위 한 노드는 축약 예시입니다. phases는 두 단계만 허용합니다. 측정·신선도·능력 검사값은 [정책](control-mvp-policy.md) 참조. 실제 분류 알고리즘의 valid를 서비스가 대신 계산하지 않습니다. 서명된 사용자 입력이나 baseline_json의 arbitrary valid를 증거로 수락하지 않습니다.

200 data: `{sessionId,reportId,version}`. 최초 접수 version은 READY 요청에 사용합니다. 같은 reportId+같은 body는 처음 version을 재사용하며, 다른 내용이면409 COMMAND_PAYLOAD_CONFLICT입니다. READY 이후 heartbeat/checkedAt을 갱신하려면 새 reportId와 **기존 phases 배열 그대로** 보내야 합니다. 기준선/snapshot은 유지됩니다. checkedAt은 해당 세션의 직전 보고보다 반드시 늦어야 합니다(같은 reportId 재시도 제외). 이전/같은 checkedAt은409 EVIDENCE_OUT_OF_ORDER이며 오래된 정상 보고로 새 부정 보고를 덮어쓸 수 없습니다. 시간 정밀도가 낮다면 동일 시각에 서로 다른 상태 보고를 생성하지 않습니다.

**200은 보고 접수이며 준비 통과가 아닙니다.** 구성이 일치하고 측정/노드 바인딩과 checkedAt이 유효한 보고의 analysisReady=false 또는 오래된 heartbeat는 최신 부정 관측으로 저장합니다. baseline/snapshot은 보존하고 READY 세션의 저장된 readiness.ready=false/analysisState=NOT_READY로 표시합니다. 이후 START/READY 검사는 최신 부정 관측으로 차단됩니다. 회복하려면 더 늦은 checkedAt의 정상 보고를 보내야 합니다. 형식/해시/측정ID·단계/선택 노드 집합 불일치 등409는 저장/버전 증가 없이 반환합니다.

## 3. 세션 명령 전달 (서비스→분석)

`PUT {CONTROL_ANALYSIS_BASE_URL}/internal/v1/sessions/{sessionId}/commands/{commandId}`

```json
{
  "schemaVersion":1,"sessionId":"1","commandId":"65696c57-8cc2-3280-a51d-619b41ec484c",
  "generation":1,"type":"START","configHash":"고정 구성 해시","dataKind":"LIVE",
  "configSnapshot":{"schemaVersion":2,"policyVersion":"control-mvp-v1","configHash":"고정 구성 해시","dataKind":"LIVE","layoutVersion":1,"layout":{},"sensors":[],"allowedSignals":[],"baselineEvidence":{}},
  "baseline":{},"allowedSignals":[]
}
```

STOP은 type=STOP, 증가한 generation, `effectiveAt`(논리적 cutoff)을 추가합니다. snapshot/baseline은 READY 때 검증한 사본이며 다시 현재 초안으로 계산하지 않습니다.

분석 서버는 명령을 **영속/멱등 접수한 뒤200 또는202**를 반환하고 실제 적용 결과를 다음 콜백으로 전달합니다. 서비스는 응답 헤더의 상태만 읽고 본문 스트림을 즉시 닫으므로 응답 본문을 끝내지 않아도 다음 명령을 막지 않습니다. 응답 body는 상태 확정 근거로 사용하지 않습니다. 같은 commandId의 재전송을 다시 실행하거나 이전 generation START를 최신 STOP 뒤에 실행하면 안 됩니다. 최고 generation의 키는 **sessionId**이며 `(sessionId, commandId)`의 payload 동일성을 보존해야 합니다. generation은 교시마다1부터 시작하므로 고사실ID만으로 최고 generation을 저장하면 다음 교시를 잘못 거부합니다. 물리적 노드 점유와 이전 세션 중단 여부는 별도로 확인해야 합니다. 부분 실패도 각 세션별 결과를 콜백합니다. 센서 하드웨어 ACK와 이 분석 서비스 ACK의 관계는 분석 구현에서 실제 중단/시작 기준을 맞춰야 합니다.

## 4. 적용 결과 (분석→서비스)

`PUT /internal/v1/sessions/{sessionId}/commands/{commandId}/result`

```json
{"state":"APPLIED","generation":1,"configHash":"명령의 해시","acknowledgedAt":"2026-11-04T01:00:23Z"}
```

```json
{"state":"FAILED","generation":1,"configHash":"명령의 해시","acknowledgedAt":"2026-11-04T01:00:23Z","errorCode":"CONFIG_NOT_SUPPORTED"}
```

state는 APPLIED/FAILED만, FAILED errorCode는64자 이하 `[A-Z0-9_]+`입니다. 생 MAC/개인정보/예외 메시지를 넣지 않습니다. acknowledgedAt은 명령 생성 시각보다 시계 허용오차 이상 앞서거나 서버보다 허용오차 이상 미래이면400입니다. 서버 상태 전이 시각은 이 값을 신뢰하지 않고 서버 접수 시각을 사용합니다.

200 data: `{commandId,state,sessionState,ignored}`. 이미 STOP으로 대체된 START는 ignored=true/state=SUPERSEDED입니다. 같은 의미의 결과 재전송은200, 동일 명령의 다른 결과/시각/errorCode는409입니다. 따라서 콜백 재시도 시 최초 결과 body를 보존해야 합니다. session/command/generation/configHash 불일치409, 인증401입니다. 최종 FAILED는 후속 APPLIED로 번복할 수 없습니다. 전송 타임아웃만 난 명령은 최신 세대에 한해 늦은 유효 APPLIED를 받을 수 있습니다.

## 4-1. 활성 고사실 조회 (분석→서비스, 계약 ar-1)

`GET /internal/v1/analysis/active-rooms` · S15P31B104-213 · 안경 분석기 문맥 연결 안 B([glasses-pipeline/03-context-linkage.md](glasses-pipeline/03-context-linkage.md) §4, [00-decisions.md](glasses-pipeline/00-decisions.md) "active-rooms 계약 ar-1"). 코드 `backend/.../service/event/internal/ActiveRooms*`.

- 인증: 위 `CONTROL_SERVICE_TOKEN` → `ANALYSIS_SERVICE`(사건 콜백과 같음). GET만 열려 있습니다. 토큰 없음·불일치·사용자 JWT는 401 `AUTH_REQUIRED`입니다.
- 범위: 서비스 토큰에는 기관 구분이 없어 **전 기관**의 활성 세션을 돌려줍니다. 기존 내부 API(`preparation-context`, `sensor-batches`, 사건 콜백)도 기관 검사 없이 세션·센서 ID로 동작합니다.
- 대상: `exam_room_session.state IN (STARTING, RUNNING, STOPPING)`, sessionId 오름차순. 사건 콜백이 받는 세션 집합과 같습니다. 없으면 `rooms: []`.
- `sensors`: `config_snapshot.sensors` 배열이 있으면 그것을 씁니다(빈 배열 포함, READY 때 배치에서 켠 센서만 저장됨 → `enabled`는 항목의 `enabled`, 없으면 `placement.enabled`, 없으면 true). 배열이 없으면 현재 `sensor_node WHERE exam_room_id`를 쓰고 `placement_json.enabled = true`만 `enabled: true`입니다. nodeUid 오름차순.
- `layoutVersion`: 스냅샷의 정수 값(READY 시점 고정)을 우선 씁니다. 스냅샷에 없으면(시연 모드로 고른 PREPARING 세션, 교시 되돌리기 후 세션 등) 현재 `exam_room.layout_version`을 돌려주므로 null이 아닙니다(`sensors`와 같은 규칙). `startedAt`: 없으면 null.
- `version`: 정렬된 `rooms` 배열을 JSON으로 직렬화한 SHA-256(16진수 64자). `generatedAt`은 포함하지 않으므로 내용이 같으면 같은 값입니다. 분석기는 이 값으로 변경 여부만 비교합니다.

```json
{"data":{"version":"<sha256 hex>","generatedAt":"2026-11-20T01:12:00Z",
  "rooms":[{"sessionId":"101","roomId":"27","state":"RUNNING","dataKind":"LIVE","layoutVersion":3,
            "sensors":[{"nodeUid":"OBS-B01","enabled":true}],"startedAt":"2026-11-20T01:00:00Z"}]},
 "meta":{"requestId":"…","serverTime":"…"}}
```

## 5. 후속 구현에서 맞출 항목

RF 분석팀은 위 명령 수신·세대 fencing·멱등 저장·실제 센서 적용 판단·결과 콜백을 구현해야 합니다. 기존 MQTT 수집/기준선 검토와 연결한 실측 검증은 별도입니다. 서비스 서버는 추정 ACK나 개발 fixture로 RUNNING/ENDED를 만들지 않습니다. 이벤트 수집 cutoff/재준비/강제 종료/STOP 최종 실패 수습 UI는 [정책 문서의 제한](control-mvp-policy.md)을 확인합니다.
