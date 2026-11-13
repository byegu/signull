# 시험 초대와 감독관 등록·승인

관련 이슈: S15P31B104-182. 사용자 승인에 따라 도입하는 기본 정책이며 운영 정책의 영구 확정이 아닙니다.

## 흐름과 권한

기관 계정이 본부입니다. 본부가 자기 시험의 초대 코드를 발급하고, 감독관이 이름과 초대 코드로 등록하면 개인 접속 코드를 한 번 표시합니다. 이 개인 코드로 로그인한 승인 대기자는 내 정보만 조회할 수 있습니다. 본부가 고사실을 선택해 승인하면 그 시험의 배정된 고사실만 접근합니다. 기존 고사실 저장/기관 대시보드 API를 그대로 사용합니다.

공용 초대 코드와 개인 접속 코드는 서로 대체할 수 없습니다. 동명이인은 개인 코드로 구분하며, 이름만으로 기존 등록을 재사용하지 않습니다. 기존 개발 전용 A/B 고사실 가입과 12인 테스트 로그인을 유지합니다.

```mermaid
sequenceDiagram
    participant HQ as 본부(기관)
    participant API as 서비스 서버·PostgreSQL
    participant P as 감독관
    HQ->>API: 시험 초대 발급
    API-->>HQ: 초대 코드(한 번 표시)
    HQ-->>P: 초대 코드 전달
    P->>API: 이름·초대 코드 등록
    API-->>P: 개인 코드(한 번 표시)
    P->>API: 이름·개인 코드 로그인
    API-->>P: 승인 대기(/me만 허용)
    HQ->>API: 등록 승인 + 고사실 배정
    P->>API: 승인 상태 새로고침
    API-->>P: 현재 배정 고사실·권한
    P->>API: 배정 고사실 배치 저장
    HQ->>API: 해당 기관 대시보드 조회
    API-->>HQ: 동일 DB의 저장 배치
```

## 기본값과 변경 지점

| 정책 | 기본값 | 이유·후속 조정 |
|---|---|---|
| 초대 유효기간 | 발급 후 24시간 | 당일 등록을 수용하면서 공유 코드 노출 기간 제한. 설정으로 변경 |
| 개인 코드 유효기간 | 발급 후 7일 | 준비 및 시험 당일 사용을 수용. 설정으로 변경 |
| 시험당 등록 수 | 200명, 해제자 포함 누적 | 공개 가입 남용과 목록 크기 제한. 초대 재발급으로 한도를 우회하지 않음. 설정으로 변경 |
| 등록·승인 시점 | PREPARING/READY 시험만 | 진행 중 갑작스러운 권한 추가 방지. 시험별 운영 요구가 생기면 변경 |
| 로그인 종료 | 개인 코드 만료/해제/시험 ENDED 시 차단 | 종료 시험의 접근권한 잔존 방지 |
| 초대 재발급·폐기 | 신규 등록만 차단 | 이미 등록된 감독관 업무를 중단하지 않음 |
| 개인 코드 재발급 | 이전 코드와 해당 코드 버전의 JWT 즉시 폐기 | 유출·분실 복구. 기존 등록 승인 상태와 배정은 유지 |
| 등록 해제 | 권한·코드·기존 JWT 폐기, 배정 삭제 | 해제 후 재로그인과 잔여 고사실 접근 차단 |
| 승인과 배정 | 본부가 PENDING 등록에 1개 이상 고사실을 골라 원자적으로 승인 | 승인만 되고 접근 고사실은 없는 중간 상태 방지 |
| 배정 대상 | 같은 기관 고사실 | 기존 고사실 재사용 계약 유지. 교시 세션 생성은 별도 |
| 승인 후 배정 변경 | 기존 담당자 고사실 배정 API | 코드 재발급 없이 다음 요청부터 변경 범위 적용 |
| 중복 등록 | 별도 등록으로 남아 본부가 해제 가능 | 이름만으로 동일인을 확정할 수 없음. 요청 중 중복 클릭은 FE 차단 |

초대 코드는 `I-` + 무작위 24자리 hex(96비트), 개인 코드는 무작위 8자리 hex(32비트, 예: `A1B2C3D4`)입니다. 현장에서 받아 적고 입력하기 쉽게 줄였습니다. 로그인은 이름이 함께 맞아야 하고 IP별 시도 제한을 받습니다. 다이제스트가 유일해야 하므로 겹치면 다시 뽑습니다. 이전에 발급한 `P-` + 32자리 코드도 계속 로그인됩니다. 개발 서버(`signull.dev-proctor.enabled=true`)에서는 같은 로그인 API가 초대 등록이 없는 8자리 개발 계정([개발용 감독관 로그인](dev-proctor-login.md))도 받습니다. UI에서는 복사·붙여넣기를 우선합니다. 서버는 영문 대소문자와 하이픈을 정규화하고 코드 해시만 저장합니다. 고엔트로피 난수이므로 SHA-256 조회 다이제스트를 사용하며 사용자 비밀번호의 해시 정책과 다릅니다. 코드 원문을 조회 API·로그·일반 기록에 남기지 않고 발급 응답에만 표시합니다. 새 공개 등록/로그인은 기존 IP별 요청 제한을 적용합니다. 메일/문자 발송, 일반 비밀번호 회원가입, 자동 승인, 휴대전화 본인 인증은 포함하지 않습니다.

## API 계약

접두사 `/api/v1`. 기존 `{data, meta}` / `{error, meta}` 응답, ID는 문자열, 시각은 ISO-8601입니다. 민감 응답은 `Cache-Control: no-store`입니다.

| 메서드·경로 | 권한 | 요청 | data / 상태 |
|---|---|---|---|
| POST `/exams/{examId}/invitations` | 해당 기관 | 없음 | 201 `{invitationCode, issuedAt, expiresAt, maxRegistrations, registrationCount}` |
| GET `/exams/{examId}/invitations` | 해당 기관 | 없음 | 200 `{available, issuedAt, expiresAt, revokedAt, maxRegistrations, registrationCount}`. 미발급 시 시각 null, available false |
| DELETE `/exams/{examId}/invitations` | 해당 기관 | 없음 | 204 |
| POST `/auth/proctor/register` | 공개 | `{invitationCode, name}` | 201 `{operatorId, name, examId, examName, organizationName, personalCode, expiresAt}` |
| POST `/auth/proctor/login` | 공개 | `{name, personalCode}` | 200 `{accessToken}` |
| GET `/exams/{examId}/registrations` | 해당 기관 | `cursor?, limit?` | 200 `{items: Registration[], nextCursor}` |
| POST `/exams/{examId}/registrations/{operatorId}/approve` | 해당 기관 | `{roomIds: string[], expectedVersion: number}` | 200 Registration |
| POST `/exams/{examId}/registrations/{operatorId}/revoke` | 해당 기관 | `{expectedVersion: number}` | 200 Registration |
| POST `/exams/{examId}/registrations/{operatorId}/personal-code` | 해당 기관 | `{expectedVersion: number}` | 200 `{operatorId, personalCode, expiresAt, version}` |

`Registration = {operatorId, name, status: PENDING|APPROVED|REVOKED, roomIds: string[], createdAt, expiresAt, version: number}`.

등록 이름은 앞뒤 공백 제거 후 1~60자입니다. 승인 요청의 roomIds는 1~200개이며 중복 ID는 거부합니다. 목록은 기본 20개, 최대 100개씩 커서로 조회합니다. 만료된 개인 코드를 가진 대기자는 본부가 개인 코드를 재발급한 후 승인합니다.

`GET /me`에 `subjectId: string`, `examName: string|null`, `enrollmentStatus: PENDING|APPROVED|null`, `credentialExpiresAt: string|null`를 추가합니다. 신규 대기 감독관은 `role=PENDING_PROCTOR`, 빈 권한/roomIds/periodIds를 반환합니다. 이 역할은 인증 응답용으로 DB의 exam_operator.role은 계속 PROCTOR입니다. 기존 사용자는 새 등록 상태가 null입니다. FE의 사용자 식별은 기관 ID 대신 subjectId를 사용합니다.

공개 가입 시 존재하지 않거나 만료·폐기된 초대는 `401 AUTH_REQUIRED`로 처리해 시험 정보를 노출하지 않습니다. 이름 불일치·만료 개인 코드도 같은 응답입니다.

| 상태 | error.code | 처리 |
|---|---|---|
| 400 | INVALID_REQUEST | 코드 종류·길이, 이름·고사실 ID 등 입력 확인 |
| 401 | AUTH_REQUIRED | 코드/이름 확인 또는 다시 로그인. 폐기된 토큰은 재사용하지 않음 |
| 403 | ACCESS_DENIED | 타기관/미배정/대기 상태 업무 접근 금지 |
| 404 | RESOURCE_NOT_FOUND | 관리 대상 등록 또는 시험 없음 |
| 409 | PROCTOR_REGISTRATION_LIMIT | 시험별 누적 등록 상한 |
| 409 | REGISTRATION_VERSION_CONFLICT | 최신 목록을 불러온 뒤 다시 판단 |
| 409 | REGISTRATION_STATE_CONFLICT | 이미 승인/해제했거나 종료된 등록의 금지 동작 |
| 409 | REGISTRATION_EXPIRED | 개인 코드 재발급 후 승인 |
| 409 | EXAM_ONBOARDING_CLOSED | 시험 또는 교시/세션이 준비 단계가 아님 |
| 429 | RATE_LIMITED | Retry-After 이후 재시도 |

## 설정과 화면

| 환경변수 | 기본값 | 대상 |
|---|---|---|
| PROCTOR_INVITATION_TTL | PT24H | 초대 유효기간 |
| PROCTOR_CREDENTIAL_TTL | P7D | 개인 코드 유효기간 |
| PROCTOR_MAX_REGISTRATIONS | 200 | 시험당 누적 등록 수 |

로그인 JWT 수명은 기존 `AUTH_ACCESS_TOKEN_TTL`과 개인 코드 남은 수명 중 짧은 쪽입니다. 개인 코드가 7일 유효해도 로그인 상태가 7일 유지되는 것은 아닙니다. 공개 등록과 로그인은 `AUTH_LOGIN_MAX_ATTEMPTS`/`AUTH_LOGIN_WINDOW` 제한을 공유합니다. 단일 인스턴스 IP 기준이며 신뢰 프록시·분산 제한은 기존 인증 문서의 한계와 같습니다.

- `/hq/proctors`: 기관 계정으로 시험 선택, 초대 발급·폐기, 대기 등록 승인/고사실 배정, 개인 코드 재발급, 등록 해제.
- `/join`: 이름과 초대 코드 입력. 발급된 개인 코드 복사 후 로그인. 코드 원문은 재조회할 수 없습니다.
- `/login` → `/waiting`: 개인 코드 로그인 후 대기. 승인 상태 새로고침으로 현재 배정을 반영합니다.
- 승인 후 `/`: 실제 시험과 배정 고사실 목록. 고사실별 배치 편집·영상 등록을 선택합니다. URL의 room은 선택 대상일 뿐 권한은 서버와 현재 `/me` 배정으로 검증합니다.
- `/setup/layout?room={id}`: 읽어온 배치 버전으로 저장합니다. 기존 책상 ID·크기·각도·경계를 보존하고 좌석 이동분만 연결 책상에 적용합니다. 다른 사용자 변경은 버전 충돌로 거부합니다.
- `/setup/room?room={id}`: 기존 영상 분석 흐름을 선택 고사실에 연결합니다. 다른 고사실로 옮길 때 기존 영상 작업을 초기화할지 확인합니다.

신규 등록 계정에서 아직 연동하지 않은 센서·구역·기준선·탐지 시험 및 LiDAR/사진 가져오기 경로는 안내 화면으로 제한합니다. 기존 개발·목업 계정의 해당 흐름은 유지합니다. 이번 변경이 센서/분석 서버 실측 연동까지 완료했다는 의미는 아닙니다.

## 저장과 검증

V5에 시험별 초대와 감독관별 등록/코드 버전을 추가하며 V1~V4는 수정하지 않습니다. 시험 행 잠금으로 등록 수와 초대 교체를 직렬화하고, 승인/해제/개인 코드 교체는 expectedVersion으로 오래된 화면의 변경을 거부합니다. 인증 요청마다 현재 상태/만료/버전을 검증합니다.

검증 대상: 실제 PostgreSQL 마이그레이션 및 등록→대기 권한 거부→승인/배정→개인 로그인→배치 저장→동일 기관 조회. 타기관, 미배정, 만료/회전/해제, 중복 승인/버전, 동명이인, 기존 개발 로그인 회귀도 포함합니다. FE는 등록·대기·본부 관리 화면과 실제 브라우저 흐름을 확인합니다.

## 구현·검증 기록

2026-11-09 로컬 검증:

- Java `check bootJar javadoc`: 단위 53개 + 실제 PostgreSQL 통합 379개, 총 432개 통과, 실패·오류·건너뜀 0.
- FE `npm test`: 28개 파일 237개 통과. `npm run build` 통과. 기존 목업 점군 번들 크기 경고는 별도 성능 개선 대상입니다.
- 실제 PostgreSQL 16 + Edge 브라우저: 기관 로그인 → 초대 발급 → 공개 등록 → 개인 로그인/대기 → 업무 경로 차단 → 본부 두 고사실 승인 → 상태 새로고침 → 두 번째 고사실 좌석 수정/저장 → 본부 대시보드 반영. 첫 고사실과 원본 책상 위치·크기·각도는 유지됨을 검증했습니다.
- API 검증: 코드 교체 후 이전 코드·JWT 401, 초대 폐기 후 기존 승인 회원 유지, 등록 해제 후 배정 제거와 JWT 401. 통합 테스트는 타기관/미배정, 누적 등록 상한, 동명이인, 코드 만료, 시험 종료, 진행 중 교시, 동시 승인, 일반 OPERATOR 토큰 우회 거부도 확인합니다.
- 모바일 390px 화면 가로 넘침 없음, 브라우저 실행 오류 0. 코드 발급 화면 증빙은 코드를 가린 뒤 저장했습니다.
- DB 참조 생성물: 20테이블·176컬럼, 생성기 `--check` 통과. 기존 V1~V4 수정 없음.

검증용 DB는 공유 개발·운영 DB와 분리한 일회성 로컬 컨테이너입니다. 이 결과가 공유 서버 배포나 실제 장비·GPU 분석 검증을 뜻하지는 않습니다. Jira/MR 및 배포 상태는 해당 이슈에서 따로 확인합니다.
