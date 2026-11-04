# 기관 로그인·권한 구현 계획 (S15P31B104-95)

Goal: AUTH-01 기관 로그인과 AUTH-03 내 정보, ORG/HQ/HALLWAY/PROCTOR의 DB 범위 검증 기반을 구현합니다.
Spec: API 명세서 MVP v0.2 §3–4, AUTH-01/03 상세, docs/db/erd.md. Java21·Boot3.5·PostgreSQL·기존 error/meta 계약 유지. 실행은 executing-plans/TDD로 진행합니다.

## 범위·구조

- auth/: 기관 BCrypt 확인, JdbcClient 기반 기관/담당자 조회, JWT 발급·검증, principal, /me, 로그인 제한.
- access/: 역할별 Permission과 기관/시험/교시/고사실/세션/사건 범위 가드. DB 기준으로 현재 배정·역할을 조회합니다.
- common/: 성공 envelope, 도메인 오류와 Spring Security 401/403의 공통 오류 형식.
- 인증 검증은 Spring Security Resource Server/Nimbus를 사용하며 직접 JWT 파서를 만들지 않습니다.
- V1/seed 및 미정 담당자 인증 방식을 변경하지 않습니다. AUTH-02·코드·재발급·개발용 담당자 발급 API 없음.
- 만료/갱신 최종 정책은 미정. 운영 만료시간·서명키를 명시하도록 하고 dev에만 예시 만료시간/일회성 키를 사용합니다. refresh/logout은 이번에 구현하지 않습니다.
- 미정 nonempty 권한 JSON은 무시하지 않고 거부합니다. PROCTOR는 진행 중 준비 API를 사용할 수 없습니다.

## 작업과 검증

1. 실제 PostgreSQL HTTP 테스트를 먼저 작성: 로그인-/me, 같은 실패, 400, 토큰 위조/만료/issuer/audience/필수 claim, 미인증401·역할거부403·내부경로거부, 캐시/비밀값 노출 없음. 실패 확인 후 구현.
2. DB 범위 테스트: 타기관·타시험·타교시·미배정 고사실, HQ 전체시험/HALLWAY 배정/PROCTOR 준비 한정, 역할/배정 변경 반영, 비정상 부모 연결과 미정 JSON 거부. 실패 확인 후 가드 구현.
3. 환경변수·로컬 사용·API 예시·미정 정책·FE 구형 계약 차이 문서화. 한국어 Javadoc·전체 check/bootJar/javadoc, fresh reviewer 1회 후 중요한 문제 회귀 보완.

Review Focus: 클라이언트 역할 위조, 누락 exp 등 JWT 경계, 다른 기관 연결/권한 JSON 무시, 오래된 배정 캐시, 담당자 인증 우회 경로 또는 운영 기본 비밀키 생성.

## Git 인수

MR17(초기 구성)이 미병합이므로 base87e9380 의존 브랜치로 분리합니다. 임시 MR target은 93번 브랜치이며 MR17 병합 후 develop으로 재정렬합니다. 자동 병합·배포는 하지 않습니다.
