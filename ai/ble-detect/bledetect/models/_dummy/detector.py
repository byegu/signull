"""파이프라인 확인용 더미 탐지기. 학습 데이터의 안경 창 비율(prior)을 점수로 내거나 항상 ABSTAIN.

성능 비교 대상이 아니다. runner·평가·replay 가 끝까지 도는지 보여 주는 용도.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from bledetect.interface import Detector as Base
from bledetect.interface import WindowBatch, WindowSet


class Detector(Base):
    model_id = "_dummy"
    version = "0.1.0"
    needs_training = True
    uses_label_source = False

    def __init__(self, cfg=None):
        super().__init__(cfg)
        self.mode = self.cfg.get("mode", "prior")
        self.prior = 0.0

    def fit(self, train: WindowSet, val: WindowSet, cfg: dict, run_dir: Path) -> dict:
        self.prior = float(train.y_binary.mean()) if len(train) else 0.0
        return {"budget": {"wall_s": 0}, "seed": None, "params": {"mode": self.mode, "prior": self.prior},
                "chosen_threshold": None, "note": "더미 — 항상 같은 점수, 임계값 없음(→ 항상 OTHER 또는 ABSTAIN)"}

    def predict(self, batch: WindowBatch):
        t = time.perf_counter()
        scores = np.full(len(batch), self.prior)
        ab = np.full(len(batch), self.mode == "abstain")
        ms = (time.perf_counter() - t) * 1000
        return self.make_predictions(batch, scores, None, "constant_prior", ms, abstain=ab)

    def save(self, path: Path) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)
        (Path(path) / "detector.json").write_text(json.dumps({"cfg": self.cfg, "prior": self.prior,
                                                              "model_id": self.model_id}), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Detector":
        d = json.loads((Path(path) / "detector.json").read_text(encoding="utf-8"))
        obj = cls(d["cfg"])
        obj.prior = d["prior"]
        obj.model_id = d.get("model_id", cls.model_id)
        return obj

    def describe(self) -> dict:
        return {"model_id": self.model_id, "version": self.version, "param_count": 1, "model_size_bytes": 8,
                "score_type": "constant_prior", "uses_label_source": False}
