# 백엔드 개발 시작하기

> 2026-11-04 갱신: 준비 완료·실제 교시 제어의 현재 동작은 [MVP 정책](control-mvp-policy.md), [준비 API](session-preparation-api.md), [교시 API](period-control-api.md), [내부 계약](service-interface.md)을 우선합니다. 아래 초기 검증 단계의 미정/차단 설명과 구분합니다. 기준선 요청 자체는 계속 영속 접수만 제공하며, 인증된 증거가 있는 baseline GET은 VERIFIED를 구분합니다.
작업: [S15P31B104-93](https://ssafy.atlassian.net/browse/S15P31B104-93) · 담당: 강병구 · 상위 에픽: S15P31B104-40 · 리뷰 목표일: 2026-10-29.

## 구성과 범위

| 항목 | 구성 |
|---|---|
| 서비스 서버 | `backend/`, Java 21, Spring Boot 3.5.16, Gradle Wrapper 8.14.3 |
| 데이터 계층 | Spring Data JPA, PostgreSQL 16, Flyway. 스키마 생성은 Flyway만 담당합니다. |
| 로컬 메시징 | Mosquitto 2. MQTT 수집·판정은 추후 Python 분석 서버에서 구현합니다. |
| 초기 HTTP | `/actuator/health`, `/actuator/health/liveness`, `/actuator/health/readiness` |
| 테스트 | JUnit 5, Spring Boot Test, Testcontainers PostgreSQL 16 |

이후 S15P31B104-95에서 기관 로그인·JWT 검증·내 정보·범위 가드를 추가했습니다. 기관 인증과 환경변수는 [organization-auth.md](organization-auth.md), S15P31B104-182의 감독관 초대·승인·개인 코드 인증은 [exam-proctor-onboarding.md](exam-proctor-onboarding.md)를 확인합니다. 아래 초기 구축 기록을 현재 미구현 기능 목록으로 해석하지 않습니다. 미인증은 401, 인증 주체의 권한 거부는 403입니다. Spring Security의 자동 임시 사용자는 생성하지 않습니다.

`com.signull.service` 아래 기능별 패키지(예: `exam`, `event`, `sensor`)를 추가하고, 해당 기능의 controller/service/repository/dto를 함께 배치합니다. 아직 구현할 기능이 없는 빈 계층·엔티티는 만들지 않았습니다.

## 1. 로컬 DB·브로커 실행

Java 21과 Docker Desktop(실행 상태)이 필요합니다. 저장소 루트에서 실행합니다.

```powershell
docker compose -f infra/compose.local.yml up -d --wait
docker compose -f infra/compose.local.yml ps
```

| 서비스 | 호스트 주소 | 개발 전용 설정 |
|---|---|---|
| PostgreSQL | `localhost:5433/signull` | 사용자 `signull_dev`, 비밀번호 `signull_local_only` |
| MQTT | `localhost:1884` | 로컬 전용 익명 연결 |

다른 프로젝트와 충돌하면 `SIGNULL_DB_PORT` 또는 `SIGNULL_MQTT_PORT` 환경변수로 포트를 변경합니다. DB 포트를 바꾸면 앱의 `DB_URL`도 맞춰야 합니다. Docker 포트는 `127.0.0.1`에만 바인딩하므로 실물 센서는 이 로컬 브로커에 외부에서 접속할 수 없습니다. 실물·운영 접속은 S15P31B104-21에서 TLS·자격 증명·토픽 ACL을 별도 구성합니다.

## 2. 개발 서버 실행

```powershell
cd backend
.\gradlew.bat bootRun --args='--spring.profiles.active=dev'
```

macOS/Linux에서는 `./gradlew`를 사용합니다. IntelliJ는 `backend/build.gradle`을 Gradle 프로젝트로 열고 Gradle JVM과 Project SDK를 Java 21로 지정합니다. 실행 프로필에 `dev`를 명시합니다.

별도 터미널에서 확인합니다.

```powershell
Invoke-RestMethod http://localhost:8080/actuator/health
```

정상 응답은 `status: UP`이며 health group 목록이 함께 나올 수 있습니다. DB 접속 세부 정보는 공개하지 않습니다. liveness는 프로세스 상태, readiness는 Spring의 요청 수용 상태를 의미합니다. DB 연결 상태까지 보려면 전체 `/actuator/health`를 확인합니다. 브로커는 아직 서비스 서버의 readiness 의존성이 아닙니다.

공통 오류는 API 명세서의 `error: {code,message,details}`, `meta: {requestId,serverTime}` 형식입니다. 경로는 `error.details.path`에 넣고 응답 헤더 `X-Request-ID`와 본문의 requestId를 일치시킵니다. 잘못된 JSON/검증 실패는 400, DB 참조·유일성 충돌은 409, 예상하지 못한 오류는 500으로 반환하고 내부 예외 메시지를 응답에 넣지 않습니다. 프레임워크의 405·415 등 원래 오류 상태도 유지합니다. 업무별 오류 코드는 API 구현 시 추가합니다. Actuator health는 표준 Actuator 응답을 유지합니다.

## 3. 개발 데이터

`dev`에서만 Flyway의 `db/devmigration/R__development_seed.sql`을 추가 실행합니다. 기본 프로필은 `db/migration`만 실행합니다. 운영에서 `dev`를 활성화하거나 개발 데이터가 있는 볼륨을 재사용하지 않습니다.

| 데이터 | 내용 |
|---|---|
| 기관 | ID 1, `signull-dev`. 비밀번호 `signull-local-only`의 BCrypt 해시만 저장합니다. 로그인 API는 후속 구현입니다. |
| 시험 | ID 1, 개발용 모의시험, 2026-10-28 고정 예시, PREPARING |
| 교시·고사실 | 교시 2개 × 고사실 2개 = 세션 4개. 각 고사실에 가상 좌석 30개 |
| 담당자 | HQ 1명, HALLWAY 1명, PROCTOR 2명. 담당 고사실 배정 포함 |
| 센서 | C3 6개·C5 6개. 제1고사실에 각 4개 가상 배치, 나머지 4개 미배정 |

- UID `DEV-C3-01`~`06`, `DEV-C5-01`~`06`은 **실물 UID·접속 자격이 아닙니다**. 수령·설치 시 인증된 UID로 교체하고 노드 인증은 별도로 구성합니다.
- 센서는 모두 UNKNOWN, heartbeat/관측/서버 수신 시각은 NULL입니다. 배치의 `enabled=false`를 유지하고 실측 교정 후 활성화합니다.
- capabilities는 보드의 하드웨어 지원과 `validated` 실측 검증을 분리합니다. BLE·Wi-Fi 스니핑·LED는 검증 전 false입니다. 5GHz 하드웨어 지원은 C5만 true이며 C3에는 없습니다. 펌웨어·PCB·IDF 버전은 아직 NULL입니다.
- 세션은 SYNTHETIC/PREPARING이고 config_snapshot·baseline_json은 NULL입니다. 시험 중 데이터처럼 보이는 의심 사건·측정 이력은 넣지 않습니다.
- 고정 ID 재실행은 중복 삽입하지 않으며 기존 이름·배치 등을 덮어쓰지 않습니다. 시퀀스도 뒤로 되돌리지 않습니다. 기관·시험·교시·고사실·담당자·세션·배정·센서의 고정 ID가 다른 부모 관계에 속하면 쓰기 전에 전용 개발 DB 사용을 요구하며 중단합니다.
- 이 seed는 초기 개발 자료입니다. 운영 승인·인증·기관 범위 검사를 대신하지 않습니다.

확인 예시(저장소 루트에서 실행):

```powershell
docker compose -f infra/compose.local.yml exec postgres psql -U signull_dev -d signull -c 'SELECT node_uid,status,last_seen_at FROM sensor_node ORDER BY sensor_node_id;'
```

## 4. 테스트와 빌드

`backend/`에서 실행합니다.

```powershell
.\gradlew.bat test
.\gradlew.bat check bootJar
.\gradlew.bat javadoc
.\gradlew.bat check jacocoTestReport
```

- `test`: DB 없이 공통 오류 응답 단위 테스트를 실행합니다.
- `integrationTest`: Docker에 격리된 PostgreSQL 컨테이너를 띄워 스키마·seed·HTTP 기동을 검증합니다.
- `check`: 위 두 종류를 모두 실행합니다. Docker가 없으면 통합 테스트를 조용히 건너뛰지 않고 실패합니다.
- `bootJar`: `build/libs/signull-service-api-0.1.0-SNAPSHOT.jar`를 생성합니다.
- `javadoc`: UTF-8·DocLint를 유지하여 `build/docs/javadoc/`을 생성합니다. 생성물은 Git에서 제외합니다.
- `jacocoTestReport`: 앞서 실행한 단위·통합 테스트의 커버리지를 합쳐 `build/reports/jacoco/test/`(HTML·XML·CSV)에 만듭니다. 테스트를 직접 실행하지 않으므로 `check` 뒤에 붙여 씁니다. CI `backend-test`는 줄 커버리지를 파이프라인에 표시합니다.

통합 테스트의 스키마 초기화는 Testcontainers가 만든 임시 DB에만 적용합니다. 로컬 Compose 볼륨이나 운영 DB에는 연결하지 않습니다. `ddl-auto=validate`는 이후 엔티티 매핑 검증용이며 현재 엔티티가 없는 상태에서 119개 컬럼 검증을 대신하지 않습니다.

GitLab의 `ec2-shell` runner는 Jira115/MR32에서 Java21·Docker 기반 `backend-test`가 구성됐습니다. MR·develop·master에서 실제 PostgreSQL Testcontainers를 포함한 `clean check bootJar javadoc`을 실행합니다. Jira132의 호스트 환경 진단·실행 근거와 timeout/보관기간 등 조정 가능한 설정은 [백엔드 CI 운영 문서](backend-ci.md)를 참고합니다. JUnit/HTML 결과는 artifact로 남기며 Docker가 없을 때 H2나 건너뛰기로 대체하지 않습니다.

### Windows 소켓 기동 오류와 테스트 loopback

2026-10-29 Windows11/JDK21에서 `java.net.SocketException: Bad address: listen`과 JDBC `Bad address: connect`가 반복됐습니다. Spring/Gradle 없이 실행한 Python에서도 Winsock `10014`를 재현했고, 여러 임시 포트·SO_REUSEADDR 설정에서 발생했습니다. 단일 포트 충돌이나 특정 API 코드 문제로 한정할 수 없습니다. Windows 내부 커널/드라이버 중 어느 구성 요소가 원인인지는 미확정입니다.

IPv4/dual-stack wildcard에서는 실패했지만 순수 IPv6 loopback `::1`에서는 Python/Java 각각3000회 listen이 통과했습니다. 비교 실행에서 전체 PostgreSQL/HTTP 테스트가 통과하여 `build.gradle`의 **Windows Test 태스크에만** 다음 JVM 시작 속성을 적용합니다.

- `java.net.preferIPv6Addresses=true`: localhost에 IPv4/IPv6가 모두 있을 때 IPv6 연결을 우선합니다. JVM 시작 시 검사되는 속성입니다. [JDK21 공식 문서](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/net/doc-files/net-properties.html).
- `server.address=::1`: 임베디드 HTTP 테스트 서버를 IPv6 loopback에만 바인딩합니다.

기본 `check bootJar javadoc` 명령을 그대로 사용합니다. 테스트를 건너뛰거나 실패한 요청만 자동 재시도하지 않습니다. Windows에서 IPv6 loopback과 Docker의 localhost 게시 포트 접근이 가능해야 합니다. IPv4로만 게시하는 별도 원격 Docker 설정은 이 비교에서 검증하지 않았습니다.

Linux 테스트·`bootRun`·배포 JAR·운영 서버 설정에는 적용하지 않습니다. Windows 네트워크 어댑터·방화벽·Winsock 전역 설정도 변경하지 않았습니다. 이 변경은 Windows 테스트의 실패 경로를 제거하는 실행환경 대응이며 OS 자체 결함을 수리했다고 주장하지 않습니다. `preferIPv4Stack=true`만으로는 같은 오류가 재현됐으므로 이를 해결책으로 사용하지 않습니다.

## 5. Flyway 변경 규칙

- V1이 실행 가능한 원본입니다. [`db/erd.md`](db/erd.md)의 14개 테이블·119개 컬럼 기준입니다.
- 한 번 팀 DB에 적용된 V1은 수정하지 않습니다. 이후 `V2__...sql`, `V3__...sql`을 추가합니다.
- `clean`과 자동 baseline은 비활성화합니다. 기존 24개 테이블 DB에는 그대로 적용할 수 없습니다. 기존 DB 변환이 필요하면 별도 데이터 이관 계획을 세웁니다.
- 개발 seed는 별도 repeatable migration입니다. 새 버전 번호를 소비하지 않으며 이후 V2보다 높은 번호 때문에 마이그레이션 순서를 막지 않습니다.
- 개발·운영 모두 Flyway checksum 검증을 유지합니다. 실패를 `repair`로 숨기지 않습니다.
- `docs/db/schema.sql`과 `erdcloud-import.sql`은 참조용 생성 파일입니다. 앱과 별도로 DB에 실행하지 않습니다.

## 6. 다음 백엔드 작업과 남은 결정

| 순서 | 다음 작업 | 먼저 정할 사항 |
|---|---|---|
| 1 | 기관 로그인·시험 담당자 principal·범위 검사 | 담당자 개인 코드 인증 방식·폐기 정책은 미정. 기관/담당자 주체를 구분합니다. |
| 2 | 내부 사건 콜백 → 저장 → 사건 조회 | sourceEventId/revision 멱등성, 기존 현장 결과 보존, 내부 서버 인증 |
| 3 | 조치 기록·자원 version·실시간 갱신 | requestId 중복, 실제 확인자/기록자 분리, WS 구독 범위·재연결 REST 복구 |
| 4 | 센서 조회·생존 상태 | last_seen_at은 서버 수신 시각, observed_at은 실제 관측 시각. UNKNOWN과 관측 0건을 구분합니다. S15P31B104-24 연계 |
| 5 | 기준선·시작/종료 명령 | command 상태 조회/context API 경로, 영속 방식, ACK·부분 실패·시작/종료 순서 역전 처리 |

추가 command 테이블, 최소 센서 수, 교시 부분 시작, 위치 추정 성공 기준, 쉬는 시간 조작 정책은 미정입니다. 코드에 임의의 성공 조건을 넣지 않았습니다.

현재 `frontend/src/api/types.ts`에는 이전 역할(`proctor/hq_admin`), 숫자 ID, 이전 좌석/구역 필드가 있습니다. 새 모델은 기관 계정과 HQ/HALLWAY/PROCTOR 담당자를 구분하고 교시를 별도 관리하며 배치는 버전 있는 JSON snapshot을 사용합니다. 업무 API 구현 전 FE와 ID 직렬화·교시(기준선은 0교시가 아님)·좌표·상태·응답 필드를 합의해야 합니다. 이번 초기 구성에서 기존 FE mock 데이터를 일괄 변경하지 않았습니다.

## 종료

루트에서 `docker compose -f infra/compose.local.yml stop`으로 중지합니다. `down`도 기본적으로 DB 볼륨을 유지합니다. `down -v`는 데이터를 삭제하므로 일상 종료 명령으로 사용하지 않습니다.

## 2026-10-28 검증 기록

- `check bootJar`: 공통 오류 5개, 앱 기동/보안/운영 seed 격리 3개, PostgreSQL migration/seed 12개, **총 20개 통과·실패/오류/건너뜀 0개**.
- 개발 seed의 고정 ID 부모 관계 충돌 8가지는 수정 전 각각 실패를 확인하고 보호 로직 추가 후 통과했습니다.
- 실제 Compose DB·브로커 health, JAR dev 재기동, HTTP health 200·업무 경로 403·헤더/본문 요청 ID 일치를 확인했습니다. 기관 1·세션 4·센서 12·의심 사건 0건입니다.
- DB 참조 생성기 `--check`, `git diff --check`, 기존 GitLab-Mattermost relay 테스트가 통과했습니다. 생성기 검증에는 사용 가능한 별도 Python 3 인터프리터를 사용했습니다. Python이 Windows Store 별칭뿐인 환경에서는 실제 Python 3 경로로 실행해야 하며 서비스 기동·Gradle 테스트에는 Python이 필요하지 않습니다.
- `javadoc`: 성공, 오류 0개. Spring 관리 클래스 4개의 암묵적 기본 생성자에 대한 설명 누락 경고 4개가 남습니다. 경고를 숨기기 위해 DocLint를 끄거나 의미 없는 생성자를 추가하지 않았습니다.
- 최신 develop 반영 후 첫 강제 재검증에서는 `:test` 실행 기반이 `SocketException: Bad address: listen`으로 한 번 실패했습니다. 코드·설정을 바꾸지 않고 단독 test와 전체 `check bootJar javadoc --rerun-tasks --stacktrace`를 재실행해 통과했습니다. 원인은 미확정이며 재발하면 테스트 작업자·로컬 소켓 환경부터 확인합니다.
- 실제 센서 수신, Python 분석 연동, 업무 API·인증, FE 계약 전환, 원격 runner의 BE CI 실행·배포는 이번 로컬 초기 구성 검증에 포함되지 않습니다.
