"""분석서버 지연 D 의 분포(R16 가설 H16): 고정 lateness 대비 수신기별 워터마크.

녹화의 실제 도착 시각(t_host, 게이트웨이 시계)과 정렬 시각(t_aligned, 센서 시각을 게이트웨이 시계로 옮김)으로 잰다.
- 수신기 r 이 창 끝 E 이후 관측을 담은 묶음을 보낸 첫 도착 A_r(E) = min{t_host − t0 : t_aligned > E}. 묶음은 수신기마다 시간순이라
  이것이 도착하면 r 의 E 이하 관측은 모두 도착했다(같은 묶음 안 순서 보장 가정).
- 수신기별 워터마크: W(E) = max_{활성 r} A_r(E) − E (활성 = 최근 10 s 관측 있음), 상한 L. 고정: L.
- D = 대기(W 또는 L) + 게이트웨이 발행 대기 U(0, 0.25) + 엔진 틱 대기 U(0, 0.25) + 계산 c + 망 n.
  c = 실시간 재생 실측 추론 p50 0.245 s(4 수신기), n = 0.05 s(가정, 미측정).
- 늦은 관측 = 자기 창 처리 시각보다 늦게 도착한 관측 비율(고정 L: 업링크 지연 > L; 워터마크: 상한 L 에 걸린 경우).
출력: runs/oneshot/latency_wm.json — 세션별 W 분위와 D 표본(몬테카를로, seed 0).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.config import load_config
from bledetect.windows import load_session_obs

CFG = load_config()
C_S, NET_S, PUB_S, TICK_S = 0.245, 0.05, 0.25, 0.25


def session_wait(sid: str, L: float) -> dict:
    s = pd.read_parquet(Path(CFG["paths"]["data_dir"]) / "labels" / "sessions.parquet").set_index("session_id")
    t0 = int(s.loc[sid, "t0_host_ms"])
    df = load_session_obs(CFG, sid, columns=["receiver_id", "t_aligned_ms", "t_host_ms"])
    df = df.assign(a=df["t_host_ms"] - t0)
    up = (df["a"] - df["t_aligned_ms"]).to_numpy(np.float64) / 1000.0
    ends = np.arange(20_000, int(df["t_aligned_ms"].max()) - 5_000, 1000)
    per = []
    for _, g in df.groupby("receiver_id"):
        g = g.sort_values("t_aligned_ms", kind="stable")
        ta = g["t_aligned_ms"].to_numpy()
        a = g["a"].to_numpy(np.float64)
        sufmin = np.minimum.accumulate(a[::-1])[::-1]
        i = np.searchsorted(ta, ends, side="right")
        arr = np.where(i < len(ta), sufmin[np.minimum(i, len(ta) - 1)], np.inf)
        j = np.searchsorted(ta, ends - 10_000, side="right")
        active = (i - j) > 0
        per.append(np.where(active, arr - ends, -np.inf))
    W = np.max(np.vstack(per), axis=0) / 1000.0
    W = W[np.isfinite(W)]
    return {"session": sid, "W_p50": float(np.median(W)), "W_p90": float(np.percentile(W, 90)),
            "W_p99": float(np.percentile(W, 99)), "W_capped_frac": float(np.mean(W > L)),
            "uplink_p50": float(np.median(up)), "uplink_p95": float(np.percentile(up, 95)),
            "late_frac_fixed_L": float(np.mean(up > L)), "W": W.tolist()}


def d_samples(W: np.ndarray, L: float, mode: str, n: int = 20000, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    wait = np.full(n, L) if mode == "fixed" else np.minimum(rng.choice(W, n), L)
    return wait + rng.uniform(0, PUB_S, n) + rng.uniform(0, TICK_S, n) + C_S + NET_S


def main(sids: list[str], L: float = 1.0):
    out = {"L": L, "sessions": [], "assume": {"compute_s": C_S, "net_s": NET_S, "publish_s": PUB_S, "tick_s": TICK_S}}
    Ws = []
    for sid in sids:
        r = session_wait(sid, L)
        Ws.append(np.array(r.pop("W")))
        out["sessions"].append(r)
        print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}, flush=True)
    W = np.concatenate(Ws)
    for mode in ("fixed", "wm"):
        d = d_samples(W, L, mode)
        out[f"D_{mode}"] = {"p50": float(np.median(d)), "p90": float(np.percentile(d, 90)), "max": float(d.max()),
                            "samples": np.round(d[:5000], 3).tolist()}
        print(mode, "D p50/p90/max", round(float(np.median(d)), 3), round(float(np.percentile(d, 90)), 3), round(float(d.max()), 3))
    Path("runs/oneshot/latency_wm.json").write_text(json.dumps(out))


if __name__ == "__main__":
    from .split import load as load_split
    main(load_split()["lock"])
