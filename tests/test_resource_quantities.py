"""Resource quantity conversion tests."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from resource_quantities import cpu_millicores, memory_bytes, parse_quantity


class ResourceQuantityTests(unittest.TestCase):
    def test_cpu_units(self):
        for value, expected in [
            ("100m", 100), ("4", 4000), ("3.9", 3900),
            ("16", 16000), ("0", 0), ("1e-3", 1),
        ]:
            with self.subTest(value=value):
                self.assertEqual(cpu_millicores(value), expected)

    def test_memory_units(self):
        for value, expected in [
            ("8Gi", 8 * 1024**3),
            ("12Gi", 12 * 1024**3),
            ("64Gi", 64 * 1024**3),
            ("128Gi", 128 * 1024**3),
            ("32Mi", 32 * 1024**2),
            ("1G", 10**9),
            ("1e6", 10**6),
            (1024, 1024),
        ]:
            with self.subTest(value=value):
                self.assertEqual(memory_bytes(value), expected)

    def test_fractional_units_round_up(self):
        self.assertEqual(cpu_millicores("1001u"), 2)
        self.assertEqual(memory_bytes("400m"), 1)

    def test_decimal_and_binary_units_are_distinct(self):
        self.assertNotEqual(memory_bytes("1G"), memory_bytes("1Gi"))

    def test_invalid_or_unsupported_values_are_rejected(self):
        for value in [
            "", "-1", "8GB", "1K", "NaN", " 4", None, True,
            0.5, "1e100", "9223372036854775808",
        ]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_quantity(value)


if __name__ == "__main__":
    unittest.main()
