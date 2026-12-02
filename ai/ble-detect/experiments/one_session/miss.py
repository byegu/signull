"""시행 놓침 원인(덤프): 마감 (창 끝 − s ≤ 5 − D) 안의 창들에서 어떤 조건이 하나도 통과하지 못했는지 센다."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from .pairs import sid_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--delay-s", type=float, default=1.5)
    a = ap.parse_args()
    root = Path("runs/oneshot") / a.tag
    pairs = pd.read_csv(root / "pairs.csv")
    cnt = {}
    n = 0
    for _, row in pairs.iterrows():
        name = (f"{sid_file(row['train'])[:-8]}__TO__{sid_file(row['eval'])[:-8]}__{row['fset']}_{row['gate']}_"
                f"{row['k']}{row['n']}.parquet")
        d = pd.read_parquet(root / "dump" / name)
        d = d[d["kind"] == "trial"]
        d = d[d["window_end"] - d["trial_start_ms"] <= (5 - a.delay_s) * 1000]
        for k, g in d.groupby("src_key"):
            n += 1
            sc = g["raw"] >= row["thr"]
            sh, ev, rs = g["ok_shape"], g["ok_ev"], g["ok_rssi"]
            if (sc & sh & ev & rs).any():
                key = "detected"
            elif not len(g):
                key = "no_window"
            else:
                fails = []
                for nm, m in (("score", sc), ("shape", sh), ("ev", ev), ("rssi", rs)):
                    others = [x for x in (sc, sh, ev, rs) if x is not m]
                    alt = np.logical_and.reduce([o.to_numpy() for o in others])
                    if alt.any():
                        fails.append(nm)   # 이것만 풀면 통과
                key = "only:" + "+".join(fails) if fails else "multiple"
            cnt[key] = cnt.get(key, 0) + 1
    print("trials", n)
    for k, v in sorted(cnt.items(), key=lambda x: -x[1]):
        print(f"{k:20s} {v:6d} {v / n:.3f}")


if __name__ == "__main__":
    main()
