# 종료 보고서 API (REPORT-01~03)

2026-11-10 · [S15P31B104-117](https://ssafy.atlassian.net/browse/S15P31B104-117) · 기준 API 명세 v0.2 §8(REPORT-01~04). 실행 스키마는 V1 `exam_report`이며 마이그레이션을 추가하지 않았습니다.

| ID | Method · URL | 권한 | 화면 |
|---|---|---|---|
| REPORT-03 | `POST /api/v1/sessions/{sessionId}/reports` | ORG, HQ | 교시 종료 후 생성 |
| REPORT-01 | `GET /api/v1/reports?examId&periodId&roomId&cursor&limit` | ORG, HQ, 배정 HALLWAY | D-01 교시 요약(`periodId` 필터), D-02 목록 |
| REPORT-02 | `GET /api/v1/reports/{reportId}` | ORG, HQ, 배정 HALLWAY | D-03 상세 |

REPORT-04(PDF)는 구현하지 않았습니다. 경로는 계속 차단됩니다.

## 생성 (REPORT-03)

- 세션이 `ENDED`이고 `ended_at`이 있어야 합니다. 아니면 409 `REPORT_NOT_READY`.
- 세션 행을 잠그고 사건(`detection_event`)·조치(`event_action`)·센서 장애(`sensor_fault`)·세션 조건을 읽어 `summary_json`에 저장합니다. 상태는 바로 `COMPLETED`입니다. 비동기 생성(`QUEUED`/`FAILED`)은 쓰지 않습니다.
- 응답 코드는 명세 v0.2대로 202입니다. 새로 만들었는지는 `created`로 구분합니다.
- 지문은 원천 기록(사건·조치·센서 장애, 세션의 데이터 종류·시각·설정 스냅샷)으로만 계산합니다. 한계 문구 같은 코드 상수와 담당자의 현재 역할(`recorderRole`)은 넣지 않습니다.
- 저장 본문의 SHA-256 지문이 직전 개정판과 같으면 새 행을 만들지 않고 기존 개정판을 `created:false`로 돌려줍니다. 다르면 `revisionNo`를 1 올린 새 행을 만듭니다. 기존 행은 고치지 않습니다.
- `closedAt`은 세션의 `ended_at`, `generatedAt`은 생성 시각입니다.
- **자동 생성:** 분석 서버가 교시 종료(STOP)를 적용했다고 확인하거나, 분석 서버가 없는 환경에서 종료를 바로 적용해([교시 제어](period-control-api.md)) 세션이 `ENDED`가 되면, 그 트랜잭션이 커밋된 뒤 같은 규칙으로 보고서를 만듭니다(`SessionEndedEvent`). 별도 트랜잭션이라 실패해도 종료 기록은 남고, 본부가 REPORT-03으로 다시 만들 수 있습니다.
- **종료 뒤 현장 결과:** 끝난 세션 사건에 감독관 현장 결과(`FIELD_RESULT`)가 들어오면 같은 경로로 다시 만들어 새 개정판이 됩니다. 미처리 사건을 교시 뒤에 처리해도 보고서에 반영됩니다(S15P31B104-217).

```json
{"data":{"reportId":"501","sessionId":"101","revisionNo":1,"status":"COMPLETED","generatedAt":"2026-11-10T01:05:00Z","created":true},"meta":{}}
```

## 목록 (REPORT-01)

- 세션마다 최신 개정판 한 건을 `reportId` 내림차순으로 돌려줍니다. `limit` 기본 20, 1~100. 커서는 불투명 문자열입니다.
- 범위: ORG는 자기 기관, HQ는 담당 시험, HALLWAY는 배정 고사실. PROCTOR는 403입니다. 필터로 준 시험·교시·고사실은 각각 권한을 검사해 범위 밖이면 403입니다.
- 명세 예시의 다섯 필드에 화면용 필드를 더했습니다: `closedAt`, `examId`, `examName`, `examDate`, `periodId`, `periodNo`, `periodName`, `roomId`, `roomName`, `summary`(아래 요약 그대로).
- 페이지를 넘기는 사이 어떤 세션에 새 개정판이 생기면 그 세션은 이후 페이지에 나오지 않습니다. 개정 생성 뒤에는 목록을 처음부터 다시 받습니다.
- D-01 교시 종료 요약은 `GET /api/v1/reports?periodId={periodId}` 결과를 고사실별로 보여 주면 됩니다. 별도 요약 API는 만들지 않았습니다.

## 상세 (REPORT-02)

```json
{
  "data": {
    "reportId": "501", "sessionId": "101", "revisionNo": 1, "status": "COMPLETED",
    "generatedAt": "2026-11-10T01:05:00Z", "closedAt": "2026-11-10T01:00:00Z",
    "examId": "1", "examName": "…", "examDate": "2026-11-19", "periodId": "7", "periodNo": 1, "periodName": "1교시 국어", "roomId": "3", "roomName": "101호",
    "laterRecordsExist": false,
    "summary": {
      "incidentCount": 2, "bySeverity": {"INFO": 1, "SUSPICIOUS": 0, "HIGH": 1},
      "deviceFoundCount": 0, "noDeviceCount": 1, "inconclusiveCount": 0, "pendingCount": 1, "otherResultCount": 0,
      "sensorFaultCount": 1, "unrecoveredSensorFaultCount": 1
    },
    "conditions": {
      "dataKind": "LIVE", "startedAt": "2026-11-10T00:00:00Z", "endedAt": "2026-11-10T01:00:00Z",
      "layoutVersion": 3, "configHash": "…", "policyVersion": "control-mvp-v1",
      "limitations": ["무선 관측만으로 안경 모델·부정행위·정확한 좌석을 확정하지 않습니다.", "관측이 없다는 것은 기기가 없다는 뜻이 아닙니다."]
    },
    "events": [{"eventId": "1", "sourceEventId": "a-1", "revision": 2, "eventVersion": "0", "severity": "HIGH", "status": "OPEN",
                "fieldResult": null, "firstObservedAt": "…", "lastObservedAt": "…"}],
    "actions": [{"actionId": "1", "eventId": "1", "actionType": "HQ_ACK", "resultValue": null, "note": "확인함",
                 "correctsActionId": null, "recorderRole": "HQ", "actedAt": "…", "recordedAt": "…"}],
    "sensorFaults": [{"faultId": "1", "nodeId": "1", "faultType": "HEARTBEAT_LOST", "startedAt": "…", "recoveredAt": null}]
  },
  "meta": {}
}
```

- 저장된 개정판을 그대로 돌려줍니다. `laterRecordsExist`는 지금 DB 기록으로 다시 계산한 지문이 저장 지문과 다를 때 `true`입니다(명세의 "이후 추가 기록 있음"). 새 개정판은 REPORT-03을 다시 호출해야 만들어집니다. 상세 조회마다 원천 기록을 다시 읽으므로 짧은 주기 자동 새로고침은 피합니다.
- `pendingCount`는 `field_result`가 비어 있는 사건 수입니다. 담당자가 [현장 결과(FIELD_RESULT)](event-action-api.md)를 기록하면 기기 발견·기기 없음·판단 불가로 옮겨 셉니다. 결과 메모(예: AI 글래스 발견)는 `actions[].note`, 결과 값은 `actions[].resultValue`에 들어갑니다.
- 사건 분석 원문(`analysis_json`)과 신호 키는 넣지 않습니다. 위치 후보·신호 요약은 사건 조회 계약([event-api-contract.md](event-api-contract.md), Jira 26)이 정해진 뒤 추가합니다.
- 오류: 400 `INVALID_REQUEST`(ID·limit·커서 형식), 401 `AUTH_REQUIRED`, 403 `ACCESS_DENIED`(범위 밖·없는 보고서), 409 `REPORT_NOT_READY`.

## FE 연결

`frontend/src/api/report/service.ts`가 이 API를 화면 타입으로 옮깁니다. 서버 계정으로 접속했으면 서버 보고서를, 아니면 목업을 읽습니다. 초안 경로(`api/report/http.ts`)는 지웠습니다.

- 목록(D-02)은 커서를 끝까지 따라가 한 번에 받습니다(최대 1,000건). 교시 요약(D-01)은 같은 교시 번호의 가장 최근 시험 보고서를 모읍니다.
- 상세(D-03)의 배치는 `GET /rooms/{roomId}`의 현재 배치입니다. 저장 당시 배치가 아니라 화면에 "현재 고사실 배치"로 적고, 보고서의 `layoutVersion`과 다르면 "보고서 작성 뒤 배치가 바뀌었어요"를 붙입니다. 센서 위치는 `GET /sensors`의 설치 위치를 씁니다.
- 현장 결과(FIELD_RESULT)가 아직 409라 사건이 있으면 모두 미처리로 세고, 상세는 "처리 중", 교시 요약은 "미처리 있음"으로 보입니다.
- 목록이 1,000건을 넘으면 나머지는 받지 않고 브라우저 콘솔에 경고를 남깁니다.
- 아직 저장되지 않는 후보 좌석·신호·센서 가동률·감독관 이름은 비워 두고 화면에 "기록 없음"·"—"으로 표시합니다. `laterRecordsExist`는 "이후 추가 기록 있음" 배지로 보입니다.
- 결과 매핑: `DEVICE_FOUND`→기기 발견, `NO_DEVICE`→오탐, `INCONCLUSIVE`→판단 보류, 비어 있음→미처리. 센서 장애는 사건 목록에 함께 싣고 복구되면 이상 없음, 아니면 판단 보류로 둡니다(미처리로 세지 않음).

초안과의 차이:

| FE 초안 | 이 API |
|---|---|
| `GET /hq/reports` | `GET /api/v1/reports` |
| `GET /hq/periods/{periodNo}/summary` | `GET /api/v1/reports?periodId=` (교시 ID) |
| `ReportRow.incidentCount`, `topKind` | `summary.incidentCount`, `summary.bySeverity` |
| `IncidentResult` (`found` 등) | `fieldResult` (`DEVICE_FOUND`·`NO_DEVICE`·`INCONCLUSIVE`·null) |
| `candidates`, `signal`, `sensorUptime`, `proctorName` | 없음 (분석·운영 데이터 계약 후) |

## 미정

- PDF(REPORT-04), 비동기 생성 상태.
- 보고서에 넣을 분석 근거 필드(26), 정정 정책(CORRECTION).
