"""바꾼 줄 커버리지: git diff 로 추가·수정된 줄 중 테스트가 지나가지 않은 줄을 찾는다.

/coverage 커맨드가 부른다. 보고서는 먼저 만들어 둬야 한다.
  BE  backend/build/reports/jacoco/test/jacocoTestReport.xml  (gradlew check jacocoTestReport)
  FE  frontend/coverage/lcov.info                             (npm run coverage)

사용: python .claude/scripts/diff_coverage.py [기준 ref, 기본 origin/develop]
"""
import os, re, subprocess, sys
import xml.etree.ElementTree as ET

BASE = sys.argv[1] if len(sys.argv) > 1 else 'origin/develop'
JACOCO = 'backend/build/reports/jacoco/test/jacocoTestReport.xml'
LCOV = 'frontend/coverage/lcov.info'


def changed_lines():
    out = subprocess.run(['git', 'diff', '-U0', '--no-color', f'{BASE}...HEAD'],
                         capture_output=True, text=True, encoding='utf-8', check=True).stdout
    files, cur = {}, None
    for ln in out.splitlines():
        if ln.startswith('+++ '):
            cur = ln[6:] if ln.startswith('+++ b/') else None
        elif ln.startswith('@@') and cur:
            m = re.search(r'\+(\d+)(?:,(\d+))?', ln)
            start, n = int(m[1]), int(m[2] or 1)
            files.setdefault(cur, set()).update(range(start, start + n))
    return files


def jacoco():
    """{repo 경로: {줄: 테스트가 지났는가}} — 실행 가능한 줄만 들어 있다."""
    if not os.path.exists(JACOCO): return None
    res = {}
    for pkg in ET.parse(JACOCO).getroot().iter('package'):
        for sf in pkg.findall('sourcefile'):
            path = f"backend/src/main/java/{pkg.get('name')}/{sf.get('name')}"
            res[path] = {int(l.get('nr')): int(l.get('ci')) > 0 for l in sf.findall('line')}
    return res


def lcov():
    if not os.path.exists(LCOV): return None
    res, cur = {}, None
    for ln in open(LCOV, encoding='utf-8'):
        if ln.startswith('SF:'):
            p = ln[3:].strip().replace('\\', '/')
            cur = res.setdefault('frontend/' + p[p.index('src/'):], {})
        elif ln.startswith('DA:') and cur is not None:
            nr, hits = ln[3:].split(',')[:2]
            cur[int(nr)] = int(hits) > 0
    return res


def ranges(nums):
    nums, out = sorted(nums), []
    for n in nums:
        if out and n == out[-1][1] + 1: out[-1][1] = n
        else: out.append([n, n])
    return ', '.join(f'{a}' if a == b else f'{a}-{b}' for a, b in out)


changed = changed_lines()
reports = {'BE': jacoco(), 'FE': lcov()}
for area, rep in reports.items():
    if rep is None: print(f'{area}: 보고서 없음 (먼저 만들어야 함)')
rows, total, hit = [], 0, 0
for path, lines in sorted(changed.items()):
    rep = reports['BE'] if path.startswith('backend/') else reports['FE'] if path.startswith('frontend/') else None
    if not rep or path not in rep: continue
    exe = {n: rep[path][n] for n in lines if n in rep[path]}  # 바꾼 줄 중 실행 가능한 줄
    if not exe: continue
    miss = [n for n, ok in exe.items() if not ok]
    total, hit = total + len(exe), hit + len(exe) - len(miss)
    rows.append((len(miss) / len(exe), path, len(exe), miss))
if not rows:
    print(f'{BASE}...HEAD 에서 바꾼 줄 중 커버리지 대상(BE main·FE src)이 없습니다.')
    sys.exit()
print(f'바꾼 줄 커버리지: {hit}/{total} = {100 * hit / total:.1f}%  (기준 {BASE})')
for ratio, path, n, miss in sorted(rows, reverse=True):
    print(f'  {100 * (1 - ratio):5.1f}%  {path}  ({n - len(miss)}/{n})' + (f'  안 지난 줄: {ranges(miss)}' if miss else ''))
