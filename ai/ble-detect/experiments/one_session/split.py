"""개발/잠금 세션 분할(2026-11-19 고정, R7 부터 적용). 쌍은 학습·평가가 같은 묶음 안에 있을 때만 만든다.

규칙: 평가 대상 28 세션(C3, 안경 창 ≥ 20)을 날짜별 시각순으로 놓고 번갈아 dev, lock, dev, ... 로 나눈다
→ 날짜마다 양쪽에 세션이 있어 '다른 날짜' 쌍이 양쪽에 생긴다. 설정 고르기는 dev 쌍만, 최종 수치는 lock 쌍만.
주의: R1–R6(t0–t5)는 28 세션 전체를 보며 설정을 골랐으므로 lock 세션도 이미 본 적이 있다(오염 — 문서에 명시).
"""
from __future__ import annotations

import json
from pathlib import Path

from .pairs import DDIR, date_of, sessions

SPLIT_FILE = Path(__file__).with_name("split_20261119.json")


def make() -> dict:
    sel = [d["session_id"] for d in sessions()
           if d["n_glasses_windows"] >= 20 and not d["session_id"].startswith("EXP-010")]
    by_date: dict[str, list[str]] = {}
    for s in sorted(sel, key=lambda x: x.split("/")[1]):
        by_date.setdefault(date_of(s), []).append(s)
    dev, lock = [], []
    for _, ss in sorted(by_date.items()):
        for i, s in enumerate(ss):
            (dev if i % 2 == 0 else lock).append(s)
    return {"dev": dev, "lock": lock, "rule": "날짜별 시각순 번갈아(dev 먼저)"}


def load() -> dict:
    return json.loads(SPLIT_FILE.read_text())


if __name__ == "__main__":
    if SPLIT_FILE.exists():
        raise SystemExit(f"{SPLIT_FILE} 이미 있음 — 고정 분할은 다시 만들지 않는다")
    d = make()
    SPLIT_FILE.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    print(len(d["dev"]), len(d["lock"]))
