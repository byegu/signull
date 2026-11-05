"""지표 공식 단위 테스트: 손으로 계산한 값과 비교."""

import unittest

from aiglass.metrics import (
    binary_counts,
    binary_metrics,
    confusion_matrix,
    latency_summary,
    multiclass_metrics,
    wilson_interval,
)


class BinaryMetricsTest(unittest.TestCase):
    def test_counts_and_ratios(self):
        # TP=3, FN=1, FP=1, TN=5
        y_true = [True, True, True, True, False, False, False, False, False, False]
        y_pred = [True, True, True, False, True, False, False, False, False, False]
        m = binary_metrics(binary_counts(y_true, y_pred))
        self.assertEqual((m["tp"], m["fn"], m["fp"], m["tn"]), (3, 1, 1, 5))
        self.assertAlmostEqual(m["precision"], 0.75)
        self.assertAlmostEqual(m["recall"], 0.75)
        self.assertAlmostEqual(m["f1"], 0.75)
        self.assertAlmostEqual(m["fpr"], 1 / 6)
        self.assertAlmostEqual(m["accuracy"], 0.8)

    def test_zero_denominator_is_none(self):
        m = binary_metrics(binary_counts([True, True], [True, False]))
        self.assertIsNone(m["fpr"])  # 음성 시행 없음
        self.assertIsNone(m["fpr_ci95_low"])

    def test_wilson_known_value(self):
        lo, hi = wilson_interval(8, 10)
        self.assertAlmostEqual(lo, 0.4902, places=3)
        self.assertAlmostEqual(hi, 0.9433, places=3)
        self.assertEqual(wilson_interval(0, 0), (None, None))


class MulticlassTest(unittest.TestCase):
    def test_per_class_and_macro(self):
        labels = ["A", "B", "none"]
        y_true = ["A", "A", "B", "B", "none", "none"]
        y_pred = ["A", "B", "B", "none", "none", "A"]
        m = multiclass_metrics(confusion_matrix(y_true, y_pred, labels), labels, exclude_from_macro=("none",))
        a, b = m["per_class"]["A"], m["per_class"]["B"]
        self.assertAlmostEqual(a["precision"], 0.5)  # A로 예측 2, 맞음 1
        self.assertAlmostEqual(a["recall"], 0.5)
        self.assertAlmostEqual(b["precision"], 0.5)
        self.assertAlmostEqual(b["recall"], 0.5)
        self.assertAlmostEqual(m["macro_f1"], 0.5)
        self.assertEqual(m["macro_over"], ["A", "B"])
        self.assertAlmostEqual(m["accuracy"], 0.5)


class LatencyTest(unittest.TestCase):
    def test_summary(self):
        s = latency_summary([4.0, 1.0, 2.0, 3.0])
        self.assertEqual(s["n_detected"], 4)
        self.assertAlmostEqual(s["mean_s"], 2.5)
        self.assertAlmostEqual(s["median_s"], 2.5)
        self.assertAlmostEqual(s["p90_s"], 3.7)

    def test_empty(self):
        s = latency_summary([])
        self.assertEqual(s["n_detected"], 0)
        self.assertIsNone(s["median_s"])


if __name__ == "__main__":
    unittest.main()
