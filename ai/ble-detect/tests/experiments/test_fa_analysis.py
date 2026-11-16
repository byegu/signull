"""FA 실험 분석 도구: EWMA 인과성·초기화, 토큰 최고 경보 임계값(이분 탐색) = 공통 경보 코드 결과, 최소 나이, 맨 창 정의."""

import numpy as np
import pandas as pd

import experiments.fa_reduction.analyze as A
from bledetect.alert import run_alerts
from bledetect.schema import GLASSES, OTHER
from experiments.fa_reduction.train_eval import bare_mask


def _df(n_tok=6, n=80, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for t in range(n_tok):
        ends = np.cumsum(rng.choice([1000, 1000, 1000, 3000, 45_000], n))
        for e in ends:
            rows.append({"fold": "f", "session_id": f"S{t % 2}", "src_key": f"k{t}", "window_end": int(e),
                         "y_class": GLASSES if t == 0 else OTHER, "device_state": None, "score": float(rng.random())})
    return A.prep(pd.DataFrame(rows))


def test_ewma_causal_and_resets_on_gap():
    d = _df()
    a = A.ewma(d["score"].to_numpy(), d["tok"].to_numpy(), d["window_end"].to_numpy(), 0.3)
    s2 = d["score"].to_numpy().copy()
    cut = len(s2) // 2
    s2[cut:] = 0.0  # 뒤쪽 점수를 바꿔도 앞쪽 평활 값은 같다
    b = A.ewma(s2, d["tok"].to_numpy(), d["window_end"].to_numpy(), 0.3)
    np.testing.assert_array_equal(a[:cut], b[:cut])
    # 토큰 첫 창, 그리고 공백 > 30 s 뒤 첫 창은 원 점수로 초기화
    tok, end = d["tok"].to_numpy(), d["window_end"].to_numpy()
    first = np.r_[True, tok[1:] != tok[:-1]]
    gap = np.r_[False, (end[1:] - end[:-1] - 1000) > 30_000] & ~first
    np.testing.assert_array_equal(a[first | gap], d["score"].to_numpy()[first | gap])


def test_min_age_masks_young_windows():
    d = _df()
    s = A.transformed(d, None, 10)
    assert np.all(np.isneginf(s[d["age_ms"].to_numpy() < 10_000]))
    assert np.all(np.isfinite(s[d["age_ms"].to_numpy() >= 10_000]))


def test_token_max_alert_threshold_matches_run_alerts():
    d = _df(seed=3)
    p = A.alert_params()
    for tk in range(d["tok"].max() + 1):
        g = d[d["tok"] == tk]
        s, e = g["score"].to_numpy(), g["window_end"].to_numpy()
        t = A.token_max_alert_threshold(s, e, p)

        def fires(thr):
            sub = pd.DataFrame({"session_id": "s", "src_key": "k", "window_end": e,
                                "pc": np.where(s >= thr, GLASSES, OTHER)})
            return len(run_alerts(sub, p, pred_col="pc")[1]) > 0
        assert fires(t)
        above = s[s > t]
        if len(above):
            assert not fires(above.min())


def test_events_at_counts_like_run_alerts():
    d = _df(seed=5)
    p = A.alert_params()
    s = d["score"].to_numpy()
    ev = A.events_at(d, s, 0.6, p)
    full = d[["session_id", "src_key", "window_end"]].assign(pc=np.where(s >= 0.6, GLASSES, OTHER))
    _, ev2 = run_alerts(full, p, pred_col="pc")
    assert len(ev) == len(ev2)


def test_bare_mask():
    df = pd.DataFrame({"pdu_frac_ADV_IND": [1.0, 1.0, 0.5], "company_id_present_frac": [0.0, 0.2, 0.0],
                       "service_uuid_present_frac": [0.0, 0.0, 0.0], "tx_power_present_frac": [0.0, 0.0, 0.0]})
    assert bare_mask(df).tolist() == [True, False, False]


def test_truncate_glasses_only_and_t0():
    from experiments.fa_reduction.short_exposure import truncate_glasses
    rows = []
    for t in range(1000, 61_000, 500):
        for rx in ("R1", "R2"):
            rows.append({"t_aligned_ms": t + (7 if rx == "R2" else 0), "src_key": "G", "receiver_id": rx,
                         "is_exact_dup": False})
            rows.append({"t_aligned_ms": t, "src_key": "O", "receiver_id": rx, "is_exact_dup": False})
    rows.append({"t_aligned_ms": 400, "src_key": "G", "receiver_id": "R1", "is_exact_dup": True})  # 반복 보고는 t0 아님
    df = pd.DataFrame(rows)
    out, t0 = truncate_glasses(df, "G", 5)
    assert t0 == 1000
    g = out[out["src_key"] == "G"]
    assert g["t_aligned_ms"].min() >= 1000 and g["t_aligned_ms"].max() <= 6000
    assert set(g["receiver_id"]) == {"R1", "R2"}                       # 모든 수신기 같은 기준
    pd.testing.assert_frame_equal(out[out["src_key"] == "O"], df[df["src_key"] == "O"])  # 다른 토큰 그대로
    full, t0f = truncate_glasses(df, "G", None)
    assert t0f == 1000 and len(full) == len(df)
