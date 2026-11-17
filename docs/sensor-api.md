# 센서 조회·설치 위치 저장 API

Jira **S15P31B104-24**를 재사용합니다. 기존 에픽40·담당 강병구·진행 중·4주차를 유지하며 리뷰 목표는2026-10-30, 설치 저장·권한·동시성 검증을 포함한 초기 추정은3SP입니다. 팀 확정 추정이 아니며 상위 추정과 중복 합산하지 않습니다.

## 구현 범위

| 명세 | HTTP | 접근 | 결과 |
|---|---|---|---|
| SENSOR-01 | GET /api/v1/sensors | ORG/HQ/PROCTOR | 기관 소유 또는 현재 접근 고사실에 설치된 등록 수신 노드 목록 |
| SENSOR-02 | PUT /api/v1/sensors/{nodeId}/placement | ORG/HQ/PROCTOR·준비 권한 | 현재 설치 초안의 고사실·label·좌표·enabled·선택 reason 저장 |

현재 Notion API 목록과 자료 폴더의 SENSOR-01/02 상세 예시, ERD v0.2와 실행 스키마 V1, 기존 권한·고사실 API를 대조했습니다. 미구현 경로는 계속 차단합니다. 센서 등록·자동 발견·삭제·LED 식별·세션 교체/제외·MQTT 수집·분석 연동을 이번 API에 포함하지 않습니다. 적용된 V1과 개발 seed는 수정하지 않았습니다.

## 조회

`GET /api/v1/sensors?roomId=1&unassigned=false&limit=20`

- `roomId`는 양의 BIGINT 문자열입니다. `nodeId`도 DB sensor_node_id 문자열이며 장치의 `nodeUid`와 다릅니다.
- `unassigned` 생략: 접근 범위 전체. `true`: 현재 미설치 재고만. `false`: 설치된 노드만. 문자열 `true/false`만 허용합니다.
- `roomId`와 `unassigned=true`를 동시에 주면400입니다. 권한 밖·없는 방 ID는403입니다.
- ORG는 기관 소유 재고를 포함해 조회합니다. HQ는 담당 시험의 참여 고사실, PROCTOR는 현재 배정 고사실의 센서만 조회합니다. HALLWAY에는 센서 설정 목록 권한이 없습니다.
- 미설치 센서는 DB에 시험 귀속이 없습니다. **현재 구현에서는 기관만 미설치 목록 조회·최초 설치를 허용합니다.** 담당자 재고 접근·선택 정책은 미정이며 전 기관 재고를 담당자에게 자동 공개하지 않습니다. 담당자에게 `unassigned=true` 요청은403입니다.
- 기존 cursor/limit(기본20·최대100), sensor_node_id 오름차순 keyset을 재사용합니다. 커서는 권한이 아니며 매 요청 DB 범위를 다시 적용합니다.

```json
{
  "data": {
    "items": [
      {
        "nodeId": "1",
        "nodeUid": "dev-c3-01",
        "label": "앞쪽 왼편",
        "status": "UNKNOWN",
        "heartbeatAt": null,
        "observedAt": null,
        "lastSeenAt": null,
        "roomId": "1",
        "placement": {"x": 0.5, "y": 0.5, "z": 2, "enabled": false, "reason": "설치 초안 확인 중"},
        "capabilities": {
          "schemaVersion": 1,
          "boardModel": "XIAO ESP32-C3",
          "boardRevision": null,
          "firmwareVersion": null,
          "compiledIdfVersion": null,
          "hardware": {"ble": true, "wifi24GHz": true, "wifi5GHz": false},
          "validated": {"bleAdvertisementScan": false, "wifi24GHzPromiscuous": false, "wifi5GHzPromiscuous": false, "ledIdentify": false},
          "fixtureOnly": true
        }
      }
    ],
    "nextCursor": null
  },
  "meta": {"requestId": "example", "serverTime": "2026-10-28T06:00:00Z"}
}
```

기존 목록 예시에 재편집에 필요한 `roomId/placement/capabilities/lastSeenAt`를 추가한 DTO입니다. 미설치 `roomId`와 수신하지 않은 시각은null입니다. `placement/capabilities`는 현재 DB JSON을 반환하며 오래된 레코드가 빈 객체이면 UI는 미설정으로 표시해야 합니다. 응답 예시는 개발 fixture 설명이며 실측 증거가 아닙니다. 수신 시각은 저장값을 반환합니다. `status`가 `ONLINE`·`DELAYED`인데 `lastSeenAt`(서버 수신 시각)이 없거나 `signull.sensor.heartbeat-stale`(기본 `PT15S`, 환경변수 `SENSOR_HEARTBEAT_STALE`)보다 오래되면 응답만 `OFFLINE`으로 내립니다(LR-11, S15P31B104-213). DB 저장값은 바꾸지 않으며 `UNKNOWN`·`OFFLINE`은 그대로입니다.

## 설치 위치 저장

```http
PUT /api/v1/sensors/1/placement
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{
  "roomId": "1",
  "label": "앞쪽 왼편",
  "placement": {"x": 0.5, "y": 0.5, "z": 2, "enabled": true}
}
```

200의 data는 위 목록의 단일 센서 객체입니다. roomId·label·placement는 필수이며 label은공백 제외1~30자입니다. roomId는 JSON 문자열만 허용하며 숫자2를 문자열로 추정하지 않습니다. roomId=null 철거 API는 계약이 없어 제공하지 않습니다. `x/y/z`는 유한한 JSON 숫자이고 enabled는 실제 boolean이어야 합니다. reason은 생략/null 가능하며 제공한다면 공백 아닌 문자열입니다. 알 수 없는 placement 키는 저장하지 않습니다. 요청에 status/nodeUid/capabilities/조직 ID를 넣어도 장비 정보·소유권·수신 시각을 바꾸지 않습니다.

좌표계는 기존 고사실 `schemaVersion=1`, 단위m, 원점FRONT_LEFT입니다. x/y는 width/depth 및 실제 polygon 경계의 내부 또는 벽면이고 z는0부터height까지입니다. 오목한 방의 외부 점과 문자열 숫자, NaN/무한대·음수·누락은 거부합니다. 유효하지 않은 기존 고사실 배치도 임의 직사각형으로 추정하지 않습니다.

S15P31B104-102부터 고사실 객체는 [중심 기준 회전 계약](exam-room-api.md#객체-회전-계약-s15p31b104-102)으로 검증합니다. 센서 위치 x/y/z는 점이므로 회전하지 않습니다. 공통 LayoutValidator를 사용해 유효한 회전 배치의 설치/재저장을 허용하고, 회전 객체가 경계를 벗어난 잘못된 방 배치의 센서 저장은400 INVALID_PLACEMENT로 거부합니다. 배치 변경 후 켜진 기존 센서가 새 방 경계 밖이면409 SENSOR_PLACEMENT_CONFLICT이며 기존 설치·배치·버전을 보존합니다. 책상과 센서의 겹침 금지는 새로 정의하지 않았습니다.

**enabled는 현재 설치 초안 값만 저장합니다.** false 저장이 세션 센서 제외를 실행하거나 최소 센서 수를 만족시킨다는 뜻이 아닙니다. readiness·기준선 유효성·분석 서버 구성을 자동 변경하지 않습니다. 선택 이유가 필요하다는 운영 정책도 이 단계에서 추가 확정하지 않습니다.

## 영상 등록과 센서 연결 (S15P31B104-176)

영상 분석 결과의 센서 받침 시트 번호를 센서 라벨의 **설치 번호**와 짝짓습니다(연결 규칙 A). 센서 보드와 시트를 같은 번호로 짝지어 설치합니다.

- 설치 번호는 라벨에서 읽습니다. `S1`·`s01`·`W1`·`B1`·`1`·`센서 1`은 1번입니다. 번호가 없는 라벨(예: `C3-01`)은 시트와 짝짓지 않습니다.
- 한 시트에 BLE 센서(`S1`)와 와이파이 센서(`W1`)를 함께 두면 둘 다 그 시트 위치로 저장합니다. 화면 번호는 같은 설치 번호의 두 번째 센서부터 100씩 더해 겹치지 않게 하고, 평면도 이름표는 라벨을 씁니다.
- 결과 평면도는 찾은 시트를 등록 센서와 관계없이 모두 그립니다. 화면 번호는 DB ID가 아니라 설치 번호입니다(본부 대시보드·감독관 홈·배치 화면 공통).
- 확정하면 배치(`PUT /rooms/{id}/layout`)를 먼저 저장하고, 짝지은 센서마다 `PUT /sensors/{nodeId}/placement`로 위치(`x`·`y`, `z`=시트 높이, `enabled: true`)를 저장합니다. 같은 번호의 센서가 그 고사실에 없으면 저장하지 않고 "센서 연결이 필요해요"를 띄웁니다.
- 감독관은 자기 고사실에 이미 배정된 센서만 조회·저장할 수 있으므로, 시연 고사실에는 라벨 `S1`~`S6` 센서를 미리 배정해 둡니다.
- 번호가 있는 센서 중 시트를 못 찾은 센서는 배치에서 뺍니다(`enabled: false`, 기존 좌표 유지). 시트를 하나도 못 찾은 영상이면 센서를 건드리지 않습니다.
- 서버는 빼는 센서도 새 배치 안의 좌표를 요구하고 경계 위 점을 거절할 수 있어 좌표를 벽에서 1 cm 안쪽으로 보정합니다.
- 센서를 깜빡여 확인하는 방식(identify)은 아직 501입니다.

## 권한·충돌·동시성

- 현재 DB 주체·기관·시험·배정을 확인합니다. 담당자는 이전 방과 새 방 모두 접근 가능해야 하며, 권한 없는 방의 센서를 가져올 수 없습니다. ORG도 다른 기관 노드를 가져오거나 다른 기관 방에 설치할 수 없습니다. 잘못된 cross-organization FK도 허용 근거가 되지 않습니다.
- 미정 access_policy_json은 기존 인증 단계401, 미정 배정 validity_json은403으로 차단합니다. PROCTOR는 기존 준비 권한에 따라 시험 진행 중 조회·변경이 차단됩니다. 담당자 인증 발급 방식은 추가하지 않았습니다.
- 저장은 사전 범위 확인 → 센서 행 FOR UPDATE → 현재 이전·새 방 ID 오름차순 FOR UPDATE → 현재 권한·상태 재검사 → 좌표 검증 → 한 행 갱신 순서입니다. 잠금 대기 후 실제 이전 방을 다시 확인합니다. 같은 센서 동시 이동은 직렬화하고 마지막으로 커밋한 완전한 설치값이 남습니다. 요청에 없는 expectedVersion 정책은 만들지 않았으므로 오래된 화면 변경 경고는 별도 계약 과제입니다.
- 이전·새 방에 READY/STARTING/RUNNING/STOPPING 세션 또는 교시, RUNNING 시험이 연결되어 있으면 409입니다. PREPARING 세션에서도 활성 snapshot/baseline이 존재하면 설치 위치 변경을 거절합니다. 만료된 READY는 [재준비 API](session-preparation-api.md#기준선-만료-후-재준비)에서 이력을 보존한 뒤 활성 준비 자료를 비울 수 있습니다. ENDED 이력은 수정하지 않고 현재 초안만 변경합니다.
- 고사실 배치 저장도 같은 방 행을 잠그며, 새 배치에 기존 설치 센서 위치가 들어가는지 검사합니다. 불가능한 축소·오목 경계·높이 변경은409 SENSOR_PLACEMENT_CONFLICT입니다. 켜진(`enabled: true`) 센서만 검사하며, 꺼진 센서(좌표 없는 예비 노드 포함)는 설치 위치로 쓰지 않으므로 배치 저장을 막지 않습니다(S15P31B104-193). 꺼진 센서를 다시 켤 때는 센서 저장 API가 그때의 배치로 검사합니다. 유효하지 않은 기존 설치 JSON은 자동 보정하지 않습니다.
- 앞으로 세션 생성·READY·시작 API는 동일한 방 잠금 계약을 따라야 합니다. 이번 변경은 외부 SQL 쓰기나 아직 구현하지 않은 세션 전이와의 원자성까지 보장하지 않습니다. 과거 snapshot을 현재 sensor_node로 재구성하면 안 됩니다.

| HTTP / code | 상황 |
|---|---|
| 400 INVALID_REQUEST | ID·label·필터·커서·필수값·타입 오류 |
| 400 INVALID_PLACEMENT | 배치/경계·높이·좌표·enabled·reason 오류 |
| 401 AUTH_REQUIRED | 인증 실패·미정 주체 접근 정책 |
| 403 ACCESS_DENIED | 역할·기관·담당 시험/고사실·재고 범위 밖, 없는 자원도 동일 |
| 409 SESSION_STATE_CONFLICT | 확정/진행 상태 또는 보존해야 할 준비 스냅샷·기준선 |
| 409 SENSOR_PLACEMENT_CONFLICT | 고사실 재편집이 현재 설치 위치와 충돌 |

## 교보재 근거와 연동 경계

2026-10-28 현재 [신청 시트](https://docs.google.com/spreadsheets/d/1Ath-Q1oLUrXVi1KoQZjc6-Y2p2lKVp5n/edit?gid=1216927836#gid=1216927836)를 읽기용으로 내보내 확인했습니다.

| 신청 모델 | 신청 수량 | 공식 자료로 확인한 하드웨어 | 이번 서버 처리 |
|---|---|---|---|
| Seeed Studio XIAO ESP32C3, SKU113991054 | 6 | 2.4GHz 802.11b/g/n, Bluetooth5 LE, 외장 안테나 | 기존 capabilities 저장값 반환. BLE 수집·동시 공존·수신 거리 검증을 새로 주장하지 않음 |
| Espressif ESP32-C5-DevKitC-1-N8R8 | 6 | 2.4/5GHz Wi-Fi6, Bluetooth LE, flash8MB/PSRAM8MB, PCB안테나 | 5GHz 하드웨어 지원과 promiscuous 실측 검증을 구분 |

근거: [Seeed 공식 시작 문서](https://wiki.seeedstudio.com/XIAO_ESP32C3_Getting_Started/), [Espressif 공식 DevKitC 문서](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c5/esp32-c5-devkitc-1/user_guide.html). 최신 공식 페이지는v1.2를 설명하지만 수령 보드 리비전은 아직 확인하지 않았습니다. 정확한 리비전·펌웨어 버전·빌드 ESP-IDF·안테나 장착·지원 채널·실측 결과가 정해지면 별도 등록/heartbeat 계약에서 보고해야 합니다. 스마트안경 모델·부정행위·정확한 좌석을 이번 DTO로 확정하지 않습니다. 실물 장비를 연결한 검증은 수행하지 않았습니다.

신청 시트의 USB 케이블 설명에는 여전히 C3 6+C5 2(8대)가 남아 있어 보드 총12대와 다릅니다. 이는 전체 동시 전원 운용 시 별도 확인할 교보재 수량 문제이며 서버의 최소 센서 정책으로 바꾸지 않았고 시트도 임의 수정하지 않았습니다.

## 검증과 인수

기준c4ff19d / feature/S15P31B104-24-sensor-placement-api. 선행 MR20이 미병합이므로 임시 target은 feature/S15P31B104-98-operator-assignment-api입니다. MR17→18→19→20 병합 후 최신 develop으로 커밋 정렬·target 변경·사람 리뷰·최종 CI를 진행합니다. 자동 병합·배포하지 않습니다.

현재 checkout의 기본 push 옵션은 MR target을 develop으로 지정합니다. **이 의존 브랜치의 후속 push에도 매번** `git push -o merge_request.target=feature/S15P31B104-98-operator-assignment-api`를 사용해야 합니다. 단순 `git push`는 이미 생성된 MR의 임시 target도 develop으로 되돌릴 수 있습니다. 마지막 문서 push에서 이 동작을 확인해 명시적 target으로 복원했습니다. 선행 병합 후 develop으로 전환할 때는 기본 규칙을 따릅니다.

[Jira24](https://ssafy.atlassian.net/browse/S15P31B104-24), [Draft MR21](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/21). 기능 커밋2db6e3a. Jira의 기존 담당·에픽·진행 중 상태·현재 스프린트와 저장된 기한10/30·초기 추정3SP·선행98 연결을 확인했습니다. 사람 리뷰는 남아 있습니다.

검증 명령: backend에서 `gradlew.bat integrationTest --tests '*SensorApiIntegrationTest'`, 전체 `gradlew.bat check bootJar javadoc`. 결과와 리뷰 보완은 아래에 기록합니다.

2026-10-28 최종 검증: 단위24 + 실제 PostgreSQL 통합100 = **124개**, 실패·오류·건너뜀0. 새 센서 통합 테스트21개가 포함됩니다. Javadoc은 backend/build/docs/javadoc/index.html에 생성되며 기존 기본 생성자 설명 경고6개가 유지됩니다. UTF-8/DocLint를 낮추지 않았습니다.

별도 일회용 PostgreSQL에서 dev JAR로 기관 로그인 → 미설치4개 조회 → 새 방 생성 → 미설치 node5 설치 → 해당 방 센서1개 조회를 확인했습니다. 설치 후 UNKNOWN 상태를 유지하고 범위 밖 좌표400/INVALID_PLACEMENT, 무인증401을 확인했습니다. 앱·검증 DB를 종료했고 기존 개발 DB는 변경하지 않았습니다. 첫 실행의 JAR 파일명 오기를 바로잡은 후 검증했으며 제품 결함은 아니었습니다.

독립 Astra 코드 리뷰 결과 Critical/Important0, Minor1입니다. **후속 Minor:** Jackson이 숫자·boolean label을 문자열로 변환하는 점이 남아 있습니다. 실제 문자열 입력을 강제하는 별도 검증은 아직 없으므로 FE는 label을 문자열로 보내야 합니다. roomId·좌표·enabled는 명시적 타입 검증을 수행합니다. 이 알려진 입력 허용 범위는 권한·소유권이나 다른 센서 속성을 변경하지 않습니다.

## 연결 상태 보고

현장 수집기가 올리는 `status`·`observedAt`·`lastSeenAt` 갱신은 [센서 상태 보고 API](sensor-heartbeat-api.md)(S15P31B104-197)를 따른다. `heartbeatAt`은 분석 서버가 넘긴 실장비 센서 `hb` 줄의 게이트웨이 수신 시각이다([센서 메시지 수신 API](sensor-ingest-api.md), S15P31B104-23). 이 목록 API는 시각은 저장값을 그대로, `status`는 위 만료 규칙(`heartbeat-stale`)을 적용해 반환한다.
