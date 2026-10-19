# Git 컨벤션

팀원이 매일 보는 규칙입니다. 세팅 배경과 트러블슈팅은 `docs/infra-setup.md` 참고.

## 0. 클론 후 1회

```bash
sh .githooks/setup.sh
```

이걸 안 하면 커밋 훅도, push 시 MR 자동 생성도 동작하지 않습니다.
`.git/hooks`는 커밋되지 않기 때문에 각자 실행해야 합니다.

Mattermost `#b104-알림` 채널에도 들어가세요. 안 들어가 있으면 리뷰 요청 멘션이 안 울립니다.

## 1. 브랜치

| 브랜치 | 용도 | 분기 기준 | 머지 대상 |
|---|---|---|---|
| `master` | 배포 | - | - |
| `develop` | 통합 (기본 브랜치) | `master` | `master` |
| `feature/*` | 기능 개발 | `develop` | `develop` |
| `release/*` | 배포 준비 | `develop` | `master`, `develop` |
| `hotfix/*` | 긴급 수정 | `master` | `master`, `develop` |

`master`와 `develop`에는 직접 push할 수 없습니다. MR로만 들어갑니다.

### 이름

```
feature/S15P31B104-123-mqtt-publisher
hotfix/S15P31B104-456-sensor-crash
```

`<타입>/<Jira 이슈키>-<영문 소문자 요약>` 형식. 요약은 하이픈으로 잇습니다.

직접 치지 말고 별칭을 쓰세요. `develop` 기준으로 알아서 따줍니다.

```bash
git feat 123 mqtt-publisher
```

## 2. 커밋 메시지

```
feat: MQTT 퍼블리셔 구현 (S15P31B104-123)
```

`타입: 한글 요약 (이슈키)` — 이슈키가 GitLab과 Jira를 잇는 **유일한 연결고리**입니다.
둘은 자동 연동되지 않으므로 이게 빠지면 추적이 끊깁니다.

브랜치 이름에 이슈키가 있으면 훅이 자동으로 붙여줍니다. 그래서 실제로는 이렇게만 치면 됩니다.

```bash
git commit -m "feat: MQTT 퍼블리셔 구현"
```

### 타입

| 타입 | 쓰는 때 |
|---|---|
| `feat` | 기능 추가 |
| `fix` | 버그 수정 |
| `refactor` | 동작 변화 없는 구조 개선 |
| `docs` | 문서만 |
| `test` | 테스트만 |
| `chore` | 빌드, 설정, 의존성 |

레포가 하나라면 scope로 영역을 구분합니다 — `feat(fw):` 펌웨어, `feat(be):` 백엔드, `feat(fe):` 프론트.

### 예시

```
✅ feat(fw): MQTT 재연결 로직 추가 (S15P31B104-123)
✅ fix(be): 센서 값 null일 때 500 나던 문제 (S15P31B104-124)
✅ refactor: 토픽 파싱 함수 분리 (S15P31B104-125)

❌ 수정                      무엇을 수정했는지 알 수 없음
❌ feat: 작업                 요약이 비어 있음
❌ 여러 기능 추가 (S15P31B104-123)   커밋을 쪼개세요
```

커밋은 **되돌릴 수 있는 최소 단위**로. "이 커밋만 revert하면 깔끔한가"를 기준으로 쪼개세요.

## 3. MR

```bash
git push    # 자동으로 MR이 생성됩니다
```

템플릿이 자동으로 채워집니다. 관련 이슈, 작업 내용, 확인 방법, 체크리스트를 채우세요.

| 규칙 | 내용 |
|---|---|
| 타겟 | `develop` (자동). `hotfix/*`만 `master` |
| 승인 | 리뷰어 **최소 1명** 승인 후 머지 |
| 크기 | 리뷰어가 30분 안에 볼 수 있을 만큼. 변경 400줄 넘으면 쪼개는 걸 고민 |
| 머지 방식 | Squash merge |
| 머지 후 | source 브랜치 자동 삭제 |

작업 중이라 리뷰받을 단계가 아니면 제목 앞에 `Draft:`를 붙이세요.

### hotfix만 예외

타겟이 `develop`으로 고정돼 있어서 핫픽스는 직접 지정해야 합니다.

```bash
git push -o merge_request.target=master
```

머지 후 `master`를 `develop`에도 반영하는 걸 잊지 마세요.

## 4. 코드 리뷰

- **24시간 안에** 리뷰합니다. 더 걸리면 Mattermost로 말해주세요
- 반드시 고쳐야 하는 것과 제안을 구분해서 적습니다 — `[필수]`, `[제안]`
- 질문도 리뷰입니다. 이해 안 되면 그냥 물어보세요
- 승인했으면 작성자가 머지합니다

MR에 코멘트를 달면 `#b104-알림`에 작성자 멘션과 함께 전달됩니다.

## 5. 자주 겪는 상황

**커밋이 거부당했다**

```
❌ 커밋 메시지에 Jira 이슈키가 없습니다.
```

브랜치 이름에 이슈키가 없다는 뜻입니다. Jira에 티켓을 만들고 브랜치를 다시 따거나,
메시지 끝에 직접 `(S15P31B104-123)`을 적으세요.

**Jira 티켓 만들 일도 아닌 잡일이다**

오타 수정, 주석 같은 건 지금 작업 중인 브랜치에 같이 커밋하세요.
굳이 따로 떼야 하면 티켓을 하나 만드는 게 맞습니다. 추적 안 되는 변경을 남기지 않는 게 규칙의 목적입니다.

**develop이 많이 앞서갔다**

```bash
git fetch origin
git rebase origin/develop
git push --force-with-lease
```

본인 feature 브랜치에서만. `--force`가 아니라 `--force-with-lease`를 쓰세요.

**실수로 develop에서 작업했다**

```bash
git switch -c feature/S15P31B104-123-xxx   # 작업 내용이 따라옵니다
```

어차피 `develop`에는 push가 막혀 있어 사고로 이어지진 않습니다.
