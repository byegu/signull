"""V1 통합 시험 공통 설정.

- `fixtures`(tests/fixtures) 를 import 경로에 넣는다.
- 분석기 프로세스 시험은 `GP_IT_PYTHON`(없으면 현재 인터프리터)으로 `python -m glasspipe` 를 띄운다.
  그 인터프리터에 paho-mqtt 가 없으면 skip 으로 표시한다(통과로 세지 않음).
- 실측 녹화 재생 시험은 `GLASSPIPE_RAW_ROOT`(기본 ~/aiglass/data/raw)가 없으면 skip.
"""
from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
PKG_ROOT = TESTS.parent
BLE_DETECT = PKG_ROOT.parent / "ble-detect"
for p in (str(TESTS), str(Path(__file__).resolve().parent), str(PKG_ROOT), str(BLE_DETECT)):
    if p not in sys.path:
        sys.path.insert(0, p)


def analyzer_python() -> str:
    return os.environ.get("GP_IT_PYTHON") or sys.executable


_PAHO: dict[str, bool] = {}


def python_has(module: str, py: str | None = None) -> bool:
    py = py or analyzer_python()
    key = f"{py}:{module}"
    if key not in _PAHO:
        r = subprocess.run([py, "-c", f"import {module}"], capture_output=True)
        _PAHO[key] = r.returncode == 0
    return _PAHO[key]


def require_module(mod: str):
    try:
        return importlib.import_module(mod)
    except ImportError as e:
        pytest.skip(f"구현 모듈 없음: {mod} ({e.__class__.__name__}: {e})")


@pytest.fixture
def need_paho():
    if not python_has("paho.mqtt.client"):
        pytest.skip(f"분석기 인터프리터에 paho-mqtt 없음({analyzer_python()}) — GP_IT_PYTHON 으로 지정")
