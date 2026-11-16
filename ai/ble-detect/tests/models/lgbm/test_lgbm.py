"""lgbm 탐지기 테스트(합성 파이프라인, data_status=synthetic). 성능이 아니라 계약·재현성 확인."""

from __future__ import annotations

import numpy as np
import pytest

from bledetect.models import create
from bledetect.schema import ABSTAIN, GLASSES, OTHER
from bledetect.windows import load_windowset

SMALL = {"n_trials": 2, "num_boost_round": 40, "early_stopping_rounds": 10, "predict_n_jobs": 2,
         "base_params": {"learning_rate": 0.1, "num_leaves": 15, "min_data_in_leaf": 5, "feature_fraction": 0.9,
                         "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 1.0, "max_bin": 63, "spw": "sqrt"}}


def _fit(cfg, tmp_path, over=None, train=None):
    tr = train if train is not None else load_windowset(cfg, "default", "train")
    va = load_windowset(cfg, "default", "val")
    det = create("lgbm", {**SMALL, **(over or {})})
    rep = det.fit(tr, va, {**det.cfg, "lgbm_n_jobs": 2, "window": cfg["window"], "alert": cfg["alert"]}, tmp_path)
    return det, rep, va


@pytest.fixture(scope="module")
def fitted(synth_pipeline, tmp_path_factory):
    return _fit(synth_pipeline, tmp_path_factory.mktemp("lgbm_fit"))


def test_fit_report_and_artifacts(fitted, tmp_path):
    det, rep, _ = fitted
    for k in ("budget", "seed", "params", "chosen_threshold"):
        assert k in rep
    assert rep["budget"]["n_trials"] == 2
    assert rep["params"]["deterministic"] is True and rep["params"]["num_threads"] <= 8
    ch = rep["chosen_threshold"]
    assert ch["t_lo"] <= ch["t_hi"]
    d = det.describe()
    assert d["score_type"] == "uncalibrated_lgbm_prob" and d["model_size_bytes"] > 0
    assert det.uses_label_source is False


def test_save_load_roundtrip_identical_scores(fitted, tmp_path):
    from bledetect.models.lgbm.detector import Detector
    det, _, va = fitted
    det.save(tmp_path / "model")
    det2 = Detector.load(tmp_path / "model")
    a = np.array([p.raw_score for p in det.predict(va.as_batch())])
    b = np.array([p.raw_score for p in det2.predict(va.as_batch())])
    assert np.array_equal(a, b)
    assert [p.pred_class for p in det.predict(va.as_batch())] == [p.pred_class for p in det2.predict(va.as_batch())]
    assert (det2.t_hi, det2.t_lo) == (det.t_hi, det.t_lo)


def test_single_window_predict(fitted):
    det, _, va = fitted
    full = det.predict(va.as_batch())
    one = det.predict(va.as_batch().slice(3, 4))
    assert len(one) == 1
    p = one[0]
    assert p.pred_class in (GLASSES, OTHER, ABSTAIN) and p.score_type == "uncalibrated_lgbm_prob"
    assert p.raw_score == full[3].raw_score and p.src_key == full[3].src_key
    assert det.predict(va.as_batch().slice(0, 0)) == []


def test_same_seed_same_model(synth_pipeline, tmp_path):
    d1, _, _ = _fit(synth_pipeline, tmp_path / "a")
    d2, _, _ = _fit(synth_pipeline, tmp_path / "b")
    assert d1.booster.model_to_string() == d2.booster.model_to_string()
    assert (d1.t_hi, d1.t_lo) == (d2.t_hi, d2.t_lo)


@pytest.mark.parametrize("bad", ["src_key_hash", "rssi_mean", "name_pattern_hit", "receiver_id_code"])
def test_denylisted_feature_rejected(synth_pipeline, tmp_path, bad):
    tr = load_windowset(synth_pipeline, "default", "train")
    tr.tabular = tr.tabular.assign(**{bad: np.zeros(len(tr), np.float32)})
    with pytest.raises(ValueError, match="금지 특징"):
        _fit(synth_pipeline, tmp_path, train=tr)


def test_categorical_mismatch_recast(fitted):
    """예측 입력의 범주 순서가 달라도 학습 때 범주 목록으로 다시 맞춰 같은 점수가 나온다."""
    import pandas as pd
    det, _, va = fitted
    b = va.as_batch().slice(0, 50)
    base = [p.raw_score for p in det.predict(b)]
    c = next(iter(det.categories))
    tab = b.tabular.copy()
    tab[c] = pd.Categorical(tab[c].astype(object), categories=list(reversed(det.categories[c])))
    b.tabular = tab
    assert [p.raw_score for p in det.predict(b)] == base
