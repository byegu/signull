"""tools/aiglass/ble_coex: 일련번호 놓침 비율·엿듣기 멈춤·업링크 지표 손계산 테스트(합성 기록)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aiglass import ble_coex


class SeqGapsTest(unittest.TestCase):
    def test_basic_gap(self):
        g = ble_coex.seq_gaps([10, 11, 13, 14])  # 12 놓침
        self.assertEqual((g["rx"], g["missed"]), (4, 1))
        self.assertAlmostEqual(g["miss_ratio"], 1 / 5)

    def test_wrap_dup_back(self):
        # 4094, 4095, 0(순환), 0(중복), 3(1·2 놓침), 2(역순 → 공백 아님)
        g = ble_coex.seq_gaps([4094, 4095, 0, 0, 3, 2])
        self.assertEqual((g["rx"], g["missed"], g["dup"], g["back"]), (4, 2, 1, 1))
        self.assertAlmostEqual(g["miss_ratio"], 2 / 6)

    def test_empty(self):
        self.assertIsNone(ble_coex.seq_gaps([])["miss_ratio"])


def recording(path: Path):
    """창 2개: OFF(놓침 0), ON(놓침 1/5, 멈춤 200 ms, 데이터그램 seq 0·2 → 유실 1)."""
    R = []
    t = 1_000_000

    def obs(seq, td):
        return {"src": "sensor", "t_host_ms": t, "msg": {"type": "obs", "device_token": "ref0", "wifi_seq": seq,
                                                         "t_dev_ms": td, "wifi_frame_subtype": "beacon"}}
    R.append({"src": "marker", "phase": "start", "block": "near", "cond": "OFF", "rep": 1, "t_host_ms": t})
    R += [obs(s, 100 + i) for i, s in enumerate([1, 2, 3, 4])]
    R.append({"src": "marker", "phase": "end", "block": "near", "cond": "OFF", "rep": 1, "t_host_ms": t + 10_000, "tail_ms": 0})
    R.append({"src": "other", "cond": "OFF", "rep": 1, "n_obs": 20, "n_beacon": 10, "n_src": 3, "n_obs_total": 24,
              "t_dev_first": 100, "t_dev_last": 200, "t_host_ms": t + 10_000})
    t2 = t + 20_000
    R.append({"src": "marker", "phase": "start", "block": "near", "cond": "ON", "rep": 1, "t_host_ms": t2})
    R += [obs(s, 1000 + i) for i, s in enumerate([50, 51, 53, 54])]
    R.append({"src": "sensor", "t_host_ms": t2 + 500, "msg": {"type": "upburst", "dur_ms": 200, "paused": True}})
    R.append({"src": "sensor", "t_host_ms": t2 + 600, "msg": {"type": "upburst", "dur_ms": 2, "paused": False}})
    R.append({"src": "gwdg", "t_host_ms": t2 + 1000, "oid": "S", "boot_id": 1, "seq": 0, "t_gw_ms": 5000,
              "t_dev_last": 1000, "obs_t": [1000, 1001]})
    R.append({"src": "gwdg", "t_host_ms": t2 + 11_000, "oid": "S", "boot_id": 1, "seq": 2, "t_gw_ms": 5300,
              "t_dev_last": 1100, "obs_t": [1100, 1500]})  # tail 안, 1500 은 창 밖
    R.append({"src": "marker", "phase": "end", "block": "near", "cond": "ON", "rep": 1, "t_host_ms": t2 + 10_000, "tail_ms": 3000})
    R.append({"src": "other", "cond": "ON", "rep": 1, "n_obs": 10, "n_beacon": 5, "n_src": 2, "n_obs_total": 4,
              "t_dev_first": 1000, "t_dev_last": 1200, "t_host_ms": t2 + 10_000})
    path.write_text("\n".join(json.dumps(r) for r in R) + "\n")


class AnalyzeTest(unittest.TestCase):
    def test_hand_computed(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "rec.jsonl"
            recording(f)
            cfg = {"experiment_id": "EXP-TEST", "data_status": "synthetic_example", "ble_coex": {"baseline": "OFF"}}
            with mock.patch.object(ble_coex, "results_dir", lambda exp: Path(d) / "res"):
                out = ble_coex.analyze(cfg, [str(f)])
            rows = {r["condition_id"]: r for r in _csv(out / "windows.csv")}
            off, on = rows["OFF"], rows["ON"]
            self.assertEqual(float(off["miss_ratio"]), 0.0)
            self.assertEqual(float(off["other_obs_per_s"]), 2.0)  # 20 / 10 s
            self.assertAlmostEqual(float(on["miss_ratio"]), 0.2)
            self.assertAlmostEqual(float(on["gap_frac"]), 0.02)   # 200 ms / 10 s (paused 만)
            self.assertEqual(int(on["n_dg"]), 2)
            self.assertEqual(int(on["dg_lost"]), 1)
            self.assertEqual(int(on["ble_obs_in_win"]), 3)        # 1000, 1001, 1100 (1500 제외)
            self.assertAlmostEqual(float(on["delivery"]), 0.75)   # 3 / 4
            # 지연: 오프셋 4000, 4200 → 최솟값 대비 0, 200
            self.assertEqual(float(on["lat_extra_p90_ms"]), 200)
            summ = {r["condition_id"]: r for r in _csv(out / "summary.csv")}
            self.assertAlmostEqual(float(summ["ON"]["miss_minus_off_pp"]), 20.0)
            self.assertTrue((out / "run_manifest.json").exists())


def _csv(p):
    import csv
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


if __name__ == "__main__":
    unittest.main()
