"""Rounding and bevelling on parts with holes near the edge, where the kernel gave a wrong part, or crashed, and said nothing."""
import math
import unittest
from unittest import mock

import numpy as np

import forma_cad  # noqa: F401
from forma_cad import bevel, geometry, ops, scene, worker
from forma_cad.errors import InputError, OpTimeout

ROUND, FLAT = 1 - math.pi / 4, 0.5           # what one square of the size loses at a right angle


def part(*steps):
    """Each step is (type, params) for what is added, and (type, params, pos[, rot]) for what is cut."""
    features = []
    for at, (kind, params, *cut) in enumerate(steps):
        features.append(scene.feature_from_dict({
            "id": f"f{at}", "type": kind, "params": params, "mode": "cut" if cut else "add",
            "transform": {"pos": list(cut[0]), "rot": cut[1] if len(cut) > 1 else {}} if cut else {}}))
    return scene.evaluate(features, {})


def edges(shape, *middles):
    found = geometry.enumerate_edges(shape)
    picked = [min(found, key=lambda info: math.dist(info.center, middle)) for middle in middles]
    for info, middle in zip(picked, middles):
        assert math.dist(info.center, middle) < 0.6, (info.center, middle)
    return picked


class Bevel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(worker.stop)

    def lost(self, shape, picked, size, rounded=True):
        made = (ops.fillet_edges if rounded else ops.chamfer_edges)(shape, picked, size)
        self.assertTrue(ops._sound(made))
        return ops.volume(shape) - ops.volume(made)

    def test_a_hollow_shut_in_the_part_stays(self):
        """A ball that touches the top and the bottom from inside: it was filled in, 523 mm3."""
        shape = part(("box", {"size": [90, 30, 10]}), ("sphere", {"radius": 5}, (-7.5, 10, 0)))
        picked = edges(shape, (45, 0, -5))
        self.assertAlmostEqual(30 * ROUND, self.lost(shape, picked, 1), places=5)
        self.assertAlmostEqual(30 * FLAT, self.lost(shape, picked, 1, rounded=False), places=5)

    def test_edges_that_fail_only_together(self):
        """Three that stand out and one that turns in: 223 mm3 were gone, where 0.9 should be."""
        shape = part(("box", {"size": [90, 50, 10]}), ("cylinder", {"radius": 12.5, "height": 10}), ("box", {"size": [5, 10, 40]}, (35, 12.5, 5)))
        picked = edges(shape, (45, 25, 0), (37.5, 7.5, 0), (-45, 25, 0), (37.5, 12.5, -5))
        # The one below the inner edge ends on its slope, two thirds of a cube of the size sooner.
        self.assertAlmostEqual(2 * 10 * 0.045 - 0.3 ** 3 * 2 / 3, self.lost(shape, picked, 0.3, rounded=False), places=5)

    def test_a_straight_edge_that_ends_in_a_hole(self):
        """The part grew by 22 mm3."""
        shape = part(("box", {"size": [90, 30, 20]}), ("cone", {"radius1": 5, "radius2": 2.5, "height": 10}, (5, -5, 0), {"y": 90}),
                     ("sphere", {"radius": 5}, (-27.5, 2.5, 0), {"y": 90}), ("sphere", {"radius": 2.5}, (-12.5, -12.5, 10)))
        for size, rounded, share in ((0.3, True, ROUND), (2, False, FLAT)):
            whole = 57.5 * size ** 2 * share
            lost = self.lost(shape, edges(shape, (16.25, -15, 10)), size, rounded)
            self.assertTrue(0.97 * whole < lost < whole, (size, lost, whole))

    def test_a_part_the_kernel_crashes_on(self):
        """This took the whole service down with it."""
        shape = part(("box", {"size": [40, 30, 10]}), ("cone", {"radius1": 5, "radius2": 0, "height": 10}, (15, -2.5, 0), {"x": 180}))
        whole = 12.5 * 0.09 * ROUND
        self.assertTrue(0.95 * whole < self.lost(shape, edges(shape, (20, -8.75, 5)), 0.3) < whole)

    def test_a_round_is_not_carried_on_around_a_corner(self):
        """Made one after the other, the last edge runs smoothly into the round before it; the whole side was rounded."""
        shape = part(("box", {"size": [60, 50, 10]}), ("hole", {"diameter": 3, "depth": 0}, (-17.5, 10, 5), {"x": 180}))
        picked = edges(shape, (30, 25, 0), (0, -25, 5), (30, -25, 0))
        runs = [[info.edge] for info in picked]
        made, trouble = bevel._one_by_one(shape, runs, bevel.Cut(3, True), True)
        self.assertIsNone(trouble)
        whole = 80 * 9 * ROUND
        self.assertTrue(0.95 * whole < ops.volume(shape) - ops.volume(made) < whole)

    def test_a_bar_ends_at_a_wall_and_goes_over_a_slope(self):
        """What cuts the edge when the kernel cannot, against the kernel where it can."""
        wedge = part(("box", {"size": [40, 40, 10]}), ("box", {"size": [40, 80, 40]}, (34, 0, 0), {"y": 30}))
        post = ops.boolean(ops.make_primitive("box", {"size": [40, 40, 10]}), ops.transform_shape(
            ops.make_primitive("box", {"size": [10, 40, 20]}), translate=[-15, 0, 10]), "fuse")
        for name, shape in (("slope", wedge), ("wall", post)):
            with self.subTest(name):
                picked = [info for info in geometry.enumerate_edges(shape) if math.dist(info.center[1:], (-20, 5)) < 1e-6]
                self.assertEqual(1, len(picked))
                for size, rounded in ((2, True), (2, False)):
                    made, right, _runs = bevel._by_the_kernel(shape, [picked[0].edge], bevel.Cut(size, rounded), True)
                    self.assertTrue(right)
                    self.assertAlmostEqual(ops.volume(made), ops.volume(bevel._cut_with_a_bar(shape, picked[0].edge, bevel.Cut(size, rounded))), places=3)

    def test_what_does_not_fit_is_refused_with_the_place(self):
        shape = part(("box", {"size": [40, 40, 4]}), ("cylinder", {"diameter": 6, "height": 20}, (10, 0, 0)))
        with self.assertRaisesRegex(InputError, "a chamfer size of 9 mm does not fit here; 2.25 mm does"):
            ops.chamfer_edges(shape, edges(shape, (0, -20, 2)), 9)
        bar = bevel._cut_with_a_bar
        with mock.patch.object(bevel, "_by_the_kernel", lambda body, edges, *_: (None, False, [[edge] for edge in edges])), \
                mock.patch.object(bevel, "_cut_with_a_bar", lambda body, edge, cut: bar(body, edge, cut) if bevel._length(edge) == 40 else None), \
                self.assertRaises(InputError) as refused:
            rim = next(info for info in geometry.enumerate_edges(shape) if info.curve_type == "circle" and info.center[2] > 0)
            bevel.bevel(shape, [*edges(shape, (0, -20, 2)), rim], 1, rounded=True)
        self.assertRegex(refused.exception.hint, r"The trouble is at the edge around \(\d+\.0, -?0\.0, 2\.0\)")

    def test_a_bevel_with_two_sizes_or_an_angle(self):
        """The size is on the side that looks most along `side`, and the other one gets the rest."""
        shape = part(("box", {"size": [20, 20, 20]}))
        picked = edges(shape, (10, 0, 10))
        slope = lambda made: next(info.normal for info in geometry.enumerate_faces(made) if info.normal and 0.01 < info.normal[0] < 0.99)  # noqa: E731
        for more, area, normal in (({"size2": 1}, 1.5, (1, 3)), ({"size2": 1, "side": (0, 0, -1)}, 1.5, (3, 1)),
                                   ({"angle": 30}, 4.5 * math.tan(math.radians(30)), (0.5, math.cos(math.radians(30)))), ({"angle": 45}, 4.5, (1, 1))):
            for only in (False, True):
                with self.subTest(more, only=only):
                    made = ops.chamfer_edges(shape, picked, 3, only=only, **more)
                    self.assertAlmostEqual(20 * area, ops.volume(shape) - ops.volume(made), places=5)
                    np.testing.assert_allclose(np.array(slope(made))[[0, 2]], np.array(normal) / math.hypot(*normal), atol=1e-9)
        with self.assertRaisesRegex(InputError, "a chamfer size of 30 and 10 mm does not fit here; 15 and 5 mm does"):
            ops.chamfer_edges(shape, picked, 30, size2=10)

    def test_one_edge_of_a_run_by_itself(self):
        """The kernel goes on around a round corner. `only` takes what was named: straight, round, and in an inner corner."""
        box = part(("box", {"size": [20, 20, 20]}))
        shape = ops.fillet_edges(box, edges(box, (10, 10, 0)), 4)
        line, arc = edges(shape, (10, -2, 10), (8.8, 8.8, 10))
        self.assertGreater(self.lost(shape, [line], 2), 4 * ROUND * 32)
        self.assertAlmostEqual(4 * ROUND * 16, self.lost_only(shape, [line]), places=5)
        # A quarter of a ring: its section turns about the middle of the corner, where the edge is 4 mm out.
        middle = 4 - 2 * (1 - 2 / (3 * (4 - math.pi)))
        self.assertAlmostEqual(4 * ROUND * middle * math.pi / 2, self.lost_only(shape, [arc]), delta=0.2)
        slot = part(("box", {"size": [40, 40, 20]}), ("rounded_box", {"size": [20, 20, 20], "radius": 5}, (0, 0, 5)))
        self.assertAlmostEqual(-4 * ROUND * 10, self.lost_only(slot, edges(slot, (10, 0, 5))), places=5)

    def lost_only(self, shape, picked):
        made = ops.fillet_edges(shape, picked, 2, only=True)
        self.assertTrue(ops._sound(made))
        return ops.volume(shape) - ops.volume(made)

    def test_the_edge_without_room_is_named(self):
        shape = part(("box", {"size": [20, 20, 20]}), ("box", {"size": [60, 20, 2]}))
        with self.assertRaisesRegex(InputError, "4 mm does not fit here") as refused:
            ops.fillet_edges(shape, edges(shape, (10, 0, 10), (30, 0, 1)), 4, only=True)
        self.assertIn("The trouble is at the edge around (30.0, 0.0, 1.0)", refused.exception.hint)

    def test_an_edge_where_the_part_only_touches_itself(self):
        """The kernel crashes on these. The hole ends exactly on the corner edges of a slot."""
        shape = part(("box", {"size": [40, 50, 5]}), ("cylinder", {"radius": 2.5, "height": 40}, (-17.5, -22.5, 0)),
                     ("hole", {"kind": "counterbore", "diameter": 3.4, "cb_diameter": 6.5, "cb_depth": 3, "depth": 0}, (-12.5, -17.5, 0), {"x": 180}))
        with self.assertRaisesRegex(InputError, r"only touches itself along the edge around \(-17.5, -25.0, 0.0\)"):
            ops.chamfer_edges(shape, edges(shape, (-17.5, -25, 0)), 0.5)

    def test_a_crash_or_a_hang_is_an_answer(self):
        """Tried once more without the kernel's own maker, then refused in words; nothing else stops."""
        shape = ops.make_primitive("box", {"size": [10, 10, 10]})
        top = max((info for info in geometry.enumerate_faces(shape)), key=lambda info: info.center[2])
        for fault, words in ((worker.WorkerDied("x"), "crashed"), (OpTimeout("x"), "did not finish in 12 seconds")):
            with mock.patch.object(worker, "call", side_effect=fault) as call:
                with self.assertRaisesRegex(type(fault), f"the CAD kernel {words} over this step, so nothing was changed"):
                    ops.fillet_edges(shape, geometry.enumerate_edges(shape)[:1], 1)
                self.assertEqual([None, False], [one.args[1]["sizes"].get("trusted") for one in call.call_args_list])
                with self.assertRaisesRegex(type(fault), words):
                    ops.shell(shape, [top], 1)

    def test_an_edge_is_found_again_when_it_got_shorter(self):
        shape = ops.make_primitive("box", {"size": [40, 40, 10]})
        old = edges(shape, (0, -20, 5))[0]
        cut = part(("box", {"size": [40, 40, 10]}), ("box", {"size": [6, 6, 40]}, (0, -20, 0)))
        left = bevel._left_of(cut, [old.edge])
        self.assertEqual([17.0, 17.0], [round(bevel._length(edge), 6) for edge in left])
        self.assertTrue(all(np.allclose(bevel._place(edge, 0.5)[1:], (-20, 5)) for edge in left))


if __name__ == "__main__":
    unittest.main()
