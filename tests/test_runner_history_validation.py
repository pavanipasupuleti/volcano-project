import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from runner_history import completed_run_ids


class HistoryValidationTests(unittest.TestCase):
    def check_invalid(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.csv"
            path.write_text(text)
            before = path.read_bytes()
            with self.assertRaises((ValueError, csv.Error)):
                completed_run_ids(path)
            self.assertEqual(path.read_bytes(), before)

    def test_empty_file_rejected(self):
        self.check_invalid("")

    def test_missing_required_header_rejected(self):
        self.check_invalid("run_id,run_error\nr1,\n")

    def test_duplicate_header_rejected(self):
        self.check_invalid(
            "run_id,run_error,cleanup_error,run_id\nr1,,,r1\n")

    def test_duplicate_run_id_rejected(self):
        self.check_invalid(
            "run_id,run_error,cleanup_error\nr1,,\nr1,,\n")

    def test_blank_run_id_rejected(self):
        self.check_invalid("run_id,run_error,cleanup_error\n,,\n")

    def test_padded_run_id_rejected(self):
        self.check_invalid("run_id,run_error,cleanup_error\n r1,,\n")

    def test_missing_cell_rejected(self):
        self.check_invalid("run_id,run_error,cleanup_error\nr1,\n")

    def test_extra_cell_rejected(self):
        self.check_invalid(
            "run_id,run_error,cleanup_error\nr1,,,unexpected\n")

    def test_unterminated_quote_rejected(self):
        self.check_invalid(
            'run_id,run_error,cleanup_error\nr1,"unfinished\n')

    def test_header_only_history_is_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.csv"
            path.write_text("run_id,run_error,cleanup_error\n")
            self.assertEqual(completed_run_ids(path), set())

    def test_missing_history_is_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.csv"
            self.assertEqual(completed_run_ids(path), set())
            self.assertFalse(path.exists())

    def test_marker_blocks_even_without_csv(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.csv"
            marker = Path(str(path) + ".blocked.json")
            marker.write_text("{}")
            with self.assertRaises(ValueError):
                completed_run_ids(path)
            self.assertEqual(marker.read_text(), "{}")
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
