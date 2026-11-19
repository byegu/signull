"""자리 지문 우도(R13): 보정 세션 A 의 안경 관측으로 좌석 지문(μ 자리×수신기, σ 수신기)을 만들고, 후보 창의 관측이
어느 좌석 지문과 얼마나 맞는지(관측당 평균 로그우도의 좌석 최댓값)를 계산한다.

- 지도: `glasspipe.locate.hmm.fit_hmm`(locate 코드는 import 만, 수정 없음). A 의 trial 구간 seat_id 로 자리를 나누고,
  좌석 라벨이 없는 세션은 자리 1 개(전체 안경 관측)로 둔다. 좌석 이름이 틀려도(예: 11-17 좌우 바뀜) 최댓값을 쓰므로 영향 없음.
- 창 점수 fp = max_s mean_{관측 o ∈ 창} −½((r_o − μ[s, k_o]) / σ[k_o])². 관측이 하나뿐이면 그 한 관측으로 계산(1 수신기 처리).
  A 에 없는 수신기의 관측은 버린다(근거 없음). 쓸 관측이 없으면 NaN(통과).
- 수신기 집합 일치 fp_miss = 최적 좌석에서 μ ≥ −65 dBm 인(강하게 보여야 할) 수신기 중 창에서 못 본 비율 — 진단용.
- 출력: runs/oneshot/<tag>/dump_fp/<덤프 이름>.parquet (덤프 행 순서와 같은 fp, fp_miss 열). 인과적: 창 끝 이하 관측만.
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.config import load_config
from bledetect.windows import load_session_obs

from .pairs import load_trials, sid_file

GP = Path(__file__).resolve().parents[3] / "glasses-pipeline"
if str(GP) not in sys.path:
    sys.path.insert(0, str(GP))
from glasspipe.locate.hmm import fit_hmm  # noqa: E402  (읽기·import 만)

CFG = load_config()
W_MS = int(CFG["window"]["window_s"] * 1000)
STRONG_DBM = -65.0


def _obs(sid: str) -> pd.DataFrame:
    df = load_session_obs(CFG, sid, columns=["src_key", "receiver_id", "t_aligned_ms", "rssi_dbm", "is_exact_dup"])
    df = df[~df["is_exact_dup"].fillna(False).astype(bool) & df["rssi_dbm"].notna()]
    return df[["src_key", "receiver_id", "t_aligned_ms", "rssi_dbm"]]


def build_map(a_sid: str, obs: pd.DataFrame | None = None):
    obs = _obs(a_sid) if obs is None else obs
    lab = pd.read_parquet(Path(CFG["paths"]["data_dir"]) / "labels" / "src_labels.parquet")
    g = set(lab[(lab["session_id"] == a_sid) & (lab["label"] == CFG["ingest"]["glasses_label"])]["src_key"])
    go = obs[obs["src_key"].isin(g)]
    rx = sorted(go["receiver_id"].unique())
    kidx = {r: i for i, r in enumerate(rx)}
    iv = pd.read_parquet(Path(CFG["paths"]["data_dir"]) / "labels" / "intervals.parquet")
    iv = iv[(iv["session_id"] == a_sid) & iv["seat_id"].notna() & (iv["kind"] == "trial")]
    seats = sorted(iv["seat_id"].unique())
    samples = []
    if seats:
        sidx = {s: i for i, s in enumerate(seats)}
        t = go["t_aligned_ms"].to_numpy()
        for r in iv.itertuples(index=False):
            e = r.end_ms if r.end_ms is not None and not pd.isna(r.end_ms) else t.max() + 1
            m = (t >= r.start_ms) & (t < e)
            sub = go[m]
            samples += [(sidx[r.seat_id], kidx[k], float(v)) for k, v in zip(sub["receiver_id"], sub["rssi_dbm"])]
        n_seats = len(seats)
    if not samples:
        samples = [(0, kidx[k], float(v)) for k, v in zip(go["receiver_id"], go["rssi_dbm"])]
        n_seats = 1
    mu, sig, _ = fit_hmm(samples, n_seats, len(rx))
    return {"rx": rx, "mu": mu, "sig": sig}


def window_fp(m: dict, obs: pd.DataFrame, src: np.ndarray, ends: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(src, end) 창마다 fp, fp_miss. obs 는 src_key, receiver_id, t_aligned_ms, rssi_dbm."""
    kidx = {r: i for i, r in enumerate(m["rx"])}
    mu, sig = m["mu"], m["sig"]
    S, K = mu.shape
    out = np.full(len(src), np.nan)
    miss = np.full(len(src), np.nan)
    o = obs[obs["receiver_id"].isin(kidx)]
    s_ser = pd.Series(src)
    for key, idx in s_ser.groupby(s_ser).indices.items():
        g = o[o["src_key"] == key].sort_values("t_aligned_ms")
        if not len(g):
            continue
        t = g["t_aligned_ms"].to_numpy()
        k = g["receiver_id"].map(kidx).to_numpy()
        r = g["rssi_dbm"].to_numpy(np.float64)
        ll = -0.5 * ((r[:, None] - mu[:, k].T) / sig[k][:, None]) ** 2          # (n_obs, S)
        cs = np.vstack([np.zeros((1, S)), np.cumsum(ll, axis=0)])
        seen = np.zeros((len(t), K))
        seen[np.arange(len(t)), k] = 1
        cseen = np.vstack([np.zeros((1, K)), np.cumsum(seen, axis=0)])
        e = ends[idx]
        hi = np.searchsorted(t, e, side="right")
        lo = np.searchsorted(t, e - W_MS, side="right")
        n = hi - lo
        ok = n > 0
        mean = (cs[hi] - cs[lo]) / np.maximum(n, 1)[:, None]
        best = mean.argmax(axis=1)
        out[idx[ok]] = mean.max(axis=1)[ok]
        vis = (cseen[hi] - cseen[lo]) > 0
        strong = mu[best] >= STRONG_DBM
        with np.errstate(invalid="ignore", divide="ignore"):
            mr = ((strong & ~vis).sum(1) / strong.sum(1))
        miss[idx[ok]] = mr[ok]
    return out, miss


def _one(args):
    tag, name, a_sid, b_sid = args
    root = Path("runs/oneshot") / tag
    outp = root / "dump_fp" / name
    if outp.exists():
        return name
    d = pd.read_parquet(root / "dump" / name)
    m = build_map(a_sid)
    ob = _obs(b_sid)
    fp = np.full(len(d), np.nan)
    fm = np.full(len(d), np.nan)
    full = (d["kind"] == "full").to_numpy()
    if full.any():
        a, b = window_fp(m, ob, d.loc[full, "src_key"].to_numpy(), d.loc[full, "window_end"].to_numpy())
        fp[full], fm[full] = a, b
    tri = ~full
    if tri.any():
        lab = pd.read_parquet(Path(CFG["paths"]["data_dir"]) / "labels" / "src_labels.parquet")
        g = set(lab[(lab["session_id"] == b_sid) & (lab["label"] == CFG["ingest"]["glasses_label"])]["src_key"])
        go = ob[ob["src_key"].isin(g)]
        dt = d[tri]
        res_fp = np.full(len(dt), np.nan)
        res_m = np.full(len(dt), np.nan)
        for tk, idx in pd.Series(dt["src_key"].to_numpy()).groupby(dt["src_key"].to_numpy()).indices.items():
            s = int(dt["trial_start_ms"].to_numpy()[idx[0]])
            sub = go[(go["t_aligned_ms"] >= s) & (go["t_aligned_ms"] <= s + 15_000)].assign(src_key=tk)
            a, b = window_fp(m, sub, dt["src_key"].to_numpy()[idx], dt["window_end"].to_numpy()[idx])
            res_fp[idx], res_m[idx] = a, b
        fp[tri], fm[tri] = res_fp, res_m
    outp.parent.mkdir(parents=True, exist_ok=True)
    tmp = outp.with_suffix(".tmp")
    pd.DataFrame({"fp": fp, "fp_miss": fm}).to_parquet(tmp, index=False)
    tmp.replace(outp)
    return name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    root = Path("runs/oneshot") / a.tag
    pairs = pd.read_csv(root / "pairs.csv")
    jobs = []
    for _, row in pairs.iterrows():
        name = (f"{sid_file(row['train'])[:-8]}__TO__{sid_file(row['eval'])[:-8]}__{row['fset']}_{row['gate']}_"
                f"{row['k']}{row['n']}.parquet")
        jobs.append((a.tag, name, row["train"], row["eval"]))
    with ProcessPoolExecutor(a.workers) as ex:
        for i, _ in enumerate(ex.map(_one, jobs)):
            if i % 20 == 0:
                print(f"[fp] {i + 1}/{len(jobs)}", flush=True)


if __name__ == "__main__":
    main()
