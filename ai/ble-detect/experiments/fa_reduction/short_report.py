"""short_exposure_*.json / rows → runs/fa/results/short_report.md (집계만)."""
import json
import sys

import pandas as pd

from .analyze import RROOT

EXPS = ["B0", "E2_w20", "E2_w30", "E4_history", "C_w30_history"]


def main():
    L = []
    ns = ["3", "5", "10", "20", "30", "60", "full"]
    for b in (1.0, 5.0):
        L.append(f"\n#### 예산 {b:g} /h, 경보 3/5 — 탐지/28 [95% CI] · TTFA p50 s (t0 기준)\n")
        L.append("| 변형 | FA/h | " + " | ".join(f"N={n}" for n in ns) + " |")
        L.append("|---|---|" + "---|" * len(ns))
        for e in EXPS:
            r = json.loads((RROOT / f"short_exposure_{e}.json").read_text())
            s = {str(x["N"]): x for x in r["summary"] if x["kn"] == "3/5" and x["budget"] == b}
            L.append(f"| {e} | {s['full']['fa_per_h']:.1f} | " + " | ".join(
                f"{s[n]['detected']} [{s[n]['det_ci95'][0]:.0f}–{s[n]['det_ci95'][1]:.0f}] · {s[n]['ttfa_p50']:.1f}" for n in ns) + " |")
    r = json.loads((RROOT / "short_exposure_B0.json").read_text())
    L.append("\n#### B0 경보 규칙 민감도 — 탐지/28 · TTFA p50 s (VAL 에서 규칙별로 임계값 다시 선택)\n")
    L.append("| k/n | 예산 | FA/h (사건) | " + " | ".join(f"N={n}" for n in ns) + " |")
    L.append("|---|---|---|" + "---|" * len(ns))
    for kn in ("3/5", "2/3", "1/1"):
        for b in (1.0, 5.0):
            s = {str(x["N"]): x for x in r["summary"] if x["kn"] == kn and x["budget"] == b}
            L.append(f"| {kn} | {b:g} | {s['full']['fa_per_h']:.1f} ({s['full']['fa_other_events']}) | " +
                     " | ".join(f"{s[n]['detected']} · {s[n]['ttfa_p50']:.1f}" for n in ns) + " |")
    # 세션 시작 때 광고 중이 아니던 세션만(t0 가 실제 첫 광고에 가까움)
    L.append("\n#### 시작 때 광고 중이 아니던 세션만(t0 − 세션 첫 관측 > 10 s), 3/5 @5 /h — 탐지/대상\n")
    L.append("| 변형 | " + " | ".join(f"N={n}" for n in ns) + " |")
    L.append("|---|" + "---|" * len(ns))
    for e in EXPS:
        d = pd.read_csv(RROOT / f"short_exposure_rows_{e}.csv")
        d = d[(d["kn"] == "3/5") & (d["budget"] == 5.0) & (~d["pre_advertising"])]
        L.append(f"| {e} | " + " | ".join(f"{int(g['detected'].sum())}/{len(g)}" for n in ns
                                           for g in [d[d["N"].astype(str) == n]]) + " |")
    d = pd.read_csv(RROOT / "short_exposure_rows_B0.csv")
    d = d[(d["kn"] == "3/5") & (d["budget"] == 5.0)]
    L.append("\n안경 관측 길이 < N 인 세션 수(자르기 무효): " + ", ".join(
        f"N={n}: {int((d[d['N'].astype(str) == n]['span_s'] < float(n)).sum())}" for n in ns[:-1]))
    L.append(f"\n세션 시작 때 이미 광고 중: {r['pre_advertising_sessions']}/{r['sessions']}, 안경 관측 길이 s(최소/p10/p50/p90/최대): "
             + " / ".join(f"{x:.0f}" for x in r["span_s_quantiles"]))
    (RROOT / "short_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    sys.exit(main())
