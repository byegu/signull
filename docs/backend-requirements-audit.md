# develop 기반 백엔드 후속 요구사항 점검

> 2026-11-17 갱신: 기준선 기능은 삭제했습니다(S15P31B104-223). 아래 기준선 항목은 당시 점검 기록이며 현재 계약이 아닙니다.

2026-10-29 · 사용자 지시: 이미 develop에 병합된 팀원 구현을 확인하되 **연동은 진행하지 않고 필요한 요구사항을 구현**합니다.

점검 기준: origin/develop287298c의 FE·infra와 서버3284be3. 다른 개발자의 작업을 읽기 전용으로 점검했으며 프론트·Python·펌웨어 연동 코드는 변경하지 않았습니다. tracked checkout에 Python/FW 수집 코드가 없는 점은 다른 저장소나 개인 브랜치에도 구현이 없다는 뜻이 아닙니다.

## 현재 제공하는 서버 요구사항

기관 로그인·현재 DB 권한, 시험/교시 생성·조회, 방/배치 관리, 담당자 등록/배정, 등록 센서 조회/설치 초안, 교시별 세션 생성/조회가 구현되어 있습니다. SESSION-02는 준비 요청의 권한·버전·상태·저장 사실과 미정 기준 blocker를 검증하며, 아직200 READY를 허용하지 않습니다. 각 계약은 README의 기능별 인수 문서가 기준입니다.

## 필요한 후속 백엔드 작업

| 순서 | 요구사항 | 현재 증거와 필요한 결정 | 이번 처리 |
|---|---|---|---|
| 1 | 준비 완료 요청의 권한·버전·상태·미정 기준 차단 | SESSION-02, 기존 스냅샷/현재 배치 분리 필요 | Jira101에서 구현. 임의 통과·snapshot 생성 없음 |
| 2 | 기준선 측정/조회/검토 및 신뢰할 수 있는 결과 저장 | 세션별 EMPTY_ROOM/AFTER_COLLECTION, measurementId/configVersion/revision/검토 결과 구조·통과 조건이 필요 | Jira103에서 영속 요청 접수·조회 구현. 후속 Jira104 [baseline-signal-api.md](baseline-signal-api.md)에서 허용 등록·해제·조회와 검토 권한/상태/버전 경계를 구현. decision enum·결과 스키마 미정으로 검토 성공은409 차단하며 결과/통과를 만들지 않음. FE mock의12초·새 신호0 기준은 가져오지 않음 |
| 3 | 내부 context·명령·결과/ACK API | 명령 ID·인증·payloadHash·중복/재시도·부분 실패·역순 응답·복구 계약이 필요 | 실연동 범위이므로 이번에 구현하지 않음 |
| 4 | 실제 센서 heartbeat/관측 수신 상태 갱신 | 등록 UID/boot/sequence/서버 수신 시각·인증, ONLINE/DELAYED/OFFLINE 임계값 합의 필요 | 저장된 UNKNOWN을 가짜 ONLINE으로 바꾸지 않음 |
| 5 | READY 성공·불변 snapshot·version 증가 | 최소 센서 수/품질, 기준선 통과/검토, 분석 준비 계약이 확정되어야 함 | 미정 blocker로 차단. 확정 후 snapshot을 현재 방+사용 노드+교정/정책 버전으로 고정하는 트랜잭션 필요 |
| 6 | 사건 수신/조회·현장 조치 이력 | 내부 callback 멱등성/revision, requestId/version, 기록자/수행자·정정·권한 범위 필요 | Jira28에서 [본부/복도 확인·메모 이력과 재조회](event-action-api.md)를 구현. 사건 기본 저장/조회 Jira26·실시간 전달 Jira27은 김민석 담당 범위 유지. 전송·현장 결과·종결 규칙과 실제 연동은 후속 작업 |
| 7 | 실시간 구독·재연결 복구 | 범위 변경·토큰 만료·구독 권한·REST 복구와 이벤트 순서 계약 필요 | 실연동은 진행하지 않음 |
| 8 | 종료 요약·보고서 | 종료 snapshot·revision·PDF 생성 상태와 내용 분리, 교시/방 권한 필요 | 후속 명세 구현. mock/localStorage를 운영 보고서로 저장하지 않음 |
| 9 | BE CI 검증 | 현재 .gitlab-ci.yml의 test는 relay Node 테스트이며 Java/Docker 실행 환경은 미확인 | 로컬 실제 DB 검증을 별도로 실행. 담당 인프라와 runner Java21/Docker 권한 확인 후 CI job 추가 필요 |

Jira105에서 [교시 시작·종료 요청 검증](period-control-api.md)을 추가했습니다. 본부 권한·교시/세션 일관성·잠금 후 재검사·준비 자료 부족 및 미정409 차단을 제공합니다. READY 성공·명령 저장/ACK 계약 미정으로 202 접수·명령 영수증·진행/종료 상태·기준 시각은 만들지 않습니다. 실제 제어 성공과 실연동은 후속입니다.

## 팀원 코드와 현재 계약 차이

| 파일 | 현재 구현 | 백엔드 요구사항과의 관계 |
|---|---|---|
| frontend/src/api/index.ts, api/http.ts, vite.config.ts | 기본 mock, /api 경로·raw JSON·서버8000 가정 | 서버는 /api/v1과 data/meta·error/meta·8080. 새 /api/proctor 서버를 임의로 복제하지 않고 향후 adapter 계약 필요 |
| frontend/src/api/client.ts, api/types.ts, api/mock/db.ts | sessionId/version 생성·조회·READY API가 없고 방·baseline이 전역 | 서버의 교시×방 세션과 scope/version을 추후 연결해야 함. 이번에 FE를 수정하지 않음 |
| frontend/src/pages/setup/SensorConnectPage.tsx:38 | 최대1개 센서 제외 후 진행, mock 재연결 성공 | 현재 확정 서버 정책 아님. 최소 센서·제외/복구·품질 기준 별도 결정 |
| frontend/src/pages/setup/BaselinePage.tsx:113, api/mock/index.ts | periodNo0/12초/새 신호0으로 완료 | 서버 기준선 통과 조건으로 이식하지 않음. 측정 완료/성공/검토 완료를 구분해야 함 |
| frontend/src/pages/setup/PlacementPage.tsx, ScanImportPage.tsx | FE RoomLayout에 센서 포함, 회전/선분/사각 zone, 로컬 ZIP 파싱 | 서버는 schemaVersion1 polygon 배치와 센서 설치를 분리. 신규 서버 스캔 파이프라인만이 유일한 해법은 아님 |
| frontend/src/pages/hq/HqState.tsx, HqLivePage.tsx | hqMock/localStorage, 실제 서버 모드 일부 placeholder | 사건·조치·보고서 요구사항 구현 후 연결할 대상이며 현재 서버 실연동 성공 근거가 아님 |
| infra/compose.local.yml, infra/mosquitto/mosquitto.local.conf | 로컬 익명 broker/loopback 포트만 제공 | 실물 브로커 TLS·자격·ACL과 장비 payload는 담당자와 계약 확인 필요. 이번에 공개 범위·인증을 바꾸지 않음 |

담당자 인증, 데이터 구분 운영 선택, 최소 센서 수/품질, 기준선 통과·검토, 분석 ACK의 준비 필수 여부, 재준비·복구 정책은 계속 미정입니다. 이를 임의로 정하면 서버·FE·분석 간 모순이 생기므로 backend API 구현과 정책·연동 작업을 구분해 추적합니다.

## FE 전달 사항 재확인 (2026-10-29)

점검한 FE는 당시 develop287298c와 동일하며 변경하지 않았습니다. 아래 표는 MR17~23 병합 전 검토 기록입니다. 이후 사용자가 회전 지원을 승인하여 Jira102에서 [회전 계약과 검증](exam-room-api.md#객체-회전-계약-s15p31b104-102)을 구현했습니다. 다른 미정 정책·FE 변환·실연동은 이 승인에 포함하지 않습니다.

| 전달 사항 | 현재 코드로 확인한 사실 | 필요한 결정·주의점 |
|---|---|---|
| 회전 저장 거부 | LayoutValidator는 objects.rotation이 0이 아니면 거부합니다. FE Seat.rotDeg와 toTwin의 실측 회전이 있습니다 | 가장 직접적인 저장 충돌입니다. rotDeg를 rotation으로 이름만 바꿔도 저장되지 않습니다. 회전축·각도 방향·객체 경계 검증을 포함한 서버 계약 확장이 필요하며, 0으로 지우거나 외접 사각형으로 근사하는 것은 동일 정보 보존이 아닙니다 |
| 중심/좌상단 좌표 차이 | BE objects는 x/y를 좌상단으로 사용합니다. FE toTwin.ts는 좌석을 책상+의자 세트 중심으로 만들고 책상 중심에서 DESK_FORWARD만큼 이동합니다. FloorPlan.tsx도 그 오프셋을 적용합니다 | 좌석점과 책상 객체를 구분하고 단위·원점·회전축·오프셋을 계약해야 합니다. 단순 너비/깊이 절반 빼기만으로 스캔 전체를 변환할 수 있다고 보지 않습니다 |
| 사각 zone/높이 | FE Zone은 사각형과 선택 zM/heightM입니다. door/window는 폭 또는 깊이가 거의 0인 선분일 수도 있습니다. BE zones는 면적이 있는 polygon과 비어 있지 않은 type/label을 요구합니다 | 일반 사각형은 꼭짓점으로 변환할 수 있지만 선분은 그대로 polygon 검증을 통과하지 않습니다. 문/창문 표현, null label, 높이·3D 의미 보존을 별도로 정해야 합니다. 확장 JSON 저장 가능과 의미 지원을 구분합니다 |
| 벽 선분/방 경계 | FE walls는 선분 목록, BE boundary는 폐합된 단일 다각형입니다 | 외곽/내벽 구분, 선분 연결·틈·중복·자기 교차를 확인해야 합니다. 순서 없는 벽 목록을 그대로 꼭짓점 배열로 바꾸면 안 됩니다 |
| 별도 DESK 필수 여부 | BE seat.deskId는 선택입니다. 값이 있으면 실제 DESK를 참조해야 합니다 | 모든 좌석에 별도 DESK가 강제되는 것은 아닙니다. 다만 책상 크기·방향까지 보존하려면 객체 분리·참조 또는 배치 계약 확장 중 방식을 합의해야 합니다 |
| 감독관 로그인 없음 | AuthController는 기관 로그인과 현재 사용자 조회만 제공합니다. 담당자 등록은 인증 수단 발급이 아닙니다 | 실제 감독관 화면 인증의 차단 요인이 맞습니다. 이름/코드 로그인·초대 토큰·공용 기관 토큰 등으로 임의 우회하지 않고 인증 방식 결정 후 구현합니다 |
| 기준선 0교시 | FE types와 mock/db.ts에 periodNo0이 있습니다. BE는 기준선을 시험 교시로 생성하지 않습니다 | 기준선 단계와 시험 교시를 분리해서 표시할 계약이 필요합니다. FE mock의 0을 서버 교시 ID/번호로 전송하지 않습니다 |
| C3 6대+C5 6대 | 개발 seed에는 DEV-C3/DEV-C5가 각각6개이고 fixtureOnly=true, 상태 UNKNOWN, 실측 검증 false입니다 | 실제 교보재 수령·UID 등록·무선 수신 성공을 증명하지 않습니다. 탐지팀과 실제 모델·대수·기능·UID 매핑을 확인해야 합니다 |
| push 시 MR target | 현재 local push.pushOption에는 merge_request.target=develop이 있습니다 | 의존 브랜치가 target인 임시 MR은 push마다 명시해야 합니다. 이번 MR17~23은 선행 squash 이후 develop 기준으로 재정렬하며 최종 target은 develop입니다 |
| AGENTS/계획 문서 | 저장소에 추적 중입니다. 사용자가 과거 프로젝트 규칙을 정리·저장하고 매 작업 참고하도록 요청한 근거가 있습니다 | 팀이 보관 위치·공개 범위를 논의할 수 있지만 전달된 검토 의견만으로 삭제하지 않습니다. 생성물·비밀값을 추적하는 것과도 구분합니다 |

후속 순서는 **회전·배치 정보 보존 계약 → 담당자 인증 방식 → 기준선/교시 구분과 실물 노드 계약**입니다. Jira102의 BE 회전 변경은 중심/방향·전체 다각형 경계·저장/재조회·공통 센서/준비 검증을 다룹니다. FE의 문/창문·벽 변환과 높이 보존은 별도 계약/연동 항목이며, 실제 LiDAR 원본을 FE adapter로 변환해 연동한 검증은 수행하지 않았습니다. Jira101은 준비 검증 범위이고 실제 READY 성공 조건과 담당자 인증은 계속 미정입니다.
