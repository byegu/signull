"""CLI 유틸리티 테스트: 필터 연산, 부분집합 저장, 그래프, 오류 메시지."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from aiglass import datasets, plot
from aiglass.__main__ import main
from aiglass.common import processed_dir, read_csv
from aiglass.datasets import DataError, _matches
from aiglass.svg import grouped_bar_chart

EXP = "EXP-0000-example"


def run_cli(*argv) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class MatchTest(unittest.TestCase):
    def test_numeric_ops(self):
        self.assertTrue(_matches("3", "le", "3", 3.0, False))
        self.assertFalse(_matches("8", "le", "3", 3.0, False))
        self.assertTrue(_matches("8", "gt", "3", 3.0, False))

    def test_empty_values(self):
        self.assertFalse(_matches("", "le", "3", 3.0, False))
        self.assertTrue(_matches("", "le", "3", 3.0, True))

    def test_text_ops(self):
        self.assertTrue(_matches("Active", "eq", "active", None, False))
        self.assertTrue(_matches("3.0", "eq", "3", 3.0, False))
        self.assertTrue(_matches("wifi", "in", "ble,wifi", None, False))
        self.assertTrue(_matches("1234;FFF0", "contains", "fff0", None, False))
        self.assertTrue(_matches("idle", "ne", "active", None, False))


class FilterTest(unittest.TestCase):
    NAME = "_unittest-near"

    def setUp(self):
        if not (processed_dir(EXP) / datasets.TRIALS_FILE).exists():
            self.skipTest("먼저 make preprocess")

    def tearDown(self):
        shutil.rmtree(processed_dir(EXP) / "subsets" / self.NAME, ignore_errors=True)

    def test_trial_level_filter_saves_subset(self):
        with contextlib.redirect_stdout(io.StringIO()):
            out = datasets.data_filter(EXP, "distance_m", "le", "3", name=self.NAME)
        trials = read_csv(out / datasets.TRIALS_FILE)
        self.assertTrue(trials)
        self.assertTrue(all(float(t["distance_m"]) <= 3 for t in trials))
        ids = {t["trial_id"] for t in trials}
        self.assertTrue(all(o["trial_id"] in ids for o in read_csv(out / datasets.OBS_FILE)))
        m = json.loads((out / "subset_manifest.json").read_text())
        self.assertEqual(m["filter"]["field"], "distance_m")
        self.assertEqual(m["experiment_id"], EXP)
        self.assertIn("sha256", m["inputs"]["trials"])
        self.assertEqual(datasets.check_subset_fresh(EXP, self.NAME), [])

    def test_observation_level_filter_keeps_trials(self):
        with contextlib.redirect_stdout(io.StringIO()):
            out = datasets.data_filter(EXP, "modality", "eq", "ble", name=self.NAME)
        all_trials = read_csv(processed_dir(EXP) / datasets.TRIALS_FILE)
        self.assertEqual(len(read_csv(out / datasets.TRIALS_FILE)), len(all_trials))
        self.assertTrue(all(o["modality"] == "ble" for o in read_csv(out / datasets.OBS_FILE)))

    def test_bad_arguments_explain_cause(self):
        with self.assertRaisesRegex(DataError, "사용 가능: .*distance_m"):
            datasets.data_filter(EXP, "distance", "le", "3")
        with self.assertRaisesRegex(DataError, "OP 'between'"):
            datasets.data_filter(EXP, "distance_m", "between", "3")
        with self.assertRaisesRegex(DataError, "숫자 VALUE"):
            datasets.data_filter(EXP, "distance_m", "le", "near")
        with self.assertRaisesRegex(DataError, "숫자 필드가 아닙니다"):
            datasets.data_filter(EXP, "device_state", "le", "3")


class CliErrorTest(unittest.TestCase):
    def test_unknown_experiment(self):
        code, _, err = run_cli("metrics", "--exp", "EXP-999")
        self.assertEqual(code, 2)
        self.assertIn("EXP-999", err)
        self.assertIn(EXP, err)

    def test_unknown_metric_and_subset(self):
        code, _, err = run_cli("plot", "--exp", EXP, "--metric", "foo")
        self.assertEqual(code, 2)
        self.assertIn("detection_rate", err)
        code, _, err = run_cli("metrics", "--exp", EXP, "--subset", "no-such-subset")
        self.assertEqual(code, 2)
        self.assertIn("data-filter", err)


class SvgTest(unittest.TestCase):
    def test_chart_is_valid_svg_with_na_and_ci(self):
        with tempfile.TemporaryDirectory() as d:
            p = grouped_bar_chart(Path(d) / "c.svg", "t", ["1", "3"], ["ble", "wifi"],
                                  [[0.5, None], [1.0, 0.25]], intervals=[[(0.3, 0.7), None], [None, None]],
                                  synthetic=True)
            root = ET.parse(p).getroot()
            text = "".join(root.itertext())
            self.assertIn("n/a", text)
            self.assertIn("합성", text)

    def test_metric_catalog_units(self):
        self.assertEqual(plot.METRICS["latency_median"][2], "s")
        self.assertEqual(plot.METRICS["detection_rate"][1], "recall")


if __name__ == "__main__":
    unittest.main()
