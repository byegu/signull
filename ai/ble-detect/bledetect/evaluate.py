"""공통 평가(모든 모델 같은 코드). docs/CONTRACT.md §10. 우승 모델을 선언하지 않는다.

층위:
1) 창(window): 클래스별 정밀도·재현율·F1, 혼동행렬(ABSTAIN 열 포함), 기권율, 기권 제외 지표.
   겹치는 창은 독립이 아니다 → 아래 토큰·경보 층위와 세션 단위 부트스트랩 신뢰구간을 함께 본다.
2) 토큰(src): (세션, src_key) 하나 = 표본 하나. any-window / alert 기준.
3) 경보 사건: OTHER 토큰의 오경보 사건 수 / 기록 시간(h) = false_alarm_events_per_hour_other_tokens.
   진짜 '안경 없는' 세션은 문서화된 것이 없어 안경 부재 오경보율은 N/A.
   안경 토큰: 세션별 첫 경보까지 시간(첫 창 끝 기준), 놓친 세션 수와 검열(censoring) 시각, device_state 별 탐지.
4) 임계값 훑기: raw_score 임계값 → 창 재현율, 세션 탐지율, 오경보/h. 같은 오경보 예산에서 비교하기 위함.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .alert import AlertParams, run_alerts
from .schema import ABSTAIN, GLASSES, OTHER


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if (tp + fp) else float("nan")
    r = tp / (tp + fn) if (tp + fn) else float("nan")
    f = 2 * p * r / (p + r) if (p == p and r == r and (p + r)) else float("nan")
    return p, r, f


def _q(x, q):
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    return float(np.quantile(x, q)) if len(x) else None


def window_metrics(y: np.ndarray, pred: np.ndarray) -> dict:
    """y ∈ {GLASSES, OTHER}, pred ∈ {GLASSES, OTHER, ABSTAIN}."""
    out = {"n": int(len(y)), "abstain_rate": float((pred == ABSTAIN).mean()) if len(y) else float("nan")}
    cm = {}
    for yt in (GLASSES, OTHER):
        cm[yt] = {pc: int(((y == yt) & (pred == pc)).sum()) for pc in (GLASSES, OTHER, ABSTAIN)}
    out["confusion"] = cm
    na = pred != ABSTAIN
    for c in (GLASSES, OTHER):
        tp = int(((pred == c) & (y == c) & na).sum())
        fp = int(((pred == c) & (y != c) & na).sum())
        fn_na = int(((pred != c) & (y == c) & na).sum())
        fn_all = int(((pred != c) & (y == c)).sum())  # 기권을 놓침으로 칠 때
        p, r, f = _prf(tp, fp, fn_na)
        _, r_all, f_all = _prf(tp, fp, fn_all)
        out[c] = {"precision": p, "recall_non_abstained": r, "f1_non_abstained": f,
                  "recall_abstain_as_miss": r_all, "f1_abstain_as_miss": f_all, "support": int((y == c).sum())}
    return out


def _session_counts(df: pd.DataFrame, pred_col: str) -> pd.DataFrame:
    y = df["y_class"].to_numpy()
    p = df[pred_col].to_numpy()
    g = pd.DataFrame({"session_id": df["session_id"].to_numpy(),
                      "tp": (p == GLASSES) & (y == GLASSES), "fp": (p == GLASSES) & (y == OTHER),
                      "fn": (p != GLASSES) & (y == GLASSES)})
    return g.groupby("session_id")[["tp", "fp", "fn"]].sum()


def alert_metrics(df: pd.DataFrame, events: pd.DataFrame, durations_h: dict[str, float]) -> dict:
    """df: 창 표(session_id, src_key, window_end, y_class, device_state, alert_active)."""
    hours = float(sum(durations_h.values()))
    tok = df.groupby(["session_id", "src_key"])["y_class"].first()
    ev = events.merge(tok.rename("y_class").reset_index(), on=["session_id", "src_key"], how="left")
    fa = ev[ev["y_class"] == OTHER]
    out = {"recording_hours": hours, "n_events_total": int(len(ev)),
           "false_alarm_events_other_tokens": int(len(fa)),
           "false_alarm_events_per_hour_other_tokens": (len(fa) / hours) if hours else None,
           "false_alarm_tokens_other": int(fa.groupby(["session_id", "src_key"]).ngroups) if len(fa) else 0,
           "n_other_tokens": int((tok == OTHER).sum()),
           "false_alarm_per_hour_glasses_absent_sessions": "N/A (안경 부재가 문서화된 세션 없음)"}
    # 안경 토큰: 세션별
    gl = df[df["y_class"] == GLASSES]
    rows = []
    for (sid, sk), g in gl.groupby(["session_id", "src_key"]):
        first_end = int(g["window_end"].min())
        last_end = int(g["window_end"].max())
        e = ev[(ev["session_id"] == sid) & (ev["src_key"] == sk)]
        if len(e):
            t = int(e["start_ms"].min())
            rows.append({"session_id": sid, "detected": True, "ttfa_s": (t - first_end) / 1000.0,
                         "censor_s": None})
        else:
            rows.append({"session_id": sid, "detected": False, "ttfa_s": None,
                         "censor_s": (last_end - first_end) / 1000.0})
    gt = pd.DataFrame(rows)
    if len(gt):
        det = gt[gt["detected"]]
        out.update({"glasses_sessions": int(len(gt)), "glasses_sessions_detected": int(len(det)),
                    "glasses_session_detection_rate": float(len(det) / len(gt)),
                    "ttfa_s_successes": {"n": int(len(det)), "p50": _q(det["ttfa_s"], 0.5), "p90": _q(det["ttfa_s"], 0.9),
                                         "max": _q(det["ttfa_s"], 1.0)},
                    "misses": {"n": int((~gt["detected"]).sum()),
                               "censor_s_list": [float(x) for x in gt.loc[~gt["detected"], "censor_s"]]},
                    "ttfa_reference": "안경 토큰의 첫 창 끝(첫 관측 후 ≤ hop) 기준"})
    # device_state 별
    by = {}
    for ds, g in gl.assign(device_state=gl["device_state"].fillna("null")).groupby("device_state"):
        by[ds] = {"windows": int(len(g)), "window_recall": float((g["pred_class"] == GLASSES).mean()),
                  "alert_active_frac": float(g["alert_active"].mean()), "sessions": int(g["session_id"].nunique())}
    out["by_device_state"] = by
    return out


def bootstrap(df: pd.DataFrame, events: pd.DataFrame, durations_h: dict, iters: int, seed: int, pred_col="pred_class") -> dict:
    """세션 단위 재표집 95% CI: 창 GLASSES 정밀도·재현율·F1, 오경보/h."""
    sc = _session_counts(df, pred_col)
    tok = df.groupby(["session_id", "src_key"])["y_class"].first().rename("y_class").reset_index()
    ev = events.merge(tok, on=["session_id", "src_key"], how="left")
    fa = ev[ev["y_class"] == OTHER].groupby("session_id").size()
    sids = sorted(sc.index)
    if not sids:
        return {}
    fa_v = np.array([fa.get(s, 0) for s in sids], float)
    hr_v = np.array([durations_h.get(s, 0.0) for s in sids], float)
    tp, fp, fn = (sc.loc[sids, c].to_numpy(float) for c in ("tp", "fp", "fn"))
    rng = np.random.default_rng(seed)
    res = {"precision": [], "recall": [], "f1": [], "fa_per_h": []}
    for _ in range(iters):
        i = rng.integers(0, len(sids), len(sids))
        p, r, f = _prf(tp[i].sum(), fp[i].sum(), fn[i].sum())
        res["precision"].append(p)
        res["recall"].append(r)
        res["f1"].append(f)
        h = hr_v[i].sum()
        res["fa_per_h"].append(fa_v[i].sum() / h if h else np.nan)
    return {k: {"lo95": _q(v, 0.025), "hi95": _q(v, 0.975)} for k, v in res.items()} | \
        {"unit": "session", "n_sessions": len(sids), "iters": iters,
         "note": "세션 수가 적으면 구간이 넓고 불안정 — 해석 주의"}


def sweep_thresholds(scores: np.ndarray, y: np.ndarray, max_unique: int = 256) -> np.ndarray:
    """꼬리 중심 임계값 후보.

    - 이산 점수(고유값 ≤ max_unique): 고유값 전부.
    - 연속 점수: 안경(양성) 점수 분위수 41개 ∪ OTHER 점수 상단 꼬리 분위수 1−10^−k(k=0.3…7, 30개)
      ∪ [0,1] 점수면 로짓 격자 sigmoid(−8…16, 49개). 포화된 softmax/확률(0.9999…) 구간을 촘촘히 본다.
    """
    s = scores[np.isfinite(scores)]
    if len(s) == 0:
        return np.zeros(0)
    u = np.unique(s)
    if len(u) <= max_unique:
        return u
    cand = [np.quantile(s, [0.0, 1.0])]
    pos = scores[(y == GLASSES) & np.isfinite(scores)]
    neg = scores[(y != GLASSES) & np.isfinite(scores)]
    if len(pos):
        cand.append(np.quantile(pos, np.linspace(0, 1, 41)))
    if len(neg):
        cand.append(np.quantile(neg, 1 - np.logspace(-7, -0.3, 30)))
    if s.min() >= 0 and s.max() <= 1:
        cand.append(1 / (1 + np.exp(-np.linspace(-8, 16, 49))))
    return np.unique(np.concatenate(cand))


def threshold_sweep(df: pd.DataFrame, p: AlertParams, durations_h: dict, points: int | None = None,
                    respect_abstain: bool = True, thresholds: np.ndarray | None = None) -> pd.DataFrame:
    """raw_score 임계값 훑기. 같은 오경보 예산 비교용.

    respect_abstain=True: 모델이 기권한 창은 계속 ABSTAIN(모델 자체 보고서).
    respect_abstain=False: 모든 유한 점수 창을 임계값으로 다시 나눈다(공정 비교 — 기권 띠는 모델 자체 임계값에 묶여 있으므로).
    points 는 이전 버전 호환용(무시). 후보는 sweep_thresholds().
    """
    sc = df["raw_score"].to_numpy(float)
    ok = np.isfinite(sc)
    if respect_abstain:
        ok &= ~df["abstained"].to_numpy(bool)
    if ok.sum() == 0:
        return pd.DataFrame()
    y = df["y_class"].to_numpy()
    qs = sweep_thresholds(np.where(ok, sc, np.nan), y) if thresholds is None else np.asarray(thresholds, float)
    hours = float(sum(durations_h.values()))
    tok_y = df.groupby(["session_id", "src_key"])["y_class"].first()
    n_gl_tok = int((tok_y == GLASSES).sum())
    sess = df["session_id"].to_numpy()
    srck = df["src_key"].to_numpy()
    rows = []
    for thr in qs:
        cand = ok & (sc >= thr)
        pred = np.where(~ok, ABSTAIN, np.where(cand, GLASSES, OTHER))
        # 후보 수가 k 미만인 토큰은 경보가 날 수 없다 → 경보 계산에서 뺀다(결과 동일, 속도용)
        cnt = pd.Series(cand).groupby([sess, srck]).transform("sum").to_numpy()
        m = cnt >= p.k
        sub = df.loc[m, ["session_id", "src_key", "window_end"]].assign(pc=pred[m])
        _, ev = run_alerts(sub, p, pred_col="pc")
        ev = ev.merge(tok_y.rename("y_class").reset_index(), on=["session_id", "src_key"], how="left")
        tp = int((cand & (y == GLASSES)).sum())
        fp = int((cand & (y == OTHER)).sum())
        fn = int(((~cand) & (y == GLASSES)).sum())
        prec, rec, _ = _prf(tp, fp, fn)
        det = ev[ev["y_class"] == GLASSES].groupby(["session_id", "src_key"]).ngroups if len(ev) else 0
        nfa = int((ev["y_class"] == OTHER).sum()) if len(ev) else 0
        rows.append({"threshold": float(thr), "window_recall_glasses": rec, "window_precision_glasses": prec,
                     "glasses_token_detection_rate": det / n_gl_tok if n_gl_tok else np.nan,
                     "glasses_tokens_detected": det, "false_alarm_events_other_tokens": nfa,
                     "false_alarm_events_per_hour_other_tokens": nfa / hours if hours else np.nan})
    return pd.DataFrame(rows)


def evaluate(df: pd.DataFrame, durations_h: dict, cfg: dict, meta: dict) -> tuple[dict, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """df: 예측 + 정답이 합쳐진 창 표. 반환 (metrics, 창 표(alert_active 포함), 사건 표, 훑기 표)."""
    p = AlertParams.from_cfg(cfg["alert"], cfg["window"]["hop_s"])
    active, events = run_alerts(df, p)
    df = df.assign(alert_active=active)
    y = df["y_class"].to_numpy()
    pred = df["pred_class"].to_numpy()
    m = {"meta": meta, "alert_params": p.__dict__, "window": window_metrics(y, pred)}
    # 토큰 층위
    tok = df.assign(c=(pred == GLASSES)).groupby(["session_id", "src_key"]).agg(y=("y_class", "first"), any_c=("c", "max"))
    ev_tok = set(zip(events["session_id"], events["src_key"]))
    tok["alert"] = [k in ev_tok for k in tok.index]
    srcm = {}
    for basis in ("any_c", "alert"):
        tp = int((tok[basis] & (tok["y"] == GLASSES)).sum())
        fp = int((tok[basis] & (tok["y"] == OTHER)).sum())
        fn = int((~tok[basis] & (tok["y"] == GLASSES)).sum())
        pr, rc, f1 = _prf(tp, fp, fn)
        srcm["any_window" if basis == "any_c" else "alert"] = {"tp": tp, "fp": fp, "fn": fn, "precision": pr,
                                                               "recall": rc, "f1": f1}
    srcm["n_tokens"] = int(len(tok))
    srcm["n_glasses_tokens"] = int((tok["y"] == GLASSES).sum())
    m["src_level"] = srcm
    m["alert"] = alert_metrics(df, events, durations_h)
    e = cfg["evaluate"]
    m["bootstrap_ci"] = bootstrap(df, events, durations_h, int(e["bootstrap_iters"]), int(e["bootstrap_seed"]))
    sweep = threshold_sweep(df, p, durations_h, int(e["sweep_points"]))
    lat = df["infer_ms"].to_numpy(float)
    m["latency_ms_per_window"] = {"p50": _q(lat, 0.5), "p95": _q(lat, 0.95), "mean": float(np.mean(lat)) if len(lat) else None}
    return m, df, events, sweep


def report_md(m: dict, sweep: pd.DataFrame) -> str:
    meta = m["meta"]
    L = []
    title = f"# 평가: {meta['model_id']} ({meta['split']}/{meta['subset']})"
    L.append(title)
    if meta.get("data_status") != "real":
        L.append(f"\n> **⚠ data_status={meta.get('data_status')} — 합성/비실측 데이터. 성능 주장 금지.**")
    if meta.get("uses_label_source"):
        L.append("\n> **CIRCULAR — 이 탐지기는 정답 근거 필드(name_pattern_id)를 읽는다. 아래 수치는 정답을 만든 규칙과 순환이며 "
                 "일반화 성능이 아니다.**")
    w = m["window"]
    L.append(f"\n- data_version `{meta['data_version'][:16]}…`, 창 {w['n']:,}, 기권율 {w['abstain_rate']:.4f}")
    g = w[GLASSES]
    L.append(f"- 창 GLASSES: 정밀도 {g['precision']:.4f}, 재현율(기권 제외) {g['recall_non_abstained']:.4f}, "
             f"F1 {g['f1_non_abstained']:.4f}, 재현율(기권=놓침) {g['recall_abstain_as_miss']:.4f}, 지지 {g['support']:,}")
    s = m["src_level"]
    L.append(f"- 토큰 층위(경보 기준): 정밀도 {s['alert']['precision']}, 재현율 {s['alert']['recall']} "
             f"(토큰 {s['n_tokens']:,}, 안경 {s['n_glasses_tokens']})")
    a = m["alert"]
    L.append(f"- false_alarm_events_per_hour_other_tokens = {a['false_alarm_events_per_hour_other_tokens']} "
             f"(사건 {a['false_alarm_events_other_tokens']}, 기록 {a['recording_hours']:.2f} h). 안경 부재 세션 오경보: N/A")
    if "glasses_sessions" in a:
        L.append(f"- 안경 세션 탐지 {a['glasses_sessions_detected']}/{a['glasses_sessions']}, TTFA(성공만) p50 "
                 f"{a['ttfa_s_successes']['p50']} s, 놓침 {a['misses']['n']} (검열 시각 s: {a['misses']['censor_s_list']})")
    L.append(f"- 지연(창당) p50 {m['latency_ms_per_window']['p50']} ms, p95 {m['latency_ms_per_window']['p95']} ms; "
             f"최대 RSS {meta.get('peak_rss_mb')} MB; 모델 크기 {meta.get('describe', {}).get('model_size_bytes')} B")
    L.append(f"- 세션 부트스트랩 95% CI: {m['bootstrap_ci']}")
    L.append("\n## device_state 별(안경 창)\n\n| device_state | 창 | 창 재현율 | 경보 활성 비율 | 세션 |\n|---|---|---|---|---|")
    for k, v in a.get("by_device_state", {}).items():
        L.append(f"| {k} | {v['windows']} | {v['window_recall']:.3f} | {v['alert_active_frac']:.3f} | {v['sessions']} |")
    if len(sweep):
        L.append("\n## 임계값 훑기\n\n" + md_table(sweep))
    L.append("\n겹치는 창은 독립 표본이 아니다. 우승 모델을 선언하지 않는다. 단일 안경 1대·단일 모델 데이터.")
    return "\n".join(L) + "\n"


def md_table(df: pd.DataFrame, floatfmt: str = "{:.4g}") -> str:
    """tabulate 없이 마크다운 표."""
    cols = list(df.columns)
    out = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for r in df.itertuples(index=False):
        out.append("| " + " | ".join(floatfmt.format(v) if isinstance(v, float) else str(v) for v in r) + " |")
    return "\n".join(out)
