"""위치 추정(locate)·비교(locate-compare) 테스트.

모든 입력은 이 파일이 임시 폴더에 만드는 **합성 기록**이다(실측 아님). 결과 폴더도 임시 폴더로 바꿔 저장소에 남기지 않는다.
합성 모델: RSSI = A − 10·n·log10(d) + 채널·센서·점별 고정 다중경로 편차 + 잡음. 채널 정보가 있으면 이 편차를
학습할 수 있으므로 +ch 변형이 더 정확해야 한다는 "흐름 점검"이지, 실제 효과의 근거가 아니다.
"""

import json
import math
import random
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from aiglass import locate
from aiglass.common import load_config
from aiglass.datasets import DataError

EXP = "EXP-012-loc-chanprobe"


def cfg_copy(**loc_overrides) -> dict:
    cfg = load_config(f"experiments/{EXP}/config.json")
    cfg["data_status"] = "synthetic_example"
    cfg["localization"].update(bootstrap=200, **loc_overrides)
    return cfg


def synth_record(path: Path, cfg: dict, with_channel: bool, seed: int, visits: int = 2, secs: int = 8,
                 fading_db: float = 6.0, noise_db: float = 1.5) -> None:
    """센서 4개 기록을 한 파일에 담는다(실제로는 센서마다 파일이 따로여도 같다)."""
    loc = cfg["localization"]
    rng = random.Random(seed)
    fade_rng = random.Random(99)  # 다중경로 편차는 두 단계에 같게(같은 방·같은 배치)
    fade = {(a, c, p): fade_rng.gauss(0, fading_db)
            for a in loc["anchors"] for c in (37, 38, 39) for p in loc["points"]}
    t = 1_000_000
    lines = [{"t_host_ms": t, "src": "session", "experiment_id": EXP, "data_status": "synthetic_example"}]
    order = list(loc["points"])
    for v in range(visits):
        rng.shuffle(order)
        for p in order:
            lines.append({"t_host_ms": t, "src": "marker", "state": p})
            px, py = loc["points"][p]["x"], loc["points"][p]["y"]
            for k in range(secs * 10):  # 100 ms 광고, 센서마다 그때 스캔 중인 채널 하나로 받는다
                tt = t + k * 100
                for a, pos in loc["anchors"].items():
                    ch = 37 + ((tt // 60) % 3)
                    d = max(0.1, math.hypot(px - pos["x"], py - pos["y"]))
                    rssi = -45 - 20 * math.log10(d) + fade[(a, ch, p)] + rng.gauss(0, noise_db)
                    msg = {"type": "obs", "observer_id": a, "t_dev_ms": tt, "modality": "ble",
                           "device_token": "synthtoken000000", "rssi_dbm": round(rssi), "channel": "",
                           "ble_company_id": "0xFFFF"}
                    if with_channel:
                        msg["ble_rx_chan"] = str(ch)
                    lines.append({"t_host_ms": tt, "src": "node", "msg": msg})
            t += secs * 1000
            lines.append({"t_host_ms": t, "src": "marker", "state": "moving"})
            t += 3000
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


class LocateTest(unittest.TestCase):
    def run_both(self, tmp: Path, cfg: dict):
        fa, fb = tmp / "a.jsonl", tmp / "b.jsonl"
        synth_record(fa, cfg, with_channel=False, seed=1)
        synth_record(fb, cfg, with_channel=True, seed=2)
        with unittest.mock.patch.object(locate, "results_dir", lambda e: tmp / "results" / e):
            oa = locate.run(cfg, "A-baseline", [str(fa)])
            ob = locate.run(cfg, "B-chanprobe", [str(fb)])
            oc = locate.compare(cfg)
        return oa, ob, oc

    def test_pipeline_and_channel_benefit_on_synthetic(self):
        cfg = cfg_copy()
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            oa, ob, oc = self.run_both(tmp, cfg)
            import csv
            rows_a = list(csv.DictReader((oa / "summary.csv").open(encoding="utf-8")))
            rows_b = list(csv.DictReader((ob / "summary.csv").open(encoding="utf-8")))
            va = {r["variant"]: r for r in rows_a}
            vb = {r["variant"]: r for r in rows_b}
            self.assertEqual(set(va), {"wcentroid", "pathloss", "knn"})  # A 에는 채널 값이 없다
            self.assertEqual(set(vb), {"wcentroid", "pathloss", "knn", "wcentroid+ch", "pathloss+ch", "knn+ch"})
            for r in rows_a + rows_b:
                self.assertEqual(float(r["coverage"]), 1.0)
                self.assertTrue(0 <= float(r["quadrant_acc"]) <= 1)
            # 합성 모델에서는 채널별 편차를 배우는 knn+ch 가 채널 무시 knn 보다 정확해야 한다
            self.assertLess(float(vb["knn+ch"]["error_median_m"]), float(vb["knn"]["error_median_m"]))
            comp = list(csv.DictReader((oc / "comparison.csv").open(encoding="utf-8")))
            kinds = {r["comparison"] for r in comp}
            self.assertEqual(kinds, {"between_phases", "channel_effect", "before_after"})
            knn_eff = next(r for r in comp if r["comparison"] == "channel_effect" and r["variant_a"] == "knn")
            self.assertLess(float(knn_eff["diff_median_m"]), 0)
            for name in ("error_cdf.svg", "error_summary.svg", "quadrant_acc.svg", "map_knn_ch.svg"):
                svg = (ob / "plots" / name).read_text(encoding="utf-8")
                self.assertIn("<svg", svg)
                self.assertIn("합성", svg)  # 합성 경고가 그래프에 붙는다
            for name in ("median_error.svg", "quadrant_acc.svg", "diff_median.svg", "cdf_knn.svg"):
                self.assertTrue((oc / "plots" / name).exists(), name)
            man = json.loads((ob / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(man["visits"]["P11"], 2)
            self.assertFalse(man["channel_field_verified"])
            self.assertTrue((tmp / "results" / EXP / "locate" / "B-chanprobe" / "latest" / "summary.csv").exists())

    def test_hand_computed_geometry(self):
        anchors = {"a": {"x": 0, "y": 0}, "b": {"x": 4, "y": 0}, "c": {"x": 4, "y": 4}, "d": {"x": 0, "y": 4}}
        # 같은 RSSI → 가중 중심은 정중앙
        self.assertEqual(locate.wcentroid({k: -60 for k in anchors}, anchors), (2.0, 2.0))
        # 20 dB 차 → 진폭 가중 10배
        x, y = locate.wcentroid({"a": -40, "b": -60, "c": -60, "d": -60}, anchors)
        self.assertAlmostEqual(x, (4 + 4) / 13)
        self.assertAlmostEqual(y, (4 + 4) / 13)
        # 경로손실 적합: RSSI = -40 - 20 log10 d 를 정확히 복원 (A=-40, n=2)
        A, n = locate.fit_pathloss([(d, -40 - 20 * math.log10(d)) for d in (0.5, 1, 2, 4)])
        self.assertAlmostEqual(A, -40)
        self.assertAlmostEqual(n, 2)
        self.assertEqual(locate.quadrant(0.5, 3.5, {"x": 2, "y": 2}), "WN")
        self.assertEqual(locate.median([3, 1, 2, 10]), 2.5)
        self.assertEqual(locate.pct([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.9), 9)

    def test_paired_diff_hand(self):
        ra = [{"point": p, "error_m": e} for p, e in (("P1", 1.0), ("P2", 2.0), ("P3", 3.0))]
        rb = [{"point": p, "error_m": e} for p, e in (("P1", 0.5), ("P2", 1.5), ("P3", 2.5))]
        d, lo, hi, n = locate.paired_diff(ra, rb, 200, 1)
        self.assertAlmostEqual(d, -0.5)
        self.assertAlmostEqual(lo, -0.5)  # 모든 점이 0.5 m 씩 줄었으므로 CI 도 한 점
        self.assertAlmostEqual(hi, -0.5)
        self.assertEqual(n, 3)

    def test_errors_are_actionable(self):
        cfg = cfg_copy()
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            fa = tmp / "a.jsonl"
            synth_record(fa, cfg, with_channel=False, seed=1, visits=1, secs=6)
            with unittest.mock.patch.object(locate, "results_dir", lambda e: tmp / "results" / e):
                with self.assertRaisesRegex(DataError, "channel_info=true"):
                    locate.run(cfg, "B-chanprobe", [str(fa)])
                with self.assertRaisesRegex(DataError, "기록 파일이 없습니다"):
                    locate.run(cfg, "A-baseline", [str(tmp / "missing.jsonl")])
                with self.assertRaisesRegex(DataError, "결과가 없습니다"):
                    locate.compare(cfg)
                # 방문 1회 → 보정이 필요한 방법은 n/a, 가중 중심만 계산
                out = locate.run(cfg, "A-baseline", [str(fa)])
                import csv
                v = {r["variant"]: r for r in csv.DictReader((out / "summary.csv").open(encoding="utf-8"))}
                self.assertNotEqual(v["wcentroid"]["error_median_m"], "")
                self.assertEqual(v["pathloss"]["error_median_m"], "")
                self.assertIn("방문 1회", v["pathloss"]["note"])


if __name__ == "__main__":
    unittest.main()
