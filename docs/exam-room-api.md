# 시험·고사실 API 구현과 인수

작업 S15P31B104-97 · 담당 강병구 · 에픽44 · High · 4주차 · 검토 목표10/30 · 초기 추정5SP.
기준은 현재 Notion API 목록과 EXAM/ROOM 상세 예시, 2026-10-28 API MVP 문서, 실제 Flyway V1/ERD v0.2입니다. Notion 커넥터는404였으나 로그인된 브라우저에서 현재 API 목록을 대조했습니다. 참고 파일의 API 본문 버전은0.1이며 ERD 검토 보완은0.2입니다.

## 연결한 API

| ID | Method / URL | 접근 | 결과 |
|---|---|---|---|
| EXAM-01 | GET /api/v1/exams | ORG/HQ/HALLWAY/PROCTOR | 기관 소유 또는 담당 시험 목록 |
| EXAM-02 | POST /api/v1/exams | ORG | 시험과 교시를 한 트랜잭션으로 생성,201 |
| EXAM-03 | GET /api/v1/exams/{examId} | ORG/HQ/HALLWAY/PROCTOR | 시험·교시와 본인 범위 세션 |
| ROOM-01 | GET /api/v1/rooms | ORG/HQ/PROCTOR | 현재 범위의 고사실 목록 |
| ROOM-02 | POST /api/v1/rooms | ORG | 수동 배치 등록, layoutVersion1/confirmed=false,201 |
| ROOM-03 | GET /api/v1/rooms/{roomId} | ORG/HQ/HALLWAY/PROCTOR | 현재 편집 배치·최신 스캔 상태·소유 센서 메타데이터 |
| ROOM-04 | PUT /api/v1/rooms/{roomId}/layout | ORG/HQ/PROCTOR·준비 범위 | 버전 검사 후 배치·확정 여부 저장,200 |

모두 Bearer 인증이 필요합니다. 응답은 기존 data/meta·error/meta이며 BIGINT는 문자열, 시각은 UTC입니다. 생성 응답에는 Location 헤더를 보냅니다. 요청의 organizationId나 role로 소유권을 정하지 않습니다. 임의 키에 넣어도 기관 소유권은 인증 주체로 고정됩니다. 삭제·시험 수정·자동 교시 시작·담당자 자동 생성 API는 없습니다.

## 시험 생성·조회

```json
{
  "name":"시연 시험",
  "examDate":"2026-10-28",
  "periods":[
    {"periodNo":1,"name":"1교시","scheduledStart":"2026-10-28T01:00:00Z","scheduledEnd":"2026-10-28T02:00:00Z"}
  ]
}
```

name과 examDate, 한 개 이상의 periods가 필요합니다. 교시 번호는 양의 정수이며 같은 시험에서 유일해야 합니다. scheduledEnd는 scheduledStart보다 뒤여야 합니다. 시험과 교시는 PREPARING으로만 생성합니다. 한 교시라도 잘못되면 시험·교시 전체를 저장하지 않습니다. 교시 간 중복 시간·시험일과 지역 날짜의 추가 관계는 확정 규칙이 없어 임의 제한하지 않습니다. 같은 이름 시험을 금지하거나 생성 요청을 임의 멱등 처리하지 않습니다.

생성 결과는 examId와 periods이며 교시에 periodId/periodNo/name/scheduledStart/scheduledEnd/status/inProgress/sessions를 반환합니다. `inProgress`는 교시 상태나 그 교시의 어느 고사실 세션이라도 `STARTING`·`RUNNING`·`STOPPING`이면 `true`입니다. 교시 상태는 세션을 모아 정하므로 일부 고사실만 시작되면 `PREPARING`으로 남을 수 있어 이 값으로 진행 여부를 봅니다. 감독관에게는 진행 중인 세션이 sessions에 보이지 않아도 이 값은 보입니다. 하나라도 `true`이면 같은 시험의 감독관 준비 쓰기(`PREPARATION_WRITE`)가 막힙니다 (S15P31B104-218). 상세 결과는 examId/name/examDate/status/periods입니다. 세션이 없으면 sessions는 빈 배열입니다. 기존 세션은 sessionId/periodId/roomId/state/version/configSnapshot/baseline과 함께 반환합니다. **readiness와 analysisState는 계산·연동 전이므로 null**이며 성공 또는 IDLE을 만들어 넣지 않습니다. snapshot과 baseline도 DB에 없으면 null입니다.

ORG는 자신의 기관, HQ/HALLWAY/PROCTOR는 한 담당 시험만 조회합니다. 상세 세션 SQL도 기관·실제 배정 방으로 제한합니다. PROCTOR는 준비 단계에서 볼 수 있는 세션만 받으며 진행 중에는 세션 상세를 노출하지 않습니다. 해석할 수 없는 담당자 access_policy_json은 인증 단계401, 배정 validity_json은 범위 검사403으로 차단합니다. 다른 기관의 고사실을 잘못 FK로 연결해도 해당 세션은 반환하지 않습니다.

시험 목록 필터는 status(PREPARING/READY/RUNNING/ENDED), date(YYYY-MM-DD)입니다. 모든 목록은 cursor/limit, 기본20·최대100, 실제 ID 오름차순 keyset을 사용합니다. 이 값은 기존 제안에서 택한 현재 구현 설정이며 운영 성능 정책의 최종 확정은 아닙니다. 결과는 items/nextCursor이며 마지막 페이지는 null입니다. 커서는 v1/자원/ID를 URL-safe Base64로 인코딩합니다. 커서는 접근 자격이 아니며 다른 사용자가 보낸 커서도 SQL 권한 범위를 넓히지 못합니다.

## 수동 배치

ROOM-02의 body는 name과 layout입니다. ROOM-04는 expectedVersion(정수), layout, confirmed(boolean)를 모두 받습니다. 부동소수 버전을 정수로 자르거나 문자열 "true"를 boolean으로 추정하지 않습니다. JSON 숫자/boolean은 실제 해당 타입으로 보내야 합니다.

```json
{
  "expectedVersion":1,
  "confirmed":true,
  "layout":{
    "schemaVersion":1,"unit":"m","origin":"FRONT_LEFT",
    "width":8,"depth":10,"height":3,
    "boundary":[[0,0],[8,0],[8,10],[0,10]],
    "objects":[{"id":"desk-1","type":"DESK","x":1,"y":2,"width":1,"depth":0.6}],
    "seats":[{"id":"aaf4dfd9-0028-4e6c-a751-40531e05ad03","label":"1","x":1,"y":2.4,"deskId":"desk-1"}],
    "zones":[]
  }
}
```

검증은 schemaVersion1/m/FRONT_LEFT, 양의 방 크기, 유한 숫자, 경계 다각형의 퇴화·자기 교차, 방/경계 밖 좌표, 객체 크기·중심 기준 회전, 좌석 번호·좌표·객체 ID 중복, DESK 참조, 구역 다각형을 포함합니다. objects/seats/zones는 생략 대신 빈 배열로 보낼 수 있습니다. deskId는 선택값이며 실제 DESK를 참조해야 합니다. 선택 필드 objects[].rotation은 아래 계약으로 지원합니다. 확장 필드를 저장하더라도 모든 스캔/3D 의미를 해석하거나 정확도를 보증하지 않습니다. 학생 이름·수험번호는 요청하지 않습니다.

### 객체 회전 계약 (S15P31B104-102)

| 필드/기준 | 계약 |
|---|---|
| rotation | 선택 JSON 숫자, 도(degree), -180 초과~180 이하. 생략/0은 기존 축 정렬 동작 |
| 방향 | 칠판이 위, x오른쪽/y뒤쪽인 평면도를 위에서 볼 때 양수가 시계 방향 |
| 기준점 | 회전 전 사각형의 중심 (x+width/2, y+depth/2) |
| x/y/width/depth | 회전 전 좌상단+크기. width/depth는 양의 유한 수, x/y는 유한 수. 회전 전 좌상단은 음수여도 최종 형상이 내부면 허용 |
| 포함 검사 | 회전된 네 꼭짓점으로 만든 다각형 전체가 boundary 내부/경계에 포함되어야 함. 오목한 방의 외부를 가로지르는 변도 거부 |
| 수치 오차 | 0이 아닌 회전 객체에만 double 회전의 벽 접촉 오차를 위한 1e-9m 경계 띠를 적용. 좌표·각도를 보정해 저장하지 않음. 생략/0 및 구역은 기존 검사 유지 |
| 잘못된 값 | rotation:null, 문자열 숫자, boolean, 비유한 수, -180 이하 또는180 초과, 비유한 계산 결과, 빈 회전 형상은400 INVALID_LAYOUT |
| 저장/조회 | JSONB에 원형 값 보존. 각도를0으로 바꾸거나 FE 범위로 재정규화하지 않음 |

예: `{"id":"desk-1","type":"DESK","x":1,"y":2,"width":1,"depth":0.6,"rotation":30}`. 범위와 경계 포함은 모든 객체 type에 같은 방식으로 적용합니다. 물체끼리의 겹침 금지나 센서-책상 충돌 정책을 추가한 것은 아닙니다. 좌석은 점이고 구역은 기존 polygon이므로 이번 변경으로 회전 필드를 요구하지 않습니다.

FE의 책상+의자 세트 중심을 (sx,sy), 앞쪽 오프셋을 f, 각도를 θ라 하면 책상 중심은 (sx+f·sinθ, sy-f·cosθ)입니다. 이 중심에서 width/2, depth/2를 빼서 회전 전 x/y를 만들고 rotation에 각도를 넣습니다. 현재 FE의 seatParts()가 회전된 책상 중심을 제공합니다. 좌석점은 세트 중심을 유지합니다. 이 설명은 향후 변환 계약이며 이번 BE 변경에 FE adapter/실연동을 포함하지 않습니다.

공통 검증기를 사용하는 센서 설치·배치 재저장·세션 준비 요청에도 같은 회전 포함 기준이 적용됩니다. 센서 설치는 여전히 방 경계/높이 검사이며 물체 충돌 검사가 아닙니다. 기존 권한·expectedVersion·진행/확정 세션 보존·담당자 인증 미정은 유지합니다. DB V1/seed와 좌석·구역 구조는 변경하지 않았습니다.

좌석 ID의 본문 설명은 UUID지만 상세 예시와 기존 개발 fixture는 비UUID 문자열이어서 형식 계약이 충돌합니다. 이번에는 비어 있지 않은 고유 문자열을 검증하고 번호와 ID를 분리하며, UUID 파싱을 요구하는 형식 변경은 미정으로 남겼습니다. 신규 FE ID는 위 예시처럼 UUID를 쓰는 것을 권장하지만 저장된 기존 ID를 임의 재발급하지 않습니다. 오목한 경계에 접촉하는 객체·구역도 JDK Area의 면적 차집합으로 방 밖 영역이 없음을 확인합니다. 이는 기하 검증이며 센서 실측 정확도 판정이 아닙니다.

고사실 검색 query의 %, _, !는 패턴 명령이 아닌 문자로 취급합니다. 상세 scanStatus는 가장 최근 생성 시각/ID 작업의 상태이며 작업이 없으면 null입니다. 센서는 같은 기관 소유이면서 해당 방에 설치된 항목만 반환하며 관측/heartbeat 시각이 없으면 null입니다. 센서 `status`는 [센서 목록](sensor-api.md)과 같은 만료 규칙(`signull.sensor.heartbeat-stale`, LR-11)을 적용합니다. 파일 경로나 미소유 센서는 반환하지 않습니다. 스캔·센서 제어 API를 구현한 것은 아닙니다.

배치 저장은 권한 확인→고사실 행 FOR UPDATE→권한 재검사→세션 상태 확인→버전 비교→배치 검증→증가 순서입니다. 동시 저장은 하나만 성공하고 기다린 요청은409/currentVersion을 받습니다. 단순 재시도라도 같은 expectedVersion으로 덮어쓰지 않습니다.

READY/STARTING/RUNNING/STOPPING 세션 또는 확정/진행 교시, RUNNING 시험이 연결되어 있으면 SESSION_STATE_CONFLICT로 거부합니다. READY 이후 재편집·기준선 무효화 정책을 확정하지 않았기 때문에 자동으로 준비 상태를 되돌리지 않습니다. ENDED 세션의 snapshot은 현재 배치를 편집해도 그대로 유지합니다. 앞으로 준비/시작/배정 변경 API는 같은 고사실 잠금 순서와 트랜잭션 계약을 따라야 하며, 이번 작업이 외부 SQL 쓰기·미구현 제어 API와의 원자성까지 보장하지는 않습니다.

## 영상 등록 점군 (S15P31B104-157)

| Method / URL | 접근 | 결과 |
|---|---|---|
| GET /api/v1/rooms/{roomId}/cloud | ROOM_READ (ORG/HQ/HALLWAY/PROCTOR·배정 범위) | 점군 또는 `data: null`, 200 |
| PUT /api/v1/rooms/{roomId}/cloud | PREPARATION_WRITE (ORG/HQ/PROCTOR) | 고사실당 1개를 덮어씀, 204 |
| DELETE /api/v1/rooms/{roomId}/cloud | PREPARATION_WRITE | 없어도 성공, 204 |

```json
{"count":2,"positions":"AQACAAMA6AMAAAAA","colors":"/wAAAP8A","board":[3.5,0.0]}
```

본문은 분석 서버(`ai/layout-api` `video.room_cloud`) 출력과 같습니다. positions는 점마다 int16 little-endian mm (x 오른쪽, y 뒤쪽, z 위) 6바이트, colors는 uint8 RGB 3바이트이며 JSON에서는 base64입니다. count는 1~500,000 정수이고 디코드한 길이가 count×6·count×3과 다르면 400 INVALID_REQUEST입니다. board는 생략/null 또는 유한한 숫자 2개입니다. 문자열 숫자·잘못된 base64도 400입니다. DB는 `exam_room_cloud`의 CHECK로 같은 길이 조건을 한 번 더 강제합니다.

조회 범위는 고사실 상세와 같습니다. 고사실의 기관과 인증 주체의 기관이 다르면 403이며, 같은 기관에서도 담당자는 배정·담당 시험 범위만 봅니다. 점군은 화면 배경이라 세션 상태와 무관하게 저장할 수 있고 세션 snapshot에 넣지 않습니다. 배치와 점군을 한 트랜잭션으로 묶지 않으므로 FE는 등록할 때 DELETE로 이전 점군을 먼저 지우고 배치, 점군 순으로 저장합니다. 중간에 실패해도 새 배치에 이전 점군이 겹치지 않고 최악은 점군 없는 배치입니다. 배포 nginx는 `/api/` 기본 본문 한도가 1 MB라 이 경로만 8 MB로 엽니다(`infra/nginx/signull.conf`, 서버에 수동 반영).

개발 seed의 제1·제2고사실은 실제 103호 영상(103_test_4.MOV, 2026-11-06, GPU 222초) 분석 결과입니다. 교실 7.41×9.04 m(실측 없이 추정), 좌석 16개(전부 검출), 점군 8만 점입니다. 기존 합성 격자(`origin: TOP_LEFT`, `fixtureOnly`)가 남은 개발 DB만 seed 재실행 때 옮기고 사용자가 저장한 배치는 덮지 않습니다. 교실 밖으로 나가는 개발용 센서 위치(x 7.5·y 9.5)도 새 교실 안쪽 0.5 m로 옮깁니다. FE mock의 본부·리포트 예시 고사실도 같은 결과(`frontend/src/api/mock/fixtures/room103*.json`)를 영상 등록과 같은 변환으로 씁니다.

FE 연결(`frontend/src/api/service.ts`, 공통 adapter S15P31B104-109 전 임시): `frontend/.env.local`에 `VITE_SERVICE_API=true`를 넣으면 로그인 화면에 "기관 계정으로 접속"이 생깁니다. BE 로그인은 기관 계정뿐이라 이 계정은 본부 화면을 쓰며, 토큰은 `signull.serviceToken`에 두고 새로고침 시 `GET /me`로 복원합니다. 요청이 401이면 FE가 토큰을 지우고 페이지를 다시 불러 로그인 화면으로 보냅니다(목업 고사실로 넘어가지 않게). 본부 평면도·3D는 목업 고사실 목록 순서(A→첫 고사실, B→둘째)로 BE 고사실 상세·센서 설치 위치·점군을 읽습니다. 사건·고사실 목록은 아직 목업입니다.

배치 변환(S15P31B104-113 범위와 겹침): 좌석은 위 책상 중심 역변환에 책상이 벽을 넘지 않게 안쪽으로 붙입니다. 구역은 화면 사각형을 네 꼭짓점 polygon으로 보내고 type은 `DOOR`·`WINDOW`·`LECTERN` 등 대문자, label이 없으면 한글 기본 이름, 원래 zoneType·zM·heightM은 확장 필드로 둡니다. 두께 0인 문·창문은 방 안쪽으로 0.05 m 두께를 줍니다. 경계는 교실 사각형이며 벽 선분→다각형 변환은 하지 않았습니다. 영상 등록 확정은 서버로 로그인한 감독관이면 배정 고사실(`/me`의 `roomIds` 첫 번째)에 `PUT /layout`(`confirmed:false`)·`/cloud`를 보냅니다.

감독관 로그인(S15P31B104-145 개발 서버 감독관 로그인 연결): `VITE_SERVICE_API=true`에서 메인 접속 폼에 16진 8자리 코드를 넣으면 FE가 `POST /api/v1/auth/dev/proctor/login`으로 로그인하고, `/me`의 `role: PROCTOR`면 감독관 화면으로 보냅니다. 그 밖의 코드(목업 데모 계정)는 그대로 목업 로그인입니다. 감독관의 나머지 화면(홈·센서·기준선)은 아직 목업이라 서버 로그인 때 목업 감독관 세션도 같이 열고, 로그아웃·401 때 둘 다 닫습니다. 로컬에서 확인하려면 BE를 `--signull.dev-proctor.enabled=true`로 실행하고 로컬 Postgres에 `infra/provision-dev-proctors.sql`을 실행합니다(`docker exec -i signull-local-postgres-1 psql -Xq --csv -U signull_dev -d signull < infra/provision-dev-proctors.sql > <권한 제한 파일>`). 출력된 코드는 커밋·공유하지 않습니다.

Windows에서 `Bad address: listen`이 나면 `DB_URL=jdbc:postgresql://127.0.0.1:5433/signull`·`--server.address=::1`로 띄우고 `.env.local`에 `SERVICE_API_PROXY=http://[::1]:8080`을 넣습니다.

## 오류와 미정 경계

| HTTP / code | 상황 |
|---|---|
| 400 INVALID_REQUEST | 잘못된 교시·시간·식별자·커서·필터·요청 타입·필수값 |
| 400 INVALID_LAYOUT | 지원하지 않는 배치 구조·좌표·중복·참조 |
| 401 AUTH_REQUIRED | 인증 없음·잘못된 JWT |
| 403 ACCESS_DENIED | 역할·기관·시험·배정·감독관 준비 범위 밖. 자원 없음도 동일하게 처리 |
| 409 LAYOUT_VERSION_CONFLICT | expectedVersion 불일치, details.currentVersion |
| 409 SESSION_STATE_CONFLICT | 확정/진행 세션과 충돌. 정책 없는 자동 초기화 없음 |

담당자 인증·발급은 이전 문서의 미정 상태를 유지합니다. 이 작업 당시 EXAM-04의 roomIds만으로 필수 data_kind를 정할 수 없어 세션 생성 API를 열지 않았습니다. 이후 S15P31B104-100에서 [세션 생성·조회](session-api.md)를 추가했습니다. V1이 허용한 LIVE/REPLAY/SYNTHETIC를 요청이 명시해야 하며 생략/null은409 POLICY_UNRESOLVED입니다. TEST는 실제 data_kind CHECK에 없는 값이므로 허용하지 않습니다. 데이터 종류의 운영 선택 기준을 임의 확정한 것은 아닙니다. 시험 상세 세션은 단독 조회와 공통 DTO를 사용하고 저장된 dataKind를 추가로 반환합니다. 교시 제한 JSON, 준비 판정/센서 최소 수, READY 재설정, 스캔 입력/분석, 내부 인증, 제어·실시간 구독은 별도 계약이 필요합니다.

현재 FE mock의 경로·타입·배치 구조는 서버 계약과 다를 수 있습니다. 이번 변경은 FE를 수정하지 않습니다. 프론트에서는 data envelope와 문자열 ID, null 미산출 값, 커서,400/403/409를 처리하고 평면도를 위 구조로 변환해야 합니다.

## 실행·검증·병합

Docker가 켜진 상태에서 backend의 `gradlew.bat check bootJar javadoc`를 실행합니다. dev 프로필은 기존 Compose와 개발 seed를 사용합니다. V1/개발 seed는 이번 작업에서 변경하지 않았습니다. 프로덕션 키·토큰을 문서나 Jira에 붙이지 않습니다.

기준 커밋 f42f562, 브랜치 feature/S15P31B104-97-exam-room-api. 선행 MR17/18이 미병합이므로 임시 target은 feature/S15P31B104-95-organization-auth입니다. 17→18 병합 후 새 develop 기준으로 이번 커밋만 정렬·target 변경하고 사람 리뷰·최종 검증을 거쳐야 합니다. CI의 relay/review 통과는 Gradle 통합 검증과 구분합니다. 자동 병합·배포는 하지 않습니다.

2026-10-28 최종 검증: `check bootJar javadoc` 성공. **단위24 + 실제 PostgreSQL 통합55 = 79개**, 실패·오류·건너뜀0. 리뷰의 오목 경계 외부 DESK/zone 두 사례를 각각 실패시킨 뒤 면적 차집합 검증으로 보완했습니다. 경계 접촉이 있는 정상 오목 방도 허용하는 회귀를 확인했습니다. Javadoc은 build/docs/javadoc/index.html에 생성되며 기본 생성자 설명 경고6개(기존5, LayoutValidator1)가 남아 있습니다. UTF-8/DocLint는 유지했습니다.

별도 일회용 PostgreSQL과 dev JAR에서 기관 로그인 → 시험 생성201·목록/상세200 → 고사실 등록201·목록/상세200 → 배치 저장200/version2 → 이전 version 저장409/currentVersion2를 확인했습니다. 검증용 앱·DB 컨테이너를 종료했으며 기존 개발 DB는 변경하지 않았습니다.

중간 전체 검증 두 번은 기존 OrganizationAuthIntegrationTest의 Windows `Bad address: listen` 기동 오류로 실패했으나 같은 테스트 단독 실행은10개 모두 통과했습니다. 새 Management 테스트에 AFTER_CLASS 컨텍스트 종료를 적용하여 테스트 컨테이너·웹 서버 생명주기를 제한한 뒤 두 번의 전체 검증은 통과했습니다. 별도 Docker loopback 포트 게시에서도 유사 오류가 한 번 발생했고 동일 명령 재실행은 성공했습니다. 이는 환경 관측이며 원인 해결을 확정하지 않습니다. OS·방화벽·바인딩 보안 설정을 바꾸거나 실패 테스트를 제외하지 않았습니다.
