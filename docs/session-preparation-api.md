# 세션 준비 완료 요청 검증

Jira S15P31B104-101 · 에픽44 · 담당 강병구 · 검토 목표2026-10-30 · 초기 추정3SP(팀 확정 전).

## 현재 제공 범위

`POST /api/v1/sessions/{sessionId}/ready`에 Bearer 인증과 다음 본문을 보냅니다.

```json
{"expectedVersion": 0}
```

ORG/HQ/PROCTOR의 기존 준비 권한, 실제 소유 기관·담당 시험·고사실 배정을 적용합니다. HALLWAY는 준비 변경을 할 수 없습니다. ID는 양의 BIGINT 문자열, expectedVersion은 비음수 JSON int 정수입니다. 문자열·소수·boolean·범위 초과 정수를 추정 변환하지 않습니다.

**현재는 준비 완료 요청의 검증과 차단 사유만 제공합니다.** 최소 센서 수, 사용할 기능·품질, 기준선 통과/검토, 분석 준비 상태를 확인하는 신뢰할 수 있는 계약이 미정입니다. 따라서200 READY 전환·snapshot 생성은 열지 않고409를 반환합니다. 센서가 많거나 baseline JSON에 valid=true가 있거나 FE mock의 진행 조건을 만족해도 성공으로 처리하지 않습니다.

준비 완료 성공을 위해 기준을 먼저 임의로 채워 넣거나 클라이언트 forceReady/minimumSensors/baselinePassed로 우회하는 경로가 없습니다. 미정 기준 확정 및 신뢰할 수 있는 서버 증거 계약 후, 같은 트랜잭션 경계 안에 불변 snapshot 생성·버전 증가·READY 전이를 추가해야 합니다. 이번 구현을 준비 완료 성공 경로까지 완성한 것으로 보고하지 않습니다.

## 검증 순서와 보존

1. 현재 DB 주체·기관·시험·고사실·준비 권한·미정 접근 정책을 검사합니다.
2. 시험/교시를 FOR NO KEY UPDATE, 방과 세션을 FOR UPDATE 순서로 잠급니다. 담당자 생성 FK KEY SHARE와 충돌하지 않는 기존 잠금 계약을 유지합니다.
3. 잠금 대기 중 바뀐 권한·배정과 세션 문맥을 다시 검사합니다.
4. expectedVersion을 현재 version과 비교합니다. 시험은 PREPARING/READY, 교시와 세션은 PREPARING이어야 합니다. 기존 config_snapshot이 있으면 재준비 정책이 없어 덮어쓰지 않습니다.
5. 현재 방 배치의 confirmed와 유효성, baseline_json 존재라는 저장 사실을 확인하고 미정 정책을 blockers로 반환합니다.

권한 거부 시 버전이나 blockers를 공개하지 않습니다. stale version·확정/진행/종료 세션에 대한 자동 재준비·READY 재호출 성공 정책은 추가하지 않습니다. 요청 후 세션 state/version/config_snapshot/baseline_json/control_json, 현재 방·센서·허용 기기에는 쓰지 않습니다. 분석 HTTP/WS/MQTT 호출도 없습니다.

## 차단 응답

```json
{
  "error": {
    "code": "PREPARATION_INCOMPLETE",
    "message": "준비 기준 또는 검증 자료가 아직 확정되지 않았습니다.",
    "details": {
      "currentVersion": 0,
      "policyResolved": false,
      "blockers": [
        "LAYOUT_NOT_CONFIRMED",
        "BASELINE_REQUIRED",
        "MINIMUM_SENSOR_COUNT_UNRESOLVED",
        "SENSOR_READINESS_POLICY_UNRESOLVED",
        "BASELINE_PASS_CRITERIA_UNRESOLVED",
        "ANALYSIS_READINESS_UNVERIFIED"
      ]
    }
  },
  "meta": {"requestId": "example", "serverTime": "2026-10-29T00:00:00Z"}
}
```

| blocker | 의미 |
|---|---|
| LAYOUT_NOT_CONFIRMED | 현재 방의 layout_confirmed=false |
| LAYOUT_INVALID | 현재 저장 배치가 기존 schemaVersion1/m/FRONT_LEFT 검증을 통과하지 못함 |
| BASELINE_REQUIRED | baseline_json 자체가 NULL. 존재만으로 성공을 뜻하지 않음 |
| MINIMUM_SENSOR_COUNT_UNRESOLVED | 최소 사용 센서 수가 미정. 0/3/4 등의 기본값 없음 |
| SENSOR_READINESS_POLICY_UNRESOLVED | 사용 기능·품질·제외/복구 정책이 미정. 설치 초안 enabled를 세션 제외로 해석하지 않음 |
| BASELINE_PASS_CRITERIA_UNRESOLVED | 단계별 측정·검토·유효성 판정 계약이 미정. valid=true/미검토0을 임의 통과로 보지 않음 |
| ANALYSIS_READINESS_UNVERIFIED | 신뢰할 수 있는 분석 준비 상태 계약/증거 없음. 연결 성공·ACK를 만들지 않음 |

앞의 저장 사실 blocker는 해당할 때만 반환하고, 뒤의 미정 정책4개는 현재 항상 남습니다. blocker는 문자열 코드이며 개인정보·baseline 원문·원시 MAC을 포함하지 않습니다. 기존 GET 세션/시험 상세의 readiness/analysisState는 아직 미산출 null을 유지하고, 이번 POST 오류 상세와 혼동하지 않습니다.

| HTTP / code | 상황 |
|---|---|
| 400 INVALID_REQUEST | 잘못된 경로 ID, expectedVersion 누락/잘못된 타입/범위 |
| 401 AUTH_REQUIRED | 인증 실패·해석 불가능한 주체 정책 |
| 403 ACCESS_DENIED | 역할·기관·시험·고사실·현재 배정·감독관 준비 범위 밖. 미존재도 동일 |
| 409 SESSION_STATE_CONFLICT | version/문맥/상태/기존 snapshot 충돌. details.currentVersion과 reason |
| 409 PREPARATION_INCOMPLETE | 알려진 미완료 사실 또는 미정 정책. details.blockers/currentVersion/policyResolved=false |

SESSION_STATE_CONFLICT의 reason은 VERSION_MISMATCH, CONTEXT_CHANGED, NOT_PREPARING, SNAPSHOT_ALREADY_EXISTS입니다. 클라이언트는 최신 세션을 다시 읽고 충돌을 안내해야 합니다. 기준 미정을 자동 재시도로 해결할 수는 없습니다.

## develop 점검과 검증

기준 origin/develop287298c에는 FE 설정·본부 화면이 이미 병합되어 있습니다. HEAD3284be3의 서버와 대조한 결과, 화면은 mock 기반이며 현재 API 실연동은 아닙니다. 사용자 최신 지시에 따라 연동 코드는 수정하지 않았습니다. 필요한 후속 요구사항과 미정 계약은 [backend-requirements-audit.md](backend-requirements-audit.md)에 분리했습니다.

최초22개 테스트에서 미구현 경로 실패를 확인하고 구현 후 모두 통과했습니다. 전체 `gradlew.bat check bootJar javadoc`는 **단위24+실제 PostgreSQL 통합147=171개**, 실패/오류/건너뜀0입니다. 잠금 대기 중 배정 취소, 담당자 FK 교착 회귀, 동시 준비 요청, state/version/snapshot/baseline 보존을 포함합니다. 기존 Javadoc 기본 생성자 경고6개와 UTF-8/DocLint를 유지합니다.

현재 FE도 소스 수정 없이 lockfile의 npm ci 후 테스트60개와 tsc/Vite 빌드가 성공했습니다. 실연동 검증을 수행한 것은 아닙니다. DB V1/seed는 수정하지 않았고 실기기나 Python 서비스를 가정하지 않습니다. 병합·검증 근거는 [작업 인수 기록](backend-merge-handoff.md)에 남깁니다.

독립 Astra 코드 리뷰는 새 변경과 주변 누적 권한·잠금 코드를 확인했고 Critical/Important/Minor 지적0건입니다. 별도 일회용 PostgreSQL/dev JAR에서 실제409/PREPARATION_INCOMPLETE와 blockers, stale409, 타입 오류400, 무인증401, 요청 전후 세션 동일함을 확인했습니다. 검증 앱·DB는 종료했습니다. 첫 JAR 기동은 기존에 관측된 Windows Bad address: listen으로 실패했으나 동일 loopback 설정의 재기동은 성공했습니다. 원인 해결을 주장하거나 OS·방화벽·바인딩 보안 설정을 바꾸지 않았습니다.
