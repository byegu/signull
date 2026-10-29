# Signull 작업 안내

사용자는 이전 공통/특화 프로젝트의 개발 관례를 확인하고, 현재 프로젝트 작업 때마다 참고하도록 요청했습니다. 매 작업 시작 시 이 파일과 [`docs/development-workflow.md`](docs/development-workflow.md)를 읽습니다.

## 기준과 우선순위

1. 현재 사용자의 요청과 팀이 확정한 최신 결정.
2. 현재 저장소의 [`docs/git-convention.md`](docs/git-convention.md), API/데이터 계약, 기능별 문서.
3. 이 안내와 development-workflow의 재사용 원칙.
4. 이전 프로젝트 자료는 근거와 참고입니다. 이전 Git 전략, 미승인 ADR, AI 제안, 구현 관찰을 현재 팀의 확정 규칙으로 취급하지 않습니다.

## 작업 시작

- 실제 저장소 경로, `git status --short`, 현재 branch·HEAD·diff·최근 이력을 확인합니다. 사용자 변경을 덮어쓰지 않습니다.
- 필요하면 원격을 fetch하여 최신 `origin/develop`과 비교합니다. 현재 폴더가 과거 문서 저장소·다른 프로젝트 worktree인지 실제 common-dir와 remote로 확인합니다.
- Jira 기존 이슈·에픽을 검색해 중복을 피하고 담당자·기한·스프린트·우선순위·스토리 포인트·완료 조건을 확인합니다. 추정값과 미정 값은 근거 없이 팀 확정으로 쓰지 않습니다.
- 구현 작업은 관련 Jira 이슈에 연결합니다. 기존 이슈로 추적할 수 있으면 재사용하며 브랜치·커밋 이름에 `codex`를 넣지 않습니다.
- 기능 범위·파일·계약·검증 방법·선행 결정부터 짧게 정리한 뒤 구현합니다. 사용자가 이미 승인한 범위는 반복 승인 요청 없이 진행합니다.

## Git·Jira

- 현재 팀 규칙: `feature/S15P31B104-<번호>-<영문-요약>`, 최신 `origin/develop` 기준, MR target `develop`.
- 커밋: `feat(be): 한글 요약 (S15P31B104-번호)` 등 현재 문서의 type/scope 규칙을 따릅니다.
- `master`·`develop`에 직접 push하지 않습니다. 리뷰 1명, squash, 파이프라인·미해결 스레드 조건을 지킵니다. push 시 MR 자동 생성 옵션이 있으므로 확인합니다.
- 다른 담당자의 이슈를 임의 재배정하거나 완료 처리하지 않습니다. 생성/수정 후 실제 저장된 부모·담당자·기한·상태를 확인합니다.
- Jira 완료, Git 커밋, MR 머지, 배포는 서로 다른 상태입니다. 검증 결과와 남은 작업을 구분해 보고합니다.

## 현재 구조·계약

- `service-api/`: Java 21 / Spring Boot / PostgreSQL / Flyway. 실행·검증은 [`docs/backend-bootstrap.md`](docs/backend-bootstrap.md).
- `frontend/`: React/TypeScript. 새 프레임워크·디자인 시스템을 임의 도입하지 않고 현재 패키지와 공통 UI를 먼저 확인합니다.
- `infra/`: 로컬 Compose와 팀 인프라·GitLab 알림 연동. 운영 설정과 로컬 개발 설정을 구분합니다.
- Flyway `service-api/src/main/resources/db/migration/`가 실행 스키마 원본입니다. `docs/db/schema.sql`·ERDCloud import는 생성 참조 파일입니다. 적용된 migration은 수정하지 않습니다.
- API DTO·역할·상태·ID·좌표·null·오류·인증·이벤트 버전은 문서/FE/BE/Python 사이에서 맞춥니다. 현재 FE mock 타입을 최신 서버 계약으로 단정하지 않습니다.
- 미정인 담당자 인증·명령/context API·최소 센서 수·실측 성공 기준은 임의 확정하지 않습니다.
- 장비 하드웨어 지원, 펌웨어 구현, 실측 검증을 구분합니다. 무선 신호로 안경 모델·부정행위·정확한 좌석을 검증 없이 확정하지 않습니다.

## 검증과 인수

- 변경에 필요한 테스트를 실행합니다. PostgreSQL JSONB·부분 UNIQUE·Flyway는 실제 PostgreSQL에서 검증하고 H2 결과로 대체하지 않습니다.
- `service-api`의 `./gradlew check bootJar`는 Docker가 필요한 통합 테스트를 포함합니다. Windows는 `gradlew.bat`를 사용합니다. 건너뛴 테스트를 통과로 보고하지 않습니다.
- FE 변경은 해당 프로젝트의 현재 lint/typecheck/build 명령을 확인해 실행합니다. 화면 변경은 실제 화면도 확인합니다.
- 비밀값을 Git·Jira·일반 응답에 넣지 않습니다. 개발 seed·실측 데이터·replay·운영 데이터를 구분합니다.
- 문서·Jira·코드 간 범위와 상태를 맞추고, 실행 명령·검증 결과·미정 항목·후속 작업을 남깁니다. 현재 지시가 있으면 재사용 메모도 갱신하되 과거 제안을 확정 사실로 승격하지 않습니다.
- 주요 Java 클래스와 필요한 공개 메서드는 한국어 Javadoc으로 책임·관계·주의사항을 설명합니다. 형식적인 getter/setter 설명, 불필요한 인터페이스·package-info, `@author`, 정책 없는 `@since`를 만들지 않습니다. UTF-8과 DocLint를 유지하고 Javadoc 결과·경고·생성 경로를 확인하며 생성물은 커밋하지 않습니다.
- 필요한 근거를 좁혀 읽고 중복 조회·검증을 줄여 효율적으로 진행하되, 계약 확인·실제 실행·핵심 실패 조건 검증을 생략하지 않습니다.
