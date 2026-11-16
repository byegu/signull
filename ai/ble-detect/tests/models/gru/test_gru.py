"""GRU 탐지기 시험: 인과성, 패딩≠비관측, 저장/불러오기, 창 1개 예측, 같은 seed 재현.

합성 파이프라인(tests/conftest.py 의 synth_pipeline, data_status=synthetic) 위에서 아주 짧게 학습한다 — 성능 시험 아님.
"""

import numpy as np
import pytest
import torch

from bledetect.models import create
from bledetect.models.gru.detector import Detector, choose_threshold, stratified_val_subsample
from bledetect.models.gru.net import GRUNet, build_inputs
from bledetect.windows import load_windowset

TINY = {"search": [{"hidden": 48, "lr": 0.003}], "max_epochs": 2, "patience": 1, "val_es_neg_max": 10**9,
        "seed": 11}


def _fit(cfg, tmp, over=None):
    det = create("gru", {**TINY, **(over or {})})
    tr = load_windowset(cfg, "default", "train")
    va = load_windowset(cfg, "default", "val")
    rep = det.fit(tr, va, {}, tmp)
    return det, rep, va


@pytest.fixture(scope="module")
def trained(synth_pipeline, tmp_path_factory):
    torch.set_num_threads(2)
    return _fit(synth_pipeline, tmp_path_factory.mktemp("gru_run"))


def _stats(F):
    return {"seq_mean": [0.0] * F, "seq_std": [1.0] * F, "tsl_mean": 0.5, "tsl_std": 0.3}


def test_causality_prefix_and_future_independence():
    torch.manual_seed(0)
    net = GRUNet(12, 48).eval()
    x = torch.randn(4, 10, 12)
    with torch.no_grad():
        full = net.hidden_states(x)
        for k in range(1, 10):
            pre = net.hidden_states(x[:, :k])
            torch.testing.assert_close(pre, full[:, :k], rtol=0, atol=1e-6)
            x2 = x.clone()
            x2[:, k:] = torch.randn_like(x2[:, k:]) * 5   # k 이후 칸 변경 → 1..k 칸 은닉 상태는 그대로
            torch.testing.assert_close(net.hidden_states(x2)[:, :k], full[:, :k], rtol=0, atol=1e-6)
        # 마지막 칸 변경 → 출력이 바뀐다(마지막 칸 은닉 상태를 통해서만)
        x3 = x.clone()
        x3[:, -1] += 1.0
        h3 = net.hidden_states(x3)
        torch.testing.assert_close(h3[:, :-1], full[:, :-1], rtol=0, atol=1e-6)
        assert not torch.allclose(net(x3), net(x))
    assert net.gru.bidirectional is False


def test_pad_vs_unobserved_inputs_and_outputs():
    T, F = 10, 9
    seq = np.zeros((2, T, F), np.float32)
    mask = np.zeros((2, T), np.float32)
    tsl = np.ones((2, T), np.float32)
    pad = np.zeros((2, T), np.float32)
    mask[:, 5:] = 1
    seq[:, 5:] = 0.7
    tsl[:, 5:] = 0.0
    pad[0, :5] = 1                       # 창 0: 앞 5칸 패딩(세션 시작 전), 창 1: 앞 5칸 실제 비관측
    x = build_inputs(seq, mask, tsl, pad, _stats(F))
    assert x.shape == (2, T, F + 3)
    assert np.all(x[0, :5, :-1] == 0) and np.all(x[0, :5, -1] == 1)      # 패딩: pad 채널 외 0
    assert np.all(x[1, :5, -1] == 0) and np.all(x[1, :5, F + 1] != 0)    # 비관측: tsl 값 있음, pad 0
    assert not np.allclose(x[0], x[1])
    torch.manual_seed(0)
    net = GRUNet(F + 3, 48).eval()
    with torch.no_grad():
        o = net(torch.from_numpy(x))
    assert not torch.allclose(o[0], o[1])


def test_save_load_identical(trained, tmp_path):
    det, _, va = trained
    b = va.as_batch().slice(0, min(500, len(va)))
    det.save(tmp_path / "m")
    det2 = Detector.load(tmp_path / "m")
    s1, s2 = det.scores(b), det2.scores(b)
    np.testing.assert_array_equal(s1, s2)
    p1, p2 = det.predict(b), det2.predict(b)
    assert [p.pred_class for p in p1] == [p.pred_class for p in p2]
    assert det2.threshold == det.threshold and det2.abstain_lo == det.abstain_lo


def test_single_window_predict_and_describe(trained):
    det, rep, va = trained
    preds = det.predict(va.as_batch().slice(3, 4))
    assert len(preds) == 1
    p = preds[0]
    assert p.score_type == "uncalibrated_softmax" and 0.0 <= p.raw_score <= 1.0
    assert p.window_end == int(va.meta["window_end"].iat[3])
    d = det.describe()
    assert 5000 <= d["param_count"] <= 30000 and d["model_size_bytes"] > 0
    assert d["score_type"] == "uncalibrated_softmax" and d["uses_label_source"] is False
    assert rep["param_count"] == d["param_count"]
    assert "single_window" in rep["latency_ms"] and rep["budget"]["n_configs_tried"] == 1


def test_same_seed_reproducible(trained, synth_pipeline, tmp_path):
    det, rep, va = trained
    det2, rep2, _ = _fit(synth_pipeline, tmp_path)
    b = va.as_batch()
    np.testing.assert_array_equal(det.scores(b), det2.scores(b))
    assert rep["chosen_threshold"]["threshold"] == rep2["chosen_threshold"]["threshold"]


def test_threshold_and_subsample_helpers():
    y = np.array([0, 0, 1, 0, 1, 1, 0, 0])
    s = np.array([.1, .2, .9, .3, .8, .4, .35, .05])
    r = choose_threshold(y, s, abstain_frac=0.25)
    assert r["threshold"] == pytest.approx(0.4)               # F1 최대: {0.9,0.8,0.4} 모두 양성 → F1=1
    assert r["abstain_lo"] == pytest.approx(0.3)              # 그 아래 2개(0.35, 0.3)가 기권 구간
    assert r["abstain_lo"] is not None and r["abstain_lo"] < r["threshold"]
    assert r["val_abstain_band"]["n"] <= 2
    sess = np.array(list("aabbbbcc"))
    idx = stratified_val_subsample(y, sess, neg_max=3, seed=1)
    assert set(np.flatnonzero(y)) <= set(idx.tolist())
    np.testing.assert_array_equal(idx, stratified_val_subsample(y, sess, neg_max=3, seed=1))
