# 개발 인프라 세팅 기록

GitLab · Jira · Mattermost · Notion 연동. 2026-10-19 구축.

```
Jira       작업의 단일 진실 소스
  │ 이슈키(S15P31B104-123)를 브랜치·커밋·MR에 박음  ← 유일한 연결고리
  ▼
GitLab     코드 + 리뷰
  │ 웹훅
  ▼
중계기     EC2 relay.service (infra/gitlab-mm-relay)
  ├──▶ Mattermost #b104-알림   리뷰어 멘션 포함 알림
  └──▶ Jira 카드               MR 링크 코멘트 + 상태 전이

Notion     회의록 / 산출물 / 아키텍처 문서 (수동 링크)
```

| 구성 요소 | 위치 |
|---|---|
| 중계기 | `infra/gitlab-mm-relay/` → `https://k15b104.p.ssafy.io/gitlab-webhook` |
| commit-msg 훅 | `.githooks/commit-msg` |
| 초기 설정 스크립트 | `.githooks/setup.sh` |
| MR 템플릿 | `.gitlab/merge_request_templates/default.md` |
| 알림 채널 | Mattermost `#b104-알림` |

---

## 1. 브랜치 전략 (git flow)

| 브랜치 | 용도 | 분기 기준 | 머지 대상 |
|---|---|---|---|
| `master` | 배포 | - | - |
| `develop` | 통합 (**기본 브랜치**) | `master` | `master` |
| `feature/*` | 기능 개발 | `develop` | `develop` |
| `release/*` | 배포 준비 | `develop` | `master`, `develop` |
| `hotfix/*` | 긴급 수정 | `master` | `master`, `develop` |

`master`, `develop`은 보호 브랜치입니다. push `No one` / merge `Maintainers` / force push 금지.
MR로만 머지합니다.

**기본 브랜치를 `develop`으로 둔 이유:** MR 생성 시 타겟이 기본 브랜치로 자동 선택됩니다.
`master`가 기본이면 매번 드롭다운을 바꿔야 하고, 한 번 깜빡하면 검증 안 된 코드가
배포 브랜치로 바로 들어갑니다.

## 2. 네이밍

```
브랜치:  feature/S15P31B104-123-mqtt-publisher
커밋:    feat: MQTT 퍼블리셔 구현 (S15P31B104-123)
MR 제목: MQTT 퍼블리셔 구현 (S15P31B104-123)
```

타입: `feat` / `fix` / `refactor` / `docs` / `test` / `chore`
레포가 나뉘지 않으면 scope를 붙입니다 — `feat(fw):`, `feat(be):`, `feat(fe):`

GitLab과 Jira가 자동 연동되지 않으므로 **이슈키가 둘을 잇는 유일한 수단**입니다.

## 3. 로컬 설정 (클론 후 각자 1회)

```bash
sh .githooks/setup.sh
```

설정되는 것:

- `core.hooksPath=.githooks` — commit-msg 훅 활성화
- `push.default=current` — 현재 브랜치를 같은 이름으로 push
- `push.pushOption` — push 시 MR 자동 생성, 타겟 `develop`, 머지 후 source 브랜치 삭제
- `git feat` 별칭 — `git feat 123 mqtt` → `feature/S15P31B104-123-mqtt` 생성

작업 흐름:

```bash
git feat 123 mqtt-publisher      # develop 기준 브랜치 생성
git commit -m "feat: 재연결 로직"   # 훅이 끝에 (S15P31B104-123) 자동으로 붙임
git push                          # 업스트림 등록 + MR 자동 생성
```

### commit-msg 훅 동작

| 상황 | 결과 |
|---|---|
| 메시지 첫 줄에 이슈키 있음 | 통과 |
| 없고 브랜치명에 있음 | 제목 끝에 ` (S15P31B104-123)` 자동으로 붙음 |
| 둘 다 없음 | 거부 + 형식 안내 |
| `Merge` / `Revert` / `fixup!` | 통과 |

> `.git/hooks`는 커밋되지 않으므로 `setup.sh`를 안 돌리면 훅이 동작하지 않습니다.

## 4. 알림 파이프라인

GitLab 웹훅의 JSON과 Mattermost가 받는 `{"text": ...}`는 형식이 다릅니다.
GitLab 내장 Mattermost 통합은 메시지 형식이 고정이라 **@멘션을 넣을 수 없어서**,
중간에 변환하는 중계기를 뒀습니다.

### 나가는 메시지 2종

| 이벤트 | 내용 |
|---|---|
| MR 생성 / 재오픈 | 제목 + 링크, 브랜치, 작성자, **리뷰어 멘션** |
| MR 코멘트 (코드 리뷰) | 파일 경로, MR 링크, 리뷰 내용 인용(5줄), **MR 작성자 멘션** |

머지 시에도 한 줄 알림이 갑니다. push마다 오는 `update` 액션은 스팸이라 걸러집니다.

> **멘션 알림을 받으려면 `#b104-알림` 채널에 들어가 있어야 합니다.**

### 멘션 매핑

`index.js` 상단 `MM` 객체 — GitLab user id → Mattermost 사용자명.
맵에 없으면 메시지에 `(gitlab:12345)`로 찍히니, 그 숫자를 채우고 아래 "배포"대로 올립니다.

### 어디서 도는가

EC2(`k15b104.p.ssafy.io`)의 `relay.service`입니다. 2026-11-02에 Cloudflare Workers에서 옮겼습니다.

```
GitLab --https--> nginx :443 /gitlab-webhook --proxy--> relay.service 127.0.0.1:8787
```

중계기는 127.0.0.1에만 바인딩합니다. 바깥에서는 nginx를 거쳐야만 닿습니다.
`index.js`는 Workers 핸들러 그대로고 `server.js`가 Node용 어댑터입니다 —
Node 18+는 `fetch`·`Request`·`Response`·`btoa`가 전역이라 로직을 고치지 않았습니다.

| 항목 | 값 |
|---|---|
| GitLab 웹훅 URL | `https://k15b104.p.ssafy.io/gitlab-webhook` |
| Trigger | Merge request events, Comments, **Pipeline events** |
| Secret token | `/etc/gitlab-mm-relay.env`의 `SECRET`과 동일 |
| 코드 | `/opt/gitlab-mm-relay/` |
| 서비스 | `relay.service` (`DynamicUser`, `Restart=always`) |
| TLS | Let's Encrypt. certbot이 60일마다 자동 갱신 |
| `GITLAB_TOKEN` | 빌드 실패 시 잡 로그를 읽어 메시지에 요약을 붙입니다 |

비밀값은 `/etc/gitlab-mm-relay.env` (`root:root 0600`)에 있습니다. 레포에는 없습니다.
확인: `sudo sed 's/=.\+/=<설정됨>/' /etc/gitlab-mm-relay.env`

### 배포

```bash
scp -i K15B104T.pem infra/gitlab-mm-relay/{index.js,server.js} ubuntu@k15b104.p.ssafy.io:/tmp/
ssh -i K15B104T.pem ubuntu@k15b104.p.ssafy.io   'sudo cp /tmp/{index.js,server.js} /opt/gitlab-mm-relay/ && sudo systemctl restart relay'
```

로그는 `journalctl -u relay -f`. 중계기는 **실패할 때만** 로그를 남깁니다 —
`mattermost <상태코드>`가 보이면 웹훅이 폐기됐거나 채널이 지워진 겁니다.

> GitLab Integrations의 Mattermost notifications는 **꺼야 합니다.** 켜면 알림이 두 번 옵니다.

## 5. Jira 카드 동기화

MR이 열리면 Jira 카드에 코멘트가 달리고 상태가 전이됩니다.

```
🔀 MR 생성: MQTT 퍼블리셔
브랜치: feature/S15P31B104-123-mqtt → develop
작성자: 양해미
```

필요한 환경변수 (`/etc/gitlab-mm-relay.env`):

| 이름 | 값 |
|---|---|
| `JIRA_BASE` | `https://ssafy.atlassian.net` |
| `JIRA_EMAIL` | Jira 로그인 이메일 |
| `JIRA_TOKEN` | id.atlassian.com에서 발급 |
| `STATUS_IN_REVIEW` | 보드의 상태 이름 **그대로**. 이 보드는 `진행 중` |
| `STATUS_DONE` | 〃. 이 보드는 `완료` |
| `JIRA_PROJECT` | 카드를 만들 프로젝트 키. 비우면 카드를 만들지 않습니다 |
| `JIRA_ISSUETYPE` | 만들 카드의 타입. 비우면 `작업` |

상태 이름이 안 맞으면 코멘트만 달리고 전이는 조용히 건너뜁니다 —
틀린 상태로 카드를 옮기는 것보다 안 움직이는 게 낫다고 판단했습니다.
`STATUS_*`를 비워두면 자동 전이 없이 코멘트만 달립니다.

### 이슈키가 없는 MR (S15P31B104-151)

브랜치와 제목 어디에도 `S15P31B104-<번호>`가 없으면 중계기가 **카드를 새로 만들고**
그 번호를 MR 코멘트로 남깁니다. 원칙은 Jira를 먼저 만드는 것이지만, 키를 빠뜨린 MR이
추적 밖으로 새는 것보다는 낫다고 판단했습니다.

- MR을 **열 때만** 만듭니다. 머지 알림으로는 만들지 않습니다. 그 시점에는 이미 늦습니다.
- 웹훅이 다시 와도 카드가 두 장 생기지 않습니다. MR 코멘트의 `<!-- jira-auto-card -->`
  표시를 먼저 찾아보고, 있으면 건너뜁니다. 코멘트를 못 읽으면 만들지 않는 쪽을 고릅니다.
- `JIRA_PROJECT`를 비워두면 예전처럼 아무것도 만들지 않습니다.

Jira가 느리거나 죽어도 Mattermost 알림은 나갑니다 (`Promise.allSettled`).

## 6. 연동하지 않은 것 (의도적)

| 항목 | 이유 |
|---|---|
| Jira 개발(Development) 패널에 브랜치/커밋 표시 | GitLab **인스턴스 관리자** 권한 필요. 학생 계정으로 불가 |
| Jira DVCS accounts 연결 | Bitbucket / GitHub만 지원 |
| Development Information API 직접 호출 | Connect 앱 JWT 필요. API 토큰으로 안 됨 |
| Notion 자동 동기화 | 돌릴 서버가 없음. 회의록에 "결정사항 → Jira 링크" 수동으로 충분 |
| 코드 리뷰 코멘트를 Jira에 전달 | 카드가 리뷰 스레드로 도배됨. 리뷰는 Mattermost와 GitLab에서 |
| CI/CD 파이프라인 | 코드가 있어야 의미 있음. 나중에 |

**개발 패널은 포기하고 코멘트로 대체한 것**이 핵심 결정입니다.
다시 시도하지 마세요 — 권한 문제라 우회로가 없습니다.

## 7. 트러블슈팅

세팅하면서 실제로 막혔던 지점들.

**빈 레포에 처음 푸시한 브랜치가 기본 브랜치가 된다**
→ 자동으로 보호되어 force push·삭제가 전부 막힙니다.
Settings → Repository → Branch defaults에서 기본 브랜치를 옮긴 뒤에야 Unprotect가 됩니다.

**Windows 셸에서 한글이 `???`나 `�`로 깨진다**
→ 커맨드라인 인자나 PowerShell 문자열이 CP949로 인코딩되기 때문.
GitLab 웹훅은 UTF-8 JSON을 HTTP로 직접 보내므로 실제 동작에는 영향이 없습니다.
테스트할 때만 JSON을 파일로 저장해 `curl --data-binary @file`로 보내세요.

**셸 스크립트가 CRLF로 체크아웃되면 `bad interpreter`로 죽는다**
→ `.gitattributes`에서 `*.sh`, `.githooks/**`를 `eol=lf`로 고정해뒀습니다.

**GitLab 웹훅 Test는 Push events로 한다**
→ MR이 하나도 없는 프로젝트에서 Merge request events 테스트는 에러가 납니다.
Push events는 인증과 도달 여부만 깔끔하게 확인됩니다 (중계기가 무시하고 `ok`만 반환).

**Mattermost 알림이 안 온다**
→ `journalctl -u relay -n 50`. 아무 로그도 없으면 GitLab이 안 보낸 겁니다.
GitLab 쪽 전송 기록은 Settings → Webhooks → Edit → Recent events 에서 봅니다.
`401`이면 GitLab 웹훅의 Secret token과 `/etc/gitlab-mm-relay.env`의 `SECRET`이 다릅니다.

**`node test.js` 가 `skip server (소켓 listen 불가: EFAULT)` 를 찍는다**
→ 정상입니다. 일부 Windows 환경은 소켓 listen 이 막혀 있어 그 검사만 건너뜁니다.
중계기가 실제로 도는 Linux(CI·EC2)에서는 `ok server` 가 나옵니다.
같은 증상을 `build.gradle` 의 테스트 설정과 Vite 에서도 겪었습니다.

## 8. CI (EC2 러너)

러너: `ec2-shell` (shell executor), `k15b104.p.ssafy.io`. 스테이지는 `test` → `review` 입니다.

| 잡 | 하는 일 | 도는 때 |
|---|---|---|
| `worker-test` | GitLab 알림 중계기 단위 테스트 (`node test.js`) | MR, develop |
| `sensor-bridge-test` | 센서 중계기 단위 테스트 (`python3 -m venv` + `unittest`) | `infra/sensor-bridge/**` 가 바뀐 MR, develop, master |
| `backend-test` | `./gradlew --no-daemon check` — 단위 + Testcontainers 통합 테스트 | MR, develop |

"중계기" 가 둘입니다. `worker-test` 는 GitLab→Mattermost 알림 중계기(`infra/gitlab-mm-relay`),
`sensor-bridge-test` 는 센서 MQTT→REST 중계기(`infra/sensor-bridge`)입니다.

`sensor-bridge-test` 는 shell executor 라 **러너 호스트의 `python3` 를 씁니다.** `python3-venv` 가
없으면 `ensurepip` 단계에서 실패합니다. `python3 -m venv --help` 는 패키지가 없어도 통과하므로
확인은 실제 생성으로 합니다 (2026-11-13 설치 완료).

```bash
d=$(mktemp -d); python3 -m venv "$d/v" && echo 됨; rm -rf "$d"
# 안 되면: sudo apt-get install -y python3-venv
```
| `review` | `/mr-review` 자동 코드 리뷰 | MR (실패해도 머지를 막지 않음) |

`check` 는 `build.gradle` 에서 `integrationTest` 를 물고 있어 Testcontainers 가
러너의 Docker 소켓으로 실제 PostgreSQL 컨테이너를 띄웁니다. H2 로 대체하지 않습니다.
첫 실행은 Gradle 배포판·의존성·postgres 이미지를 받느라 오래 걸려 timeout 을 30분으로 뒀습니다
(받고 나면 `~/.gradle` 이 러너 홈에 남아 3~4분대).

테스트 리포트는 `artifacts.reports.junit` 으로 올라가 MR 화면에서 바로 보입니다.

### 러너를 다시 세팅해야 하면

```bash
sudo apt-get update
sudo apt-get install -y openjdk-21-jdk docker.io
sudo usermod -aG docker gitlab-runner   # Testcontainers 가 docker 소켓을 쓴다
sudo systemctl enable --now docker
sudo gitlab-runner restart              # 그룹 변경은 재시작해야 반영된다
```

확인: `sudo -u gitlab-runner docker ps` 가 에러 없이 나와야 합니다.

`apt` 가 락에 걸리면 `unattended-upgrades` 가 돌고 있는 겁니다.
`sudo fuser /var/lib/dpkg/lock-frontend` 가 빌 때까지 기다렸다가 다시 합니다.

### 자동 리뷰 인증

Claude Code 는 **구독 토큰**(`claude setup-token` → `CLAUDE_CODE_OAUTH_TOKEN`)으로 돌아갑니다.
API 크레딧을 쓰지 않습니다. `GITLAB_TOKEN` 은 코멘트 작성용이고 둘 다
Settings → CI/CD → Variables 에 masked 로 들어 있습니다.

워커에서 API 를 직접 호출하던 옛 자동 리뷰 코드는 커밋 `982a360` 에 남아 있습니다.

## 9. CD (EC2 배포)

git flow 그대로입니다. **`develop` 머지 → 개발 서버, `master` 머지 → 운영 서버.**

| | 주소 | API | 컨테이너 |
|---|---|---|---|
| 운영 | `https://k15b104.p.ssafy.io` | `127.0.0.1:8080` | `signull-prod-*` |
| 개발 | `https://k15b104.p.ssafy.io:8443` | `127.0.0.1:8081` | `signull-dev-*` |

두 환경이 같은 EC2 한 대에 뜹니다. 인증서가 `k15b104.p.ssafy.io` 한 장뿐이라
서브도메인을 못 써서 개발 서버는 **포트**로 나눴습니다.

MR 에서도 `deploy-dev` 를 버튼으로 돌릴 수 있습니다. 머지 전에 화면을 봐야 할 때 씁니다.

### 왜 scp 도 레지스트리도 없는가

러너가 **배포 대상 EC2 안에서** shell executor 로 돕니다. 그래서 배포가 그냥
로컬 파일 복사입니다. 러너는 이미 `docker` 그룹이라 **새로 준 sudo 권한이 없습니다.**

API 도 전용 이미지를 만들지 않습니다. `eclipse-temurin:21-jre` 에 러너가 빌드한
jar 를 바인드 마운트합니다. Dockerfile 도, 이미지 빌드 시간도, 레지스트리도 없습니다.

```
backend-test  ──jar(artifacts)──▶  deploy-dev / deploy-prod
                                     │
                                     ├─ npm ci && npm run build
                                     └─ infra/deploy.sh <env>
                                          jar  →  /srv/signull/<env>/app.jar
                                          dist →  /srv/signull/<env>/web/
                                          docker compose up -d
                                          /actuator/health 가 200 줄 때까지 대기
```

**배포 전에 `docker compose stop api` 를 먼저 합니다.** `up -d` 는 *설정*이 바뀌어야
컨테이너를 다시 만듭니다. jar 은 바인드 마운트라 파일만 바뀌고 설정은 그대로여서,
멈추지 않으면 새 jar 을 올려놓고도 옛 JVM 이 계속 돕니다. 헬스체크는 이걸 못 잡습니다 —
옛 코드도 200 을 주기 때문입니다. 그래서 `deploy.sh` 가 컨테이너 기동 시각과 jar 의
수정 시각을 비교해서, 컨테이너가 더 오래됐으면 잡을 실패시킵니다.

**헬스체크도 핵심입니다.** `docker compose up` 은 컨테이너가 떴다는 것만 알려주고,
앱이 부팅에 실패해도 성공을 돌려줍니다. 2분 안에 `/actuator/health` 가 200 을
주지 않으면 `deploy.sh` 가 컨테이너 로그를 찍고 잡을 실패시킵니다.

### 서버 1회 설정

이미 되어 있습니다. 서버를 새로 받으면 이것만 하면 됩니다.

```bash
sudo apt-get install -y docker-compose-v2

# 러너가 sudo 없이 쓰도록 소유권을 넘긴다
for e in dev prod; do
  sudo install -d -o gitlab-runner -g gitlab-runner -m 755 /srv/signull/$e/web
done

# 포트·비밀값. 레포에는 없다. 운영과 개발의 값을 다르게 둔다.
sudo tee /srv/signull/dev/.env <<'ENV'
COMPOSE_PROJECT_NAME=signull-dev
API_PORT=8081
DB_PASSWORD=<openssl rand -hex 24>
AUTH_JWT_SECRET_BASE64=<openssl rand -base64 48>
AUTH_JWT_ISSUER=signull-service-api
AUTH_JWT_AUDIENCE=signull-web
AUTH_ACCESS_TOKEN_TTL=PT15M
ENV
sudo chown gitlab-runner:gitlab-runner /srv/signull/dev/.env
sudo chmod 600 /srv/signull/dev/.env
# prod 도 같은 방식, API_PORT=8080

# nginx. infra/nginx/signull.conf 가 원본이다.
scp -i K15B104T.pem infra/nginx/signull.conf ubuntu@k15b104.p.ssafy.io:/tmp/
sudo cp /tmp/signull.conf /etc/nginx/sites-available/signull

# GPU 장비 주소. 개인 장비 주소라 저장소에 없고 서버에만 둔다.
# 주소는 GPU 장비에서 `tailscale ip -4` 로 본다. 이 파일이 없으면
# signull.conf 의 기본값(127.0.0.1)이 남아서 /layout/ 이 502 가 난다.
echo 'set $layout_host 100.x.y.z:8100;' | sudo tee /etc/nginx/signull-layout-host.conf
sudo mv /etc/nginx/sites-enabled/default /etc/nginx/default.disabled-by-cd
sudo ln -sfn /etc/nginx/sites-available/signull /etc/nginx/sites-enabled/signull
sudo nginx -t && sudo systemctl reload nginx

sudo ufw allow 8443/tcp   # AWS 보안그룹에서도 8443 을 열어야 한다
```

> `sites-enabled/default` 를 내리는 이유: 거기 있던 443 블록이 `default_server` 를
> 잡고 있어서 그대로 두면 `signull` 과 충돌합니다. `/gitlab-webhook` 은
> `signull.conf` 안으로 그대로 옮겼습니다. 원본은 `default.disabled-by-cd` 에 있습니다.

### 운영 첫 배포 뒤에 해야 하는 것 (기관 계정 만들기)

**운영 DB 에는 기관 계정이 하나도 없습니다.** 개발 seed(`R__development_seed.sql`)는
`dev` 프로필에서만 돌고, 운영 스키마 `V1` 에는 `INSERT` 가 없습니다. 가입 API 도
없습니다. `SecurityConfig` 가 여는 공개 경로는 `POST /api/v1/auth/organization/login`
하나뿐이고 나머지는 전부 인증이 필요합니다.

그래서 **첫 기관은 사람이 손으로 넣습니다.** 배포가 초록이어도 이걸 안 하면 아무도
로그인할 수 없습니다. `/actuator/health` 는 200 을 주므로 헬스체크로는 안 잡힙니다.

비밀번호를 정하고 해시를 만듭니다. 비밀번호는 bcrypt 한계 때문에 **72자 이하**입니다.

```bash
sudo docker run --rm httpd:2.4-alpine htpasswd -nbBC 10 x '여기에-비밀번호' | cut -d: -f2
```

`$2y$10$...` 로 시작하는 60자가 나옵니다. Spring 의 `BCryptPasswordEncoder` 가 받는
형식입니다. **이 해시도 비밀번호도 저장소에 넣지 않습니다.**

그 해시로 기관을 하나 넣습니다.

```bash
cd /srv/signull/prod
sudo -u gitlab-runner docker compose exec -T postgres   psql -U signull -d signull -c "INSERT INTO organization(name,login_id,password_hash) VALUES ('기관 이름','로그인아이디','위에서-나온-해시');"
```

로그인이 되는지 확인합니다. 토큰이 들어 있는 JSON 이 오면 끝입니다.

```bash
curl -s -X POST https://k15b104.p.ssafy.io/api/v1/auth/organization/login   -H 'Content-Type: application/json'   -d '{"loginId":"로그인아이디","password":"정한-비밀번호"}'
```

| 응답 | 뜻 |
|---|---|
| 토큰이 든 JSON | 정상입니다 |
| `401` | 아이디나 비밀번호가 틀렸습니다. 해시를 다시 만들어 `UPDATE` 하세요 |
| `429` | 로그인 시도 제한(`LoginRateLimitFilter`)에 걸렸습니다. 잠시 뒤 다시 합니다 |
| `500` | 컨테이너 로그를 봅니다. `docker compose logs --tail=80 api` |

공유 개발 환경(`:8443`)도 로컬 `dev` Spring 프로필을 사용하지 않습니다. 로컬 seed의
`signull-dev` 계정은 로컬 실행에만 적용됩니다. 공유 개발 기관 계정은 인프라 담당자에게
개별 확인합니다. 개발용 감독관 계정 발급은 [별도 절차](dev-proctor-login.md)를 따릅니다.

### 상태 보기 · 롤백

```bash
cd /srv/signull/dev && docker compose ps
docker compose logs -f api
```

롤백은 **되돌릴 커밋을 머지하는 것**입니다. 파이프라인이 다시 돌면서 배포합니다.
급하면 직전 jar 로 손으로 되돌릴 수 있지만, 그러면 서버와 `develop` 이 어긋나므로
반드시 뒤에 되돌림 MR 을 올립니다.

```bash
cd /srv/signull/dev
docker compose stop api
cp app.jar.prev app.jar     # 배포 때마다 직전 jar 이 여기 남습니다
docker compose up -d
```

#### 배포가 실패하면 스크립트가 알아서 되돌립니다

`deploy.sh` 는 새 jar 을 넣기 전에 컨테이너를 멈춥니다. 그래서 새 jar 이 못 뜨면
서비스가 내려간 채로 끝납니다. 이걸 막으려고 헬스체크가 실패하면 `app.jar.prev` 로
되돌리고 다시 띄웁니다. **되돌려도 파이프라인은 실패로 끝납니다.** 초록으로 끝내면
아무도 안 보기 때문입니다.

**스키마는 되돌아가지 않습니다.** Flyway 가 이미 새 migration 을 적용했다면 옛 jar 은
`ddl-auto: validate` 에서 멈춰 이것도 못 뜹니다. 그때는 사람이 직접 봐야 합니다.
로그에 "직전 jar 으로도 못 떴습니다"가 찍힙니다.

배포 잡에는 `resource_group` 이 붙어 있어 같은 환경의 배포가 동시에 돌지 않습니다.
러너가 EC2 한 대뿐이라, 겹치면 jar 교체와 재시작이 섞여서 어느 쪽이 올라갔는지
알 수 없게 됩니다.

### 아직 없는 것

- **`master` 는 초기 커밋 이후 손댄 적이 없습니다.** 운영 배포가 의미를 가지려면
  `develop` → `master` 릴리스 MR 을 한 번 올려야 합니다.
- **운영 배포 경로는 아직 한 번도 돈 적이 없습니다.** 같은 `deploy.sh` 가 개발에서
  도는 것만 근거입니다. 첫 머지 때는 파이프라인을 보고 있어야 합니다.
- 헬스체크가 `/actuator/health` 뿐이라 **DB 가 비어 있어도 초록입니다.** 위의 기관
  계정 절차를 안 하면 배포는 성공인데 아무도 못 들어옵니다.
- WebSocket 경로는 nginx 에 없습니다. 서버에 엔드포인트가 생길 때 넣습니다.
- 무중단 배포가 아닙니다. 재시작하는 동안 수십 초 끊깁니다. 감독관 한 명이
  보는 화면이라 지금은 받아들입니다.

## 10. 고사실 분석 서버 연결 (`/layout/`)

`ai/layout-api` 는 SAM 3 와 MapAnything 을 씁니다. **EC2(t3.xlarge)에는 GPU 가 없습니다.**
CPU 로는 사진 한 장에 약 1분이고 영상은 사실상 못 돌립니다. 그래서 분석은 GPU 가 있는
장비가 하고, EC2 는 **넘기기만** 합니다.

```
브라우저 ──https──▶ EC2 nginx ──┬─ /              정적 파일
                                ├─ /api/          Spring
                                └─ /layout/ ─테일넷─▶ GPU 장비 :8100
```

브라우저가 보는 주소는 이 도메인 하나뿐입니다. 그래서 **CORS 도, 혼합 콘텐츠도,
보는 사람 PC 에 VPN 을 까는 일도 없습니다.** `LAYOUT_CORS_ORIGINS` 도 필요 없습니다.

`https` 화면에서 `http://127.0.0.1:8100` 을 직접 부르면 브라우저가 막습니다. 막지
않더라도 그건 **보는 사람의 PC** 를 부르는 것이라 틀립니다.

### 현재 구성 (Tailscale)

| 노드 | 무엇 |
|---|---|
| `signull-gpu` | 분석 장비 (RTX 4070 Laptop 8GB) |
| `signull-ec2` | 배포 서버 |

**테일넷 주소는 이 문서에 적지 않습니다.** 개인 장비 주소라 저장소에 넣지 않습니다.
주소는 각 장비에서 `tailscale ip -4` 로 봅니다. `sudo tailscale status` 를 쓰면
테일넷 전체가 한 번에 보입니다.

주소를 두는 곳은 두 군데뿐입니다.

| 어디 | 무엇 | 누가 씁니다 |
|---|---|---|
| EC2 의 `/etc/nginx/signull-layout-host.conf` | `set $layout_host 100.x.y.z:8100;` | nginx 의 `/layout/` |
| 저장소 루트 `.env` 의 `LAYOUT_HOST` | `100.x.y.z` | `infra/layout-api-task.ps1` |

둘 다 커밋되지 않습니다. **장비를 바꾸면 이 두 곳만 고칩니다.**

### GPU 장비 쪽 설치

Python 3.12 가 필요합니다. **3.10 으로는 안 됩니다** — `numpy 2.5` 가 `>=3.12` 입니다.

```powershell
python -m venv .venv
# 드라이버의 CUDA 버전에 맞춰 torch 를 먼저 넣습니다 (nvidia-smi 로 확인)
.\.venv\Scripts\python -m pip install torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cu130
.\.venv\Scripts\python -m pip install -r requirements.txt
$env:HF_TOKEN = "hf_..."   # facebook/sam3 는 gated: manual. 승인된 계정의 토큰이어야 합니다
.\.venv\Scripts\python fetch_sam3.py          # 3.4 GB
# 영상 등록을 쓸 때만. --no-deps 가 아니면 opencv-python-headless 가 OpenCV 5 를 덮어씁니다
.\.venv\Scripts\python -m pip install --no-deps "git+https://github.com/facebookresearch/map-anything" uniception==0.1.7
.\.venv\Scripts\python -m pip install einops hydra-core omegaconf jaxtyping natsort python-box timm torchmetrics trimesh plyfile
```

### 서버 띄우기

**테일넷 주소에 바인딩합니다.** `127.0.0.1` 이면 EC2 가 못 보고, `0.0.0.0` 이면
같은 공유기/와이파이의 아무나 8100 을 두드릴 수 있습니다.

```powershell
.\.venv\Scripts\python -m uvicorn server:app --host <이 장비의 테일넷 주소> --port 8100
```

로그인하면 자동으로 뜨게 하려면 저장소 루트에서 아래를 한 번 실행합니다.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File infra\layout-api-task.ps1
```

작업 스케줄러에 `Signull layout-api` 로 등록됩니다. 배터리로도 돌고, 죽으면 1분
간격으로 3번 다시 띄웁니다. 확인·중지·삭제는 `taskschd.msc` 에서 합니다.

**로그인 1분 뒤에 뜹니다.** 로그인 직후에는 Tailscale 이 아직 주소를 안 붙여서,
그때 띄우면 uvicorn 이 `WinError 10014` 로 죽습니다. 트리거에 지연을 넣은 이유입니다.

작업이 실패하면 콘솔에 아무것도 안 남으므로 로그를 봅니다.

```powershell
Get-ScheduledTaskInfo 'Signull layout-api' | Select-Object LastRunTime, LastTaskResult
Get-Content ai\layout-api\out\layout-api.log -Tail 20
```

| 로그에 보이는 것 | 뜻 |
|---|---|
| `WinError 10014` | 바인딩 실패. `tailscale ip -4` 로 주소가 살아 있는지 봅니다 |
| `Address already in use` | 이미 떠 있습니다 |
| `Application startup complete` 뒤 조용 | 정상입니다 |

### 확인

```bash
curl -o /dev/null -w "%{http_code}
" https://k15b104.p.ssafy.io:8443/layout/docs
```

| 응답 | 뜻 |
|---|---|
| `200` | 정상 |
| `504` (5초쯤 걸림) | GPU 장비가 꺼졌거나 layout-api 가 안 떠 있습니다 |
| `404` | nginx 에 `/layout/` 이 없습니다 |
| 화면에 "분석 서버 주소가 설정되지 않았어요" | 빌드에 `VITE_LAYOUT_API` 가 안 들어갔습니다 |

테일넷 주소는 **거부가 아니라 무응답**이라 연결 실패가 504 로 옵니다. 502 가 아닙니다.
`proxy_connect_timeout 5s` 를 둬서 사용자가 1분을 기다리지 않게 했습니다.

테일넷 자체는 EC2 에서 확인합니다.

```bash
sudo tailscale status
sudo tailscale ping <GPU 장비 테일넷 주소>
```

### 접근 제한 (ACL)

EC2 는 인터넷에 열려 있고 CI 가 Bash 를 제한 없이 돌립니다. EC2 가 뚫렸을 때
개인 장비 전체가 테일넷으로 노출되지 않도록, 관리 콘솔의 정책 파일에서 EC2 가
GPU 장비의 **8100 하나만** 보게 묶어 두었습니다.

```json
"grants": [
  { "src": ["<EC2 주소>"],     "dst": ["<GPU 장비 주소>"], "ip": ["tcp:8100"] },
  { "src": ["<GPU 장비 주소>"], "dst": ["*"],              "ip": ["*"]        }
]
```

두 번째 규칙은 GPU 장비에서 테일넷으로 나가는 길입니다. Tailscale 은 적지 않은
것을 전부 막으므로, 이게 없으면 GPU 장비가 EC2 로 SSH 도 못 합니다.

장비를 바꾸면 **세 곳**을 같이 고칩니다. 정책 파일의 이 규칙 두 줄, EC2 의
`/etc/nginx/signull-layout-host.conf`, 그리고 저장소 루트 `.env` 의 `LAYOUT_HOST`
입니다. 정책 파일은 https://login.tailscale.com/admin/acls 에서 봅니다.

EC2 에서 확인합니다. 8100 만 열려 있어야 합니다.

```sh
gpu=$(sudo tailscale status | awk '/signull-gpu/ {print $1}')
for p in 8100 3389 445 22; do nc -z "$gpu" $p && echo "$p 열림" || echo "$p 막힘"; done
```

### 아직 안 된 것 · 알아둘 것

- **GPU 장비가 꺼지면 이 기능이 죽습니다.** 단일 장애점입니다. 시연 전에 절전과
  화면보호기를 끕니다.
- 테일넷이 **DERP 중계**(도쿄, 약 67ms)를 탑니다. 직결이 아닙니다. 영상 프레임
  수십 MB 를 올릴 때 느리면 EC2 에 **UDP 41641** 을 열어 직결로 바꿉니다.
- `facebook/sam3` 는 `gated: manual` 입니다. 사람이 승인해야 하므로 미리 신청하거나
  이미 받은 PC 의 `ai/layout-api/models/sam3` 를 복사합니다.
  (`facebook/map-anything-apache` 는 게이팅 없음 · Apache-2.0)
- VRAM 8GB 에서는 SAM 3(3.1GB)와 MapAnything(5.5~6.2GB)이 동시에 안 올라갑니다.
  `LAYOUT_VIDEO_OFFLOAD=auto` 가 16GB 미만을 보고 쓸 때만 올렸다 내립니다.

## 11. MQTT 브로커

센서 게이트웨이(현장 노트북)가 관측값을 올리는 브로커입니다(S15P31B104-204).
**개발 서버에만 뜹니다.** 설정 파일 설명·계정 규칙은 [`infra/mosquitto/README.md`](../infra/mosquitto/README.md).

> 제안·팀 확인 필요. 토픽·페이로드는 계약 초안(S15P31B104-108)을 따르고, 브로커에서
> 받은 것을 Spring으로 넘기는 중계기(`sensor-bridge`)는 별도 작업입니다.

```
게이트웨이 ──TLS 8883──▶ mosquitto (signull-dev-mosquitto) ◀──1883(내부망)── sensor-bridge ──REST──▶ api
```

| 항목 | 값 |
|---|---|
| 외부 포트 | `8883` (TLS, `k15b104.p.ssafy.io` 인증서). 평문 1883은 호스트로 열지 않음 |
| 인증 | 게이트웨이별 사용자·비밀번호. 익명 거부. 현장 노트북 계정은 서비스 API가 자동 발급(dynamic security 플러그인, S15P31B104-207) |
| 토픽 ACL | 게이트웨이는 `signull/+/v1/gw/<자기 이름>/up`·`status` 발행만, `sensor-bridge`는 구독만 |
| 켜고 끄기 | Compose profile `mqtt`. `deploy.sh`가 정합니다 |

### deploy.sh 동작

| 환경 | 비밀번호 파일 있음 | 없음 |
|---|---|---|
| dev | 브로커 기동. `mosquitto.server.conf`가 직전 배포본과 다르면(처음이면) 재시작, 같으면 계정·ACL 다시 읽기(HUP) | **경고만** 찍고 브로커 없이 배포 계속 |
| prod | 기본 끔. `.env`에 `MQTT_ENABLED=true`가 있을 때만 기동 | `MQTT_ENABLED=true`면 배포 실패, 아니면 끔 |

- `deploy.sh`가 `COMPOSE_PROFILES`를 직접 정하므로 `.env`의 `COMPOSE_PROFILES`는 무시됩니다.
- 브로커를 끄는 배포에서는 남아 있던 브로커 컨테이너를 치웁니다. 데이터 볼륨은 남깁니다.
- 브로커가 안 떠도 API 배포는 실패시키지 않고 경고와 로그만 찍습니다.
- `infra/mosquitto/mosquitto.server.conf`·`acl.server`는 배포 때마다 `/srv/signull/<env>/mosquitto/`로
  복사됩니다. 복사 전에 `mosquitto.server.conf`를 직전 배포본과 비교(`cmp`)해서 바뀌었으면
  `docker compose restart mosquitto`(플러그인·리스너·TLS 반영, 게이트웨이 연결이 잠깐 끊김),
  같으면 HUP(ACL·비밀번호 파일만 다시 읽음, 연결 유지)을 합니다. 재시작이 실패해도 경고만 찍습니다.
- dev와 prod가 같은 EC2라 둘 다 켜면 8883이 겹칩니다. prod를 켤 일이 생기면 prod `.env`에
  `MQTT_TLS_PORT`를 다른 값으로 둡니다.

### 서버 1회 설정 (사람 작업)

1. **8883 접근 제한을 겁니다.** `ufw` 로는 안 됩니다 — 아래 "8883 접근 제한" 절을 그대로 따릅니다.
2. **비밀번호 파일을 만듭니다.** 레포에는 없고 서버에만 둡니다.

   ```sh
   sudo install -d -o gitlab-runner -g gitlab-runner -m 755 /srv/signull/dev/mqtt
   # 중계기 계정(이름 고정). 비밀번호는 프롬프트로 입력합니다.
   sudo docker run --rm -it -v /srv/signull/dev/mqtt:/p eclipse-mosquitto:2 \
     mosquitto_passwd -c /p/passwd sensor-bridge
   sudo chown 1883:1883 /srv/signull/dev/mqtt/passwd
   sudo chmod 600 /srv/signull/dev/mqtt/passwd
   ```

   다른 경로에 두려면 `/srv/signull/dev/.env`에 `MQTT_PASSWD_FILE=<절대 경로>`를 적습니다
   (따옴표 없이). 기본값은 `/srv/signull/dev/mqtt/passwd`입니다.
3. **TLS 키를 복사합니다.** 조건부가 아니라 **반드시 해야 합니다.** 이 EC2 의 Let's Encrypt
   키는 다음과 같아서, 컨테이너 안 uid 1883 이 읽을 수 없습니다.

   | 경로 | 소유·권한 | 브로커가 읽나 |
   |---|---|---|
   | `/etc/letsencrypt/live`, `archive` | `root:root 700` | 디렉터리는 호스트 root 가 마운트하므로 통과 |
   | `fullchain1.pem` | `root:root 644` | **읽힘** — `MQTT_TLS_CERT` 는 기본값 그대로 둡니다 |
   | `privkey1.pem` | `root:root 600` | **못 읽음** — 복사해야 합니다 |

   ```sh
   sudo install -o 1883 -g 1883 -m 600      /etc/letsencrypt/live/k15b104.p.ssafy.io/privkey.pem      /srv/signull/dev/mqtt/privkey.pem
   # .env 에 경로를 알립니다 (MQTT_TLS_CERT 는 건드리지 않습니다)
   #   MQTT_TLS_KEY=/srv/signull/dev/mqtt/privkey.pem
   ```

   갱신되면 복사본이 낡으므로 certbot deploy hook 으로 자동화합니다. 저장소에는 두지 않고
   서버에만 둡니다 (`/etc/letsencrypt/renewal-hooks/deploy/signull-mqtt-key.sh`, 755 root).

   ```sh
   #!/bin/sh
   set -e
   [ "$RENEWED_LINEAGE" = "/etc/letsencrypt/live/k15b104.p.ssafy.io" ] || exit 0
   for env in dev prod; do
     d=/srv/signull/$env/mqtt
     [ -d "$d" ] || continue
     install -o 1883 -g 1883 -m 600 "$RENEWED_LINEAGE/privkey.pem" "$d/privkey.pem"
     (cd /srv/signull/$env && docker compose restart mosquitto) 2>/dev/null || true
   done
   ```

   이 인증서는 2026-11-02 발급이라 **갱신은 12월 말**입니다. 훅은 그때 처음 불립니다.
   확인은 `sudo journalctl -u certbot --since "1 day ago"`.
4. 다음 dev 배포(또는 `deploy-dev` 수동 실행) 뒤 확인합니다.

   ```sh
   cd /srv/signull/dev && docker compose ps mosquitto && docker compose logs --tail=30 mosquitto
   ```

### 8883 접근 제한 (ufw 가 아니라 DOCKER-USER)

**`ufw` 규칙은 이 포트에 적용되지 않습니다.** Docker 가 `ports:` 로 포트를 열 때 `nat` 테이블에
DNAT 를 직접 넣고, 그 트래픽은 호스트 INPUT 이 아니라 FORWARD 로 흐릅니다. ufw 가 만드는
`ufw-user-input` 은 INPUT 만 봅니다.

```
게이트웨이 ─▶ EC2:8883
               ├─ nat/PREROUTING → DOCKER 체인 DNAT → 172.18.0.x:8883   ← 실제 경로
               └─ ufw-user-input                                        ← 거치지 않음
```

2026-11-13 에 실측했습니다. ufw 에 `8883 ALLOW 14.50.47.80` 만 넣어둔 상태에서
`14.50.47.146` 이 12분 뒤 정상 접속했습니다. ufw 에 뭘 적든 통과합니다.
**`sudo ufw status` 에 8883 줄을 두지 마십시오.** 막는다고 착각하게 만듭니다.

제한은 `DOCKER-USER` 체인에 겁니다. Docker 가 건드리지 않는 공식 훅입니다. iptables 규칙은
메모리에만 남으므로 systemd 유닛으로 부팅마다 다시 넣습니다 (저장소에 없고 서버에만 있습니다).

```ini
# /etc/systemd/system/signull-mqtt-firewall.service   (644 root)
[Unit]
Description=signull MQTTS 8883 접근 제한 (S15P31B104-204)
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
# -C 로 먼저 확인해 재실행해도 중복되지 않게 한다. 주석에 공백을 넣으면 systemd 가 인자를 쪼갠다.
ExecStart=/bin/sh -c 'iptables -C DOCKER-USER -p tcp --dport 8883 ! -s 14.50.47.0/24 -m comment --comment signull-mqtt-8883 -j DROP 2>/dev/null || iptables -I DOCKER-USER 1 -p tcp --dport 8883 ! -s 14.50.47.0/24 -m comment --comment signull-mqtt-8883 -j DROP'
ExecStop=/bin/sh -c 'iptables -D DOCKER-USER -p tcp --dport 8883 ! -s 14.50.47.0/24 -m comment --comment signull-mqtt-8883 -j DROP 2>/dev/null || true'

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload && sudo systemctl enable --now signull-mqtt-firewall
sudo iptables -S DOCKER-USER        # 한 줄이어야 정상
```

허용 대역을 바꾸려면 유닛의 `14.50.47.0/24` **두 군데**를 고치고 `systemctl restart` 합니다.

| 알아둘 것 | 내용 |
|---|---|
| 대역이 유동입니다 | SSAFY 교육장 NAT 라 같은 /24 안에서 주소가 바뀝니다 (`.80` ↔ `.146` 관측). 다른 건물·테더링이면 /24 밖입니다 |
| 실측 전 확인 | 현장 노트북에서 `curl ifconfig.me` 를 찍어 `14.50.47.x` 인지 봅니다. 아니면 유닛을 고칩니다 |
| 테일넷은 예외입니다 | `FORWARD` 에서 `ts-forward` 가 `DOCKER-USER` **앞**이라 테일넷 피어는 이 제한을 받지 않습니다. 인증된 팀 장비라 두고 있습니다 |
| AWS 보안 그룹 | 콘솔 권한이 없어 확인하지 못했습니다. EC2 에 `aws` CLI 도 없습니다 |

검증 방법 — 허용 대역 안에서만 시험하면 아무것도 증명되지 않습니다. 자기 IP 를 잠깐 막아 봅니다.

```sh
# 서버에서
sudo iptables -I DOCKER-USER 1 -p tcp --dport 8883 -s <내 IP>/32 -m comment --comment TEMP-TEST -j DROP
# 내 PC 에서 — 막혀야 정상
timeout 10 bash -c 'exec 3<>/dev/tcp/k15b104.p.ssafy.io/8883' && echo 통과 || echo 차단
# 서버에서 되돌리기
sudo iptables -D DOCKER-USER -p tcp --dport 8883 -s <내 IP>/32 -m comment --comment TEMP-TEST -j DROP
```

### 자동 발급 준비 (S15P31B104-207, 사람 작업 1회)

현장 노트북 계정은 서비스 API가 감독관 로그인 뒤 만듭니다(`infra/mosquitto/README.md`의 "자동 발급 계정").
API는 브로커의 dynamic security 플러그인 관리자 `signull-api`로 내부 `mosquitto:1883`에 붙습니다.
아래를 하기 전에도 API 배포는 안전합니다. 다만 **파일이 없을 때 브로커가 하는 일이 버전에 따라 다릅니다.**
서버 이미지 `eclipse-mosquitto:2`는 **mosquitto 2.1.2**입니다(2026-11-13 서버에서 확인). 2.1은 설정 파일이
없으면 경고만 찍지 않고 **기본 계정 파일을 스스로 만듭니다.** 1번을 먼저 읽으십시오.

1. 플러그인 줄이 들어간 `mosquitto.server.conf`가 dev에 배포됐는지 확인합니다. 플러그인 경로
   `/usr/lib/mosquitto_dynamic_security.so`는 서버 이미지 안에 **실제로 있는 것을 확인했습니다**(2026-11-13).
   오류 없이 기동하면 적재된 것입니다.

   **mosquitto 2.1은 설정 파일이 없으면 기본 계정 파일을 스스로 만듭니다.** 그래서 배포 직후 서버에는
   우리가 만들지 않은 계정이 생겨 있습니다. 2026-11-13 dev 서버에서 실제로 아래가 만들어졌습니다.

   | 자동 생성된 것 | 내용 |
   |---|---|
   | `dynamic-security.json`의 `admin` | `super-admin` 역할 |
   | 같은 파일의 `democlient` | `client` 역할 = `#` 전체 발행·구독 |
   | `dynamic-security.json.pw` | 생성된 `admin` 비밀번호가 **평문**으로 들어 있음 |

   둘 다 우리가 쓰지 않는 계정이고 `democlient`는 모든 토픽 권한을 가지므로, 2번에서 두 파일을 지우고
   `signull-api`만 있는 파일을 새로 만듭니다. 자동 발급 계정을 이미 쓰고 있는 서버라면 지우면 안 됩니다.
   먼저 `listClients`로 `pr<숫자>-<16진수 8자리>` 계정이 있는지 확인하십시오.

   ```sh
   cd /srv/signull/dev && docker compose ps mosquitto && docker compose logs --tail=50 mosquitto
   # 지금 들어 있는 계정 이름만 봅니다(비밀값은 안 찍힙니다).
   docker compose exec mosquitto grep -oE '"username"[^,]*' /mosquitto/data/dynamic-security.json
   ```

   브로커가 계속 재시작되면 플러그인 경로가 다른 것입니다. 이때 API 배포는 경고만 찍고 계속되며,
   `docker run --rm eclipse-mosquitto:2 ls /usr/lib/`로 실제 경로를 확인해 conf를 고칩니다.

   ```sh
   cd /srv/signull/dev && docker compose ps mosquitto && docker compose logs --tail=50 mosquitto
   ```

2. 데이터 볼륨 안에 계정 파일을 새로 만듭니다. **브로커를 먼저 내립니다.** 떠 있는 채로 고치면 플러그인이
   메모리에 들고 있던 계정 목록을 파일에 되쓸 수 있습니다. 브로커가 내려가 있으면 `docker compose exec`를
   쓸 수 없으므로 볼륨을 직접 붙인 일회용 컨테이너로 합니다. 비밀번호는 프롬프트로만 입력합니다
   (명령줄 인자로 주면 셸 기록·프로세스 목록에 남습니다). 긴 무작위 값을 쓰고 4번의 `.env`에 같은 값을 넣습니다.
   `.env`는 Compose가 `$`를 변수로 해석하므로 **`$`가 없는 값**을 씁니다.

   ```sh
   cd /srv/signull/dev && docker compose stop mosquitto

   V=signull-dev_mosquitto-data   # docker volume ls 로 확인
   I=eclipse-mosquitto:2
   # 2.1이 자동 생성한 기본 계정 파일과 평문 비밀번호 파일을 지웁니다.
   docker run --rm -u 1883:1883 -v $V:/d --entrypoint rm $I \
     -f /d/dynamic-security.json /d/dynamic-security.json.pw
   # 비밀번호를 두 번 묻습니다.
   docker run --rm -it -u 1883:1883 -v $V:/d --entrypoint mosquitto_ctrl $I \
     dynsec init /d/dynamic-security.json signull-api
   docker run --rm -u 1883:1883 -v $V:/d --entrypoint chmod $I 600 /d/dynamic-security.json
   docker run --rm -v $V:/d --entrypoint ls $I -ln /d   # -rw------- 1883 1883, .pw 없음
   ```

   - **`dynsec init`은 파일이 이미 있어도 거부하지 않고 덮어씁니다.** 2.1.2 서버에서 확인했습니다
     (기존 파일이 있는 상태로 쳤더니 곧바로 비밀번호를 물었습니다). 문서 초안의 "파일이 이미 있으면
     `Unable to open ... (File exists)`를 찍는다"는 2.1.2에서는 맞지 않습니다. **자동 발급 계정이 이미 있는
     서버에서 이 명령을 치면 그 계정이 전부 사라집니다.** 1번에서 계정 목록을 먼저 확인하십시오.
   - `uid 1883`으로 만들어 파일 소유자가 처음부터 `1883:1883`이 되게 합니다. root로 만들면 플러그인이
     고쳐 쓰지 못합니다.
   - SSH로 길게 한 줄을 붙여 넣으면 터미널이 줄을 잘라 `flag needs an argument: 'u' in -u` 같은 오류가
     납니다. 위처럼 줄을 나누거나 스크립트 파일로 만들어 실행하십시오.
   - root로 만들면(`-u` 없이) 파일이 root 소유가 됩니다. 공식 이미지 시작 스크립트가 root로 시작할 때
     `/mosquitto`를 `mosquitto` 소유로 바꾸긴 하지만(Dockerfile 기준, 서버 미확인) 그에 기대지 않고 1883으로 만듭니다.
     1883으로 `Permission denied`가 나면 `docker compose exec mosquitto ls -ldn /mosquitto/data`로 소유자를 보고,
     1883이 아니면 `docker compose exec mosquitto chown 1883:1883 /mosquitto/data` 뒤 다시 합니다.
   - Compose profile 때문에 `no such service`가 나오면 `docker compose --profile mqtt exec ...`로 합니다(서버 미확인).

3. 브로커를 한 번 다시 시작해 플러그인이 파일을 읽게 하고 관리자 접속을 확인합니다.

   ```sh
   docker compose restart mosquitto
   docker compose logs --tail=30 mosquitto | grep -i dynamic   # 아무것도 안 나와야 정상
   # 비밀번호 프롬프트. signull-api 만 보이면 정상입니다.
   docker compose exec mosquitto mosquitto_ctrl -h localhost -p 1883 -u signull-api dynsec listClients
   ```

4. `/srv/signull/dev/.env`에 두 줄을 더합니다(따옴표 없이). `SIGNULL_ENV=dev`는 중계기 설정으로 이미 있습니다.

   **여기 적는 값과 2번에서 입력한 브로커 비밀번호가 반드시 같아야 합니다.** 다르면 api가 브로커에
   붙지 못하고 60초마다 `Gateway credential sweep skipped reason=broker error reason=5`를 찍습니다
   (`reason=5`는 MQTT CONNACK의 not authorised). 브로커 로그에는 `disconnected: not authorised`가 남습니다.
   값이 어긋났을 때는 다시 입력하지 말고 **`.env` 쪽을 기준으로 브로커를 맞추십시오.** 아래는 값을
   화면에 찍지 않고 맞추는 방법입니다.

   ```sh
   MQTT_ADMIN_PASSWORD=<2번에서 입력한 비밀번호>
   MQTT_PUBLIC_HOST=k15b104.p.ssafy.io
   ```

   ```sh
   cd /srv/signull/dev
   P=$(sudo sed -n 's/^MQTT_ADMIN_PASSWORD=//p' .env | tail -1)
   sudo docker compose stop mosquitto
   sudo docker run --rm -u 1883:1883 -v signull-dev_mosquitto-data:/d \
     --entrypoint mosquitto_ctrl eclipse-mosquitto:2 \
     -f /d/dynamic-security.json dynsec setClientPassword signull-api "$P"
   sudo docker compose start mosquitto
   unset P
   ```

   api 컨테이너는 `env_file: .env`로 읽는데, 이 파일은 **컨테이너를 만들 때만** 읽힙니다. 재시작으로는
   반영되지 않으므로 `docker compose up -d --force-recreate api`를 하거나 다음 dev 배포를 기다립니다.
   나머지(`MQTT_ADMIN_URL`=`tcp://mosquitto:1883`, `MQTT_ADMIN_USERNAME`=`signull-api`, `MQTT_PUBLIC_PORT`=`8883`)는
   API 기본값을 씁니다.

5. 확인: 감독관으로 노트북 프로그램에 로그인해 관측 전송 상태에 gatewayId(`pr<숫자>-<16진수 8자리>`)가
   보이는지, `listClients`에 그 이름이 생기는지, 중계기 로그에 수신이 찍히는지 봅니다.

- 회수: `mosquitto_ctrl ... dynsec disableClient <이름>`(연결 끊고 재접속 막음) 또는 `deleteClient <이름>`.
  명령은 `infra/mosquitto/README.md`의 "자동 발급 계정 회수". 만료된 계정은 API가 주기적으로 끕니다.
- 관리자 비밀번호를 바꾸려면 `mosquitto_ctrl ... dynsec setClientPassword signull-api`(프롬프트) 뒤 `.env`를 같은
  값으로 고치고 api를 다시 띄웁니다.
- 파일을 지우거나 볼륨을 지우면 자동 발급 계정이 모두 사라집니다. 노트북은 다음 요청 때 다시 받습니다.

### 게이트웨이 계정 수동 발급

현장 노트북은 위의 자동 발급을 씁니다. 감독관 로그인 없이 쓰는 실험실 게이트웨이처럼 수동 계정이 필요할 때만
운영자가 서버에서 직접 만듭니다.

1. gatewayId를 정합니다. `[A-Za-z0-9_-]{1,32}`, `sensor-bridge`와 자동 발급 형식
   `^pr[0-9]{1,19}-[0-9a-f]{8}$`는 쓸 수 없습니다(같은 이름이 플러그인에 생기면 플러그인 쪽이 먼저 인증됩니다).
2. 비밀번호 파일에 계정을 추가합니다(`-c` 없이). 비밀번호는 프롬프트로 입력하고
   셸 기록·Mattermost·Jira에 남기지 않습니다.

   ```sh
   sudo docker run --rm -it -v /srv/signull/dev/mqtt:/p eclipse-mosquitto:2 \
     mosquitto_passwd /p/passwd <gatewayId>
   # 파일을 다시 쓰면서 소유자가 바뀔 수 있어 매번 되돌립니다.
   sudo chown 1883:1883 /srv/signull/dev/mqtt/passwd
   cd /srv/signull/dev && docker compose kill -s HUP mosquitto
   ```

3. 게이트웨이 담당자에게 gatewayId·비밀번호를 개인 채널로 넘기고, 노트북 로컬 설정에만 둡니다.
4. 회수는 같은 방식으로 `mosquitto_passwd -D /p/passwd <gatewayId>` 뒤 chown·HUP.

### 아직 안 된 것

2026-11-13 개발 서버 첫 배포에서 확인한 것:

| 항목 | 결과 |
|---|---|
| TLS 8883 핸드셰이크 | 성공 — 복사한 `privkey.pem` 을 브로커가 읽습니다 |
| 익명 거부 | `Client probe-anon ... disconnected: not authorised.` |
| 중계기 구독 | `sensor-bridge` 계정으로 내부 1883 접속, `session_present=True` |
| `DOCKER-USER` 차단 | 자기 IP 를 일시 차단해 실측 — 차단됨 |

아직 안 된 것:

- **게이트웨이에서 실제로 발행해 본 적이 없습니다.** 허용 토픽 발행·다른 gatewayId 거부는 미검증입니다.
- 인증서 갱신 뒤 동작은 12월 말 첫 갱신 때 확인해야 합니다. 훅은 넣었지만 아직 불린 적이 없습니다.
- 운영(prod) 브로커 위치는 별도 결정입니다. 지금은 dev 에만 뜹니다.
- 설정이 `per_listener_settings`·`message_size_limit` deprecated 경고를 냅니다. mosquitto 3.0 에서 없어집니다.
- 자동 발급 계정(S15P31B104-207): 같은 설정 파일을 로컬 빌드 mosquitto 2.0.22·자체 서명 인증서로 돌려
  비밀번호 파일·자동 발급 계정의 허용·거부를 확인했습니다.
- 서버 1회 준비는 2026-11-13 dev 서버에서 실행했습니다. 아래가 확인된 것과 남은 것입니다.

  | 항목 | 결과 |
  |---|---|
  | 서버 이미지 버전 | `eclipse-mosquitto:2` = **2.1.2**. README 초안이 가정한 2.0.22가 아님 |
  | 플러그인 경로 | `/usr/lib/mosquitto_dynamic_security.so` 존재. 오류 없이 적재 |
  | 2.1의 파일 자동 생성 | **확인됨.** `admin`·`democlient`와 평문 `.pw`가 생성되어 제거함 |
  | `dynsec init`의 덮어쓰기 | **확인됨.** 기존 파일이 있어도 거부하지 않음 |
  | `signull-api`만 남은 계정 파일 | 확인됨. `600`, `1883:1883` |
  | 플러그인과 비밀번호 파일 공존 | 확인됨. `sensor-bridge`가 1883으로 정상 재접속 |
  | api가 브로커에 관리자로 접속 | 확인됨. 브로커 로그에 `u'signull-api'`로 연결, `not authorised` 사라짐 |
  | 감독관 로그인 → 계정 자동 발급 | **미확인** — 실제로 발급 요청을 해본 적이 없습니다 |

## 12. 센서 중계기 (sensor-bridge)

브로커의 게이트웨이 `up` 묶음을 서비스 서버 `PUT /internal/v1/sensor-batches`로 넘기는
**임시** 중계기입니다(S15P31B104-205). 분석 서버가 MQTT 구독을 맡으면 없앱니다.
코드·동작·환경변수는 [`infra/sensor-bridge/README.md`](../infra/sensor-bridge/README.md).

> 제안·팀 확인 필요. 검증·저장은 서비스 서버(S15P31B104-23)가 하고, 중계기는 이름 변환·전달·재시도만 합니다.

```
게이트웨이 ──TLS 8883──▶ mosquitto ◀──1883(Compose 내부망)── sensor-bridge ──http://api:8080──▶ api
```

| 항목 | 값 |
|---|---|
| Compose 서비스 | `sensor-bridge` (`python:3.12-slim`, 전용 이미지 없음. 시작할 때 고정 버전 `paho-mqtt`를 받음) |
| 켜고 끄기 | Compose profile `sensor-bridge`. `deploy.sh`가 정합니다(아래) |
| 브로커 접속 | `mosquitto:1883`, 계정 `sensor-bridge` (ACL: `up`·`status` 구독만) |
| 서비스 접속 | `http://api:8080`, `Authorization: Bearer $CONTROL_SERVICE_TOKEN` |
| CI | `sensor-bridge-test` — `infra/sensor-bridge/**`가 바뀐 MR·develop·master에서 단위 시험 |

### deploy.sh 동작

- 브로커가 켜지는 배포(11절)에서만 중계기를 켭니다. 이때 `COMPOSE_PROFILES=mqtt,sensor-bridge`가 되고
  `infra/sensor-bridge/`의 `bridge.py`·`requirements.txt`를 `/srv/signull/<env>/sensor-bridge/`로 복사한 뒤
  `docker compose restart sensor-bridge`로 새 코드를 읽힙니다.
- `.env`에 `SIGNULL_ENV`·`CONTROL_SERVICE_TOKEN`·`SENSOR_BRIDGE_MQTT_PASSWORD` 중 빈 값이 있거나,
  레포에 `infra/sensor-bridge/` 파일이 없거나, 복사에 실패하면 **경고만** 찍고 브로커만 띄웁니다.
  경고에는 빈 키 이름만 나오고 값은 출력하지 않습니다.
- 브로커나 중계기를 끈 배포에서는 남아 있던 `sensor-bridge` 컨테이너를 치웁니다.

### 서버 `.env`에 둘 값 (사람 작업)

```sh
# /srv/signull/dev/.env — 레포에는 없습니다
SIGNULL_ENV=dev                       # 토픽 signull/{env}/v1/gw/+/up 의 {env}
SENSOR_BRIDGE_MQTT_PASSWORD=...       # 브로커 비밀번호 파일의 sensor-bridge 계정과 같은 값
CONTROL_SERVICE_TOKEN=...             # 32자 이상. 아래를 읽어 주세요
```

**교시 종료 방식(S15P31B104-217).** `CONTROL_ANALYSIS_BASE_URL` 이 비어 있으면 api 는 교시 종료를 분석 서버 확인 없이 바로 적용하고(기본 `CONTROL_APPLY_WITHOUT_ANALYSIS=true`), 기동 로그에 WARN 을 남깁니다. 지금 dev·prod 모두 분석 서버가 없어 이 상태가 맞습니다. 분석 서버를 붙이는 날에는 `.env` 에 `CONTROL_ANALYSIS_BASE_URL`·`CONTROL_OUTBOUND_TOKEN` 을 넣고 api 를 다시 띄운 뒤, 기동 로그에 그 WARN 이 없는지 확인합니다. 종료는 되돌릴 수 없으므로 주소를 빠뜨리지 않게 이 확인을 배포 점검에 넣습니다([교시 제어](period-control-api.md)).

**`CONTROL_SERVICE_TOKEN` 은 새로 만드는 값입니다.** 2026-11-13 확인 결과 dev·prod `.env`,
서버 `compose.yaml`, 떠 있는 api 컨테이너 어디에도 없었습니다 (`.env.example:18` 의 빈 줄과
헷갈리기 쉽습니다). `application.yml` 의 기본값이 빈 문자열이라 **없어도 api 는 뜨지만**
내부 API 가 전부 401 이 되어 중계기 전달이 통째로 실패합니다.

```java
// ControlConfiguration.java:46 — 빈 값이면 무조건 401
if(expected.isBlank()|| ... ){ error(response,request,401,"AUTH_REQUIRED"); return; }
// ControlProperties.java:24 — 값이 있는데 32자 미만이면 기동 자체가 실패
if(!token.isBlank() && token.length()<32) throw new IllegalStateException(...)
```

**32자 미만이면 Spring 이 기동하다 죽습니다.** 빈 값보다 나쁩니다. 넉넉히 만듭니다.

```sh
f=/srv/signull/dev/.env
sudo cp -a "$f" "$f.bak"
tok=$(openssl rand -base64 48 | tr -d '
')
sudo sed -i "s|^CONTROL_SERVICE_TOKEN=.*|CONTROL_SERVICE_TOKEN=$tok|" "$f"   # | 구분자: base64 에 / 가 나옵니다
unset tok
```

`SENSOR_BRIDGE_MQTT_PASSWORD` 는 `openssl rand -hex 24` 를 권합니다. `.env` 값은 Compose 가
변수로 치환하므로 **`$` 가 든 비밀번호는 조용히 망가집니다.** hex 면 그런 글자가 없습니다.
같은 값을 `mosquitto_passwd` 프롬프트에도 넣어야 합니다 — 다르면 연결만 조용히 실패합니다.

값을 출력하지 않고 확인하는 법:

```sh
sudo cat /srv/signull/dev/.env | awk -F= '/^[A-Za-z_][A-Za-z0-9_]*=/ {k=$1; v=substr($0,length(k)+2); printf "%-32s %3d자
", k, length(v)}'
```

### 확인

```sh
cd /srv/signull/dev && docker compose logs --tail=50 sensor-bridge
```

- `브로커 연결 … session_present=…`이 찍히면 구독 중입니다.
- `전달 gateway=… seq=… accepted=…`이 묶음마다 찍힙니다. 60초마다 `계수 {...}` 한 줄이 나옵니다.
- `전달 실패, … status=401` 이 반복되면 `CONTROL_SERVICE_TOKEN` 이 api 와 중계기에서 다른 것입니다.
  api 는 `.env` 를 재시작 때 읽으므로 값을 고친 뒤 `docker compose up -d api` 가 필요합니다.
- 수신 API `PUT /internal/v1/sensor-batches` 는 S15P31B104-23(!137)로 develop 에 들어왔습니다.
  그 전 상태에서는 `403` 이 납니다 (`404` 가 아닙니다 — 경로를 모르면 `ServiceFilter` 가
  `Authorization` 유무로 401/403 을 돌려줍니다).
- 중계기는 401·404·5xx 에 ACK 하지 않고 재시도만 하므로, 묶음이 브로커 세션(최대 1시간)에 남습니다.

### 아직 안 된 것

2026-11-13 개발 서버 상태 — 중계기 코드·수신 API 모두 develop 에 들어왔고 배포됐습니다.

```
signull-dev-mosquitto-1       running
signull-dev-sensor-bridge-1   running   브로커 연결 session_present=True, 60초마다 계수 로그
```

아직 안 된 것:

- **게이트웨이가 아직 발행하지 않습니다.** 계수가 `{"counts": {}, "gateways": {}}` 로 비어 있습니다.
  브로커→중계기→api 를 실제 데이터로 통과시킨 적은 없습니다.
- 게이트웨이 계정을 아직 발급하지 않았습니다 (`passwd` 에 `sensor-bridge` 하나뿐).
- 중계기 계수는 로그로만 나옵니다. 게이트웨이 상태 저장·`data_kind_mismatch`·보존 기간은 정책 미정이라 하지 않습니다.

## 13. 안경 탐지 분석기 (glasses-analyzer)

브로커의 게이트웨이 `up`을 읽기 전용 계정 `glasses-analyzer`로 **따로 구독**해 안경 탐지·자리 추정을 하고
api 내부 사건 콜백으로 보내는 서비스입니다(S15P31B104-213). sensor-bridge(원본 저장)를 대체하지 않습니다.
이미지·운영 절차 전체는 [`infra/glasses-analyzer/README.md`](../infra/glasses-analyzer/README.md),
설계는 [`docs/glasses-pipeline/02-deploy-design.md`](glasses-pipeline/02-deploy-design.md).

> 잠정 구성입니다. 서버에서 빌드·기동해 본 적은 아직 없습니다. 탐지 모델은 연구실 실험 모델(dev 확인용)입니다.

| 항목 | 값 |
|---|---|
| Compose 서비스 | `glasses-analyzer`, profile `glasses`. **서버 로컬 빌드 이미지**(python 3.10 slim + libgomp1, 비루트) |
| 켜고 끄기 | `deploy.sh`가 정합니다. 브로커가 켜지고 `.env`에 `GLASSPIPE_DETECT_BUNDLE_ID` 등이 있고 번들 manifest sha256이 맞을 때만. 기본 꺼짐 |
| 브로커 접속 | `mosquitto:1883`, 계정 `glasses-analyzer` (ACL: `up`·`status` 구독만) |
| 서비스 접속 | `http://api:8080`, `Authorization: Bearer` 기존 `CONTROL_SERVICE_TOKEN` 재사용(api가 받는 키는 이것 하나. 전용 키 없음) |
| 번들 | 호스트 `/srv/signull/<env>/glasses/bundles/{detect,fpmap}/` → `/bundles` 읽기 전용. Git·이미지에 넣지 않음 |
| 상태 | 컨테이너 내부 8090 `/healthz`·`/readyz`·`/status`. 호스트 포트·nginx 경로 없음 |
| 자원 | `cpus 1.0`, `mem 1g`, 로그 10 MB × 5 (잠정) |
| CI | `glasses-pipeline-test` — `ai/glasses-pipeline/**`·`ai/ble-detect/bledetect/**`·`infra/glasses-analyzer/**`가 바뀐 MR·develop·master에서 python 3.10 컨테이너로 `pytest` |

### 서버에서 사람이 할 일 (1회)

1. 비밀번호 파일에 `glasses-analyzer` 계정 추가(`openssl rand -hex 24`, 11절의 수동 발급과 같은 절차).
2. 번들을 `/srv/signull/dev/glasses/bundles/detect/<id>/`에 복사(gitlab-runner 소유, 755/644)하고
   `sha256sum bundle_manifest.json`을 기록.
3. `/srv/signull/dev/.env`에 `GLASSPIPE_DETECT_BUNDLE_ID`, `GLASSPIPE_DETECT_BUNDLE_SHA256`,
   `GLASSES_ANALYZER_MQTT_PASSWORD` 추가. API 토큰은 기존 `CONTROL_SERVICE_TOKEN`(12절)을 그대로 씁니다
   (예전 안내의 `GLASSES_ANALYZER_API_TOKEN`은 api가 받지 않아 401이 나므로 쓰지 않습니다). 비밀은 `GLASSPIPE_*_FILE` 변형도 가능
   (`GLASSPIPE_API_TOKEN_FILE` 내용은 `CONTROL_SERVICE_TOKEN`과 같은 값).
   세션 문맥은 `GLASSPIPE_CONTEXT_FILE`을 비워 두면 api `GET /internal/v1/analysis/active-rooms`(같은 API 토큰) 폴링으로
   동작합니다(`GLASSPIPE_CONTEXT_POLL_S` 기본 5초). 정적 문맥 파일은 개발·재생용입니다. 고사실별 맵은
   `GLASSPIPE_FPMAP_MAP_FILE=/config/<파일>`({roomId: fpmapId} JSON, 형식 오류면 deploy.sh가 분석기를 켜지 않음).
   `GLASSPIPE_BUFFER_SECONDS`는 기본 120초. 줄이면 HMM 자리 추정 lookback(맵 L=120 s)보다 짧아질 수 있습니다.
   선택값(MQTT 세부 `GLASSPIPE_MQTT_CLIENT_ID`·`_TLS_CA`·`_KEEPALIVE_S`·`_CLEAN_START`·`_SESSION_EXPIRY_S`,
   `GLASSPIPE_LATENESS_S`·`GLASSPIPE_MAX_LAG_S`(재생은 0)·`GLASSPIPE_MAX_SOURCES_PER_ROOM`·`_MAX_OBS_PER_SOURCE`·`_MAX_TOTAL_OBS` 등)은
   `.env.example`과 분석기 README. prod는 필수값이 빠지면 분석기가 exit 2로 시작을 거부하므로 deploy.sh가 미리 거릅니다.
4. 다음 dev 배포 로그에서 `경고:`가 없는지, `docker compose ps glasses-analyzer`가 `healthy`인지 확인.
   readiness 실패는 처음엔 **경고만** 나고 배포는 성공으로 끝납니다.

중지는 `docker compose stop glasses-analyzer`(원본 저장은 계속), 모델 롤백은 `.env`의 번들 ID·sha256을
직전 값으로 되돌리고 `COMPOSE_PROFILES=mqtt,glasses docker compose up -d --no-deps glasses-analyzer`입니다.
프로필 없이 `up`하면 `No such service: mosquitto`로 실패하고 컨테이너가 이전 설정으로 남습니다(분석기 README "롤백·중지").
