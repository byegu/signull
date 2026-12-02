"""pairs.csv → (학습 날짜 × 평가 날짜) 표: 오경보 사건 합/시간, 5 초 재현율. 한 설정(fset, k/n)만."""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from .pairs import date_of
from .summarize import recompute_r5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--fset", required=True)
    ap.add_argument("--kn", required=True)
    ap.add_argument("--delay-s", type=float, default=0.0)
    a = ap.parse_args()
    k, n = (int(x) for x in a.kn.split("/"))
    df = pd.read_csv(Path("runs/oneshot") / a.tag / "pairs.csv")
    df = df[(df.fset == a.fset) & (df.k == k) & (df.n == n)]
    df = recompute_r5(df, a.delay_s)
    df["tr_d"] = df["train"].map(date_of).str[5:]
    df["ev_d"] = df["eval"].map(date_of).str[5:]
    pd.set_option("display.width", 250)
    fa = df.groupby(["tr_d", "ev_d"])["fa_events"].sum().unstack()
    hrs = df.groupby(["tr_d", "ev_d"])["hours"].sum().unstack()
    print("FA/h (rows=train date, cols=eval date)")
    print((fa / hrs).round(1).to_string())
    df["ok"] = df["r5"] * df["n_trials"]
    r = (df.groupby(["tr_d", "ev_d"])["ok"].sum() / df.groupby(["tr_d", "ev_d"])["n_trials"].sum()).unstack()
    print(f"R5 (D={a.delay_s})")
    print(r.round(2).to_string())
    print("FA events by eval session (sum over train)")
    print(df.groupby("eval")["fa_events"].sum().sort_values(ascending=False).head(10).to_string())


if __name__ == "__main__":
    main()
