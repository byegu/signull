#!/bin/sh
# 클론 후 각자 1회 실행:  sh .githooks/setup.sh
set -e

# 1) 커밋 메시지 이슈키 훅
git config core.hooksPath .githooks

# 2) 현재 브랜치를 같은 이름으로 push
git config push.default current

# 3) push 하면 MR 자동 생성 (이미 열린 MR 있으면 GitLab이 알아서 무시)
git config --unset-all push.pushOption 2>/dev/null || true
git config --add push.pushOption merge_request.create
git config --add push.pushOption merge_request.target=develop
git config --add push.pushOption merge_request.remove_source_branch

# 4) git feat 123 mqtt-publisher  →  feature/S15P31B104-123-mqtt-publisher
# origin/develop 기준으로 딴다. 로컬 develop을 쓰면 pull을 안 한 날 낡은 코드 위에서 시작된다.
git config alias.feat '!f() { git fetch -q origin develop && git switch -c "feature/S15P31B104-$1-$2" origin/develop; }; f'

echo "완료. 사용법:"
echo "  git feat 123 mqtt-publisher   # develop 기준 브랜치 생성"
echo "  git commit -m 'feat: ...'     # 이슈키 자동으로 붙음"
echo "  git push                      # 업스트림 등록 + MR 자동 생성"
