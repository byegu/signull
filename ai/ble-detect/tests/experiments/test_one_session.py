"""1세션 보정 실험(S15P31B104-236) 추가 특징·평가 도구 테스트(합성 관측, 실측 데이터 불필요)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from experiments.one_session import extra


def _obs(rows):
    return pd.DataFrame(rows, columns=["src_key", "receiver_id", "t_rx_dev_ms", "t_aligned_ms", "is_exact_dup"])


def _periodic(src, rx, start, period, n, keep_every=1, jitter=0, seed=0, offset=0):
    rng = np.random.default_rng(seed)
    t = start
    rows = []
    for i in range(n):
        t += period + (int(rng.integers(0, jitter + 1)) if jitter else 0)
        if i % keep_every == 0:
            rows.append((src, rx, t, t - offset, False))
    return rows


def test_gap_events_per_receiver_and_cap():
    rows = _periodic("a", "R1", 0, 1005, 5) + _periodic("a", "R2", 300, 1005, 5) + [("a", "R1", 30_000, 30_000, False)]
    ev = extra.gap_events(_obs(rows), cap_ms=10_000)
    # 수신기 안 연속 쌍만(4 + 4), cap 넘는 간격(약 25 s)은 빠짐
    assert len(ev) == 8
    assert set(ev["g"]) == {1005}


def test_gap_events_skip_exact_dup():
    rows = _periodic("a", "R1", 0, 1000, 3)
    rows.append(("a", "R1", rows[-1][2], rows[-1][3], True))
    ev = extra.gap_events(_obs(rows), cap_ms=10_000)
    assert len(ev) == 2 and (ev["g"] > 0).all()


def test_period_match_multiple_of_period_and_reject_other_interval():
    pstar = 1005.0
    # 대상: 1005 ms 주기, 수신기가 두 번에 한 번만 받음(간격 2010) → 정수배라 일치
    tgt = _periodic("tgt", "R1", 0, 1005, 20, keep_every=2)
    # 닮은 기기: 1027.5 ms 근처(1027) 주기 → 불일치
    oth = _periodic("oth", "R1", 0, 1027, 20)
    # 짧은 주기 기기: 100 ms → short
    fast = _periodic("fast", "R1", 0, 100, 50)
    ev = extra.gap_events(_obs(tgt + oth + fast), cap_ms=10_000)
    src = np.array(["tgt", "oth", "fast"])
    ends = np.array([20_000, 20_000, 5_000])
    f = extra.period_features(ev, src, ends, 10_000, pstar)
    assert f["per_match_frac"][0] == pytest.approx(1.0)
    assert f["per_match_frac"][1] < 0.2
    assert f["per_short_frac"][2] == pytest.approx(1.0)
    assert f["per_resid_mean"][0] < 1.0


def test_period_features_causal():
    """창 끝 뒤 관측을 바꿔도 그 창 특징은 같다."""
    pstar = 1005.0
    base = _periodic("a", "R1", 0, 1005, 30)
    ev1 = extra.gap_events(_obs(base), cap_ms=10_000)
    changed = [r for r in base if r[3] <= 12_000] + [("a", "R1", 12_500, 12_500, False), ("a", "R1", 13_100, 13_100, False)]
    ev2 = extra.gap_events(_obs(changed), cap_ms=10_000)
    src, ends = np.array(["a"]), np.array([12_000])
    f1 = extra.period_features(ev1, src, ends, 10_000, pstar)
    f2 = extra.period_features(ev2, src, ends, 10_000, pstar)
    for k in f1:
        np.testing.assert_array_equal(f1[k], f2[k])


def test_period_features_no_gap_is_nan():
    f = extra.period_features(extra.gap_events(_obs(_periodic("a", "R1", 0, 1005, 1)), 10_000),
                              np.array(["a"]), np.array([5_000]), 10_000, 1005.0)
    assert f["per_n"][0] == 0 and np.isnan(f["per_match_frac"][0])


def test_rssi_rank_same_tick_only():
    tab = pd.DataFrame({"window_end": [1000, 1000, 1000, 2000], "rssi_max_rx": [-90, -50, -70, -95]})
    r = extra.rssi_rank(tab)
    assert r[1] == pytest.approx(1.0) and r[0] == pytest.approx(1 / 3) and r[3] == pytest.approx(1.0)
