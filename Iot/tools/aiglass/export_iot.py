"""팀 원격 저장소로 내보내기 (make export-iot DEST=…/S15P31B104/Iot, 2026-11-05) — 실험실을 그대로 다시 세울 수 있게.

실험실 저장소(원본) → 팀 저장소 Iot/ 배치:
  firmware/                       ESP-IDF 프로젝트(빌드 폴더 제외)
  tools/, tests/, Makefile        make 명령(문서 배치는 common.DOCS_LAYOUT 가 docs/ 를 본다)
  .claude/skills/                 연구실 작업 스킬(ai-glasses-research-lab) — Iot/ 에서 Claude Code 를 열면 쓰임
  docs/experiments/ templates/ devices/ knowledge/   실험 설정·양식·장비 기록·지식 노트
  docs/planning/ detail/ README.md AGENTS.md decisions.md   설계 문서
  docs/lab_overview.md            실험실 원본 README, docs/data_format.md 데이터 양식
  data/ results/ reports/         실험실 공유 규칙(.gitignore)대로: 폴더 규칙(AGENTS·README), 원본 출처 PROVENANCE.md,
                                  합성 예시 데이터, 결과 latest·보고서. 실측 원본(jsonl·csv)·results/*/runs 는 안 보냄
  README.md, AGENTS.md, .gitignore   Iot/ 안내·규칙(이 모듈이 생성)

개인정보 거름(G-19 "제3자 토큰 저장 안 함"과 같은 기준): 실험 설정(config.json)에 등록된 토큰(기준 송신원·안경)과 SELFTEST 값만
알려진 토큰이다. 데이터 파일(csv·json)은 모르는 16 hex 토큰이 하나라도 있으면, 문서(md)는 5개를 넘으면 내보내지 않고 목록을 보인다.

관리하는 경로만 원본과 같게 맞춘다(mirror 경로는 원본에 없는 파일을 지움, 산출물 경로 data·results·reports 는 지우지 않음).
실험 키(~/.config/aiglass/keys), backups/ 는 보내지 않는다. git 커밋·푸시는 하지 않는다.
"""

from __future__ import annotations

import filecmp
import re
import shutil
from pathlib import Path

from .common import ROOT, ConfigError

SKIP_DIRS = {"__pycache__", ".pytest_cache", "managed_components", "runs"}
SKIP_SUFFIX = {".pyc", ".key", ".old", ".jsonl", ".pcap", ".pcapng"}
TOKEN_RE = re.compile(r"\b[0-9a-f]{16}\b")
SELFTEST = "29b21ed3e2545eab"
MD_UNKNOWN_MAX = 5

# (원본, 대상, 허용 확장자 None=전부, mirror: 원본에 없는 대상 파일을 지움, 토큰 검사)
TREES = [
    ("firmware", "firmware", None, True, False),
    ("tools", "tools", None, True, False),
    ("tests", "tests", None, True, False),
    (".claude/skills", ".claude/skills", None, True, False),
    ("experiments", "docs/experiments", {".md", ".json"}, True, True),
    ("templates", "docs/templates", None, True, True),
    ("devices", "docs/devices", {".md", ".csv"}, True, True),
    ("knowledge", "docs/knowledge", {".md"}, True, True),
    ("docs/planning", "docs/planning", {".md"}, True, True),
    ("docs/detail", "docs/detail", {".md"}, True, True),
    ("results", "results", None, False, True),
    ("reports", "reports", None, False, True),
]
FILES = [
    ("Makefile", "Makefile"),
    ("README.md", "docs/lab_overview.md"),
    ("docs/README.md", "docs/README.md"),
    ("docs/AGENTS.md", "docs/AGENTS.md"),
    ("docs/decisions.md", "docs/decisions.md"),
    ("data/README.md", "docs/data_format.md"),
    ("data/README.md", "data/README.md"),
    ("data/AGENTS.md", "data/AGENTS.md"),
]


def _skip_parts(parts: tuple) -> bool:
    return any(x in SKIP_DIRS or x.startswith("build") for x in parts)


def _wanted(p: Path, base: Path, exts: set[str] | None) -> bool:
    if _skip_parts(p.relative_to(base).parts[:-1]):
        return False
    if p.suffix in SKIP_SUFFIX or p.name.startswith("."):
        return False
    return exts is None or p.suffix in exts


def known_tokens() -> set[str]:
    """실험 설정에 등록된 토큰(연구실 소유 기준 송신원·안경) + SELFTEST 기대값."""
    from .common import resolve
    return known_tokens_at(resolve("experiments"))


def token_block(p: Path, known: set[str]) -> int:
    """내보내면 안 되는 모르는 토큰 수(0 이면 통과). 합성 예시 실험은 검사하지 않는다."""
    if "EXP-0000-example" in p.parts or p.suffix not in (".csv", ".json", ".md", ".txt"):
        return 0
    try:
        unknown = set(TOKEN_RE.findall(p.read_text(encoding="utf-8"))) - known
    except UnicodeDecodeError:
        return 0
    limit = MD_UNKNOWN_MAX if p.suffix == ".md" else 0
    return len(unknown) if len(unknown) > limit else 0


def _data_files() -> list[tuple[Path, str]]:
    """data/: 원본 출처 PROVENANCE.md 와 합성 예시 실험만(실험실 .gitignore 와 같은 공유 범위)."""
    out = [(p, f"data/raw/{p.parent.name}/PROVENANCE.md") for p in sorted((ROOT / "data" / "raw").glob("*/PROVENANCE.md"))]
    ex = ROOT / "data" / "raw" / "EXP-0000-example"
    out += [(p, f"data/raw/EXP-0000-example/{p.name}") for p in sorted(ex.glob("*")) if p.is_file() and p.name != "PROVENANCE.md"]
    return out


def plan(dest: Path) -> tuple[list[tuple[Path, Path]], list[Path], list[tuple[Path, int]]]:
    """→ (복사할 [(원본, 대상)], 지울 [대상], 토큰 때문에 뺀 [(원본, 모르는 토큰 수)]) — 내용이 같은 파일은 빼고."""
    copy, delete, blocked = [], [], []
    known = known_tokens()

    def add(s: Path, d: Path, check: bool) -> bool:
        if check:
            n = token_block(s, known)
            if n:
                blocked.append((s, n))
                return False
        if not d.exists() or not filecmp.cmp(s, d, shallow=False):
            copy.append((s, d))
        return True

    for src_rel, dst_rel, exts, mirror, check in TREES:
        src, dst = ROOT / src_rel, dest / dst_rel
        want = set()
        for p in sorted(src.rglob("*")):
            if p.is_file() and _wanted(p, src, exts):
                d = dst / p.relative_to(src)
                if add(p, d, check):
                    want.add(d)
        if mirror and dst.exists():
            for d in sorted(dst.rglob("*")):
                if d.is_file() and d not in want and not _skip_parts(d.relative_to(dst).parts[:-1]):
                    delete.append(d)
    for s_rel, d_rel in FILES:
        add(ROOT / s_rel, dest / d_rel, True)
    for s, d_rel in _data_files():
        add(s, dest / d_rel, True)
    return copy, delete, blocked


def run(dest: str, dry: bool = False) -> None:
    if not dest:
        raise ConfigError("DEST= 가 필요합니다 (예: make export-iot DEST=/home/ssafy/signull/S15P31B104/Iot)")
    d = Path(dest).expanduser().resolve()
    if not d.parent.is_dir():
        raise ConfigError(f"대상의 상위 폴더가 없습니다: {d.parent}")
    if d == ROOT or ROOT in d.parents:
        raise ConfigError("대상이 실험실 저장소 안입니다")
    if not (d.parent / ".git").exists():
        print(f"⚠ {d.parent} 는 git 저장소 루트가 아닙니다(계속 진행)")
    copy, delete, blocked = plan(d)
    gen = generated_files(d)
    print(f"대상 {d}: 복사 {len(copy)}개, 지움 {len(delete)}개, 생성 파일 {len(gen)}개, 개인정보 거름으로 뺌 {len(blocked)}개"
          + (" (미리보기)" if dry else ""))
    for s, n in blocked:
        print(f"  ✗ {s.relative_to(ROOT)} — 설정에 없는 기기 토큰 {n}개(제3자 기기일 수 있음)")
    if dry:
        for s, t in copy[:60]:
            print("  +", t.relative_to(d))
        for t in delete[:60]:
            print("  -", t.relative_to(d))
        return
    for s, t in copy:
        t.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, t)
    for t in delete:
        t.unlink()
    for t, text in gen.items():
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_text(text, encoding="utf-8")
    print("완료. git 은 건드리지 않았습니다 — 팀 저장소에서 브랜치를 만들고 확인 후 커밋하세요.")


def privacy_check() -> int:
    """이 저장소의 공유 대상(results·reports·data PROVENANCE·문서)에서 설정에 없는 토큰이 많은 파일 → 목록, 개수 반환.
    팀 저장소에 커밋하기 전에 make privacy-check. 걸린 파일은 커밋하지 말고 지우거나 집계만 남긴다."""
    from .common import DOC_ROOT, resolve
    known = set(known_tokens_at(resolve("experiments")))
    roots = [ROOT / "results", ROOT / "reports", ROOT / "data" / "raw", DOC_ROOT / "experiments", DOC_ROOT / "knowledge"]
    bad = []
    for r in roots:
        for p in sorted(r.rglob("*")) if r.exists() else []:
            if not p.is_file() or _skip_parts(p.relative_to(r).parts[:-1]) or p.suffix in SKIP_SUFFIX:
                continue
            if r.name == "raw" and p.name != "PROVENANCE.md" and "EXP-0000-example" not in p.parts:
                continue  # 실측 원본은 .gitignore 로 이미 빠짐
            n = token_block(p, known)
            if n:
                bad.append((p, n))
    for p, n in bad:
        print(f"✗ {p.relative_to(ROOT)} — 설정에 없는 기기 토큰 {n}개 → 커밋하지 마세요")
    print(f"개인정보 점검: 걸린 파일 {len(bad)}개" + (" — 통과" if not bad else ""))
    return len(bad)


def known_tokens_at(exp_dir: Path) -> set[str]:
    out = {SELFTEST}
    for c in exp_dir.glob("*/config.json"):
        out |= set(TOKEN_RE.findall(c.read_text(encoding="utf-8")))
    return out


def generated_files(d: Path) -> dict[Path, str]:
    src = Path(__file__).with_name("export_iot_files")
    out = {d / name: (src / name.lstrip(".")).read_text(encoding="utf-8") for name in ("README.md", "AGENTS.md", ".gitignore")}
    out[d / "data" / "processed" / ".gitkeep"] = ""
    return out
