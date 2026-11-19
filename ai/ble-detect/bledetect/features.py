"""공통 특징기(Featurizer) — 오프라인 창 생성과 replay/live 가 같은 함수 하나(`_compute`)를 쓴다.

예측 단위 = (session_id, src_key, window_end). 창 = (end − window_s, end], end 이하 관측만 사용(인과적).
창 끝은 hop 격자(세션 상대 0 기준)에 놓이고, 수신기별 관측 수 최댓값이 min_obs_in_window 이상인 토큰만 창을 낸다
(관측 0 창은 예측 없음 — 음성이 아님. 선택 효과로 문서화).

다중 수신기: 같은 광고를 k 대가 받으면 k 건의 보고이지 k 개의 사건이 아니다. 개수형 특징은 수신기별로 센 뒤
max/median 으로 합치고(절대 합하지 않음) n_receivers_seen 을 따로 둔다. 비율형(pdu_frac_* 등)은 수신기 전체 보고에서
분자·분모를 함께 세므로 중복이 고르게 들어가면 비율은 유지된다.

시간 간격 특징은 `obs_gap_*`(관측 간격)이다. 스캐너 듀티·수신 누락이 섞이므로 '광고 간격'이 아니다.

정답 근거 필드(name_pattern_id)·src_key·receiver_id·boot_id·RSSI(기본)는 특징 계산에 쓰지 않는다.
src_key·receiver_id 는 묶음(group) 키로만 쓰며 특징 값에는 들어가지 않는다(토큰 순열 불변 — tests).

재현성: 정수 ms·정수 누적합으로 계산해 같은 관측이면 오프라인·온라인 결과가 비트 단위로 같다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

FEATURIZER_VERSION = "featurizer-1.0.0"
FEATURIZER_VERSION_V11 = "featurizer-1.1.0"
"""1.1.0 = 1.0.0 + 선택 특징(광고 주기 `period_pstar_ms`, 방 안 RSSI 순위 `rssi_rank`, 수신기 비율 `n_rx_installed`).
선택 특징을 하나도 켜지 않으면 1.0.0 그대로(출력·featurizer.json 동일)."""
FEATURIZER_VERSIONS = (FEATURIZER_VERSION, FEATURIZER_VERSION_V11)
UNK = "__UNK__"
NA = "__NA__"

PDU_TYPES = ("ADV_IND", "ADV_NONCONN_IND", "ADV_SCAN_IND", "ADV_DIRECT_IND", "SCAN_RSP",
             "EXT_ADV_CONN", "EXT_ADV_NONCONN", "OTHER")

# 기본 설정(include_detail_features=false, use_rssi=false) 기준 목록. 실제 목록은 Featurizer 속성.
CATEGORICAL_COMMON = ("cat_company_id", "cat_service_uuid_set", "cat_pdu_type_last")
CATEGORICAL_DETAIL = ("cat_ad_types", "cat_addr_kind", "cat_flags", "cat_primary_phy")
NUMERIC_COMMON = (
    "n_obs_max_rx", "n_obs_median_rx", "n_receivers_seen", "obs_rate_max_rx_hz", "window_span_ms",
    "time_since_last_obs_ms",
    "obs_gap_mean_ms", "obs_gap_std_ms", "obs_gap_min_ms", "obs_gap_max_ms", "obs_gap_long_frac", "obs_gap_missing",
    "content_change_rate", "content_change_missing", "pdu_switch_count",
    *(f"pdu_frac_{p}" for p in PDU_TYPES),
    "company_id_present_frac", "service_uuid_present_frac", "n_service_uuids_last", "svc_has_16bit_last",
    "svc_has_128bit_last", "tx_power_present_frac", "tx_power_last", "tx_power_missing",
)
NUMERIC_DETAIL = ("adv_len_mean", "adv_len_std", "adv_len_min", "adv_len_max", "adv_len_missing", "mfg_len_mean",
                  "mfg_len_missing", "ad_types_n_last", "flags_present_frac", "secondary_phy_present_frac")
NUMERIC_RSSI = ("rssi_mean_median_rx", "rssi_max_rx")
# 실험용(기본 끔, docs/FA_EXPERIMENTS.md E4·E5). 켜지 않으면 출력·featurizer.json 이 바뀌지 않는다.
NUMERIC_HISTORY = ("hist_age_ms", "hist_n_obs_max_rx", "hist_gap_mean_ms", "hist_gap_cv", "hist_gap_min_ms",
                   "hist_bare_frac", "hist_sig_change_rate", "hist_n_pdu_types")
NUMERIC_RSSI_SPREAD = ("rssi_rx_spread_db",)
# featurizer-1.1.0 선택 특징(S15P31B104-236, bledetect.period)
NUMERIC_PERIOD = ("per_n", "per_n_match", "per_match_frac", "per_short_frac", "per_resid_mean",
                  "pm_n", "pm_n_match", "pm_match_frac", "pm_short_frac", "pm_resid_mean")
NUMERIC_RANK = ("rssi_rank",)
NUMERIC_RXFRAC = ("rx_frac",)
SEQ_COMMON = ("seq_n_obs_max_rx_log", "seq_n_receivers", "seq_content_change_frac", "seq_pdu_adv_ind_frac",
              "seq_pdu_nonconn_frac", "seq_pdu_ext_frac", "seq_obs_gap_min_log", "seq_tx_power_present_frac",
              "seq_company_present_frac")
SEQ_DETAIL = ("seq_adv_len_mean",)
SEQ_RSSI = ("seq_rssi_max",)

CATEGORICAL_FEATURES = CATEGORICAL_COMMON
SEQ_FEATURES = SEQ_COMMON
TABULAR_FEATURES = NUMERIC_COMMON + CATEGORICAL_COMMON

_CAT_SOURCE = {"cat_company_id": "company_id", "cat_service_uuid_set": "svc_set", "cat_pdu_type_last": "pdu_type",
               "cat_ad_types": "ad_types", "cat_addr_kind": "addr_kind", "cat_flags": "flags",
               "cat_primary_phy": "primary_phy"}

OBS_INPUT_COLUMNS = ("t_aligned_ms", "src_key", "receiver_id", "pdu_type", "company_id", "service_uuids",
                     "tx_power_dbm", "addr_kind", "adv_props", "adv_len", "ad_types", "flags", "mfg_len",
                     "primary_phy", "secondary_phy", "rssi_dbm", "is_exact_dup")
T_SHIFT = 37  # 합성 키: ((group) << 37) + t, t < 2^37 ms(≈1.6 일)


@dataclass(frozen=True)
class WindowParams:
    bin_ms: int
    window_ms: int
    hop_ms: int
    min_obs: int
    long_gap_ms: int
    cap_ms: int

    @property
    def T(self) -> int:
        return self.window_ms // self.bin_ms

    @classmethod
    def from_cfg(cls, w: dict) -> "WindowParams":
        b, wn, h = (int(round(w[k] * 1000)) for k in ("bin_s", "window_s", "hop_s"))
        if wn % b or h % b:
            raise ValueError("window_s, hop_s 는 bin_s 의 정수배여야 합니다")
        return cls(b, wn, h, int(w.get("min_obs_in_window", 1)), int(round(w["long_gap_s"] * 1000)),
                   int(round(w["tsl_cap_s"] * 1000)))


# ---------------------------------------------------------------- 관측 준비

def _svc_norm(s: pd.Series) -> pd.Series:
    def f(v):
        if v is None or (isinstance(v, float) and np.isnan(v)) or v == "":
            return None
        return ";".join(sorted({p.strip().upper() for p in str(v).split(";") if p.strip()})) or None
    u = pd.unique(s.astype(object))
    m = {x: f(x) for x in u}
    return s.astype(object).map(m)


def _num(s: pd.Series) -> np.ndarray:
    return pd.to_numeric(s, errors="coerce").to_numpy(dtype=np.float64)


def _strcol(df: pd.DataFrame, c: str) -> pd.Series:
    if c not in df.columns:
        return pd.Series([None] * len(df), index=df.index, dtype=object)
    s = df[c].astype(object)
    return s.where(s.notna() & (s != ""), None)


class ObsArrays:
    """특징 계산용 관측 배열. 입력 DataFrame 의 행 순서(pos)를 동률 정렬 기준으로 쓴다."""

    def __init__(self, df: pd.DataFrame, include_detail: bool, use_rssi: bool, history_ms: int = 0,
                 rssi_spread: bool = False):
        if "is_exact_dup" in df.columns:
            df = df[~df["is_exact_dup"].fillna(False).astype(bool)]
        df = df[df["src_key"].notna()]
        n = len(df)
        self.n = n
        self.src_str, src_code = np.unique(df["src_key"].astype(str).to_numpy(), return_inverse=True)
        self.src = src_code.astype(np.int64)
        rx_str, rx_code = np.unique(df["receiver_id"].astype(str).to_numpy(), return_inverse=True)
        self.n_rx = len(rx_str)
        self.rx = rx_code.astype(np.int64)
        t = df["t_aligned_ms"].to_numpy(dtype=np.int64)
        self.t = np.maximum(t, 1)  # 세션 머리보다 앞선 정렬 오차 관측은 첫 bin 으로
        self.pos = np.arange(n, dtype=np.int64)
        pdu = _strcol(df, "pdu_type")
        self.pdu_code = pdu.map({p: i for i, p in enumerate(PDU_TYPES)}).fillna(len(PDU_TYPES) - 1).to_numpy(np.int64)
        company = _strcol(df, "company_id")
        svc_set = _svc_norm(_strcol(df, "service_uuids"))
        tx = _num(df["tx_power_dbm"]) if "tx_power_dbm" in df else np.full(n, np.nan)
        self.company_present = company.notna().to_numpy(np.int64)
        self.svc_present = svc_set.notna().to_numpy(np.int64)
        self.tx_present = (~np.isnan(tx)).astype(np.int64)
        self.tx = tx
        parts = svc_set.fillna("").str.split(";")
        self.n_svc = parts.map(lambda p: sum(1 for x in p if x)).to_numpy(np.float64)
        self.svc16 = parts.map(lambda p: float(any(len(x) == 4 for x in p))).to_numpy(np.float64)
        self.svc128 = parts.map(lambda p: float(any(len(x) >= 32 for x in p))).to_numpy(np.float64)
        self.cat = {"company_id": company.to_numpy(object), "svc_set": svc_set.to_numpy(object),
                    "pdu_type": pdu.to_numpy(object)}
        sig_cols = [pdu, company, svc_set, df["tx_power_dbm"].astype(object) if "tx_power_dbm" in df else pdu * 0]
        self.include_detail = include_detail
        if include_detail:
            for c in ("ad_types", "addr_kind", "flags", "primary_phy"):
                self.cat[c] = _strcol(df, c).to_numpy(object)
            self.adv_len = _num(df["adv_len"]) if "adv_len" in df else np.full(n, np.nan)
            self.mfg_len = _num(df["mfg_len"]) if "mfg_len" in df else np.full(n, np.nan)
            ad = _strcol(df, "ad_types")
            self.ad_n = ad.fillna("").map(lambda v: float(len([x for x in v.split(";") if x])) if v else np.nan).to_numpy(np.float64)
            self.flags_present = _strcol(df, "flags").notna().to_numpy(np.int64)
            self.sec_phy_present = _strcol(df, "secondary_phy").notna().to_numpy(np.int64)
            sig_cols += [_strcol(df, c) for c in ("addr_kind", "adv_props", "ad_types", "flags", "primary_phy",
                                                  "secondary_phy")]
            sig_cols += [df[c].astype(object) if c in df else pdu * 0 for c in ("adv_len", "mfg_len")]
        self.use_rssi = use_rssi
        if use_rssi:
            self.rssi = _num(df["rssi_dbm"])
        # 실험 플래그(기본 끔): 긴 이력 특징 구간 길이(ms, 0 = 끔), 수신기 간 RSSI 폭
        self.history_ms = int(history_ms)
        self.rssi_spread = bool(rssi_spread)
        if self.history_ms:
            # '맨' 보고: company·서비스 UUID·tx_power 가 모두 없는 보고
            self.bare = ((1 - self.company_present) * (1 - self.svc_present) * (1 - self.tx_present)).astype(np.int64)
        # 내용 서명: 정답 근거(name_pattern_id)·신원(src_key)·RSSI 를 빼고 만든다.
        sig_str = pd.Series(["|".join("" if (v is None or (isinstance(v, float) and np.isnan(v))) else str(v)
                                      for v in row) for row in zip(*[c.to_numpy(object) for c in sig_cols])],
                            dtype=object) if n else pd.Series([], dtype=object)
        self.sig = pd.util.hash_array(sig_str.to_numpy(object)).astype(np.int64) if n else np.zeros(0, np.int64)


# ---------------------------------------------------------------- 공통 계산 핵심

def _cum(x: np.ndarray) -> np.ndarray:
    out = np.zeros(len(x) + 1, dtype=np.result_type(x.dtype, np.int64) if x.dtype.kind in "iub" else np.float64)
    np.cumsum(x, out=out[1:])
    return out


def _range_reduce(func, a: np.ndarray, lo: np.ndarray, hi: np.ndarray, empty_val: float) -> np.ndarray:
    """a[lo:hi] 구간별 func(np.minimum/np.maximum). 빈 구간은 empty_val. 희소 표(sparse table)로 O(1) 질의."""
    lo = np.asarray(lo, dtype=np.int64)
    hi = np.asarray(hi, dtype=np.int64)
    if len(lo) == 0:
        return np.zeros(0)
    a = np.asarray(a, dtype=np.float64)
    if len(a) == 0:
        return np.full(len(lo), empty_val)
    levels = [a]
    k = 1
    while (1 << k) <= len(a):
        prev = levels[-1]
        half = 1 << (k - 1)
        levels.append(func(prev[:-half], prev[half:]))
        k += 1
    ln = np.maximum(hi - lo, 1)
    j = np.floor(np.log2(ln)).astype(np.int64)
    out = np.full(len(lo), empty_val, dtype=np.float64)
    ok = hi > lo
    for lv in np.unique(j[ok]):
        sel = ok & (j == lv)
        tbl = levels[lv]
        l_, h_ = lo[sel], hi[sel]
        out[sel] = func(tbl[l_], tbl[h_ - (1 << lv)])
    return out


def _nan_reduce(fn, m: np.ndarray) -> np.ndarray:
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return fn(m, axis=1)


def _compute(o: ObsArrays, p: WindowParams, ends: np.ndarray | None, end_max: int | None,
             fixed_end: int | None = None):
    """창 특징 계산(오프라인·온라인 공용 단일 경로).

    ends=None & fixed_end=None: 관측에서 모든 창 끝을 만든다(end ≤ end_max).
    fixed_end: 그 끝에서 관측이 있는 모든 토큰의 창(실시간 한 틱).
    반환: (win_src[int], win_end[int], numeric dict, cat dict(raw str), seq_raw[N,T,F], mask, tsl_ms, pad)
    """
    W, B, H, cap = p.window_ms, p.bin_ms, p.hop_ms, p.cap_ms
    T = p.T
    n = o.n
    R = max(o.n_rx, 1)
    # 순서 A(합산): src, t, rx, pos
    oa = np.lexsort((o.pos, o.rx, o.t, o.src))
    sA, tA = o.src[oa], o.t[oa]
    keyA = (sA << T_SHIFT) + tA
    # 순서 B(수신기별): src, rx, t, pos
    ob = np.lexsort((o.pos, o.t, o.rx, o.src))
    sB, rB, tB = o.src[ob], o.rx[ob], o.t[ob]
    gB = sB * R + rB
    keyB = (gB << T_SHIFT) + tB
    sameB = np.zeros(n, dtype=bool)
    sameB[1:] = gB[1:] == gB[:-1]
    gapB = np.zeros(n, dtype=np.int64)
    gapB[1:] = tB[1:] - tB[:-1]
    gapB = np.where(sameB, gapB, 0)
    sigB = o.sig[ob]
    pduB = o.pdu_code[ob]
    chgB = np.zeros(n, dtype=np.int64)
    chgB[1:] = (sigB[1:] != sigB[:-1])
    chgB &= sameB
    swB = np.zeros(n, dtype=np.int64)
    swB[1:] = (pduB[1:] != pduB[:-1])
    swB &= sameB
    longB = (gapB > p.long_gap_ms).astype(np.int64) & sameB

    # ---- 창 끝 목록
    if fixed_end is not None:
        srcs = np.unique(sA[(tA > fixed_end - W) & (tA <= fixed_end)])
        win_src = srcs.astype(np.int64)
        win_end = np.full(len(srcs), fixed_end, dtype=np.int64)
    elif ends is None:
        if n == 0:
            win_src = win_end = np.zeros(0, np.int64)
        else:
            a = -(-tA // H)                      # ceil(t/H)
            b = -(-(tA + W) // H)                # 배타적 끝
            first = np.ones(n, dtype=bool)
            first[1:] = sA[1:] != sA[:-1]
            prev_b = np.zeros(n, dtype=np.int64)
            prev_b[1:] = b[:-1]
            newrun = first | (a > prev_b)
            run_id = np.cumsum(newrun) - 1
            run_start = a[newrun]
            run_src = sA[newrun]
            run_end = np.zeros(len(run_start), dtype=np.int64)
            np.maximum.at(run_end, run_id, b)
            if end_max is not None:
                run_end = np.minimum(run_end, end_max // H + 1)
            lens = np.maximum(run_end - run_start, 0)
            win_src = np.repeat(run_src, lens)
            offs = np.arange(lens.sum()) - np.repeat(np.cumsum(lens) - lens, lens)
            win_end = (np.repeat(run_start, lens) + offs) * H
    else:
        raise ValueError("ends 직접 지정은 지원하지 않음")
    NW = len(win_end)

    # ---- 합산(순서 A) 창 범위
    loA = np.searchsorted(keyA, (win_src << T_SHIFT) + win_end - W, side="right")
    hiA = np.searchsorted(keyA, (win_src << T_SHIFT) + win_end, side="right")
    cntA = hiA - loA
    # ---- 수신기별 창 범위 [NW, R]
    gq = win_src[:, None] * R + np.arange(R)[None, :]
    loB = np.searchsorted(keyB, (gq << T_SHIFT) + (win_end - W)[:, None], side="right")
    hiB = np.searchsorted(keyB, (gq << T_SHIFT) + win_end[:, None], side="right")
    nR = hiB - loB
    n_max = nR.max(axis=1) if NW else np.zeros(0, np.int64)
    keep = (n_max >= p.min_obs) & (cntA > 0)
    if not keep.all():
        win_src, win_end, loA, hiA, cntA, loB, hiB, nR, n_max = (x[keep] for x in (win_src, win_end, loA, hiA, cntA,
                                                                                  loB, hiB, nR, n_max))
        NW = len(win_end)

    num: dict[str, np.ndarray] = {}
    nRf = nR.astype(np.float64)
    seen = nR > 0
    num["n_obs_max_rx"] = n_max.astype(np.float64)
    num["n_obs_median_rx"] = _nan_reduce(np.nanmedian, np.where(seen, nRf, np.nan)) if NW else np.zeros(0)
    num["n_receivers_seen"] = seen.sum(axis=1).astype(np.float64)
    num["obs_rate_max_rx_hz"] = n_max / (W / 1000.0)
    last = hiA - 1
    first = loA
    num["window_span_ms"] = (tA[last] - tA[first]).astype(np.float64) if NW else np.zeros(0)
    num["time_since_last_obs_ms"] = (win_end - tA[last]).astype(np.float64) if NW else np.zeros(0)

    # 수신기별 간격·변화(창 안의 연속 쌍만): 인덱스 lo+1 .. hi-1
    G, G2, L, C, S = _cum(gapB), _cum(gapB * gapB), _cum(longB), _cum(chgB), _cum(swB)
    lo1 = np.minimum(loB + 1, hiB)
    npair = (hiB - lo1).astype(np.float64)
    has = npair > 0
    sg = (G[hiB] - G[lo1]).astype(np.float64)
    sg2 = (G2[hiB] - G2[lo1]).astype(np.float64)
    with np.errstate(all="ignore"):
        gmean = np.where(has, sg / npair, np.nan)
        gstd = np.where(has, np.sqrt(np.maximum(sg2 / npair - gmean ** 2, 0.0)), np.nan)
        glong = np.where(has, (L[hiB] - L[lo1]) / npair, np.nan)
        crate = np.where(has, (C[hiB] - C[lo1]) / npair, np.nan)
    gmin = np.where(has, _range_reduce(np.minimum, gapB, lo1.ravel(), hiB.ravel(), np.inf).reshape(nR.shape), np.nan)
    gmax = np.where(has, _range_reduce(np.maximum, gapB, lo1.ravel(), hiB.ravel(), -np.inf).reshape(nR.shape), np.nan)
    num["obs_gap_mean_ms"] = _nan_reduce(np.nanmedian, gmean)
    num["obs_gap_std_ms"] = _nan_reduce(np.nanmedian, gstd)
    num["obs_gap_min_ms"] = _nan_reduce(np.nanmin, gmin)
    num["obs_gap_max_ms"] = _nan_reduce(np.nanmedian, gmax)
    num["obs_gap_long_frac"] = _nan_reduce(np.nanmedian, glong)
    num["obs_gap_missing"] = (~has.any(axis=1)).astype(np.float64)
    num["content_change_rate"] = _nan_reduce(np.nanmedian, crate)
    num["content_change_missing"] = num["obs_gap_missing"].copy()
    num["pdu_switch_count"] = (S[hiB] - S[lo1]).max(axis=1).astype(np.float64) if NW else np.zeros(0)

    # 합산 비율
    cnt = np.maximum(cntA, 1).astype(np.float64)
    pduA = o.pdu_code[oa]
    for i, name in enumerate(PDU_TYPES):
        P = _cum((pduA == i).astype(np.int64))
        num[f"pdu_frac_{name}"] = (P[hiA] - P[loA]) / cnt
    for nm, arr in (("company_id_present_frac", o.company_present), ("service_uuid_present_frac", o.svc_present),
                    ("tx_power_present_frac", o.tx_present)):
        P = _cum(arr[oa])
        num[nm] = (P[hiA] - P[loA]) / cnt
    li = oa[last] if NW else np.zeros(0, np.int64)
    num["n_service_uuids_last"] = o.n_svc[li]
    num["svc_has_16bit_last"] = o.svc16[li]
    num["svc_has_128bit_last"] = o.svc128[li]
    txl = o.tx[li]
    num["tx_power_missing"] = np.isnan(txl).astype(np.float64)
    num["tx_power_last"] = txl
    if o.include_detail:
        al = o.adv_len[oa]
        okl = ~np.isnan(al)
        A0, A1, A2 = _cum(okl.astype(np.int64)), _cum(np.where(okl, al, 0).astype(np.int64)), \
            _cum(np.where(okl, al, 0).astype(np.int64) ** 2)
        na = (A0[hiA] - A0[loA]).astype(np.float64)
        with np.errstate(all="ignore"):
            m = np.where(na > 0, (A1[hiA] - A1[loA]) / na, np.nan)
            num["adv_len_mean"] = m
            num["adv_len_std"] = np.where(na > 0, np.sqrt(np.maximum((A2[hiA] - A2[loA]) / na - m ** 2, 0)), np.nan)
        num["adv_len_min"] = np.where(na > 0, _range_reduce(np.minimum, np.where(okl, al, np.inf), loA, hiA, np.inf), np.nan)
        num["adv_len_max"] = np.where(na > 0, _range_reduce(np.maximum, np.where(okl, al, -np.inf), loA, hiA, -np.inf), np.nan)
        num["adv_len_missing"] = (na == 0).astype(np.float64)
        ml = o.mfg_len[oa]
        okm = ~np.isnan(ml)
        M0, M1 = _cum(okm.astype(np.int64)), _cum(np.where(okm, ml, 0).astype(np.int64))
        nm_ = (M0[hiA] - M0[loA]).astype(np.float64)
        with np.errstate(all="ignore"):
            num["mfg_len_mean"] = np.where(nm_ > 0, (M1[hiA] - M1[loA]) / nm_, np.nan)
        num["mfg_len_missing"] = (nm_ == 0).astype(np.float64)
        num["ad_types_n_last"] = o.ad_n[li]
        for nm, arr in (("flags_present_frac", o.flags_present), ("secondary_phy_present_frac", o.sec_phy_present)):
            P = _cum(arr[oa])
            num[nm] = (P[hiA] - P[loA]) / cnt
    if o.use_rssi:
        rsB = o.rssi[ob]
        okr = ~np.isnan(rsB)
        R0, R1 = _cum(okr.astype(np.int64)), _cum(np.where(okr, rsB, 0).astype(np.int64))
        nr = (R0[hiB] - R0[loB]).astype(np.float64)
        with np.errstate(all="ignore"):
            num["rssi_mean_median_rx"] = _nan_reduce(np.nanmedian, np.where(nr > 0, (R1[hiB] - R1[loB]) / nr, np.nan))
        rmax = _range_reduce(np.maximum, np.where(okr, rsB, -np.inf), loB.ravel(), hiB.ravel(), -np.inf).reshape(nR.shape)
        num["rssi_max_rx"] = _nan_reduce(np.nanmax, np.where(np.isfinite(rmax), rmax, np.nan))
        if o.rssi_spread:
            with np.errstate(all="ignore"):
                rmean = np.where(nr > 0, (R1[hiB] - R1[loB]) / np.maximum(nr, 1), np.nan)
            nrx = (nr > 0).sum(axis=1) if NW else np.zeros(0, np.int64)
            spread = _nan_reduce(np.nanmax, rmean) - _nan_reduce(np.nanmin, rmean) if NW else np.zeros(0)
            num["rssi_rx_spread_db"] = np.where(nrx >= 2, spread, np.nan)
    if o.history_ms:
        _history_features(o, p, num, keyA, keyB, tA, win_src, win_end, gq, hiA, hiB, gapB, chgB, G, G2, C, oa, NW)
    cat = {name: o.cat[src][li] for name, src in _CAT_SOURCE.items() if src in o.cat}

    # ---- 시퀀스: (src, bin) 칸별 집계 후 창마다 T 칸을 모은다
    seq_names = list(SEQ_COMMON) + (list(SEQ_DETAIL) if o.include_detail else []) + (list(SEQ_RSSI) if o.use_rssi else [])
    F = len(seq_names)
    binB = -(-tB // B)
    # 이전 같은-수신기 관측과의 간격이 cap 이하일 때만 변화·간격을 센다(버퍼 길이와 무관하게 같은 값)
    nearB = sameB & (gapB <= cap)
    chg_bin = (chgB.astype(bool) & nearB).astype(np.int64)
    gap_bin = np.where(nearB, gapB, cap).astype(np.float64)
    # (src, bin, rx) 단위 개수
    order_c = np.lexsort((rB, binB, sB))
    cs, cb, cr = sB[order_c], binB[order_c], rB[order_c]
    newc = np.ones(n, dtype=bool)
    newc[1:] = (cs[1:] != cs[:-1]) | (cb[1:] != cb[:-1]) | (cr[1:] != cr[:-1])
    starts_c = np.flatnonzero(newc)
    cnt_c = np.diff(np.append(starts_c, n))
    s_c, b_c = cs[starts_c], cb[starts_c]
    newsb = np.ones(len(starts_c), dtype=bool)
    newsb[1:] = (s_c[1:] != s_c[:-1]) | (b_c[1:] != b_c[:-1])
    sb_id = np.cumsum(newsb) - 1
    nsb = int(newsb.sum())
    sb_src, sb_bin = s_c[newsb], b_c[newsb]
    sb_max = np.zeros(nsb, dtype=np.int64)
    np.maximum.at(sb_max, sb_id, cnt_c)
    sb_nrx = np.bincount(sb_id, minlength=nsb).astype(np.float64)
    # 칸별 합산 비율: 관측을 (src, bin) 칸 번호로
    obs_sb = np.empty(n, dtype=np.int64)
    obs_sb[order_c] = np.repeat(sb_id, cnt_c) if n else np.zeros(0, np.int64)
    sb_tot = np.bincount(obs_sb, minlength=nsb).astype(np.float64)
    sb_tot_safe = np.maximum(sb_tot, 1)

    def frac(arr_b):
        return np.bincount(obs_sb, weights=arr_b.astype(np.float64), minlength=nsb) / sb_tot_safe

    sb_feat = np.zeros((nsb, F), dtype=np.float64)
    sb_feat[:, 0] = np.log1p(sb_max)
    sb_feat[:, 1] = sb_nrx
    sb_feat[:, 2] = frac(chg_bin)
    sb_feat[:, 3] = frac(pduB == 0)
    sb_feat[:, 4] = frac(pduB == 1)
    sb_feat[:, 5] = frac((pduB == 5) | (pduB == 6))
    gmin_sb = np.full(nsb, float(cap))
    np.minimum.at(gmin_sb, obs_sb, gap_bin)
    sb_feat[:, 6] = np.log1p(gmin_sb)
    sb_feat[:, 7] = frac(o.tx_present[ob])
    sb_feat[:, 8] = frac(o.company_present[ob])
    j = 9
    if o.include_detail:
        alB = o.adv_len[ob]
        ok = ~np.isnan(alB)
        num_ = np.bincount(obs_sb, weights=np.where(ok, alB, 0.0), minlength=nsb)
        den_ = np.bincount(obs_sb, weights=ok.astype(np.float64), minlength=nsb)
        with np.errstate(all="ignore"):
            sb_feat[:, j] = np.where(den_ > 0, num_ / np.maximum(den_, 1), 0.0)
        j += 1
    if o.use_rssi:
        rsB = o.rssi[ob]
        mx = np.full(nsb, -np.inf)
        np.maximum.at(mx, obs_sb, np.where(np.isnan(rsB), -np.inf, rsB))
        sb_feat[:, j] = np.where(np.isfinite(mx), mx, 0.0)
        j += 1
    sb_key = (sb_src << T_SHIFT) + sb_bin + (1 << (T_SHIFT - 1))
    kend = win_end // B
    bins = kend[:, None] - (T - 1) + np.arange(T)[None, :]        # [NW, T]
    qkey = (win_src[:, None] << T_SHIFT) + bins + (1 << (T_SHIFT - 1))
    pos_ = np.searchsorted(sb_key, qkey)
    pos_c = np.minimum(pos_, max(nsb - 1, 0))
    hit = (nsb > 0) & (sb_key[pos_c] == qkey) if nsb else np.zeros(qkey.shape, dtype=bool)
    seq = np.where(hit[..., None], sb_feat[pos_c], 0.0) if nsb else np.zeros((NW, T, F))
    mask = hit.astype(np.float32)
    # time_since_last_obs: bin 끝 시각 기준 마지막 관측(합산)까지, cap 상한
    bend = bins * B
    qk = (win_src[:, None] << T_SHIFT) + bend
    li2 = np.searchsorted(keyA, qk, side="right") - 1
    li2c = np.maximum(li2, 0)
    okl = (li2 >= 0) & (sA[li2c] == win_src[:, None]) if n else np.zeros(qk.shape, dtype=bool)
    tsl = np.where(okl, np.minimum(bend - tA[li2c], cap), cap).astype(np.float64)
    pad = (bend <= 0).astype(np.float32)
    return win_src, win_end, num, cat, seq.astype(np.float64), mask, tsl, pad, cntA, seq_names


def _history_features(o, p, num, keyA, keyB, tA, win_src, win_end, gq, hiA, hiB, gapB, chgB, G, G2, C, oa, NW):
    """긴 이력 특징(실험 플래그 history_ms, 기본 끔). 같은 토큰의 (end − history, end] 관측만 쓴다(인과적).

    창 특징과 같은 원칙: 간격·변화는 구간 안 같은-수신기 연속 쌍만(버퍼 길이와 무관), 수신기 간 median,
    개수는 수신기별 최댓값. 정수 누적합이라 오프라인·실시간 결과가 비트 단위로 같다
    (실시간 버퍼는 history + cap 이상 보관해야 한다 — stream.ObsBuffer).
    '이력 나이'는 구간 안 첫 관측부터 end 까지라 history 로 상한이 있다.
    """
    Hm = o.history_ms
    loAh = np.searchsorted(keyA, (win_src << T_SHIFT) + win_end - Hm, side="right")
    cntH = np.maximum(hiA - loAh, 1).astype(np.float64)
    num["hist_age_ms"] = (win_end - tA[np.minimum(loAh, max(len(tA) - 1, 0))]).astype(np.float64) if NW else np.zeros(0)
    loBh = np.searchsorted(keyB, (gq << T_SHIFT) + (win_end - Hm)[:, None], side="right")
    nRh = hiB - loBh
    num["hist_n_obs_max_rx"] = nRh.max(axis=1).astype(np.float64) if NW else np.zeros(0)
    lo1 = np.minimum(loBh + 1, hiB)
    npair = (hiB - lo1).astype(np.float64)
    has = npair > 0
    sg = (G[hiB] - G[lo1]).astype(np.float64)
    sg2 = (G2[hiB] - G2[lo1]).astype(np.float64)
    with np.errstate(all="ignore"):
        gmean = np.where(has, sg / npair, np.nan)
        gstd = np.where(has, np.sqrt(np.maximum(sg2 / npair - gmean ** 2, 0.0)), np.nan)
        gcv = np.where(has & (gmean > 0), gstd / gmean, np.nan)
        crate = np.where(has, (C[hiB] - C[lo1]) / npair, np.nan)
    gmin = np.where(has, _range_reduce(np.minimum, gapB, lo1.ravel(), hiB.ravel(), np.inf).reshape(nRh.shape), np.nan)
    num["hist_gap_mean_ms"] = _nan_reduce(np.nanmedian, gmean)
    num["hist_gap_cv"] = _nan_reduce(np.nanmedian, gcv)
    num["hist_gap_min_ms"] = _nan_reduce(np.nanmin, gmin)
    P = _cum(o.bare[oa])
    num["hist_bare_frac"] = (P[hiA] - P[loAh]) / cntH
    num["hist_sig_change_rate"] = _nan_reduce(np.nanmedian, crate)
    pduA = o.pdu_code[oa]
    ntypes = np.zeros(NW, dtype=np.float64)
    for i in range(len(PDU_TYPES)):
        Q = _cum((pduA == i).astype(np.int64))
        ntypes += ((Q[hiA] - Q[loAh]) > 0)
    num["hist_n_pdu_types"] = ntypes


# ---------------------------------------------------------------- 상태를 가진 특징기

class Featurizer:
    """TRAIN 에서만 어휘·척도를 맞추고(JSON 저장), 같은 계산으로 창을 만든다.

    - fit(train_obs_frames): 범주 어휘(min_count·max_size, 빈도순) + 시퀀스 특징 평균/표준편차(관측 칸만).
    - transform_session(df, end_max): 오프라인 한 세션의 모든 창.
    - transform_at(df_buffer, end): 실시간 한 틱(같은 _compute).
    """

    def __init__(self, window_cfg: dict, feat_cfg: dict):
        self.p = WindowParams.from_cfg(window_cfg)
        self.window_cfg = dict(window_cfg)
        self.include_detail = bool(feat_cfg.get("include_detail_features", False))
        self.use_rssi = bool(feat_cfg.get("use_rssi", False))
        hs = feat_cfg.get("history_s") or 0
        self.history_ms = int(round(float(hs) * 1000))
        self.rssi_spread = bool(feat_cfg.get("rssi_spread", False))
        if self.rssi_spread and not self.use_rssi:
            raise ValueError("features.rssi_spread 는 features.use_rssi=true 일 때만 쓸 수 있습니다")
        if self.history_ms and self.history_ms < self.p.window_ms:
            raise ValueError("features.history_s 는 window_s 이상이어야 합니다")
        ps = feat_cfg.get("period_pstar_ms")
        self.period_pstar_ms = float(ps) if ps else None
        self.rssi_rank = bool(feat_cfg.get("rssi_rank", False))
        nr = feat_cfg.get("n_rx_installed")
        self.n_rx_installed = int(nr) if nr else None
        if self.rssi_rank and not self.use_rssi:
            raise ValueError("features.rssi_rank 는 features.use_rssi=true 일 때만 쓸 수 있습니다")
        self.min_count = int(feat_cfg.get("vocab_min_count", 20))
        self.max_size = int(feat_cfg.get("vocab_max_size", 256))
        self.vocab: dict[str, list[str]] | None = None
        self.seq_mean: np.ndarray | None = None
        self.seq_std: np.ndarray | None = None
        self.fit_info: dict = {}

    # 목록
    @property
    def version(self) -> str:
        return FEATURIZER_VERSION_V11 if self.v11 else FEATURIZER_VERSION

    @property
    def v11(self) -> bool:
        return bool(self.period_pstar_ms or self.rssi_rank or self.n_rx_installed)

    @property
    def categorical_features(self) -> list[str]:
        return list(CATEGORICAL_COMMON) + (list(CATEGORICAL_DETAIL) if self.include_detail else [])

    @property
    def numeric_features(self) -> list[str]:
        return list(NUMERIC_COMMON) + (list(NUMERIC_DETAIL) if self.include_detail else []) + \
            (list(NUMERIC_RSSI) if self.use_rssi else []) + \
            (list(NUMERIC_RSSI_SPREAD) if self.rssi_spread else []) + \
            (list(NUMERIC_HISTORY) if self.history_ms else []) + \
            (list(NUMERIC_PERIOD) if self.period_pstar_ms else []) + \
            (list(NUMERIC_RANK) if self.rssi_rank else []) + \
            (list(NUMERIC_RXFRAC) if self.n_rx_installed else [])

    @property
    def tabular_features(self) -> list[str]:
        return self.numeric_features + self.categorical_features

    @property
    def seq_features(self) -> list[str]:
        return list(SEQ_COMMON) + (list(SEQ_DETAIL) if self.include_detail else []) + \
            (list(SEQ_RSSI) if self.use_rssi else [])

    def arrays(self, df: pd.DataFrame) -> ObsArrays:
        return ObsArrays(df, self.include_detail, self.use_rssi, self.history_ms, self.rssi_spread)

    def fit(self, train_frames, session_ids=None) -> "Featurizer":
        from collections import Counter
        counts = {c: Counter() for c in self.categorical_features}
        s1 = s2 = None
        nb = 0
        for df in train_frames:
            o = self.arrays(df)
            if o.n == 0:
                continue
            for c in self.categorical_features:
                v = o.cat[_CAT_SOURCE[c]]
                vals, cnts = np.unique(np.array([x for x in v if x is not None], dtype=object).astype(str),
                                       return_counts=True) if any(x is not None for x in v) else ([], [])
                counts[c].update(dict(zip(vals, cnts)))
            # 시퀀스 척도: 관측 칸(src, bin) 값으로
            _, _, _, _, seq, mask, _, _, _, _ = _compute(o, self.p, None, None)
            m = mask.astype(bool)
            vals = seq[m]
            if len(vals):
                s1 = vals.sum(0) if s1 is None else s1 + vals.sum(0)
                s2 = (vals ** 2).sum(0) if s2 is None else s2 + (vals ** 2).sum(0)
                nb += len(vals)
        self.vocab = {}
        for c in self.categorical_features:
            items = sorted(((k, int(v)) for k, v in counts[c].items() if v >= self.min_count),
                           key=lambda kv: (-kv[1], kv[0]))[: self.max_size]
            self.vocab[c] = [k for k, _ in items]
        F = len(self.seq_features)
        if nb:
            mean = s1 / nb
            std = np.sqrt(np.maximum(s2 / nb - mean ** 2, 1e-12))
        else:
            mean, std = np.zeros(F), np.ones(F)
        self.seq_mean, self.seq_std = mean, np.where(std < 1e-6, 1.0, std)
        self.fit_info = {"n_seq_cells": int(nb), "fit_sessions": list(session_ids or []),
                         "vocab_sizes": {c: len(v) for c, v in self.vocab.items()}}
        return self

    def _encode_cat(self, cat: dict) -> dict[str, pd.Categorical]:
        out = {}
        for c in self.categorical_features:
            voc = self.vocab[c]
            vs = set(voc)
            raw = cat[c]
            vals = [NA if v is None else (str(v) if str(v) in vs else UNK) for v in raw]
            out[c] = pd.Categorical(vals, categories=list(voc) + [UNK, NA])
        return out

    def _finish(self, r) -> dict:
        if self.vocab is None:
            raise RuntimeError("Featurizer 가 fit 되지 않았습니다(TRAIN 으로만 fit)")
        win_src_code, win_end, num, cat, seq, mask, tsl, pad, cntA, _ = r
        # 1.1.0 선택 특징(주기·순위·수신기 비율)은 _add_v11 이 나중에 붙인다
        tab = pd.DataFrame({k: num[k].astype(np.float32) for k in self.numeric_features if k in num})
        for c, v in self._encode_cat(cat).items():
            tab[c] = v
        seqs = ((seq - self.seq_mean) / self.seq_std) * mask[..., None]
        return {"win_src_code": win_src_code, "window_end": win_end, "tabular": tab,
                "seq": seqs.astype(np.float32), "mask": mask.astype(np.float32),
                "tsl": (tsl / self.p.cap_ms).astype(np.float32), "pad": pad.astype(np.float32),
                "n_obs": cntA.astype(np.int64), "n_receivers": num["n_receivers_seen"].astype(np.int64)}

    def _add_v11(self, out: dict, df: pd.DataFrame, per_token: bool) -> dict:
        """1.1.0 선택 특징을 out['tabular'] 에 붙인다. per_token=True 면 주기 특징만(토큰 묶음 단위), False 면 전부.

        주기 특징은 토큰별 독립(바로 앞 관측만)이라 토큰 묶음마다 계산해도 같다. rssi_rank 는 같은 창 끝의 모든 토큰이
        필요하므로 묶음을 합친 뒤(per_token=False) 계산한다.
        """
        tab = out["tabular"]
        if self.period_pstar_ms and per_token:
            from .period import gap_events, merged_gap_events, period_features
            if "t_rx_dev_ms" not in df.columns:
                raise ValueError("featurizer-1.1.0 주기 특징에는 관측 열 t_rx_dev_ms 가 필요합니다")
            src = np.asarray(out["src_key"]).astype(str)
            ends = np.asarray(out["window_end"], dtype=np.int64)
            for prefix, ev in (("per_", gap_events(df, self.p.cap_ms)), ("pm_", merged_gap_events(df, self.p.cap_ms))):
                for k, v in period_features(ev, src, ends, self.p.window_ms, self.period_pstar_ms).items():
                    tab[prefix + k[len("per_"):]] = np.asarray(v, dtype=np.float32)
        if not per_token:
            if self.rssi_rank:
                from .period import rssi_rank
                tab["rssi_rank"] = rssi_rank(pd.DataFrame({"window_end": out["window_end"],
                                                           "rssi_max_rx": tab["rssi_max_rx"].to_numpy()}))
            if self.n_rx_installed:
                tab["rx_frac"] = (tab["n_receivers_seen"].to_numpy(np.float64) / self.n_rx_installed).astype(np.float32)
            out["tabular"] = tab[self.tabular_features]
        return out

    def transform_session(self, df: pd.DataFrame, end_max: int | None, chunk_obs: int = 400_000) -> dict:
        """오프라인 한 세션의 모든 창. 메모리 상한을 위해 토큰(src_key) 묶음으로 나눠 계산한다.

        모든 특징은 토큰별로 독립이라 나눠 계산해도 결과가 같다. 출력은 (src_key, window_end) 순으로 정렬한다.
        """
        if "is_exact_dup" in df.columns:
            df = df[~df["is_exact_dup"].fillna(False).astype(bool)]
        df = df[df["src_key"].notna()]
        keys = df["src_key"].astype(str).to_numpy()
        uk, inv, cnt = np.unique(keys, return_inverse=True, return_counts=True)
        group = np.zeros(len(uk), dtype=np.int64)
        acc, g = 0, 0
        for i, c in enumerate(cnt):
            if acc and acc + c > chunk_obs:
                g, acc = g + 1, 0
            group[i] = g
            acc += c
        parts = []
        row_group = group[inv] if len(inv) else np.zeros(0, np.int64)
        for gi in range(int(group.max()) + 1 if len(group) else 0):
            sub = df[row_group == gi]
            o = self.arrays(sub)
            out = self._finish(_compute(o, self.p, None, end_max))
            out["src_key"] = o.src_str[out["win_src_code"]] if len(out["win_src_code"]) else np.zeros(0, dtype=object)
            if self.v11 and len(out["window_end"]):
                out = self._add_v11(out, sub, per_token=True)
            parts.append(out)
        res = _concat_outputs(parts, self)
        return self._add_v11(res, df, per_token=False) if self.v11 else res

    def empty_output(self) -> dict:
        T, F = self.p.T, len(self.seq_features)
        tab = pd.DataFrame({k: np.zeros(0, np.float32) for k in self.numeric_features})
        for c in self.categorical_features:
            tab[c] = pd.Categorical([], categories=list(self.vocab[c]) + [UNK, NA])
        return {"window_end": np.zeros(0, np.int64), "tabular": tab, "seq": np.zeros((0, T, F), np.float32),
                "mask": np.zeros((0, T), np.float32), "tsl": np.zeros((0, T), np.float32),
                "pad": np.zeros((0, T), np.float32), "n_obs": np.zeros(0, np.int64),
                "n_receivers": np.zeros(0, np.int64), "src_key": np.zeros(0, dtype=object)}

    def transform_at(self, df: pd.DataFrame, end: int) -> dict:
        o = self.arrays(df)
        out = self._finish(_compute(o, self.p, None, None, fixed_end=int(end)))
        out["src_key"] = o.src_str[out["win_src_code"]] if len(out["win_src_code"]) else np.zeros(0, dtype=object)
        if self.v11:
            if len(out["window_end"]):
                out = self._add_v11(out, df, per_token=True)
            else:
                out["tabular"] = self.empty_output()["tabular"]
            out = self._add_v11(out, df, per_token=False)
        return out

    # 직렬화
    def to_dict(self) -> dict:
        return {"version": self.version, "window_cfg": self.window_cfg,
                "include_detail_features": self.include_detail, "use_rssi": self.use_rssi,
                "vocab_min_count": self.min_count, "vocab_max_size": self.max_size, "vocab": self.vocab,
                "seq_features": self.seq_features, "tabular_features": self.tabular_features,
                "categorical_features": self.categorical_features,
                "seq_mean": None if self.seq_mean is None else self.seq_mean.tolist(),
                "seq_std": None if self.seq_std is None else self.seq_std.tolist(), "fit_info": self.fit_info} | \
            ({"history_s": self.history_ms / 1000.0} if self.history_ms else {}) | \
            ({"rssi_spread": True} if self.rssi_spread else {}) | \
            ({"period_pstar_ms": self.period_pstar_ms} if self.period_pstar_ms else {}) | \
            ({"rssi_rank": True} if self.rssi_rank else {}) | \
            ({"n_rx_installed": self.n_rx_installed} if self.n_rx_installed else {})

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Featurizer":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        f = cls(d["window_cfg"], {"include_detail_features": d["include_detail_features"], "use_rssi": d["use_rssi"],
                                  "history_s": d.get("history_s", 0), "rssi_spread": d.get("rssi_spread", False),
                                  "period_pstar_ms": d.get("period_pstar_ms"), "rssi_rank": d.get("rssi_rank", False),
                                  "n_rx_installed": d.get("n_rx_installed"),
                                  "vocab_min_count": d["vocab_min_count"], "vocab_max_size": d["vocab_max_size"]})
        f.vocab = d["vocab"]
        f.seq_mean = np.array(d["seq_mean"]) if d["seq_mean"] is not None else None
        f.seq_std = np.array(d["seq_std"]) if d["seq_std"] is not None else None
        f.fit_info = d.get("fit_info", {})
        return f


def _concat_outputs(parts: list[dict], f: Featurizer) -> dict:
    parts = [p for p in parts if len(p["window_end"])]
    if not parts:
        return f.empty_output()
    out = {}
    for k in ("window_end", "seq", "mask", "tsl", "pad", "n_obs", "n_receivers", "src_key"):
        out[k] = np.concatenate([p[k] for p in parts])
    out["tabular"] = pd.concat([p["tabular"] for p in parts], ignore_index=True)
    order = np.lexsort((out["window_end"], out["src_key"].astype(str)))
    for k in ("window_end", "seq", "mask", "tsl", "pad", "n_obs", "n_receivers", "src_key"):
        out[k] = out[k][order]
    out["tabular"] = out["tabular"].iloc[order].reset_index(drop=True)
    return out
