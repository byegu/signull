"""공통 테스트 준비: 합성 세션 → ingest → split → featurize (data_status=synthetic, 임시 디렉터리)."""

from __future__ import annotations

from pathlib import Path

import pytest

from bledetect.config import load_config

FIXTURES = Path(__file__).parent / "fixtures"


def synth_cfg(root: Path) -> dict:
    return load_config(overrides={
        "data_status": "synthetic",
        "paths": {"data_dir": str(root / "data"), "runs_dir": str(root / "runs"), "raw_root": str(root / "raw"),
                  "collectors_dir": str(root / "none"), "experiments_dir": str(root / "none")},
        "ingest": {"sessions": ["SYN-001-synthetic"], "workers": 2},
        "featurize": {"workers": 1},
        "features": {"vocab_min_count": 1},
        "sampling": {"max_train_windows_per_src": 50, "neg_pos_ratio": 5},
        "evaluate": {"bootstrap_iters": 20, "sweep_points": 5},
    })


@pytest.fixture(scope="session")
def synth_pipeline(tmp_path_factory):
    from bledetect.adapter import run_ingest
    from bledetect.split import run_split
    from bledetect.synth import write_synthetic
    from bledetect.windows import run_featurize
    root = tmp_path_factory.mktemp("syn")
    write_synthetic(root / "raw", n_sessions=6, seconds=90, seed=3)
    cfg = synth_cfg(root)
    run_ingest(cfg)
    run_split(cfg)
    run_featurize(cfg, "default")
    return cfg
