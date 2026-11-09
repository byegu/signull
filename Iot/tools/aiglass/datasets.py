"""데이터 목록·스키마 확인과 조건 필터링.

필터는 전처리 결과(data/processed/<EXP>/)에 적용하고 부분집합(subset)으로 저장한다.
    data/processed/<EXP>/subsets/<이름>/{trials_labeled.csv, observations_clean.csv, subset_manifest.json}
- 시행 수준 필드(거리, 기기 상태 등)로 거르면: 조건에 맞는 시행과 그 시행의 관측값을 남긴다.
- 관측 수준 필드(RSSI, 관측 방식 등)로 거르면: 시행은 모두 남기고 조건에 맞는 관측값만 남긴다.
부분집합은 make metrics SUBSET=<이름> 으로 지표를 계산하거나 FROM=<이름> 으로 다시 거를 수 있다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .common import (
    EXPERIMENTS,
    ROOT,
    build_manifest,
    csv_header,
    is_synthetic,
    load_config,
    processed_dir,
    read_csv,
    rel,
    resolve,
    results_dir,
    sha256_file,
    to_float,
    utc_now,
    write_csv,
    write_json,
)
from .schema import OBSERVATION_COLUMNS, TRIAL_COLUMNS

TRIALS_FILE = "trials_labeled.csv"
OBS_FILE = "observations_clean.csv"

OPS = {
    "eq": "같음 (숫자면 숫자로, 아니면 대소문자 무시 문자열 비교)",
    "ne": "같지 않음",
    "lt": "미만 (숫자)",
    "le": "이하 (숫자)",
    "gt": "초과 (숫자)",
    "ge": "이상 (숫자)",
    "in": "쉼표로 구분한 값 중 하나 (예: VALUE=1,3)",
    "contains": "부분 문자열 포함, 대소문자 무시 (세미콜론 다중값 필드에 유용)",
}
NUMERIC_OPS = {"lt", "le", "gt", "ge"}

# 전처리에서 시행에 붙는 필드 설명 (조건 속성은 설정 파일 conditions[] 의 키)
DERIVED_TRIAL_FIELDS = {
    "experiment_id": "실험 ID",
    "sample_type": "positive | negative | control",
    "true_present": "정답: 대상 기기 존재 여부 (True/False)",
    "true_label": "정답: 기종 레이블 또는 none",
    "duration_s": "시행 길이(초)",
}


class DataError(Exception):
    pass


def experiments() -> list[str]:
    return sorted(p.parent.name for p in (EXPERIMENTS).glob("*/config.json"))


def require_experiment(exp_id: str) -> dict:
    path = EXPERIMENTS / exp_id / "config.json"
    if not path.exists():
        raise DataError(f"실험 '{exp_id}' 이 없습니다 ({rel(path)} 없음). 사용 가능: {', '.join(experiments()) or '(없음)'}")
    return load_config(path)


def subset_dir(exp_id: str, subset: str | None) -> Path:
    base = processed_dir(exp_id)
    return base / "subsets" / subset if subset else base


def require_processed(exp_id: str, subset: str | None = None) -> Path:
    d = subset_dir(exp_id, subset)
    if not (d / TRIALS_FILE).exists():
        if subset:
            have = list_subsets(exp_id)
            raise DataError(f"부분집합 '{subset}' 이 없습니다 ({rel(d)}). 있는 것: {', '.join(have) or '(없음)'} "
                            f"— make data-filter 로 먼저 만드세요")
        raise DataError(f"전처리 결과가 없습니다: {rel(d)} — 먼저 'make preprocess EXP={exp_id}'")
    return d


def list_subsets(exp_id: str) -> list[str]:
    d = processed_dir(exp_id) / "subsets"
    return sorted(p.name for p in d.iterdir() if (p / TRIALS_FILE).exists()) if d.is_dir() else []


def _count_rows(path: Path) -> int | None:
    if not path.is_file():
        return None
    with path.open(encoding="utf-8") as f:
        return max(sum(1 for _ in f) - 1, 0)


def data_list() -> None:
    exps = experiments()
    if not exps:
        print("실험이 없습니다. 'make new EXP=EXP-001' 로 만드세요.")
        return
    for exp_id in exps:
        cfg = load_config(EXPERIMENTS / exp_id / "config.json")
        tag = "합성 예시 — 실측 아님" if is_synthetic(cfg) else cfg.get("data_status", "?")
        print(f"\n{exp_id}  [{tag}]  {cfg.get('title', '')}")
        for name in ("observations", "trials"):
            p = resolve(cfg.get("inputs", {}).get(name, ""))
            n = _count_rows(p)
            print(f"  원본 {name:<13} {rel(p):<52} {'없음' if n is None else f'{n}행'}")
        proc = processed_dir(exp_id)
        n_t, n_o = _count_rows(proc / TRIALS_FILE), _count_rows(proc / OBS_FILE)
        print(f"  전처리       {rel(proc) + '/':<52} "
              + ("없음 (make preprocess)" if n_t is None else f"시행 {n_t}, 관측 {n_o}"))
        for s in list_subsets(exp_id):
            sd = subset_dir(exp_id, s)
            spec = json.loads((sd / "subset_manifest.json").read_text(encoding="utf-8")).get("filter", {})
            print(f"    부분집합 {s:<40} 시행 {_count_rows(sd / TRIALS_FILE)}, 관측 {_count_rows(sd / OBS_FILE)}"
                  f"  ({spec.get('field')} {spec.get('op')} {spec.get('value')})")
        rdir = results_dir(exp_id)
        runs = sorted(p.name for p in (rdir / "runs").iterdir()) if (rdir / "runs").is_dir() else []
        latest = sorted(p.name for p in rdir.glob("latest*")) if rdir.is_dir() else []
        print(f"  결과         실행 {len(runs)}회" + (f", 최신: {', '.join(latest)}" if latest else ""))


def field_catalog(exp_id: str, subset: str | None = None) -> dict[str, dict]:
    """필터에 쓸 수 있는 필드: {이름: {level, description, values/range}}"""
    d = require_processed(exp_id, subset)
    cfg = require_experiment(exp_id)
    trials, obs = read_csv(d / TRIALS_FILE), read_csv(d / OBS_FILE)
    cond_keys = {k for c in cfg["conditions"] for k in c}
    catalog: dict[str, dict] = {}
    for col in csv_header(d / TRIALS_FILE):
        desc = (TRIAL_COLUMNS.get(col, (None, None))[1] or DERIVED_TRIAL_FIELDS.get(col)
                or ("조건 속성 (config.json conditions[])" if col in cond_keys else ""))
        catalog[col] = {"level": "trial", "description": desc, **_summarize(t.get(col, "") for t in trials)}
    for col in csv_header(d / OBS_FILE):
        if col in catalog:
            continue
        desc = OBSERVATION_COLUMNS.get(col, (None, ""))[1]
        catalog[col] = {"level": "observation", "description": desc, **_summarize(o.get(col, "") for o in obs)}
    return catalog


def _summarize(values) -> dict:
    vals = list(values)
    non_empty = [v for v in vals if v != ""]
    nums = [to_float(v) for v in non_empty]
    out = {"n_empty": len(vals) - len(non_empty)}
    if non_empty and all(n is not None for n in nums):
        out.update(kind="number", min=min(nums), max=max(nums), distinct=len(set(non_empty)))
    else:
        distinct = sorted(set(non_empty))
        out.update(kind="text", distinct=len(distinct), examples=distinct[:6])
    return out


def data_schema(exp_id: str | None) -> None:
    print("원본 관측값 스키마 — data/raw/<EXP>/observations.csv (필수 ✓)")
    for col, (req, desc) in OBSERVATION_COLUMNS.items():
        print(f"  {'✓' if req else ' '} {col:<20} {desc}")
    print("\n원본 시행 스키마 — data/raw/<EXP>/trials.csv")
    for col, (req, desc) in TRIAL_COLUMNS.items():
        print(f"  {'✓' if req else ' '} {col:<20} {desc}")
    print("\n저장 금지: 원본 MAC/BD_ADDR, SSID, 기기 이름 원문, 페이로드 (knowledge/data_handling.md)")
    print(f"\n필터 연산자 (OP): " + ", ".join(OPS))
    for op, desc in OPS.items():
        print(f"  {op:<9} {desc}")
    if not exp_id:
        return
    try:
        catalog = field_catalog(exp_id)
    except DataError as e:
        print(f"\n{exp_id}: {e}")
        return
    print(f"\n{exp_id} 에서 필터에 쓸 수 있는 필드 (FIELD) — 전처리 결과 기준")
    for level, title in (("trial", "시행 수준 (거르면 해당 시행 전체를 남김/제외)"),
                         ("observation", "관측 수준 (거르면 관측값만 남김/제외)")):
        print(f"  [{title}]")
        for name, info in catalog.items():
            if info["level"] != level:
                continue
            if info["kind"] == "number":
                vals = f"숫자 {info['min']:g}–{info['max']:g}"
            else:
                ex = ", ".join(info["examples"]) + (" …" if info["distinct"] > len(info["examples"]) else "")
                vals = f"값 {info['distinct']}종: {ex}" if info["distinct"] else "(모두 비어 있음)"
            empty = f", 빈 값 {info['n_empty']}" if info["n_empty"] else ""
            print(f"    {name:<20} {vals}{empty}")


def _matches(raw: str, op: str, value: str, numeric_value: float | None, keep_empty: bool) -> bool:
    if raw == "":
        return keep_empty or (op == "eq" and value == "") or (op == "ne" and value != "")
    if op in NUMERIC_OPS:
        x = to_float(raw)
        if x is None:
            return False
        return {"lt": x < numeric_value, "le": x <= numeric_value,
                "gt": x > numeric_value, "ge": x >= numeric_value}[op]
    if op in ("eq", "ne"):
        x = to_float(raw)
        same = (x == numeric_value) if (x is not None and numeric_value is not None) else raw.lower() == value.lower()
        return same if op == "eq" else not same
    if op == "in":
        opts = [v.strip() for v in value.split(",")]
        x = to_float(raw)
        return any((x is not None and to_float(o) == x) or raw.lower() == o.lower() for o in opts)
    if op == "contains":
        return value.lower() in raw.lower()
    raise DataError(f"알 수 없는 연산자 {op}")


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._]+", "-", text).strip("-").lower()[:60]


def data_filter(exp_id: str, field: str, op: str, value: str, source: str | None = None,
                name: str | None = None, keep_empty: bool = False) -> Path:
    cfg = require_experiment(exp_id)
    if not field or not op or value is None:
        raise DataError("FIELD, OP, VALUE 가 모두 필요합니다. 예: make data-filter EXP=… FIELD=distance_m OP=le VALUE=3")
    if op not in OPS:
        raise DataError(f"OP '{op}' 은 지원하지 않습니다. 사용 가능: {', '.join(OPS)}")
    src = require_processed(exp_id, source)
    catalog = field_catalog(exp_id, source)
    if field not in catalog:
        raise DataError(f"FIELD '{field}' 이 없습니다. 사용 가능: {', '.join(catalog)} (자세히: make data-schema EXP={exp_id})")
    numeric_value = to_float(value)
    if op in NUMERIC_OPS:
        if numeric_value is None:
            raise DataError(f"OP {op} 는 숫자 VALUE 가 필요합니다 (입력: '{value}')")
        if catalog[field]["kind"] != "number":
            raise DataError(f"FIELD '{field}' 은 숫자 필드가 아닙니다 — eq/ne/in/contains 를 쓰세요")

    trials, obs = read_csv(src / TRIALS_FILE), read_csv(src / OBS_FILE)
    level = catalog[field]["level"]
    if level == "trial":
        kept_trials = [t for t in trials if _matches(t.get(field, ""), op, value, numeric_value, keep_empty)]
        ids = {t["trial_id"] for t in kept_trials}
        kept_obs = [o for o in obs if o["trial_id"] in ids]
    else:
        kept_trials = trials
        kept_obs = [o for o in obs if _matches(o.get(field, ""), op, value, numeric_value, keep_empty)]

    name = slug(name) if name else (f"{source}__" if source else "") + slug(f"{field}-{op}-{value}")
    out = subset_dir(exp_id, name)
    outputs = [
        write_csv(out / TRIALS_FILE, kept_trials, csv_header(src / TRIALS_FILE)),
        write_csv(out / OBS_FILE, kept_obs, csv_header(src / OBS_FILE)),
    ]
    by_type = {}
    for t in kept_trials:
        by_type[t["sample_type"]] = by_type.get(t["sample_type"], 0) + 1
    manifest = build_manifest("data-filter", cfg, utc_now(),
                              {"trials": src / TRIALS_FILE, "observations": src / OBS_FILE}, outputs)
    manifest.update({
        "subset": name,
        "source": source or "(전처리 전체)",
        "filter": {"field": field, "level": level, "op": op, "value": value, "keep_empty": keep_empty},
        "counts": {"trials_in": len(trials), "trials_out": len(kept_trials),
                   "observations_in": len(obs), "observations_out": len(kept_obs),
                   "trials_out_by_sample_type": by_type},
    })
    write_json(out / "subset_manifest.json", manifest)

    print(f"필터: {field} {op} {value}  ({'시행' if level == 'trial' else '관측'} 수준"
          + (", 빈 값 유지" if keep_empty else "") + ")")
    print(f"  시행 {len(trials)} → {len(kept_trials)}  {by_type}")
    print(f"  관측 {len(obs)} → {len(kept_obs)}")
    if level == "trial" and not keep_empty:
        dropped_empty = sum(1 for t in trials if t.get(field, "") == "")
        if dropped_empty:
            print(f"  ! '{field}' 가 빈 시행 {dropped_empty}건 제외됨(예: 음성·대조 시행은 거리·기기 상태가 비어 있음). "
                  "유지하려면 KEEP_EMPTY=1")
    if not by_type.get("negative"):
        print("  ! 음성 시행이 없어 이 부분집합으로는 오탐률(FPR)·정밀도를 계산할 수 없습니다")
    if not by_type.get("positive"):
        print("  ! 양성 시행이 없어 재현율·탐지 지연을 계산할 수 없습니다")
    print(f"저장: {rel(out)}/  → 지표: make metrics EXP={exp_id} SUBSET={name}")
    return out


def check_subset_fresh(exp_id: str, subset: str) -> list[str]:
    """부분집합을 만든 뒤 상위 데이터가 바뀌었는지 입력 해시로 확인."""
    d = subset_dir(exp_id, subset)
    m = json.loads((d / "subset_manifest.json").read_text(encoding="utf-8"))
    warnings = []
    for key, info in m["inputs"].items():
        p = resolve(info["path"])
        if not p.exists() or sha256_file(p) != info["sha256"]:
            warnings.append(f"부분집합 '{subset}' 의 상위 입력 {info['path']} 가 생성 이후 바뀌었습니다 — data-filter 를 다시 실행하세요")
    return warnings
