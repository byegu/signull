"""저장된 지표 결과로 그래프 생성: results/<EXP>/latest[__<SUBSET>]/ 의 CSV → plots/<METRIC>__by_<BY>.svg

그래프와 같은 값을 담은 CSV(표 보기용)를 함께 저장하고, 결과를 만든 실행 폴더
(results/<EXP>/runs/<run_id>/plots/)와 latest 폴더 양쪽에 둔다.
"""

from __future__ import annotations

import json

from .common import is_synthetic, read_csv, rel, results_dir, to_float, write_csv
from .datasets import DataError, require_experiment
from .evaluate import latest_dir
from .svg import grouped_bar_chart

# METRIC 이름 -> (원본 CSV, 컬럼, 단위, 설명, 신뢰구간 컬럼 쌍)
METRICS = {
    "detection_rate": ("detection_metrics.csv", "recall", "ratio", "탐지율 = 재현율 TP/(TP+FN), 양성 시행", ("recall_ci95_low", "recall_ci95_high")),
    "precision": ("detection_metrics.csv", "precision", "ratio", "탐지 정밀도 TP/(TP+FP)", None),
    "recall": ("detection_metrics.csv", "recall", "ratio", "탐지 재현율 TP/(TP+FN)", ("recall_ci95_low", "recall_ci95_high")),
    "f1": ("detection_metrics.csv", "f1", "ratio", "탐지 F1 2TP/(2TP+FP+FN)", None),
    "fpr": ("detection_metrics.csv", "fpr", "ratio", "오탐률 FP/(FP+TN), 음성 시행", ("fpr_ci95_low", "fpr_ci95_high")),
    "specificity": ("detection_metrics.csv", "specificity", "ratio", "특이도 TN/(TN+FP)", None),
    "accuracy": ("detection_metrics.csv", "accuracy", "ratio", "탐지 정확도 (TP+TN)/N", None),
    "latency_mean": ("latency.csv", "mean_s", "s", "탐지 지연 평균(초), 탐지된 양성 시행", None),
    "latency_median": ("latency.csv", "median_s", "s", "탐지 지연 중앙값(초), 탐지된 양성 시행", None),
    "latency_p90": ("latency.csv", "p90_s", "s", "탐지 지연 p90(초), 탐지된 양성 시행", None),
    "class_precision": ("classification_metrics.csv", "precision", "ratio", "기종별 식별 정밀도", None),
    "class_recall": ("classification_metrics.csv", "recall", "ratio", "기종별 식별 재현율", None),
    "class_f1": ("classification_metrics.csv", "f1", "ratio", "기종별 식별 F1", None),
}
SCOPES = ("conditional", "end_to_end")


def default_by(cfg: dict) -> str:
    gb = cfg.get("evaluation", {}).get("group_by", [])
    return gb[0] if gb else "all"


def plot(exp_id: str, metric: str, by: str | None = None, subset: str | None = None,
         scope: str = "conditional") -> list:
    cfg = require_experiment(exp_id)
    if metric not in METRICS:
        raise DataError(f"METRIC '{metric}' 은 지원하지 않습니다. 사용 가능: {', '.join(METRICS)}")
    src_dir = latest_dir(exp_id, subset)
    if not (src_dir / "metrics.json").exists():
        raise DataError(f"지표 결과가 없습니다: {rel(src_dir)}/ — 먼저 'make metrics EXP={exp_id}"
                        + (f" SUBSET={subset}" if subset else "") + "'")
    fname, col, unit, desc, ci_cols = METRICS[metric]
    rows = read_csv(src_dir / fname)
    meta = json.loads((src_dir / "metrics.json").read_text(encoding="utf-8"))
    series = list(dict.fromkeys(r["modality_set"] for r in rows))

    if fname == "classification_metrics.csv":
        if scope not in SCOPES:
            raise DataError(f"SCOPE 는 {', '.join(SCOPES)} 중 하나")
        if by not in (None, "", "class"):
            print(f"  (기종 식별 지표는 기종별로만 그립니다 — BY={by} 무시)")
        by = "class"
        rows = [r for r in rows if r["scope"] == scope]
        cats = list(dict.fromkeys(r["class"] for r in rows))
        key = lambda r: r["class"]  # noqa: E731
        count_col = "support"
    else:
        by = by or default_by(cfg)
        available = sorted({r["group_by"] for r in rows})
        if by not in available:
            raise DataError(f"BY '{by}' 로 계산된 결과가 없습니다. 사용 가능: {', '.join(available)} "
                            "(config.json evaluation.group_by 에 추가 후 make metrics)")
        rows = [r for r in rows if r["group_by"] == by]
        cats = list(dict.fromkeys(r["group_value"] for r in rows))
        key = lambda r: r["group_value"]  # noqa: E731
        count_col = "n_trials" if fname == "detection_metrics.csv" else "n_detected"

    lookup = {(r["modality_set"], key(r)): r for r in rows}
    values, intervals, counts, table = [], [], [], []
    for s in series:
        vrow, irow, crow = [], [], []
        for c in cats:
            r = lookup.get((s, c), {})
            v = to_float(r.get(col))
            iv = (to_float(r.get(ci_cols[0])), to_float(r.get(ci_cols[1]))) if ci_cols and r else None
            vrow.append(v)
            irow.append(iv if iv and iv[0] is not None else None)
            crow.append(int(r[count_col]) if r.get(count_col) else None)
            table.append({"modality_set": s, by: c, metric: v, "unit": unit,
                          "ci95_low": iv[0] if iv else None, "ci95_high": iv[1] if iv else None,
                          "n": crow[-1]})
        values.append(vrow)
        intervals.append(irow)
        counts.append(crow)

    keep = [i for i in range(len(cats)) if any(values[s][i] is not None for s in range(len(series)))]
    if keep and len(keep) < len(cats):
        dropped = [cats[i] for i in range(len(cats)) if i not in keep]
        print(f"  (값이 모두 n/a 인 범주 제외: {', '.join(dropped)} — 분모 0, 예: 음성 시행만 있는 그룹)")
        cats = [cats[i] for i in keep]
        values = [[row[i] for i in keep] for row in values]
        intervals = [[row[i] for i in keep] for row in intervals]
        counts = [[row[i] for i in keep] for row in counts]
    if all(v is None for row in values for v in row):
        print(f"  ! 모든 값이 n/a 입니다 — {desc}. 예: 거리별 오탐률은 음성 시행에 거리가 없어 계산되지 않음. 다른 BY 를 쓰세요")

    stem = f"{metric}__by_{by}" + (f"__{scope}" if by == "class" else "")
    title = f"{exp_id} · {metric} ({by}별)" + (f" · {subset}" if subset else "")
    run_plots = results_dir(exp_id) / "runs" / meta["run_id"] / "plots"
    outputs = []
    for d in (run_plots, src_dir / "plots"):
        outputs.append(grouped_bar_chart(
            d / f"{stem}.svg", title=title, categories=cats, series=series, values=values, unit=unit,
            synthetic=is_synthetic(cfg), subtitle=f"{desc} · run {meta['run_id']}",
            intervals=intervals if ci_cols else None, counts=counts,
            footer="막대 수염: 95% Wilson CI" if ci_cols else ""))
        outputs.append(write_csv(d / f"{stem}.csv", table,
                                 ["modality_set", by, metric, "unit", "ci95_low", "ci95_high", "n"]))
    print(f"그래프: {metric} ({desc}), 단위 {'비율 0–1' if unit == 'ratio' else unit}, x축 {by}, 시리즈 = 관측 방식")
    for c in cats:
        cells = "  ".join(f"{s}={'n/a' if values[i][cats.index(c)] is None else format(values[i][cats.index(c)], '.3f')}"
                          for i, s in enumerate(series))
        print(f"  {by}={c:<18} {cells}")
    print(f"저장: {rel(src_dir / 'plots' / stem)}.svg/.csv (실행 폴더: {rel(run_plots)}/)")
    return outputs
