"""탐지기 번들 검증·개발용 대체 탐지기·실제 lab-v0 번들 smoke 시험(I2).

정확도 시험이 아니다. 합성 관측은 경로 동작 확인용이며 점수·판정 값으로 탐지 성능을 주장하지 않는다.
"""
from __future__ import annotations

import importlib.util
import json
import math
import shutil
from pathlib import Path

import pytest

from glasspipe.contract import (AlertState, ClockSource, ConfigError, DataKind, Detector, NotReadyError, Observation,
                                PredClass)
from glasspipe.detect import LgbmBundleDetector, create_dev_detector
from glasspipe.detect import schema as S
from glasspipe.detect.dev import DEV_MODEL_ID, DevDetector

GP = Path(__file__).resolve().parents[2]
BLE = GP.parent / "ble-detect"
LAB_V0 = GP / "bundles" / "detect" / "lab-v0"
RS = "S1/R1"
T0 = 1_790_000_000_000


def _export_mod():
    spec = importlib.util.spec_from_file_location("export_bundle", GP / "tools" / "export_bundle.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="session")
def built_bundle(tmp_path_factory) -> tuple[Path, str]:
    latest = BLE / "runs" / "lgbm" / "LATEST_default"
    if not latest.is_file():
        pytest.skip("SKIP: ble-detect lgbm run(LATEST_default) 없음 — 번들 시험 생략")
    m = _export_mod()
    run = m._resolve_run(None, BLE)
    dest, sha = m.build_bundle(run, tmp_path_factory.mktemp("bundles"), "t-bundle")
    return dest, sha


@pytest.fixture()
def bundle(built_bundle, tmp_path) -> tuple[Path, str]:
    src, sha = built_bundle
    dst = tmp_path / "t-bundle"
    shutil.copytree(src, dst)
    return dst, sha


def _rewrite_manifest(d: Path, **changes) -> str:
    mp = d / S.MANIFEST_NAME
    m = json.loads(mp.read_text(encoding="utf-8"))
    m.update(changes)
    b = json.dumps(m, ensure_ascii=False, indent=1).encode("utf-8")
    mp.write_bytes(b)
    return S.sha256_bytes(b)


def _obs(src, t_ms, rx="OBS-B01", rs=RS, **kw) -> Observation:
    s, r = rs.split("/")
    base = dict(receiver_id=rx, src_key=src, t_host_ms=t_ms, t_obs_ms=t_ms, t_server_ms=t_ms,
                clock_source=ClockSource.ENVELOPE, gateway_id="gw1", data_kind=DataKind.SYNTHETIC, rssi_dbm=-60,
                pdu_type="ADV_IND", session_id=s, room_id=r)
    base.update(kw)
    return Observation(**base)


def _synthetic_obs():
    out = []
    for i in range(100):  # 10 s
        t = T0 + 100 * i
        out.append(_obs("a1b2c3d4e5f60718", t, company_id="0x004C", rx="OBS-B01" if i % 2 else "OBS-B02"))
        if i % 5 == 0:
            out.append(_obs("0f1e2d3c4b5a6978", t + 7, pdu_type="ADV_NONCONN_IND"))
    return sorted(out, key=lambda o: o.t_obs_ms)


# ---------------------------------------------------------------- 번들 검증 → not ready

def test_valid_bundle_ready(bundle):
    d, sha = bundle
    det = LgbmBundleDetector.load(d, sha, require_pinned=True)
    assert det.ready, det.not_ready_reason
    assert isinstance(det, Detector)
    info = det.describe()
    assert info["manifest_sha256"] == sha and info["manifest_sha256_pinned"] is True
    assert info["data_status"] == "lab_experiment"
    assert info["window_cfg"]["hop_s"] == 1.0
    a = det.alert_params
    assert (a.k, a.n, a.release_after_n, a.gap_release_ms) == (3, 5, 5, 30_000)


def test_missing_bundle_not_ready(tmp_path):
    det = LgbmBundleDetector.load(tmp_path / "nope", None)
    assert not det.ready and "missing" in det.not_ready_reason
    with pytest.raises(NotReadyError):
        det.predict(RS, [], T0, T0)


@pytest.mark.parametrize("name", list(S.MODEL_FILES) + [S.MANIFEST_NAME])
def test_missing_file_not_ready(bundle, name):
    d, _ = bundle
    (d / name).unlink()
    det = LgbmBundleDetector.load(d, None)
    assert not det.ready and name in det.not_ready_reason


def test_manifest_sha_mismatch_not_ready(bundle):
    d, _ = bundle
    det = LgbmBundleDetector.load(d, "0" * 64)
    assert not det.ready and det.not_ready_reason == "manifest sha256 mismatch"


def test_require_pinned_without_sha_not_ready(bundle):
    d, _ = bundle
    det = LgbmBundleDetector.load(d, None, require_pinned=True)
    assert not det.ready and "not pinned" in det.not_ready_reason
    assert LgbmBundleDetector.load(d, None).ready  # 고정 요구가 없으면 로드(개발용)


def test_file_sha_mismatch_not_ready(bundle):
    d, sha = bundle
    with open(d / "model.txt", "ab") as f:
        f.write(b"\n")
    det = LgbmBundleDetector.load(d, sha)
    assert not det.ready and det.not_ready_reason == "model.txt sha256 mismatch"


def test_feature_schema_hash_mismatch_not_ready(bundle):
    d, _ = bundle
    fp = d / "featurizer.json"
    fj = json.loads(fp.read_text(encoding="utf-8"))
    fj["window_cfg"]["window_s"] = 20.0  # 특징 정의 변경
    fp.write_text(json.dumps(fj, ensure_ascii=False, indent=1), encoding="utf-8")
    sha = _rewrite_manifest(d, files={n: S.sha256_file(d / n) for n in S.MODEL_FILES})  # 파일 해시는 맞춤
    det = LgbmBundleDetector.load(d, sha)
    assert not det.ready and det.not_ready_reason == "feature_schema_sha256 mismatch"


def test_forbidden_feature_not_ready(bundle):
    d, _ = bundle
    dp = d / "detector.json"
    dj = json.loads(dp.read_text(encoding="utf-8"))
    dj["features"] = dj["features"] + ["rssi_max_rx"]
    dp.write_text(json.dumps(dj, ensure_ascii=False), encoding="utf-8")
    fj = json.loads((d / "featurizer.json").read_text(encoding="utf-8"))
    sha = _rewrite_manifest(d, files={n: S.sha256_file(d / n) for n in S.MODEL_FILES},
                            feature_schema_sha256=S.feature_schema_sha256(dj, fj))
    det = LgbmBundleDetector.load(d, sha)
    assert not det.ready and det.not_ready_reason == "forbidden feature in model"


def test_unsupported_data_status_not_ready(bundle):
    d, _ = bundle
    sha = _rewrite_manifest(d, data_status="synthetic")
    assert LgbmBundleDetector.load(d, sha).not_ready_reason == "data_status not allowed"
    sha = _rewrite_manifest(d, data_status="lab_experiment")
    assert not LgbmBundleDetector.load(d, sha, allowed_data_status=("real",)).ready


def test_corrupt_model_not_ready_no_crash(bundle):
    d, _ = bundle
    (d / "model.txt").write_text("garbage", encoding="utf-8")
    sha = _rewrite_manifest(d, files={n: S.sha256_file(d / n) for n in S.MODEL_FILES})
    det = LgbmBundleDetector.load(d, sha)
    assert not det.ready and det.not_ready_reason.startswith("load error")


def test_bundle_has_no_tokens_and_no_session_list(built_bundle):
    d, _ = built_bundle
    for n in ("detector.json", "featurizer.json", "alert.json"):
        assert S.scan_tokens_json(json.loads((d / n).read_text(encoding="utf-8"))) == [], n
    assert S.scan_tokens_model_txt((d / "model.txt").read_text(encoding="utf-8")) == []
    fi = json.loads((d / "featurizer.json").read_text(encoding="utf-8"))["fit_info"]
    assert "fit_sessions" not in fi


def test_token_scan_detects_tokens():
    assert S.scan_tokens_json({"vocab": {"x": ["0x004C", "a1b2c3d4e5f60718"]}})
    assert S.scan_tokens_json({"src_keys": []})
    assert S.scan_tokens_json({"vocab": {"x": ["0x004C", "FEF3", "180A;D74BF424-F0B5-4956-8AC4-62527D43154A"]}}) == []
    assert S.scan_tokens_model_txt("feature_names=a b\npandas_categorical:[[\"a1b2c3d4e5f60718\"]]")
    assert S.scan_tokens_model_txt("leaf_value=0.1234567890123456 0.5") == []


def test_export_refuses_token_in_featurizer(tmp_path, built_bundle):
    m = _export_mod()
    run = m._resolve_run(None, BLE)
    fake_run = tmp_path / "run"
    shutil.copytree(run / "model", fake_run / "model")
    rm = json.loads((run / "run_manifest.json").read_text(encoding="utf-8"))
    fj = json.loads(Path(rm["featurizer"]).read_text(encoding="utf-8"))
    fj["vocab"]["cat_company_id"].append("a1b2c3d4e5f60718")
    (tmp_path / "featurizer.json").write_text(json.dumps(fj), encoding="utf-8")
    rm["featurizer"] = str(tmp_path / "featurizer.json")
    (fake_run / "run_manifest.json").write_text(json.dumps(rm), encoding="utf-8")
    with pytest.raises(m.ExportError):
        m.build_bundle(fake_run, tmp_path / "out", "bad")
    assert not (tmp_path / "out" / "detect" / "bad").exists()


# ---------------------------------------------------------------- 예측

def test_predict_synthetic_smoke(bundle):
    d, sha = bundle
    det = LgbmBundleDetector.load(d, sha)
    obs = _synthetic_obs()
    end = T0 + 10_000
    res = det.predict(RS, obs + [_obs("ffffeeeeddddcccc", end - 500, rs="S2/R9")], end, T0)
    assert {r.src_key for r in res} == {"a1b2c3d4e5f60718", "0f1e2d3c4b5a6978"}  # 다른 고사실 관측 제외
    for r in res:
        assert r.window_end_ms == end and r.alert_state is AlertState.NONE
        assert r.model_id == "lgbm" and r.bundle_id == "t-bundle" and r.score_type == "uncalibrated_lgbm_prob"
        assert math.isfinite(r.raw_score) and isinstance(r.pred_class, PredClass)
    a = next(r for r in res if r.src_key == "a1b2c3d4e5f60718")
    assert a.n_receivers == 2 and a.n_obs == 100
    assert det.predict(RS, obs, T0 + 60_000, T0) == []  # 창 밖 → 결과 없음(음성 아님)


def test_predict_matches_offline_featurizer(bundle):
    """운영 경로(Observation → buf_row → transform_at) 와 오프라인 transform_session 의 점수가 같다(실측 녹화 일부)."""
    pq = BLE / "data" / "obs" / "EXP-010-x01-signals" / "20261029T013924Z.parquet"
    if not pq.is_file():
        pytest.skip("SKIP: 실측 녹화 parquet 없음")
    import pandas as pd
    from bledetect.features import Featurizer
    from bledetect.interface import WindowBatch
    from bledetect.models.lgbm.detector import Detector as BleLgbm

    d, sha = bundle
    det = LgbmBundleDetector.load(d, sha)
    df = pd.read_parquet(pq)
    df = df[~df["is_exact_dup"].fillna(False)].sort_values(["t_aligned_ms", "receiver_id"], kind="stable")
    df = df[df["t_aligned_ms"] <= 20_000].reset_index(drop=True)

    def v(x, f=None):
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return None
        return f(x) if f else x

    obs = [Observation(receiver_id=r.receiver_id, src_key=r.src_key, t_host_ms=T0 + int(r.t_aligned_ms),
                       t_obs_ms=T0 + int(r.t_aligned_ms), t_server_ms=T0 + int(r.t_aligned_ms),
                       clock_source=ClockSource.SYNC, gateway_id="gw", data_kind=DataKind.REPLAY,
                       t_rx_dev_ms=int(r.t_rx_dev_ms), rssi_dbm=int(r.rssi_dbm), pdu_type=v(r.pdu_type),
                       company_id=v(r.company_id), service_uuids=v(r.service_uuids),
                       tx_power_dbm=v(r.tx_power_dbm, int), addr_kind=v(r.addr_kind), adv_props=v(r.adv_props),
                       adv_len=v(r.adv_len, int), ad_types=v(r.ad_types), flags=v(r.flags), mfg_len=v(r.mfg_len, int),
                       primary_phy=v(r.primary_phy), secondary_phy=v(r.secondary_phy), session_id="S1", room_id="R1")
           for r in df.itertuples()]
    f = Featurizer.load(d / "featurizer.json")
    off = f.transform_session(df, 20_000)
    ble = BleLgbm.load(d)
    meta = pd.DataFrame({"session_id": RS, "src_key": off["src_key"].astype(str),
                         "window_start": off["window_end"] - f.p.window_ms, "window_end": off["window_end"],
                         "n_obs": off["n_obs"], "n_receivers": off["n_receivers"]})
    preds = ble.predict(WindowBatch(meta, off["tabular"], off["seq"], off["mask"], off["tsl"], off["pad"],
                                    f.seq_features))
    offline = {(p.src_key, p.window_end): (p.raw_score, p.pred_class) for p in preds}
    checked = 0
    for end_rel in (5_000, 12_000, 20_000):
        for r in det.predict(RS, obs, T0 + end_rel, T0):
            sc, pc = offline[(r.src_key, end_rel)]
            assert r.raw_score == sc and r.pred_class.value == pc
            checked += 1
        n_off = sum(1 for (_, e) in offline if e == end_rel)
        assert n_off == len(det.predict(RS, obs, T0 + end_rel, T0))
    assert checked > 0


# ---------------------------------------------------------------- 실제 lab-v0 번들

def test_lab_v0_bundle_load_predict_smoke():
    if not (LAB_V0 / S.MANIFEST_NAME).is_file():
        pytest.skip("SKIP: bundles/detect/lab-v0 없음 (tools/export_bundle.py 로 생성)")
    sha = S.sha256_file(LAB_V0 / S.MANIFEST_NAME)
    det = LgbmBundleDetector.load(LAB_V0, sha, require_pinned=True)
    assert det.ready, det.not_ready_reason
    assert det.bundle_id == "lab-v0" and det.describe()["data_status"] == "lab_experiment"
    res = det.predict(RS, _synthetic_obs(), T0 + 10_000, T0)
    assert len(res) == 2 and all(math.isfinite(r.raw_score) for r in res)


# ---------------------------------------------------------------- 개발용 대체 탐지기

@pytest.mark.parametrize("allow,env", [(True, "prod"), (True, "PROD "), (False, "dev"), (True, ""), (True, None)])
def test_dev_detector_refused(allow, env):
    with pytest.raises(ConfigError):
        create_dev_detector(allow_dev=allow, env=env)


def test_dev_detector_direct_construction_refused():
    with pytest.raises(ConfigError):
        DevDetector()
    with pytest.raises(ConfigError):
        DevDetector.load(None)


def test_dev_detector_marks_results():
    det = create_dev_detector(allow_dev=True, env="dev", glasses_src_keys={"a1b2c3d4e5f60718"})
    assert det.ready and det.describe()["dev"] is True
    res = det.predict(RS, _synthetic_obs(), T0 + 10_000, T0)
    assert {r.model_id for r in res} == {DEV_MODEL_ID}
    by = {r.src_key: r.pred_class for r in res}
    assert by == {"a1b2c3d4e5f60718": PredClass.GLASSES, "0f1e2d3c4b5a6978": PredClass.OTHER}
