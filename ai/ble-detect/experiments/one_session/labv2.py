"""운영 탐지 번들(lab-v2 등)의 짧은 광고 시행 지연 분석 — 왜 경보가 16–23 초에야 켜지는가.

번들(model.txt·detector.json·alert.json)을 읽기 전용으로 쓰고, build.py 가 만든 시행 창(공통 특징기와 같은 계산)을
번들 어휘로 다시 묶어 점수를 낸 뒤 번들 경보 규칙(k/n, t_hi)으로 첫 경보 시각을 잰다.
주의: lab-v2 는 이 세션들 대부분을 학습에 썼다(표본 안 평가) — 지연 원인 분석용이지 정확도 비교용이 아니다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.alert import AlertParams
from bledetect.features import NA, UNK

from .pairs import alerts, load_trials
from .split import load as load_split


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--subset", default="lock")
    a = ap.parse_args()
    import lightgbm as lgb
    b = Path(a.bundle)
    det = json.loads((b / "detector.json").read_text())
    al = json.loads((b / "alert.json").read_text())
    bst = lgb.Booster(model_file=str(b / "model.txt"))
    feats, cats, thr = det["features"], det.get("categories", {}), float(det["t_hi"])
    rows = []
    for sid in load_split()[a.subset]:
        tr, _ = load_trials(sid)
        X = tr[feats].copy()
        for c in feats:
            if c in cats:
                v = X[c].astype(str).to_numpy(object)
                ok = pd.Series(v).isin(cats[c]).to_numpy()
                X[c] = pd.Categorical(np.where(ok, v, UNK), categories=cats[c])
            else:
                X[c] = X[c].astype(np.float32)
        sc = bst.predict(X)
        tr = tr.assign(score=sc, rel=(tr["window_end"] - tr["trial_start_ms"]) / 1000.0)
        for kn in ((al["k"], al["n"]), (1, 1), (2, 3)):
            ev = alerts(tr, sc, thr, AlertParams(k=kn[0], n=kn[1]))
            first = ev.groupby("src_key")["start_ms"].min() if len(ev) else pd.Series(dtype=float)
            s = tr.groupby("src_key")["trial_start_ms"].first()
            lat = ((first.reindex(s.index).astype(float) - s.astype(float)) / 1000.0).to_numpy()
            for k_, l in zip(s.index, lat):
                g = tr[tr["src_key"] == k_]
                rows.append({"sid": sid, "trial": k_, "kn": f"{kn[0]}/{kn[1]}", "lat": l,
                             "first_win_score": float(g.sort_values("window_end")["score"].iloc[0]),
                             "t_first_cand": float(g.loc[g["score"] >= thr, "rel"].min()) if (g["score"] >= thr).any() else np.nan})
    df = pd.DataFrame(rows)
    out = Path("runs/oneshot/labv2"); out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / f"trials_{a.subset}.csv", index=False)
    print("t_hi", thr, "alert", al["k"], "/", al["n"])
    for kn, g in df.groupby("kn"):
        l = g["lat"].fillna(np.inf).to_numpy()
        f = l[np.isfinite(l)]
        print(kn, "trials", len(l), "detected<=15s", round(np.isfinite(l).mean(), 3),
              "lat p50/p90", np.round(np.percentile(f, [50, 90]), 2) if len(f) else None,
              {D: round(float(np.mean(l + D <= 5)), 3) for D in (1.0, 1.3, 1.7, 2.0)})
    g = df[df["kn"] == f"{al['k']}/{al['n']}"]
    print("첫 후보 창(점수 ≥ t_hi) 시각 p50/p90:", np.nanpercentile(g["t_first_cand"], [50, 90]).round(2),
          " 첫 창 점수 중앙:", round(float(g["first_win_score"].median()), 4),
          " 첫 창 점수 ≥ t_hi 비율:", round(float((g["first_win_score"] >= thr).mean()), 3))


if __name__ == "__main__":
    main()
