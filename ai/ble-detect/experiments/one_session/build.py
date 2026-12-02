"""1세션 보정 실험(S15P31B104-236) — 귀속 세션마다 모든 창의 특징을 한 번 만들어 둔다.

- 공통 특징기(`bledetect.features.Featurizer`, 인과 계산)를 그대로 쓰고 RSSI 특징(`use_rssi`, `rssi_spread`)을 켠다.
  범주형은 어휘를 '세션 안 모든 값'으로 두어 원래 문자열을 남긴다. 학습 세션 어휘로 다시 묶는 일은
  `pairs.py` 가 쌍마다 한다(학습 세션에서 창 ≥ 20 인 값만, 나머지 __UNK__) — 평가 세션 정보가 어휘에 새지 않는다.
- 추가 특징(`extra.py`)은 같은 창 격자에서 계산한다.
- 정답(y)은 data/labels 의 귀속 결과(안경 토큰 = 1). 특징에는 넣지 않는다.

출력(gitignore): data/oneshot/feat/<EXP>__<stem>.parquet, data/oneshot/sessions.json
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.config import load_config
from bledetect.features import NA, OBS_INPUT_COLUMNS, Featurizer, _CAT_SOURCE
from bledetect.windows import load_session_obs, session_end_ms

from . import extra

import os

_HOP = os.environ.get("ONESHOT_HOP_S")   # R16: 창 이동 간격 실험(기본 설정 1 s)
CFG = load_config(overrides={"window": {"hop_s": float(_HOP), "bin_s": float(_HOP)}} if _HOP else None)
DDIR = Path(CFG["paths"]["data_dir"])
OUT = DDIR / os.environ.get("ONESHOT_DIR", "oneshot")
GLASSES_LABEL = CFG["ingest"]["glasses_label"]


def featurizer() -> Featurizer:
    fc = dict(CFG["features"]) | {"use_rssi": True, "rssi_spread": True, "history_s": 0}
    return Featurizer(CFG["window"], fc)


def session_list() -> pd.DataFrame:
    s = pd.read_parquet(DDIR / "labels" / "sessions.parquet")
    return s[s["attributed"]].reset_index(drop=True)


def build_one(sid: str) -> dict:
    t = time.time()
    cols = list(OBS_INPUT_COLUMNS) + ["t_rx_dev_ms"]
    df = load_session_obs(CFG, sid, columns=cols)
    f = featurizer()
    o = f.arrays(df)
    f.vocab = {}
    for c in f.categorical_features:
        v = o.cat[_CAT_SOURCE[c]]
        f.vocab[c] = sorted({str(x) for x in v if x is not None})
    f.seq_mean = np.zeros(len(f.seq_features))
    f.seq_std = np.ones(len(f.seq_features))
    end_max = session_end_ms(df, f.p.hop_ms)
    out = f.transform_session(df, end_max)
    tab = out["tabular"]
    for c in f.categorical_features:
        tab[c] = tab[c].astype(str)
    tab.insert(0, "src_key", out["src_key"].astype(str))
    tab.insert(1, "window_end", out["window_end"].astype(np.int64))
    tab.insert(2, "n_obs", out["n_obs"])
    tab["rssi_rank"] = extra.rssi_rank(tab)
    lab = pd.read_parquet(DDIR / "labels" / "src_labels.parquet")
    lab = lab[lab["session_id"] == sid]
    g = set(lab.loc[lab["label"] == GLASSES_LABEL, "src_key"].astype(str))
    tab["y"] = tab["src_key"].isin(g).astype(np.int8)
    p = OUT / "feat" / (sid.replace("/", "__") + ".parquet")
    p.parent.mkdir(parents=True, exist_ok=True)
    tab.to_parquet(p, index=False)
    gp = OUT / "gaps" / p.name
    gp.parent.mkdir(parents=True, exist_ok=True)
    extra.gap_events(df, f.p.cap_ms).to_parquet(gp, index=False)
    mp = OUT / "mgaps" / p.name
    mp.parent.mkdir(parents=True, exist_ok=True)
    extra.merged_gap_events(df, f.p.cap_ms).to_parquet(mp, index=False)
    rx = sorted(df["receiver_id"].astype(str).unique())
    gobs = df[df["src_key"].astype(str).isin(g) & ~df["is_exact_dup"].fillna(False).astype(bool)]
    trials = build_trials(f, gobs, tab)
    if len(trials):
        tp = OUT / "trials" / p.name
        tp.parent.mkdir(parents=True, exist_ok=True)
        trials.to_parquet(tp, index=False)
        _TRIAL_GAPS[0].to_parquet(OUT / "trials" / (p.stem + ".gaps.parquet"), index=False)
        _TRIAL_GAPS[1].to_parquet(OUT / "trials" / (p.stem + ".mgaps.parquet"), index=False)
    info = {"session_id": sid, "n_trials": int(trials["trial"].nunique()) if len(trials) else 0, "n_windows": int(len(tab)), "n_glasses_windows": int(tab["y"].sum()),
            "receivers": rx, "n_receivers": len(rx), "end_ms": int(end_max),
            "glasses_t0_ms": int(gobs["t_aligned_ms"].min()) if len(gobs) else None,
            "glasses_t1_ms": int(gobs["t_aligned_ms"].max()) if len(gobs) else None,
            "glasses_n_obs": int(len(gobs)), "first_any_obs_ms": int(df["t_aligned_ms"].min()),
            "build_s": round(time.time() - t, 1)}
    print(f"[build] {sid}: windows {len(tab):,} glasses {info['n_glasses_windows']} ({info['build_s']} s)", flush=True)
    return info


TRIAL_STEP_MS = 30_000      # 시작점 간격(최소)
TRIAL_MAX = 40              # 세션당 시행 상한
TRIAL_KEEP_MS = 15_000      # 시작 뒤 남기는 안경 관측 길이(5 초 판정에는 충분)
TRIAL_ONGOING_MS = 3_000    # s 직전 이만큼 안에 안경 관측이 있어야 's 에 광고 중'으로 본다


def build_trials(f: Featurizer, gobs: pd.DataFrame, tab: pd.DataFrame) -> pd.DataFrame:
    """짧은 광고 시행: 안경 관측을 시작점 s 이후 TRIAL_KEEP_MS 만 남겨 's 에 광고를 막 시작한' 것처럼 다시 특징을 만든다.

    - s 는 결정적 격자(첫 관측 + 1.5 s + j·step). s 직전 TRIAL_ONGOING_MS 안에 실제 관측이 있어 그 시각에 광고 중이었음이
      확인되는 시작점만 쓴다(첫 등장 시행 j=0 은 s = 첫 관측 시각 그대로, 'first' 표시).
    - 지연은 s 기준으로 잰다 → s 와 첫 '받은' 광고 사이의 놓친 광고 시간도 지연에 들어간다(보수적).
    - 특징은 토큰별 독립이라 안경 관측만으로 만든 창 = 그 토큰이 실제로 그때 시작했을 때의 창. rssi_rank 만은 같은 틱의
      다른 토큰 값(전체 세션 표)과 비교해 다시 계산한다.
    """
    if len(gobs) == 0:
        return pd.DataFrame()
    t = np.sort(gobs["t_aligned_ms"].to_numpy(np.int64))
    t0, t1 = int(t[0]), int(t[-1])
    span = t1 - t0
    step = max(TRIAL_STEP_MS, span // TRIAL_MAX if span > 0 else TRIAL_STEP_MS)
    starts = [(t0, True)]
    s = t0 + 1500 + step
    while s < t1 - 5_000 and len(starts) < TRIAL_MAX:
        j = np.searchsorted(t, s, side="right")
        if j > 0 and s - t[j - 1] <= TRIAL_ONGOING_MS and j < len(t) and t[j] - s <= 5_000:
            starts.append((int(s), False))
        s += step
    other = tab[tab["y"] == 0][["window_end", "rssi_max_rx"]]
    by_end = {e: np.sort(g["rssi_max_rx"].to_numpy()) for e, g in other.groupby("window_end")}
    parts = []
    gparts = []
    mparts = []
    for j, (s, first) in enumerate(starts):
        sub = gobs[(gobs["t_aligned_ms"] >= s) & (gobs["t_aligned_ms"] <= s + TRIAL_KEEP_MS)]
        if len(sub) == 0:
            continue
        end_max = -(-(s + TRIAL_KEEP_MS) // f.p.hop_ms) * f.p.hop_ms
        out = f.transform_session(sub, end_max)
        tb = out["tabular"]
        for c in f.categorical_features:
            tb[c] = tb[c].astype(str)
        tb.insert(0, "src_key", f"trial{j:02d}")
        tb.insert(1, "window_end", out["window_end"].astype(np.int64))
        tb.insert(2, "n_obs", out["n_obs"])
        rk = np.empty(len(tb), np.float32)
        for i, (e, v) in enumerate(zip(tb["window_end"].to_numpy(), tb["rssi_max_rx"].to_numpy())):
            arr = by_end.get(int(e))
            n_o = 0 if arr is None else len(arr)
            if n_o == 0:
                rk[i] = 1.0
            else:
                lt = np.searchsorted(arr, v, side="left")
                le = np.searchsorted(arr, v, side="right")
                rk[i] = (lt + 0.5 * (le - lt) + 1.0) / (n_o + 1)  # 자기 자신 포함 평균 순위 백분위
        tb["rssi_rank"] = rk
        tb["y"] = np.int8(1)
        tb["trial"] = j
        tb["trial_start_ms"] = int(s)
        tb["trial_first"] = bool(first)
        tb["trial_first_obs_ms"] = int(sub["t_aligned_ms"].min())
        parts.append(tb)
        ge = extra.gap_events(sub, f.p.cap_ms)
        ge["src_key"] = f"trial{j:02d}"
        gparts.append(ge)
        me = extra.merged_gap_events(sub, f.p.cap_ms)
        me["src_key"] = f"trial{j:02d}"
        mparts.append(me)
    if not parts:
        return pd.DataFrame()
    out = pd.concat(parts, ignore_index=True)
    out.attrs = {}
    gaps = pd.concat(gparts, ignore_index=True)
    # 시행 간격 이벤트는 같은 파일의 별도 열 묶음 대신 따로 저장
    _TRIAL_GAPS[0] = gaps
    _TRIAL_GAPS[1] = pd.concat(mparts, ignore_index=True)
    return out


_TRIAL_GAPS: list = [None, None]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--sessions", nargs="*")
    a = ap.parse_args()
    sids = a.sessions or session_list()["session_id"].tolist()
    infos = []
    with ProcessPoolExecutor(a.workers) as ex:
        for info in ex.map(build_one, sids):
            infos.append(info)
    OUT.mkdir(parents=True, exist_ok=True)
    old = {}
    p = OUT / "sessions.json"
    if p.exists():
        old = {d["session_id"]: d for d in json.loads(p.read_text())}
    for d in infos:
        old[d["session_id"]] = d
    p.write_text(json.dumps(sorted(old.values(), key=lambda d: d["session_id"]), indent=1))


if __name__ == "__main__":
    main()
