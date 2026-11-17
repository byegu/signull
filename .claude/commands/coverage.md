---
description: BE(JaCoCo)·FE(vitest) 테스트 커버리지를 재고, 이번 브랜치에서 바꾼 줄 중 테스트가 안 지나간 곳을 찾는다
---

# 커버리지 측정

인자: `$ARGUMENTS`
- 비어 있으면 BE·FE 둘 다 잰다.
- `be` 또는 `fe`면 그쪽만 잰다.
- `origin/develop` 같은 ref를 함께 주면 바꾼 줄 비교 기준으로 쓴다. 기본은 `origin/develop`.

## 순서

**1. 기준 맞추기**

`git fetch origin develop`을 실행하고 현재 브랜치와 `git status --short`를 확인한다.
커밋하지 않은 변경도 측정에는 들어가지만, 바꾼 줄 비교(`base...HEAD`)에는 커밋된 것만 잡힌다. 미커밋 변경이 있으면 결과와 함께 알린다.

**2. 측정**

BE는 `backend/`에서 실행한다. Windows는 `gradlew.bat`을 쓴다.

```bash
./gradlew --console=plain check jacocoTestReport
```

- `check`는 Docker의 실제 PostgreSQL 통합 테스트까지 돈다. Docker가 없으면 실패한다.
- 이때 통합 테스트를 빼고 `test jacocoTestReport`로 단위 테스트만 재지 않는다. 사용자가 원하면 그렇게 하되, 결과에 **단위 테스트만**이라고 분명히 적는다. BE 커버리지 대부분이 통합 테스트에서 나오므로 숫자가 크게 낮아진다.
- 전체 값: `build/reports/jacoco/test/jacocoTestReport.xml` 루트의 `<counter type="LINE">`, `<counter type="BRANCH">`.

FE는 `frontend/`에서 실행한다. `node_modules`가 없으면 먼저 `npm ci`.

```bash
npm run coverage
```

- 전체 값: 출력 끝 `Coverage summary`의 Lines·Branches.
- 3D 화면(`components/Room3D.tsx`)은 `vite.config.ts`의 `coverage.exclude`로 계산에서 빠져 있다. 보고할 때 "3D 제외"라고 적는다.

**테스트가 실패하면 커버리지를 보고하지 않는다.** 실패한 테스트 이름과 원인을 먼저 보고한다.
건너뛴 테스트(skipped)는 개수와 이유를 따로 적고, 통과로 세지 않는다.

**3. 바꾼 줄 커버리지**

레포 루트에서 실행한다.

```bash
python .claude/scripts/diff_coverage.py <기준 ref>
```

이번 브랜치에서 추가·수정한 줄 중 실행 가능한 줄만 골라, 테스트가 지나갔는지 파일별로 보여 준다.
전체 %보다 이게 중요하다. 안 지난 줄이 있는 파일은 Read로 그 줄을 열어 무슨 코드인지 확인한다(오류 처리, 분기, 화면 렌더링 등).

**4. 보고**

```markdown
## 커버리지
| 영역 | 줄 | 분기 | 테스트 |
|---|---|---|---|
| BE (단위+통합) | 96.5% | 80.8% | 481 통과 · 3 건너뜀 |
| FE (vitest) | 38.4% | 27.1% | 335 통과 |

## 바꾼 줄 (기준 origin/develop)
바꾼 줄 커버리지 N/M = X%
- `파일:줄` — 안 지난 코드가 무엇인지 한 줄, 테스트를 붙일 만한지
```

- 바꾼 줄에서 테스트가 안 지난 것만 짚는다. 원래부터 낮은 파일 전체를 늘어놓지 않는다.
- 테스트를 추가할지는 사용자에게 묻는다. 커버리지 숫자를 올리려고 의미 없는 테스트를 만들지 않는다.
- 커버리지 최소 기준은 팀이 정하지 않았다. "기준 미달" 같은 판정을 하지 않는다.
- 보고서 위치를 함께 알린다: BE `backend/build/reports/jacoco/test/html/index.html`, FE `frontend/coverage/index.html`.
