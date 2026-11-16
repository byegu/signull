"""FA 실험: 폴드별 고정 하이퍼파라미터 LightGBM 학습 → VAL/TEST 점수 저장. docs/FA_EXPERIMENTS.md §0.2·§0.7.

하이퍼파라미터 = runs/lgbm/20261114T145800 trial 9(재탐색 없음). 파라미터 dict 는 lgbm 탐지기
(`bledetect/models/lgbm/detector.py` fit)와 같은 형식이며, 조기 종료 = 폴드 VAL AP(patience 100).
lgbm 탐지기 fit 의 VAL 임계값 훑기는 여기서 하지 않는다(임계값은 analyze.py 가 공통 경보 코드로 고른다).

출력(gitignore): runs/fa/scores/<exp>/<split>_{val,test}.parquet (session_id, src_key, window_end, y_class,
device_state, score), runs/fa/scores/<exp>/<split>_model.json. E3b 는 B0 모델로 TRAIN 을 점수 매겨 캔다.
병렬: 서로 다른 (실험, 폴드) 를 실험 전용 세마포어(runs/fa/.train_slot{0,1}, flock)로 최대 2개 동시, 각 8 스레드.
결정적 학습(deterministic, 같은 스레드 수)이라 병렬 여부와 결과가 무관하다.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.features import CATEGORICAL_COMMON, NUMERIC_COMMON, NUMERIC_HISTORY, NUMERIC_RSSI, NUMERIC_RSSI_SPREAD
from bledetect.resources import peak_rss_mb
from bledetect.schema import GLASSES, OTHER, check_feature_names

WROOT = Path("runs/fa/windows")
SROOT = Path("runs/fa/scores")
FOLDS = ["lodo_2026-10-29", "lodo_2026-11-05", "lodo_2026-11-06", "lodo_2026-11-09", "lodo_2026-11-11",
         "lodo_2026-11-13"]
N_JOBS = 8

# runs/lgbm/20261114T145800/lgbm_trials.csv trial 9 (default 분할 VAL AP 최고)
TRIAL9 = {"learning_rate": 0.05161642674927896, "num_leaves": 63, "min_data_in_leaf": 50,
          "feature_fraction": 0.6158850441121668, "bagging_fraction": 0.8329728539152317, "bagging_freq": 1,
          "lambda_l2": 0.013740612249524923, "max_bin": 255, "spw": "sqrt", "seed": 20261123}
NUM_BOOST_ROUND, EARLY_STOP, ES_METRIC = 2000, 100, "average_precision"

BASE = list(NUMERIC_COMMON) + list(CATEGORICAL_COMMON)
E3B_MULT = 5  # 캐는 OTHER 창 수 = 5 × TRAIN 안경 창 수

EXPERIMENTS = {
    "B0": {"variant": "w10full", "features": BASE, "train": "b0"},
    "E2_w20": {"variant": "w20", "features": BASE, "train": "b0"},
    "E2_w30": {"variant": "w30", "features": BASE, "train": "b0"},
    "E3a_bare": {"variant": "w10full", "features": BASE, "train": "bare"},
    "E3b_mined": {"variant": "w10full", "features": BASE, "train": "mined"},
    "E4_history": {"variant": "w10full", "features": BASE[:len(NUMERIC_COMMON)] + list(NUMERIC_HISTORY) +
                   list(CATEGORICAL_COMMON), "train": "b0"},
    "E5_rssi": {"variant": "w10full", "features": BASE[:len(NUMERIC_COMMON)] + list(NUMERIC_RSSI) +
                list(NUMERIC_RSSI_SPREAD) + list(CATEGORICAL_COMMON), "train": "b0", "allow_rssi": True},
    "C_w30_history": {"variant": "w30hist", "features": BASE[:len(NUMERIC_COMMON)] + list(NUMERIC_HISTORY) +
                      list(CATEGORICAL_COMMON), "train": "b0"},
}
KEYS = ["session_id", "src_key", "window_end", "y_class", "device_state"]


def bare_mask(df: pd.DataFrame) -> np.ndarray:
    """'맨 ADV_IND' 창: 창의 보고가 전부 ADV_IND 이고 company·서비스 UUID·tx_power 가 하나도 없다."""
    return ((df["pdu_frac_ADV_IND"].to_numpy() == 1) & (df["company_id_present_frac"].to_numpy() == 0) &
            (df["service_uuid_present_frac"].to_numpy() == 0) & (df["tx_power_present_frac"].to_numpy() == 0))


def params_for(npos: int, nneg: int) -> dict:
    h = TRIAL9
    return {"objective": "binary", "metric": ES_METRIC, "boosting_type": "gbdt",
            "learning_rate": h["learning_rate"], "num_leaves": h["num_leaves"], "min_data_in_leaf": h["min_data_in_leaf"],
            "feature_fraction": h["feature_fraction"], "bagging_fraction": h["bagging_fraction"],
            "bagging_freq": h["bagging_freq"], "lambda_l2": h["lambda_l2"], "max_bin": h["max_bin"],
            "scale_pos_weight": math.sqrt(nneg / npos), "seed": h["seed"], "deterministic": True,
            "force_col_wise": True, "num_threads": N_JOBS, "use_missing": True, "zero_as_missing": False,
            "verbosity": -1}


def train(tr: pd.DataFrame, va: pd.DataFrame, feats: list[str], allow_rssi: bool = False):
    import lightgbm as lgb
    bad = check_feature_names(feats, use_rssi=allow_rssi)
    if bad:
        raise ValueError(f"금지 특징: {bad}")
    cats = [c for c in feats if c.startswith("cat_")]
    y = (tr["y_class"].to_numpy() == GLASSES).astype(int)
    yv = (va["y_class"].to_numpy() == GLASSES).astype(int)
    npos, nneg = int(y.sum()), int(len(y) - y.sum())
    params = params_for(npos, nneg)
    dtr = lgb.Dataset(tr[feats], y, categorical_feature=cats, free_raw_data=False, params={"max_bin": 255})
    dva = lgb.Dataset(va[feats], yv, reference=dtr, categorical_feature=cats, free_raw_data=False)
    t0 = time.time()
    bst = lgb.train(params, dtr, num_boost_round=NUM_BOOST_ROUND, valid_sets=[dva], valid_names=["val"],
                    callbacks=[lgb.early_stopping(EARLY_STOP, first_metric_only=True, verbose=False)])
    bst = lgb.Booster(model_str=bst.model_to_string(num_iteration=bst.best_iteration))
    info = {"train_pos": npos, "train_neg": nneg, "best_iteration": int(bst.num_trees()),
            "val_ap_es": float(bst.best_score.get("val", {}).get(ES_METRIC, float("nan"))) if bst.best_score else None,
            "train_wall_s": round(time.time() - t0, 2), "scale_pos_weight": params["scale_pos_weight"],
            "n_features": len(feats)}
    return bst, info


def score(bst, df: pd.DataFrame, feats: list[str]) -> np.ndarray:
    return np.asarray(bst.predict(df[feats], num_threads=N_JOBS), dtype=np.float64)


class Slot:
    """실험 전용 세마포어: runs/fa/.train_slot{0..n-1} 중 빈 것 하나를 flock 으로 잡는다."""

    def __init__(self, n: int = 2):
        self.n, self.fh = n, None

    def __enter__(self):
        Path("runs/fa").mkdir(parents=True, exist_ok=True)
        while True:
            for i in range(self.n):
                fh = open(f"runs/fa/.train_slot{i}", "w")
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.fh = fh
                    return self
                except BlockingIOError:
                    fh.close()
            time.sleep(1.0)

    def __exit__(self, *a):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


def run(exp: str, split: str, features_override: list[str] | None = None, train_mode: str | None = None,
        variant: str | None = None, allow_rssi: bool | None = None) -> dict:
    spec = dict(EXPERIMENTS.get(exp, {}))
    feats = features_override or spec["features"]
    mode = train_mode or spec["train"]
    var = variant or spec["variant"]
    allow = bool(spec.get("allow_rssi", False) if allow_rssi is None else allow_rssi)
    wd = WROOT / var / split
    odir = SROOT / exp
    odir.mkdir(parents=True, exist_ok=True)
    cols = list(dict.fromkeys(KEYS + feats + ["pdu_frac_ADV_IND", "company_id_present_frac",
                                              "service_uuid_present_frac", "tx_power_present_frac"]))
    tr_all = pd.read_parquet(wd / "train.parquet", columns=cols + ["in_b0"])
    va = pd.read_parquet(wd / "val.parquet", columns=cols)
    info = {"exp": exp, "split": split, "variant": var, "train_mode": mode, "features": feats,
            "hyperparams": TRIAL9, "n_jobs": N_JOBS}
    b0 = tr_all["in_b0"].to_numpy()
    if mode == "b0":
        tr = tr_all[b0]
    elif mode == "bare":
        add = (~b0) & (tr_all["y_class"].to_numpy() == OTHER) & bare_mask(tr_all)
        info["added_windows"] = int(add.sum())
        info["bare_windows_in_b0"] = int((b0 & bare_mask(tr_all)).sum())
        tr = tr_all[b0 | add]
    elif mode == "mined":
        base = tr_all[b0]
        with Slot():
            bst0, i0 = train(base, va, feats, allow)
            pool = np.flatnonzero((~b0) & (tr_all["y_class"].to_numpy() == OTHER))
            sc = score(bst0, tr_all.iloc[pool], feats)
        n_add = min(E3B_MULT * int((base["y_class"] == GLASSES).sum()), len(pool))
        order = np.lexsort((np.arange(len(pool)), -sc))[:n_add]  # 점수 내림차순, 동률은 원래 순서(세션·토큰·시각)
        add = np.zeros(len(tr_all), bool)
        add[pool[order]] = True
        info.update({"round1": i0, "mined_pool": int(len(pool)), "added_windows": int(n_add),
                     "mined_score_min": float(sc[order].min()) if n_add else None,
                     "mined_bare_frac": float(bare_mask(tr_all[add]).mean()) if n_add else None})
        tr = tr_all[b0 | add]
    else:
        raise ValueError(mode)
    del tr_all
    tr = tr.reset_index(drop=True)
    with Slot():
        bst, ti = train(tr, va, feats, allow)
        info.update(ti)
        info["train_rows"] = int(len(tr))
        del tr
        va.assign(score=score(bst, va, feats))[KEYS + ["score"]].to_parquet(odir / f"{split}_val.parquet", index=False)
        del va
        te = pd.read_parquet(wd / "test.parquet", columns=cols)
        te.assign(score=score(bst, te, feats))[KEYS + ["score"]].to_parquet(odir / f"{split}_test.parquet", index=False)
    imp = pd.DataFrame({"feature": bst.feature_name(), "gain": bst.feature_importance("gain")})
    imp["gain_frac"] = imp["gain"] / max(imp["gain"].sum(), 1e-12)
    info["top_features_gain"] = imp.sort_values("gain", ascending=False).head(12)[["feature", "gain_frac"]].to_dict("records")
    info["peak_rss_mb"] = peak_rss_mb()
    (odir / f"{split}_model.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[fa-train] {exp}/{split}: trees {info['best_iteration']}, rows {info['train_rows']:,}, "
          f"{info['train_wall_s']} s, rss {info['peak_rss_mb']} MB", flush=True)
    return info


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", required=True)
    ap.add_argument("--split", required=True)
    ap.add_argument("--combo", default=None, help="C: JSON {features, train, variant, allow_rssi}")
    a = ap.parse_args(argv)
    if a.combo:
        c = json.loads(a.combo)
        run(a.exp, a.split, c["features"], c["train"], c["variant"], c.get("allow_rssi", False))
    else:
        run(a.exp, a.split)


if __name__ == "__main__":
    sys.exit(main())
