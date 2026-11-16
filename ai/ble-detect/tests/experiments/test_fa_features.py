"""FA 실험용 특징 플래그(features.history_s, features.rssi_spread): 기본 끔 = 기존과 같음, 인과성, 토큰 순열 불변,
오프라인 == 실시간 버퍼, 정답 근거 미사용. docs/FA_EXPERIMENTS.md E4·E5."""

import numpy as np
import pandas as pd
import pytest

from bledetect.config import load_config
from bledetect.features import NUMERIC_COMMON, NUMERIC_HISTORY, Featurizer
from bledetect.schema import check_feature_names
from tests.common.test_features import _random_session

CFG = load_config()
HIST = {"history_s": 60}


def _fitted(df, **feat):
    f = Featurizer(CFG["window"], {**CFG["features"], "vocab_min_count": 1, **feat})
    f.fit([df])
    return f


def _key(out):
    return list(zip(out["src_key"].astype(str), out["window_end"]))


def test_flags_off_by_default_and_identical():
    df = _random_session(11)
    a = _fitted(df)
    assert a.history_ms == 0 and not a.rssi_spread
    assert a.numeric_features == list(NUMERIC_COMMON)
    d = a.to_dict()
    assert "history_s" not in d and "rssi_spread" not in d
    b = _fitted(df, **HIST, use_rssi=True, rssi_spread=True)
    oa, ob = a.transform_session(df, 120_000), b.transform_session(df, 120_000)
    assert _key(oa) == _key(ob)
    # 기본 열은 플래그와 무관하게 비트 단위로 같다
    pd.testing.assert_frame_equal(oa["tabular"], ob["tabular"][list(oa["tabular"].columns)])
    assert set(NUMERIC_HISTORY) <= set(ob["tabular"].columns) and "rssi_rx_spread_db" in ob["tabular"].columns


def test_history_causality_future_obs_do_not_change_past():
    df = _random_session(12, dur=200_000, n=5000)
    f = _fitted(df, **HIST)
    cut = 120_000
    a = f.transform_session(df, 200_000)
    df2 = df.copy()
    fut = df2["t_aligned_ms"] > cut
    df2.loc[fut, "pdu_type"] = "ADV_SCAN_IND"
    df2.loc[fut, "company_id"] = None
    df2.loc[fut, "tx_power_dbm"] = np.nan
    extra = df2[fut].copy()
    extra["t_aligned_ms"] += 3
    df2 = pd.concat([df2, extra]).sort_values(["t_aligned_ms", "receiver_id"], kind="stable").reset_index(drop=True)
    b = f.transform_session(df2, 200_000)
    ka = {k: i for i, k in enumerate(_key(a)) if k[1] <= cut}
    kb = {k: i for i, k in enumerate(_key(b)) if k[1] <= cut}
    assert ka.keys() == kb.keys() and len(ka) > 100
    ia, ib = list(ka.values()), [kb[k] for k in ka]
    pd.testing.assert_frame_equal(a["tabular"].iloc[ia].reset_index(drop=True),
                                  b["tabular"].iloc[ib].reset_index(drop=True))
    # 미래 교란이 이후 창의 이력 특징은 실제로 바꾼다(검사가 헛돌지 않음)
    late = [i for i, k in enumerate(_key(a)) if k[1] > cut + 5_000]
    assert len(late) > 0


def test_history_token_permutation_invariance():
    df = _random_session(13)
    f = _fitted(df, **HIST)
    a = f.transform_session(df, 120_000)
    keys = sorted(df["src_key"].unique())
    perm = dict(zip(keys, keys[::-1]))
    df2 = df.copy()
    df2["src_key"] = df2["src_key"].map(perm)
    b = f.transform_session(df2, 120_000)
    inv = {v: k for k, v in perm.items()}
    kb = {(inv[s], e): i for i, (s, e) in enumerate(_key(b))}
    ib = [kb[k] for k in _key(a)]
    pd.testing.assert_frame_equal(a["tabular"].reset_index(drop=True), b["tabular"].iloc[ib].reset_index(drop=True))


def test_history_offline_equals_bounded_buffer():
    """실시간 버퍼(history + cap 만 보관)로 한 틱씩 계산해도 오프라인과 비트 단위로 같다."""
    df = _random_session(14, dur=150_000, n=4000)
    f = _fitted(df, **HIST, use_rssi=True, rssi_spread=True)
    off = f.transform_session(df, 150_000)
    keep = max(f.p.window_ms, f.history_ms) + f.p.cap_ms
    idx = {k: i for i, k in enumerate(_key(off))}
    n_checked = 0
    for end in range(70_000, 150_001, 7_000):
        buf = df[(df["t_aligned_ms"] > end - keep) & (df["t_aligned_ms"] <= end)]
        on = f.transform_at(buf, end)
        rows = [idx[k] for k in _key(on)]
        pd.testing.assert_frame_equal(off["tabular"].iloc[rows].reset_index(drop=True),
                                      on["tabular"].reset_index(drop=True))
        n_checked += len(rows)
    assert n_checked > 50


def test_history_values_and_label_source_unused():
    # 한 토큰, 한 수신기, 1 s 간격 맨 ADV_IND 30 회 → 나이·간격·맨 비율이 정확
    rows = [{"t_aligned_ms": 1000 * i, "src_key": "00000000aaaa0001", "receiver_id": "R1", "pdu_type": "ADV_IND",
             "company_id": None, "service_uuids": None, "tx_power_dbm": np.nan, "name_pattern_id": None,
             "rssi_dbm": -60, "is_exact_dup": False} for i in range(1, 31)]
    df = pd.DataFrame(rows)
    f = _fitted(df, **HIST)
    o = f.transform_session(df, 30_000)
    r = o["tabular"].iloc[list(o["window_end"]).index(30_000)]
    assert r["hist_age_ms"] == 29_000 and r["hist_n_obs_max_rx"] == 30
    assert r["hist_gap_mean_ms"] == 1000 and r["hist_gap_cv"] == 0 and r["hist_gap_min_ms"] == 1000
    assert r["hist_bare_frac"] == 1 and r["hist_n_pdu_types"] == 1 and r["hist_sig_change_rate"] == 0
    df2 = df.assign(name_pattern_id="x01", rssi_dbm=-30)
    pd.testing.assert_frame_equal(o["tabular"], f.transform_session(df2, 30_000)["tabular"])
    assert check_feature_names(list(NUMERIC_HISTORY)) == []


def test_rssi_spread_requires_use_rssi_and_value():
    with pytest.raises(ValueError):
        Featurizer(CFG["window"], {**CFG["features"], "rssi_spread": True})
    rows = []
    for i in range(1, 11):
        for rx, rs in (("R1", -50), ("R2", -70)):
            rows.append({"t_aligned_ms": 1000 * i, "src_key": "00000000aaaa0002", "receiver_id": rx,
                         "pdu_type": "ADV_IND", "company_id": None, "service_uuids": None, "tx_power_dbm": np.nan,
                         "name_pattern_id": None, "rssi_dbm": rs, "is_exact_dup": False})
    df = pd.DataFrame(rows)
    f = _fitted(df, use_rssi=True, rssi_spread=True)
    o = f.transform_session(df, 10_000)
    assert o["tabular"]["rssi_rx_spread_db"].iloc[-1] == 20
    assert check_feature_names(["rssi_rx_spread_db"], use_rssi=True) == []
    assert check_feature_names(["rssi_rx_spread_db"]) == ["rssi_rx_spread_db"]
