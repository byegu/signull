"""공통 시험 설정: glasspipe 와 ../ble-detect(bledetect)를 import 경로에 넣는다(pyproject pythonpath 보완)."""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for p in (_ROOT, _ROOT.parent / "ble-detect"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
