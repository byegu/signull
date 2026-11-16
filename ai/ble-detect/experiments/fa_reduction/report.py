"""runs/fa/results/*.json → runs/fa/results/report.md (문서에 옮길 집계 표). 토큰 값 없음."""

import json
import sys
from pathlib import Path

import pandas as pd

from .analyze import RROOT

ORDER = ["B0", "E1_post", "E2_w20", "E2_w30", "E3a_bare", "E3b_mined", "E4_history", "E5_rssi", "C_w30_history", "C_w30_history+E1"]
POINTS = ["P1", "P2@1", "P2@5"]


def f(x, d=2):
    return "—" if x is None else (f"{x:.{d}f}" if isinstance(x, (int, float)) else str(x))


def main():
    L = []
    res = {e: json.loads((RROOT / f"{e}.json").read_text()) for e in ORDER if (RROOT / f"{e}.json").exists()}
    L.append("| 실험 | 운용점 | FA/h [95% CI] (사건) | 탐지 /28 | TTFA p50/p90 s | 놓침(관측 길이 s) | 창 P / R | ΔFA/h vs B0 [짝 95% CI] | 개선 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for e, r in res.items():
        for pt in POINTS:
            x = r.get(pt)
            if not x:
                continue
            ci = x.get("fa_ci95") or [None, None]
            dci = x.get("delta_ci95")
            delta = "—" if dci is None else f"{x['delta_fa_per_h']:+.2f} [{dci[0]:+.2f}, {dci[1]:+.2f}]"
            imp = "—" if "improved" not in x else ("**예**" if x["improved"] else "증거 없음")
            if e == "E1_post" and pt == "P1":
                delta, imp = "(교환 관계 표)", "—"
            miss = ", ".join(f"{m:.0f}" for m in x.get("misses_censor_s", [])) or "0"
            L.append(f"| {e} | {pt} | {f(x['fa_per_h'])} [{f(ci[0])}, {f(ci[1])}] ({x['fa_events']}) | "
                     f"{x['detected']}/{x['n_glasses_sessions']} | {f(x['ttfa_p50'], 1)} / {f(x['ttfa_p90'], 1)} | {miss} | "
                     f"{f(x['win_precision'], 3)} / {f(x['win_recall'], 3)} | {delta} | {imp} |")
    p = RROOT / "E1_post_tradeoff.csv"
    p = p if p.exists() else RROOT / "E1_tradeoff.csv"
    if p.exists():
        t = pd.read_csv(p).sort_values(["P1_fa_per_h", "ttfa_p50"])
        L.append("\n### E1 교환 관계(P1, 기술용 — TEST 로 고른 임계값, 다중 비교 보정 없음)\n")
        L.append("| k/n | 최소 나이 s | EWMA α | P1 FA/h (사건) | 탐지 | TTFA p50/p90 s | ΔFA [짝 95% CI] |")
        L.append("|---|---|---|---|---|---|---|")
        for r in t.itertuples():
            d = json.loads(r.P1_delta_ci95) if isinstance(r.P1_delta_ci95, str) and r.P1_delta_ci95.startswith("[") else r.P1_delta_ci95
            L.append(f"| {r.k}/{r.n} | {r.min_age_s} | {r.ewma_alpha} | {r.P1_fa_per_h:.2f} ({r.P1_fa_events}) | {r.P1_detected} | "
                     f"{f(r.ttfa_p50, 1)} / {f(r.ttfa_p90, 1)} | [{d[0]:+.2f}, {d[1]:+.2f}] |")
    if "E1_post" in res:
        L.append("\n### E1 폴드·예산별 VAL 선택\n")
        L.append("| 폴드@예산 | 선택 (k, n, 나이 s, α) | VAL 탐지 | VAL FA 사건 |")
        L.append("|---|---|---|---|")
        for k, v in res["E1_post"]["selection"].items():
            L.append(f"| {k} | {tuple(v['cfg'])} | {v['val_det']} | {v['val_fa']} |")
    (RROOT / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    sys.exit(main())
