"""번들 검증·환경 규칙(같은 프로세스 조립, 01 §7.1 F10·F15, 00-decisions).

- 번들 누락·sha 불일치·파일 변조 → readiness false(이유에 detector), 수집 계속, 사건 0.
- prod 에서 개발용 탐지기 → 설정 단계 거부. prod 에서 비실측(synthetic/lab) 맵 → 위치 UNAVAILABLE.
입력은 합성(data_status=synthetic).
"""
from __future__ import annotations

import shutil

import pytest

pytest.importorskip("glasspipe.app", reason="구현 모듈 없음: glasspipe.app")

from fixtures import synth  # noqa: E402
from fixtures.fake_service import FakeService  # noqa: E402
from fixtures.fakes import ScriptedDetector  # noqa: E402
from inproc import FPMAP_ID, LAYOUT_VERSION, ROOM, SEATS, SENSOR_XY, Rig, room, rssi_at, scenario_batches  # noqa: E402
from inproc import wait_sink_drained  # noqa: E402
from procutil import LAB_BUNDLE, sha256_file  # noqa: E402

START = 1_800_000_000_000
A1 = synth.tok("a", 1)
FPMAP = synth.synth_fpmap(FPMAP_ID, ROOM, LAYOUT_VERSION, SEATS, SENSOR_XY)
HAVE_LAB = (LAB_BUNDLE / "bundle_manifest.json").exists()


@pytest.fixture
def svc():
    with FakeService(sessions={"101": {"room_id": "27"}}) as s:
        yield s


def _bundle_root(tmp, case):
    root = tmp / "bundles"
    (root / "detect").mkdir(parents=True)
    (root / "fpmap").mkdir()
    if case == "missing":
        return root, "0" * 64
    shutil.copytree(LAB_BUNDLE, root / "detect/lab-v0")
    sha = sha256_file(root / "detect/lab-v0/bundle_manifest.json")
    if case == "sha_mismatch":
        sha = "f" * 64
    elif case == "file_tampered":
        p = root / "detect/lab-v0/model.txt"
        b = bytearray(p.read_bytes())
        b[-2] = (b[-2] + 1) % 256
        p.write_bytes(bytes(b))
    elif case == "manifest_missing_file":
        (root / "detect/lab-v0/featurizer.json").unlink()
    return root, sha


@pytest.mark.parametrize("case", ["missing", "sha_mismatch", "file_tampered", "manifest_missing_file"])
def test_f10_bad_bundle_not_ready_ingest_continues_no_events(tmp_path, svc, case):
    if case != "missing" and not HAVE_LAB:
        pytest.skip("lab-v0 번들 없음")
    root, sha = _bundle_root(tmp_path, case)
    rig = Rig(tmp_path, svc.base_url, [room()], bundle_root=root, bundle_id="lab-v0", sha=sha,
              fpmaps={FPMAP_ID: FPMAP})
    try:
        ok, body = rig.engine.readiness()
        assert not ok and any(r.startswith("detector") for r in body["reasons"]), body
        g, bs = scenario_batches([synth.glasses_like(A1, rssi_at("P1"))], START, 20)
        rig.run_timeline({g.gateway_id: bs})
        st = rig.engine.status()
        assert st["ingest"]["obs_accepted"] > 0, "탐지기 미준비에 수집이 멈춤"
        assert st["detector"]["ready"] is False and st["detector"]["not_ready_reason"]
        assert rig.engine.health()[0]
        assert svc.requests == [], "미준비 탐지기로 사건 전송(몰래 대체 금지)"
    finally:
        rig.close()


@pytest.mark.skipif(not HAVE_LAB, reason="lab-v0 번들 없음(git 미포함)")
def test_valid_lab_bundle_ready(tmp_path, svc):
    root, sha = _bundle_root(tmp_path, "ok")
    rig = Rig(tmp_path, svc.base_url, [room()], bundle_root=root, bundle_id="lab-v0", sha=sha)
    try:
        ok, body = rig.engine.readiness()
        assert ok, body
        d = rig.engine.status()["detector"]
        assert d["bundle_id"] == "lab-v0" and d.get("data_status") == "lab_experiment", d
    finally:
        rig.close()


def test_f15_prod_refuses_dev_detector_config():
    from glasspipe.config import GlasspipeConfig
    from glasspipe.contract import ConfigError

    with pytest.raises(ConfigError):
        GlasspipeConfig(env="prod", allow_dev_detector=True, api_base_url="http://api:8080", api_token="t",
                        mqtt_password="p", detect_bundle_id="lab-v0", detect_bundle_sha256="0" * 64)
    with pytest.raises(ConfigError):
        GlasspipeConfig.from_env({"GLASSPIPE_ENV": "prod", "GLASSPIPE_ALLOW_DEV_DETECTOR": "true",
                                  "GLASSPIPE_API_BASE_URL": "http://api:8080", "GLASSPIPE_API_TOKEN": "t",
                                  "GLASSPIPE_MQTT_PASSWORD": "p", "GLASSPIPE_DETECT_BUNDLE_ID": "lab-v0",
                                  "GLASSPIPE_DETECT_BUNDLE_SHA256": "0" * 64})


def test_dev_without_bundle_and_without_dev_flag_is_not_ready(tmp_path, svc):
    rig = Rig(tmp_path, svc.base_url, [room()], bundle_id=None)
    try:
        ok, body = rig.engine.readiness()
        assert not ok and any(r.startswith("detector") for r in body["reasons"]), body
    finally:
        rig.close()


def test_prod_refuses_non_real_map_unavailable(tmp_path, svc):
    """prod 에서 data_status != real 맵(synthetic) → 위치 UNAVAILABLE, seatCandidates null."""
    if not HAVE_LAB:
        pytest.skip("prod 설정은 번들 ID·sha 필수 — lab-v0 번들 없음")
    root, sha = _bundle_root(tmp_path, "ok")
    rig = Rig(tmp_path, svc.base_url, [room()], detector=ScriptedDetector(), bundle_root=root, bundle_id="lab-v0",
              sha=sha, fpmaps={FPMAP_ID: FPMAP}, env="prod", topic_env="prod",
              cfg_over={"mqtt_password": "dummy"})
    try:
        g = synth.Gateway("GW-V1", env="prod")
        rxs = synth.receivers(["OBS-S1", "OBS-S2", "OBS-S3", "OBS-S4"])
        lines = synth.obs_lines([synth.glasses_like(A1, rssi_at("P1"))], rxs, START, 40)
        g.data_kind = "LIVE"
        rig.run_timeline({"GW-V1": g.batches(lines)}, topic_env="prod")
        wait_sink_drained(rig, svc)
        oks = svc.ok_requests()
        assert oks, "사건이 없음"
        assert all(r.body["analysis"]["location"]["state"] == "UNAVAILABLE" and r.body["seatCandidates"] is None
                   for r in oks), [r.body["analysis"]["location"] for r in oks][-1]
    finally:
        rig.close()


class _NoAlertParamsDetector:
    """gp-1.1 이전 모양(alert_params 없음) 탐지기. ScriptedDetector 에 위임."""

    def __init__(self):
        self._d = ScriptedDetector()

    ready = property(lambda self: True)
    not_ready_reason = property(lambda self: None)
    bundle_id = property(lambda self: self._d.bundle_id)

    def describe(self):
        return self._d.describe()

    def predict(self, *a):
        return self._d.predict(*a)


def test_d03_detector_without_alert_params_reported_in_readyz(tmp_path, svc):
    rig = Rig(tmp_path, svc.base_url, [room()], detector=_NoAlertParamsDetector())
    try:
        ok, body = rig.engine.readiness()
        assert not ok and "tracker:detector_missing_alert_params" in body["reasons"], body
    finally:
        rig.close()
