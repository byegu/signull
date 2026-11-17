"""모델 비교: runs/compare/<stamp>/compare.md, fair_compare.csv, own_threshold.csv, budget_resources.csv, val_sweep_<model>.csv.

1) 공정 비교: 오경보 예산 B(0.5, 1, 2, 5, 10, 20 /h)마다 모델별 임계값을 **VAL 예측에서만** 고른다
   (예산 이하 중 안경 토큰 탐지율 최대 → 창 재현율 → 높은 임계값). 그 임계값을 TEST 에 적용한다.
   모델 자체 기권 띠는 자기 임계값에 묶여 있으므로 무시하고 유한 점수 창 전부를 다시 판정한다.
2) 각자 임계값 결과(모델 담당 기준) — 기준이 달라 직접 비교 불가.
3) 탐색 예산(시도 수·벽시계), 파라미터 수, 크기, 단독 지연.
필요: 각 모델 runs/<model>/LATEST 의 eval/<split>_val, eval/<split>_test (evaluate --subset val|test). 우승 선언 없음.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .evaluate import md_table
from .manifest import read_json, run_stamp, write_json
from .runner import latest_run
from .schema import GLASSES

BUDGETS = (0.5, 1.0, 2.0, 5.0, 10.0, 20.0)


def _durations(cfg, sids) -> dict:
    sess = pd.read_parquet(Path(cfg["paths"]["data_dir"]) / "labels" / "sessions.parquet").set_index("session_id")
    return {s: float(sess.loc[s, "duration_ms"]) / 3.6e6 for s in sids}


def _load_preds(ed: Path, mid: str) -> pd.DataFrame:
    cols = ["session_id", "src_key", "window_end", "raw_score", "abstained", "pred_class", "y_class", "device_state",
            "infer_ms"]
    return pd.read_parquet(ed / f"predictions_{mid}.parquet", columns=cols)


def _choose(sweep: pd.DataFrame, budget: float) -> dict | None:
    ok = sweep[sweep["false_alarm_events_per_hour_other_tokens"] <= budget + 1e-12]
    if not len(ok):
        return None
    best = ok.sort_values(["glasses_token_detection_rate", "window_recall_glasses", "threshold"],
                          ascending=[False, False, False]).iloc[0]
    return best.to_dict()


def fair_rows(cfg: dict, mid: str, val: pd.DataFrame, test: pd.DataFrame) -> tuple[list[dict], pd.DataFrame]:
    """VAL 에서만 예산별 임계값을 고르고 TEST 에 적용한다(모델 자체 기권 띠는 무시, 유한 점수 전부 재판정)."""
    from .alert import AlertParams, run_alerts
    from .evaluate import alert_metrics, bootstrap, threshold_sweep, window_metrics
    p = AlertParams.from_cfg(cfg["alert"], cfg["window"]["hop_s"])
    dv = _durations(cfg, val["session_id"].unique())
    dt = _durations(cfg, test["session_id"].unique())
    sw = threshold_sweep(val, p, dv, respect_abstain=False)
    sw = pd.concat([sw, pd.DataFrame([{"threshold": float("inf"), "window_recall_glasses": 0.0,
                                       "window_precision_glasses": float("nan"), "glasses_token_detection_rate": 0.0,
                                       "glasses_tokens_detected": 0, "false_alarm_events_other_tokens": 0,
                                       "false_alarm_events_per_hour_other_tokens": 0.0}])], ignore_index=True)
    rows = []
    sc = test["raw_score"].to_numpy(float)
    fin = np.isfinite(sc)
    for b in BUDGETS:
        ch = _choose(sw, b)
        thr = ch["threshold"]
        pred = np.where(~fin, "ABSTAIN", np.where(sc >= thr, GLASSES, "OTHER"))
        df = test.assign(pred_class=pred)
        act, ev = run_alerts(df, p)
        df = df.assign(alert_active=act)
        am = alert_metrics(df, ev, dt)
        wm = window_metrics(df["y_class"].to_numpy(), pred)
        ci = bootstrap(df, ev, dt, int(cfg["evaluate"]["bootstrap_iters"]), int(cfg["evaluate"]["bootstrap_seed"]))
        g = wm[GLASSES]
        rows.append({
            "model_id": mid, "budget_fa_per_h": b, "threshold_from_val": thr,
            "val_fa_per_h": ch["false_alarm_events_per_hour_other_tokens"],
            "val_glasses_detected": f"{int(ch['glasses_tokens_detected'])}/{int((val.groupby(['session_id','src_key'])['y_class'].first() == GLASSES).sum())}",
            "test_detected": f"{am.get('glasses_sessions_detected', 0)}/{am.get('glasses_sessions', 0)}",
            "test_fa_per_h": am["false_alarm_events_per_hour_other_tokens"],
            "test_fa_ci95": f"[{_f(ci.get('fa_per_h', {}).get('lo95'))}, {_f(ci.get('fa_per_h', {}).get('hi95'))}]",
            "test_fa_events": am["false_alarm_events_other_tokens"],
            "ttfa_p50_s": (am.get("ttfa_s_successes") or {}).get("p50"),
            "ttfa_p90_s": (am.get("ttfa_s_successes") or {}).get("p90"),
            "missed": (am.get("misses") or {}).get("n"),
            "missed_obs_len_s": ";".join(f"{x:.0f}" for x in (am.get("misses") or {}).get("censor_s_list", [])),
            "win_precision": g["precision"], "win_recall": g["recall_non_abstained"], "win_f1": g["f1_non_abstained"],
            "abstain_rate": wm["abstain_rate"],
        })
    return rows, sw


def _f(x):
    return "na" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.2f}"


def _budget_row(rd: Path, mid: str, m: dict) -> dict:
    rm = read_json(rd / "run_manifest.json")
    bud = (rm.get("fit_report") or {}).get("budget") or {}
    tries = next((bud[k] for k in ("n_trials", "n_configs_tried", "n_configs", "n_candidates") if k in bud), None)
    meta = m["meta"]
    return {"model_id": mid, "circular": "CIRCULAR" if meta.get("uses_label_source") else "",
            "search_tries": tries, "search_wall_s": bud.get("wall_s"), "fit_s": rm.get("fit_s"),
            "lock_wait_s": rm.get("lock_wait_s"), "train_peak_rss_mb": rm.get("peak_rss_mb"),
            "param_count": meta.get("describe", {}).get("param_count"),
            "model_size_bytes": meta.get("describe", {}).get("model_size_bytes"),
            "latency_p50_ms_per_window": m["latency_ms_per_window"]["p50"],
            "latency_p95_ms_per_window": m["latency_ms_per_window"]["p95"],
            "batch_p95_ms": meta.get("batch_latency_ms", {}).get("p95"), "batch_size": meta.get("batch_size"),
            "eval_peak_rss_mb": meta.get("peak_rss_mb")}


def run_compare(cfg: dict, models: list[str], split: str, subset: str = "test") -> Path:
    """(1) 공정 비교: 오경보 예산별 임계값을 VAL 에서만 골라 TEST 에 적용, (2) 각자 임계값 결과, (3) 탐색 예산·자원."""
    own, fair, budget, missing, sweeps = [], [], [], [], {}
    statuses = set()
    val_hours = None
    for mdl in models:
        try:
            rd = latest_run(cfg, mdl, split)
        except FileNotFoundError:
            missing.append(mdl)
            continue
        et, ev_ = rd / "eval" / f"{split}_{subset}", rd / "eval" / f"{split}_val"
        if not (et / "metrics.json").exists():
            missing.append(mdl)
            continue
        m = read_json(et / "metrics.json")
        meta = m["meta"]
        mid = meta["model_id"]
        statuses.add(meta.get("data_status"))
        w, a, s = m["window"], m["alert"], m["src_level"]
        own.append({
            "model_id": mid, "circular": "CIRCULAR" if meta.get("uses_label_source") else "",
            "score_type": meta.get("describe", {}).get("score_type"),
            "win_precision": w[GLASSES]["precision"], "win_recall": w[GLASSES]["recall_non_abstained"],
            "win_f1": w[GLASSES]["f1_non_abstained"], "abstain_rate": w["abstain_rate"],
            "test_fa_per_h": a["false_alarm_events_per_hour_other_tokens"],
            "test_detected": f"{a.get('glasses_sessions_detected')}/{a.get('glasses_sessions')}",
            "ttfa_p50_s": (a.get("ttfa_s_successes") or {}).get("p50"), "missed": (a.get("misses") or {}).get("n"),
        })
        budget.append(_budget_row(rd, mid, m))
        if (ev_ / f"predictions_{mid}.parquet").exists():
            val = _load_preds(ev_, mid)
            test = _load_preds(et, mid)
            if val_hours is None:
                val_hours = sum(_durations(cfg, val["session_id"].unique()).values())
            rows, sw = fair_rows(cfg, mid, val, test)
            for r in rows:
                r["circular"] = "CIRCULAR" if meta.get("uses_label_source") else ""
            fair += rows
            sweeps[mid] = sw
        else:
            missing.append(f"{mdl}(val 예측 없음 → evaluate --subset val)")
    if len(statuses) > 1:
        raise SystemExit(f"data_status 가 섞인 결과는 비교하지 않습니다: {statuses}")
    out = Path(cfg["paths"]["runs_dir"]) / "compare" / run_stamp()
    out.mkdir(parents=True, exist_ok=True)
    fdf, odf, bdf = pd.DataFrame(fair), pd.DataFrame(own), pd.DataFrame(budget)
    fdf.to_csv(out / "fair_compare.csv", index=False)
    odf.to_csv(out / "own_threshold.csv", index=False)
    bdf.to_csv(out / "budget_resources.csv", index=False)
    for mid, sw in sweeps.items():
        sw.to_csv(out / f"val_sweep_{mid}.csv", index=False)
    L = [f"# 모델 비교 ({split}, 임계값=VAL, 적용=TEST)", ""]
    if statuses and statuses != {"real"}:
        L.append(f"> **⚠ data_status={statuses} — 실측이 아님. 성능 주장 금지.**\n")
    L.append("우승 모델을 선언하지 않는다. CIRCULAR = 정답 근거(name_pattern_id)를 읽는 탐지기 — 수치가 순환적이라 다른 모델과 같은 줄에서 비교하지 않는다. "
             "창은 겹쳐 독립이 아니며 세션 수(test 5)가 적어 CI 가 넓다.")
    if val_hours:
        L.append(f"\nVAL 기록 {val_hours:.2f} h → 오경보 1건 = {1 / val_hours:.2f}/h. 예산 < {1 / val_hours:.2f}/h 는 VAL 에서 사실상 '오경보 0건' 조건이다.")
    if missing:
        L.append(f"\n결과 없음: {missing}")
    if len(fdf):
        for circ, title in (("", "## 1. 공정 비교 — 오경보 예산별(VAL 선택 → TEST 적용)"),
                            ("CIRCULAR", "## 1b. CIRCULAR(참고용, 비교 대상 아님)")):
            sub = fdf[fdf["circular"] == circ].drop(columns=["circular"])
            if len(sub):
                L += ["", title, "", "기권은 점수가 없는 창만(모델 자체 기권 띠는 무시하고 유한 점수 전부 재판정). "
                      "missed_obs_len_s = 놓친 세션의 안경 첫 창~마지막 창 길이(검열 시각).", "",
                      md_table(sub.sort_values(["budget_fa_per_h", "model_id"]))]
    if len(odf):
        L += ["", "## 2. 각자 임계값(모델 담당 기준이 서로 달라 직접 비교 불가)", "", md_table(odf)]
    if len(bdf):
        L += ["", "## 3. 탐색 예산·크기·지연(모델 단독, 오프라인 배치)", "",
              "동시 실행 지연은 replay stream_stats.json(RESULTS.md).", "", md_table(bdf)]
    (out / "compare.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    write_json(out / "compare_manifest.json", {"models": models, "missing": missing, "split": split, "subset": subset,
                                               "budgets": list(BUDGETS), "val_hours": val_hours})
    print(f"[compare] {len(own)} 모델 → {out}")
    return out
