"""TCN 탐지기 테스트: 인과성, 수용 영역, pad≠비관측, 저장/불러오기, 창 하나 예측, seed 재현성(합성 데이터)."""

from __future__ import annotations

import numpy as np
import pytest
import torch

from bledetect.models.tcn.detector import SCORE_TYPE, Detector
from bledetect.models.tcn.net import TCNNet, dilations_for, receptive_field
from bledetect.schema import ABSTAIN, GLASSES, OTHER

SMALL = {"search": [{"channels": 24, "lr": 0.003, "dropout": 0.1}], "max_epochs": 2, "patience": 1}


def _net(T=10, c=24, seed=0):
    torch.manual_seed(seed)
    n = TCNNet(12, T, c, 3, 0.0)
    n.eval()
    return n


def test_causality_per_step():
    net = _net()
    g = torch.Generator().manual_seed(1)
    x = torch.randn(4, 10, 12, generator=g)
    base = net(x).detach()
    for t in range(10):
        x2 = x.clone()
        x2[:, t, :] += torch.randn(4, 12, generator=g) * 3
        out = net(x2).detach()
        assert torch.equal(out[:, :t], base[:, :t]), f"step {t} 교란이 이전 출력을 바꿈"
        assert not torch.allclose(out[:, t], base[:, t])


@pytest.mark.parametrize("T", [1, 5, 10, 13, 14, 20, 30])
def test_receptive_field_formula_and_assert(T):
    d = dilations_for(T, 3)
    assert d == [2 ** i for i in range(len(d))]
    rf = receptive_field(3, d)
    assert rf == 1 + 2 * 2 * sum(d) and rf >= T
    if len(d) > 1:  # 최소성: 블록 하나 적으면 T 미만
        assert receptive_field(3, d[:-1]) < T
    net = TCNNet(12, T, 24, 3, 0.0)
    assert net.rf == rf and net.dilations == d


def test_receptive_field_empirical():
    """마지막 출력의 입력 기울기가 0 이 아닌 시점 수 = 공식 RF (T 보다 긴 입력으로 측정)."""
    net = _net(T=10)
    assert net.dilations == [1, 2] and net.rf == 13
    L = 30
    x = torch.randn(2, L, 12, requires_grad=True)
    net(x)[:, -1].sum().backward()
    nz = (x.grad.abs().sum(dim=(0, 2)) > 0).nonzero().flatten()
    assert int(nz.min()) == L - net.rf and int(nz.max()) == L - 1


def test_pad_distinct_from_nonobservation():
    det = Detector(SMALL)
    det.net, det.T, det.in_ch = _net(), 10, 12
    det.norm = {"tsl_mean": 0.5, "tsl_std": 0.3}
    seq = np.zeros((2, 10, 9), np.float32)
    mask = np.zeros((2, 10), np.float32)
    mask[:, 5:] = 1
    seq[:, 5:, 0] = 1.0
    tsl = np.ones((2, 10), np.float32)
    tsl[:, 5:] = 0.05
    pad = np.zeros((2, 10), np.float32)
    pad[0, :5] = 1  # 0번: 앞 5칸은 세션 시작 전(패딩), 1번: 앞 5칸은 실제 비관측
    x = det._inputs(seq, mask, tsl, pad)
    assert x.shape == (2, 10, 12)
    assert np.array_equal(x[0, :, :11], x[1, :, :11]) and x[0, 0, 11] == 1 and x[1, 0, 11] == 0
    lg = det._logits_arrays(seq, mask, tsl, pad)
    assert lg[0] != lg[1]


@pytest.fixture(scope="module")
def fitted(synth_pipeline, tmp_path_factory):
    from bledetect.windows import load_windowset
    cfg = synth_pipeline
    tr = load_windowset(cfg, "default", "train")
    va = load_windowset(cfg, "default", "val")
    det = Detector(SMALL)
    rep = det.fit(tr, va, {"resources": cfg["resources"], "window": cfg["window"]}, tmp_path_factory.mktemp("tcn"))
    return det, rep, tr, va, cfg


def test_fit_report_and_describe(fitted):
    det, rep, *_ = fitted
    for k in ("budget", "seed", "params", "chosen_threshold", "param_count", "architecture"):
        assert k in rep
    assert 5000 <= rep["param_count"] <= 30000
    assert rep["architecture"]["receptive_field"] == 13 and rep["architecture"]["dilations"] == [1, 2]
    d = det.describe()
    assert d["score_type"] == SCORE_TYPE == "uncalibrated_softmax"
    assert d["param_count"] == rep["param_count"] and d["model_size_bytes"] > 0 and d["receptive_field"] == 13
    assert "single_window_ms" in d["latency"] and "batch_ms" in d["latency"]


def test_save_load_identical_and_single_window(fitted, tmp_path):
    det, _, _, va, _ = fitted
    b = va.as_batch().slice(0, min(500, len(va)))
    p1 = det.predict(b)
    det.save(tmp_path / "m")
    det2 = Detector.load(tmp_path / "m")
    p2 = det2.predict(b)
    assert [p.raw_score for p in p1] == [p.raw_score for p in p2]
    assert [p.pred_class for p in p1] == [p.pred_class for p in p2]
    one = det2.predict(va.as_batch().slice(3, 4))
    assert len(one) == 1 and one[0].pred_class in (GLASSES, OTHER, ABSTAIN)
    assert one[0].raw_score == pytest.approx(p1[3].raw_score, abs=1e-6)
    assert all(0.0 <= p.raw_score <= 1.0 for p in p1)


def test_seed_reproducible(fitted, tmp_path):
    det, rep, tr, va, cfg = fitted
    det2 = Detector(SMALL)
    rep2 = det2.fit(tr, va, {"resources": cfg["resources"], "window": cfg["window"]}, tmp_path)
    for a, b in zip(det.net.state_dict().values(), det2.net.state_dict().values()):
        assert torch.equal(a, b)
    assert rep2["chosen_threshold"]["value"] == rep["chosen_threshold"]["value"]
    assert [h["train_loss"] for h in rep2["search"][0]["history"]] == [h["train_loss"] for h in rep["search"][0]["history"]]


def test_window_length_mismatch_rejected(fitted):
    det, *_ = fitted
    b = fitted[3].as_batch().slice(0, 2)
    b.seq = np.zeros((2, 7, b.seq.shape[2]), np.float32)
    with pytest.raises(ValueError):
        det.predict(b)
