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

## 문서

- `docs/git-convention.md` — 브랜치·커밋·MR 규칙
- `docs/infra-setup.md` — 인프라 구성과 트러블슈팅
