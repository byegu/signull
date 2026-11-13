# S15P31B104

SSAFY 15기 자율 프로젝트 (IoT)

## 시작하기

클론 후 1회 실행:

```bash
sh .githooks/setup.sh
```

커밋 컨벤션, 브랜치 전략, 알림 연동은 노션 참고.

## 구조

| 경로 | 설명 |
|---|---|
| `infra/gitlab-mm-relay/` | GitLab 웹훅 → Mattermost 알림 + Jira 카드 동기화 |
| `.githooks/` | commit-msg 훅, 초기 설정 스크립트 |
| `backend/` | Java 21·Spring Boot 서비스 서버, Flyway, 개발 데이터, 테스트 |
| `infra/compose.local.yml` | 로컬 PostgreSQL 16·Mosquitto 2 |
| `docs/db/` | Flyway 기반 DB 참조 문서·ERDCloud import 생성 파일 |

## 문서

- `docs/git-convention.md` — 브랜치·커밋·MR 규칙
- `docs/infra-setup.md` — 인프라 구성과 트러블슈팅
- [`docs/backend-bootstrap.md`](docs/backend-bootstrap.md) — 백엔드 실행·테스트·미정 정책·후속 구현
- [`docs/backend-ci.md`](docs/backend-ci.md) — 실제 PostgreSQL CI·러너 진단·검증 결과와 임시 운영 설정
- [`docs/organization-auth.md`](docs/organization-auth.md) — 기관 로그인·JWT·역할별 범위 가드와 미정 담당자 인증 경계
- [`docs/db/erd.md`](docs/db/erd.md) — MVP v0.2 DB 모델과 제약
- [`AGENTS.md`](AGENTS.md) — 개발 작업 시작 시 읽는 안내
- [`docs/development-workflow.md`](docs/development-workflow.md) — Jira·계약·검증 체크리스트와 과거 PJT 참고 근거
- 시험·고사실 API: [구현·배치 계약·미정 항목](docs/exam-room-api.md)
- 담당자·배정 API: [등록·권한·미정 교시 제한](docs/operator-api.md)
- 센서 API: [조회·설치 위치·장비 사양과 미정 정책](docs/sensor-api.md)
- 센서 MQTT 계약: [게이트웨이→sensor-bridge→서비스 서버 v1 확정 계약(토픽·페이로드·시각·heartbeat)과 남은 미정 항목](docs/sensor-mqtt-contract.md)
- 세션 API: [교시별 생성·조회·명시적 데이터 구분·미정 준비 기준](docs/session-api.md)
- 준비 완료 요청: [검증·버전·미정 기준 blocker](docs/session-preparation-api.md)
- 기준선 API: [영속 측정 요청 접수·조회·멱등성·미산출 결과](docs/baseline-api.md)
- 기준선 신호·허용 기기: [수동 허용 등록·해제·조회와 미정 검토 정책 경계](docs/baseline-signal-api.md)
- 사건 확인·메모: [본부/복도 확인 이력·재조회·영속 멱등성](docs/event-action-api.md)
- 종료 보고서: [생성·개정·목록·상세와 FE 초안 차이](docs/report-api.md)
- 교시 시작·종료 요청: [본부 권한·교시/세션 검증과 미정 제어 정책 차단](docs/period-control-api.md)
- 팀원 구현 대조: [백엔드 후속 요구사항·연동 범위](docs/backend-requirements-audit.md)
