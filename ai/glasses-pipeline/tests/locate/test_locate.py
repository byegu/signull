"""glasspipe.locate 시험: 맵 검증, 세션 불일치 → UNAVAILABLE, 상태 전이, 수신기 결측, 오래된 관측, N≠4, 원 구현 등가."""
from __future__ import annotations

import importlib.util
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from glasspipe.contract import (POSTERIOR_TYPE_HMM, AlertState, ClockSource, DataKind, FpmapValidationError,
                                HoldReason, LocationState, Locator, Observation, RoomContext, Track)
from glasspipe.locate import (HmmLocator, LocatorConfig, canonical_sha256, file_sha256, finalize_doc, fit_hmm,
                              load_fpmap, parse_fpmap, seat_posterior)

HERE = Path(__file__).resolve().parent
PIPE_ROOT = HERE.parents[1]


def _load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


REF = _load_mod("_reference_aiglass", HERE / "_reference_aiglass.py")

SENSORS4 = ("OBS-A1", "OBS-A2", "OBS-A3", "OBS-A4")
KEY = "a1b2c3d4e5f60718"
T0 = 1_800_000_000_000


def make_doc(S=4, K=4, *, mu=None, sigma=None, sensors=None, threshold=0.85, min_sensors=2, lookback_s=120.0,
             data_status="lab_experiment", fpmap_id="fp-test", room_id="27", layout_version=3):
    sensors = list(sensors or [f"OBS-A{k + 1}" for k in range(K)])
    if mu is None:
        mu = [[-75.0] * K for _ in range(S)]
        for s in range(S):
            mu[s][s % K] = -50.0
    return finalize_doc({
        "schema": "fpmap-1", "fpmap_id": fpmap_id, "room_id": room_id, "layout_version": layout_version,
        "data_status": data_status,
        "seats": [{"fp_seat_id": f"P{s + 1}", "layout_seat_id": f"seat-{s + 1}", "label": str(s + 1)} for s in range(S)],
        "sensors": sensors, "mu": mu, "sigma": list(sigma or [4.0] * K),
        "hmm": {"tau_s": 20.0, "alpha": 1.0, "lookback_s": lookback_s, "threshold": threshold, "horizon_s": 20.0,
                "min_sensors": min_sensors},
        "basis": {"recordings": ["synthetic"], "fit": "test"}})


def write(tmp_path, doc, name="m.json"):
    p = tmp_path / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def room_for(doc, **kw):
    d = dict(session_id="S1", room_id=doc["room_id"], sensor_uids=tuple(doc["sensors"]),
             layout_version=doc["layout_version"], fpmap_id=doc["fpmap_id"])
    d.update(kw)
    return RoomContext(**d)


def track(room, tid="trk-1", key=KEY):
    return Track(track_id=tid, room_session_id=room.room_session_id, src_key=key, session_id=room.session_id,
                 room_id=room.room_id, created_ms=T0, first_obs_ms=T0, last_obs_ms=T0, alert_state=AlertState.ACTIVE)


def ob(room, t, rid, rssi, key=KEY):
    return Observation(receiver_id=rid, src_key=key, t_host_ms=t, t_obs_ms=t, t_server_ms=t + 50,
                       clock_source=ClockSource.ENVELOPE, gateway_id="gw-1", data_kind=DataKind.LIVE, rssi_dbm=rssi,
                       session_id=room.session_id, room_id=room.room_id)


def burst(room, doc, seat, t_from, t_to, step=500, sensors=None):
    """자리 seat(0 기반)의 μ 값 그대로 센서들을 돌아가며 관측."""
    sens = list(sensors if sensors is not None else range(len(doc["sensors"])))
    out, i = [], 0
    for t in range(t_from, t_to, step):
        k = sens[i % len(sens)]
        out.append(ob(room, t, doc["sensors"][k], round(doc["mu"][seat][k])))
        i += 1
    return out


@pytest.fixture
def loc4(tmp_path):
    doc = make_doc()
    room = room_for(doc)
    # 임계 규칙 자체를 보는 시험이라 마감 확정(기본 8 s)은 끈다. 마감 확정은 아래 S15P31B104-237 절에서 본다
    return HmmLocator.load(write(tmp_path, doc), room, config=LocatorConfig(deadline_confirm_s=None)), doc, room


# ------------------------------------------------------------ 맵 검증

def test_protocol_and_ready(loc4):
    loc, doc, _ = loc4
    assert isinstance(loc, Locator)
    assert loc.ready and loc.not_ready_reason is None and loc.fpmap_id == "fp-test"
    assert loc.describe()["n_seats"] == 4


@pytest.mark.parametrize("mutate", [
    lambda d: d.pop("mu"),
    lambda d: d.__setitem__("schema", "fpmap-0"),
    lambda d: d.__setitem__("extra", 1),
    lambda d: d["mu"].pop(),
    lambda d: d["mu"][0].pop(),
    lambda d: d.__setitem__("sigma", [4.0, 0.0, 4.0, 4.0]),
    lambda d: d["hmm"].__setitem__("threshold", 1.5),
    lambda d: d["hmm"].__setitem__("min_sensors", 5),
    lambda d: d["hmm"].pop("tau_s"),
    lambda d: d["seats"][1].__setitem__("fp_seat_id", "P1"),
    lambda d: d.__setitem__("sensors", ["OBS-A1", "OBS-A1", "OBS-A3", "OBS-A4"]),
    lambda d: d.__setitem__("data_status", "real-ish"),
    lambda d: d.__setitem__("layout_version", "3"),
    lambda d: d.__setitem__("seats", d["seats"][:1]),
])
def test_invalid_map_rejected(mutate):
    d = make_doc()
    mutate(d)
    d = {k: v for k, v in d.items()}
    d["sha256"] = canonical_sha256(d)          # 해시는 맞춰도 형식 오류로 거부
    with pytest.raises(FpmapValidationError):
        parse_fpmap(d)


def test_hash_tamper_rejected(tmp_path):
    d = make_doc()
    d["mu"][0][0] = -49.0                      # 해시 갱신 없이 값 변경
    with pytest.raises(FpmapValidationError, match="sha256"):
        parse_fpmap(d)
    p = write(tmp_path, make_doc())
    with pytest.raises(FpmapValidationError, match="설정값"):
        load_fpmap(p, expected_file_sha256="0" * 64)
    assert load_fpmap(p, expected_file_sha256=file_sha256(p)).fpmap_id == "fp-test"


def test_unreadable_map_files(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    for p in (bad, tmp_path / "missing.json"):
        with pytest.raises(FpmapValidationError):
            load_fpmap(p)


def test_invalid_map_makes_locator_unavailable(tmp_path):
    d = make_doc()
    d["sigma"][0] = -1.0
    room = room_for(d)
    loc = HmmLocator.load(write(tmp_path, d), room)
    assert not loc.ready and "맵 검증 실패" in loc.not_ready_reason
    assert isinstance(loc.load_error, FpmapValidationError)
    r = loc.decide(track(room), [ob(room, T0, "OBS-A1", -50)], T0 + 1000)
    assert r.state is LocationState.UNAVAILABLE and r.seat is None and r.seat_posterior == ()


# ------------------------------------------------------------ 세션 불일치

@pytest.mark.parametrize("kw,needle", [
    ({"room_id": "28"}, "고사실"),
    ({"layout_version": 4}, "layout_version"),
    ({"layout_version": None}, "layout_version"),
    ({"sensor_uids": ("OBS-A1", "OBS-A2", "OBS-A3")}, "센서"),
    ({"sensor_uids": ("OBS-A1", "OBS-A2", "OBS-A3", "OBS-A4", "OBS-A5")}, "센서"),
    ({"fpmap_id": None}, "fpmap_id"),
    ({"fpmap_id": "other"}, "fpmap_id"),
])
def test_room_mismatch_unavailable(tmp_path, kw, needle):
    d = make_doc()
    room = room_for(d, **kw)
    loc = HmmLocator.load(write(tmp_path, d), room)
    assert not loc.ready and needle in loc.not_ready_reason
    obs = burst(room, d, 1, T0, T0 + 20_000)
    r = loc.decide(track(room), obs, T0 + 20_000)
    assert r.state is LocationState.UNAVAILABLE and r.fpmap_id == "fp-test" and r.seat_posterior == ()
    assert r.last_obs_ms == obs[-1].t_obs_ms


def test_no_map_and_prod_lab_rejected(tmp_path):
    d = make_doc()
    room = room_for(d)
    r = HmmLocator.load(None, room).decide(track(room), [], T0)
    assert r.state is LocationState.UNAVAILABLE and r.fpmap_id is None
    p = write(tmp_path, d)
    assert not HmmLocator.load(p, room, config=LocatorConfig(env="prod")).ready
    real = make_doc(data_status="real")
    assert HmmLocator.load(write(tmp_path, real, "r.json"), room_for(real), config=LocatorConfig(env="prod")).ready


# ------------------------------------------------------------ 상태 전이

def test_confirm_hold_presumed_transitions(loc4):
    loc, d, room = loc4
    trk = track(room)
    obs = burst(room, d, 1, T0, T0 + 20_000)                       # 자리 P2 근거, 4센서
    r = loc.decide(trk, obs, T0 + 20_000)
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P2" and r.seat.layout_seat_id == "seat-2"
    assert r.hold_reason is None and r.posterior_type == POSTERIOR_TYPE_HMM and r.threshold == 0.85
    assert r.n_sensors_recent == 4 and r.n_events_window == len(obs) and r.clock_source is ClockSource.ENVELOPE
    assert abs(sum(sp.p for sp in r.seat_posterior) - 1) < 1e-9 and max(r.seat_posterior, key=lambda s: s.p).seat == r.seat
    confirmed_post = r.seat_posterior
    last = obs[-1].t_obs_ms
    # 20 s 넘게 조용함(공백 ≤ 30 s): 최근 센서 0 → HOLD(few_sensors), 연결 추정 아님
    r = loc.decide(trk, obs, last + 25_000)
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.FEW_SENSORS and r.seat is None
    # 30 s 넘게 끊김 → 연결 추정, 마지막 확정 자리와 그때 사후확률 유지
    r = loc.decide(trk, obs, last + 30_001)
    assert r.state is LocationState.PRESUMED_CONNECTED and r.seat.fp_seat_id == "P2"
    assert r.seat_posterior == confirmed_post and r.last_obs_ms == last
    # 신호가 다시 오면(다른 자리) 정상 판정으로 돌아감
    obs2 = obs + burst(room, d, 3, last + 40_000, last + 70_000)
    r = loc.decide(trk, obs2, last + 70_000)
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P4"
    # forget 뒤 끊김 → 확정 이력 없음 → HOLD(signal_lost_unconfirmed)
    loc.forget(trk.track_id)
    r = loc.decide(trk, obs2, last + 70_000 + 31_000)
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.SIGNAL_LOST_UNCONFIRMED


def test_gap_release_configurable(tmp_path):
    d = make_doc()
    room = room_for(d)
    loc = HmmLocator.load(write(tmp_path, d), room, config=LocatorConfig(gap_release_s=10.0))
    trk = track(room)
    obs = burst(room, d, 0, T0, T0 + 20_000)
    assert loc.decide(trk, obs, T0 + 20_000).state is LocationState.CONFIRMED
    assert loc.decide(trk, obs, obs[-1].t_obs_ms + 10_001).state is LocationState.PRESUMED_CONNECTED


def test_unconfirmed_signal_lost_and_below_threshold(loc4):
    loc, d, room = loc4
    trk = track(room)
    # 모든 센서에서 두 자리 사이 값(−62.5) → 애매 → HOLD(below_threshold), 사후확률은 담김
    obs = [ob(room, T0 + i * 500, d["sensors"][i % 4], -62) for i in range(40)]
    r = loc.decide(trk, obs, T0 + 20_000)
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.BELOW_THRESHOLD
    assert len(r.seat_posterior) == 4 and max(sp.p for sp in r.seat_posterior) < 0.85
    r = loc.decide(trk, obs, obs[-1].t_obs_ms + 31_000)
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.SIGNAL_LOST_UNCONFIRMED
    r = loc.decide(trk, [], T0)                                     # 관측 없음
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.SIGNAL_LOST_UNCONFIRMED


# ------------------------------------------------------------ 수신기 결측·입력 거르기

def test_partial_receivers(tmp_path, loc4):
    loc, d, room = loc4
    trk = track(room)
    one = burst(room, d, 0, T0, T0 + 20_000, sensors=[0])          # 1대만 들림
    r = loc.decide(trk, one, T0 + 20_000)
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.FEW_SENSORS and r.n_sensors_recent == 1
    two = burst(room, d, 0, T0, T0 + 20_000, sensors=[0, 2])       # 2대(A2·A4 침묵)도 판정 가능
    r = loc.decide(trk, two, T0 + 20_000)
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P1" and r.n_sensors_recent == 2
    # min_sensors 는 설정으로 바꿀 수 있다
    loc1 = HmmLocator.load(write(tmp_path, d, "x.json"), room, config=LocatorConfig(min_sensors=1))
    assert loc1.decide(trk, one, T0 + 20_000).state is LocationState.CONFIRMED


def test_foreign_inputs_ignored(loc4):
    loc, d, room = loc4
    trk = track(room)
    base = burst(room, d, 2, T0, T0 + 20_000)
    noise = [ob(room, T0 + 100 + i * 300, "OBS-ZZ", -30) for i in range(50)]          # 맵 밖 수신기
    noise += [ob(room, T0 + 200 + i * 300, "OBS-A1", -30, key="ffffffffffffffff") for i in range(50)]  # 다른 송신원
    noise += [ob(room, T0 + 250 + i * 300, "OBS-A2", None) for i in range(50)]       # RSSI 없음
    other_room = RoomContext(session_id="S2", room_id="27", sensor_uids=SENSORS4)
    noise += [ob(other_room, T0 + 260 + i * 300, "OBS-A3", -30) for i in range(50)]  # 다른 세션
    mixed = sorted(base + noise, key=lambda o: o.t_obs_ms)
    a = loc.decide(trk, base, T0 + 20_000)
    b = loc.decide(trk, mixed, T0 + 20_000)
    assert [sp.p for sp in a.seat_posterior] == [sp.p for sp in b.seat_posterior]
    assert b.n_events_window == len(base) and b.n_sensors_recent == a.n_sensors_recent


def test_stale_and_future_observations_excluded(loc4):
    loc, d, room = loc4
    trk = track(room)
    t = T0 + 200_000
    recent = burst(room, d, 1, t - 20_000, t)
    stale = burst(room, d, 3, t - 300_000, t - 120_001)                    # L(120 s) 밖
    future = burst(room, d, 3, t, t + 10_000)                              # t 이후(t 포함)
    a = loc.decide(trk, recent, t)
    b = loc.decide(trk, sorted(stale + recent + future, key=lambda o: o.t_obs_ms), t)
    assert [sp.p for sp in a.seat_posterior] == [sp.p for sp in b.seat_posterior]
    assert b.n_events_window == len(recent) and b.state is LocationState.CONFIRMED and b.seat.fp_seat_id == "P2"
    assert b.last_obs_ms == recent[-1].t_obs_ms


def test_late_arrival_reflected_next_decision(loc4):
    """늦게 온 관측은 순서와 무관하게 다음 판정에 그대로 반영된다(매 판정 재계산)."""
    loc, d, room = loc4
    trk = track(room)
    obs = burst(room, d, 1, T0, T0 + 30_000)
    shuffled = obs[:]
    random.Random(1).shuffle(shuffled)
    a = loc.decide(trk, obs, T0 + 30_000)
    b = loc.decide(trk, shuffled, T0 + 30_000)
    assert [sp.p for sp in a.seat_posterior] == [sp.p for sp in b.seat_posterior]


# ------------------------------------------------------------ N≠4·원 구현 등가

def _rand_map(rng, S, K):
    mu = [[float(rng.uniform(-80, -45)) for _ in range(K)] for _ in range(S)]
    return mu, [float(rng.uniform(3, 8)) for _ in range(K)]


@pytest.mark.parametrize("S,K", [(2, 2), (3, 4), (4, 4), (6, 3), (9, 6)])
def test_posterior_matches_reference_any_seat_count(S, K):
    rng = np.random.default_rng(S * 100 + K)
    for trial in range(20):
        mu, sig = _rand_map(rng, S, K)
        n = int(rng.integers(0, 200))
        t_end = 150_000
        ev = sorted((int(rng.integers(0, t_end + 5_000)), int(rng.integers(0, K)), float(rng.integers(-90, -40)))
                    for _ in range(n))
        tau, alpha = float(rng.choice([5.0, 20.0, 80.0])), float(rng.choice([0.25, 1.0]))
        ref = REF.hmm_probs({"mu": mu, "sig": sig}, ev, t_end, 120.0, tau, alpha)
        ours = seat_posterior(np.array(mu), np.array(sig), ev, t_end, 120.0, tau, alpha)
        assert ours.shape == (S,)
        assert np.max(np.abs(ours - np.array(ref))) <= 1e-12


@pytest.mark.parametrize("S,K", [(2, 3), (4, 4), (6, 3)])
def test_fit_matches_reference(S, K):
    rng = np.random.default_rng(7 + S)
    samples = [(int(rng.integers(0, S)), int(rng.integers(0, K)), float(rng.integers(-90, -40))) for _ in range(300)]
    samples = [x for x in samples if not (x[0] == 0 and x[1] == 0)]      # 빈 칸(자리0·센서0) → 센서 평균으로 채움
    mu, sig, n = fit_hmm(samples, S, K)
    ref = REF.hmm_fit(samples, S, K)
    assert np.array_equal(mu, np.array(ref["mu"])) and np.array_equal(sig, np.array(ref["sig"])) and n == ref["n_obs"]


def test_six_seat_locator_confirms_last_seat(tmp_path):
    d = make_doc(S=6, K=3, mu=[[-50, -70, -80], [-70, -50, -80], [-80, -70, -50],
                               [-55, -55, -80], [-80, -55, -55], [-60, -80, -60]])
    room = room_for(d)
    loc = HmmLocator.load(write(tmp_path, d), room)
    assert loc.ready and loc.fpmap.n_seats == 6
    r = loc.decide(track(room), burst(room, d, 5, T0, T0 + 30_000), T0 + 30_000)
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P6" and len(r.seat_posterior) == 6
    r0 = loc.decide(track(room, "trk-2"), [ob(room, T0 + 1, "OBS-A1", -60)], T0 + 120_001 + 1)
    assert all(abs(sp.p - 1 / 6) < 1e-12 for sp in r0.seat_posterior)    # 창 밖 → 균등(1/6)


def test_matches_saved_aiglass_report_points(tmp_path):
    """연구실 report.json equivalence_dump(최종 μ·σ·τ·α, 창 관측 목록이 있는 2시각) 재현."""
    dump = json.loads((HERE / "data" / "aiglass_equivalence_dump.json").read_text(encoding="utf-8"))
    m = dump["model"]
    doc = make_doc(S=4, K=4, mu=m["mu"], sigma=m["sig"], sensors=m["sensors"])
    room = room_for(doc)
    loc = HmmLocator.load(write(tmp_path, doc), room)
    for p in dump["points"]:
        obs = [ob(room, int(te), m["sensors"][int(k)], r) for te, k, r in p["events_window"]]
        r = loc.decide(track(room), obs, p["t_ms"])
        assert np.max(np.abs(np.array([sp.p for sp in r.seat_posterior]) - np.array(p["probs"]))) <= 1e-12
        assert r.n_events_window == p["n_events_window"] and r.n_sensors_recent == p["n_sensors_recent20s"]


@pytest.mark.skipif(not os.environ.get("GLASSPIPE_AIGLASS_ROOT"),
                    reason="원본 직접 비교는 GLASSPIPE_AIGLASS_ROOT=~/aiglass 일 때만(약 60 s, ~/aiglass 읽기 전용)")
def test_full_equivalence_against_aiglass():
    fp = PIPE_ROOT / "bundles" / "fpmap" / "lab-grid4-20261113.json"
    if not fp.exists():
        pytest.skip("연구실 맵 미생성(tools/build_fpmap.py)")
    eq = _load_mod("aiglass_equivalence", HERE / "aiglass_equivalence.py")
    out = eq.run(Path(os.environ["GLASSPIPE_AIGLASS_ROOT"]), fp)
    tot = out["total"]
    assert out["mu_maxabs_vs_aiglass_fit"] == 0.0 and out["sigma_maxabs_vs_aiglass_fit"] == 0.0
    assert tot["p_maxabs_vs_hmm_threshold"] <= 1e-9 and tot["p_maxabs_vs_live_classify"] <= 1e-9
    assert tot["decision_agree"] == tot["decision_compared"] > 4000
    assert tot["seat_agree_when_confirmed"] == tot["n_confirmed_ref"]
    assert out["report_dump_points_maxabs"] <= 1e-9


# ------------------------------------------------------------ 보정 도구

def test_build_fpmap_csv(tmp_path):
    rows = ["seat_id,receiver_id,rssi_dbm,src_key"]
    rng = random.Random(3)
    for s, strong in (("A", "R1"), ("B", "R2"), ("C", "R3")):
        for _ in range(60):
            for rid in ("R1", "R2", "R3"):
                rows.append(f"{s},{rid},{-50 + rng.randint(-3, 3) if rid == strong else -72 + rng.randint(-3, 3)},"
                            "deadbeefdeadbeef")
    csvp = tmp_path / "calib.csv"
    csvp.write_text("\n".join(rows) + "\n", encoding="utf-8")
    seatmap = tmp_path / "seats.json"
    seatmap.write_text(json.dumps({"A": {"layout_seat_id": "s-a", "label": "1"}}), encoding="utf-8")
    out = tmp_path / "out"
    r = subprocess.run([sys.executable, str(PIPE_ROOT / "tools" / "build_fpmap.py"), "--source", "csv",
                        "--calib", str(csvp), "--seats", "A,B,C", "--sensors", "R1,R2,R3", "--seat-map", str(seatmap),
                        "--fpmap-id", "fp-csv", "--room-id", "27", "--layout-version", "2", "--data-status",
                        "synthetic", "--out-dir", str(out)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    p = out / "fp-csv.json"
    text = p.read_text(encoding="utf-8")
    assert "deadbeefdeadbeef" not in text                      # 토큰 원문 미포함
    fm = load_fpmap(p)
    assert fm.data_status == "synthetic" and [s.fp_seat_id for s in fm.seats] == ["A", "B", "C"]
    assert fm.seats[0].layout_seat_id == "s-a" and fm.seats[1].layout_seat_id is None
    assert int(np.argmax(np.array(fm.mu)[:, 1])) == 1
    assert f"file_sha256={file_sha256(p)}" in r.stdout


# ------------------------------------------------------------ 마감 확정(S15P31B104-237)

def test_deadline_confirm_forces_argmax_after_first_obs(tmp_path):
    d = make_doc()
    room = room_for(d)
    trk = track(room)
    # P1 쪽으로 조금 기운 애매한 값: argmax P1, 최고 사후 < 0.85
    obs = [ob(room, T0 + i * 500, d["sensors"][i % 4], -62.3 if i % 4 == 0 else -62.5) for i in range(40)]
    off = HmmLocator.load(write(tmp_path, d), room, config=LocatorConfig(deadline_confirm_s=None))
    assert LocatorConfig().deadline_confirm_s == 7.0
    assert HmmLocator.load(write(tmp_path, d, "m3.json"), room).describe()["deadline_confirm_s"] == 7.0
    r = off.decide(trk, obs, T0 + 20_000)
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.BELOW_THRESHOLD
    assert max(r.seat_posterior, key=lambda s: s.p).seat.fp_seat_id == "P1" and r.seat_posterior[0].p < 0.85
    loc = HmmLocator.load(write(tmp_path, d, "m2.json"), room, config=LocatorConfig(deadline_confirm_s=8.0))
    assert loc.describe()["deadline_confirm_s"] == 8.0
    early = [o for o in obs if o.t_obs_ms < T0 + 7_000]
    r = loc.decide(trk, early, T0 + 7_000)                          # 첫 관측 + 7 s < 마감
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.BELOW_THRESHOLD
    mid = [o for o in obs if o.t_obs_ms < T0 + 8_000]
    r = loc.decide(trk, mid, T0 + 8_000)                            # 마감 도달 → argmax 확정
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P1"
    assert r.seat_posterior[0].p < 0.85 and r.threshold == 0.85
    held = r.seat_posterior
    # 마감 뒤 다른 자리 쪽으로 애매해져도(임계 미달) 마감 확정 자리를 유지, 사후확률은 확정 당시 값
    obs2 = obs + [ob(room, T0 + 20_000 + i * 500, d["sensors"][i % 4], -62.3 if i % 4 == 2 else -62.5) for i in range(6)]
    r = loc.decide(trk, obs2, T0 + 23_000)
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P1" and r.seat_posterior == held
    # 끊기면 연결 추정(기존 규칙 그대로)
    r = loc.decide(trk, obs2, obs2[-1].t_obs_ms + 30_001)
    assert r.state is LocationState.PRESUMED_CONNECTED and r.seat.fp_seat_id == "P1"


def test_deadline_respects_sensor_rule_and_threshold_confirm(tmp_path):
    d = make_doc()
    room = room_for(d)
    trk = track(room)
    loc = HmmLocator.load(write(tmp_path, d), room, config=LocatorConfig(deadline_confirm_s=8.0))
    one = [ob(room, T0 + i * 500, d["sensors"][0], -62) for i in range(30)]   # 센서 1개뿐
    r = loc.decide(trk, one, T0 + 15_000)
    assert r.state is LocationState.HOLD and r.hold_reason is HoldReason.FEW_SENSORS
    obs = burst(room, d, 2, T0, T0 + 6_000)                         # 강한 근거 → 마감 전 임계 확정
    r = loc.decide(trk, obs, T0 + 6_000)
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P3" and r.seat_posterior[2].p >= 0.85


@pytest.mark.parametrize("bad", [0.0, -1.0])
def test_deadline_config_validation(bad):
    with pytest.raises(ValueError):
        LocatorConfig(deadline_confirm_s=bad)


def test_glasspipe_config_deadline_env():
    from glasspipe.config import ConfigError, GlasspipeConfig
    base = {"GLASSPIPE_ENV": "dev"}
    assert GlasspipeConfig.from_env(base).locate_deadline_s == 7.0                      # 기본 7 s
    assert GlasspipeConfig.from_env(dict(base, GLASSPIPE_LOCATE_DEADLINE_S="")).locate_deadline_s == 7.0
    assert GlasspipeConfig.from_env(dict(base, GLASSPIPE_LOCATE_DEADLINE_S="5.5")).locate_deadline_s == 5.5
    for off in ("0", "off", "none"):
        assert GlasspipeConfig.from_env(dict(base, GLASSPIPE_LOCATE_DEADLINE_S=off)).locate_deadline_s is None
    for bad in ("-1", "abc"):
        with pytest.raises(ConfigError):
            GlasspipeConfig.from_env(dict(base, GLASSPIPE_LOCATE_DEADLINE_S=bad))


def test_glasspipe_config_tick_and_lateness_defaults():
    """S15P31B104-237 지연 단축: 루프 0.25 s(창 hop 1 s 와 별개), ingest lateness 1 s."""
    from glasspipe.config import ConfigError, GlasspipeConfig
    base = {"GLASSPIPE_ENV": "dev"}
    c = GlasspipeConfig.from_env(base)
    assert c.tick_s == 0.25 and c.ingest_config().lateness_s == 1.0
    assert GlasspipeConfig.from_env(dict(base, GLASSPIPE_TICK_S="1")).tick_s == 1.0
    assert GlasspipeConfig.from_env(dict(base, GLASSPIPE_LATENESS_S="3")).ingest_config().lateness_s == 3.0
    for bad in ("0", "2"):
        with pytest.raises(ConfigError):
            GlasspipeConfig.from_env(dict(base, GLASSPIPE_TICK_S=bad))


@pytest.mark.parametrize("target", [True, False])
def test_target_glasses_lock_first_confirm(tmp_path, target):
    """S15P31B104-242: 대상 안경(이름 패턴 ?P1) 트랙은 첫 확정 자리를 고정, 비대상은 매 판정 다시 정함."""
    import dataclasses
    d = make_doc()
    room = room_for(d)
    loc = HmmLocator.load(write(tmp_path, d), room,
                          config=LocatorConfig(deadline_confirm_s=None, lock_target_patterns=("?P1",)))
    pat = "?P1" if target else None
    trk = track(room)
    obs = [dataclasses.replace(o, name_pattern_id=pat) for o in burst(room, d, 1, T0, T0 + 20_000)]
    r = loc.decide(trk, obs, T0 + 20_000)
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P2"
    first_post = r.seat_posterior
    # 끊김 없이 다른 자리(P4) 근거가 이어짐
    obs2 = obs + [dataclasses.replace(o, name_pattern_id=pat) for o in burst(room, d, 3, T0 + 20_000, T0 + 160_000)]
    r = loc.decide(trk, obs2, T0 + 160_000)
    assert r.state is LocationState.CONFIRMED
    if target:
        assert r.seat.fp_seat_id == "P2" and r.seat_posterior == first_post   # 자리·후보 고정 → 사건 자리 안 바뀜
    else:
        assert r.seat.fp_seat_id == "P4"
    loc.forget(trk.track_id)          # 트랙 만료(재등장 = 새 트랙) 뒤에는 새로 판정
    r = loc.decide(track(room, tid="trk-2"), obs2, T0 + 160_000)
    assert r.state is LocationState.CONFIRMED and r.seat.fp_seat_id == "P4"
