"""전처리: data/raw/<EXP>/ → data/processed/<EXP>/

단계
1. 설정·원본 검증(schema). 오류가 있으면 중단.
2. 시행 + 조건 결합: 정답(존재 여부, 기종 레이블)과 조건 속성을 시행마다 붙인다.
3. 관측값 정리: RSSI 숫자 변환, Company ID 표기 통일(0xABCD), 시행 구간 밖 관측 제거,
   (trial_id, t_rel_s) 순 정렬.
4. 처리 기록(preprocess_manifest.json): 입력 해시, 단계별 행 수, 실행 환경.
"""

from __future__ import annotations

import sys

from .common import (
    SYNTHETIC_BANNER,
    build_manifest,
    is_synthetic,
    processed_dir,
    resolve,
    to_float,
    utc_now,
    write_csv,
    write_json,
)
from .schema import NONE_LABEL, OBSERVATION_COLUMNS, Report, validate_config, validate_inputs

TRIAL_OUT_COLUMNS = [
    "experiment_id", "trial_id", "condition_id", "repetition", "sample_type", "true_present", "true_label",
    "event_time_s", "duration_s", "collected_on", "started_at",
]


def normalize_company_id(v: str) -> str:
    v = (v or "").strip()
    if not v:
        return ""
    try:
        n = int(v, 16)  # Company ID는 16진수로 기록한다 ('0xFFFF' 또는 'FFFF')
    except ValueError:
        return v
    return f"0x{n:04X}"


def label_trials(cfg: dict, trial_rows: list[dict]) -> list[dict]:
    conds = {c["condition_id"]: c for c in cfg["conditions"]}
    out = []
    for t in trial_rows:
        c = conds[t["condition_id"]]
        attrs = {k: v for k, v in c.items() if k not in ("condition_id", "repetitions", "description")}
        row = {
            **attrs,
            "experiment_id": cfg["experiment_id"],
            "trial_id": t["trial_id"],
            "condition_id": t["condition_id"],
            "repetition": t["repetition"],
            "true_present": c["sample_type"] == "positive",
            "true_label": c["target_label"] if c["sample_type"] == "positive" else NONE_LABEL,
            "event_time_s": to_float(t.get("event_time_s")),
            "collected_on": t.get("collected_on", ""),
            "started_at": t.get("started_at", ""),
        }
        out.append(row)
    return out


def run(cfg: dict, observations: str | None = None, trials: str | None = None) -> dict:
    rep = Report()
    validate_config(cfg, rep)
    if rep.ok:
        obs, trial_rows = validate_inputs(cfg, rep, observations, trials)
    rep.print("검증")
    if not rep.ok:
        sys.exit("검증 오류로 전처리를 중단합니다.")
    if is_synthetic(cfg):
        print(SYNTHETIC_BANNER)

    exp_id = cfg["experiment_id"]
    labeled = label_trials(cfg, trial_rows)
    duration = {t["trial_id"]: to_float(t.get("duration_s"), float("inf")) for t in labeled}

    steps = {"raw_observations": len(obs)}
    clean = []
    dropped_window = dropped_rssi = 0
    for o in obs:
        t = to_float(o["t_rel_s"])
        if t is None or t < 0 or t > duration[o["trial_id"]]:
            dropped_window += 1
            continue
        if o.get("rssi_dbm") and to_float(o["rssi_dbm"]) is None:
            dropped_rssi += 1
            continue
        o = {"experiment_id": cfg["experiment_id"], **o}
        o["t_rel_s"] = t
        o["ble_company_id"] = normalize_company_id(o.get("ble_company_id", ""))
        clean.append(o)
    clean.sort(key=lambda o: (o["trial_id"], o["t_rel_s"]))
    steps.update({
        "dropped_outside_trial_window": dropped_window,
        "dropped_invalid_rssi": dropped_rssi,
        "clean_observations": len(clean),
        "trials": len(labeled),
    })

    out_dir = processed_dir(exp_id)
    obs_cols = ["experiment_id", *OBSERVATION_COLUMNS] + sorted(set(cfg["inputs"].get("extra_columns_allowed", [])))
    attr_cols = sorted({k for t in labeled for k in t} - set(TRIAL_OUT_COLUMNS))
    outputs = [
        write_csv(out_dir / "observations_clean.csv", clean, obs_cols),
        write_csv(out_dir / "trials_labeled.csv", labeled, TRIAL_OUT_COLUMNS + attr_cols),
    ]
    inputs = {
        "observations": resolve(observations or cfg["inputs"]["observations"]),
        "trials": resolve(trials or cfg["inputs"]["trials"]),
    }
    manifest = build_manifest("preprocess", cfg, utc_now(), inputs, outputs)
    manifest["steps"] = steps
    manifest["warnings"] = rep.warnings
    outputs.append(write_json(out_dir / "preprocess_manifest.json", manifest))
    print(f"전처리 완료: 관측 {steps['raw_observations']} → {steps['clean_observations']}행, 시행 {steps['trials']}건")
    print(f"  출력: data/processed/{exp_id}/ (observations_clean.csv, trials_labeled.csv, preprocess_manifest.json)")
    return manifest
