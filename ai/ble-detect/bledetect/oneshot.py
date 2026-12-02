"""1세션 보정 탐지기(V7, S15P31B104-236): 방의 보정 녹화 1개로 LightGBM·임계값·외형 범위 거르기를 만든다.

근거·평가: docs/ONE_SESSION.md(R1–R14). 실험 코드(experiments/one_session/pairs.py `Calibrated`, fset inv_pm_norank,
gate_rssi_ev, 1/1, 시작 직후 예 보강)와 같은 알고리즘이며 차이는 범주 어휘를 `Featurizer.fit`(관측 수 ≥ 20)으로 정하는 점뿐이다.

절차
1. 보정 녹화의 안경 토큰(이름 패턴 귀속 = data/labels)으로 대상 광고 주기 P* 를 잰다(수신기 내 간격 중 가장 짧은 무리 중앙값).
2. featurizer-1.1.0(use_rssi, 주기 특징 P*, 방 안 RSSI 순위, 설치 수신기 수)으로 모든 창을 만든다.
3. 짧은 광고 시행(안경 관측을 시작점 s 이후 15 s 만 남김)을 양성으로 더해 '광고 시작 직후' 모습을 학습한다.
4. LightGBM 고정 하이퍼파라미터(탐색 없음). 학습 표본: 안경 창 전부 + 시행 창 + OTHER 토큰당 50 창·안경의 40 배까지.
5. 외형 범위(gate): 안경 창(실제 + 시행)에서 내용 비율·주기 일치/짧은 간격 비율의 [0.5 %, 99.5 %] ± 0.05, RSSI 하한(0.5 % 분위 − 3 dB)
   또는 방 안 RSSI 순위 ≥ 0.9, 광고 사건 하나뿐인 창은 마지막 관측 뒤 0.6·P* 이상 조용해야 함.
6. 임계값 t_hi = max(0.5, 보정 녹화 3겹 교차 점수(겹 = OTHER 토큰 해시·안경 시간 덩어리)에서 거르기를 통과한 OTHER 창 최고 점수).
   경보 1/1.
"""
from __future__ import annotations

import json
import time
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

from .features import NA, OBS_INPUT_COLUMNS, UNK, Featurizer
from .features import NUMERIC_COMMON as _BASE_NUMERIC
from .period import gap_events, merged_gap_events

GATE_SCHEMA = "gp-detect-gate-1"
PERIOD_COLS = ("per_n", "per_n_match", "per_match_frac", "per_short_frac", "per_resid_mean",
               "pm_n", "pm_n_match", "pm_match_frac", "pm_short_frac", "pm_resid_mean")
CATS = ("cat_company_id", "cat_service_uuid_set", "cat_pdu_type_last")
CONTENT_PREFIX = ("pdu_frac_", "company_", "service_", "n_service", "svc_", "tx_power", "content_change", "pdu_switch")
GATE_RANGE_EXTRA = ("per_short_frac", "pm_short_frac", "per_match_frac", "pm_match_frac")
GATE_Q = (0.005, 0.995)
GATE_PAD = 0.05
RSSI_MARGIN_DB = 3.0
RANK_OR = 0.9
RANK_RUNTIME = 0.6
EVIDENCE_QUIET = 0.6
LGB_PARAMS = dict(objective="binary", learning_rate=0.05, num_leaves=15, min_data_in_leaf=20, feature_fraction=0.8,
                  bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, max_bin=255, verbose=-1, seed=20261119,
                  deterministic=True, force_col_wise=True, num_threads=4)
N_ROUNDS = 200
OTHER_CAP_PER_TOKEN = 50
NEG_POS_RATIO = 40
TRIAL_STEP_MS, TRIAL_MAX, TRIAL_KEEP_MS, TRIAL_ONGOING_MS = 30_000, 40, 15_000, 3_000
FLOOR = 0.5


def content_cols(numeric: list[str]) -> list[str]:
    return [c for c in numeric if c.startswith(CONTENT_PREFIX) and c in _BASE_NUMERIC]


def features_v7() -> list[str]:
    """모델 입력(inv_pm_norank): 내용 비율 + 범주 3 + 주기 10. 절대 RSSI·수신기 수·관측 수는 넣지 않는다(방 의존)."""
    return content_cols(list(_BASE_NUMERIC)) + list(CATS) + list(PERIOD_COLS)


def gate_range_cols() -> list[str]:
    return [c for c in content_cols(list(_BASE_NUMERIC)) if not c.startswith(("tx_power_last", "tx_power_missing"))] + \
        list(GATE_RANGE_EXTRA)


# ---------------------------------------------------------------- 거르기(운영 glasspipe 도 이 함수를 쓴다)

def apply_gate(tab: pd.DataFrame, gate: dict) -> np.ndarray:
    """gate.json → 창별 통과 여부. 결측(NaN)은 범위 검사 통과. 필요한 열: 범위 열, rssi_max_rx, rssi_rank, pm_n,
    time_since_last_obs_ms."""
    n = len(tab)
    ok = np.ones(n, bool)
    for c, (lo, hi) in gate["ranges"].items():
        v = tab[c].to_numpy(np.float64)
        ok &= np.isnan(v) | ((v >= lo) & (v <= hi))
    r = gate.get("rssi")
    if r:
        rs = np.zeros(n, bool)
        if r.get("min_dbm") is not None:
            rs |= tab["rssi_max_rx"].to_numpy(np.float64) >= r["min_dbm"]
        if r.get("or_rank_min") is not None:
            rs |= tab["rssi_rank"].to_numpy(np.float64) >= r["or_rank_min"]
        ok &= rs
    e = gate.get("evidence")
    if e:
        one = tab["pm_n"].to_numpy(np.float64) == 0
        quiet = tab["time_since_last_obs_ms"].to_numpy(np.float64) >= e["quiet_ms"]
        ok &= ~one | quiet
    return ok


ROTATION_DEFAULT = {"new_after_silence_ms": 15_000, "max_age_ms": 5_000, "gap_ms": 2_000, "rssi_db": 12.0}


def _obs_sig(df: pd.DataFrame) -> np.ndarray:
    return (df["pdu_type"].astype(str) + "|" + df["company_id"].notna().astype(str) + "|" +
            df["service_uuids"].notna().astype(str) + "|" + df["tx_power_dbm"].notna().astype(str)).to_numpy()


def rotation_flags(obs: pd.DataFrame, src: np.ndarray, ends: np.ndarray, rot: dict,
                   exclude_pred: set | None = None) -> np.ndarray:
    """주소 바뀜 이어짐(R16): 창 (X, E) 가 '새로 나타난 토큰 X 의 처음 max_age_ms 안' 이고, X 의 첫 관측 f 직전 gap_ms 안에
    같은 광고 서명(pdu·company/UUID/tx 유무)·비슷한 RSSI(rssi_db 안)로 마지막 관측을 낸 다른 토큰 Y 가 있으며 Y 가 (f, E] 에
    조용하면 True(= 같은 기기가 주소를 바꾼 것으로 보고 후보에서 뺀다). 안경은 공개 고정 주소라 해당하지 않는다.

    '새로 나타남' = 바로 앞 관측과 new_after_silence_ms 이상 떨어진 관측(또는 첫 관측)에서 시작하는 구간.
    인과적이며 버퍼 (E − 21 s, E] 로 충분하다: f ≥ E − max_age, f 직전 침묵 확인에 f − 15 s, Y 마지막 관측 ≥ f − gap.
    exclude_pred: 앞 토큰 후보에서 뺄 토큰(오프라인 합성 시행에서 실제 안경 토큰).
    """
    out = np.zeros(len(src), bool)
    if not len(src) or not len(obs):
        return out
    o = obs
    if "is_exact_dup" in o.columns:
        o = o[~o["is_exact_dup"].fillna(False).astype(bool)]
    o = o[o["src_key"].notna()].sort_values(["t_aligned_ms"], kind="stable")
    keys = o["src_key"].astype(str).to_numpy()
    t_all = o["t_aligned_ms"].to_numpy(np.int64)
    sig_all = _obs_sig(o)
    rs_all = o["rssi_dbm"].to_numpy(np.float64)
    by_tok = pd.Series(np.arange(len(keys))).groupby(keys).indices
    silence, max_age, gap, rdb = (rot["new_after_silence_ms"], rot["max_age_ms"], rot["gap_ms"], rot["rssi_db"])
    ex = set(exclude_pred or ())
    s_ser = pd.Series(np.asarray(src).astype(str))
    for x, idx in s_ser.groupby(s_ser).indices.items():
        if x not in by_tok:
            continue
        ii = by_tok[x]
        tx = t_all[ii]
        new = np.ones(len(tx), bool)
        new[1:] = np.diff(tx) >= silence
        start_pos = np.maximum.accumulate(np.where(new, np.arange(len(tx)), 0))
        for j in idx:
            e = int(ends[j])
            k = np.searchsorted(tx, e, side="right") - 1
            if k < 0:
                continue
            p0 = start_pos[k]
            f = int(tx[p0])
            if e - f > max_age:
                continue
            fsig, frs = sig_all[ii[p0]], rs_all[ii[p0]]
            lo = np.searchsorted(t_all, f - gap, side="left")
            hi = np.searchsorted(t_all, f, side="left")
            found = False
            for q in range(hi - 1, lo - 1, -1):
                y = keys[q]
                if y == x or y in ex or sig_all[q] != fsig or abs(rs_all[q] - frs) > rdb:
                    continue
                ty = t_all[by_tok[y]]
                # q 가 Y 의 f 이전 마지막 관측이고, Y 가 (f, e] 에 조용해야 함
                if np.searchsorted(ty, f, side="left") - 1 != np.searchsorted(ty, t_all[q], side="right") - 1:
                    continue
                if np.searchsorted(ty, e, side="right") - np.searchsorted(ty, f, side="right") == 0:
                    found = True
                    break
            out[j] = found
    return out


def gate_required_columns(gate: dict) -> list[str]:
    cols = list(gate["ranges"])
    if gate.get("rssi"):
        cols += (["rssi_max_rx"] if gate["rssi"].get("min_dbm") is not None else []) + \
            (["rssi_rank"] if gate["rssi"].get("or_rank_min") is not None else [])
    if gate.get("evidence"):
        cols += ["pm_n", "time_since_last_obs_ms"]
    return sorted(set(cols))


ROOM_DEFAULT = {"k": 1, "horizon_ms": 30_000}


class RoomThreshold:
    """**기각(R18) — 운영 기본값에서 끔.** 수집 녹화에서는 안경이 기록 내내 광고해 그 점수가 방 통계를 지배하는 인공물 때문에
    정밀도가 부풀려졌고, 안경을 통계에서 빼면 효과가 없었다. 아래는 그 설명을 위해 남긴 구현이다.

    방 적응 임계(R17 H20, 라벨 없음·인과적): 창 (X, E) 는 거르기 뒤 점수가 E 직전 horizon 안(끝 ∈ [E − h, E))
    다른 토큰들의 거르기 뒤 점수 최댓값보다 **커야** 후보다. 그 방에서 '안경처럼 보이는' 주변 기기 수준을 따라 임계를 올린다.

    R18: 한 번 후보로 받아들인(경보 후보가 된) 토큰은 그 뒤 이력에서 뺀다 — 이미 의심 기기로 잡힌 기기(같은 안경이 주소를
    바꿔 다시 나타난 경우, 다른 안경 등)가 새 후보를 막지 않게.
    실시간: 틱마다 `suppress(end, src, gated, cand)` 를 창 끝 순서대로 부른다. 오프라인 `room_max_before` 와 같은 값(시험).
    """

    def __init__(self, horizon_ms: int = 30_000):
        from collections import deque
        self.h = int(horizon_ms)
        self.hist: deque = deque()   # (end, src, gated)
        self.accepted: set = set()

    def suppress(self, end: int, src: np.ndarray, gated: np.ndarray, cand: np.ndarray | None = None) -> np.ndarray:
        """같은 창 끝 end 의 창들. True = 방 임계에 막힘(gated ≤ 받아들이지 않은 다른 토큰의 최근 최댓값).
        cand: 이 틱의 후보 여부(점수 ≥ t_hi 그리고 거르기 통과). 막히지 않은 후보 토큰은 '받아들임' 으로 표시한다."""
        while self.hist and self.hist[0][0] < end - self.h:
            self.hist.popleft()
        best: dict = {}
        for e, k, g in self.hist:
            if e < end and k not in self.accepted and g > best.get(k, -1.0):
                best[k] = g
        out = np.zeros(len(src), bool)
        if best:
            top = sorted(best.items(), key=lambda kv: -kv[1])[:2]
            for i, (k, g) in enumerate(zip(src, gated)):
                m = top[0][1] if top[0][0] != k else (top[1][1] if len(top) > 1 else -1.0)
                out[i] = g <= min(m, 0.999999)
        if cand is not None:
            for k, c, o in zip(src, cand, out):
                if c and not o:
                    self.accepted.add(str(k))
        for k, g in zip(src, gated):
            if str(k) not in self.accepted:
                self.hist.append((int(end), str(k), float(g)))
        return out


def room_max_before(ends_all: np.ndarray, src_all: np.ndarray, gated_all: np.ndarray, end: int, src: str,
                    horizon_ms: int, exclude: set | None = None, accepted_at: dict | None = None) -> float:
    """오프라인: 끝 ∈ [end − h, end) 인 다른 토큰(자기·exclude 제외, end 이전에 받아들여진 토큰 제외) 창의 거르기 뒤 점수 최댓값."""
    m = (ends_all >= end - horizon_ms) & (ends_all < end) & (src_all != src)
    if exclude:
        m &= ~np.isin(src_all, list(exclude))
    if accepted_at:
        gone = [k for k, t in accepted_at.items() if t < end]
        if gone:
            m &= ~np.isin(src_all, gone)
    return float(gated_all[m].max()) if m.any() else -1.0


# ---------------------------------------------------------------- 보정

def estimate_pstar(obs: pd.DataFrame, glasses: set[str], cap_ms: int) -> float:
    ev = gap_events(obs[obs["src_key"].astype(str).isin(glasses)], cap_ms)
    g = ev["g"].to_numpy(np.float64)
    g = g[g >= 20]
    if len(g) < 5:
        raise ValueError("안경 토큰의 수신기 내 간격이 너무 적어 광고 주기를 잴 수 없습니다(보정 녹화를 더 길게)")
    lo = np.percentile(g, 2)
    return float(np.median(g[g < lo * 1.3]))


def _trials(f: Featurizer, gobs: pd.DataFrame) -> pd.DataFrame:
    """짧은 광고 시행 창(실험 build.build_trials 와 같은 시작점 규칙). rssi_rank 는 시행 안에서만 계산돼 의미 없음(모델 입력 아님)."""
    t = np.sort(gobs["t_aligned_ms"].to_numpy(np.int64))
    t0, t1 = int(t[0]), int(t[-1])
    span = t1 - t0
    step = max(TRIAL_STEP_MS, span // TRIAL_MAX if span > 0 else TRIAL_STEP_MS)
    starts = [t0]
    s = t0 + 1500 + step
    while s < t1 - 5_000 and len(starts) < TRIAL_MAX:
        j = np.searchsorted(t, s, side="right")
        if j > 0 and s - t[j - 1] <= TRIAL_ONGOING_MS and j < len(t) and t[j] - s <= 5_000:
            starts.append(int(s))
        s += step
    parts = []
    for j, s in enumerate(starts):
        sub = gobs[(gobs["t_aligned_ms"] >= s) & (gobs["t_aligned_ms"] <= s + TRIAL_KEEP_MS)]
        if not len(sub):
            continue
        end_max = -(-(s + TRIAL_KEEP_MS) // f.p.hop_ms) * f.p.hop_ms
        out = f.transform_session(sub.assign(src_key=f"trial{j:02d}"), end_max)
        tb = out["tabular"].copy()
        tb["src_key"] = out["src_key"]
        tb["window_end"] = out["window_end"]
        parts.append(tb)
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    out["y"] = 1
    return out


def _sample(tab: pd.DataFrame, seed: int) -> pd.DataFrame:
    pos = tab[tab["y"] == 1]
    neg = tab[tab["y"] == 0]
    rng = np.random.default_rng(seed)
    neg = neg.assign(_r=rng.random(len(neg))).sort_values(["src_key", "_r"])
    neg = neg[neg.groupby("src_key").cumcount() < OTHER_CAP_PER_TOKEN]
    cap = NEG_POS_RATIO * max(len(pos), 1)
    if len(neg) > cap:
        neg = neg.sort_values("_r").head(cap)
    return pd.concat([pos, neg.drop(columns="_r")], ignore_index=True)


def _fit(train: pd.DataFrame, feats: list[str]):
    import lightgbm as lgb
    y = train["y"].to_numpy()
    npos, nneg = int(y.sum()), int(len(y) - y.sum())
    params = dict(LGB_PARAMS, scale_pos_weight=float(np.sqrt(nneg / max(npos, 1))))
    ds = lgb.Dataset(train[feats], y, categorical_feature=[c for c in feats if c in CATS], free_raw_data=False)
    return lgb.train(params, ds, N_ROUNDS)


def _folds(tab: pd.DataFrame, k: int = 3) -> np.ndarray:
    fold = np.zeros(len(tab), np.int64)
    neg = tab["y"].to_numpy() == 0
    uk, inv = np.unique(tab["src_key"].astype(str).to_numpy()[neg], return_inverse=True)
    fold[neg] = np.array([zlib.crc32(x.encode()) % k for x in uk], np.int64)[inv]
    pos_idx = np.flatnonzero(~neg)
    order = pos_idx[np.argsort(tab["window_end"].to_numpy()[pos_idx], kind="stable")]
    fold[order] = np.arange(len(order)) * k // max(len(order), 1)
    return fold


def fit_gate(pos: pd.DataFrame, pstar: float) -> dict:
    ranges = {}
    for c in gate_range_cols():
        v = pos[c].to_numpy(np.float64)
        v = v[~np.isnan(v)]
        if len(v):
            ranges[c] = [float(np.quantile(v, GATE_Q[0])) - GATE_PAD, float(np.quantile(v, GATE_Q[1])) + GATE_PAD]
    rssi = pos["rssi_max_rx"].to_numpy(np.float64)
    # 운영 판정(V20, R16): 외형 범위 + (절대 RSSI 하한 또는 방 안 순위 ≥ 0.9) + 주소 바뀜 이어짐 거르기.
    # 방 적응 임계(`room`)는 R18 에서 평가 인공물로 기각 — 코드만 남기고 기본은 끈다(None).
    calib = float(np.nanquantile(rssi, 0.005)) - RSSI_MARGIN_DB
    return {"gate_schema": GATE_SCHEMA, "pstar_ms": pstar, "ranges": ranges,
            "rssi": {"min_dbm": calib, "or_rank_min": RANK_OR},
            "calib_rssi_min_dbm": calib,
            "evidence": None, "rotation": dict(ROTATION_DEFAULT), "room": None}


def calibrate(cfg: dict, session_id: str, out_dir: Path, glasses_label: str | None = None) -> dict:
    """보정 녹화(ingest 된 세션) 하나 → out_dir 에 model.txt·detector.json·featurizer.json·gate.json·alert.json + 보고 dict."""
    from .models.lgbm.detector import Detector as Lgbm
    from .windows import load_session_obs, session_end_ms

    t_start = time.time()
    ddir = Path(cfg["paths"]["data_dir"])
    glasses_label = glasses_label or cfg["ingest"]["glasses_label"]
    obs = load_session_obs(cfg, session_id, columns=list(OBS_INPUT_COLUMNS) + ["t_rx_dev_ms"])
    lab = pd.read_parquet(ddir / "labels" / "src_labels.parquet")
    g = set(lab[(lab["session_id"] == session_id) & (lab["label"] == glasses_label)]["src_key"].astype(str))
    if len(g) != 1:
        raise ValueError(f"보정 녹화에서 안경 토큰이 정확히 1개여야 합니다(찾은 수 {len(g)}) — 이름 패턴 귀속 확인")
    n_rx = int(obs["receiver_id"].nunique())
    f0 = Featurizer(cfg["window"], {})
    pstar = estimate_pstar(obs, g, f0.p.cap_ms)
    fc = dict(cfg["features"]) | {"use_rssi": True, "rssi_spread": False, "history_s": 0, "period_pstar_ms": pstar,
                                  "rssi_rank": True, "n_rx_installed": n_rx}
    f = Featurizer(cfg["window"], fc).fit([obs], session_ids=["calibration"])
    out = f.transform_session(obs, session_end_ms(obs, f.p.hop_ms))
    tab = out["tabular"].copy()
    tab["src_key"] = out["src_key"].astype(str)
    tab["window_end"] = out["window_end"]
    tab["y"] = tab["src_key"].isin(g).astype(np.int8)
    if int(tab["y"].sum()) < 20:
        raise ValueError("안경 창이 20 개 미만입니다(보정 녹화에 안경 광고가 너무 짧음)")
    gobs = obs[obs["src_key"].astype(str).isin(g)]
    gobs = gobs[~gobs["is_exact_dup"].fillna(False).astype(bool)]
    trials = _trials(f, gobs)
    feats = features_v7()
    train = pd.concat([_sample(tab, zlib.crc32(session_id.encode())), trials[tab.columns.intersection(trials.columns)]],
                      ignore_index=True)
    booster = _fit(train, feats)
    gate = fit_gate(pd.concat([tab[tab["y"] == 1], trials], ignore_index=True), pstar)
    # 교차 점수 → 임계값
    ftr, ffu = _folds(train), _folds(tab)
    sc = np.zeros(len(tab))
    for k in range(3):
        b = _fit(train[ftr != k], feats)
        m = ffu == k
        sc[m] = b.predict(tab.loc[m, feats], num_threads=LGB_PARAMS["num_threads"])
    # 임계값은 실험(R16, pairs.Calibrated gate_rssi_ev)과 같이 단일 사건 조용함 규칙을 켠 거르기로 고른다(운영 판정에는 끔)
    # 임계값은 실험(pairs.Calibrated, gate_rssi_ev)과 같은 거르기로 고른다: 외형 범위 + 절대 RSSI 하한 + 단일 사건 조용함
    sc = sc * apply_gate(tab, {"ranges": gate["ranges"], "rssi": {"min_dbm": gate["calib_rssi_min_dbm"], "or_rank_min": None},
                               "evidence": {"quiet_ms": EVIDENCE_QUIET * pstar}})
    neg = tab["y"].to_numpy() == 0
    t_other = float(sc[neg].max()) if neg.any() else 0.0
    t_hi = max(FLOOR, min(t_other, 0.999999))
    a_glasses_max = float(sc[~neg].max())

    det = Lgbm({"allow_rssi": False, "predict_n_jobs": 2})
    det.booster, det.features = booster, feats
    det.categories = {c: list(f.vocab[c]) + [UNK, NA] for c in CATS}
    det.t_hi, det.t_lo = t_hi, None
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    det.save(out_dir)
    fj = f.to_dict()
    fj["fit_info"] = {"n_fit_sessions": 1}
    (out_dir / "featurizer.json").write_text(json.dumps(fj, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "gate.json").write_text(json.dumps(gate, ensure_ascii=False, indent=1), encoding="utf-8")
    a = cfg["alert"]
    alert = {"k": 1, "n": 1, "release_after_n": int(a["release_after_n"]), "gap_release_s": float(a["gap_release_s"]),
             "merge_gap_s": float(a["merge_gap_s"]), "hop_s": float(cfg["window"]["hop_s"])}
    (out_dir / "alert.json").write_text(json.dumps(alert, indent=1), encoding="utf-8")
    return {"session_id": session_id, "pstar_ms": pstar, "n_receivers": n_rx, "t_hi": t_hi,
            "t_other_oof_max": t_other, "glasses_oof_max": a_glasses_max, "glasses_detectable_in_calibration":
            a_glasses_max >= t_hi, "n_windows": int(len(tab)), "n_glasses_windows": int(tab["y"].sum()),
            "n_trial_windows": int(len(trials)), "n_train": int(len(train)), "elapsed_s": round(time.time() - t_start, 1)}
