"""지표 계산 순수 함수. 분모가 0이면 None(보고 시 'n/a')을 반환한다."""

from __future__ import annotations

import math


def safe_div(a: float, b: float):
    return a / b if b else None


def wilson_interval(k: int, n: int, z: float = 1.96):
    """이항 비율의 Wilson 95% 신뢰구간. 시행 수가 적을 때 정규근사보다 안정적."""
    if n == 0:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def binary_counts(y_true: list[bool], y_pred: list[bool]) -> dict:
    c = {"tp": 0, "fp": 0, "tn": 0, "fn": 0}
    for t, p in zip(y_true, y_pred, strict=True):
        c["tp" if t and p else "fn" if t else "fp" if p else "tn"] += 1
    return c


def binary_metrics(c: dict) -> dict:
    tp, fp, tn, fn = c["tp"], c["fp"], c["tn"], c["fn"]
    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    f1 = safe_div(2 * tp, 2 * tp + fp + fn)
    fpr = safe_div(fp, fp + tn)
    rec_lo, rec_hi = wilson_interval(tp, tp + fn)
    fpr_lo, fpr_hi = wilson_interval(fp, fp + tn)
    return {
        **c,
        "n_trials": tp + fp + tn + fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "fpr": fpr,
        "specificity": safe_div(tn, tn + fp),
        "accuracy": safe_div(tp + tn, tp + fp + tn + fn),
        "recall_ci95_low": rec_lo,
        "recall_ci95_high": rec_hi,
        "fpr_ci95_low": fpr_lo,
        "fpr_ci95_high": fpr_hi,
    }


def confusion_matrix(y_true: list[str], y_pred: list[str], labels: list[str]) -> dict:
    m = {t: {p: 0 for p in labels} for t in labels}
    for t, p in zip(y_true, y_pred, strict=True):
        m[t][p] += 1
    return m


def multiclass_metrics(matrix: dict, labels: list[str], exclude_from_macro: tuple = ()) -> dict:
    per_class = {}
    for lb in labels:
        tp = matrix[lb][lb]
        fp = sum(matrix[t][lb] for t in labels if t != lb)
        fn = sum(matrix[lb][p] for p in labels if p != lb)
        per_class[lb] = {
            "support": tp + fn,
            "precision": safe_div(tp, tp + fp),
            "recall": safe_div(tp, tp + fn),
            "f1": safe_div(2 * tp, 2 * tp + fp + fn),
        }
    total = sum(sum(row.values()) for row in matrix.values())
    correct = sum(matrix[lb][lb] for lb in labels)
    macro_labels = [lb for lb in labels if lb not in exclude_from_macro and per_class[lb]["support"] > 0]
    f1s = [per_class[lb]["f1"] or 0.0 for lb in macro_labels]
    return {
        "n": total,
        "accuracy": safe_div(correct, total),
        "macro_f1": safe_div(sum(f1s), len(f1s)),
        "macro_over": macro_labels,
        "per_class": per_class,
    }


def quantile(sorted_vals: list[float], q: float):
    """선형 보간 분위수 (numpy 기본값과 동일한 방식)."""
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def latency_summary(values: list[float]) -> dict:
    v = sorted(values)
    return {
        "n_detected": len(v),
        "mean_s": safe_div(sum(v), len(v)),
        "median_s": quantile(v, 0.5),
        "p90_s": quantile(v, 0.9),
        "min_s": v[0] if v else None,
        "max_s": v[-1] if v else None,
    }
