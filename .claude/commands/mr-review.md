---
description: GitLab MR을 레포 전체 맥락과 함께 리뷰하고 MR에 코멘트로 올린다
---

# MR 리뷰

인자: `$ARGUMENTS` — MR 번호(iid). 비어 있으면 현재 브랜치에 열린 MR을 찾는다.

## 순서

**1. 토큰과 MR 정보**

`.env`의 `GITLAB_TOKEN`을 읽는다. 값은 절대 출력하지 않는다.
CI에서 돌 때는 환경변수 `GITLAB_TOKEN`이 이미 들어 있으므로 그걸 쓴다.

**토큰은 없어도 된다.** 없으면 리뷰를 화면에 출력하고 끝낸다 (4단계).
GitLab API는 읽기에도 토큰이 필요하므로, 토큰이 없으면 MR 정보를 `git`으로만 모은다:
현재 브랜치, `git log origin/develop..HEAD`, `git diff origin/develop...HEAD`.

```bash
T=$(grep -m1 '^GITLAB_TOKEN=' .env | sed 's/^GITLAB_TOKEN=//' | tr -d '\r\n "')
P="https://lab.ssafy.com/api/v4/projects/s15-final%2FS15P31B104"
curl -s -H "PRIVATE-TOKEN: $T" "$P/merge_requests/<iid>"
```

번호를 안 줬으면 현재 브랜치로 찾는다:
`$P/merge_requests?state=opened&source_branch=$(git branch --show-current)`

**2. 실제 코드를 읽는다 — 이게 핵심이다**

diff만 보면 안 된다. 브랜치를 받아서 파일을 직접 읽는다.

```bash
git fetch origin <source_branch>
git diff origin/<target_branch>...origin/<source_branch>
```

그다음 **변경된 파일을 Read로 전부 열어보고**, 바뀐 함수의 호출부를 Grep으로 찾아
변경이 다른 곳을 깨뜨리지 않는지 확인한다. diff에 안 보이는 호출자가 진짜 위험이다.

IoT 프로젝트다. 펌웨어·백엔드·프론트가 한 레포에 있고, 한쪽 변경이 다른 쪽
계약(MQTT 토픽, API 응답 형태, 센서 데이터 포맷)을 깨는지 반드시 확인한다.

**3. 리뷰를 쓴다**

```markdown
## 🔴 위험
머지하면 깨지는 것. 버그, 충돌, 비밀값 노출, 데이터 손실, 예외 미처리.
없으면 "없음" 한 줄.

## 🟡 주의
지금 안 고쳐도 되지만 놓치면 나중에 문제가 되는 것.
엣지 케이스, 하드코딩된 값, 빠진 타임아웃, 테스트 공백.
없으면 "없음" 한 줄.

## 🟢 확인·요약
이 MR이 무엇을 바꿨는지 2~3줄.
리뷰어가 직접 확인해야 할 것을 체크리스트로 (실기기 동작 등 코드만 봐서는 모르는 것).
팀이 알아두면 좋은 점 한 줄.
```

🔴/🟡 각 항목은 `파일경로:줄번호` — 한 줄 요약 + 이유 1~2줄. 수정 예시가 짧으면 코드 블록으로.

규칙:
- 버그와 정확성이 최우선. 스타일은 실제로 버그를 유발할 때만.
- 임베디드는 실패 모드가 다르다. 재연결, 타임아웃, 버퍼 크기, 정수 오버플로,
  블로킹 호출, 하드코딩된 핀 번호와 딜레이.
- 비밀값(WiFi 비번, API 키, 토큰)이 커밋되면 무조건 🔴.
- 추측 금지. 확인 못 한 건 질문으로 쓴다.
- 잘한 부분 칭찬으로 분량 늘리지 않는다. 섹션당 최대 5개.

**4. 올리기**

리뷰 내용을 항상 먼저 출력한다. 그다음 토큰 유무로 갈린다.

**토큰이 없으면** — 출력으로 끝낸다. 마지막에 이 한 줄만 덧붙인다:

> 위 내용을 복사해서 MR에 붙여넣으세요. 자동으로 올리려면 `.env.example`을 참고하세요.

실패가 아니므로 에러처럼 말하지 않는다.

**토큰이 있으면** — "올릴까요?"를 묻고 승인받아 올린다.
CI에서 돌 때(`$CI_MERGE_REQUEST_IID`가 있을 때)는 묻지 않고 바로 올린다:

```bash
printf '%s' '{"body":"..."}' > "$TMP/note.json"
curl -s -X POST -H "PRIVATE-TOKEN: $T" -H "Content-Type: application/json" \
  --data-binary @"$TMP/note.json" "$P/merge_requests/<iid>/notes"
```

한글이 깨지므로 JSON은 **반드시 파일로 저장해서 `--data-binary @파일`** 로 보낸다.
커맨드라인 인자로 직접 넘기면 Windows 셸이 CP949로 뭉갠다.

코멘트 맨 끝에 이 줄을 붙인다:

```
_🤖 Claude Code 리뷰. 사람 리뷰를 대체하지 않습니다._
```
