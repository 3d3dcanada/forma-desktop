"""Every cut and join must add up. The exact kernel loses the outside of a part, or turns a hollow inside out, when
faces touch without crossing, and calls the result done and valid. The volumes here were worked out apart, by the
mesh kernel from fine triangles."""
import unittest
from collections import ChainMap
from unittest import mock

from OCP.gp import gp_Trsf, gp_Vec
from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance

import forma_cad  # noqa: F401
from forma_cad import geometry, mesh_fallback, ops, scene


def build(*steps):
    """Each step is (type, params, position, turn), after a plus sign when it adds to the part."""
    features = [{"type": "box", "params": {"size": steps[0]}, "mode": "add", "transform": {}}]
    for step in steps[1:]:
        mode, (kind, params, pos, rot) = ("add", step[1:]) if step[0] == "+" else ("cut", step)
        features.append({"type": kind, "params": params, "mode": mode, "transform": {"pos": pos, "rot": rot}})
    return scene._evaluate_impl([scene.feature_from_dict({"id": f"f{n}", **one}) for n, one in enumerate(features)], {})


def hole(diameter, pos, rot=None, depth=0):
    return "hole", {"diameter": diameter, "depth": depth}, pos, rot or {}


def cone(pos, rot=None, top=0):
    return "cone", {"radius1": 5, "radius2": top, "height": 10}, pos, rot or {}


class TouchingFaces(unittest.TestCase):
    PARTS = {
        "a hole that touches the side of the plate, and one more": (
            26723.2, [90, 30, 10], hole(5, [2.5, -12.5, 5]), hole(3, [22.5, -12.5, 5], {"y": 30})),
        "a hole that touches the side of the plate, and a funnel": (
            44501.2, [90, 50, 10], hole(5, [2.5, -22.5, 5]), cone([-7.5, -7.5, 5], top=2.5)),
        "a pocket under the skin": (22441.1, [90, 50, 5], hole(5, [-42.5, 15, 0], {"x": 90}, depth=3)),
        "a round hole through the side of a round hole": (
            7332.6, [40, 30, 10], ("cylinder", {"radius": 5, "height": 40}, [-20, -5, 0], {"y": 90}),
            hole(5, [-17.5, -10, 0], depth=3), ("box", {"size": [10, 10, 40]}, [2.5, 0, 0], {"y": 90})),
        "a slot over the tip of a funnel": (
            28970.3, [60, 50, 10], cone([-30, 5, 5], {"y": 90}), ("box", {"size": [20, 10, 10]}, [-27.5, 2.5, 0], {"y": 30})),
        "a pocket that touches the side, and a funnel that does": (
            8501.3, [60, 30, 5], ("cylinder", {"radius": 5, "height": 10}, [-2.5, 10, 2.5], {"x": 180}), cone([-20, 10, 0])),
        "a bore over the tip of a funnel": (
            14092.4, [60, 50, 5], cone([5, 0, 0], {"y": 90}), ("cylinder", {"radius": 2.5, "height": 40}, [5, -2.5, 0], {"x": 90})),
        "a funnel over the edge, and a bore along the plate": (
            42590.2, [90, 50, 10], cone([17.5, 22.5, 0], top=2.5), hole(8, [-35, -15, 0], {"x": 90})),
        "a cone on the edge, and a slot in the side": (
            23561.4, [40, 30, 20], ("+", *cone([-17.5, 5, 10])), ("box", {"size": [20, 10, 5]}, [-17.5, -15, 0], {"y": 90})),
    }

    def test_the_part_that_is_left_is_whole(self):
        for name, (volume, *steps) in self.PARTS.items():
            for together in (True, False):
                with self.subTest(name, together=together), mock.patch.object(ops, "LAST_BOOLEAN_DEGRADED", None):
                    alone = mock.patch.object(ops, "boolean_all", lambda *_: None)
                    if together:
                        part = build(*steps)
                    else:
                        with alone:
                            part = build(*steps)
                    self.assertAlmostEqual(volume, ops.volume(part), delta=volume * 1e-3)
                    self.assertTrue(ops._sound(part))
                    self.assertIsNone(ops.LAST_BOOLEAN_DEGRADED, "the exact kernel can do this")


class AddingUp(unittest.TestCase):
    PLATE = [60, 40, 10]

    def pair(self):
        return (scene._make_primitive_shape(scene.feature_from_dict({"id": name, "type": kind, "params": params}))
                for name, kind, params in (("a", "box", {"size": self.PLATE}), ("b", "box", {"size": [10, 10, 30]})))

    def test_a_result_that_does_not_add_up_is_made_by_the_other_kernel(self):
        real = ops._exact
        body, tool = self.pair()
        for mode, volume in {"cut": 23000, "fuse": 26000, "common": 1000}.items():
            def forgetful(asked, ours, theirs, *met, mode=mode):
                return ours[0] if asked == mode else real(asked, ours, theirs, *met)
            with self.subTest(mode), mock.patch.object(ops, "_exact", forgetful), \
                    mock.patch.object(ops, "LAST_BOOLEAN_DEGRADED", None), mock.patch("builtins.print"):
                self.assertIsNone(ops.boolean_all(body, [tool], mode) if mode != "common" else None)
                self.assertAlmostEqual(volume, ops.volume(ops.boolean(body, tool, mode)), places=2)
                self.assertIn("does not add up", ops.LAST_BOOLEAN_DEGRADED)

    def test_a_touch_the_kernel_trips_over_is_undone(self):
        real, body, tool = ops._exact, *self.pair()
        calls = []

        def once(asked, ours, theirs, *met):
            calls.append(asked)
            return body if len(calls) == 1 else real(asked, ours, theirs, *met)
        with mock.patch.object(ops, "_exact", once), mock.patch.object(ops, "LAST_BOOLEAN_DEGRADED", None), \
                mock.patch.object(mesh_fallback, "boolean_mesh", side_effect=AssertionError):
            self.assertAlmostEqual(23000, ops.volume(ops.boolean(body, tool, "cut")), places=3)
            self.assertIsNone(ops.LAST_BOOLEAN_DEGRADED)

    def test_a_cut_that_leaves_nothing_says_so(self):
        body, tool = self.pair()
        with self.assertRaisesRegex(ops.OpError, "left no solid"):
            ops.boolean(tool, ops._repeated(body, [self.up(10), self.up(-10)]), "cut")

    @staticmethod
    def up(by):
        move = gp_Trsf()
        move.SetTranslation(gp_Vec(0, 0, by))
        return move

    def test_a_hundred_holes_are_one_cut(self):
        holes = [hole(5, [-90 + 20 * (n % 10), -90 + 20 * (n // 10), 4.5]) for n in range(100)]
        with mock.patch.object(ops, "_exact", side_effect=ops._exact) as exact:
            part = build([210, 210, 9], *holes)
        self.assertEqual(2, exact.call_count, "the cut, and what it is held against")
        self.assertAlmostEqual(210 * 210 * 9 - 100 * 9 * 6.25 * 3.141592653589793, ops.volume(part), places=2)
        self.assertEqual(106, len(geometry.enumerate_faces(part)))


class WrongAndAddingUp(unittest.TestCase):
    """The cut and what it took away can share one mistake, and then they do add up. The mesh kernel finds it."""

    PLATE = [40, 30, 10]
    PARTS = {
        "a ball beside a bore": (11474.77, ("cylinder", {"radius": 2.5, "height": 5}, [-2.5, -2.5, -2.5], {"y": 90}),
                                 ("sphere", {"radius": 5}, [0, 0, 2.5], {"y": 90})),
        "a ball over a bore and a cup": (
            10415.3, ("cylinder", {"radius": 5, "height": 20}, [0, 5, 0], {"y": 90}),
            ("sphere", {"radius": 2.5}, [10, -2.5, 0], {"x": 90}), ("+", "sphere", {"radius": 2.5}, [-5, 2.5, -5], {"x": 90})),
    }

    def one_by_one(self, *steps):
        with mock.patch.object(ops, "boolean_all", lambda *_: None), mock.patch("builtins.print"):
            return build(self.PLATE, *steps)

    def test_the_mesh_kernel_has_the_last_word(self):
        for name, (volume, *steps) in self.PARTS.items():
            with self.subTest(name):
                with mock.patch.object(ops, "_confirmed", lambda *_: True):
                    believed = ops.volume(self.one_by_one(*steps))
                self.assertGreater(abs(believed - volume), 30, "the kernel gets this right now: find another example")
                ops.take_degraded_notice()
                self.assertAlmostEqual(volume, ops.volume(self.one_by_one(*steps)), delta=volume * 2e-3)
                self.assertIn("faceted", ops.take_degraded_notice())

    def test_crumbs_of_the_mesh_kernel_are_no_bodies(self):
        """It left two pieces without any size here. As bodies of one and two faces they gave the part a volume of
        -4.6e100 mm3, and the part passed for sound."""
        with mock.patch("builtins.print"):
            part = build([90, 50, 5], ("+", "cylinder", {"radius": 10, "height": 13}, [15, 0, 0], {}),
                         hole(8, [12.5, -22.5, 0], {"y": 30}), hole(5, [37.5, 0, 2.5], {"x": 90}),
                         hole(3, [12.5, 10, 2.5], depth=3),
                         ("cylinder", {"radius": 5, "height": 5}, [40, -5, 2.5], {"x": 180}),
                         ("+", "cylinder", {"radius": 5, "height": 40}, [-32.5, -10, 2.5], {"y": 30}),
                         ("cylinder", {"radius": 5, "height": 40}, [-7.5, -2.5, 0], {"y": 30}),
                         ("sphere", {"radius": 2.5}, [45, 25, 2.5], {"y": 90}),
                         hole(8, [45, -5, 2.5], {"y": 30}, depth=3))
        self.assertAlmostEqual(26600, ops.volume(part), delta=20)
        self.assertEqual(1, len(geometry.solids_in(part)))

    def test_a_faceted_body_of_another_size_is_refused(self):
        box = lambda size: ops.make_primitive("box", {"size": [size] * 3})  # noqa: E731
        with mock.patch.object(ops, "_combined", side_effect=RuntimeError("no")), \
                mock.patch.object(mesh_fallback, "mesh_to_shape", lambda *_: box(9)):
            with self.assertRaisesRegex(ops.OpError, "do not make the body"):
                ops.boolean(box(20), box(5), "cut")

    def test_tidying_up_leaves_the_corners_where_they_are(self):
        """Merging the faces of the second step takes corners 8.7 mm apart for one, in the shape it is given as well."""
        part = self.one_by_one(("box", {"size": [5, 10, 5]}, [-10, 5, 5], {"y": 90}),
                               ("+", "sphere", {"radius": 5}, [-2.5, 0, -2.5], {"x": 90, "y": 90}),
                               ("box", {"size": [5, 10, 5]}, [-2.5, -5, 2.5], {"y": 90}))
        self.assertIsNone(ops.take_degraded_notice())
        self.assertAlmostEqual(11706.812, ops.volume(part), places=2)
        self.assertLess(ShapeAnalysis_ShapeTolerance().Tolerance(part, 1), 1e-3)

    def test_a_right_cut_is_not_doubted(self):
        """Facets make a ball smaller and a bore narrower. That is no mistake."""
        for name, steps in {"a ball half in": [("+", "sphere", {"radius": 12}, [0, 0, 5], {})],
                            "a wide bore": [("cylinder", {"radius": 14, "height": 30}, [0, 0, 0], {})],
                            "a bore that just touches the side": [("cylinder", {"radius": 5, "height": 30}, [0, 10, 0], {})],
                            "a cut beside the part": [("sphere", {"radius": 4}, [0, 0, 40], {})]}.items():
            with self.subTest(name), mock.patch.object(ops, "_nudged", side_effect=AssertionError("doubted")):
                self.one_by_one(*steps)
                self.assertIsNone(ops.take_degraded_notice())


class Dragging(unittest.TestCase):
    """While one hole of many moves, the others are cut once."""

    def steps(self, x):
        holes = [hole(4, [-50 + 10 * (n % 10), -30 + 10 * (n // 10), 5]) for n in range(30)]
        holes[14] = hole(4, [x, 25, 5])
        return [scene.feature_from_dict({"id": f"f{n}", "type": kind, "params": params, "mode": "cut" if n else "add", "transform": {"pos": pos}})
                for n, (kind, params, pos, _) in enumerate([("box", {"size": [120, 80, 10]}, [0, 0, 0], {}), *holes])]

    def test_only_the_moving_hole_is_cut(self):
        cache = {}
        scene._evaluate_impl(self.steps(0), cache)
        cut = []
        real = ops._exact

        def watch(mode, ours, theirs, *met):
            if mode == "cut":
                cut.append(len(theirs))
            return real(mode, ours, theirs, *met)
        with mock.patch.object(ops, "_exact", watch):
            for x in (1, 2, 3):
                with mock.patch.object(mesh_fallback, "manifolds", side_effect=mesh_fallback.manifolds) as asked:
                    seen = scene._evaluate_impl(self.steps(x), ChainMap({}, cache))
                self.assertEqual(1 if x == 1 else 0, asked.call_count, "what is thrown away is not checked twice")
                self.assertAlmostEqual(96000 - 30 * 40 * 3.141592653589793, ops.volume(seen), places=2)
            self.assertEqual([29, 1, 1, 1], cut)
            kept = scene._evaluate_impl(self.steps(3), cache)
        self.assertEqual([29, 1, 1, 1, 1], cut)
        self.assertAlmostEqual(ops.volume(scene._evaluate_impl(self.steps(3), {})), ops.volume(kept), places=6)
        self.assertLess(len(cache), 12)


class Faceted(unittest.TestCase):
    def test_the_notice_stays_with_the_body(self):
        """A step that comes later is built from what is kept, and the body is still made of facets."""
        steps = [{"id": "a", "type": "box", "params": {"size": [60, 40, 10]}},
                 {"id": "b", "type": "box", "params": {"size": [10, 10, 30]}, "mode": "cut"},
                 {"id": "c", "type": "cylinder", "params": {"diameter": 5, "height": 30}, "mode": "cut", "transform": {"pos": [20, 0, 0]}}]
        features, cache = [scene.feature_from_dict(step) for step in steps], {}
        real = ops._exact
        with mock.patch.object(ops, "_exact", lambda mode, ours, theirs, *met: ours[0] if mode == "cut" else real(mode, ours, theirs, *met)), \
                mock.patch("builtins.print"):
            scene._evaluate_impl(features[:2], cache)
        self.assertIn("faceted", ops.take_degraded_notice())
        for count in (3, 2, 3):
            scene._evaluate_impl(features[:count], cache)
            self.assertIn("faceted", ops.take_degraded_notice() or "nothing", f"{count} steps")
        scene._evaluate_impl(features[:1], cache)
        self.assertIsNone(ops.take_degraded_notice(), "the plate alone is exact")


if __name__ == "__main__":
    unittest.main()
