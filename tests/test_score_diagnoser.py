"""Regression tests for strict diagnosis scoring."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import score_diagnoser as scorer


def prediction(run_id="r1", primary="insufficient_cpu", causes=None):
    return {
        "run_id": run_id,
        "diagnosed_primary": primary,
        "diagnosed_causes": primary if causes is None else causes,
    }


class ScorerTests(unittest.TestCase):
    def setUp(self):
        self.truth = {
            "r1": ("insufficient_cpu", {"insufficient_cpu"}),
        }

    def test_missing_prediction_rejected(self):
        truth = dict(self.truth)
        truth["r2"] = ("healthy", {"healthy"})
        with self.assertRaisesRegex(ValueError, "coverage"):
            scorer.evaluate([prediction()], truth)

    def test_extra_prediction_rejected(self):
        with self.assertRaisesRegex(ValueError, "coverage"):
            scorer.evaluate(
                [prediction(), prediction("unexpected")], self.truth
            )

    def test_duplicate_prediction_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            scorer.evaluate([prediction(), prediction()], self.truth)

    def test_duplicate_truth_rejected(self):
        row = {"run_id": "r1", "injected_cause": "insufficient_cpu"}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            scorer.truth_rows([row, row])

    def test_empty_inputs_rejected(self):
        with self.assertRaises(ValueError):
            scorer.evaluate([], self.truth)
        with self.assertRaises(ValueError):
            scorer.evaluate([prediction()], {})

    def test_invalid_prediction_label_rejected(self):
        with self.assertRaises(ValueError):
            scorer.evaluate([prediction(primary="invented_cause")], self.truth)

    def test_invalid_truth_label_rejected(self):
        with self.assertRaises(ValueError):
            scorer.truth_rows([
                {"run_id": "r1", "injected_cause": "invented_cause"}
            ])

    def test_inconsistent_primary_rejected(self):
        with self.assertRaises(ValueError):
            scorer.evaluate(
                [prediction(causes="insufficient_memory")], self.truth
            )

    def test_duplicate_predicted_causes_rejected(self):
        with self.assertRaises(ValueError):
            scorer.evaluate([
                prediction(causes="insufficient_cpu|insufficient_cpu")
            ], self.truth)

    def test_extra_cause_reduces_precision_and_exact_accuracy(self):
        report = scorer.evaluate([
            prediction(causes="insufficient_cpu|insufficient_memory")
        ], self.truth)
        self.assertEqual(report["total"]["any_accuracy"], 1.0)
        self.assertEqual(report["total"]["all_accuracy"], 1.0)
        self.assertEqual(report["total"]["exact_accuracy"], 0.0)
        micro = report["multilabel"]["micro"]
        self.assertEqual((micro["tp"], micro["fp"], micro["fn"]), (1, 1, 0))
        self.assertAlmostEqual(micro["precision"], 0.5)
        self.assertAlmostEqual(micro["recall"], 1.0)
        self.assertAlmostEqual(micro["f1"], 2 / 3)

    def test_partial_mixed_diagnosis_counts_missing_cause(self):
        truth = {
            "r1": ("mixed_cause", {"insufficient_cpu", "untolerated_taint"})
        }
        report = scorer.evaluate([prediction()], truth)
        self.assertEqual(report["total"]["any_accuracy"], 1.0)
        self.assertEqual(report["total"]["all_accuracy"], 0.0)
        self.assertEqual(report["total"]["exact_accuracy"], 0.0)
        micro = report["multilabel"]["micro"]
        self.assertEqual((micro["tp"], micro["fp"], micro["fn"]), (1, 0, 1))
        self.assertAlmostEqual(micro["f1"], 2 / 3)

    def test_abstention_counts_as_missed_truth(self):
        for label in ("unknown", "error"):
            with self.subTest(label=label):
                report = scorer.evaluate(
                    [prediction(primary=label, causes="")], self.truth
                )
                self.assertEqual(report["total"]["any_accuracy"], 0.0)
                micro = report["multilabel"]["micro"]
                self.assertEqual(
                    (micro["tp"], micro["fp"], micro["fn"]), (0, 0, 1)
                )

    def test_healthy_empty_causes_supported(self):
        report = scorer.evaluate(
            [prediction(primary="healthy", causes="")],
            {"r1": ("healthy", {"healthy"})},
        )
        self.assertEqual(report["total"]["exact_accuracy"], 1.0)

    def test_invalid_csv_inputs_rejected(self):
        cases = {
            "empty": "",
            "header_only": "run_id,injected_cause\n",
            "missing_column": "run_id\nr1\n",
            "duplicate_column": "run_id,run_id,injected_cause\nr1,r1,healthy\n",
            "short_row": "run_id,injected_cause\nr1\n",
            "extra_cell": "run_id,injected_cause\nr1,healthy,extra\n",
            "run_error": "run_id,injected_cause,run_error\nr1,healthy,API failed\n",
            "cleanup_error": "run_id,injected_cause,cleanup_error\nr1,healthy,delete failed\n",
            "scheduled": "run_id,injected_cause,scheduled\nr1,healthy,maybe\n",
        }
        with tempfile.TemporaryDirectory() as directory:
            for name, text in cases.items():
                with self.subTest(case=name):
                    path = Path(directory) / (name + ".csv")
                    path.write_text(text)
                    with self.assertRaises(ValueError):
                        scorer.read_rows(path, ["run_id", "injected_cause"])


if __name__ == "__main__":
    unittest.main()
