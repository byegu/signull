"""공통 유틸리티: 경로, 설정 로드, CSV/JSON 입출력, 해시, 실행 환경 기록."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 문서 배치: 실험실 저장소는 ROOT/experiments·templates·devices, 팀 저장소 Iot/ 는 ROOT/docs/ 아래(make export-iot).
# 설정 안의 상대 경로(device_ref "devices/…", "experiments/…")는 resolve() 가 배치에 맞게 옮긴다.
DOC_DIRS = ("experiments", "templates", "devices", "knowledge")
DOCS_LAYOUT = (ROOT / "docs" / "experiments").is_dir() and not (ROOT / "experiments").is_dir()
DOC_ROOT = ROOT / "docs" if DOCS_LAYOUT else ROOT
EXPERIMENTS = DOC_ROOT / "experiments"
TEMPLATES = DOC_ROOT / "templates"
DEVICES = DOC_ROOT / "devices"

EXPERIMENT_ID_RE = re.compile(r"^EXP-\d{3,4}(-[a-z0-9][a-z0-9-]*)?$")

SYNTHETIC_STATUS = "synthetic_example"
REAL_STATUS = "real"

SYNTHETIC_BANNER = (
    "⚠ 예시(합성) 데이터 — 실제 측정 결과가 아님 / "
    "SYNTHETIC EXAMPLE DATA — NOT A REAL MEASUREMENT"
)


class ConfigError(Exception):
    pass


def rel(path: Path | str) -> str:
    """ROOT 기준 상대 경로 문자열 (결과 파일에 절대 경로를 남기지 않기 위함)."""
    p = Path(path).resolve()
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def resolve(path: str | Path) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    if DOCS_LAYOUT and p.parts and p.parts[0] in DOC_DIRS:
        return DOC_ROOT / p
    return ROOT / p


def default_config_path(experiment_id: str) -> Path:
    return EXPERIMENTS / experiment_id / "config.json"


def load_config(path: str | Path) -> dict:
    p = resolve(path)
    if not p.exists():
        raise ConfigError(f"설정 파일이 없습니다: {rel(p)}")
    with p.open(encoding="utf-8") as f:
        try:
            cfg = json.load(f)
        except json.JSONDecodeError as e:
            raise ConfigError(f"{rel(p)}: JSON 형식 오류 ({e})") from e
    cfg["_config_path"] = rel(p)
    return cfg


def is_synthetic(cfg: dict) -> bool:
    return cfg.get("data_status") == SYNTHETIC_STATUS


def processed_dir(experiment_id: str) -> Path:
    return ROOT / "data" / "processed" / experiment_id


def results_dir(experiment_id: str) -> Path:
    return ROOT / "results" / experiment_id


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with resolve(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_obj(obj) -> str:
    clean = {k: v for k, v in obj.items() if not k.startswith("_")} if isinstance(obj, dict) else obj
    data = json.dumps(clean, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def read_csv(path: str | Path) -> list[dict]:
    with resolve(path).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def csv_header(path: str | Path) -> list[str]:
    with resolve(path).open(newline="", encoding="utf-8") as f:
        return next(csv.reader(f), [])


def write_csv(path: str | Path, rows: list[dict], fieldnames: list[str]) -> Path:
    p = resolve(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow({k: fmt_cell(row.get(k)) for k in fieldnames})
    return p


def fmt_cell(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.6g}"
    return v


def write_json(path: str | Path, obj) -> Path:
    p = resolve(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return p


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def run_id(now: datetime) -> str:
    return now.strftime("%Y%m%dT%H%M%SZ")


def git_info() -> dict:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True
            ).stdout.strip()
        )
        return {"commit": commit, "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None, "note": "git 저장소가 아니거나 git을 사용할 수 없음"}


def environment_info() -> dict:
    return {
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "git": git_info(),
    }


def invocation() -> dict:
    """실행 명령 기록. Makefile은 AIGLASS_MAKE_CMD로 make 명령 원문을 넘긴다."""
    return {
        "make_command": os.environ.get("AIGLASS_MAKE_CMD"),
        "argv": ["python -m aiglass", *sys.argv[1:]],
        "cwd": rel(Path.cwd()),
    }


def build_manifest(stage: str, cfg: dict, now: datetime, inputs: dict, outputs: list) -> dict:
    return {
        "stage": stage,
        "experiment_id": cfg.get("experiment_id"),
        "data_status": cfg.get("data_status"),
        "run_id": run_id(now),
        "executed_at_utc": now.isoformat(),
        "invocation": invocation(),
        "environment": environment_info(),
        "config": {"path": cfg.get("_config_path"), "sha256": sha256_obj(cfg)},
        "inputs": {
            name: {"path": rel(p), "sha256": sha256_file(p)} for name, p in inputs.items()
        },
        "outputs": sorted(rel(p) for p in outputs),
    }


def to_float(v, default=None):
    if v is None or v == "":
        return default
    try:
        return float(v)
    except ValueError:
        return default
