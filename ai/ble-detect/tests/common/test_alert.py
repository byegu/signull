import pandas as pd

from bledetect.alert import AlertParams, AlertTracker, merge_events, run_alerts
from bledetect.schema import ABSTAIN, GLASSES, OTHER

P = AlertParams(k=3, n=5, release_after_n=3, gap_release_ms=10_000, merge_gap_ms=5_000, hop_ms=1000)
G, O, A = GLASSES, OTHER, ABSTAIN


def _run(seq, start=1000, step=1000):
    tr = AlertTracker(P)
    act = [tr.update(start + i * step, c) for i, c in enumerate(seq)]
    return act, tr.finish()


def test_k_of_n_triggers_on_third_candidate():
    act, ev = _run([G, O, G, O, G, O, O])
    assert act[:5] == [False, False, False, False, True]
    assert len(ev) == 1 and ev[0]["start_ms"] == 5000


def test_two_of_five_does_not_trigger():
    act, ev = _run([G, O, O, G, O, O, O])
    assert not any(act) and ev == []


def test_release_after_n_consecutive_non_candidates():
    act, ev = _run([G, G, G, O, O, O, O])
    assert act[2] and act[3] and act[4] and not act[5]
    assert ev[0]["end_ms"] == 6000 and not ev[0]["censored"]


def test_abstain_counts_as_non_candidate_but_does_not_release_or_reset():
    act, _ = _run([G, G, A, G])          # ABSTAIN 이 칸을 차지해도 3/5 → 경보
    assert act[3]
    act, ev = _run([G, G, G, O, O, A, A, A, O, G])
    assert act[5] and act[7]              # ABSTAIN 이 해제 카운트를 늘리지 않음
    assert not act[8]                     # O,O 다음 ABSTAIN 들은 0 으로 되돌리지 않음 → 세 번째 O 에서 해제
    assert ev[0]["end_ms"] == 9000


def test_reception_gap_is_not_negative_evidence_but_long_gap_releases():
    tr = AlertTracker(P)
    for t in (1000, 2000, 3000):
        tr.update(t, G)
    assert tr.update(9000, O)            # 5 s 공백(창 없음)은 음성 아님 → 유지
    assert tr.n_gaps == 1
    assert not tr.update(30_000, O)      # 공백 > 10 s → 해제, 투표 비움
    ev = tr.finish()
    assert ev[0]["end_ms"] == 9000


def test_censored_and_merge():
    _, ev = _run([G, G, G])
    assert ev[0]["censored"]
    m = merge_events([{"start_ms": 0, "end_ms": 1000, "n_updates": 1, "censored": False},
                      {"start_ms": 4000, "end_ms": 6000, "n_updates": 2, "censored": False},
                      {"start_ms": 20000, "end_ms": 21000, "n_updates": 1, "censored": False}], 5000)
    assert len(m) == 2 and m[0]["end_ms"] == 6000 and m[0]["n_updates"] == 3


def test_run_alerts_per_token_and_row_order():
    df = pd.DataFrame({"session_id": ["s"] * 6, "src_key": ["b", "a", "a", "b", "a", "b"],
                       "window_end": [1000, 3000, 1000, 2000, 2000, 3000], "pred_class": [G, G, G, G, G, O]})
    act, ev = run_alerts(df, P)
    assert list(act) == [False, True, False, False, False, False]
    assert list(ev["src_key"]) == ["a"]


def test_sweep_thresholds_tail_focus():
    import numpy as np
    from bledetect.evaluate import sweep_thresholds
    y = np.array([GLASSES] * 3 + [OTHER] * 5)
    d = sweep_thresholds(np.array([1.5, 1.5, 0.5, -2, -2, -1, 0.5, -0.5]), y)
    assert list(d) == [-2, -1, -0.5, 0.5, 1.5]          # 이산 점수 → 고유값 전부
    rng = np.random.default_rng(0)
    s = np.concatenate([1 - rng.random(1000) * 1e-5, rng.random(100000) * 0.5])
    yy = np.array([GLASSES] * 1000 + [OTHER] * 100000)
    t = sweep_thresholds(s, yy)
    assert (t > 0.99999).sum() >= 30                     # 포화 구간을 촘촘히
