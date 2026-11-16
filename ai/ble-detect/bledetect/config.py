"""설정 읽기. 모든 상대 경로는 ai/ble-detect 루트 기준이다."""

from __future__ import annotations

import copy
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent  # ai/ble-detect


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> dict:
    """기본 설정(configs/base.yaml)에 path 의 YAML 과 overrides 를 덮어쓴 dict 를 돌려준다.

    paths.* 는 절대 경로 문자열로 바꿔 둔다. resources 키에 configs/resources.yaml 을 넣는다.
    """
    cfg = yaml.safe_load((ROOT / "configs" / "base.yaml").read_text(encoding="utf-8"))
    if path:
        cfg = _merge(cfg, yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})
    if overrides:
        cfg = _merge(cfg, overrides)
    res_path = ROOT / "configs" / "resources.yaml"
    cfg.setdefault("resources", yaml.safe_load(res_path.read_text(encoding="utf-8")))
    for k, v in cfg["paths"].items():
        p = Path(os.path.expanduser(str(v)))
        cfg["paths"][k] = str(p if p.is_absolute() else (ROOT / p))
    return cfg


def data_dir(cfg: dict) -> Path:
    return Path(cfg["paths"]["data_dir"])


def runs_dir(cfg: dict) -> Path:
    return Path(cfg["paths"]["runs_dir"])


def load_model_config(model: str) -> dict:
    """configs/models/<model>.yaml (없으면 빈 dict)."""
    p = ROOT / "configs" / "models" / f"{model}.yaml"
    if not p.exists():
        return {}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
