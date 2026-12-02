# 개발 서버 감독관 로그인

공유 개발 서버의 PostgreSQL 연동 테스트에 사용합니다. 운영의 AUTH-02와 담당자 자격 정책은 미정입니다. 배포 스크립트는 개발 Compose에만 `signull.dev-proctor.enabled=true`를 설정합니다. 기본값과 운영 Compose 값은 `false`입니다. 로컬 `dev` 프로필과는 별개이며 Flyway V1·V2와 로컬 seed를 수정하지 않습니다.

## 계정 발급

공유 개발 서버에 SSH로 접속한 뒤 저장소의 최신 검토된 `infra/provision-dev-proctors.sql`이 있는 디렉터리에서 실행합니다. 개발 Compose 이름과 경로를 모두 지정합니다.

```sh
umask 077
codes=$(mktemp "$HOME/signull-dev-proctors.XXXXXX")
if sudo -u gitlab-runner docker compose --project-directory /srv/signull/dev -p signull-dev \
  exec -T postgres psql -Xq --csv -U signull -d signull \
  < infra/provision-dev-proctors.sql > "$codes"; then
  printf '개인별 코드 파일 %s\n' "$codes"
else
  rm -f "$codes"
fi
```

- PostgreSQL에서 `pgcrypto`를 사용합니다. 확장 설치 권한이 없으면 트랜잭션 전체가 실패합니다.
- 전용 기관과 시험 1개, 1교시, 합성 데이터 세션 2개를 생성합니다. `테스트감독관01`부터 `테스트감독관06`까지 A실에, 07~12는 B실에 배정합니다.
- CSV의 열은 이름, 개인별 코드, 고사실 ID, 만료 시각입니다. 코드는 개인별로 전달하고 파일을 정리합니다. 배치 실행 출력이나 파일을 Git, GitLab 잡 로그, Jira에 올리지 않습니다.
- 코드는 7일간 유효합니다. 기존 `credential_hash`에는 BCrypt 해시와 만료 시각, 발급 버전만 저장합니다. 재실행은 같은 시험·고사실에 12명 코드를 재발급하고 이전 코드와 토큰을 폐기합니다. 기존 테스트 감독관의 배정은 위 기준으로 되돌립니다.
- 로그인은 `dev-proctor:` 자격과 이름만 확인하고 시험·기관 이름은 보지 않습니다. 개발 DB에서 테스트 시험 이름을 바꾸거나 감독관을 다른 시험으로 옮겨도 발급받은 코드가 그대로 통합니다. 다만 배정 고사실은 그 감독관 시험의 기관 소유여야 합니다(기존 배정 검사). provision 재실행은 `테스트감독관01~12` 이름과 원래 시험 이름을 기준으로 하므로 이름을 바꾼 계정은 재발급하지 않습니다.

## 개발자용 임시 가입

provision SQL을 한 번 실행한 서버에서는 개발자가 직접 테스트 감독관을 만들 수 있습니다. 화면은 FE `/dev/signup`이며 로그인·메인 화면 어디에도 링크가 없어 주소로만 들어갑니다. FE는 `VITE_SERVICE_API=true`일 때만 서버로 보냅니다.

`POST /api/v1/auth/dev/proctor/signup`에 `name`(1~60자), `room`(`A` 또는 `B`)을 보냅니다. 같은 `signull.dev-proctor.enabled=true`에서만 열리고 인증 없이 호출합니다. 성공하면 201과 `data.name`, `data.accessCode`(`XXXX-XXXX`), `data.roomId`, `data.expiresAt`를 반환하며 캐싱을 금지합니다. 코드는 이 응답에서 한 번만 보이고 DB에는 provision과 같은 형식(BCrypt 해시·7일 만료·발급 버전)으로 저장합니다.

| 상태 | 조건 |
| --- | --- |
| 201 | 테스트 시험에 감독관을 만들고 A실 또는 B실에 배정 |
| 400 | 이름 공백·60자 초과, room이 A/B가 아님 |
| 409 | `DEV_PROCTOR_NOT_PROVISIONED` provision 전, `DEV_PROCTOR_NAME_TAKEN` 같은 이름 있음, `DEV_PROCTOR_LIMIT` 테스트 시험 감독관 100명 도달 |
| 429 | 감독관 로그인과 같은 시도 제한 초과 |

- 가입한 감독관도 provision이 만든 테스트 기관·시험 안에만 생기며, 그 시험의 A·B실 외에는 접근할 수 없습니다. 운영 Compose는 이 경로가 꺼져 있습니다.
- 로그인은 이름으로 한 명을 찾으므로 이름이 겹치면 가입을 막습니다. provision 재실행은 `테스트감독관01~12`만 재발급하고 가입한 감독관은 건드리지 않습니다. 가입과 provision은 같은 advisory lock을 씁니다.
- 공유 개발 서버에서는 누구나 이 경로로 테스트 감독관을 만들 수 있습니다. 테스트 시험의 합성 데이터만 다루므로 허용했고, 실제 기관 데이터나 운영 담당자 인증(AUTH-02)과는 무관합니다.

## API 사용

`POST /api/v1/auth/dev/proctor/login` 요청에 `name`, `accessCode`를 보냅니다. 코드의 소문자와 가운데 하이픈은 허용합니다. 성공 응답은 `data.accessToken`을 반환하며 캐싱을 금지합니다.

| 상태 | 조건 |
| --- | --- |
| 200 | 유효한 이름과 코드, 배정된 테스트 감독관 |
| 400 | 입력 형식 오류 |
| 401 | 일치하는 자격 없음, 코드 만료·폐기, 개발 로그인 비활성 |
| 429 | 개발 감독관 로그인 시도 제한 초과 |

발급된 토큰을 `Authorization: Bearer <token>`으로 보내 `GET /api/v1/me`에서 `PROCTOR`, `examId`, `roomIds`를 확인합니다. `GET /api/v1/rooms/{roomId}`로 배정된 실 200, 다른 실 403을 확인합니다. 권한은 요청마다 현재 DB 배정을 따릅니다. JWT는 서버 설정 수명과 코드 만료 중 먼저 도래하는 시점까지만 유효합니다. 프론트 목업 로그인은 별도입니다.

토큰의 `principalType`은 `DEV_PROCTOR`로 구분합니다. 개발 전용 인증기가 서명과 발급 버전을 확인한 뒤 기존 `OPERATOR` 주체로 변환해 업무 권한을 검사합니다. 기존 버전으로 롤백해도 개발 전용 토큰은 사용할 수 없습니다.

감독관과 기관 로그인은 각각 별도로 시도 횟수를 집계합니다. 개발 서버의 Nginx 뒤에서는 감독관 요청이 프록시 IP 한도(기본 분당 20회)를 공유합니다. 한도에 도달하면 응답의 `Retry-After` 이후 다시 시도합니다.

## 시험을 교시 시작 전으로 되돌리기 (시험용)

같은 시험의 교시나 고사실 세션이 하나라도 시작·진행·종료 중이면 그 시험의 감독관은 배치·센서·구역을 저장할 수 없습니다(`/me`의 `permissions`에서 `PREPARATION_WRITE`가 빠짐). 개발 서버에서 다시 준비 과정을 시험하려면 `POST /api/v1/dev/exams/{examId}/reset-start`를 부릅니다 (S15P31B104-218).

- 개발 감독관 로그인과 같은 `signull.dev-proctor.enabled=true`에서만 열립니다. 운영 서버에서는 경로가 없습니다(403).
- 그 시험을 볼 수 있는 기관 계정이나 감독관이면 부를 수 있고, **시험의 모든 고사실**에 적용됩니다.
- `STARTING`·`RUNNING`·`STOPPING`·`ENDED` 세션을 `PREPARING`으로 돌리고 확정 구성(`config_snapshot`)과 시작·종료 시각을 지웁니다. 대기 중인 시작·종료 명령은 `SUPERSEDED`로 바꿉니다. 교시·시험 상태는 교시 제어와 같은 규칙으로 다시 계산합니다.
- 배치·센서 위치·탐지 사건 기록은 남습니다.
- 응답: `data.resetSessions` (되돌린 세션 수).

감독관 화면에서는 준비 화면(`/setup/*`)에 들어갈 때 이 상태를 확인해 진행 중인 교시를 알려 주고, 홈 교시 일정의 "진행 중" 표시 옆과 안내 화면에 "테스트: 시험 시작 전으로 되돌리기" 버튼을 둡니다. 본부 화면(대시보드·실시간 탐지)에도 고른 시험의 교시가 하나라도 시작됐거나 끝났으면 상단에 같은 버튼을 둡니다. 서버에 연결된 본부 화면은 `VITE_SERVICE_API=true`로 빌드하는 개발 서버에서만 켜집니다.

## 탐지 신호 지우기 (시험용)

실측 중에는 같은 송신원의 신호가 몇 분마다 다시 사건으로 쌓입니다. 화면을 한 번 비우고 다시 보려면 `DELETE /api/v1/dev/sessions/{sessionId}/events`를 부릅니다 (S15P31B104-218).

- 개발 감독관 로그인과 같은 `signull.dev-proctor.enabled=true`에서만 열립니다. 운영 서버에서는 경로가 없습니다(403).
- 그 세션을 볼 수 있는 기관 계정이나 배정 감독관이면 부를 수 있고, **그 세션(교시 × 고사실) 하나**에만 적용됩니다.
- 지우는 것: 그 세션의 `detection_event`와 거기 달린 `event_action`(본부·복도·감독관 확인, 전달, 현장 결과, 정정).
- 지우지 않는 것: 게이트웨이가 올린 원본 신호(`sensor_ingest_batch`·`sensor_ingest_message` — 분석 학습에 씁니다), 센서 장애 기록, 종료 보고서, 세션·교시 상태, 좌석 배치.
- **지운 사건은 되살릴 수 없습니다.** 교시가 끝난 뒤에 지우면 그 교시 보고서의 집계와 사건 목록이 어긋납니다.
- 응답: `data.deletedEvents`, `data.deletedActions`.

감독관 실시간 탐지 화면(`/live`)과 본부 고사실 화면(`/hq/live?room=…`) **맨 아래**에 "테스트: 이 고사실 신호 다 지우기" 버튼을 둡니다. 두 화면 모두 **지금 보이는 사건의 세션**을 지웁니다. 본부 고사실 화면은 끝난 교시의 사건도 함께 보여 주므로 세션이 여럿이면 하나씩 차례로 부릅니다. 보이는 사건이 없으면 버튼을 그리지 않습니다.

지금 교시 세션만 지우면 화면이 그대로 남습니다. 본부 화면은 시험의 모든 교시 사건을 읽는데, `activePeriod`가 고르는 "지금 교시"는 끝나지 않은 첫 교시라 사건이 쌓인 끝난 교시와 다를 수 있기 때문입니다.
