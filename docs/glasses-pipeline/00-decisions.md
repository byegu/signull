# 안경 탐지 파이프라인 통합 — 조정 결정 기록 (메인)

- 작성일: 2026-11-16, 관련 이슈: S15P31B104-213
- 근거: [01-pipeline-design.md](01-pipeline-design.md)(P1), [02-deploy-design.md](02-deploy-design.md)(P2)
- 이 문서의 값은 **구현용 잠정 기본값**입니다. 팀 확정이 아니며 모두 설정으로 바꿀 수 있게 구현합니다.

## 사용자 결정 (2026-11-16)

| 항목 | 결정 |
|---|---|
| Jira | 통합·배포 작업도 S15P31B104-213에서 추적(브랜치·커밋·MR !160과 일치) |
| 분석기 API 토큰 | 기존 `CONTROL_SERVICE_TOKEN` 재사용. api가 이 키만 비교하므로 compose도 이 값만 넘김(전용 키 `GLASSES_ANALYZER_API_TOKEN`은 401 원인이라 제거, LR-04). 전용 키를 api가 받게 할지는 별도 결정 |
| 관측 보관 길이 | 기본 120초. `GLASSPIPE_BUFFER_SECONDS`로 변경. 맵 lookback보다 짧으면 경고만 |
| 운영 탐지 모델 | 현재 `lab-v0` 그대로 구현. 모델 결정·수정은 별도 세션에서 진행 |
| 자리 확정 임계 0.85 | 그대로 두고 이후 테스트에서 확인 |
| 세션 문맥 획득 | **안 B 채택**([03-context-linkage.md](03-context-linkage.md) §4): 읽기 전용 `GET /internal/v1/analysis/active-rooms`(ANALYSIS_SERVICE) + 분석기 5 s 폴링. 정적 파일은 개발·재생용으로 유지. START/STOP 명령 수신(안 A)은 하지 않음 |
| 분석기 시연 모드 (2026-11-17, S15P31B104-230) | `GLASSPIPE_DEMO_MODE`(기본 꺼짐). 등록 안경 ID(device_token)는 로짓 가중 점수로 평소보다 낮은 임계, 다른 송신원은 상향 임계로 판정. 경보 규칙·자리 추정·원점수는 그대로. 상승량 2.0·가중 5.0(로짓)은 잠정 |

### active-rooms 계약 `ar-1`

- 대상: `exam_room_session.state IN (STARTING, RUNNING, STOPPING)`. 응답 `{"data":{"version","generatedAt","rooms":[{"sessionId","roomId","state","dataKind","layoutVersion","sensors":[{"nodeUid","enabled"}],"startedAt"}]},"meta":{}}`. ID는 문자열, layoutVersion은 정수 또는 null, sensors는 `config_snapshot.sensors` 우선·없으면 `sensor_node WHERE exam_room_id`. `version` = 정렬된 rooms 내용의 sha256.
- 분석기: observer_id(=nodeUid, enabled=true)로 고사실을 정함. 목록에서 빠진 고사실은 세션 종료로 보고 트랙 정리. 조회 실패 시 직전 목록 유지 + 카운트, 연속 실패가 길면 status 경고(ready 영향 없음). fpmap 은 API가 모르므로 `GLASSPIPE_FPMAP_ID`(전역) 또는 고사실별 매핑 파일로 지정하고, Locator 검증이 맞지 않으면 UNAVAILABLE.

## 공통 계약 버전

- `gp-1` = 01 문서 §4~§6 + 아래 조정. 계약 코드는 `ai/glasses-pipeline/glasspipe/contract/` (단일 소유: I1). 변경은 메인을 거쳐 `gp-1.x`로 올립니다.

## P1·P2 충돌 조정

| 항목 | P1 | P2 | 결정 |
|---|---|---|---|
| 코드 위치 | 신규 `ai/glasses-pipeline/`(glasspipe), bledetect는 라이브러리 | `ai/ble-detect/` 안에 serve 추가 | **P1 채택**. `ai/ble-detect/`는 수정하지 않음(비교 실험 코드 보존) |
| Dockerfile·이미지 | `infra/glasses-analyzer/` | ai/ble-detect 안 | `infra/glasses-analyzer/Dockerfile` (I5). python:3.10-slim + libgomp1, torch 제외, 서버 로컬 빌드 |
| Compose 서비스 | glasses-analyzer | profile `ble-detect` | 서비스명 `glasses-analyzer`, profile `glasses`, deploy.sh 조건부 기동(기본 꺼짐), 호스트 포트 없음 |
| 모델 공급 | `bundles/detect/<id>/` | `/srv/signull/<env>/ble-detect/models/<id>/` 읽기 전용 마운트 | 호스트 `/srv/signull/<env>/glasses/bundles/{detect,fpmap}/`, `.env`에 번들 ID·manifest sha256 고정. 이미지에 넣지 않음. 번들은 Git에 커밋하지 않음 |
| 상태 엔드포인트 | app.py health | /healthz /readyz /status | P2의 세 가지. readiness = 모델 검증 통과 + MQTT 연결 + sink 준비. 관측 없음은 not-ready 아님 |

## 미정 항목의 잠정 처리 (임의 확정 금지)

- 세션 문맥(START/STOP 명령 수신부)은 AGENTS.md상 미정 → `ContextProvider` 인터페이스만 두고, 구현체는 **정적 설정 파일**(observer→room→session 매핑, 명시적으로 설정해야만 동작) 하나. 명령 수신부는 구현하지 않음.
- 관측 보관 길이: 기준 문서 "1분 정도" vs HMM lookback 120 s → 설정값, 기본 120 s(평가된 구현과 일치). 팀 확인 필요.
- 운영 탐지 모델: 현재 `runs/lgbm/LATEST_default`를 `lab-v0` 번들로 내보내되 manifest에 `data_status=lab_experiment` 표기. 정확도 미확정.
- 시험장 맵 없음 → 연구실 맵 `grid4_20261113_room2`는 dev 검증용. 세션 구성과 맞지 않으면 위치 `UNAVAILABLE`, `seatCandidates: null`.
- 개발용 대체 탐지기(dummy)는 `GLASSPIPE_ALLOW_DEV_DETECTOR=true` 일 때만, `GLASSPIPE_ENV=prod`에서는 거부.
- 사건 콜백: 기존 명세 `PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}`를 백엔드에 최소 구현(revision 단조 증가, 낮은/같은 revision 무시, 감독관 status 보존). 미정 세부(같은 revision 다른 payload, 세션 종료 경계)는 보수적으로 거부/무시하고 문서에 남김.
- severity: 경보 ACTIVE=`SUSPICIOUS`(잠정). lateness 3 s, TTL 15분, 사건 갱신 최대 10 s 1회, backlog 버림 120 s — 잠정.
- 주소 변경 연결: v1에서 하지 않음(새 트랙).

## 세션별 소유 경로 (동시 수정 금지)

| 세션 | 소유 |
|---|---|
| I1 | `ai/glasses-pipeline/glasspipe/contract/`, `glasspipe/ingest/`, `tests/contract/`, `tests/ingest/` (+ 초기 패키지 골격·pyproject 최초 작성 후 I5에 이관) |
| I2 | `glasspipe/detect/`, `glasspipe/track/`, `tools/export_bundle.py`, `tests/detect/`, `tests/track/` |
| I3 | `glasspipe/locate/`, `tools/build_fpmap.py`, `tests/locate/` |
| I4 | `glasspipe/context/`, `glasspipe/sink/`, `glasspipe/app.py`, `glasspipe/config.py`, `glasspipe/__main__.py`, `tests/sink/`, `tests/context/`, `tests/app/` |
| I4-BE | `backend/src/main/java/com/signull/service/event/internal/`, 해당 테스트, 필요 시 다음 번호 Flyway, `docs/event-api-contract.md`·`docs/event-stream-sse.md`의 콜백 절 |
| I5 | `infra/glasses-analyzer/`, `infra/compose.server.yml`·`compose.local.yml` 해당 블록, `infra/deploy.sh` 조건부 기동, `infra/mosquitto/acl.server`·README 분석 계정, `.gitlab-ci.yml` 테스트 잡, `docs/infra-setup.md` 절, `ai/glasses-pipeline/pyproject.toml`·`requirements*.txt` |
| V1 | `ai/glasses-pipeline/tests/integration/`, `tests/fixtures/`, `docs/glasses-pipeline/05-verification.md` |
