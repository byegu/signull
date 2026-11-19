"""오경보 진단: 한 학습 세션으로 여러 평가 세션을 채점해 경보를 낸 OTHER 토큰의 '경보 창' 특징 집계를 출력(토큰 값 없음)."""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from bledetect.alert import AlertParams

from . import pairs as P

COLS = ["pdu_frac_ADV_IND", "company_id_present_frac", "service_uuid_present_frac", "tx_power_present_frac",
        "n_obs_max_rx", "n_receivers_seen", "obs_gap_min_ms", "rssi_max_rx", "rssi_rank",
        "per_n", "per_match_frac", "per_short_frac", "pm_n", "pm_match_frac", "pm_short_frac"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", required=True)
    ap.add_argument("--fset", default="inv")
    ap.add_argument("--kn", default="1/1")
    ap.add_argument("--evals", nargs="+", required=True)
    a = ap.parse_args()
    k, n = (int(x) for x in a.kn.split("/"))
    cal = P.Calibrated(a.train, a.fset, k, n, 0.0, 0.5)
    print("thr", round(cal.thr, 4), "pstar", cal.pstar)
    pd.set_option("display.width", 250)
    for b in a.evals:
        tab, gaps = P.load_feat(b), P.load_gaps(b)
        sc = cal.score(tab, gaps)
        ev = P.alerts(tab, sc, cal.thr, AlertParams(k=k, n=n))
        gk = set(tab.loc[tab.y == 1, "src_key"])
        fa = ev[~ev.src_key.isin(gk)]
        tab = P.add_period(tab, gaps, cal.pstar, P.PER + P.PM) if gaps.get("m") is not None else P.add_period(tab, gaps, cal.pstar, P.PER)
        tab["score"] = sc
        print(f"== {b}: FA events {len(fa)} tokens {fa.src_key.nunique()}")
        # 경보 시작 창
        st = fa.merge(tab, left_on=["src_key", "start_ms"], right_on=["src_key", "window_end"], how="left")
        cols = [c for c in COLS if c in st.columns] + ["score"]
        g = tab[(tab.y == 1)]
        out = pd.DataFrame({"FA_start": st[cols].median(), "FA_q10": st[cols].quantile(.1), "FA_q90": st[cols].quantile(.9),
                            "glasses_med": g[cols].median()})
        print(out.round(3).to_string())


if __name__ == "__main__":
    main()
