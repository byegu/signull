"""광고 주기·방 상대 RSSI 특징(featurizer-1.1.0, S15P31B104-236). 오프라인·실시간이 같은 함수를 쓴다.

모두 인과적이며 창 끝 E 와 버퍼 (E - 창 - cap, E] 만으로 같은 값이 나오도록 '바로 앞 관측'만 본다(버퍼 길이 무관).

1. 수신기 내 간격(gap_events): 같은 토큰, 같은 수신기의 연속 관측 간격 g(수신기 시계 t_rx_dev_ms). 0 < g <= cap 만.
2. 합친 광고 사건 간격(merged_gap_events): 같은 토큰의 모든 수신기 관측을 정렬 시각으로 놓고, 바로 앞 관측과
   50 ms 넘게 떨어진 관측을 새 광고 사건의 시작으로 본다. g = 사건 시작 - 바로 앞 사건 시작(0 < g <= cap).
   (실험 초기 정의와 같다. R14 에서 잠시 '바로 앞 관측과의 간격'으로 바꿨다가 R15 에서 버퍼 일치를 증명하고 되돌림.)
3. 주기 일치(period_features): g 를 대상 주기 P*(보정 세션 값)로 나눠 k = round(g/P*), 잔차 |g - k P*| <= 4 + 6k ms 면 일치.
   BLE 광고 간격 = advInterval + advDelay(0-10 ms 무작위, Core Spec Vol 6 Part B 4.4.2.2.1). g < 0.9 P* 는 짧은 간격.
   창 = (E - W, E], 간격은 뒤쪽 관측 시각으로 넣는다.
4. rssi_rank: 같은 창 끝의 모든 토큰 창 중 rssi_max_rx 백분위(평균 순위).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def gap_events(df: pd.DataFrame, cap_ms: int) -> pd.DataFrame:
    """(src_key, t 뒤쪽 관측 정렬 시각, g 수신기 시계 간격) 표. 정확한 반복 보고·간격 0·cap 초과는 뺀다."""
    d = df
    if "is_exact_dup" in d.columns:
        d = d[~d["is_exact_dup"].fillna(False).astype(bool)]
    d = d[d["src_key"].notna() & d["t_rx_dev_ms"].notna()]
    d = d.sort_values(["src_key", "receiver_id", "t_rx_dev_ms"], kind="stable")
    src = d["src_key"].astype(str).to_numpy()
    rx = d["receiver_id"].astype(str).to_numpy()
    tdev = d["t_rx_dev_ms"].to_numpy(np.int64)
    tal = d["t_aligned_ms"].to_numpy(np.int64)
    same = np.zeros(len(d), bool)
    same[1:] = (src[1:] == src[:-1]) & (rx[1:] == rx[:-1])
    g = np.zeros(len(d), np.int64)
    g[1:] = tdev[1:] - tdev[:-1]
    ok = same & (g > 0) & (g <= cap_ms)
    return pd.DataFrame({"src_key": src[ok], "t": tal[ok], "g": g[ok].astype(np.int32)})


def period_features(ev: pd.DataFrame, src: np.ndarray, ends: np.ndarray, window_ms: int, pstar: float,
                    tol_base: float = 4.0, tol_per_k: float = 6.0) -> dict[str, np.ndarray]:
    """창(src, end)마다 주기 일치 특징. ev 는 gap_events 결과, pstar 는 보정 세션 대상 주기(ms)."""
    n = len(src)
    out = {k: np.zeros(n, np.float32) for k in ("per_n", "per_n_match", "per_match_frac", "per_short_frac")}
    out["per_resid_mean"] = np.full(n, np.nan, np.float32)
    if n == 0 or len(ev) == 0:
        for k in ("per_match_frac", "per_short_frac"):
            out[k][:] = np.nan
        return out
    g = ev["g"].to_numpy(np.float64)
    k = np.rint(g / pstar)
    short = g < 0.9 * pstar
    kk = np.maximum(k, 1)
    resid = np.abs(g - kk * pstar)
    match = (~short) & (resid <= tol_base + tol_per_k * kk)
    rnorm = resid / kk
    # 토큰별 시간순 누적합
    order = np.lexsort((ev["t"].to_numpy(), ev["src_key"].to_numpy()))
    es = ev["src_key"].to_numpy()[order]
    et = ev["t"].to_numpy()[order]
    cm = np.concatenate([[0], np.cumsum(match[order])])
    # 잔차는 µs 정수로 누적한다: 부동소수 누적합은 앞 이력 길이(오프라인 세션 전체 vs 실시간 버퍼)에 따라 끝자리가 달라진다(R15)
    cr = np.concatenate([[0], np.cumsum(np.rint(np.minimum(rnorm[order], 200.0) * 1000.0).astype(np.int64))])
    cs = np.concatenate([[0], np.cumsum(short[order])])
    ukeys, first = np.unique(es, return_index=True)
    last = np.append(first[1:], len(es))
    pos = {kx: (a, b) for kx, a, b in zip(ukeys, first, last)}
    # 창별
    s_src = pd.Series(src)
    for key, idx in s_src.groupby(s_src).indices.items():
        if key not in pos:
            out["per_match_frac"][idx] = np.nan
            out["per_short_frac"][idx] = np.nan
            continue
        a, b = pos[key]
        tt = et[a:b]
        e = ends[idx]
        hi = a + np.searchsorted(tt, e, side="right")
        lo = a + np.searchsorted(tt, e - window_ms, side="right")
        cnt = (hi - lo).astype(np.float32)
        nm = (cm[hi] - cm[lo]).astype(np.float32)
        ns = (cs[hi] - cs[lo]).astype(np.float32)
        out["per_n"][idx] = cnt
        out["per_n_match"][idx] = nm
        with np.errstate(invalid="ignore", divide="ignore"):
            out["per_match_frac"][idx] = np.where(cnt > 0, nm / cnt, np.nan)
            out["per_short_frac"][idx] = np.where(cnt > 0, ns / cnt, np.nan)
        with np.errstate(invalid="ignore", divide="ignore"):
            out["per_resid_mean"][idx] = np.where(cnt > 0, (cr[hi] - cr[lo]) / 1000.0 / cnt, np.nan)
    return out


def rssi_rank(tab: pd.DataFrame) -> np.ndarray:
    """같은 window_end 의 토큰들 중 rssi_max_rx 백분위(평균 순위, 0–1). 토큰 1개면 1."""
    r = tab.groupby("window_end")["rssi_max_rx"].rank(method="average", pct=True)
    return r.to_numpy(np.float32)


def merged_gap_events(df: pd.DataFrame, cap_ms: int, cluster_ms: int = 50) -> pd.DataFrame:
    """합친 광고 사건 간격(모듈 설명 2): 사건 시작 = 같은 토큰 바로 앞 관측과 cluster_ms 넘게 떨어진 관측(토큰 첫 관측 포함),
    g = 사건 시작 − 바로 앞 사건 시작(0 < g ≤ cap). 출력 형식은 gap_events 와 같다(t = 사건 시작의 정렬 시각).

    실시간 버퍼 (E − W − cap − 1 s, E] 와 같은 값인 이유(R15): 창에 들어가는 간격은 t > E − W 이고 g ≤ cap 이라 앞 사건 시작이
    E − W − cap 이후 → 버퍼 시작보다 1 s 뒤라 그 관측의 '사건 시작' 판정(바로 앞 관측)이 버퍼 안에서 정해진다. 앞 사건 시작이
    더 이르면(오프라인 g > cap) 실시간에서는 버퍼 첫 관측이 시작으로 잡혀도 역시 g > cap 이라 둘 다 빠진다.
    """
    d = df
    if "is_exact_dup" in d.columns:
        d = d[~d["is_exact_dup"].fillna(False).astype(bool)]
    d = d[d["src_key"].notna()]
    d = d.sort_values(["src_key", "t_aligned_ms"], kind="stable")
    src = d["src_key"].astype(str).to_numpy()
    t = d["t_aligned_ms"].to_numpy(np.int64)
    same = np.zeros(len(d), bool)
    same[1:] = src[1:] == src[:-1]
    dt = np.zeros(len(d), np.int64)
    dt[1:] = t[1:] - t[:-1]
    new_ev = ~same | (dt > cluster_ms)
    es, et = src[new_ev], t[new_ev]
    same_e = np.zeros(len(es), bool)
    same_e[1:] = es[1:] == es[:-1]
    g = np.zeros(len(es), np.int64)
    g[1:] = et[1:] - et[:-1]
    ok = same_e & (g > 0) & (g <= cap_ms)
    return pd.DataFrame({"src_key": es[ok], "t": et[ok], "g": g[ok].astype(np.int32)})
