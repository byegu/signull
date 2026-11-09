# 기관 로그인·역할별 권한 구현

작업: S15P31B104-95 · 상위 에픽 44 · 강병구 · High · 초기 5SP · 4주차 · 검토 목표 2026-10-30.
기준: API 명세 MVP v0.2 §3–4, AUTH-01/03 상세와 Flyway V1 당시 구현 기록입니다.

**2026-11-09 확장:** 사용자 승인으로 시험 초대·감독관 승인/배정·개인 코드 인증을 추가했습니다. 현재 감독관 인증은 [시험 초대·등록 계약](exam-proctor-onboarding.md)을 우선합니다. 아래의 ‘미정’은 당시 범위이며 신규 PROCTOR 경로에는 적용하지 않습니다. HQ/HALLWAY 담당자 자격과 교시 제한은 여전히 별도 정책입니다. `/me`의 `subjectId`는 기관/감독관 각각의 주체 ID이며 `organizationName`, `examName`, `enrollmentStatus`, `credentialExpiresAt`도 제공합니다. PENDING_PROCTOR는 승인 대기용 파생 역할로 업무 권한이 없습니다.

## 구현 API

| API | 접근 | 동작 |
|---|---|---|
| POST `/api/v1/auth/organization/login` | 공개 | 기관 loginId/password 확인 후 ORG accessToken 발급 |
| GET `/api/v1/me` | 검증된 Bearer JWT | DB의 현재 이름·역할·기관·시험·배정 범위·기능 권한 조회 |

기존 error/meta 형식을 유지하고 성공 응답은 data/meta로 감쌉니다. BIGINT는 문자열, 시각은 UTC입니다. 비밀번호·코드·해시를 응답에 포함하지 않으며 로그인·내 정보는 no-store입니다.

```json
{"loginId":"signull-dev","password":"signull-local-only"}
```

성공 예시(토큰은 응답에서만 확인합니다):

```json
{"data":{"accessToken":"<발급 토큰>","principal":{"type":"ORG","organizationId":"1"}},"meta":{"requestId":"<서버 UUID>","serverTime":"<UTC>"}}
```

기관 `/me`는 `name`, `role: ORG`, `organizationId`, `examId: null`, `roomIds: []`, `periodIds: []`, `permissions`를 반환합니다. 기관의 빈 범위 배열은 기관 소유권을 대체하는 허용 목록이 아닙니다. 기관 자원은 각 업무 가드에서 organization_id로 검사합니다. 담당자는 한 시험의 실제 배정 ID 목록을 받습니다. permissions는 기능 범위이며 자원별 가드를 생략할 수 있는 포괄 권한이 아닙니다.

## 미정인 담당자 인증 경계

- AUTH-02 `/auth/operator/login`은 구현하지 않습니다. name/accessCode, 공유 코드·개인 코드, 유효기간·폐기·재발급을 선택하지 않았습니다.
- 운영 담당자 토큰 발급과 seed credential_hash는 그대로 미정입니다. 공유 개발 서버의 테스트 전용 발급은 [개발용 감독관 로그인](dev-proctor-login.md)에서 분리해 관리합니다.
- 이미 명세에 있는 Bearer 전송 계층은 기관/담당자 주체를 구분할 수 있습니다. 서명이 검증된 OPERATOR 토큰도 역할·시험·배정을 DB에서 다시 읽습니다. 운영 담당자 자격 확인과 토큰 발급 경로는 미정입니다.
- 담당자 access_policy_json 또는 배정 validity_json의 비어 있지 않은 객체는 현재 해석 계약이 없으므로 무시하거나 추측하지 않고 거부합니다. `{}`인 배정만 명세의 시험 전체 범위로 취급합니다. 특정 교시 제한·폐기·인증 버전 형식은 다음 계약에서 확정해야 합니다.
- refresh/logout·회원가입·비밀번호 재설정·내부 SERVICE 인증은 이번 범위가 아닙니다. 내부 경로와 미구현 업무 API는 기본 거부합니다.

## 역할과 자원 가드

| 주체 | 기능 범위 | 자원·상태 제약 |
|---|---|---|
| ORG | 시험·담당자·고사실 관리, 준비, 교시 제어, 모니터링·사건·조치·보고서 | 기관 계정이 본부. 자신의 기관만. 내부 role은 ORG 유지 |
| HQ | 담당자 조회, 준비, 교시 제어, 모니터링·사건·조치·보고서 | 담당 시험 전체. 같은 기관의 다른 시험도 거부 |
| HALLWAY | 고사실 상세, 모니터링·사건·조치·보고서 | 현재 배정 고사실만. 고사실 목록·교시 제어·준비 관리 불가 |
| PROCTOR | 시험 조회와 배정 고사실 준비 | 세션/교시 PREPARING·READY 및 시험 준비 상태. 진행 중 준비 조작 거부 |

`AccessPolicy.requireOrganization/requireExam/requirePeriod/requireRoom/requireSession/requireEvent`를 업무 Service에서 호출합니다. 역할만 검사한 뒤 자원 ID를 신뢰하지 않습니다. 예:

```java
// 후속 사건 조회/변경 Service의 같은 트랜잭션 안에서 호출합니다.
accessPolicy.requireEvent(principal, eventId, Permission.EVENT_READ);
```

- principal과 role을 매번 DB에서 다시 읽으며 토큰의 role/roomIds/organizationId 주장을 권한 근거로 사용하지 않습니다.
- 세션의 교시→시험 소속기관과 고사실 소속기관을 둘 다 검사합니다. 잘못 연결된 FK 조합도 거부합니다.
- HQ의 고사실은 해당 시험의 세션 또는 담당자 배정으로 참여가 확인되어야 합니다.
- HALLWAY/PROCTOR 배정은 현재 operator_room, 배정한 기관, 고사실 소유기관, 미정 제한 여부를 함께 확인합니다.
- ROOM-01 목록은 `ROOM_LIST`(ORG/HQ/PROCTOR), ROOM-03 상세는 `ROOM_READ`(ORG/HQ/HALLWAY/PROCTOR)로 구분합니다. 목록 API 구현 시 DB 조회 자체를 기관·시험·현재 배정으로 필터링해야 하며 시험 가드만 통과한 전체 목록을 반환하면 안 됩니다.
- PROCTOR는 시험·교시·세션 상태가 어긋나도 진행 중 준비 제한을 우회하지 못합니다. `/me`의 준비 기능도 시험 진행 중에는 제거합니다.
- PROCTOR의 준비 쓰기는 대상 고사실/세션 배정을 확인해야 합니다. `requireExam/requirePeriod(PREPARATION_WRITE)`만으로 허용하지 않고 거부하며, `requireRoom/requireSession`을 사용해야 합니다.
- 자원 없음과 범위 밖은 동일하게 403으로 처리하여 존재 여부를 구분하지 않습니다.
- 이 가드는 상태 전이·명령 ACK·낙관적 잠금·동시 배정 취소와 업무 쓰기의 원자성까지 구현한 것은 아닙니다. 후속 업무 API는 같은 트랜잭션에서 가드와 상태 변경을 묶고 필요한 잠금/버전을 적용해야 합니다. WebSocket 재구독 권한도 후속 구현입니다.

## 토큰·비밀번호·제한 설정

서명/파싱은 Spring Security Resource Server와 Nimbus를 사용합니다. HS256을 고정하고 issuer·audience·exp·nbf·iat·sub·principalType을 검증합니다. 필수 시각 claim 누락과 만료 토큰은 거부합니다. 시각 유예는 현재 0이며 서버 시각 동기화가 필요합니다. PRIVATE JWT payload는 `sub`, `principalType`, 발급자·대상·시각·jti이며 운영 자격 방식과 분리합니다.

| 환경변수 | 적용 |
|---|---|
| AUTH_JWT_SECRET_BASE64 | 32바이트 이상 난수의 Base64. dev 외 필수, 키를 채우거나 패딩해 약한 키를 허용하지 않음 |
| AUTH_ACCESS_TOKEN_TTL | dev 외 필수. 예시 `PT15M`은 개발 기본값이며 운영 정책 확정이 아님 |
| AUTH_JWT_ISSUER | 기본 signull-service-api, 환경별 교체 가능 |
| AUTH_JWT_AUDIENCE | 기본 signull-web, 환경별 교체 가능 |
| AUTH_LOGIN_MAX_ATTEMPTS | 단일 서버 IP별 구간 내 시도 수, 초기 기본 20 |
| AUTH_LOGIN_WINDOW | 초기 기본 PT1M. 운영값은 배포 환경에서 조정 |

dev에서 서명키를 생략하면 **매 기동마다 임시 난수 키**를 생성합니다. 재기동 이전 토큰은 무효가 됩니다. 고정 개발키·운영키를 Git에 넣지 않습니다. 장비·분석 서버에 서명키를 배포하지 않습니다. 운영 토큰 수명·갱신·키 순환은 운영 정책으로 별도 검토해야 합니다.

비밀번호는 BCrypt 비교만 합니다. 계정 없음에도 dummy BCrypt 비교를 수행하고 같은 401 코드/문구를 반환합니다. UTF-8 기준 72바이트 초과 비밀번호는 400입니다. 로그인 입력·비밀번호 해시·토큰 DTO의 문자열 표현은 민감값을 가립니다.

로그인 시도 제한은 실제 연결 IP(request.remoteAddr) 기준이며 임의 X-Forwarded-For를 신뢰하지 않습니다. 한도 초과는 429/RATE_LIMITED와 Retry-After입니다. 캐시는 최대 10,000개 IP로 제한하고 가득 차면 만료분 정리 후 새로운 IP를 거부합니다. 다중 인스턴스 전역 제한·재기동 후 누적·분산 공격·신뢰 프록시 정책은 구현하지 않았습니다. 프록시 뒤에서는 모든 요청이 프록시 IP로 집계될 수 있으므로 인프라와 제한 위치·신뢰 설정을 결정해야 합니다.

## 로컬 실행·검증

기존 로컬 Compose를 실행한 뒤 `service-api/`에서 실행합니다.

```powershell
.\gradlew.bat check bootJar javadoc
.\gradlew.bat bootRun --args='--spring.profiles.active=dev'
```

dev seed 계정으로 로그인하여 받은 토큰을 `Authorization: Bearer` 헤더로 `/api/v1/me`에 보냅니다. 토큰을 로그·Jira·문서에 붙여넣지 않습니다. 쿠키·URL query로 인증 토큰을 전달하는 경로는 제공하지 않습니다.

테스트는 실제 PostgreSQL에서 로그인/역할·현재 DB 배정·타기관·타시험·잘못 연결된 부모·감독관 상태·미정 제한을 검증합니다. 정상 로그인 외에 같은 실패 응답·바이트 길이·필수 claim·만료·변조·발급자/대상·내부 경로 차단도 확인합니다. Testcontainers 데이터와 직접 서명한 담당자 fixture를 운영 자격으로 사용하지 않습니다.

2026-10-28 검증 결과: `check bootJar javadoc` 성공. 단위 10개와 PostgreSQL 통합 37개, 총 47개 모두 통과했으며 실패·오류·건너뜀은 없습니다. 추가 검토에서 발견한 복도 고사실 상세/목록 권한 구분, 감독관의 상위 자원 준비 가드 우회, HQ 범위 목록과 가드의 배정 기관 조건 불일치를 회귀 테스트로 재현한 뒤 수정했습니다. Javadoc은 `service-api/build/docs/javadoc/index.html`에 생성되며 기본 생성자 설명 경고 5개(기존 4개, JwtConfig 1개)가 남습니다. DocLint·UTF-8은 유지했습니다.

로컬 dev JAR/기존 PostgreSQL로 실제 HTTP를 확인했습니다: 기관 로그인 200 → `/me` 200/ORG, 내부 경로 403, 토큰 누락 401/Bearer challenge, 잘못된 비밀번호 401. 시연용 한도를 2회로 낮춘 서버에서 세 번째 로그인은 429/Retry-After였으며 임의 X-Forwarded-For로 제한을 우회하지 못했습니다. 테스트용 앱은 종료했습니다. Gradle 테스트 worker의 일시적 `Bad address: bind/listen`은 코드 변경 없이 재실행하면 해소됐고 원인은 확정하지 않았습니다. 최종 전체 검증은 성공했습니다.

현재 FE의 `/api/auth/login {name,code}`, 기존 user shape, mock 로그인은 이 계약과 다릅니다. 이번 변경은 FE를 임의로 담당자 인증 방식에 맞춰 수정하지 않습니다. 기관 로그인 UI를 연결할 때 `/api/v1/auth/organization/login`, data/meta 해제와 error.code, 문자열 ID를 맞춰야 합니다.

## 의존 MR·후속 순서

초기 구성 MR17이 미병합이라 base87e9380으로 작업을 분리했습니다. 인증 MR의 임시 target은 `feature/S15P31B104-93-backend-bootstrap`입니다. 이는 초기 구성 diff 중복을 피하기 위한 작업상 예외이며 팀의 기본 target은 develop입니다. MR17 병합 후 새 develop 기준으로 인증 변경만 재정렬하고 target을 develop으로 변경한 뒤 사람이 리뷰·병합해야 합니다. 자동 병합·배포하지 않습니다.

다음 순서는 담당자 자격 정책 확정 → 발급 경로 연결, 업무별 AccessPolicy 적용, 내부 사건 콜백 인증·멱등 저장·조회, 조치/실시간 권한입니다.

구현 참고: [Spring Security 6.5 JWT](https://docs.spring.io/spring-security/reference/6.5/servlet/oauth2/resource-server/jwt.html), [Password Storage](https://docs.spring.io/spring-security/reference/features/authentication/password-storage.html).
