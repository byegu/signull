"""지표 계산: data/processed/<EXP>/ → results/<EXP>/runs/<run_id>/ (+ results/<EXP>/latest/)

탐지(detection)와 기종 식별(classification)을 분리해 계산한다.
- 탐지: 양성+음성 시행, 정답 = 대상 기기 존재 여부. 혼동행렬, 정밀도, 재현율, F1, 오탐률(FPR).
- 탐지 지연: 탐지에 성공한 양성 시행에서 (결정 시각 - 대상 작동 시각 event_time_s), 초.
- 기종 식별(조건부): 실제 양성이고 탐지된 시행만. 정답 기종 vs 예측 기종.
- 종단간(open-set): 모든 평가 시행, 레이블 = 기종들 + 'none'.
대조(control) 시행은 수집 장비 정상 동작 확인용으로 지표에서 제외하고 관측 수만 보고한다.
"""

from __future__ import annotations

import shutil
import unicodedata
from collections import defaultdict
from pathlib import Path

from .common import (
    SYNTHETIC_BANNER,
    build_manifest,
    is_synthetic,
    read_csv,
    rel,
    results_dir,
    run_id,
    to_float,
    utc_now,
    write_csv,
    write_json,
)
from .datasets import OBS_FILE, TRIALS_FILE, check_subset_fresh, require_processed
from .detector import predict_trial
from .metrics import binary_counts, binary_metrics, confusion_matrix, latency_summary, multiclass_metrics
from .schema import NONE_LABEL, class_labels, modality_set_name
from .svg import grouped_bar_chart

DETECTION_COLUMNS = [
    "modality_set", "group_by", "group_value", "n_trials", "tp", "fp", "tn", "fn",
    "precision", "recall", "f1", "fpr", "specificity", "accuracy",
    "recall_ci95_low", "recall_ci95_high", "fpr_ci95_low", "fpr_ci95_high",
]
LATENCY_COLUMNS = ["modality_set", "group_by", "group_value", "n_positive", "n_detected",
                   "mean_s", "median_s", "p90_s", "min_s", "max_s"]
CLASS_COLUMNS = ["modality_set", "scope", "class", "support", "precision", "recall", "f1"]
PRED_COLUMNS = ["trial_id", "condition_id", "sample_type", "modality_set", "true_present", "true_label",
                "pred_present", "pred_label", "event_time_s", "decision_time_s", "latency_s",
                "n_obs_used", "n_matches_pred"]

DEFINITIONS = {
    "precision": {"formula": "TP / (TP + FP)", "unit": "비율(0–1)", "basis": "시행 단위, 양성+음성 시행"},
    "recall": {"formula": "TP / (TP + FN)", "unit": "비율(0–1)", "basis": "시행 단위, 양성 시행 (= 탐지율 detection_rate, TPR)"},
    "f1": {"formula": "2TP / (2TP + FP + FN)", "unit": "비율(0–1)", "basis": "시행 단위, 양성+음성 시행"},
    "fpr": {"formula": "FP / (FP + TN)", "unit": "비율(0–1)", "basis": "시행 단위, 음성 시행 (오탐률)"},
    "latency": {"formula": "decision_time_s - event_time_s", "unit": "초(s)",
                "basis": "탐지된 양성 시행(TP)만. 미탐지는 n_positive - n_detected 로 별도 표시"},
    "classification_accuracy": {"formula": "정답 기종 = 예측 기종 비율", "unit": "비율(0–1)",
                                "basis": "실제 양성이면서 탐지된 시행(조건부)"},
    "macro_f1": {"formula": "기종별 F1의 산술평균", "unit": "비율(0–1)",
                 "basis": "조건부: 기종 레이블만 / 종단간: 'none' 제외 기종 레이블"},
    "ci95": {"formula": "Wilson score interval", "unit": "비율(0–1)", "basis": "재현율·오탐률의 95% 신뢰구간"},
}


def _bool(v) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes")


def latest_dir(exp_id: str, subset: str | None = None) -> Path:
    return results_dir(exp_id) / (f"latest__{subset}" if subset else "latest")


def load_processed(exp_id: str, subset: str | None = None) -> tuple[list[dict], dict[str, list[dict]], Path]:
    d = require_processed(exp_id, subset)
    trials = read_csv(d / TRIALS_FILE)
    obs_by_trial: dict[str, list[dict]] = defaultdict(list)
    for o in read_csv(d / OBS_FILE):
        obs_by_trial[o["trial_id"]].append(o)
    for v in obs_by_trial.values():
        v.sort(key=lambda o: float(o["t_rel_s"]))
    return trials, obs_by_trial, d


def predict_all(cfg: dict, trials: list[dict], obs_by_trial: dict) -> list[dict]:
    preds = []
    for ms in cfg["evaluation"]["modality_sets"]:
        name = modality_set_name(ms)
        for t in trials:
            if t["sample_type"] == "control":
                continue
            p = predict_trial(obs_by_trial.get(t["trial_id"], []), t, cfg["detector"], ms)
            event = to_float(t.get("event_time_s"))
            true_present = _bool(t["true_present"])
            latency = None
            if true_present and p["pred_present"] and p["decision_time_s"] is not None and event is not None:
                latency = p["decision_time_s"] - event
            preds.append({
                **{k: t[k] for k in ("trial_id", "condition_id", "sample_type", "true_label")},
                "_trial": t,
                "modality_set": name,
                "true_present": true_present,
                "event_time_s": event,
                "latency_s": latency,
                **p,
            })
    return preds


def detection_rows(name: str, preds: list[dict], group_by: list[str]) -> list[dict]:
    rows = []
    groups = [("all", "all", preds)]
    for g in group_by:
        buckets = defaultdict(list)
        for p in preds:
            buckets[p["_trial"].get(g) or "n/a"].append(p)
        groups += [(g, val, buckets[val]) for val in sorted(buckets, key=_sort_key)]
    for g, val, ps in groups:
        m = binary_metrics(binary_counts([p["true_present"] for p in ps], [p["pred_present"] for p in ps]))
        rows.append({"modality_set": name, "group_by": g, "group_value": val, **m})
    return rows


def latency_rows(name: str, preds: list[dict], group_by: list[str]) -> list[dict]:
    pos = [p for p in preds if p["true_present"]]
    groups = [("all", "all", pos)]
    for g in group_by:
        buckets = defaultdict(list)
        for p in pos:
            buckets[p["_trial"].get(g) or "n/a"].append(p)
        groups += [(g, val, buckets[val]) for val in sorted(buckets, key=_sort_key)]
    rows = []
    for g, val, ps in groups:
        lat = [p["latency_s"] for p in ps if p["latency_s"] is not None]
        rows.append({"modality_set": name, "group_by": g, "group_value": val,
                     "n_positive": len(ps), **latency_summary(lat)})
    return rows


def _sort_key(v):
    f = to_float(v)
    return (0, f, "") if f is not None else (1, 0.0, str(v))


def classification(name: str, preds: list[dict], labels: list[str]) -> tuple[dict, dict]:
    detected_pos = [p for p in preds if p["true_present"] and p["pred_present"]]
    cond_labels = labels
    cond_m = confusion_matrix([p["true_label"] for p in detected_pos],
                              [p["pred_label"] for p in detected_pos], cond_labels)
    e2e_labels = labels + [NONE_LABEL]
    e2e_m = confusion_matrix([p["true_label"] for p in preds], [p["pred_label"] for p in preds], e2e_labels)
    return (
        {"labels": cond_labels, "matrix": cond_m, **multiclass_metrics(cond_m, cond_labels)},
        {"labels": e2e_labels, "matrix": e2e_m,
         **multiclass_metrics(e2e_m, e2e_labels, exclude_from_macro=(NONE_LABEL,))},
    )


def matrix_rows(m: dict) -> list[dict]:
    return [{"true\\pred": t, **m["matrix"][t]} for t in m["labels"]]


def fmt(v, digits=3) -> str:
    return "n/a" if v is None else f"{v:.{digits}f}" if isinstance(v, float) else str(v)


def _pad(s: str, width: int, right: bool = False) -> str:
    """한글(전각) 문자를 2칸으로 계산해 터미널 열을 맞춘다."""
    w = sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)
    fill = " " * max(0, width - w)
    return fill + s if right else s + fill


def print_summary(name: str, det: dict, lat: dict, cond: dict, e2e: dict) -> None:
    print(f"\n── 관측 방식: {name} ──")
    print(f"  {_pad('지표', 30)}{_pad('값', 10, True)}  {_pad('단위', 8)} 계산 기준")
    rows = [
        ("탐지 TP/FP/TN/FN", f"{det['tp']}/{det['fp']}/{det['tn']}/{det['fn']}", "시행 수", "양성+음성 시행"),
        ("탐지 정밀도(precision)", fmt(det["precision"]), "비율", DEFINITIONS["precision"]["formula"]),
        ("탐지 재현율(=탐지율)", fmt(det["recall"]), "비율",
         f"TP/(TP+FN), 95% CI [{fmt(det['recall_ci95_low'])}, {fmt(det['recall_ci95_high'])}]"),
        ("탐지 F1", fmt(det["f1"]), "비율", DEFINITIONS["f1"]["formula"]),
        ("오탐률(FPR)", fmt(det["fpr"]), "비율",
         f"FP/(FP+TN), 95% CI [{fmt(det['fpr_ci95_low'])}, {fmt(det['fpr_ci95_high'])}]"),
        ("탐지 지연 중앙값", fmt(lat["median_s"], 2), "초",
         f"TP {lat['n_detected']}/{lat['n_positive']} 양성 시행, 결정시각−작동시각"),
        ("탐지 지연 p90", fmt(lat["p90_s"], 2), "초", "위와 동일, 90번째 백분위(선형 보간)"),
        ("기종 식별 정확도(조건부)", fmt(cond["accuracy"]), "비율", f"탐지된 양성 시행 n={cond['n']}"),
        ("기종 식별 macro-F1(조건부)", fmt(cond["macro_f1"]), "비율", "기종별 F1 평균"),
        ("종단간 macro-F1(open-set)", fmt(e2e["macro_f1"]), "비율", f"전체 평가 시행 n={e2e['n']}, 'none' 제외 평균"),
    ]
    for label, val, unit, basis in rows:
        print(f"  {_pad(label, 30)}{_pad(val, 10, True)}  {_pad(unit, 8)} {basis}")


def run(cfg: dict, subset: str | None = None) -> dict:
    exp_id = cfg["experiment_id"]
    synthetic = is_synthetic(cfg)
    if synthetic:
        print(SYNTHETIC_BANNER)
    trials, obs_by_trial, src_dir = load_processed(exp_id, subset)
    if subset:
        print(f"입력: 부분집합 '{subset}' ({rel(src_dir)}/)")
        for w in check_subset_fresh(exp_id, subset):
            print(f"  ! {w}")
    labels = class_labels(cfg)
    group_by = cfg["evaluation"].get("group_by", [])
    preds = predict_all(cfg, trials, obs_by_trial)

    det_rows, lat_rows, class_rows, summary = [], [], [], {}
    matrices = {}
    for ms in cfg["evaluation"]["modality_sets"]:
        name = modality_set_name(ms)
        ps = [p for p in preds if p["modality_set"] == name]
        d = detection_rows(name, ps, group_by)
        lt = latency_rows(name, ps, group_by)
        cond, e2e = classification(name, ps, labels)
        det_rows += d
        lat_rows += lt
        for scope, m in (("conditional", cond), ("end_to_end", e2e)):
            for lb, pc in m["per_class"].items():
                class_rows.append({"modality_set": name, "scope": scope, "class": lb, **pc})
            matrices[f"confusion_{scope}_{name}.csv"] = matrix_rows(m)
        d0 = d[0]
        matrices[f"confusion_detection_{name}.csv"] = [
            {"true\\pred": "present", "present": d0["tp"], "absent": d0["fn"]},
            {"true\\pred": "absent", "present": d0["fp"], "absent": d0["tn"]},
        ]
        summary[name] = {"detection": d0, "latency": lt[0],
                         "classification_conditional": cond, "classification_end_to_end": e2e}
        print_summary(name, d0, lt[0], cond, e2e)

    controls = [{"trial_id": t["trial_id"], "condition_id": t["condition_id"],
                 "n_observations": len(obs_by_trial.get(t["trial_id"], []))}
                for t in trials if t["sample_type"] == "control"]
    for c in controls:
        if c["n_observations"] == 0:
            print(f"  ! 대조 시행 {c['trial_id']}: 관측값 0건 — 수집 장비 동작을 확인하세요")

    now = utc_now()
    rid = run_id(now)
    run_name = f"{rid}__{subset}" if subset else rid
    run_dir = results_dir(exp_id) / "runs" / run_name
    n = 1
    while run_dir.exists():  # 같은 초에 두 번 실행한 경우
        n += 1
        run_dir = results_dir(exp_id) / "runs" / f"{run_name}-{n}"
    outputs = [
        write_csv(run_dir / "detection_metrics.csv", det_rows, DETECTION_COLUMNS),
        write_csv(run_dir / "latency.csv", lat_rows, LATENCY_COLUMNS),
        write_csv(run_dir / "classification_metrics.csv", class_rows, CLASS_COLUMNS),
        write_csv(run_dir / "predictions.csv", preds, PRED_COLUMNS),
    ]
    for fname, rows in matrices.items():
        outputs.append(write_csv(run_dir / fname, rows, list(rows[0].keys())))
    names = list(summary)
    outputs.append(grouped_bar_chart(
        run_dir / "detection_summary.svg",
        title=f"{exp_id} 탐지 지표" + (f" · {subset}" if subset else ""),
        categories=["정밀도", "재현율(탐지율)", "F1", "오탐률(FPR)"],
        series=names,
        values=[[summary[n]["detection"][k] for k in ("precision", "recall", "f1", "fpr")] for n in names],
        unit="ratio", synthetic=synthetic, footer="시행 단위 · 원본 수치: detection_metrics.csv"))

    manifest = build_manifest("metrics", cfg, now, {
        "trials_labeled": src_dir / TRIALS_FILE,
        "observations_clean": src_dir / OBS_FILE,
    }, outputs)
    manifest["run_id"] = run_dir.name  # 부분집합 실행은 <시각>__<SUBSET>
    manifest["subset"] = subset
    metrics_doc = {
        "notice": SYNTHETIC_BANNER if synthetic else None,
        "experiment_id": exp_id,
        "data_status": cfg["data_status"],
        "run_id": run_dir.name,
        "subset": subset,
        "executed_at_utc": now.isoformat(),
        "detector": {k: v for k, v in cfg["detector"].items() if k != "signatures"},
        "definitions": DEFINITIONS,
        "summary": summary,
        "control_trials": controls,
        "manifest": "run_manifest.json",
    }
    outputs.append(write_json(run_dir / "metrics.json", metrics_doc))
    write_json(run_dir / "run_manifest.json", manifest)

    latest = latest_dir(exp_id, subset)
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(run_dir, latest)
    print(f"\n결과 저장: {rel(run_dir)}/ (최신본 복사: {rel(latest)}/)")
    return metrics_doc

