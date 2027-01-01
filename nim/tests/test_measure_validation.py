import math
import unittest
from nim import measure

class MeasurementValidation(unittest.TestCase):
    def test_bad_targets_never_pass(self):
        measured = {"size": [10, 20, 30], "volume": 6000}
        for target in ([1], [], "bad", {"bbox": [10, 20]}, {"bbox": [10, 20, "30"]},
                       {"volume": 0}, {"volume": float("nan")}, {"volum": 6000}):
            with self.subTest(target=target):
                self.assertIsNotNone(measure.check_expected(measured, target))

    def test_missing_or_invalid_measurement_never_passes_without_a_target(self):
        for measured in (None, {}, {"size": [1, 2, 3], "volume": float("nan")},
                         {"size": [1, 2, 3], "volume": 0}):
            with self.subTest(measured=measured):
                self.assertIsNotNone(measure.check_expected(measured, None))

    def test_bbox_limit_is_point_zero_five_mm_even_for_large_parts(self):
        self.assertIsNotNone(measure.check_expected(
            {"size": [100.2, 20, 30], "volume": 60000}, {"bbox": [100, 20, 30]}))

    def test_a_field_measurement_that_is_not_a_number_never_passes(self):
        # WO-136: NaN < 1 is False, so a NaN wall used to pass (verification, 2026-09-06).
        base = {"size": [20, 20, 20], "volume": 8000}
        for bad in (float("nan"), float("inf"), None, "0.9"):
            with self.subTest(wall=bad):
                verdict = measure.check_expected({**base, "min_wall": {"min": bad, "samples": 10}},
                                                 {"min_wall": {"mm": 1}})
                self.assertIsNotNone(verdict)
                self.assertIn("could not be measured", verdict)
            with self.subTest(p05=bad):
                self.assertIsNotNone(measure.check_expected(
                    {**base, "min_wall": {"min": 0.5, "p05": bad}},
                    {"min_wall": {"mm": 1, "stat": "p05"}}))
            with self.subTest(relief=bad):
                self.assertIsNotNone(measure.check_expected(
                    {**base, "relief": {"hits": 100, "relief": bad, "sd": 2.0, "face": "+Y"}},
                    {"relief": {"min": 0, "max": 5}}))
            with self.subTest(sd=bad):
                self.assertIsNotNone(measure.check_expected(
                    {**base, "relief": {"hits": 100, "relief": 2.0, "sd": bad, "face": "+Y"}},
                    {"relief": {"min": 0, "max": 5, "sd": 1.0}}))
        # A real number still compares: 0.0 is a real (failing) wall, 1.5 a passing one.
        self.assertIn("too thin", measure.check_expected(
            {**base, "min_wall": {"min": 0.0, "samples": 10}}, {"min_wall": {"mm": 1}}))
        self.assertIsNone(measure.check_expected(
            {**base, "min_wall": {"min": 1.5, "samples": 10}}, {"min_wall": {"mm": 1}}))
        self.assertIsNone(measure.check_expected(
            {**base, "relief": {"hits": 100, "relief": 2.0, "sd": 2.0, "face": "+Y"}},
            {"relief": {"min": 0, "max": 5, "sd": 1.0}}))

    def test_declarations_parse_whole_numbers_and_preserve_invalid_values(self):
        self.assertEqual(measure.parse_declared("# EXPECTED_VOLUME_MM3: 1e3"), {"volume": 1000})
        self.assertIsNotNone(measure.check_expected(
            {"size": [1, 2, 3], "volume": 6}, measure.parse_declared("# EXPECTED_VOLUME_MM3: 1..2")))

if __name__ == "__main__":
    unittest.main()
