"""featurizer-1.1.0 선택 특징(광고 주기·방 안 RSSI 순위·수신기 비율, S15P31B104-236) 시험 — 합성 녹화."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from bledetect.features import FEATURIZER_VERSION, FEATURIZER_VERSION_V11, OBS_INPUT_COLUMNS, Featurizer
from bledetect.period import gap_events, merged_gap_events, period_features, rssi_rank


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    from bledetect.adapter import run_ingest
    from bledetect.config import load_config
    from bledetect.synth import write_session
    from bledetect.windows import load_session_obs
    root = tmp_path_factory.mktemp("v11")
    write_session(root / "raw" / "SYN-001-synthetic" / "live" / "a.jsonl", seed=7, seconds=120, n_rx=4)
    cfg = load_config(overrides={
        "data_status": "synthetic",
        "paths": {"data_dir": str(root / "data"), "runs_dir": str(root / "runs"), "raw_root": str(root / "raw"),
                  "collectors_dir": str(root / "none"), "experiments_dir": str(root / "none")},
        "ingest": {"sessions": ["SYN-001-synthetic"], "workers": 1}})
    run_ingest(cfg)
    df = load_session_obs(cfg, "SYN-001-synthetic/a", columns=list(OBS_INPUT_COLUMNS) + ["t_rx_dev_ms"])
    return cfg, df


def _f(cfg, df, **kw):
    fc = dict(cfg["features"]) | {"vocab_min_count": 1} | kw
    return Featurizer(cfg["window"], fc).fit([df])


V11 = {"use_rssi": True, "period_pstar_ms": 105.0, "rssi_rank": True, "n_rx_installed": 4}


def test_flags_off_is_v100_unchanged(syn):
    cfg, df = syn
    a = _f(cfg, df)
    assert a.version == FEATURIZER_VERSION and "period_pstar_ms" not in a.to_dict()
    b = _f(cfg, df, use_rssi=True, period_pstar_ms=105.0)
    assert b.version == FEATURIZER_VERSION_V11
    oa = a.transform_session(df, 120_000)
    ob = b.transform_session(df, 120_000)
    cols = list(oa["tabular"].columns)
    pd.testing.assert_frame_equal(oa["tabular"][cols].reset_index(drop=True), ob["tabular"][cols].reset_index(drop=True))


def test_realtime_buffer_equals_offline_bitwise(syn):
    cfg, df = syn
    f = _f(cfg, df, **V11)
    off = f.transform_session(df, 120_000)
    otab = off["tabular"].assign(src_key=off["src_key"], window_end=off["window_end"]).set_index(["src_key", "window_end"])
    t = df["t_aligned_ms"].to_numpy()
    keep = f.p.window_ms + f.p.cap_ms + 1000
    n = 0
    for e in range(5_000, 120_001, 3_000):
        buf = df[(t > e - keep) & (t <= e)]
        if not len(buf):   # 운영(glasspipe)도 관측 없는 틱은 특징기를 부르지 않는다
            continue
        on = f.transform_at(buf, e)
        assert len(on["window_end"]) == int((off["window_end"] == e).sum())
        a = on["tabular"].to_numpy(dtype=object)
        b = otab.loc[list(zip(on["src_key"], on["window_end"]))].to_numpy(dtype=object)
        for x, y in zip(a.ravel(), b.ravel()):
            assert (x == y) or (isinstance(x, float) and np.isnan(x) and np.isnan(y))
        n += len(a)
    assert n > 0
    assert list(on["tabular"].columns) == f.tabular_features


def test_period_columns_equal_direct_functions(syn):
    cfg, df = syn
    f = _f(cfg, df, **V11)
    off = f.transform_session(df, 120_000)
    src, ends = off["src_key"].astype(str), off["window_end"]
    ref = period_features(gap_events(df, f.p.cap_ms), src, ends, f.p.window_ms, 105.0)
    refm = period_features(merged_gap_events(df, f.p.cap_ms), src, ends, f.p.window_ms, 105.0)
    for k, v in ref.items():
        np.testing.assert_array_equal(off["tabular"][k].to_numpy(), v)
    for k, v in refm.items():
        np.testing.assert_array_equal(off["tabular"]["pm_" + k[4:]].to_numpy(), v)
    rr = rssi_rank(pd.DataFrame({"window_end": ends, "rssi_max_rx": off["tabular"]["rssi_max_rx"].to_numpy()}))
    np.testing.assert_array_equal(off["tabular"]["rssi_rank"].to_numpy(), rr)
    np.testing.assert_array_equal(off["tabular"]["rx_frac"].to_numpy(),
                                  (off["tabular"]["n_receivers_seen"].to_numpy(np.float64) / 4).astype(np.float32))


def test_merged_gap_buffer_cut_consistent():
    """빠른 기기의 긴 묶음(50 ms 안 관측 연쇄)이 섞여도, 버퍼 시작 c 이후 cap + 1 s 뒤의 간격은 잘라도 같다(R15 증명의 시험)."""
    rng = np.random.default_rng(3)
    cap = 2_000
    for _ in range(200):
        t = np.cumsum(rng.choice([5, 20, 45, 60, 300, 1005, 2500], size=80)).astype(np.int64)
        df = pd.DataFrame({"src_key": "a", "t_aligned_ms": t})
        full = merged_gap_events(df, cap)
        c = int(rng.integers(0, int(t[-1])))
        cut = merged_gap_events(df[df["t_aligned_ms"] > c], cap)
        lim = c + cap + 1000
        a = full[full["t"] > lim].reset_index(drop=True)
        b = cut[cut["t"] > lim].reset_index(drop=True)
        pd.testing.assert_frame_equal(a, b)


def test_v11_requires_dev_clock_and_rssi_for_rank(syn):
    cfg, df = syn
    with pytest.raises(ValueError):
        Featurizer(cfg["window"], {"rssi_rank": True})
    f = _f(cfg, df, period_pstar_ms=105.0)
    with pytest.raises(ValueError):
        f.transform_session(df.drop(columns=["t_rx_dev_ms"]), 120_000)


def test_featurizer_json_roundtrip(syn, tmp_path):
    cfg, df = syn
    f = _f(cfg, df, **V11)
    f.save(tmp_path / "f.json")
    g = Featurizer.load(tmp_path / "f.json")
    assert g.version == FEATURIZER_VERSION_V11 and g.period_pstar_ms == 105.0 and g.n_rx_installed == 4
    a, b = f.transform_session(df, 60_000), g.transform_session(df, 60_000)
    pd.testing.assert_frame_equal(a["tabular"], b["tabular"])
