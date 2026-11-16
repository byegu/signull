"""실행 기록(manifest)·데이터 버전 도우미."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np


def _default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    if isinstance(o, Path):
        return str(o)
    raise TypeError(f"not JSON serializable: {type(o)}")


def write_json(path: str | Path, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=_default), encoding="utf-8")
    os.replace(tmp, path)
    return path


def read_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def data_version(session_hashes: dict[str, str], adapter_version: str) -> str:
    """세션별 원본 SHA-256 과 어댑터 버전으로 만든 데이터 버전 해시."""
    h = hashlib.sha256(adapter_version.encode())
    for sid in sorted(session_hashes):
        h.update(f"{sid}={session_hashes[sid]}\n".encode())
    return h.hexdigest()


def hardware_info() -> dict:
    import psutil
    info = {"python": sys.version.split()[0], "platform": platform.platform(), "cpu_count": os.cpu_count(),
            "ram_gb": round(psutil.virtual_memory().total / 2**30, 1)}
    try:
        import torch
        info["torch"] = torch.__version__
        info["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            info["gpu"] = torch.cuda.get_device_name(0)
    except Exception:  # noqa: BLE001 — torch 없거나 실패해도 기록은 계속
        info["torch"] = None
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=5)
        info["nvidia_smi"] = out.stdout.strip() or None
    except Exception:  # noqa: BLE001
        info["nvidia_smi"] = None
    return info


def run_stamp() -> str:
    return time.strftime("%Y%m%dT%H%M%S")
