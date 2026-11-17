"""FA 실험 분석: P1(오라클)·P2(폴드 VAL 예산) 운용점, 세션 부트스트랩·짝 부트스트랩, E1 후처리 격자, FA 진단.

docs/FA_EXPERIMENTS.md §0 프로토콜 그대로. 경보는 `bledetect.alert.run_alerts`, 임계값 후보는
`bledetect.evaluate.sweep_thresholds`, 예산 선택은 `bledetect.compare._choose` 를 쓴다.
출력(gitignore): runs/fa/results/*.json|csv|md. 문서에는 집계만 옮긴다(토큰 값 없음).
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.alert import AlertParams, AlertTracker, run_alerts
from bledetect.compare import _choose
from bledetect.config import load_config
from bledetect.evaluate import sweep_thresholds
from bledetect.schema import GLASSES, OTHER

from .train_eval import FOLDS, SROOT, WROOT, bare_mask

RROOT = Path("runs/fa/results")
BUDGETS = (1.0, 5.0)
BOOT_ITERS, BOOT_SEED = 2000, 7
SCAN_EXTRA_EVENTS = 20
CFG = load_config()
A = CFG["alert"]
HOP_MS = int(CFG["window"]["hop_s"] * 1000)
GAP_MS = int(A["gap_release_s"] * 1000)


def alert_params(k=None, n=None) -> AlertParams:
    a = dict(A)
    if k is not None:
        a["k"], a["n"] = k, n
    return AlertParams.from_cfg(a, CFG["window"]["hop_s"])


def session_hours() -> dict:
    s = pd.read_parquet(Path(CFG["paths"]["data_dir"]) / "labels" / "sessions.parquet")
    return {r.session_id: float(r.duration_ms) / 3.6e6 for r in s.itertuples()}


class _LazyHours(dict):
    """세션 기록 시간(h). 처음 필요할 때 sessions.parquet 를 읽는다(테스트는 직접 채움)."""
    loaded = False

    def __missing__(self, k):
        if self.loaded:
            raise KeyError(k)
        self.loaded = True
        self.update(session_hours())
        return self[k]


HOURS = _LazyHours()


# ------------------------------------------------------------------ 데이터
def load_scores(exp: str, subset: str, folds=FOLDS) -> pd.DataFrame:
    parts = []
    for f in folds:
        d = pd.read_parquet(SROOT / exp / f"{f}_{subset}.parquet")
        d["fold"] = f
        parts.append(d)
    return prep(pd.concat(parts, ignore_index=True))


def prep(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["fold", "session_id", "src_key", "window_end"], kind="stable").reset_index(drop=True)
    tok = pd.factorize(df["fold"].astype(str) + "\x00" + df["session_id"].astype(str) + "\x00" + df["src_key"].astype(str))[0]
    df["tok"] = tok.astype(np.int64)
    first = df.groupby("tok")["window_end"].transform("min").to_numpy()
    df["age_ms"] = df["window_end"].to_numpy() - first
    df["is_gl"] = df["y_class"].to_numpy() == GLASSES
    for c in ("session_id", "src_key", "fold"):
        df[c] = df[c].astype("category")
    return df


def ewma(score: np.ndarray, tok: np.ndarray, end: np.ndarray, alpha: float) -> np.ndarray:
    """토큰별 창 순서 EWMA(인과적). 같은 토큰의 다음 창까지 공백(차 − hop) > gap_release 면 초기화."""
    out = np.empty(len(score))
    sc, tk, en = score.tolist(), tok.tolist(), end.tolist()
    prev_t, prev_e, s = -1, 0, 0.0
    b = 1.0 - alpha
    for i in range(len(sc)):
        if tk[i] != prev_t or en[i] - prev_e - HOP_MS > GAP_MS:
            s = sc[i]
        else:
            s = alpha * sc[i] + b * s
        out[i] = s
        prev_t, prev_e = tk[i], en[i]
    return out


def transformed(df: pd.DataFrame, alpha, min_age_s, cache: dict | None = None) -> np.ndarray:
    key = alpha
    if cache is not None and key in cache:
        s = cache[key]
    else:
        s = df["score"].to_numpy(float) if alpha is None else ewma(df["score"].to_numpy(float), df["tok"].to_numpy(),
                                                                     df["window_end"].to_numpy(), alpha)
        if cache is not None:
            cache[key] = s
    if min_age_s:
        s = np.where(df["age_ms"].to_numpy() < int(min_age_s * 1000), -np.inf, s)
    return s


# ------------------------------------------------------------------ 경보·세션 통계
def events_at(df: pd.DataFrame, s: np.ndarray, thr: float, p: AlertParams) -> pd.DataFrame:
    cand = s >= thr
    tok = df["tok"].to_numpy()
    cnt = np.bincount(tok, weights=cand.astype(float), minlength=int(tok.max()) + 1 if len(tok) else 0)[tok]
    m = cnt >= p.k
    sub = pd.DataFrame({"session_id": df["tok"].to_numpy()[m], "src_key": np.zeros(int(m.sum()), np.int64),
                        "window_end": df["window_end"].to_numpy()[m], "pc": np.where(cand[m], GLASSES, OTHER)})
    _, ev = run_alerts(sub, p, pred_col="pc")
    ev = ev.rename(columns={"session_id": "tok"})
    ev["tok"] = ev["tok"].astype(np.int64)
    return ev


def EMPTY_EV() -> pd.DataFrame:
    return pd.DataFrame({"tok": np.zeros(0, np.int64), "start_ms": np.zeros(0, np.int64)})


def token_table(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("tok", sort=True)
    return pd.DataFrame({"session_id": g["session_id"].first().astype(str), "fold": g["fold"].first().astype(str),
                         "is_gl": g["is_gl"].first(), "first_end": g["window_end"].min(),
                         "last_end": g["window_end"].max()})


def session_stats(df: pd.DataFrame, tt: pd.DataFrame, ev: pd.DataFrame, s: np.ndarray, thr) -> pd.DataFrame:
    """세션별: OTHER 토큰 FA 사건 수, 시간, 안경 탐지, TTFA, 검열 시각, 창 TP/FP/FN."""
    e = ev.reset_index(drop=True).merge(tt[["is_gl", "session_id", "first_end", "last_end"]].rename_axis(None), left_on="tok", right_index=True, how="inner").reset_index(drop=True)
    fa = e[~e["is_gl"]].groupby("session_id").size()
    first_alert = e[e["is_gl"]].groupby("tok")["start_ms"].min()
    gl = tt[tt["is_gl"]]
    cand = s >= thr
    y = df["is_gl"].to_numpy()
    w = pd.DataFrame({"session_id": df["session_id"].astype(str).to_numpy(), "tp": cand & y, "fp": cand & ~y,
                      "fn": ~cand & y}).groupby("session_id")[["tp", "fp", "fn"]].sum()
    rows = []
    for sid in sorted(tt["session_id"].unique()):
        g = gl[gl["session_id"] == sid]
        det, ttfa, cen = None, None, None
        if len(g):
            tk = g.index[0]
            if tk in first_alert.index:
                det, ttfa = True, (first_alert[tk] - g["first_end"].iloc[0]) / 1000.0
            else:
                det, cen = False, (g["last_end"].iloc[0] - g["first_end"].iloc[0]) / 1000.0
        rows.append({"session_id": sid, "fa": int(fa.get(sid, 0)), "hours": HOURS[sid], "detected": det,
                     "ttfa_s": ttfa, "censor_s": cen, **{k: int(w.loc[sid, k]) if sid in w.index else 0
                                                          for k in ("tp", "fp", "fn")}})
    return pd.DataFrame(rows)


def summarize(ss: pd.DataFrame) -> dict:
    det = ss[ss["detected"] == True]  # noqa: E712
    tp, fp, fn = ss["tp"].sum(), ss["fp"].sum(), ss["fn"].sum()
    q = lambda x, p: float(np.quantile(x, p)) if len(x) else None  # noqa: E731
    return {"fa_events": int(ss["fa"].sum()), "hours": float(ss["hours"].sum()),
            "fa_per_h": float(ss["fa"].sum() / ss["hours"].sum()),
            "detected": int(len(det)), "n_glasses_sessions": int(ss["detected"].notna().sum()),
            "ttfa_p50": q(det["ttfa_s"], 0.5), "ttfa_p90": q(det["ttfa_s"], 0.9),
            "misses_censor_s": [float(x) for x in ss.loc[ss["detected"] == False, "censor_s"]],  # noqa: E712
            "win_precision": float(tp / (tp + fp)) if tp + fp else None,
            "win_recall": float(tp / (tp + fn)) if tp + fn else None, "abstain_rate": 0.0}


# ------------------------------------------------------------------ 임계값 선택
def val_scan(dv: pd.DataFrame, s: np.ndarray, p: AlertParams, hours_v: float) -> pd.DataFrame:
    """VAL 훑기(높은 임계값부터, FA 사건 > 최대 예산 사건 + 20 이면 멈춤) — compare._choose 입력 형식."""
    y = dv["is_gl"].to_numpy()
    fin = np.isfinite(s)
    cands = np.sort(sweep_thresholds(np.where(fin, s, np.nan), np.where(y, GLASSES, OTHER)))[::-1]
    tt = dv.groupby("tok")["is_gl"].first()
    n_gl = int(tt.sum())
    stop = max(BUDGETS) * hours_v + SCAN_EXTRA_EVENTS
    rows = []
    for thr in cands:
        ev = events_at(dv, s, thr, p)
        isg = tt.reindex(ev["tok"]).to_numpy() if len(ev) else np.zeros(0, bool)
        det = int(pd.Series(ev["tok"].to_numpy()[isg]).nunique()) if len(ev) else 0
        nfa = int((~isg).sum()) if len(ev) else 0
        c = s >= thr
        tp, fn = int((c & y).sum()), int((~c & y).sum())
        rows.append({"threshold": float(thr), "window_recall_glasses": tp / (tp + fn) if tp + fn else 0.0,
                     "glasses_token_detection_rate": det / n_gl if n_gl else 0.0, "glasses_tokens_detected": det,
                     "false_alarm_events_other_tokens": nfa, "false_alarm_events_per_hour_other_tokens": nfa / hours_v})
        if nfa > stop:
            break
    rows.append({"threshold": float("inf"), "window_recall_glasses": 0.0, "glasses_token_detection_rate": 0.0,
                 "glasses_tokens_detected": 0, "false_alarm_events_other_tokens": 0,
                 "false_alarm_events_per_hour_other_tokens": 0.0})
    return pd.DataFrame(rows)


def val_ttfa_median(dv, s, thr, p) -> float:
    if not np.isfinite(thr):
        return float("inf")
    ev = events_at(dv, s, thr, p)
    tt = token_table(dv)
    ss = session_stats(dv, tt, ev, s, thr)
    d = ss.loc[ss["detected"] == True, "ttfa_s"]  # noqa: E712
    return float(d.median()) if len(d) else float("inf")


def p2(dv_all, dt_all, sv_all, st_all, p: AlertParams) -> dict:
    """폴드별 VAL 예산 임계값 → 해당 폴드 TEST, 세션 통계 합침. 반환 {budget: (세션표, 폴드별 선택)}."""
    out = {}
    per_fold = {}
    for f in FOLDS:
        mv, mt = (dv_all["fold"] == f).to_numpy(), (dt_all["fold"] == f).to_numpy()
        dv, dt = dv_all[mv], dt_all[mt]
        sv, st = sv_all[mv], st_all[mt]
        hv = sum(HOURS[x] for x in dv["session_id"].astype(str).unique())
        scan = val_scan(dv, sv, p, hv)
        tt = token_table(dt)
        for b in BUDGETS:
            ch = _choose(scan, b)
            thr = ch["threshold"]
            ev = events_at(dt, st, thr, p) if np.isfinite(thr) else EMPTY_EV()
            ss = session_stats(dt, tt, ev, st, thr)
            per_fold[(f, b)] = {"threshold": thr, "val_fa_events": int(ch["false_alarm_events_other_tokens"]),
                                "val_detected": int(ch["glasses_tokens_detected"]), "val_hours": hv, "sessions": ss}
    for b in BUDGETS:
        out[b] = (pd.concat([per_fold[(f, b)]["sessions"] for f in FOLDS], ignore_index=True)
                  .sort_values("session_id").reset_index(drop=True),
                  {f: {k: v for k, v in per_fold[(f, b)].items() if k != "sessions"} for f in FOLDS})
    return out


def token_max_alert_threshold(s_g: np.ndarray, ends: np.ndarray, p: AlertParams) -> float:
    """한 토큰에서 경보가 나는 가장 높은 임계값(단조성 → 고유 점수 위 이분 탐색). 없으면 −inf."""
    u = np.unique(s_g[np.isfinite(s_g)])[::-1]

    def fires(t):
        tr = AlertTracker(p)
        for e, c in zip(ends.tolist(), (s_g >= t).tolist()):
            tr.update(e, GLASSES if c else OTHER)
        return len(tr.finish()) > 0

    lo, hi, best = 0, len(u) - 1, -np.inf
    while lo <= hi:
        mid = (lo + hi) // 2
        if fires(u[mid]):
            best, hi = u[mid], mid - 1
        else:
            lo = mid + 1
    return float(best)


def p1(dt: pd.DataFrame, st: np.ndarray, p: AlertParams) -> tuple[pd.DataFrame, float]:
    gl = dt["is_gl"].to_numpy()
    tmax = []
    gi = np.flatnonzero(gl)
    toks = dt["tok"].to_numpy()[gi]
    for tk in np.unique(toks):
        sel = gi[toks == tk]
        tmax.append(token_max_alert_threshold(st[sel], dt["window_end"].to_numpy()[sel], p))
    # 어떤 임계값으로도 경보가 날 수 없는 토큰(창 수 < k 등 구조적 놓침)은 빼고, '탐지 가능한' 안경 세션 전부를
    # 경보하는 가장 높은 임계값(§0.9 이탈 1).
    fin = [t for t in tmax if np.isfinite(t)]
    thr = float(min(fin)) if fin else float("inf")
    ev = events_at(dt, st, thr, p)
    return session_stats(dt, token_table(dt), ev, st, thr).sort_values("session_id").reset_index(drop=True), thr


# ------------------------------------------------------------------ 부트스트랩
_IDX = None


def boot_idx(n):
    global _IDX
    if _IDX is None or _IDX.shape[1] != n:
        _IDX = np.random.default_rng(BOOT_SEED).integers(0, n, (BOOT_ITERS, n))
    return _IDX


def ci_rate(ss: pd.DataFrame) -> list:
    I = boot_idx(len(ss))
    fa, hr = ss["fa"].to_numpy(float), ss["hours"].to_numpy(float)
    v = fa[I].sum(1) / hr[I].sum(1)
    return [float(np.quantile(v, 0.025)), float(np.quantile(v, 0.975))]


def ci_delta(ss_v: pd.DataFrame, ss_b: pd.DataFrame) -> list:
    assert list(ss_v["session_id"]) == list(ss_b["session_id"])
    I = boot_idx(len(ss_v))
    hr = ss_b["hours"].to_numpy(float)
    d = (ss_v["fa"].to_numpy(float)[I].sum(1) - ss_b["fa"].to_numpy(float)[I].sum(1)) / hr[I].sum(1)
    return [float(np.quantile(d, 0.025)), float(np.quantile(d, 0.975))]


# ------------------------------------------------------------------ 실험 하나(재학습형)
def eval_exp(exp: str, p: AlertParams | None = None) -> dict:
    p = p or alert_params()
    dv, dt = load_scores(exp, "val"), load_scores(exp, "test")
    sv, st = dv["score"].to_numpy(float), dt["score"].to_numpy(float)
    res = {"exp": exp}
    ss1, thr1 = p1(dt, st, p)
    res["P1"] = {"threshold": thr1, **summarize(ss1)}
    sess = {"P1": ss1}
    for b, (ss, pf) in p2(dv, dt, sv, st, p).items():
        res[f"P2@{b:g}"] = {**summarize(ss), "per_fold": pf}
        sess[f"P2@{b:g}"] = ss
    for k, ss in sess.items():
        res[k]["fa_ci95"] = ci_rate(ss)
    save_sessions(exp, sess)
    return res


def save_sessions(exp, sess: dict):
    RROOT.mkdir(parents=True, exist_ok=True)
    pd.concat([v.assign(point=k) for k, v in sess.items()], ignore_index=True).to_parquet(
        RROOT / f"{exp}_sessions.parquet", index=False)


def load_sessions(exp) -> dict:
    d = pd.read_parquet(RROOT / f"{exp}_sessions.parquet")
    return {k: g.drop(columns="point").sort_values("session_id").reset_index(drop=True) for k, g in d.groupby("point")}


def add_deltas(res: dict, base: str = "B0") -> dict:
    sv, sb = load_sessions(res["exp"]), load_sessions(base)
    for k in ("P1", "P2@1", "P2@5"):
        r = res[k]
        r["delta_fa_per_h"] = r["fa_per_h"] - float(sb[k]["fa"].sum() / sb[k]["hours"].sum())
        r["delta_ci95"] = ci_delta(sv[k], sb[k])
        r["detected_b0"] = int((sb[k]["detected"] == True).sum())  # noqa: E712
        r["improved"] = bool(r["delta_ci95"][1] < 0 and r["detected"] >= r["detected_b0"])
    return res


# ------------------------------------------------------------------ E1
E1_KN = [(2, 3), (3, 5), (4, 5), (5, 8), (7, 10)]
E1_AGE = [0, 10, 20, 30]
E1_ALPHA = [None, 0.3, 0.1]


def e1_grid():
    # B0 설정(3,5,0,None) 을 첫째로, 나머지는 격자 순서
    g = [((3, 5), 0, None)] + [c for c in itertools.product(E1_KN, E1_AGE, E1_ALPHA) if c != ((3, 5), 0, None)]
    return g


_G = {}


def _e1_worker(cfg):
    """설정 하나: 폴드별로 미리 나눈 프레임(부모에서 fork 공유)만 읽는다(메모리 상한)."""
    (k, n), age, alpha = cfg
    p = alert_params(k, n)
    parts = {}
    for f in FOLDS:
        dvf, dtf, cvf, ctf = _G["folds"][f]
        parts[f] = (dvf, dtf, transformed(dvf, alpha, age, cvf), transformed(dtf, alpha, age, ctf))
    # P1: 모든 폴드 TEST 안경 토큰에 공통인 단일 임계값(p1 과 같은 정의)
    tmax = []
    for f in FOLDS:
        dtf, stf = parts[f][1], parts[f][3]
        gi = np.flatnonzero(dtf["is_gl"].to_numpy())
        toks = dtf["tok"].to_numpy()[gi]
        for tk in np.unique(toks):
            sel = gi[toks == tk]
            tmax.append(token_max_alert_threshold(stf[sel], dtf["window_end"].to_numpy()[sel], p))
    fin = [t for t in tmax if np.isfinite(t)]
    thr1 = float(min(fin)) if fin else float("inf")
    ss1 = pd.concat([session_stats(parts[f][1], token_table(parts[f][1]),
                                   events_at(parts[f][1], parts[f][3], thr1, p), parts[f][3], thr1) for f in FOLDS],
                    ignore_index=True).sort_values("session_id").reset_index(drop=True)
    out = {"cfg": [k, n, age, alpha], "P1": {"threshold": thr1, **summarize(ss1)}, "P1_sessions": ss1, "folds": {}}
    for f in FOLDS:
        dvf, dtf, svf, stf = parts[f]
        hv = sum(HOURS[x] for x in dvf["session_id"].astype(str).unique())
        scan = val_scan(dvf, svf, p, hv)
        tt = token_table(dtf)
        for b in BUDGETS:
            ch = _choose(scan, b)
            thr = ch["threshold"]
            ev = events_at(dtf, stf, thr, p) if np.isfinite(thr) else EMPTY_EV()
            out["folds"][(f, b)] = {"threshold": thr, "val_det": int(ch["glasses_tokens_detected"]),
                                    "val_fa": int(ch["false_alarm_events_other_tokens"]),
                                    "val_ttfa_med": val_ttfa_median(dvf, svf, thr, p),
                                    "test_sessions": session_stats(dtf, tt, ev, stf, thr)}
    return out


def run_e1(procs: int = 6, exp: str = "B0") -> dict:
    t0 = time.time()
    folds = {}
    for f in FOLDS:  # 폴드별로 읽고 필요한 열만 남긴다 → fork 로 공유
        dvf, dtf = load_scores(exp, "val", [f]), load_scores(exp, "test", [f])
        keep = ["session_id", "fold", "window_end", "score", "tok", "age_ms", "is_gl"]
        dvf, dtf = dvf[keep].copy(), dtf[keep].copy()
        cvf, ctf = {}, {}
        for a in E1_ALPHA:
            transformed(dvf, a, 0, cvf)
            transformed(dtf, a, 0, ctf)
        folds[f] = (dvf, dtf, cvf, ctf)
    _G["folds"] = folds
    grid = e1_grid()
    with get_context("fork").Pool(procs) as pool:
        outs = pool.map(_e1_worker, grid, chunksize=1)
    # 1) 교환 관계 표(P1, 기술용)
    trade = []
    for o in outs:
        k, n, age, alpha = o["cfg"]
        r = o["P1"]
        trade.append({"k": k, "n": n, "min_age_s": age, "ewma_alpha": alpha if alpha is not None else "none",
                      "P1_threshold": r["threshold"], "P1_fa_per_h": r["fa_per_h"], "P1_fa_events": r["fa_events"],
                      "P1_detected": r["detected"], "ttfa_p50": r["ttfa_p50"], "ttfa_p90": r["ttfa_p90"]})
    # 2) VAL 선택(폴드·예산마다)
    name = "E1_post" if exp == "B0" else f"{exp}+E1"
    res = {"exp": name, "grid_size": len(grid)}
    sess = {}
    sel_log = {}
    for b in BUDGETS:
        parts = []
        for f in FOLDS:
            best = min(range(len(outs)), key=lambda i: (-outs[i]["folds"][(f, b)]["val_det"],
                                                        outs[i]["folds"][(f, b)]["val_fa"],
                                                        outs[i]["folds"][(f, b)]["val_ttfa_med"], i))
            o = outs[best]["folds"][(f, b)]
            parts.append(o["test_sessions"])
            sel_log[f"{f}@{b:g}"] = {"cfg": outs[best]["cfg"], "threshold": o["threshold"], "val_det": o["val_det"],
                                     "val_fa": o["val_fa"], "val_ttfa_med": o["val_ttfa_med"]}
        ss = pd.concat(parts, ignore_index=True).sort_values("session_id").reset_index(drop=True)
        res[f"P2@{b:g}"] = summarize(ss)
        res[f"P2@{b:g}"]["fa_ci95"] = ci_rate(ss)
        sess[f"P2@{b:g}"] = ss
    # E1 의 P1 은 '설정 하나'가 없으므로 B0 설정(격자 첫째)의 P1 을 그대로 둔다 → Δ=0. 교환 관계 표 참고.
    sess["P1"] = outs[0]["P1_sessions"]
    res["P1"] = {**outs[0]["P1"], "fa_ci95": ci_rate(sess["P1"]), "note": "E1 은 설정 선택이 폴드·예산별 — P1 은 교환 관계 표"}
    res["selection"] = sel_log
    save_sessions(name, sess)
    # 교환 관계 표의 설정별 짝 CI(기술용, 다중 비교 보정 없음)
    sb = load_sessions("B0")["P1"]
    for row, o in zip(trade, outs):
        row["P1_delta_ci95"] = ci_delta(o["P1_sessions"], sb)
    pd.DataFrame(trade).to_csv(RROOT / f"{name.replace('+', '_')}_tradeoff.csv", index=False)
    res["elapsed_s"] = round(time.time() - t0, 1)
    return res


# ------------------------------------------------------------------ FA 진단
def diagnosis() -> dict:
    """B0 P2@5 (폴드별 VAL 임계값) 에서 FA 토큰 vs 안경 vs 그 밖 OTHER 의 집계 특성(토큰 값 없음)."""
    p = alert_params()
    dv, dt = load_scores("B0", "val"), load_scores("B0", "test")
    r = p2(dv, dt, dv["score"].to_numpy(float), dt["score"].to_numpy(float), p)
    thr = {f: r[5.0][1][f]["threshold"] for f in FOLDS}
    fa_keys = set()
    cand_keys = []
    for f in FOLDS:
        d = dt[(dt["fold"] == f).to_numpy()]
        s = d["score"].to_numpy(float)
        ev = events_at(d, s, thr[f], p) if np.isfinite(thr[f]) else EMPTY_EV()
        tt = token_table(d)
        fa_keys |= {(f, tt.loc[t, "session_id"], str(d.loc[d["tok"] == t, "src_key"].iloc[0]))
                    for t in set(ev["tok"]) if not tt.loc[t, "is_gl"]}
    cols = ["session_id", "src_key", "window_end", "y_class", "n_receivers_seen", "obs_gap_min_ms", "obs_gap_mean_ms",
            "pdu_frac_ADV_IND", "pdu_frac_ADV_NONCONN_IND", "pdu_frac_ADV_SCAN_IND", "pdu_frac_SCAN_RSP",
            "pdu_frac_EXT_ADV_CONN", "pdu_frac_EXT_ADV_NONCONN", "company_id_present_frac", "service_uuid_present_frac",
            "tx_power_present_frac", "rssi_max_rx", "hist_gap_cv", "hist_age_ms"]
    rows = []
    for f in FOLDS:
        w = pd.read_parquet(WROOT / "w10full" / f / "test.parquet", columns=cols)
        sc = pd.read_parquet(SROOT / "B0" / f"{f}_test.parquet", columns=["score"])["score"].to_numpy()
        w["score"] = sc
        w["fold"] = f
        key = list(zip([f] * len(w), w["session_id"].astype(str), w["src_key"].astype(str)))
        isfa = np.fromiter((k in fa_keys for k in key), bool, len(key))
        grp = np.where(w["y_class"].to_numpy() == GLASSES, "glasses", np.where(isfa, "fa_other", "other_non_fa"))
        w["group"] = grp
        w["bare"] = bare_mask(w)
        w["cand"] = sc >= thr[f]
        rows.append(w.drop(columns=["src_key"]).assign(tok=pd.factorize(w["session_id"].astype(str) + "\x00" +
                                                                         w["src_key"].astype(str))[0] + 10**7 * FOLDS.index(f)))
        del w
    W = pd.concat(rows, ignore_index=True)
    out = {"thresholds_p2_5": thr, "groups": {}}
    for gname, g in W.groupby("group"):
        life = g.groupby("tok")["window_end"].agg(lambda x: (x.max() - x.min()) / 1000.0)
        d = {"tokens": int(g["tok"].nunique()), "windows": int(len(g)),
             "lifetime_s_p50": float(life.median()), "lifetime_s_p90": float(life.quantile(0.9)),
             "bare_window_frac": float(g["bare"].mean()),
             "n_receivers_median": float(g["n_receivers_seen"].median()),
             "obs_gap_min_ms_p10_p50_p90": [float(g["obs_gap_min_ms"].quantile(q)) for q in (0.1, 0.5, 0.9)],
             "obs_gap_mean_ms_p50": float(g["obs_gap_mean_ms"].median()),
             "rssi_max_dbm_p10_p50_p90": [float(g["rssi_max_rx"].quantile(q)) for q in (0.1, 0.5, 0.9)],
             "hist_gap_cv_p50": float(g["hist_gap_cv"].median()),
             "pdu_mix_mean": {c.replace("pdu_frac_", ""): round(float(g[c].mean()), 4) for c in cols if c.startswith("pdu_frac_")},
             "company_present_mean": float(g["company_id_present_frac"].mean()),
             "uuid_present_mean": float(g["service_uuid_present_frac"].mean()),
             "txpower_present_mean": float(g["tx_power_present_frac"].mean()),
             "score_p50": float(g["score"].median())}
        if gname != "glasses":
            c = g[g["cand"]]
            d["candidate_windows"] = int(len(c))
            d["candidate_bare_frac"] = float(c["bare"].mean()) if len(c) else None
            d["candidate_n_receivers_median"] = float(c["n_receivers_seen"].median()) if len(c) else None
            d["candidate_obs_gap_min_ms_p50"] = float(c["obs_gap_min_ms"].median()) if len(c) else None
            d["candidate_age_s_p50"] = float(c["hist_age_ms"].median() / 1000) if len(c) else None
        out["groups"][gname] = d
    fa_tok = W[W["group"] == "fa_other"].groupby("tok").agg(sess=("session_id", "first"), fold=("fold", "first"))
    out["fa_tokens_per_fold"] = fa_tok["fold"].value_counts().to_dict()
    out["fa_tokens_sessions"] = int(fa_tok["sess"].nunique())
    out["p2_5_fa_events"] = int(r[5.0][0]["fa"].sum())
    return out


# ------------------------------------------------------------------ CLI
def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, float) and not np.isfinite(o):
        return str(o)
    return o


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["exp", "e1", "diag"])
    ap.add_argument("--exp", default="B0")
    ap.add_argument("--procs", type=int, default=6)
    a = ap.parse_args(argv)
    RROOT.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    if a.cmd == "exp":
        res = eval_exp(a.exp)
        if a.exp != "B0":
            res = add_deltas(res)
        name = a.exp
    elif a.cmd == "e1":
        res = add_deltas(run_e1(a.procs, a.exp))
        name = res["exp"]
    else:
        res = diagnosis()
        name = "diagnosis"
    res["analysis_wall_s"] = round(time.time() - t0, 1)
    (RROOT / f"{name}.json").write_text(json.dumps(_jsonable(res), ensure_ascii=False, indent=1, default=str),
                                        encoding="utf-8")
    print(json.dumps(_jsonable({k: v for k, v in res.items() if k in ("P1", "P2@1", "P2@5", "exp")}), ensure_ascii=False,
                     default=str)[:3000])


if __name__ == "__main__":
    sys.exit(main())
