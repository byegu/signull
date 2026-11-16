"""광고 지문 규칙 탐지기(rule / rule_noname). docs/CONTRACT.md §8.

규칙 정의는 `configs/rules/*.yaml`(외부 파일)이고 이 클래스는 엔진(`engine.py`)을 묶어 Detector 계약을 맞춘다.

- 점수 `raw_score` = 맞은 GLASSES 규칙 가중치 합 − 맞은 OTHER 규칙 가중치 합(`rule_match_strength`). 확률이 아니다.
- 맞은 규칙이 없으면 ABSTAIN(설정 `no_match`), GLASSES 근거가 임계값에 못 미치고 반대 근거도 없으면 ABSTAIN
  (설정 `below_threshold`).
- `fit` 은 학습하지 않는다. 규칙은 TRAIN 분할에서 미리 유도해 규칙 파일 provenance 에 적었고, fit 은
  (1) TRAIN 창에서 규칙별 적중을 다시 세어 보고하고 (2) VAL 창에서만 조정 변수·임계값 조합을 고른다.
- `use_name_pattern=False`(rule_noname)면 name_pattern_id 규칙을 싣지 않고 그 열을 읽지도 않는다 →
  `uses_label_source=False`. 이름 패턴 규칙이 실리면 `uses_label_source=True`(평가표 CIRCULAR).
"""

from __future__ import annotations

import itertools
import json
import time
from pathlib import Path

import numpy as np
import yaml

from bledetect.config import ROOT
from bledetect.interface import Detector as Base
from bledetect.interface import WindowBatch, WindowSet
from bledetect.schema import GLASSES

from .engine import ObsCounter, RuleSet, decide, describe_rules, evaluate_rules, evidence_json, parse_rules

SCORE_TYPE = "rule_match_strength"


class Detector(Base):
    """외부 YAML 규칙을 창마다 평가하는 탐지기. 학습 매개변수 없음 — VAL 에서 조정 변수·임계값만 고른다."""
    model_id = "rule"
    version = "0.1.0"
    needs_training = True   # 학습은 없지만 VAL 탐색을 학습 잠금 아래에서 돌린다

    def __init__(self, cfg: dict | None = None, rule_docs: list[dict] | None = None):
        super().__init__(cfg)
        self.use_name_pattern = bool(self.cfg.get("use_name_pattern", True))
        self.no_match = str(self.cfg.get("no_match", "ABSTAIN")).upper()
        self.below_threshold = str(self.cfg.get("below_threshold", "ABSTAIN")).upper()
        self.with_evidence = bool(self.cfg.get("evidence", True))
        files = self.cfg.get("rule_files") or ["configs/rules/x01_ultra.yaml"]
        if rule_docs is None:
            rule_docs = [{"source": str(f), "doc": yaml.safe_load((ROOT / f).read_text(encoding="utf-8"))}
                         for f in files]
        self.rule_docs = rule_docs
        self.rules = self._build(rule_docs)
        self.params = self.rules.default_params()
        self.threshold = float(self.cfg.get("threshold", 1.0))
        self.uses_label_source = self.rules.uses_label_source
        self._counter = ObsCounter(self.rules)

    def _build(self, docs: list[dict]) -> RuleSet:
        out = RuleSet([], {}, [], [], [])
        for d in docs:
            rs = parse_rules(d["doc"], self.use_name_pattern, d["source"])
            if {r.id for r in out.rules} & {r.id for r in rs.rules}:
                raise ValueError("규칙 id 중복")
            out.rules += rs.rules
            out.tunables.update(rs.tunables)
            out.references += rs.references
            out.sources += rs.sources
            out.skipped += rs.skipped
        return out

    # ------------------------------------------------------------ 학습(VAL 선택)

    def _rule_coverage(self, ws: WindowSet, counts, params: dict) -> dict:
        out = evaluate_rules(self.rules, counts, ws.tabular, params)
        y = ws.y_binary.astype(bool)
        rep = {}
        for j, r in enumerate(self.rules.rules):
            m = out.matched[:, j]
            rep[r.id] = {"glasses_windows_matched": int((m & y).sum()), "glasses_windows": int(y.sum()),
                         "other_windows_matched": int((m & ~y).sum()), "other_windows": int((~y).sum())}
        return rep

    def fit(self, train: WindowSet, val: WindowSet, cfg: dict, run_dir: Path) -> dict:
        t0 = time.time()
        seed = int(cfg.get("seed", self.cfg.get("seed", 0)) or 0)
        tr_counts = self._counter.count(train.as_batch())
        train_cov = self._rule_coverage(train, tr_counts, self.params)
        t_tr = time.time() - t0

        va_counts = self._counter.count(val.as_batch())
        y = val.y_binary.astype(bool)
        names = sorted(self.rules.tunables)
        grids = [list(self.rules.tunables[k]["candidates"]) for k in names]
        thr_cands = [float(t) for t in self.cfg.get("threshold_candidates", [0.5, 1.0, 1.5, 2.0])]
        cache: dict = {}
        trials = []
        for combo in itertools.product(*grids) if names else [()]:
            params = dict(zip(names, combo))
            out = evaluate_rules(self.rules, va_counts, val.tabular, params, cache)
            for thr in thr_cands:
                _, _, pred = decide(out, thr, self.no_match, self.below_threshold)
                pg = pred == GLASSES
                tp, fp, fn = int((pg & y).sum()), int((pg & ~y).sum()), int((~pg & y).sum())
                p = tp / (tp + fp) if tp + fp else 0.0
                r = tp / (tp + fn) if tp + fn else 0.0
                f1 = 2 * p * r / (p + r) if p + r else 0.0
                trials.append({"params": params, "threshold": thr, "f1_abstain_as_miss": f1, "precision": p,
                               "recall_abstain_as_miss": r, "tp": tp, "fp": fp,
                               "abstain_rate": float((pred == "ABSTAIN").mean())})
        # 기준: VAL 안경 창 F1(기권=놓침) 최대 → 오탐 적은 쪽 → 탐색 순서(기본값 우선 정렬)
        best = max(enumerate(trials), key=lambda it: (round(it[1]["f1_abstain_as_miss"], 6), -it[1]["fp"], -it[0]))[1]
        self.params = dict(best["params"])
        self.threshold = float(best["threshold"])
        val_cov = self._rule_coverage(val, va_counts, self.params)
        rep = {
            "budget": {"wall_s": round(time.time() - t0, 2), "train_count_s": round(t_tr, 2),
                       "n_candidates": len(trials), "n_param_combos": len(trials) // max(len(thr_cands), 1),
                       "n_thresholds": len(thr_cands), "epochs": 0, "trees": 0},
            "seed": seed,
            "params": {"tunables": self.params, "use_name_pattern": self.use_name_pattern, "no_match": self.no_match,
                       "below_threshold": self.below_threshold, "rules": describe_rules(self.rules),
                       "skipped_rules": self.rules.skipped, "rule_sources": self.rules.sources},
            "chosen_threshold": {"value": self.threshold, "score_type": SCORE_TYPE,
                                 "criterion": "VAL 안경 창 F1(기권=놓침) 최대, 동률이면 VAL 오탐 창 수 최소",
                                 "val": {k: best[k] for k in ("f1_abstain_as_miss", "precision",
                                                              "recall_abstain_as_miss", "tp", "fp", "abstain_rate")}},
            "rule_coverage_train": train_cov,
            "rule_coverage_val": val_cov,
            "uses_label_source": self.uses_label_source,
            "note": "규칙은 TRAIN 에서 유도(규칙 파일 provenance). 조정 변수·임계값은 VAL 로만 선택. 시험 세트는 보지 않음.",
        }
        if run_dir is not None:
            Path(run_dir).mkdir(parents=True, exist_ok=True)
            (Path(run_dir) / "rule_val_trials.json").write_text(json.dumps(trials, ensure_ascii=False, indent=1),
                                                                encoding="utf-8")
        return rep

    # ------------------------------------------------------------ 예측

    def predict(self, batch: WindowBatch, force_generic: bool = False):
        t = time.perf_counter()
        counts = self._counter.count(batch, force_generic=force_generic)
        out = evaluate_rules(self.rules, counts, batch.tabular, self.params)
        score, abst, _ = decide(out, self.threshold, self.no_match, self.below_threshold)
        ev = [evidence_json(self.rules, counts, out, i) for i in range(len(batch))] if self.with_evidence else None
        ms = (time.perf_counter() - t) * 1000
        return self.make_predictions(batch, score, self.threshold, SCORE_TYPE, ms, abstain=abst, evidence=ev)

    # ------------------------------------------------------------ 저장

    def save(self, path: Path) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)
        d = {"model_id": self.model_id, "version": self.version, "cfg": self.cfg, "params": self.params,
             "threshold": self.threshold, "rule_docs": self.rule_docs}  # 규칙 원문 사본(파일이 바뀌어도 재현)
        (Path(path) / "detector.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Detector":
        d = json.loads((Path(path) / "detector.json").read_text(encoding="utf-8"))
        obj = cls(d["cfg"], rule_docs=d["rule_docs"])
        obj.params = d["params"]
        obj.threshold = float(d["threshold"])
        obj.model_id = d.get("model_id", cls.model_id)
        return obj

    def describe(self) -> dict:
        n_cond = sum(len(r.conditions) for r in self.rules.rules)
        size = len(json.dumps(self.rule_docs, ensure_ascii=False).encode("utf-8"))
        return {"model_id": self.model_id, "version": self.version, "param_count": n_cond + len(self.params) + 1,
                "model_size_bytes": size, "score_type": SCORE_TYPE, "uses_label_source": self.uses_label_source,
                "n_rules": len(self.rules.rules), "threshold": self.threshold, "tunables": self.params}
