"""오경보 원인 분류(덤프): 규칙 V12(증거 규칙 없음, RSSI 거르기 없음, 1/1) 에서 경보를 시작한 OTHER 창과
안경 시행의 첫 경보 창을 같은 특징으로 비교한다. 토큰 값은 출력하지 않는다."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from .pairs import date_of, sid_file

COLS = ["raw", "rssi_max_rx", "rssi_rank", "rssi_rx_spread_db", "n_receivers_seen", "n_obs_max_rx", "pm_n", "per_n",
        "time_since_last_obs_ms"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--thr-min", type=float, default=0.9)
    a = ap.parse_args()
    root = Path("runs/oneshot") / a.tag
    pairs = pd.read_csv(root / "pairs.csv")
    fa, gl = [], []
    for _, row in pairs.iterrows():
        name = (f"{sid_file(row['train'])[:-8]}__TO__{sid_file(row['eval'])[:-8]}__{row['fset']}_{row['gate']}_"
                f"{row['k']}{row['n']}.parquet")
        d = pd.read_parquet(root / "dump" / name)
        thr = max(row["thr"], a.thr_min)
        d = d[d["ok_shape"] & (d["raw"] >= thr)]
        f = d[(d["kind"] == "full") & (d["y"] == 0)].sort_values("window_end").groupby("src_key").head(1)
        f = f.assign(eval_date=date_of(row["eval"]), same=date_of(row["train"]) == date_of(row["eval"]))
        fa.append(f)
        t = d[d["kind"] == "trial"].sort_values("window_end").groupby("src_key").head(1)
        gl.append(t)
    fa, gl = pd.concat(fa), pd.concat(gl)
    pd.set_option("display.width", 200)
    out = pd.DataFrame({"FA_q10": fa[COLS].quantile(.1), "FA_med": fa[COLS].median(), "FA_q90": fa[COLS].quantile(.9),
                        "G_q10": gl[COLS].quantile(.1), "G_med": gl[COLS].median(), "G_q90": gl[COLS].quantile(.9)})
    print("FA first windows", len(fa), " glasses first-candidate windows", len(gl))
    print(out.round(3).to_string())
    print("FA by eval date:", fa["eval_date"].value_counts().to_dict())
    # 수신기 수·순위 분리력
    for c, v in (("n_receivers_seen", [2, 3, 4]), ("rssi_rank", [0.7, 0.8, 0.9])):
        for x in v:
            print(f"{c} >= {x}: FA kept {np.mean(fa[c] >= x):.3f}, glasses kept {np.mean(gl[c] >= x):.3f}")


if __name__ == "__main__":
    main()
