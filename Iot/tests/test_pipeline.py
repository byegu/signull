"""탐지 규칙, 데이터 검증, 비식별화, 예시 파이프라인 통합 테스트."""

import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from aiglass import anonymize
from aiglass.common import ROOT, load_config
from aiglass.detector import predict_trial
from aiglass.schema import Report, validate_config, validate_inputs

EXAMPLE = "experiments/EXP-0000-example/config.json"


def obs(t, **kw):
    return {"t_rel_s": str(t), "modality": "ble", "rssi_dbm": "-60", **kw}


class DetectorTest(unittest.TestCase):
    DET = {
        "window_s": 30, "min_rssi_dbm": -90, "min_matching_observations": 2,
        "signatures": {
            "A": [{"modality": "ble", "ble_company_id": ["0xFFFF"], "ble_service_uuids": ["FFF0"]}],
            "B": [{"modality": "ble", "ble_service_uuids": ["FFF1"]}],
        },
    }

    def test_decision_time_is_nth_match(self):
        o = [obs(1, ble_company_id="0xFFFF", ble_service_uuids="FFF0"),
             obs(2, ble_service_uuids="AAAA"),
             obs(4, ble_company_id="0xffff", ble_service_uuids="1234;fff0")]
        p = predict_trial(o, {}, self.DET, ["ble"])
        self.assertEqual(p["pred_label"], "A")
        self.assertEqual(p["decision_time_s"], 4.0)

    def test_rule_requires_all_fields(self):
        o = [obs(1, ble_company_id="0xFFFF", ble_service_uuids="FFF9")] * 3
        self.assertEqual(predict_trial(o, {}, self.DET, ["ble"])["pred_label"], "none")

    def test_rssi_threshold_and_modality_filter(self):
        o = [obs(1, ble_service_uuids="FFF1", rssi_dbm="-95"), obs(2, ble_service_uuids="FFF1", rssi_dbm="-95")]
        self.assertFalse(predict_trial(o, {}, self.DET, ["ble"])["pred_present"])
        o = [obs(1, ble_service_uuids="FFF1"), obs(2, ble_service_uuids="FFF1")]
        self.assertFalse(predict_trial(o, {}, self.DET, ["wifi"])["pred_present"])
        self.assertTrue(predict_trial(o, {}, self.DET, ["ble"])["pred_present"])


class ValidationTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config(EXAMPLE)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _write(self, name, header, rows):
        p = Path(self.tmp.name) / name
        with p.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        return str(p)

    def test_example_config_valid(self):
        rep = Report()
        validate_config(self.cfg, rep)
        validate_inputs(self.cfg, rep)
        self.assertEqual(rep.errors, [])

    def test_forbidden_column_and_mac_value_rejected(self):
        trials = self._write("t.csv", ["trial_id", "condition_id", "repetition"], [["T1", "N-empty", "1"]])
        o1 = self._write("o1.csv", ["trial_id", "t_rel_s", "observer_id", "modality", "device_token", "ssid"],
                         [["T1", "1", "OBS-BLE-1", "ble", "abc", "home"]])
        rep = Report()
        validate_inputs(self.cfg, rep, o1, trials)
        self.assertTrue(any("금지된 컬럼 'ssid'" in e for e in rep.errors))
        o2 = self._write("o2.csv", ["trial_id", "t_rel_s", "observer_id", "modality", "device_token"],
                         [["T1", "1", "OBS-BLE-1", "ble", "AA:BB:CC:DD:EE:FF"]])
        rep = Report()
        validate_inputs(self.cfg, rep, o2, trials)
        self.assertTrue(any("MAC 주소 형태" in e for e in rep.errors))

    def test_real_data_needs_no_ethics_block(self):
        # 승인은 외부 승인 사이트에서 관리 (2026-11-03): ethics 키가 없어도 실측 설정이 통과한다
        cfg = dict(self.cfg, data_status="real")
        cfg.pop("ethics", None)
        rep = Report()
        validate_config(cfg, rep)
        self.assertTrue(rep.ok, rep.errors)
        self.assertFalse(any("ethics" in m for m in rep.errors + rep.warnings))


class AnonymizeTest(unittest.TestCase):
    def test_hmac_token_stable_and_key_dependent(self):
        k1, k2 = b"1" * 32, b"2" * 32
        self.assertEqual(anonymize.token(k1, "AA:BB:CC:DD:EE:FF"), anonymize.token(k1, "aa-bb-cc-dd-ee-ff"))
        self.assertNotEqual(anonymize.token(k1, "AA:BB:CC:DD:EE:FF"), anonymize.token(k2, "AA:BB:CC:DD:EE:FF"))

    def test_csv_drops_address_column(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst, key = Path(d) / "in.csv", Path(d) / "out.csv", Path(d) / "k.key"
            src.write_text("mac,ssid,rssi_dbm\nAA:BB:CC:DD:EE:FF,home,-50\n")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                anonymize.anonymize_csv(str(src), str(dst), "mac", "EXP-9999-test", str(key), drop=["ssid"])
            with dst.open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(set(rows[0]), {"device_token", "rssi_dbm"})
            self.assertEqual(oct(os.stat(key).st_mode & 0o777), "0o600")


class ExamplePipelineTest(unittest.TestCase):
    """make metrics 결과(results/EXP-0000-example/latest)가 있으면 구조를 확인한다."""

    def test_latest_results_marked_synthetic(self):
        latest = ROOT / "results" / "EXP-0000-example" / "latest"
        if not (latest / "metrics.json").exists():
            self.skipTest("먼저 make metrics 실행")
        m = json.loads((latest / "metrics.json").read_text())
        self.assertEqual(m["data_status"], "synthetic_example")
        self.assertIn("SYNTHETIC", m["notice"])
        self.assertTrue({"ble", "wifi", "ble+wifi"} <= set(m["summary"]))
        man = json.loads((latest / "run_manifest.json").read_text())
        for key in ("run_id", "executed_at_utc", "invocation", "environment", "config", "inputs"):
            self.assertIn(key, man)


if __name__ == "__main__":
    unittest.main()
