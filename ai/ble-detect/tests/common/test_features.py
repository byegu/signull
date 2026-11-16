"""특징기: 인과성, 토큰 순열 불변, TRAIN 전용 어휘, pad/mask 구분, 다중 수신기 중복 없음, 정답 근거 미사용."""

import numpy as np
import pandas as pd
import pytest

from bledetect.config import load_config
from bledetect.features import NA, UNK, Featurizer
from bledetect.schema import check_feature_names

CFG = load_config()


def _obs(rows):
    cols = ["t_aligned_ms", "src_key", "receiver_id", "pdu_type", "company_id", "service_uuids", "tx_power_dbm",
            "name_pattern_id", "rssi_dbm", "is_exact_dup"]
    df = pd.DataFrame(rows, columns=cols[:len(rows[0])])
    for c in cols:
        if c not in df:
            df[c] = None if c not in ("is_exact_dup",) else False
    return df


def _random_session(seed=0, n=3000, dur=120_000, n_src=8, rxs=("R1", "R2", "R3")):
    rng = np.random.default_rng(seed)
    t = np.sort(rng.integers(1, dur, n))
    src = rng.choice([f"00000000dddd{i:04d}" for i in range(n_src)], n)
    rx = rng.choice(rxs, n)
    pdu = rng.choice(["ADV_IND", "ADV_NONCONN_IND", "EXT_ADV_CONN"], n)
    comp = rng.choice(["0x004C", None, "0xFFFF"], n)
    svc = rng.choice(["FFF0", None, "FEF3;FEF3"], n)
    tx = rng.choice([8.0, np.nan], n)
    df = pd.DataFrame({"t_aligned_ms": t, "src_key": src, "receiver_id": rx, "pdu_type": pdu, "company_id": comp,
                       "service_uuids": svc, "tx_power_dbm": tx, "name_pattern_id": None,
                       "rssi_dbm": rng.integers(-90, -40, n), "is_exact_dup": False})
    return df.sort_values(["t_aligned_ms", "receiver_id"], kind="stable").reset_index(drop=True)


def _fitted(df=None):
    f = Featurizer(CFG["window"], {**CFG["features"], "vocab_min_count": 1})
    f.fit([df if df is not None else _random_session(99)])
    return f


def _key(out):
    return list(zip(out["src_key"].astype(str), out["window_end"]))


def test_causality_future_obs_do_not_change_past_windows():
    df = _random_session(1)
    f = _fitted(df)
    cut = 60_000
    a = f.transform_session(df, 120_000)
    df2 = df.copy()
    fut = df2["t_aligned_ms"] > cut
    df2.loc[fut, "pdu_type"] = "ADV_SCAN_IND"
    df2.loc[fut, "company_id"] = "0x9999"
    extra = df2[fut].copy()
    extra["t_aligned_ms"] += 3
    df2 = pd.concat([df2, extra]).sort_values(["t_aligned_ms", "receiver_id"], kind="stable").reset_index(drop=True)
    b = f.transform_session(df2, 120_000)
    ka = {k: i for i, k in enumerate(_key(a)) if k[1] <= cut}
    kb = {k: i for i, k in enumerate(_key(b)) if k[1] <= cut}
    assert ka.keys() == kb.keys() and len(ka) > 100
    ia, ib = list(ka.values()), [kb[k] for k in ka]
    for arr in ("seq", "mask", "tsl", "pad"):
        np.testing.assert_array_equal(a[arr][ia], b[arr][ib])
    pd.testing.assert_frame_equal(a["tabular"].iloc[ia].reset_index(drop=True), b["tabular"].iloc[ib].reset_index(drop=True))


def test_token_permutation_invariance():
    df = _random_session(2)
    f = _fitted(df)
    a = f.transform_session(df, 120_000)
    keys = sorted(df["src_key"].unique())
    perm = dict(zip(keys, keys[::-1]))
    df2 = df.copy()
    df2["src_key"] = df2["src_key"].map(perm)
    b = f.transform_session(df2, 120_000)
    inv = {v: k for k, v in perm.items()}
    kb = {(inv[s], e): i for i, (s, e) in enumerate(_key(b))}
    ia = list(range(len(a["window_end"])))
    ib = [kb[k] for k in _key(a)]
    pd.testing.assert_frame_equal(a["tabular"].reset_index(drop=True), b["tabular"].iloc[ib].reset_index(drop=True))
    np.testing.assert_array_equal(a["seq"][ia], b["seq"][ib])


def test_label_source_and_rssi_not_used():
    df = _random_session(3)
    f = _fitted(df)
    a = f.transform_session(df, 120_000)
    df2 = df.copy()
    df2["name_pattern_id"] = "x01"
    df2["rssi_dbm"] = -30
    b = f.transform_session(df2, 120_000)
    pd.testing.assert_frame_equal(a["tabular"], b["tabular"])
    np.testing.assert_array_equal(a["seq"], b["seq"])


def test_feature_names_pass_denylist_and_denylist_catches():
    f = _fitted()
    assert check_feature_names(f.tabular_features + f.seq_features) == []
    bad = check_feature_names(["rssi_mean", "src_key_hash", "receiver_id_code", "token", "aa:bb:cc:dd:ee:ff",
                               "name_pattern_flag", "seat_x"])
    assert len(bad) == 7
    assert check_feature_names(["rssi_mean"], use_rssi=True) == []


def test_vocab_fitted_on_train_only_unknown_maps_to_unk():
    train = _random_session(4)
    f = _fitted(train)
    assert "0x1234" not in f.vocab["cat_company_id"]
    val = train.copy()
    val["company_id"] = "0x1234"
    out = f.transform_session(val, 120_000)
    assert set(out["tabular"]["cat_company_id"].astype(str)) == {UNK}
    val["company_id"] = None
    out = f.transform_session(val, 120_000)
    assert set(out["tabular"]["cat_company_id"].astype(str)) == {NA}


def test_pad_vs_mask():
    df = _obs([[2500, "00000000eeee0001", "R1", "ADV_IND"], [8500, "00000000eeee0001", "R1", "ADV_IND"]])
    f = _fitted()
    out = f.transform_session(df, 20_000)
    i = list(out["window_end"]).index(9000)   # 창 (-1000, 9000]: bin 끝 0 은 세션 시작 전 = pad
    pad, mask = out["pad"][i], out["mask"][i]
    assert pad[0] == 1 and mask[0] == 0          # 패딩
    assert pad[1] == 0 and mask[1] == 0          # 세션 안, 관측 없음(진짜 비관측)
    assert mask[3] == 1 and mask[9] == 1         # 2500 → bin 끝 3000, 8500 → 9000
    assert out["tsl"][i][1] == pytest.approx(1.0)  # 앞 관측 없음 → cap
    assert out["tsl"][i][3] == pytest.approx(0.05)  # 3000-2500 = 500 ms / 10 s


def test_multi_receiver_no_double_counting():
    base = [[1000 + 100 * k, "00000000ffff0001", "R1", "ADV_IND"] for k in range(20)]
    df1 = _obs(base)
    df2 = _obs(base + [[t, s, "R2", p] for t, s, _, p in base])  # 같은 광고를 R2 도 같은 시각에 들음
    df2 = df2.sort_values(["t_aligned_ms", "receiver_id"], kind="stable").reset_index(drop=True)
    f = _fitted()
    a = f.transform_session(df1, 20_000)
    b = f.transform_session(df2, 20_000)
    ta, tb = a["tabular"], b["tabular"]
    np.testing.assert_array_equal(ta["n_obs_max_rx"], tb["n_obs_max_rx"])
    assert (tb["n_receivers_seen"] == 2).all() and (ta["n_receivers_seen"] == 1).all()
    np.testing.assert_allclose(ta["obs_gap_mean_ms"], tb["obs_gap_mean_ms"])   # 수신기 사이 0 ms 간격이 섞이지 않음
    np.testing.assert_allclose(ta["obs_gap_min_ms"], tb["obs_gap_min_ms"])
    np.testing.assert_allclose(a["seq"][:, :, 0], b["seq"][:, :, 0])


def test_exact_duplicates_dropped():
    rows = [[1000, "00000000ffff0002", "R1", "ADV_IND"], [1500, "00000000ffff0002", "R1", "ADV_IND"]]
    df = _obs(rows)
    dup = pd.concat([df, df.iloc[[0]].assign(is_exact_dup=True)]).sort_values("t_aligned_ms", kind="stable")
    f = _fitted()
    a, b = f.transform_session(df, 20_000), f.transform_session(dup.reset_index(drop=True), 20_000)
    pd.testing.assert_frame_equal(a["tabular"], b["tabular"])
