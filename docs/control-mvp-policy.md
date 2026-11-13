# 준비 완료·교시 제어 MVP 정책

기준: 2026-11-04 · S15P31B104-135 / 136 · `control-mvp-v1`.

사용자가 이번 구현에서 미정 정책의 기본값 선택을 위임했습니다. 아래는 개발 가능한 MVP 기본값이며 팀 최종 합의나 센서 실측 성능의 증명이 아닙니다. 환경변수로 바꾸고 실제 교실 실험 결과에 따라 재검토합니다. 담당자 로그인 자격 발급은 이번 범위에서 결정하지 않았습니다.

## 1. 서비스 경계

- 서비스 서버는 권한, 증거 접수·검사, READY 스냅샷, START/STOP 접수·영속 전송·적용 ACK를 구현합니다.
- 저장소의 `ai/layout-api`는 비전 서버입니다. **RF 측정·명령 수신·센서 제어를 수행하는 분석 서버는 별도 구현이 필요합니다.** 아래 계약의 실제 HTTP 상대 서버로 백엔드를 테스트했으며 실제 장비 탐지/종료까지 확인했다는 뜻이 아닙니다.
- 기존 기준선 POST는 측정 요청의 영수증만 저장합니다. 자동 측정 전송은 이번에도 추가하지 않습니다. 분석 서버는 인증된 preparation-context에서 최신 접수와 구성을 읽고 해당 measurementId로 실제 측정을 수행한 뒤 evidence를 제출해야 합니다. `NOT_DISPATCHED`를 측정 성공으로 해석하지 않습니다.
- 사건 자동 종결, 리포트 생성, 실시간 알림, RF 원시 관측의 cutoff 필터는 별도 작업입니다. 준비 증거의 heartbeat는 해당 보고의 검증 근거이며 sensor_node의 일반 상태/last_seen_at을 갱신하는 수집 API를 대신하지 않습니다. 센서 목록의 UNKNOWN을 자동 ONLINE으로 바꾸지 않습니다.

## 2. 준비 기본값과 변경 기준

| 항목 | 기본값 | 이유 | 재검토 시점 |
|---|---|---|---|
| 활성 센서 수 | 4개 이상 | 2D 후보 구역 비교에 여러 방향의 관측 필요. 정확한 좌석 보장 아님 | 노드 결손·교실 크기·실측 위치 오차를 측정한 뒤 |
| 배치 | 유효 좌표, 중복 없음, 3개 이상이면 일직선 배치 거부 | 관측 방향이 퇴화한 배치를 방지. 면적 판정 허용오차 1e-6 m² | 복도형 공간·배치 편집 정책 변경 시 |
| LIVE 능력 | fixtureOnly=false + validated BLE 광고 또는 2.4GHz promiscuous 하나 이상 | 칩 사양과 펌웨어 실측 기능을 구분 | 실제 C3/C5 펌웨어 결과 등록 시 |
| 노드 heartbeat | 모든 선택 노드 30초 이내 | 단절된 노드로 준비 완료되는 것을 차단 | 수집/무선 전송 주기를 확정한 뒤 |
| 분석 준비 상태 | analysisReady=true, checkedAt 30초 이내 | 백엔드 저장 상태만으로 분석 준비를 추정하지 않음 | 분석 서비스 헬스체크 계약 확정 시 |
| 기준선 단계 | EMPTY_ROOM → AFTER_COLLECTION | 빈 교실과 기기 회수 후를 별개로 비교 | 실제 시험 운영 절차 검토 시 |
| 단계별 측정 | 각 10초 이상, 앞 단계 완료 후 다음 단계 시작 | 순간 샘플을 기준선으로 채택하지 않음 | 패킷 관측률/분산 측정 후 |
| 기준선 유효기간 | 단계별 완료 시각 5분 이내 | 오래된 주변 전파 환경을 재사용하지 않음 | 실제 쉬는 시간과 RF 변동성 측정 후 |
| 기준선 통과 | 두 단계 valid=true, unresolvedCount=0 | 미검토 신호를 숨겨 준비 완료하지 않음 | 검토·허용 정책과 분석 기준 확정 후 |
| 시계 오차 | 미래 최대 5초, 요청 이전 측정도 최대 5초 오차 | 분산 서버 시계 오차만 좁게 허용 | NTP·장비 시간 실측 후 |

REPLAY/SYNTHETIC도 데이터 출처를 명시하며 증거와 신선도·배치를 검사합니다. LIVE의 fixture/실측 능력 제한만 적용하지 않습니다. 개발 seed의 12개 노드는 fixtureOnly이며 준비 완료를 자동 통과하지 않습니다.

## 3. 준비 완료와 불변성

1. ORG 또는 현재 권한이 있는 HQ/배정 PROCTOR가 `POST /api/v1/sessions/{id}/ready`에 `expectedVersion`을 보냅니다. HALLWAY는 불가합니다.
2. 시험→교시→고사실 ID→세션 ID 순서로 잠그고 현재 권한/소속을 다시 확인합니다. 기존 센서 설치 API와 교착하지 않도록 노드 행을 역순 잠금하지 않습니다.
3. 배치·버전·선택 센서 UID/좌표/능력·dataKind·활성 허용 신호 목록을 재귀 키 정렬 JSON의 SHA-256으로 묶습니다. 보고는 최신 단계별 measurementId 및 접수 이후의 측정 시간과 일치해야 합니다. session.version은 구성 해시에 포함하지 않습니다.
4. 인증된 증거가 통과하면 READY, config_snapshot(schemaVersion=2), 준비 상태와 version 증가를 한 트랜잭션으로 저장합니다. 마지막 방이 준비되면 교시 READY, 시험 상태도 집계합니다.
5. 같은 ready 재호출은 멱등 명령이 아닙니다. 최신 버전이어도 이미 READY이면409, 오래된 버전은409 VERSION_MISMATCH입니다.
6. reportId는 전역 UUID이며 같은 세션/같은 JSON이면 최초 acceptedVersion을 재사용합니다. 다른 내용이면409입니다. 증거는 불변 이력으로 추가하고 이전 baseline 원문도 보관합니다.
7. READY 이후 같은 configHash·동일한 기준선 phases에 한해 새 reportId로 heartbeat/checkedAt을 갱신할 수 있습니다. snapshot과 baseline 원문은 바꾸지 않습니다. 시작 직전 다시 신선도를 검사합니다. checkedAt은 직전 보고보다 늦어야 하며 이전 정상 보고가 새 장애 상태를 덮어쓰지 못합니다. 같은 reportId 재시도는 최초 응답을 재사용합니다.
   유효하게 바인딩된 최신 보고가 analysisReady=false 또는 노드 heartbeat 만료를 알리면200으로 부정 관측을 기록합니다. 현재 readiness.ready=false/analysisState=NOT_READY를 표시하고 START는 차단합니다. 준비 전이면 baseline 원문을 부정 보고로 교체하지 않습니다. 더 늦은 정상 보고를 받아야 회복합니다. 200을 준비 완료로 해석하지 않습니다. 형식/구성/측정 바인딩이 틀린 보고는 계속409/400으로 거부합니다.
8. 기준선이 만료된 READY 세션은 교시 제어를 접수하기 전에 기관 또는 해당 시험 본부가 [재준비 API](session-preparation-api.md#기준선-만료-후-재준비)로 PREPARING 상태로 되돌릴 수 있습니다. 이전 준비 자료는 이력에 보존하고 새 두 단계 측정과 분석 증거를 받아 READY를 다시 요청합니다.
9. baseline GET의 VERIFIED/valid는 접수 당시 인증된 증거가 있었다는 뜻입니다. 현재 READY 가능 여부나 최신 heartbeat를 보장하지 않습니다. 원문 valid=true만 있는 과거 baseline은 UNVERIFIED입니다.

## 4. 교시 명령

- 기관 계정(ORG=본부)은 자기 기관 시험의 START/STOP/상태 조회/수동 재시도를 요청합니다. 기존 해당 시험 HQ도 호환합니다. 타기관·현장 감독관·복도 담당자·담당 외 시험은 불가합니다. UUID는 `(periodId, commandId)` 범위이며 START/STOP 또는 종료 사유가 다르면409 COMMAND_PAYLOAD_CONFLICT입니다. 최초 접수 영수증과 실제 최초 기록자는 이후에도 그대로 유지합니다.
- START는 모든 방이 READY이고 고정 구성과 현재 구성, 최신 증거가 일치해야 합니다. 한 방이라도 부족하면 전체 접수를 거절하며 부분 접수하지 않습니다. 같은 방의 다른 교시가 STARTING/RUNNING/STOPPING이면409 ROOM_IN_USE입니다.
- 한 트랜잭션에서 부모 요청·고정 세션별 명령·STARTING을 저장하고202를 반환합니다. 세션 명령 UUID는 부모 UUID/교시/세션/동작으로 안정적으로 파생합니다. generation은 교시별 증가 정수입니다.
- HTTP200/202 수신은 WAITING_ACK일 뿐입니다. 분석 서버의 인증된 APPLIED 콜백만 RUNNING으로 바꾸며 started_at은 서비스 서버의 콜백 접수 시각입니다. 세션별 시작 시각은 다를 수 있습니다. 전 방 적용 전 교시는 STARTING입니다.
- STOP은 STARTING 또는 RUNNING에서 허용합니다. 부분 시작 실패도 종료로 정리할 수 있습니다. 새 generation으로 미완료 START를 SUPERSEDED 처리하고 공통 effectiveAt을 서비스 서버 접수 시각으로 한 번 저장합니다. 세션 ended_at은 이 논리적 cutoff이며 실제 물리적 중단 시각은 아닙니다.
- APPLIED STOP만 세션 ENDED, 전 방 종료 후 교시 ENDED입니다. 늦은 과거 START ACK는 무시하고 상태를 되돌리지 않습니다. 같은 ACK는200, 같은 명령의 상충 결과는409입니다.
- 분석 FAILED는 해당 명령만 FAILED로 남기고 세션은 STARTING/STOPPING을 유지합니다. 분석이 확정한 FAILED를 수동 재실행하지 않습니다. START 실패는 STOP으로 수습합니다. **STOP 자체의 확정 실패는 운영자/분석팀 복구가 필요하며 강제 종료 API는 없습니다.**
- 시험은 활성 교시가 있으면 RUNNING, 모든 교시가 ENDED면 ENDED, 그 외 READY/ENDED 교시가 있으면 READY, 아니면 PREPARING입니다. 예정 시각 자동 시작/종료는 없습니다.
- 기존 수동/레거시 RUNNING 세션은 새 스냅샷/명령으로 시작한 증거가 없으므로 STOP409 POLICY_UNRESOLVED(LEGACY_CONTROL_MIGRATION)입니다. 실제 실행 이력을 만들어 이관하지 않습니다.

## 5. 전송과 장애 복구

| 설정 | 기본값 | 이유·변경 조건 |
|---|---|---|
| poll-delay-ms | 1000ms, 한 주기 최대16건 | 단일 호스트 MVP. 부하 측정 후 큐 소비량 조정 |
| http-timeout | 2초 | 적용 작업은 비동기 접수하도록 요구 |
| retry-delay | 5초 | 장애 시 즉시 반복 폭주 방지 |
| ack-timeout | 10초 | 응답 유실 시 같은 ID로 다시 전달 |
| lease-duration | 30초 | HTTP timeout보다 길게. 재시작 후 오래된 임대 회수 |
| max-attempts | 한 라운드3회 | 무한 자동 재시도 방지 |

DB FOR UPDATE SKIP LOCKED로 명령 한 건을 짧게 claim한 뒤 트랜잭션 밖에서 HTTP를 실행합니다. 응답 상태만 읽고 본문 스트림을 즉시 닫아, 본문을 끝내지 않는 상대 서버가 전송 작업자를 붙잡지 못하게 합니다. ACK·STOP이 임대를 해제하면 뒤늦은 HTTP 완료가 상태를 덮어쓰지 않습니다. 프로세스가 죽으면 만료 임대부터 같은 payload/ID로 다시 전송합니다. 최소 한 번 전달이므로 분석 서버의 멱등성과 generation 차단이 필수입니다.

네트워크 장애·408·429·5xx는 한도 내 재시도, 다른 HTTP 상태(리다이렉트 포함)는 FAILED입니다. 정상 접수 후 ACK가 없으면 마지막 ACK 대기 만료 후 FAILED/ACK_TIMEOUT입니다. 실패 시 세션을 실제 실행/종료로 위장하지 않습니다. 상태 조회에서 전송 실패를 확인합니다. 전송 실패/ACK_TIMEOUT은 HQ가 retry로 재큐잉할 수 있으며 누적 attempts는 보존하고 round_attempts만0으로 바꿉니다. 분석의 최종 FAILED 결과나 이전 generation은 재실행하지 않습니다. 타임아웃 뒤 늦게 온 유효 APPLIED는 최신 명령일 때 수락합니다.

## 6. 보안과 환경

`CONTROL_SERVICE_TOKEN`(분석→서비스)과 `CONTROL_OUTBOUND_TOKEN`(서비스→분석)을 서로 다른32자 이상 비밀값으로 주입합니다. 저장소/예제에 실제 키를 넣지 않습니다. 미설정된 내부 인증은401, 분석 주소/발신 키가 없으면 명령은 QUEUED로 남습니다. `CONTROL_ANALYSIS_BASE_URL`은 신뢰한 RF 분석 서버만 지정하며 리다이렉트를 따라가지 않습니다. 내부망/TLS와 방화벽은 배포에서 구성해야 합니다. MVP는 분석 서비스 전체를 신뢰하는 서비스 키이며 향후 기관/환경별 자격 분리·회전·mTLS를 검토합니다.

모든 정책 속성은 application.yml의 CONTROL_* 환경변수로 조정합니다. 값 변경으로 저장된 snapshot을 다시 계산하지 않습니다. 담당자 인증 방식, RF 분류 모델/위치 정확도, 사건 수집의 cutoff grace(방향:0초, 지연 관측 격리), 강제 종료·재준비 UX는 별도 후속 결정/구현입니다.
