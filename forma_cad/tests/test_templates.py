"""Drawings that become solids: where a pull ends, and what a drawing with very many outlines costs."""
from __future__ import annotations

import math
import time
import unittest

from forma_cad import geometry
from forma_cad.errors import OpError
from forma_cad.contract import measure_shape
from forma_cad.templates import make_sketch_solid

SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10]]


class Drawn(unittest.TestCase):
    def test_a_pull_ends_at_a_side_that_slants(self):
        lean = 1 / math.sqrt(2)
        until = {"origin": [5, 5, 20], "normal": [-lean, 0, -lean]}         # over its middle the side is 20 high
        whole = make_sketch_solid({"plane": "XY", "profile": SQUARE, "amount": 60, "until": until})
        self.assertAlmostEqual(2000, measure_shape(whole)["volume"], 4)
        self.assertEqual([10, 10, 25], [round(value, 4) for value in measure_shape(whole)["size"]])
        with self.assertRaisesRegex(OpError, "past the side"):
            make_sketch_solid({"plane": "XY", "profile": SQUARE, "amount": 60, "until": {"origin": [0, 0, -5], "normal": [0, 0, -1]}})

    def test_sides_keep_the_order_that_saved_rounds_point_at(self):
        faces = geometry.enumerate_faces(make_sketch_solid({"plane": "XY", "profile": [["L", 0, 0], ["L", 30, 0], ["L", 30, 20], ["L", 0, 10], ["L", 0, 0]], "amount": 5}))
        self.assertEqual([(0, -1), (1, 0), (-0.316, 0.949), (-1, 0), (0, 0), (0, 0)], [tuple(round(value, 3) + 0.0 for value in face.normal[:2]) for face in faces])

    def test_a_hundred_holes_are_drawn_in_seconds(self):
        rows = [[[x, y], [x + 4, y], [x + 4, y + 4], [x, y + 4]] for x in range(5, 105, 10) for y in range(5, 105, 10)]
        started = time.monotonic()
        made = make_sketch_solid({"plane": "XY", "profiles": [[[0, 0], [110, 0], [110, 110], [0, 110]], *rows], "amount": 2})
        self.assertAlmostEqual((110 * 110 - 100 * 16) * 2, measure_shape(made)["volume"], 2)
        self.assertLess(time.monotonic() - started, 40)     # it was 76 s, and is about 6


if __name__ == "__main__":
    unittest.main()
