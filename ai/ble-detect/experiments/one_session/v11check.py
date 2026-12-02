"""실측 한 세션 확인: featurizer-1.1.0 오프라인(transform_session) == 실시간(transform_at) == 실험 경로(build + add_period).

    PYTHONPATH=. python -m experiments.one_session.v11check EXP-020-wknn-map/20261117T083540Z
실시간 버퍼 = (E − 창 − cap − 1 s, E] (glasspipe 탐지기 keep_ms 와 같음).
"""
from __future__ import annotations

import sys

import numpy as np

from bledetect.config import load_config
from bledetect.features import OBS_INPUT_COLUMNS, Featurizer
from bledetect.windows import load_session_obs, session_end_ms


def main(sid: str, n_ticks: int = 120) -> int:
    cfg = load_config()
    df = load_session_obs(cfg, sid, columns=list(OBS_INPUT_COLUMNS) + ["t_rx_dev_ms"])
    fc = dict(cfg["features"]) | {"use_rssi": True, "rssi_spread": True, "period_pstar_ms": 1005.0,
                                  "rssi_rank": True, "n_rx_installed": 4}
    f = Featurizer(cfg["window"], fc).fit([df])
    off = f.transform_session(df, session_end_ms(df, f.p.hop_ms))
    print("version", f.version, "windows", len(off["window_end"]))
    cols = list(f.numeric_features)
    otab = off["tabular"].assign(src_key=off["src_key"], window_end=off["window_end"]).set_index(["src_key", "window_end"])
    t = df["t_aligned_ms"].to_numpy()
    keep = f.p.window_ms + f.p.cap_ms + 1000
    ends = np.unique(off["window_end"])
    sel = np.sort(np.random.default_rng(0).choice(ends, size=min(n_ticks, len(ends)), replace=False))
    bad = n = 0
    for e in sel:
        on = f.transform_at(df[(t > e - keep) & (t <= e)], int(e))
        a = on["tabular"][cols].to_numpy(np.float64)
        b = otab.loc[list(zip(on["src_key"], on["window_end"])), cols].to_numpy(np.float64)
        eq = (a == b) | (np.isnan(a) & np.isnan(b))
        bad += int((~eq).sum())
        n += a.size
        if (~eq).any():
            ii, jj = np.nonzero(~eq)
            for i, j in list(zip(ii, jj))[:5]:
                print("  불일치", int(e), cols[j], "실시간", a[i, j], "오프라인", b[i, j])
    print("실시간 vs 오프라인 칸", n, "불일치", bad)
    from . import pairs as P
    tab = P.add_period(P.load_feat(sid), P.load_gaps(sid), 1005.0, P.PER + P.PM)
    m = tab.set_index(["src_key", "window_end"])
    pc = P.PER + P.PM + ["rssi_rank"]
    x = otab[pc].to_numpy(np.float64)
    y = m.loc[otab.index, pc].to_numpy(np.float64)
    eq = (x == y) | (np.isnan(x) & np.isnan(y))
    print("특징기 vs 실험 경로 칸", x.size, "불일치", int((~eq).sum()),
          {c: int((~eq[:, i]).sum()) for i, c in enumerate(pc) if (~eq[:, i]).any()})
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
