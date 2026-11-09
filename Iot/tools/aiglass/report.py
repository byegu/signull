"""결과 보고서 초안 생성: templates/result_report.md 의 {{자리표시자}}를 설정·최신 지표로 채운다.

해석·한계·다음 실험 같은 판단이 필요한 절은 비워 두고 연구자가 작성한다.
"""

from __future__ import annotations

import json
import re
import shutil
import sys

from .common import ROOT, SYNTHETIC_BANNER, TEMPLATES, is_synthetic, read_csv, rel, utc_now
from .evaluate import DEFINITIONS, fmt, latest_dir

TEMPLATE = TEMPLATES / "result_report.md"


def md_table(headers: list[str], rows: list[list]) -> str:
    def cell(v):
        return fmt(v) if isinstance(v, float) or v is None else str(v).replace("|", "\\|")
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(lines)


def build(cfg: dict, subset: str | None = None) -> str:
    exp_id = cfg["experiment_id"]
    latest = latest_dir(exp_id, subset)
    if not (latest / "metrics.json").exists():
        sys.exit(f"지표 결과가 없습니다: {rel(latest)} — 먼저 'make metrics EXP={exp_id}"
                 + (f" SUBSET={subset}" if subset else "") + "'")
    metrics = json.loads((latest / "metrics.json").read_text(encoding="utf-8"))
    manifest = json.loads((latest / "run_manifest.json").read_text(encoding="utf-8"))

    det = read_csv(latest / "detection_metrics.csv")
    lat = read_csv(latest / "latency.csv")
    cls = read_csv(latest / "classification_metrics.csv")
    f = lambda v: fmt(float(v)) if v not in ("", None) else "n/a"  # noqa: E731

    cond_keys = ["condition_id", "sample_type", "target_label", "distance_m", "orientation",
                 "obstruction", "rf_environment", "device_state", "distractor", "duration_s", "repetitions"]
    run_dir = f"results/{exp_id}/runs/{manifest['run_id']}"
    # 보고서가 runs/(git 제외)에 의존하지 않도록 그래프를 reports/<EXP>/figures/<run_id>/ 로 복사
    plots = sorted((latest / "plots").glob("*.svg")) if (latest / "plots").is_dir() else []
    fig_dir = ROOT / "reports" / exp_id / "figures" / manifest["run_id"]
    for p in plots:
        fig_dir.mkdir(parents=True, exist_ok=True)
        for ext in (".svg", ".csv"):
            if p.with_suffix(ext).exists():
                shutil.copy2(p.with_suffix(ext), fig_dir / p.with_suffix(ext).name)
    fig_rel = f"figures/{manifest['run_id']}"
    plot_md = "\n\n".join(f"![{p.stem}]({fig_rel}/{p.name})  \n`{p.stem}` — 값 표: `{fig_rel}/{p.stem}.csv`"
                           for p in plots) or f"(그래프 없음 — 예: `make plot EXP={exp_id} METRIC=detection_rate`)"
    subset_info = "전체 전처리 데이터"
    if subset:
        sm = json.loads((ROOT / "data" / "processed" / exp_id / "subsets" / subset / "subset_manifest.json").read_text(encoding="utf-8"))
        flt = sm["filter"]
        subset_info = (f"부분집합 `{subset}` — {flt['field']} {flt['op']} {flt['value']} (상위: {sm['source']}), "
                       f"시행 {sm['counts']['trials_out']}/{sm['counts']['trials_in']}")

    values = {
        "experiment_id": exp_id,
        "title": cfg.get("title", ""),
        "date": cfg.get("date", ""),
        "generated_at": utc_now().isoformat(),
        "data_status_notice": (f"> **{SYNTHETIC_BANNER}**\n> 아래 수치는 계산 흐름 시연용이며 어떤 기기의 성능도 나타내지 않는다."
                               if is_synthetic(cfg) else "> 데이터 상태: 실제 측정 (`data_status: real`)"),
        "research_question": cfg.get("research_question", ""),
        "hypotheses": "\n".join(f"- {h}" for h in cfg.get("hypotheses", [])) or "- (설정 파일 hypotheses 비어 있음)",
        "targets_table": md_table(["레이블", "모델/펌웨어", "기록 파일"],
                                  [[t["label"], f"{t.get('model', '')} / {t.get('firmware', '')}", t.get("device_ref", "")]
                                   for t in cfg["targets"]]),
        "observers_table": md_table(["ID", "관측 방식", "장비", "설정"],
                                    [[o["id"], o["modality"], o.get("model", ""),
                                      json.dumps(o.get("settings", {}), ensure_ascii=False)] for o in cfg["observers"]]),
        "conditions_table": md_table(cond_keys, [[c.get(k, "") for k in cond_keys] for c in cfg["conditions"]]),
        "subset_info": subset_info,
        "plots": plot_md,
        "detector": "```json\n" + json.dumps(cfg["detector"], ensure_ascii=False, indent=2) + "\n```",
        "detection_table": md_table(
            ["관측 방식", "그룹", "값", "n", "TP/FP/TN/FN", "정밀도", "재현율 [95% CI]", "F1", "오탐률 [95% CI]"],
            [[r["modality_set"], r["group_by"], r["group_value"], r["n_trials"],
              f"{r['tp']}/{r['fp']}/{r['tn']}/{r['fn']}", f(r["precision"]),
              f"{f(r['recall'])} [{f(r['recall_ci95_low'])}, {f(r['recall_ci95_high'])}]", f(r["f1"]),
              f"{f(r['fpr'])} [{f(r['fpr_ci95_low'])}, {f(r['fpr_ci95_high'])}]"] for r in det]),
        "latency_table": md_table(
            ["관측 방식", "그룹", "값", "양성 n", "탐지 n", "평균(s)", "중앙값(s)", "p90(s)"],
            [[r["modality_set"], r["group_by"], r["group_value"], r["n_positive"], r["n_detected"],
              f(r["mean_s"]), f(r["median_s"]), f(r["p90_s"])] for r in lat]),
        "classification_table": md_table(
            ["관측 방식", "범위", "클래스", "support", "정밀도", "재현율", "F1"],
            [[r["modality_set"], r["scope"], r["class"], r["support"], f(r["precision"]),
              f(r["recall"]), f(r["f1"])] for r in cls]),
        "summary_table": md_table(
            ["관측 방식", "식별 정확도(조건부)", "식별 macro-F1(조건부)", "종단간 macro-F1"],
            [[name, s["classification_conditional"]["accuracy"], s["classification_conditional"]["macro_f1"],
              s["classification_end_to_end"]["macro_f1"]] for name, s in metrics["summary"].items()]),
        "definitions_table": md_table(["지표", "식", "단위", "기준"],
                                      [[k, d["formula"], d["unit"], d["basis"]] for k, d in DEFINITIONS.items()]),
        "run_info": md_table(["항목", "값"], [
            ["run_id", manifest["run_id"]],
            ["실행 시각(UTC)", manifest["executed_at_utc"]],
            ["실행 명령", manifest["invocation"]["make_command"] or " ".join(manifest["invocation"]["argv"])],
            ["설정 파일 / SHA-256", f"{manifest['config']['path']} / {manifest['config']['sha256'][:16]}…"],
            ["Python / 플랫폼", f"{manifest['environment']['python']} / {manifest['environment']['platform']}"],
            ["git commit", manifest["environment"]["git"].get("commit") or "(git 없음)"],
            ["결과 폴더", f"{run_dir}/"],
        ]),
    }
    text = TEMPLATE.read_text(encoding="utf-8")
    text = re.sub(r"\{\{(\w+)\}\}", lambda m: str(values.get(m.group(1), m.group(0))), text)
    return text


def run(cfg: dict, subset: str | None = None) -> None:
    text = build(cfg, subset)
    exp_id = cfg["experiment_id"]
    out = ROOT / "reports" / exp_id / (f"report_draft_{utc_now().strftime('%Y%m%d')}"
                                       + (f"__{subset}" if subset else "") + ".md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    if is_synthetic(cfg):
        print(SYNTHETIC_BANNER)
    print(f"보고서 초안: {rel(out)}  (해석·한계·다음 실험 절은 직접 작성)")
