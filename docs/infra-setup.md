# 개발 인프라 세팅 기록

GitLab · Jira · Mattermost · Notion 연동. 2026-10-19 구축.

```
Jira       작업의 단일 진실 소스
  │ 이슈키(S15P31B104-123)를 브랜치·커밋·MR에 박음  ← 유일한 연결고리
  ▼
GitLab     코드 + 리뷰
  │ 웹훅
  ▼
중계기     Cloudflare Workers (infra/gitlab-mm-relay)
  ├──▶ Mattermost #b104-알림   리뷰어 멘션 포함 알림
  └──▶ Jira 카드               MR 링크 코멘트 + 상태 전이

Notion     회의록 / 산출물 / 아키텍처 문서 (수동 링크)
```

| 구성 요소 | 위치 |
|---|---|
| 중계기 | `infra/gitlab-mm-relay/` → `https://gitlab-mm-relay.gitlab-mm-relay.workers.dev` |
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
맵에 없으면 메시지에 `(gitlab:12345)`로 찍히니, 그 숫자를 채우고 `npx wrangler deploy`.

### 설정값

| 항목 | 값 |
|---|---|
| GitLab 웹훅 URL | `https://gitlab-mm-relay.gitlab-mm-relay.workers.dev` |
| Trigger | Merge request events, Comments |
| Secret token | Workers secret `SECRET`과 동일 |

비밀값은 Cloudflare Workers secrets에 있습니다 (`MM_HOOK`, `SECRET`). 코드·레포에는 없습니다.
확인: `npx wrangler secret list`

> GitLab Integrations의 Mattermost notifications는 **꺼야 합니다.** 켜면 알림이 두 번 옵니다.

## 5. Jira 카드 동기화

MR이 열리면 Jira 카드에 코멘트가 달리고 상태가 전이됩니다.

```
🔀 MR 생성: MQTT 퍼블리셔
브랜치: feature/S15P31B104-123-mqtt → develop
작성자: 양해미
```

필요한 Workers secret:

| 이름 | 값 |
|---|---|
| `JIRA_BASE` | `https://ssafy.atlassian.net` |
| `JIRA_EMAIL` | Jira 로그인 이메일 |
| `JIRA_TOKEN` | id.atlassian.com에서 발급 |
| `STATUS_IN_REVIEW` | 보드의 상태 이름 **그대로** |
| `STATUS_DONE` | 〃 |

상태 이름이 안 맞으면 코멘트만 달리고 전이는 조용히 건너뜁니다 —
틀린 상태로 카드를 옮기는 것보다 안 움직이는 게 낫다고 판단했습니다.
`STATUS_*`를 비워두면 자동 전이 없이 코멘트만 달립니다.

이슈키 없는 MR(`fix/typo` 같은 잡일)은 Jira 호출 자체를 하지 않습니다.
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

**`wrangler secret put` 인자는 이름이지 값이 아니다**
→ `npx wrangler secret put MM_HOOK` 후 프롬프트에 값 입력.
비대화형 환경에서는 `printf '%s' '값' | npx wrangler secret put 이름`.

**Cloudflare는 이메일 인증 전까지 Workers 배포를 거부한다** (`code: 10034`)

**GitLab 웹훅 Test는 Push events로 한다**
→ MR이 하나도 없는 프로젝트에서 Merge request events 테스트는 에러가 납니다.
Push events는 인증과 도달 여부만 깔끔하게 확인됩니다 (워커가 무시하고 `ok`만 반환).

## 8. 나중에: 서버 받으면 CI 자동 리뷰

지금 코드 리뷰는 `/mr-review <번호>` 를 사람이 치는 수동 방식입니다.
EC2를 받으면 자동으로 올릴 수 있습니다.

**왜 지금 안 했나:** 프로젝트에 GitLab Runner가 0개입니다. CI는 켜져 있지만
일을 받아줄 머신이 없어서 파이프라인을 만들어도 `pending`으로 멈춥니다.

**서버 받으면 할 일:**

1. EC2에 GitLab Runner 설치 후 프로젝트에 등록
   (배포에도 어차피 필요하므로 버리는 작업이 아닙니다)
2. 러너에 Claude Code 설치
3. `.gitlab-ci.yml`에 `review` 잡 추가. **빌드·테스트 잡 뒤에 둔다** —
   컴파일도 안 되는 코드를 리뷰할 이유가 없고, 러너가 체크아웃을 이미 들고 있어
   클론을 다시 하지 않는다. 파이프라인이 끝나면 트리거되므로 폴링이 필요 없다.

   ```yaml
   review:
     stage: review          # build, test 다음
     rules:
       - if: $CI_PIPELINE_SOURCE == "merge_request_event"
     script:
       - claude -p "/mr-review $CI_MERGE_REQUEST_IID"
     variables:
       GITLAB_TOKEN: $REVIEW_BOT_TOKEN   # CI/CD Variables에 등록
   ```

   `/mr-review`는 `$CI_MERGE_REQUEST_IID`가 있으면 확인 없이 코멘트를 올린다.
   사람이 로컬에서 돌릴 땐 토큰이 없어도 되고, 그때는 출력만 한다.

**먼저 확인해야 할 것:** CI 환경에서 Claude Code가 **구독으로 인증되는지**,
아니면 `ANTHROPIC_API_KEY`가 필요한지. 후자라면 API 크레딧을 사야 하고,
그러면 러너를 쓸 이유가 없어집니다 (이미 만들어둔 워커 쪽이 간단함).
러너 설치 전에 이것부터 확인하세요.

워커에서 API를 직접 호출하던 자동 리뷰 코드는 커밋 `982a360`에 남아 있습니다.
크레딧을 사기로 하면 그걸 되살리는 게 가장 빠릅니다.
