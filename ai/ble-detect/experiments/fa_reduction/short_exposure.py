"""짧은 노출 평가: 안경 토큰 관측을 첫 관측 t0 부터 N 초만 남기고 다시 특징·점수·경보. docs/FA_EXPERIMENTS.md §9.

- 재학습 없음: 첫 실행에서 부스터를 저장하지 않아, 같은 결정적 학습을 다시 하고 저장된 VAL·TEST 점수와 완전히 같은
  모델만 쓴다(runs/fa/models/<exp>/<fold>.txt 로 저장).
- 특징은 토큰별 독립 → 안경 토큰 관측만 넣어 그 토큰의 창을 다시 만든다(오프라인 `Featurizer.transform_session`).
- 경보도 토큰별 독립 → OTHER 사건은 저장된 점수로 한 번, 안경 사건은 N 마다. N=3 에서 전체 합친 표로 OTHER 사건 수가
  같은지 따로 확인한다.
출력(gitignore): runs/fa/results/short_exposure_<exp>.json, short_exposure_rows.csv.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.compare import _choose
from bledetect.config import load_config
from bledetect.features import OBS_INPUT_COLUMNS, Featurizer
from bledetect.schema import GLASSES

from . import analyze as A
from .train_eval import EXPERIMENTS, KEYS, SROOT, WROOT, score, train

CFG = load_config()
DDIR = Path(CFG["paths"]["data_dir"])
MROOT = Path("runs/fa/models")
NS = [3, 5, 10, 20, 30, 60, None]          # None = full
KN_SENS = [(3, 5), (2, 3), (1, 1)]
PRE_ADV_S = 10.0                            # t0 − 세션 첫 관측 ≤ 10 s → '시작 때 이미 광고 중'


def truncate_glasses(obs: pd.DataFrame, glasses_src: str, n_s: float | None) -> tuple[pd.DataFrame, int]:
    """안경 토큰 관측만 [t0, t0+N] 으로 자른다(모든 수신기 같은 기준). 다른 토큰 행은 그대로.

    t0 = 안경 토큰의 첫 관측(정확한 반복 보고 제외) t_aligned_ms. n_s=None 이면 자르지 않는다.
    """
    is_g = obs["src_key"].astype(str).to_numpy() == glasses_src
    ok = is_g.copy()
    if "is_exact_dup" in obs.columns:
        ok &= ~obs["is_exact_dup"].fillna(False).astype(bool).to_numpy()
    t = obs["t_aligned_ms"].to_numpy()
    if not ok.any():
        raise ValueError("안경 토큰 관측이 없습니다")
    t0 = int(t[ok].min())
    if n_s is None:
        return obs, t0
    keep = ~is_g | ((t >= t0) & (t <= t0 + int(round(n_s * 1000))))
    return obs[keep], t0


def get_model(exp: str, fold: str):
    """저장 부스터를 읽거나, 같은 결정적 학습을 다시 해 저장 점수와 완전히 같은지 확인한 뒤 저장."""
    import lightgbm as lgb
    spec = EXPERIMENTS[exp]
    feats = spec["features"]
    p = MROOT / exp / f"{fold}.txt"
    if p.exists():
        return lgb.Booster(model_file=str(p)), feats
    wd = WROOT / spec["variant"] / fold
    cols = list(dict.fromkeys(KEYS + feats))
    tr = pd.read_parquet(wd / "train.parquet", columns=cols + ["in_b0"])
    tr = tr[tr["in_b0"].to_numpy()].reset_index(drop=True)
    va = pd.read_parquet(wd / "val.parquet", columns=cols)
    with A_slot():
        bst, _ = train(tr, va, feats, bool(spec.get("allow_rssi", False)))
    del tr
    p.parent.mkdir(parents=True, exist_ok=True)
    bst.save_model(str(p))
    bst = lgb.Booster(model_file=str(p))  # 저장·다시 읽은 모델로 확인
    sv = score(bst, va, feats)
    ref_v = pd.read_parquet(SROOT / exp / f"{fold}_val.parquet", columns=["score"])["score"].to_numpy()
    te = pd.read_parquet(wd / "test.parquet", columns=cols)
    st = score(bst, te, feats)
    ref_t = pd.read_parquet(SROOT / exp / f"{fold}_test.parquet", columns=["score"])["score"].to_numpy()
    if not (np.array_equal(sv, ref_v) and np.array_equal(st, ref_t)):
        p.unlink()
        raise RuntimeError(f"재학습 점수가 저장 점수와 다름: {exp}/{fold}")
    return bst, feats


def A_slot():
    from .train_eval import Slot
    return Slot()


def glasses_windows(exp: str, fold: str, bst, feats, sessions: list[str], gl_src: dict) -> dict:
    """세션별 안경 토큰 창 점수(N 마다) + 메타(t0, 관측 길이, 시작 때 광고 중)."""
    f = Featurizer.load(WROOT / EXPERIMENTS[exp]["variant"] / fold / "featurizer.json")
    out = {n: [] for n in NS}
    meta = []
    for sid in sessions:
        path = DDIR / "obs" / f"{sid}.parquet"
        tall = pd.read_parquet(path, columns=["t_aligned_ms", "is_exact_dup"])
        tall = tall[~tall["is_exact_dup"].fillna(False)]["t_aligned_ms"]
        end_max = -(-max(int(tall.max()), 1) // f.p.hop_ms) * f.p.hop_ms   # windows.session_end_ms 와 같은 식
        g = pd.read_parquet(path, columns=list(OBS_INPUT_COLUMNS), filters=[("src_key", "==", gl_src[sid])])
        g = g.sort_values(["t_aligned_ms", "receiver_id"], kind="stable").reset_index(drop=True)
        _, t0 = truncate_glasses(g, gl_src[sid], None)
        gnd = g[~g["is_exact_dup"].fillna(False)]
        meta.append({"session_id": sid, "t0": t0, "span_s": (int(gnd["t_aligned_ms"].max()) - t0) / 1000.0,
                     "pre_advertising": (t0 - int(tall.min())) / 1000.0 <= PRE_ADV_S})
        for n in NS:
            gt, _ = truncate_glasses(g, gl_src[sid], n)
            o = f.transform_session(gt, end_max)
            if not len(o["window_end"]):
                continue
            sc = score(bst, o["tabular"], feats)
            out[n].append(pd.DataFrame({"session_id": sid, "src_key": o["src_key"].astype(str),
                                        "window_end": o["window_end"], "y_class": GLASSES, "device_state": None,
                                        "score": sc}))
    return {n: pd.concat(v, ignore_index=True) for n, v in out.items()}, pd.DataFrame(meta)


def _prep(df, fold):
    return A.prep(df.assign(fold=fold))


def gl_events(dg: pd.DataFrame, thr: float, p) -> dict:
    """세션별 안경 첫 경보 시작(ms) 또는 None."""
    if not np.isfinite(thr) or not len(dg):
        return {}
    ev = A.events_at(dg, dg["score"].to_numpy(float), thr, p)
    if not len(ev):
        return {}
    first = ev.groupby("tok")["start_ms"].min()
    tt = dg.groupby("tok")["session_id"].first().astype(str)
    return {tt[t]: int(v) for t, v in first.items()}


def other_fa(dt_other: pd.DataFrame, thr: float, p) -> int:
    if not np.isfinite(thr):
        return 0
    return int(len(A.events_at(dt_other, dt_other["score"].to_numpy(float), thr, p)))


def thresholds(exp: str, kn) -> dict:
    """폴드·예산별 VAL 임계값. 3/5 는 §3 결과 그대로, 다른 k/n 은 같은 규칙으로 VAL 에서 다시."""
    if tuple(kn) == (3, 5):
        r = json.loads((A.RROOT / f"{exp}.json").read_text())
        return {(f, b): float(r[f"P2@{b:g}"]["per_fold"][f]["threshold"]) for f in A.FOLDS for b in A.BUDGETS}
    p = A.alert_params(*kn)
    out = {}
    for f in A.FOLDS:
        dv = A.load_scores(exp, "val", [f])
        hv = sum(A.HOURS[x] for x in dv["session_id"].astype(str).unique())
        scan = A.val_scan(dv, dv["score"].to_numpy(float), p, hv)
        for b in A.BUDGETS:
            out[(f, b)] = float(_choose(scan, b)["threshold"])
    return out


def run(exp: str, kns=((3, 5),), check_fa: bool = True) -> dict:
    t_start = time.time()
    labels = pd.read_parquet(DDIR / "labels" / "src_labels.parquet", columns=["session_id", "src_key", "label"])
    gl_src = dict(labels[labels["label"] == GLASSES][["session_id", "src_key"]].astype(str).itertuples(index=False))
    thr = {kn: thresholds(exp, kn) for kn in kns}
    rows, metas, checks = [], [], []
    for f in A.FOLDS:
        bst, feats = get_model(exp, f)
        dt = pd.read_parquet(SROOT / exp / f"{f}_test.parquet")
        sessions = sorted(dt.loc[dt["y_class"] == GLASSES, "session_id"].astype(str).unique())
        gw, meta = glasses_windows(exp, f, bst, feats, sessions, gl_src)
        metas.append(meta)
        # N=full == 저장 점수 확인
        ref = dt[dt["y_class"] == GLASSES].sort_values(["session_id", "src_key", "window_end"]).reset_index(drop=True)
        new = gw[None].sort_values(["session_id", "src_key", "window_end"]).reset_index(drop=True)
        same_full = bool(len(ref) == len(new) and np.array_equal(ref["window_end"].to_numpy(), new["window_end"].to_numpy())
                         and np.array_equal(ref["score"].to_numpy(), new["score"].to_numpy()))
        oth = _prep(dt[dt["y_class"] != GLASSES].reset_index(drop=True), f)
        for kn in kns:
            p = A.alert_params(*kn)
            for b in A.BUDGETS:
                t = thr[kn][(f, b)]
                fa = other_fa(oth, t, p)
                if check_fa and kn == kns[0]:  # N=3 으로 전체 합친 표에서도 OTHER 사건 수가 같은지
                    comb = _prep(pd.concat([dt[dt["y_class"] != GLASSES], gw[3]], ignore_index=True), f)
                    ev = A.events_at(comb, comb["score"].to_numpy(float), t, p) if np.isfinite(t) else A.EMPTY_EV()
                    isg = comb.groupby("tok")["is_gl"].first()
                    fa_comb = int((~isg.reindex(ev["tok"]).to_numpy()).sum()) if len(ev) else 0
                    checks.append({"fold": f, "budget": b, "fa_other_only": fa, "fa_combined_N3": fa_comb,
                                   "same": fa == fa_comb, "full_glasses_scores_identical": same_full})
                for n in NS:
                    dg = _prep(gw[n], f)
                    first = gl_events(dg, t, p)
                    for _, m in meta.iterrows():
                        st = first.get(m["session_id"])
                        rows.append({"exp": exp, "kn": f"{kn[0]}/{kn[1]}", "budget": b, "N": "full" if n is None else n,
                                     "fold": f, "session_id": m["session_id"], "detected": st is not None,
                                     "ttfa_s": None if st is None else (st - m["t0"]) / 1000.0,
                                     "span_s": m["span_s"], "pre_advertising": bool(m["pre_advertising"]),
                                     "fa_other_fold": fa, "threshold": t})
    df = pd.DataFrame(rows)
    hours = sum(A.HOURS[s] for s in df["session_id"].unique())
    summ = []
    idx = None
    for (kn, b, n), g in df.groupby(["kn", "budget", "N"], sort=False):
        g = g.sort_values("session_id")
        if idx is None:
            idx = np.random.default_rng(A.BOOT_SEED).integers(0, len(g), (A.BOOT_ITERS, len(g)))
        d = g["detected"].to_numpy(float)
        bs = d[idx].sum(1)
        det = g[g["detected"]]
        fa = int(g.drop_duplicates("fold")["fa_other_fold"].sum())
        nn = np.inf if n == "full" else float(n)
        summ.append({"exp": exp, "kn": kn, "budget": b, "N": n, "detected": int(d.sum()), "n_sessions": len(g),
                     "det_ci95": [float(np.quantile(bs, 0.025)), float(np.quantile(bs, 0.975))],
                     "ttfa_p50": float(det["ttfa_s"].quantile(0.5)) if len(det) else None,
                     "ttfa_p90": float(det["ttfa_s"].quantile(0.9)) if len(det) else None,
                     "n_span_shorter_than_N": int((g["span_s"] < nn).sum()),
                     "fa_other_events": fa, "fa_per_h": fa / hours})
    m = pd.concat(metas, ignore_index=True)
    res = {"exp": exp, "summary": summ, "fa_checks": checks,
           "sessions": int(len(m)), "pre_advertising_sessions": int(m["pre_advertising"].sum()),
           "span_s_quantiles": [float(m["span_s"].quantile(q)) for q in (0, 0.1, 0.5, 0.9, 1)],
           "wall_s": round(time.time() - t_start, 1)}
    A.RROOT.mkdir(parents=True, exist_ok=True)
    df.to_csv(A.RROOT / f"short_exposure_rows_{exp}.csv", index=False)   # 세션 ID 포함(gitignore)
    (A.RROOT / f"short_exposure_{exp}.json").write_text(json.dumps(A._jsonable(res), ensure_ascii=False, indent=1),
                                                         encoding="utf-8")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", required=True)
    ap.add_argument("--kn-sens", action="store_true", help="B0: 3/5, 2/3, 1/1 경보 규칙 민감도")
    a = ap.parse_args(argv)
    res = run(a.exp, KN_SENS if a.kn_sens else ((3, 5),))
    for s in res["summary"]:
        print(s["kn"], s["budget"], s["N"], f"{s['detected']}/{s['n_sessions']}", s["ttfa_p50"], s["fa_per_h"])
    print("fa_checks same:", all(c["same"] for c in res["fa_checks"]),
          "full identical:", all(c["full_glasses_scores_identical"] for c in res["fa_checks"]),
          "pre_adv", res["pre_advertising_sessions"], "/", res["sessions"])


if __name__ == "__main__":
    sys.exit(main())
