"""1세션 보정 번들(featurizer-1.1.0 + gate.json, 경보 1/1, S15P31B104-236) 시험 — 합성 녹화로 만든다(실측 불필요).

정확도 시험이 아니다: 보정 도구 → 번들 검증 → 운영 경로(Observation → transform_at → 모델 → gate) 가 오프라인 경로
(transform_session → 모델 → gate)와 같은 점수·판정을 내는지, gate 가 판정만 바꾸는지 확인한다.
"""
from __future__ import annotations

import importlib.util
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from glasspipe.contract import ClockSource, DataKind, Observation, PredClass
from glasspipe.detect import LgbmBundleDetector
from glasspipe.detect import schema as S

GP = Path(__file__).resolve().parents[2]
RS = "S1/R1"
T0 = 1_790_000_000_000
EXP = "SYN-001-synthetic"


def _tool():
    spec = importlib.util.spec_from_file_location("calibrate_room", GP / "tools" / "calibrate_room.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _over(root: Path) -> dict:
    return {"data_status": "synthetic",
            "paths": {"collectors_dir": str(root / "none"), "experiments_dir": str(root / "none")},
            "ingest": {"sessions": [EXP], "workers": 1}}


@pytest.fixture(scope="module")
def calib(tmp_path_factory):
    from bledetect.synth import write_session
    root = tmp_path_factory.mktemp("calib")
    raw = write_session(root / "raw" / EXP / "live" / "20300101T000000Z.jsonl", seed=5, seconds=150, n_rx=4)
    m = _tool()
    dest, sha, rep = m.build_calibrated_bundle(raw, root / "bundles", "t-v7", exp=EXP, cfg_over=_over(root))
    cfg, sid = m.ingest_one(raw, EXP, root / "obs", _over(root))
    return dest, sha, rep, cfg, sid


@pytest.fixture()
def bundle(calib, tmp_path):
    dest, sha, *_ = calib
    d = tmp_path / "t-v7"
    shutil.copytree(dest, d)
    return d, sha


def _rewrite(d: Path, name: str, obj) -> str:
    b = json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8")
    (d / name).write_bytes(b)
    mp = d / S.MANIFEST_NAME
    m = json.loads(mp.read_text(encoding="utf-8"))
    m["files"][name] = S.sha256_bytes(b)
    if name in ("detector.json", "featurizer.json"):
        m["feature_schema_sha256"] = S.feature_schema_sha256(json.loads((d / "detector.json").read_text()),
                                                             json.loads((d / "featurizer.json").read_text()))
    mb = json.dumps(m, ensure_ascii=False, indent=1).encode("utf-8")
    mp.write_bytes(mb)
    return S.sha256_bytes(mb)


def test_calibrated_bundle_ready_and_contents(bundle, calib):
    d, sha = bundle
    rep = calib[2]
    det = LgbmBundleDetector.load(d, sha, require_pinned=True)
    assert det.ready, det.not_ready_reason
    desc = det.describe()
    assert desc["featurizer_version"] == "featurizer-1.1.0"
    assert desc["alert"]["k"] == 1 and desc["alert"]["n"] == 1
    assert desc["gate"]["pstar_ms"] == pytest.approx(rep["pstar_ms"])
    assert 0.5 <= det.threshold < 1.0
    assert det.keep_ms == 10_000 + 10_000 + 1_000
    man = json.loads((d / S.MANIFEST_NAME).read_text())
    assert "gate.json" in man["files"] and S.scan_tokens_json(json.loads((d / "gate.json").read_text())) == []


def test_gate_file_tamper_not_ready(bundle):
    d, sha = bundle
    g = json.loads((d / "gate.json").read_text())
    g["rssi"]["min_dbm"] = -200.0
    (d / "gate.json").write_text(json.dumps(g))
    det = LgbmBundleDetector.load(d, sha)
    assert not det.ready and "gate.json sha256 mismatch" in det.not_ready_reason


def test_rssi_featurizer_without_gate_refused(bundle):
    d, _ = bundle
    m = json.loads((d / S.MANIFEST_NAME).read_text())
    del m["files"]["gate.json"]
    (d / S.MANIFEST_NAME).write_text(json.dumps(m))
    det = LgbmBundleDetector.load(d, None)
    assert not det.ready and det.not_ready_reason == "forbidden feature in model"


def _observations(cfg, sid):
    from bledetect.windows import load_session_obs

    df = load_session_obs(cfg, sid)
    df = df[~df["is_exact_dup"].fillna(False)].reset_index(drop=True)

    def v(x, f=None):
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return None
        return f(x) if f else x

    obs = [Observation(receiver_id=r.receiver_id, src_key=r.src_key, t_host_ms=T0 + int(r.t_aligned_ms),
                       t_obs_ms=T0 + int(r.t_aligned_ms), t_server_ms=T0 + int(r.t_aligned_ms),
                       clock_source=ClockSource.SYNC, gateway_id="gw", data_kind=DataKind.REPLAY,
                       t_rx_dev_ms=int(r.t_rx_dev_ms), rssi_dbm=int(r.rssi_dbm), pdu_type=v(r.pdu_type),
                       company_id=v(r.company_id), service_uuids=v(r.service_uuids),
                       tx_power_dbm=v(r.tx_power_dbm, int), session_id="S1", room_id="R1")
           for r in df.itertuples()]
    return df, obs


def _offline(d: Path, df: pd.DataFrame, end_max: int) -> dict:
    from bledetect.features import Featurizer
    from bledetect.interface import WindowBatch
    from bledetect.models.lgbm.detector import Detector as BleLgbm
    from bledetect.oneshot import apply_gate, rotation_flags
    from bledetect.schema import GLASSES, OTHER

    f = Featurizer.load(d / "featurizer.json")
    off = f.transform_session(df, end_max)
    ble = BleLgbm.load(d)
    meta = pd.DataFrame({"session_id": RS, "src_key": off["src_key"].astype(str),
                         "window_start": off["window_end"] - f.p.window_ms, "window_end": off["window_end"],
                         "n_obs": off["n_obs"], "n_receivers": off["n_receivers"]})
    preds = ble.predict(WindowBatch(meta, off["tabular"], off["seq"], off["mask"], off["tsl"], off["pad"],
                                    f.seq_features))
    gate = json.loads((d / "gate.json").read_text())
    ok = apply_gate(off["tabular"], gate)
    if gate.get("rotation"):
        ok &= ~rotation_flags(df, off["src_key"].astype(str), off["window_end"], gate["rotation"])
    if gate.get("room"):
        from bledetect.oneshot import room_max_before
        src = off["src_key"].astype(str)
        ends = off["window_end"].astype(np.int64)
        gated = np.array([p.raw_score for p in preds]) * ok
        for i, p in enumerate(preds):
            if p.pred_class == GLASSES and ok[i]:
                m = room_max_before(ends, src, gated, int(ends[i]), src[i], gate["room"]["horizon_ms"])
                ok[i] = gated[i] > min(m, 0.999999)
    return {(p.src_key, int(p.window_end)): (p.raw_score, OTHER if (p.pred_class == GLASSES and not g) else p.pred_class)
            for p, g in zip(preds, ok)}


def test_realtime_matches_offline_with_gate(bundle, calib):
    """운영 경로(버퍼 E − keep_ms) 점수·판정 == 오프라인(세션 전체) 점수·판정, gate 포함."""
    d, sha = bundle
    cfg, sid = calib[3], calib[4]
    df, obs = _observations(cfg, sid)
    det = LgbmBundleDetector.load(d, sha)
    offline = _offline(d, df, 150_000)
    checked = 0
    ends_all = sorted({e for (_, e) in offline})
    for end_rel in ends_all:          # 방 적응 임계는 틱 이력을 쓰므로 모든 틱을 순서대로
        res = det.predict(RS, obs, T0 + end_rel, T0)
        assert len(res) == sum(1 for (_, e) in offline if e == end_rel)
        for r in res:
            sc, pc = offline[(r.src_key, end_rel)]
            assert r.raw_score == sc and r.pred_class.value == pc
            checked += 1
    assert checked > 0


def test_gate_only_changes_pred_class(bundle, calib):
    """gate 를 불가능한 범위로 바꾸면 GLASSES 판정만 사라지고 raw_score·결과 수는 그대로."""
    d, _ = bundle
    cfg, sid = calib[3], calib[4]
    _, obs = _observations(cfg, sid)
    det_a = LgbmBundleDetector.load(d, None)
    ends = [T0 + e for e in range(20_000, 150_000, 5_000)]
    a = [r for e in ends for r in det_a.predict(RS, obs, e, T0)]
    assert any(r.pred_class is PredClass.GLASSES for r in a)
    g = json.loads((d / "gate.json").read_text())
    g["rssi"] = {"min_dbm": 0.0, "or_rank_min": 2.0}
    _rewrite(d, "gate.json", g)
    det_b = LgbmBundleDetector.load(d, None)
    assert det_b.ready, det_b.not_ready_reason
    b = [r for e in ends for r in det_b.predict(RS, obs, e, T0)]
    assert len(a) == len(b)
    assert [r.raw_score for r in a] == [r.raw_score for r in b]
    assert not any(r.pred_class is PredClass.GLASSES for r in b)
    # b 는 점수 ≥ t_hi 인 창을 모두 막는다(a 에서는 그중 일부가 이미 방 적응 임계에 막혔을 수 있음)
    assert det_b.describe()["stats"]["gate_suppressed"] == sum(r.raw_score >= det_a.threshold for r in a)


def test_room_threshold_stream_equals_offline():
    """방 적응 임계: 틱 순서 실시간 상태(RoomThreshold) == 오프라인 계산(room_max_before)."""
    from bledetect.oneshot import RoomThreshold, room_max_before
    rng = np.random.default_rng(4)
    ends, srcs, gs = [], [], []
    for e in range(0, 200_000, 1000):
        for k in rng.choice(list("abcdefgh"), size=int(rng.integers(1, 6)), replace=False):
            ends.append(e); srcs.append(k); gs.append(float(rng.choice([0.0, rng.random(), 0.99, 0.999])))
    ends, srcs, gs = np.array(ends), np.array(srcs), np.array(gs)
    rt = RoomThreshold(30_000)
    for e in np.unique(ends):
        m = ends == e
        got = rt.suppress(int(e), srcs[m], gs[m])
        exp = np.array([g <= min(room_max_before(ends, srcs, gs, int(e), k, 30_000), 0.999999)
                        for k, g in zip(srcs[m], gs[m])])
        np.testing.assert_array_equal(got, exp)


def test_rotation_flags_buffer_equals_full():
    """주소 바뀜 이어짐 거르기: 세션 전체로 계산한 값 == 운영 버퍼(E − 21 s, E] 로 계산한 값."""
    from bledetect.oneshot import ROTATION_DEFAULT, rotation_flags
    rng = np.random.default_rng(1)
    rows = []
    t = 0
    for i in range(40):                       # 300 ms 주기로 3–8 s 마다 주소를 바꾸는 기기
        life = int(rng.integers(3_000, 8_000))
        for k in range(0, life, 300):
            rows.append((f"r{i:02d}", t + k, -50 + int(rng.integers(-3, 3))))
        t += life + int(rng.integers(50, 400))
    for k in range(0, t, 1005):               # 고정 주소 기기
        rows.append(("glas", k + 500, -55))
    df = pd.DataFrame(rows, columns=["src_key", "t_aligned_ms", "rssi_dbm"]).assign(
        pdu_type="ADV_IND", company_id=None, service_uuids=None, tx_power_dbm=None).sort_values("t_aligned_ms")
    src = df["src_key"].to_numpy()
    ends = (df["t_aligned_ms"].to_numpy() // 1000 + 1) * 1000
    full = rotation_flags(df, src, ends, ROTATION_DEFAULT)
    t_al = df["t_aligned_ms"].to_numpy()
    buf = np.array([rotation_flags(df[(t_al > e - 21_000) & (t_al <= e)], np.array([s]), np.array([e]), ROTATION_DEFAULT)[0]
                    for s, e in zip(src, ends)])
    np.testing.assert_array_equal(full, buf)
    assert full[src != "glas"].mean() > 0.5 and not full[src == "glas"].any()


def test_calibration_report_sane(calib):
    rep = calib[2]
    assert rep["n_glasses_windows"] >= 20 and rep["n_trial_windows"] > 0
    assert np.isfinite(rep["pstar_ms"]) and 90 <= rep["pstar_ms"] <= 130   # 합성 안경 광고 100 ms + 지터
