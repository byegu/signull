"""주소 바뀜 이어짐 거르기(R16 가설 H17): 새 토큰 X 가 처음 보일 때, 같은 광고 내용 서명을 가진 다른 토큰 Y 가 직전
(X 첫 관측 전 gap_ms 안)에 마지막으로 보이고 그 뒤로 조용하면, X 는 Y 가 주소를 바꾼 같은 기기일 가능성이 크다.
안경은 공개 고정 주소라 광고를 다시 시작해도 같은 토큰이다 → 새 토큰의 '앞 토큰'이 없다.

- 서명 = (pdu_type, company_id 있음, service_uuids 있음, tx_power 있음) — 관측 하나로 정해진다.
- 창(X, E)에 대해 인과적: Y 의 마지막 관측 ∈ [f_X − gap_ms, f_X), Y 가 (f_X, E] 에 관측 없음, Y ≠ X. RSSI 조건(선택):
  Y 마지막 관측 RSSI 와 X 첫 관측 RSSI 차 ≤ rssi_db.
- 시행 창(합성 짧은 광고)은 실제 안경 토큰을 앞 토큰 후보에서 뺀다(같은 기기를 잘라 만든 시행이므로).
출력: runs/oneshot/<tag>/dump_rot/<덤프>.parquet (덤프 행 순서, 열 rot_pred). 계산은 운영 함수 rotation_flags(새 구간 15 s 침묵,
처음 5 s 만 적용 — 버퍼 안에서 계산 가능).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.config import load_config
from bledetect.windows import load_session_obs

from .pairs import sid_file

CFG = load_config()
GAP_MS = 2_000
RSSI_DB = 12.0


def _sig(df: pd.DataFrame) -> np.ndarray:
    return (df["pdu_type"].astype(str) + "|" + df["company_id"].notna().astype(str) + "|" +
            df["service_uuids"].notna().astype(str) + "|" + df["tx_power_dbm"].notna().astype(str)).to_numpy()


def _one(args):
    """R16(최종): 운영 함수 `bledetect.oneshot.rotation_flags` 그대로 계산(오프라인 = 운영)."""
    from bledetect.oneshot import ROTATION_DEFAULT, rotation_flags
    tag, name, b_sid = args
    root = Path("runs/oneshot") / tag
    outp = root / "dump_rot" / name
    if outp.exists():
        return name
    d = pd.read_parquet(root / "dump" / name)
    obs = load_session_obs(CFG, b_sid, columns=["src_key", "receiver_id", "t_aligned_ms", "rssi_dbm", "pdu_type",
                                                 "company_id", "service_uuids", "tx_power_dbm", "is_exact_dup"])
    lab = pd.read_parquet(Path(CFG["paths"]["data_dir"]) / "labels" / "src_labels.parquet")
    gk = set(lab[(lab["session_id"] == b_sid) & (lab["label"] == CFG["ingest"]["glasses_label"])]["src_key"])
    rot = np.zeros(len(d), bool)
    full = (d["kind"] == "full").to_numpy()
    if full.any():
        rot[full] = rotation_flags(obs, d.loc[full, "src_key"].to_numpy(), d.loc[full, "window_end"].to_numpy(),
                                   ROTATION_DEFAULT)
    tri = ~full
    if tri.any():
        others = obs[~obs["src_key"].isin(gk)]
        gobs = obs[obs["src_key"].isin(gk)]
        dt = d[tri]
        idx_all = np.flatnonzero(tri)
        for tk, idx in pd.Series(dt["src_key"].to_numpy()).groupby(dt["src_key"].to_numpy()).indices.items():
            s0 = int(dt["trial_start_ms"].to_numpy()[idx[0]])
            sub = gobs[(gobs["t_aligned_ms"] >= s0) & (gobs["t_aligned_ms"] <= s0 + 15_000)].assign(src_key=tk)
            rot[idx_all[idx]] = rotation_flags(pd.concat([others, sub], ignore_index=True), dt["src_key"].to_numpy()[idx],
                                               dt["window_end"].to_numpy()[idx], ROTATION_DEFAULT, exclude_pred=gk)
    outp.parent.mkdir(parents=True, exist_ok=True)
    tmp = outp.with_suffix(".tmp")
    pd.DataFrame({"rot_pred": rot}).to_parquet(tmp, index=False)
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
        jobs.append((a.tag, name, row["eval"]))
    with ProcessPoolExecutor(a.workers) as ex:
        for i, _ in enumerate(ex.map(_one, jobs)):
            if i % 40 == 0:
                print(f"[rot] {i + 1}/{len(jobs)}", flush=True)


if __name__ == "__main__":
    main()
