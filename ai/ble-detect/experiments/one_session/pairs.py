"""1세션 보정 평가(S15P31B104-236): 세션 A 하나로 학습·임계값 선택 → 다른 세션 B 로 평가, 가능한 모든 (A, B) 쌍.

규칙(결과를 보기 전에 고정, docs/ONE_SESSION.md §1)
- 학습 입력은 A 의 창뿐이다. 범주 어휘(A 에서 창 ≥ 20), 대상 광고 주기 P*(A 안경 간격), 임계값 모두 A 로만 정한다.
  B 는 예측·채점에만 쓴다. A == B 쌍은 만들지 않는다(같은 세션 시간 split 도 없음).
- 임계값 `oof0`: A 안에서 3겹 교차(OTHER 토큰은 토큰 해시로, 안경 창은 시간 덩어리로 나눔) 점수로, A 의 OTHER 토큰이
  하나도 경보를 못 내는 가장 낮은 임계값 × (1 + margin) 과 고정 하한 중 큰 값. 실패(안경도 못 잡음)는 기록만 한다.
- 경보 규칙 k-of-n(공통 `bledetect.alert`, 해제·병합 그대로). 평가 지표:
  * 5 초 재현율 R5: B 의 짧은 광고 시행(build.build_trials) 중 (첫 경보 창 끝 − 시작 s) + D ≤ 5 s 인 비율.
    D = 분석서버 지연(창 끝 → 판정 공개, 별도 측정, 인자 --server-delay-s).
  * 경보 정밀도 P: B 전체 기록에서 안경 토큰 경보 사건(있으면 1) / (그것 + OTHER 토큰 경보 사건 수).
  * FA/h: B 의 OTHER 토큰 경보 사건 / B 기록 시간.
출력(gitignore): runs/oneshot/<tag>/pairs.csv, models/
"""
from __future__ import annotations

import argparse
import json
import time
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.alert import AlertParams, run_alerts
from bledetect.config import load_config
from bledetect.features import NA, NUMERIC_COMMON, UNK
from bledetect.schema import GLASSES, OTHER

from . import extra

import os

_HOP = os.environ.get("ONESHOT_HOP_S")
CFG = load_config(overrides={"window": {"hop_s": float(_HOP), "bin_s": float(_HOP)}} if _HOP else None)
DDIR = Path(CFG["paths"]["data_dir"]) / os.environ.get("ONESHOT_DIR", "oneshot")
ROOT = Path(CFG["paths"]["runs_dir"]) / "oneshot"
CATS = ["cat_company_id", "cat_service_uuid_set", "cat_pdu_type_last"]
RSSI = ["rssi_mean_median_rx", "rssi_max_rx", "rssi_rx_spread_db"]
PER = ["per_n", "per_n_match", "per_match_frac", "per_short_frac", "per_resid_mean"]
PM = ["pm_n", "pm_n_match", "pm_match_frac", "pm_short_frac", "pm_resid_mean"]   # 수신기 합친 광고 사건 간격
CONTENT = [c for c in NUMERIC_COMMON if c.startswith(("pdu_frac_", "company_", "service_", "n_service", "svc_",
                                                       "tx_power", "content_change", "pdu_switch"))]
FEATURE_SETS = {
    "base": list(NUMERIC_COMMON) + CATS,                  # 기존 LightGBM 입력(34)
    "base_rssi": list(NUMERIC_COMMON) + CATS + RSSI + ["rssi_rank"],
    "base_per": list(NUMERIC_COMMON) + CATS + PER,
    "inv": CONTENT + CATS + PER + ["rssi_rank"],          # 배치·수신기 수에 덜 기대는 특징만
    "inv_norank": CONTENT + CATS + PER,
    "all": list(NUMERIC_COMMON) + CATS + RSSI + ["rssi_rank"] + PER,
    "inv_pm": CONTENT + CATS + PER + PM + ["rssi_rank"],
    "inv_pm_rssi": CONTENT + CATS + PER + PM + RSSI + ["rssi_rank"],
    "all_pm": list(NUMERIC_COMMON) + CATS + RSSI + ["rssi_rank"] + PER + PM,
    "inv_pm_norank": CONTENT + CATS + PER + PM,
    # 사전 학습용(방 의존이 적은 상대 특징만): R9
    "pre_a": CONTENT + CATS + PER + PM + ["rssi_rank", "rx_frac"],
    "pre_b": CONTENT + CATS + PER + PM + ["rssi_rank", "rx_frac", "time_since_last_obs_ms", "n_obs_max_rx",
                                          "obs_gap_min_ms"],
    "pre_c": CONTENT + CATS + PER + PM + ["time_since_last_obs_ms", "n_obs_max_rx", "obs_gap_min_ms"],
}
LGB_PARAMS = dict(objective="binary", learning_rate=0.05, num_leaves=15, min_data_in_leaf=20, feature_fraction=0.8,
                  bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, max_bin=255, verbose=-1, seed=20261119,
                  deterministic=True, force_col_wise=True, num_threads=2)
N_ROUNDS = 200
OTHER_CAP_PER_TOKEN = 50
NEG_POS_RATIO = 40
VOCAB_MIN = 20


def sessions() -> list[dict]:
    return json.loads((DDIR / "sessions.json").read_text())


def sid_file(sid: str) -> str:
    return sid.replace("/", "__") + ".parquet"


def date_of(sid: str) -> str:
    stem = sid.split("/")[1]
    return f"{stem[:4]}-{stem[4:6]}-{stem[6:8]}"


_NRX: dict = {}


def n_rx(sid: str) -> int:
    """설치된 수신기 수(세션 기록에 나온 수신기 수 — 운영에서는 고사실 설정의 센서 수)."""
    if not _NRX:
        _NRX.update({d["session_id"]: d["n_receivers"] for d in sessions()})
    return int(_NRX[sid])


def load_feat(sid: str) -> pd.DataFrame:
    t = pd.read_parquet(DDIR / "feat" / sid_file(sid))
    t["rx_frac"] = (t["n_receivers_seen"] / n_rx(sid)).astype(np.float32)
    return t


def load_gaps(sid: str) -> dict:
    out = {"rx": pd.read_parquet(DDIR / "gaps" / sid_file(sid))}
    mp = DDIR / "mgaps" / sid_file(sid)
    out["m"] = pd.read_parquet(mp) if mp.exists() else None
    return out


def load_trials(sid: str) -> tuple[pd.DataFrame, dict]:
    p = DDIR / "trials" / sid_file(sid)
    if not p.exists():
        return pd.DataFrame(), {}
    stem = DDIR / "trials" / Path(sid_file(sid)).stem
    mp = Path(str(stem) + ".mgaps.parquet")
    t = pd.read_parquet(p)
    t["rx_frac"] = (t["n_receivers_seen"] / n_rx(sid)).astype(np.float32)
    return t, {"rx": pd.read_parquet(str(stem) + ".gaps.parquet"),
                                "m": pd.read_parquet(mp) if mp.exists() else None}


def estimate_pstar(gaps: dict, glasses_keys: set[str]) -> float:
    """대상 광고 주기 P*: 안경 토큰의 수신기 내 간격 중 가장 짧은 무리(최소 간격 × 1.3 미만)의 중앙값."""
    gaps = gaps["rx"]
    g = gaps.loc[gaps["src_key"].isin(glasses_keys), "g"].to_numpy(np.float64)
    g = g[g >= 20]
    if len(g) == 0:
        return float("nan")
    lo = np.percentile(g, 2)
    return float(np.median(g[g < lo * 1.3]))


def add_period(tab: pd.DataFrame, gaps: dict, pstar: float, feats: list[str]) -> pd.DataFrame:
    tab = tab.copy()
    w = int(CFG["window"]["window_s"] * 1000)
    if any(c in PER for c in feats):
        for k, v in extra.period_features(gaps["rx"], tab["src_key"].to_numpy(), tab["window_end"].to_numpy(), w,
                                          pstar).items():
            tab[k] = v
    if any(c in PM for c in feats):
        for k, v in extra.period_features(gaps["m"], tab["src_key"].to_numpy(), tab["window_end"].to_numpy(), w,
                                          pstar).items():
            tab["pm_" + k[len("per_"):]] = v
    return tab


def needs_period(feats: list[str]) -> bool:
    return any(c in PER or c in PM for c in feats)


def encode(tab: pd.DataFrame, feats: list[str], vocab: dict) -> pd.DataFrame:
    X = tab[feats].copy()
    for c in feats:
        if c in CATS:
            v = X[c].astype(str).to_numpy(object)
            v = np.where(v == NA, NA, v)
            voc = vocab[c]
            ok = pd.Series(v).isin(voc).to_numpy() | (v == NA)
            v = np.where(ok, v, UNK)
            X[c] = pd.Categorical(v, categories=list(voc) + [UNK, NA])
        else:
            X[c] = X[c].astype(np.float32)
    return X


def sample_train(tab: pd.DataFrame, seed: int) -> pd.DataFrame:
    pos = tab[tab["y"] == 1]
    neg = tab[tab["y"] == 0]
    rng = np.random.default_rng(seed)
    r = rng.random(len(neg))
    neg = neg.assign(_r=r).sort_values(["src_key", "_r"])
    neg = neg[neg.groupby("src_key").cumcount() < OTHER_CAP_PER_TOKEN]
    cap = NEG_POS_RATIO * max(len(pos), 1)
    if len(neg) > cap:
        neg = neg.sort_values("_r").head(cap)
    return pd.concat([pos, neg.drop(columns="_r")], ignore_index=True)


def fit(train: pd.DataFrame, feats: list[str], vocab: dict, extra: pd.DataFrame | None = None, w_a: float = 1.0):
    """train(A) 와 선택적 extra(사전 학습 표본)를 합쳐 학습. A 창에는 가중치 w_a."""
    import lightgbm as lgb
    w = np.full(len(train), w_a)
    if extra is not None and len(extra):
        cols = [c for c in feats] + ["y"]
        train = pd.concat([train[cols], extra[cols]], ignore_index=True)
        w = np.concatenate([w, np.ones(len(extra))])
    X = encode(train, feats, vocab)
    y = train["y"].to_numpy()
    npos, nneg = int(y.sum()), int(len(y) - y.sum())
    params = dict(LGB_PARAMS, scale_pos_weight=float(np.sqrt(nneg / max(npos, 1))))
    ds = lgb.Dataset(X, y, weight=w, categorical_feature=[c for c in feats if c in CATS], free_raw_data=False)
    return lgb.train(params, ds, N_ROUNDS)


PRE_DIR = DDIR / "presample"


def pre_sample(sid: str) -> pd.DataFrame:
    """사전 학습용 세션 표본(캐시): 그 세션 자신의 P* 로 주기 특징 + 안경 창 전부 + 시행 창 + OTHER 표본."""
    p = PRE_DIR / sid_file(sid)
    if p.exists():
        return pd.read_parquet(p)
    tab, gaps = load_feat(sid), load_gaps(sid)
    ps = estimate_pstar(gaps, set(tab.loc[tab["y"] == 1, "src_key"]))
    tab = add_period(tab, gaps, ps, PER + PM)
    smp = sample_train(tab, zlib.crc32(sid.encode()))
    tr, trg = load_trials(sid)
    if len(tr):
        tr = add_period(tr, trg, ps, PER + PM).drop(columns=[c for c in tr.columns if c.startswith("trial")])
        smp = pd.concat([smp, tr[smp.columns.intersection(tr.columns)]], ignore_index=True)
    PRE_DIR.mkdir(parents=True, exist_ok=True)
    smp.to_parquet(p, index=False)
    return smp


def max_alert_score(tab: pd.DataFrame, score: np.ndarray, k: int, n: int) -> pd.Series:
    """토큰별 '경보가 날 수 있는 가장 높은 임계값' = 연속 n 갱신 안 k 번째 큰 점수의 최댓값(공백 해제 무시 → 보수적)."""
    d = pd.DataFrame({"src_key": tab["src_key"].to_numpy(), "e": tab["window_end"].to_numpy(), "s": score})
    d = d.sort_values(["src_key", "e"], kind="stable")
    out = {}
    for key, g in d.groupby("src_key", sort=False):
        s = g["s"].to_numpy()
        if len(s) < k:
            continue
        if k == 1:
            out[key] = s.max()
            continue
        w = np.lib.stride_tricks.sliding_window_view(np.pad(s, (n - 1, 0), constant_values=-1.0), n)
        out[key] = np.sort(w, axis=1)[:, -k].max()
    return pd.Series(out, dtype=float)


def _folds(tab: pd.DataFrame, folds: int) -> np.ndarray:
    """OTHER 는 토큰 해시로, 안경 창은 시간 덩어리로 겹을 정한다(같은 토큰은 같은 겹)."""
    fold = np.zeros(len(tab), np.int64)
    neg = tab["y"].to_numpy() == 0
    keys = tab["src_key"].to_numpy()
    uk, inv = np.unique(keys[neg], return_inverse=True)
    h = np.array([zlib.crc32(k.encode()) % folds for k in uk], np.int64)
    fold[neg] = h[inv]
    pos_idx = np.flatnonzero(~neg)
    order = pos_idx[np.argsort(tab["window_end"].to_numpy()[pos_idx], kind="stable")]
    fold[order] = np.arange(len(order)) * folds // max(len(order), 1)
    return fold


def oof_scores(train: pd.DataFrame, full: pd.DataFrame, feats: list[str], vocab: dict, folds: int = 3,
               extra: pd.DataFrame | None = None, w_a: float = 1.0) -> np.ndarray:
    """A 안 교차 점수(A 의 모든 창): 겹 f 모델은 겹 f 가 아닌 표본(+ 사전 학습 표본)으로 학습하고 겹 f 의 모든 창을 채점한다."""
    ftr = _folds(train, folds)
    ffu = _folds(full, folds)
    sc = np.zeros(len(full))
    for f in range(folds):
        bst = fit(train[ftr != f], feats, vocab, extra, w_a)
        m = ffu == f
        sc[m] = bst.predict(encode(full[m], feats, vocab), num_threads=2)
    return sc


GATE_COLS = [c for c in CONTENT if not c.startswith(("tx_power_last", "tx_power_missing"))] + \
    ["per_short_frac", "pm_short_frac", "per_match_frac", "pm_match_frac"]
GATE_Q = (0.005, 0.995)
GATE_PAD = 0.05


def fit_gate(pos: pd.DataFrame, cols: list[str]) -> dict:
    """대상 기기 외형 범위(H9 '틀' 거르기): A 의 안경 창(실제 + 짧은 시행)에서 열마다 [q0.5 %, q99.5 %] ± 0.05.

    범위 밖이면 그 창 점수를 0 으로 둔다. 결측(NaN, 예: 간격이 아직 없음)은 통과. 비율 특징만 쓴다(0–1 범위).
    """
    g = {}
    for c in cols:
        if c not in pos.columns:
            continue
        v = pos[c].to_numpy(np.float64)
        v = v[~np.isnan(v)]
        if len(v) == 0:
            continue
        g[c] = (float(np.quantile(v, GATE_Q[0])) - GATE_PAD, float(np.quantile(v, GATE_Q[1])) + GATE_PAD)
    return g


EVIDENCE_QUIET = 0.6   # × P*: 광고 사건이 하나뿐인 창은 그 뒤 이만큼 조용해야 후보(H10)


def apply_gate(tab: pd.DataFrame, gate: dict) -> np.ndarray:
    ok = np.ones(len(tab), bool)
    ev = gate.get("_evidence_pstar")
    if ev:
        # 사건이 하나뿐(합친 간격 0 개)이면 창 끝까지 EVIDENCE_QUIET·P* 이상 다른 관측이 없어야 한다:
        # 300–560 ms 주기 기기는 그 사이 두 번째 광고가 잡혀 짧은 간격 거르기에 걸린다.
        one = tab["pm_n"].to_numpy() == 0
        quiet = tab["time_since_last_obs_ms"].to_numpy(np.float64) >= EVIDENCE_QUIET * ev
        ok &= ~one | quiet
    for c, rng in gate.items():
        if c.startswith("_"):
            continue
        lo, hi = rng
        if c not in tab.columns:
            continue
        v = tab[c].to_numpy(np.float64)
        ok &= np.isnan(v) | ((v >= lo) & (v <= hi))
    return ok


HN_CFG = {"w": int(os.environ.get("ONESHOT_HN_W", "0")), "min_score": float(os.environ.get("ONESHOT_HN_MIN", "0.5"))}


class Calibrated:
    """세션 A 하나로 만든 탐지기(모델 + 어휘 + P* + 임계값 + 선택적 외형 범위 거르기)."""

    def __init__(self, sid: str, fset: str, k: int, n: int, margin: float, floor: float, augment: bool = True,
                 gate: bool = False, gate_rssi: bool = False, evidence: bool = False,
                 pre_sids: tuple = (), held: str | None = None, w_a: float = 1.0):
        self.evidence = evidence
        self.pre_sids, self.held, self.w_a = tuple(pre_sids), held, w_a
        self.sid, self.fset, self.k, self.n, self.augment = sid, fset, k, n, augment
        self.use_gate, self.gate_rssi, self.floor = gate, gate_rssi, floor
        t = time.time()
        tab = load_feat(sid)
        gaps = load_gaps(sid)
        gk = set(tab.loc[tab["y"] == 1, "src_key"])
        self.pstar = estimate_pstar(gaps, gk)
        self.feats = FEATURE_SETS[fset]
        if needs_period(self.feats):
            tab = add_period(tab, gaps, self.pstar, self.feats)
        train = sample_train(tab, zlib.crc32(sid.encode()))
        if augment:
            # A 자신의 짧은 광고 시행 창(광고 시작 직후 모습)을 양성으로 더한다 — A 데이터만 쓴다.
            trA, trgA = load_trials(sid)
            if len(trA):
                if needs_period(self.feats):
                    trA = add_period(trA, trgA, self.pstar, self.feats)
                trA = trA.drop(columns=[c for c in trA.columns if c.startswith("trial")])
                train = pd.concat([train, trA[train.columns.intersection(trA.columns)]], ignore_index=True)
        extra = pd.concat([pre_sample(x) for x in self.pre_sids], ignore_index=True) if self.pre_sids else None
        voc_src = train if extra is None else pd.concat([train[CATS], extra[CATS]], ignore_index=True)
        self.vocab = {}
        for c in CATS:
            vc = voc_src[c].astype(str).value_counts()
            self.vocab[c] = sorted(x for x, v in vc.items() if v >= VOCAB_MIN and x not in (NA, UNK))
        self.model = fit(train, self.feats, self.vocab, extra, w_a)
        self.gate = {}
        if gate:
            full = tab if not augment or not len(trA) else pd.concat([tab, trA], ignore_index=True)
            if not needs_period(self.feats):
                full = add_period(full, gaps, self.pstar, PER + PM)   # 거르기용(시행 간격은 근사)
            pos = full[full["y"] == 1]
            self.gate = fit_gate(pos, GATE_COLS + (["rssi_max_rx_n"] if gate_rssi else []))
            if gate_rssi:
                # RSSI 하한만(상한 없음): A 안경 rssi_max_rx 0.5 % 분위 − 3 dB
                v = pos["rssi_max_rx"].to_numpy(np.float64)
                self.gate["rssi_max_rx"] = (float(np.nanquantile(v, 0.005)) - 3.0, 1e9)
            if evidence:
                self.gate["_evidence_pstar"] = self.pstar
        sc = oof_scores(train, tab, self.feats, self.vocab, extra=extra, w_a=w_a)
        if self.gate:
            tg = tab if needs_period(self.feats) else add_period(tab, gaps, self.pstar, PER + PM)
            sc = sc * apply_gate(tg, self.gate)
        if HN_CFG["w"] > 0:
            # R17 H21 hard negative: A 의 모든 OTHER 창 중 교차 점수(거르기 뒤) ≥ min_score 인 창을 w 번 반복해 더하고 다시 학습·임계
            negm = (tab["y"].to_numpy() == 0) & (sc >= HN_CFG["min_score"])
            hn = tab[negm]
            self.n_hn = int(len(hn))
            if len(hn):
                train = pd.concat([train] + [hn[train.columns.intersection(hn.columns)]] * int(HN_CFG["w"]),
                                  ignore_index=True)
                self.model = fit(train, self.feats, self.vocab, extra, w_a)
                sc = oof_scores(train, tab, self.feats, self.vocab, extra=extra, w_a=w_a)
                if self.gate:
                    sc = sc * apply_gate(tg, self.gate)
        del extra
        neg = tab["y"].to_numpy() == 0
        # A 의 모든 OTHER 창(교차 점수)에서 토큰별 경보 가능 최고 임계값
        mo = max_alert_score(tab[neg], sc[neg], k, n)
        mg = max_alert_score(tab[~neg], sc[~neg], k, n)
        t_other = float(mo.max()) if len(mo) else 0.0
        self.thr = max(floor, min(t_other * (1 + margin), 0.999999))
        self.a_glasses_max = float(mg.max()) if len(mg) else float("nan")
        self.a_ok = bool(self.a_glasses_max >= self.thr)
        self.fit_s = time.time() - t

    def score(self, tab: pd.DataFrame, gaps: dict, cache: dict | None = None) -> np.ndarray:
        raw, parts, _ = self.parts(tab, gaps, cache)
        if not self.gate:
            return raw
        ok = np.ones(len(raw), bool)
        for v in parts.values():
            ok &= v
        return raw * ok

    def parts(self, tab: pd.DataFrame, gaps: dict, cache: dict | None = None):
        """(모델 원점수, 거르기 항목별 통과 여부 dict, 주기 특징을 붙인 표). 진단·덤프용."""
        if needs_period(self.feats):
            key = (id(tab), round(self.pstar, 1))
            if cache is not None and key in cache:
                tab = cache[key]
            else:
                tab = add_period(tab, gaps, self.pstar, PER + PM if gaps.get("m") is not None else PER)
                if cache is not None:
                    cache[key] = tab
        if len(tab) == 0:
            return np.zeros(0), {}, tab
        if self.gate and not needs_period(self.feats):
            tab = add_period(tab, gaps, self.pstar, PER + PM)
        raw = self.model.predict(encode(tab, self.feats, self.vocab), num_threads=2)
        parts = {}
        if self.gate:
            g = {k: v for k, v in self.gate.items() if not k.startswith("_") and k != "rssi_max_rx"}
            parts["shape"] = apply_gate(tab, g)
            if "rssi_max_rx" in self.gate:
                parts["rssi"] = apply_gate(tab, {"rssi_max_rx": self.gate["rssi_max_rx"]})
            if "_evidence_pstar" in self.gate:
                parts["ev"] = apply_gate(tab, {"_evidence_pstar": self.gate["_evidence_pstar"]})
        return raw, parts, tab


def gate_name(c: "Calibrated") -> str:
    if not c.use_gate:
        return "none"
    return ("gate_rssi" if c.gate_rssi else "gate") + ("_ev" if c.evidence else "")


def alerts(tab: pd.DataFrame, score: np.ndarray, thr: float, p: AlertParams) -> pd.DataFrame:
    cand = score >= thr
    d = pd.DataFrame({"session_id": "B", "src_key": tab["src_key"].to_numpy(), "window_end": tab["window_end"].to_numpy(),
                      "pred_class": np.where(cand, GLASSES, OTHER)})
    # 빠른 거르기: (토큰, 창 끝) 순서에서 최근 n 갱신 후보 수가 한 번이라도 k 이상인 토큰만 공통 경보 코드에 넣는다
    # (공백 해제는 투표를 비우기만 하므로 이 거르기는 경보 가능 토큰을 빼지 않는다).
    order = np.lexsort((d["window_end"].to_numpy(), d["src_key"].to_numpy()))
    src_o = d["src_key"].to_numpy()[order]
    c_o = cand[order].astype(np.int64)
    cs = np.concatenate([[0], np.cumsum(c_o)])
    i = np.arange(len(c_o))
    newg = np.ones(len(c_o), bool)
    newg[1:] = src_o[1:] != src_o[:-1]
    g0 = np.maximum.accumulate(np.where(newg, i, 0))
    lo = np.maximum(i - p.n + 1, g0)
    roll = cs[i + 1] - cs[lo]
    keep = np.unique(src_o[roll >= p.k])
    d = d[d["src_key"].isin(keep)]
    if len(d) == 0:
        return pd.DataFrame(columns=["src_key", "start_ms", "end_ms"])
    _, ev = run_alerts(d, p)
    return ev


DUMP_COLS = ["n_obs_max_rx", "n_receivers_seen", "rssi_max_rx", "rssi_rank", "rssi_rx_spread_db",
             "time_since_last_obs_ms", "pm_n", "per_n", "pm_match_frac", "pm_short_frac"]


def dump_pair(cal: "Calibrated", tabB, gapsB, trB, trgB, cache, path: Path) -> None:
    """규칙 탐색용 덤프: B 에서 거르기 뒤 점수 ≥ 0.01 인 창이 하나라도 있는 토큰의 모든 창 + 모든 시행 창."""
    out = []
    for kind, tab, gaps in (("full", tabB, gapsB), ("trial", trB, trgB)):
        if not len(tab):
            continue
        raw, parts, tp = cal.parts(tab, gaps, cache)
        d = pd.DataFrame({"src_key": tab["src_key"].to_numpy(), "window_end": tab["window_end"].to_numpy(),
                          "y": tab["y"].to_numpy(), "raw": raw.astype(np.float32)})
        for k, v in parts.items():
            d["ok_" + k] = v
        for c in DUMP_COLS:
            if c in tp.columns:
                d[c] = tp[c].to_numpy()
        if kind == "trial":
            d["trial_start_ms"] = tab["trial_start_ms"].to_numpy()
        else:
            ok = np.ones(len(d), bool)
            for k in parts:
                if k != "rssi":   # RSSI 거르기 대안을 덤프로 시험할 수 있게 RSSI 는 빼고 고른다
                    ok &= d["ok_" + k].to_numpy()
            keep = set(d.loc[(d["raw"] * ok >= 0.01) | (d["y"] == 1), "src_key"])
            d = d[d["src_key"].isin(keep)]
        d["kind"] = kind
        out.append(d)
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(out, ignore_index=True).to_parquet(path, index=False)


def eval_pair(cal: Calibrated, B: dict, tabB, gapsB, trB, trgB, p: AlertParams, delay_ms: int,
              cache: dict | None = None) -> dict:
    sc = cal.score(tabB, gapsB, cache)
    ev = alerts(tabB, sc, cal.thr, p)
    gk = set(tabB.loc[tabB["y"] == 1, "src_key"])
    g_ev = ev[ev["src_key"].isin(gk)]
    o_ev = ev[~ev["src_key"].isin(gk)]
    hours = B["end_ms"] / 3.6e6
    lat_full = float(g_ev["start_ms"].min() - B["glasses_t0_ms"]) / 1000 if len(g_ev) else float("nan")
    row = {"train": cal.sid, "eval": B["session_id"], "fset": cal.fset, "k": p.k, "n": p.n, "thr": cal.thr,
           "augment": cal.augment, "gate": gate_name(cal),
           "floor": cal.floor,
           "pstar_ms": cal.pstar, "a_ok": cal.a_ok, "same_date": date_of(cal.sid) == date_of(B["session_id"]),
           "glasses_detected": int(len(g_ev) > 0), "fa_events": int(len(o_ev)),
           "fa_tokens": int(o_ev["src_key"].nunique()) if len(o_ev) else 0, "hours": hours,
           "lat_full_s": lat_full}
    row["precision"] = row["glasses_detected"] / (row["glasses_detected"] + row["fa_events"]) \
        if (row["glasses_detected"] + row["fa_events"]) else float("nan")
    if len(trB):
        st = cal.score(trB, trgB, cache)
        tev = alerts(trB, st, cal.thr, p)
        first = tev.groupby("src_key")["start_ms"].min() if len(tev) else pd.Series(dtype=float)
        tri = trB.groupby("src_key").agg(s=("trial_start_ms", "first"), first_flag=("trial_first", "first"))
        lat = (first.reindex(tri.index) - tri["s"]) / 1000.0
        ok5 = (lat * 1000 + delay_ms) <= 5000
        row.update({"n_trials": int(len(tri)), "r5": float(ok5.mean()),
                    "trial_detect_any": float(lat.notna().mean()),
                    "lat_p50_s": float(lat.median()) if lat.notna().any() else float("nan"),
                    "lat_max_s": float(lat.max()) if lat.notna().any() else float("nan"),
                    "lat_list": ";".join("" if np.isnan(x) else f"{x:.3f}" for x in lat.to_numpy())})
    return row


def _worker(args):
    b_sid, cals, kn_list, delay_ms, part_dir, dump_dir = args
    part = Path(part_dir) / sid_file(b_sid).replace(".parquet", ".csv")
    if part.exists():   # 중단 뒤 재실행: 이미 끝난 평가 세션은 건너뛴다(학습은 결정적이라 같은 결과)
        return pd.read_csv(part).to_dict("records")
    infos = {d["session_id"]: d for d in sessions()}
    B = infos[b_sid]
    tabB, gapsB = load_feat(b_sid), load_gaps(b_sid)
    trB, trgB = load_trials(b_sid)
    rows = []
    cache: dict = {}
    allowed = {c.sid for c in cals}
    for cal in cals:
        if cal.sid == b_sid or cal.sid not in allowed:
            continue
        if cal.held is not None and cal.held != date_of(b_sid):
            continue   # 사전 학습은 평가 세션 날짜(방)를 뺀 모델만 쓴다
        p = AlertParams(k=cal.k, n=cal.n)
        rows.append(eval_pair(cal, B, tabB, gapsB, trB, trgB, p, delay_ms, cache))
        if dump_dir:
            name = f"{sid_file(cal.sid)[:-8]}__TO__{sid_file(b_sid)[:-8]}__{cal.fset}_{gate_name(cal)}_{cal.k}{cal.n}.parquet"
            dump_pair(cal, tabB, gapsB, trB, trgB, cache, Path(dump_dir) / name)
    tmp = part.with_suffix(".tmp")
    pd.DataFrame(rows).to_csv(tmp, index=False)
    tmp.replace(part)
    return rows


def _train(args):
    sid, fset, k, n, margin, floor, augment, gate, gate_rssi, evidence, pre, held, w_a = args
    return Calibrated(sid, fset, k, n, margin, floor, augment, gate, gate_rssi, evidence, pre, held, w_a)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--fsets", default="base")
    ap.add_argument("--kn", default="3/5", help="쉼표 목록, 예 3/5,2/3,1/1")
    ap.add_argument("--margin", type=float, default=0.0)
    ap.add_argument("--floor", type=float, default=0.5)
    ap.add_argument("--server-delay-s", type=float, default=0.0)
    ap.add_argument("--min-glasses-windows", type=int, default=20)
    ap.add_argument("--hw", default="c3", choices=["c3", "all"])
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--no-augment", action="store_true", help="A 의 짧은 광고 시행 창을 학습에 더하지 않음")
    ap.add_argument("--floors", default=None, help="임계값 하한 목록(쉼표). 없으면 --floor")
    ap.add_argument("--gates", default="none", help="none,gate,gate_rssi,gate_ev,gate_rssi_ev 중 쉼표 목록")
    ap.add_argument("--trains", nargs="*", help="학습 세션 부분집합(개발용). 평가는 항상 전체")
    ap.add_argument("--subset", choices=["all", "dev", "lock"], default="all",
                    help="split_20261119.json 의 묶음 안에서만 학습·평가 쌍을 만든다")
    ap.add_argument("--dump", action="store_true", help="쌍마다 규칙 탐색용 점수 덤프(runs/oneshot/<tag>/dump)")
    ap.add_argument("--pretrain", action="store_true", help="평가 날짜를 뺀 개발 세션으로 사전 학습 + A 보정(R9)")
    ap.add_argument("--w-a", type=float, default=1.0, help="사전 학습과 합칠 때 A 창 가중치")
    a = ap.parse_args()
    if a.floors is None:
        a.floors = str(a.floor)
    infos = sessions()
    sel = [d for d in infos if d["n_glasses_windows"] >= a.min_glasses_windows
           and (a.hw == "all" or not d["session_id"].startswith("EXP-010"))]
    sids = [d["session_id"] for d in sel]
    if a.subset != "all":
        from .split import load as load_split
        keep = set(load_split()[a.subset])
        sids = [x for x in sids if x in keep]
    kn = [tuple(int(x) for x in s.split("/")) for s in a.kn.split(",")]
    trains = [x for x in sids if not a.trains or x in a.trains]
    # 사전 학습(R9): 개발 세션 중 평가 세션 날짜(방)와 학습 세션 A 를 뺀 것만. 잠금 세션은 어떤 경우에도 쓰지 않는다.
    if a.pretrain:
        from .split import load as load_split
        dev_all = load_split()["dev"]
        helds = sorted({date_of(x) for x in sids})
        with ProcessPoolExecutor(a.workers) as ex:
            list(ex.map(pre_sample, dev_all))
        pre_for = {(s, h): tuple(x for x in dev_all if date_of(x) != h and x != s) for s in trains for h in helds}
    else:
        helds = [None]
        pre_for = {}
    jobs = [(s, f, k, n, a.margin, fl, not a.no_augment, gm.startswith("gate"), gm.startswith("gate_rssi"),
             gm.endswith("_ev"), pre_for.get((s, h), ()), h, a.w_a)
            for s in trains for f in a.fsets.split(",") for (k, n) in kn
            for fl in [float(x) for x in a.floors.split(",")] for gm in a.gates.split(",") for h in helds]
    t = time.time()
    with ProcessPoolExecutor(a.workers) as ex:
        cals = list(ex.map(_train, jobs))
    print(f"[pairs] trained {len(cals)} calibrations in {time.time() - t:.0f} s", flush=True)
    out = ROOT / a.tag
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"train": c.sid, "fset": c.fset, "k": c.k, "n": c.n, "thr": c.thr, "pstar_ms": c.pstar, "augment": c.augment,
                   "gate": gate_name(c), "held": c.held, "n_pre": len(c.pre_sids),
                   "a_glasses_max": c.a_glasses_max, "a_ok": c.a_ok, "fit_s": c.fit_s} for c in cals]
                 ).to_csv(out / "calibrations.csv", index=False)
    rows = []
    t = time.time()
    with ProcessPoolExecutor(a.workers) as ex:
        part_dir = out / "parts"
        part_dir.mkdir(exist_ok=True)
        for r in ex.map(_worker, [(b, cals, kn, int(a.server_delay_s * 1000), str(part_dir),
                                       str(out / "dump") if a.dump else None) for b in sids]):
            rows.extend(r)
    df = pd.DataFrame(rows)
    df.to_csv(out / "pairs.csv", index=False)
    (out / "args.json").write_text(json.dumps(vars(a), indent=1))
    print(f"[pairs] evaluated {len(df)} pairs in {time.time() - t:.0f} s → {out}", flush=True)


if __name__ == "__main__":
    main()
