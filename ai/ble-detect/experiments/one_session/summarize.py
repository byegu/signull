"""pairs.csv → 설정별 요약(전체 쌍 / 다른 날짜 쌍). 지표 정의는 pairs.py 머리말과 docs/ONE_SESSION.md §1.

- R5(쌍) = 그 쌍 B 의 짧은 광고 시행 중 5 초 안 경보 비율. 모음 R5 = 모든 쌍 시행 합으로 낸 비율.
- P(쌍) = 안경 경보(0/1) / (안경 경보 + OTHER 경보 사건). 경보가 하나도 없으면 0 으로 둔다(놓친 것).
- 판정 지표 acc = min(P, R5) (쌍별), 목표 = 모음 P ≥ 0.9 그리고 모음 R5 ≥ 0.9.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def recompute_r5(df: pd.DataFrame, delay_s: float, limit_s: float = 5.0) -> pd.DataFrame:
    """저장된 시행 지연 목록으로 서버 지연 D 를 바꿔 R5 를 다시 계산."""
    def f(s):
        if not isinstance(s, str):
            return np.nan, 0
        v = np.array([float(x) if x else np.inf for x in s.split(";")])
        return float(np.mean(v + delay_s <= limit_s)), len(v)
    r = df["lat_list"].map(f)
    df = df.copy()
    df["r5"] = [x[0] for x in r]
    df["n_trials"] = [x[1] for x in r]
    return df


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for c, dv in (("gate", "none"), ("floor", 0.5)):
        if c not in df.columns:
            df = df.assign(**{c: dv})
    for (fset, k, n, gate, floor), g in df.groupby(["fset", "k", "n", "gate", "floor"]):
        for scope, h in (("all", g), ("cross_date", g[~g["same_date"]]), ("same_date", g[g["same_date"]])):
            if not len(h):
                continue
            prec = h["precision"].fillna(0.0)
            acc = np.minimum(prec, h["r5"])
            ok_trials = (h["r5"] * h["n_trials"]).sum()
            rows.append({
                "fset": fset, "kn": f"{k}/{n}", "gate": gate, "floor": floor, "scope": scope, "pairs": len(h),
                "R5_pooled": ok_trials / h["n_trials"].sum(),
                "R5_med": h["r5"].median(), "R5_min": h["r5"].min(),
                "P_pooled": h["glasses_detected"].sum() / max(h["glasses_detected"].sum() + h["fa_events"].sum(), 1),
                "P_med": prec.median(), "P_min": prec.min(),
                "acc_med": acc.median(), "acc_min": acc.min(), "acc_ge_0.9_frac": float((acc >= 0.9).mean()),
                "FA_per_h": h["fa_events"].sum() / h["hours"].sum(),
                "pairs_with_FA": int((h["fa_events"] > 0).sum()),
                "glasses_full_det": h["glasses_detected"].mean(),
                "lat_p50_med_s": h["lat_p50_s"].median(), "lat_max_s": h["lat_max_s"].max(),
                "a_fail": int((~h["a_ok"].astype(bool)).sum()),
            })
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tags", nargs="+")
    ap.add_argument("--delay-s", type=float, default=None, help="R5 를 이 서버 지연으로 다시 계산")
    a = ap.parse_args()
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    for t in a.tags:
        df = pd.read_csv(Path("runs/oneshot") / t / "pairs.csv")
        if a.delay_s is not None:
            df = recompute_r5(df, a.delay_s)
        s = summarize(df)
        print(f"== {t} (D={a.delay_s})")
        print(s.round(3).to_string(index=False))


if __name__ == "__main__":
    sys.exit(main())
