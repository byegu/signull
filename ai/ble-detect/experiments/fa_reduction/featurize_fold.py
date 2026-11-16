"""FA 실험용 폴드 특징 생성(표 특징만). docs/FA_EXPERIMENTS.md §0.

공통 특징기(`bledetect.features.Featurizer`)·세션 읽기·TRAIN 토큰별 상한(`windows._sample_train`)을 그대로 쓰고,
시퀀스 배열은 만들지 않는다(LightGBM 은 표 특징만). 출력: runs/fa/windows/<variant>/<split>/{train,val,test}.parquet
(meta + 표 특징 + y_class/device_state 한 파일, gitignore).

- variant `w10full`: 창 10 s + 실험 플래그(history_s=120, use_rssi, rssi_spread) — 기본 열은 플래그와 무관(테스트).
  TRAIN 은 토큰별 상한 뒤 OTHER 를 전부 남기고, 공통 neg_pos_ratio 표본(`_assemble` 과 같은 rng)을 `in_b0` 로 표시
  → B0·E3·E4·E5 가 같은 창 집합에서 열·행 선택만 달리한다.
- variant `w20`, `w30`: 창 길이만 바꾸고 기본 특징, TRAIN 은 `in_b0` 행만 저장.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.config import load_config
from bledetect.features import OBS_INPUT_COLUMNS, Featurizer
from bledetect.resources import peak_rss_mb
from bledetect.schema import GLASSES, OTHER, UNLABELED
from bledetect.split import load_split
from bledetect.windows import _fit_featurizer, _sample_train, load_session_obs, session_end_ms, window_context

VARIANTS = {
    "w10full": {"window": {"window_s": 10.0}, "features": {"history_s": 120.0, "use_rssi": True, "rssi_spread": True},
                "keep_all_train_other": True},
    "w20": {"window": {"window_s": 20.0}, "features": {}, "keep_all_train_other": False},
    "w30": {"window": {"window_s": 30.0}, "features": {}, "keep_all_train_other": False},
    # 조합 C(E2 창 30 s + E4 이력 특징) — 개선 증거가 있는 실험만 합침(docs/FA_EXPERIMENTS.md §C)
    "w30hist": {"window": {"window_s": 30.0}, "features": {"history_s": 120.0}, "keep_all_train_other": False},
}


def variant_cfg(variant: str) -> dict:
    v = VARIANTS[variant]
    return load_config(overrides={"window": v["window"], "features": v["features"]})


def _session(args) -> pd.DataFrame:
    cfg, feat_path, sid, subset = args
    f = Featurizer.load(feat_path)
    ddir = Path(cfg["paths"]["data_dir"])
    df = load_session_obs(cfg, sid, OBS_INPUT_COLUMNS)
    out = f.transform_session(df, session_end_ms(df, f.p.hop_ms))
    del df
    lab = pd.read_parquet(ddir / "labels" / "src_labels.parquet", filters=[("session_id", "==", sid)]).set_index("src_key")
    ends = out["window_end"]
    meta = pd.DataFrame({"session_id": sid, "src_key": out["src_key"].astype(str), "window_end": ends,
                         "n_obs": out["n_obs"], "n_receivers": out["n_receivers"]})
    ycls = lab["label"].reindex(meta["src_key"]).fillna(UNLABELED).to_numpy()
    idx = np.flatnonzero(ycls != UNLABELED)
    if subset == "train":
        idx = idx[_sample_train(meta.iloc[idx].reset_index(drop=True), ycls[idx], cfg["sampling"], sid)]
    iv = pd.read_parquet(ddir / "labels" / "intervals.parquet", filters=[("session_id", "==", sid)])
    ctx = window_context(iv, ends[idx])
    tab = out["tabular"].iloc[idx].reset_index(drop=True)
    for c in f.categorical_features:
        tab[c] = tab[c].astype(str)
    res = pd.concat([meta.iloc[idx].reset_index(drop=True), tab], axis=1)
    res["y_class"] = ycls[idx]
    res["device_state"] = ctx["device_state"].to_numpy()
    return res


def run(variant: str, split: str, workers: int, out_root: Path) -> Path:
    t0 = time.time()
    cfg = variant_cfg(variant)
    sp = load_split(cfg, split)
    odir = out_root / variant / split
    odir.mkdir(parents=True, exist_ok=True)
    f = _fit_featurizer(cfg, sp["train"])
    feat_path = odir / "featurizer.json"
    f.save(feat_path)
    info = {"variant": variant, "split": split, "data_version": sp["data_version"], "window": cfg["window"],
            "features": cfg["features"], "sampling": cfg["sampling"], "subsets": {}}
    for subset in ("train", "val", "test"):
        with ProcessPoolExecutor(max_workers=workers) as ex:
            parts = list(ex.map(_session, [(cfg, str(feat_path), s, subset) for s in sp[subset]]))
        df = pd.concat(parts, ignore_index=True)
        del parts
        if subset == "train":
            # windows._assemble 과 같은 결정적 표본(같은 세션 순서·같은 rng) → in_b0
            sc = cfg["sampling"]
            rng = np.random.default_rng(int(sc["seed"]))
            y = df["y_class"].to_numpy()
            pos, neg = np.flatnonzero(y == GLASSES), np.flatnonzero(y == OTHER)
            cap = int(sc["neg_pos_ratio"]) * max(len(pos), 1)
            if len(neg) > cap:
                neg = np.sort(rng.choice(neg, size=cap, replace=False))
            in_b0 = np.zeros(len(df), bool)
            in_b0[pos] = True
            in_b0[neg] = True
            df["in_b0"] = in_b0
            if not VARIANTS[variant]["keep_all_train_other"]:
                df = df[df["in_b0"]].reset_index(drop=True)
        for c in f.categorical_features:
            df[c] = pd.Categorical(df[c], categories=list(f.vocab[c]) + ["__UNK__", "__NA__"])
        df.to_parquet(odir / f"{subset}.parquet", index=False)
        info["subsets"][subset] = {"n": int(len(df)), "n_glasses": int((df["y_class"] == GLASSES).sum()),
                                   "n_in_b0": int(df["in_b0"].sum()) if "in_b0" in df else None}
        print(f"[fa-featurize] {variant}/{split}/{subset}: {len(df):,} 창", flush=True)
        del df
    info["elapsed_s"] = round(time.time() - t0, 1)
    info["peak_rss_mb_main"] = peak_rss_mb()
    (odir / "manifest.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return odir


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", required=True, choices=sorted(VARIANTS))
    ap.add_argument("--split", required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out", default="runs/fa/windows")
    a = ap.parse_args(argv)
    run(a.variant, a.split, a.workers, Path(a.out))


if __name__ == "__main__":
    sys.exit(main())
