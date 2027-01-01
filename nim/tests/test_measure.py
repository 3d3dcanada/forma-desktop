"""The measurement gate: a part that runs clean but is the wrong shape must be rejected.

Run: ./.venv/bin/python -m unittest nim.tests.test_measure
"""

import math
import os
import sys
import tempfile
import unittest

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)

from nim import measure  # noqa: E402

# The 2026-09-04 benchmark bracket: 80x40x6 base + 6x40x50 leg, two 6.5 mm holes through the
# base, one 8 mm hole through the leg.
BRACKET_VOLUME = 19200 + 12000 - 2 * (math.pi * 3.25 ** 2 * 6) - (math.pi * 4 ** 2 * 6)
ONE_BASE_HOLE = math.pi * 3.25 ** 2 * 6   # 199.1 mm3


class CheckExpected(unittest.TestCase):
    def test_missing_hole_is_rejected_with_the_numbers(self):
        measured = {"size": [80.0, 40.0, 56.0], "volume": round(BRACKET_VOLUME + ONE_BASE_HOLE, 3)}
        msg = measure.check_expected(measured, {"bbox": [80, 40, 56], "volume": BRACKET_VOLUME})
        self.assertIsNotNone(msg)
        self.assertIn("Volume is wrong", msg)
        self.assertIn(f"{measured['volume']:.2f}", msg)
        self.assertIn(f"{BRACKET_VOLUME:.2f}", msg)
        self.assertIn("+199.1", msg)
        self.assertIn("too much material", msg)

    def test_matching_part_passes(self):
        measured = {"size": [80.0, 40.0, 56.0], "volume": round(BRACKET_VOLUME, 3)}
        self.assertIsNone(measure.check_expected(measured, {"bbox": [80, 40, 56], "volume": BRACKET_VOLUME}))

    def test_bbox_off_on_one_axis_names_the_axis(self):
        measured = {"size": [80.0, 40.0, 50.0], "volume": BRACKET_VOLUME}
        msg = measure.check_expected(measured, {"bbox": [80, 40, 56]})
        self.assertIn("Z 50 mm (required 56)", msg)

    def test_rotated_part_is_called_out(self):
        measured = {"size": [40.0, 80.0, 56.0], "volume": BRACKET_VOLUME}
        msg = measure.check_expected(measured, {"bbox": [80, 40, 56]})
        self.assertIn("oriented differently", msg)

    def test_no_expectation_means_no_gate(self):
        self.assertIsNone(measure.check_expected({"size": [1, 1, 1], "volume": 1}, {}))
        self.assertIsNone(measure.check_expected({"size": [1, 1, 1], "volume": 1}, None))

    def test_unmeasurable_part_is_not_a_pass(self):
        self.assertIn("could not be measured", measure.check_expected(None, {"volume": 5}))


class ParseDeclared(unittest.TestCase):
    def test_reads_both_lines_in_any_common_spelling(self):
        code = "# EXPECTED_BBOX_MM: 80 x 40 x 56\n# EXPECTED_VOLUME_MM3: 30500.21\nfrom build123d import *\n"
        self.assertEqual(measure.parse_declared(code), {"bbox": [80.0, 40.0, 56.0], "volume": 30500.21})
        code2 = "# expected_bbox_mm = 60×60×20\n"
        self.assertEqual(measure.parse_declared(code2), {"bbox": [60.0, 60.0, 20.0]})

    def test_absent_lines_give_an_empty_target(self):
        self.assertEqual(measure.parse_declared("from build123d import *\n"), {})


class MeasureRealStep(unittest.TestCase):
    """One real measurement, on a 10 x 20 x 30 box written into a temp dir: volume 6000 mm3."""

    def test_box_measures_exactly(self):
        try:
            from build123d import Box, export_step
        except ImportError:
            self.skipTest("build123d not installed")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "box.step")
            export_step(Box(10, 20, 30), path)
            m = measure.measure_step(path)
            self.assertIsNotNone(m)
            self.assertEqual([round(v, 2) for v in m["size"]], [10.0, 20.0, 30.0])
            self.assertAlmostEqual(m["volume"], 6000.0, places=1)
            self.assertIsNone(measure.check_expected(m, {"bbox": [10, 20, 30], "volume": 6000}))


if __name__ == "__main__":
    unittest.main()
