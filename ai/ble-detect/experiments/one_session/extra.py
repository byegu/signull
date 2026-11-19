"""1세션 보정 실험의 추가 특징(모두 인과적 — 창 끝 이하 관측만).

1. 광고 주기 일치(`period_features`): 수신기 안의 연속 관측 간격 g(수신기 시계 t_rx_dev_ms, ms)를
   보정 세션에서 잰 대상 기기 광고 주기 P* 로 나눈다. k = round(g / P*), 잔차 r = |g − k·P*|.
   BLE 광고는 간격 advInterval + advDelay(0–10 ms 무작위, Core Spec Vol 6 Part B §4.4.2.2.1)라
   k 주기 간격의 흔들림은 대략 0–10·k ms 다. 그래서 r ≤ tol_base + tol_per_k·k 면 '주기 일치'로 센다.
   수신기가 일부 광고만 받아도(스캔 듀티) 간격이 주기의 정수배라 일치는 유지된다 — 수신기 배치·거리와 무관한
   기기 고유 성질이라는 가설(H1). P* 는 학습(보정) 세션의 정답 기기 간격에서만 구한다.
   - 창 = (end − W, end], 간격은 뒤쪽 관측 시각으로 창에 넣는다. 앞쪽 관측은 cap_ms 안이어야 한다(창 앞 관측 허용).
   - 출력: per_n(간격 수), per_match_frac(일치 비율), per_short_frac(g < 0.9·P* 비율), per_resid_mean(k 로 나눈 잔차 평균, 200 ms 에서 자름),
     per_n_match(일치 수).
2. RSSI 상대 순위(`rssi_rank`): 같은 창 끝(같은 틱)에 창이 있는 모든 토큰 중 rssi_max_rx 의 백분위(0–1).
   방의 절대 RSSI 눈금(수신기 이득·거리)을 지우려는 가설(H2). 같은 틱 안의 값만 쓰므로 인과적이다.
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
    cr = np.concatenate([[0.0], np.cumsum(np.minimum(rnorm[order], 200.0))])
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
            out["per_resid_mean"][idx] = np.where(cnt > 0, (cr[hi] - cr[lo]) / cnt, np.nan)
    return out


def rssi_rank(tab: pd.DataFrame) -> np.ndarray:
    """같은 window_end 의 토큰들 중 rssi_max_rx 백분위(평균 순위, 0–1). 토큰 1개면 1."""
    r = tab.groupby("window_end")["rssi_max_rx"].rank(method="average", pct=True)
    return r.to_numpy(np.float32)


def merged_gap_events(df: pd.DataFrame, cap_ms: int, cluster_ms: int = 50) -> pd.DataFrame:
    """모든 수신기 관측을 정렬 시각으로 합쳐 '광고 사건'(cluster_ms 안의 관측 = 같은 광고)을 만들고 사건 간격을 낸다.

    수신기마다 일부 광고만 받아도 서로 다른 수신기가 받은 광고를 이어 붙여 주기를 더 빨리 확인하려는 가설(H1b).
    정렬 시각 오차(수 ms)가 들어가므로 수신기 내 간격(`gap_events`)보다 덜 정밀하다. 출력 형식은 gap_events 와 같다.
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
