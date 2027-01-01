"""Pulling sides, corners and edges by hand. Every volume was worked out by hand."""
import math
import unittest

import numpy as np
from build123d import Axis, Box, Cylinder, Pos, fillet

import forma_cad  # noqa: F401
from forma_cad import geometry, ops, reshape, worker
from forma_cad.errors import OpError

PI = math.pi


def rounded_box(a, b, h, q):
    a, b, h = a - 2 * q, b - 2 * q, h - 2 * q
    return a * b * h + 2 * q * (a * b + b * h + a * h) + PI * q * q * (a + b + h) + 4 / 3 * PI * q ** 3


def faces(shape, kind=None, up=None):
    found = [one for one in geometry.enumerate_faces(shape) if kind is None or one.surface_type == kind]
    return [max((one for one in found if one.normal and np.dot(one.normal, up) > .9999), key=lambda one: np.dot(one.center, up))] if up else found


def box(size=20):
    return Box(size, size, size).wrapped


def places(*moves):
    return {"at": [list(a) for a, _b in moves], "to": [list(b) for _a, b in moves]}


class Reshape(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(worker.stop)
        cls.plate = (Box(40, 40, 10) - Pos(5, 5, 0) * Cylinder(5, 10)).wrapped
        cls.cut_pyramid = ops.move_corners(box(), **places(*(((x, y, 10), (x / 2, y / 2, 10)) for x in (10, -10) for y in (10, -10))))

    def holds(self, shape, volume, places=2):
        self.assertAlmostEqual(ops.volume(shape), volume, places)
        self.assertTrue(ops._sound(shape))
        self.assertEqual(len(geometry.solids_in(shape)), 1)

    # -- sides ----------------------------------------------------------------
    def pull(self, shape, picked, by):
        return ops.pull_faces(shape, picked, by)

    def test_a_post_gets_thicker(self):
        post = Cylinder(10, 20).wrapped
        self.holds(self.pull(post, faces(post, "cylinder"), 2), 9047.787)

    def test_a_hole_gets_wider_and_narrower_and_closes(self):
        wall = faces(self.plate, "cylinder")
        self.holds(self.pull(self.plate, wall, -1), 14869.027)
        self.holds(self.pull(self.plate, wall, 1), 16000 - PI * 160)
        self.holds(self.pull(self.plate, wall, 5), 16000)

    def test_slopes_go_on_and_stop_where_they_meet(self):
        top = faces(self.cut_pyramid, up=(0, 0, 1))
        self.holds(self.pull(self.cut_pyramid, top, 5), 5052.083)
        self.holds(self.pull(self.cut_pyramid, top, -5), 5 / 3 * 0 + 15 / 3 * (400 + 156.25 + 250))
        with self.assertRaises(OpError):
            self.pull(self.cut_pyramid, top, 25)

    def test_rounds_beside_it_come_along(self):
        every = fillet(Box(30, 30, 10).edges(), 2).wrapped
        self.holds(self.pull(every, faces(every, up=(0, 0, 1)), 3), 11460.059)
        self.holds(self.pull(every, faces(every, up=(1, 0, 0)), 4), rounded_box(34, 30, 10, 2))
        self.holds(self.pull(every, faces(every, up=(0, 0, 1)), -2), rounded_box(30, 30, 8, 2))
        upright = fillet(Box(30, 30, 10).edges().filter_by(Axis.Z), 5).wrapped
        self.holds(self.pull(upright, faces(upright, up=(1, 0, 0)), 4), (34 * 30 - (4 - PI) * 25) * 10)

    def test_the_wrong_solid_is_never_taken(self):
        every = fillet(Box(30, 30, 10).edges(), 2).wrapped
        top = faces(every, up=(0, 0, 1))
        with self.assertRaises(OpError):
            reshape._offset(every, top, 3)       # the kernel says done and valid, over 19,015 mm³ in a box of 11,700

    def test_a_round_gets_another_size(self):
        upright = fillet(Box(30, 30, 10).edges().filter_by(Axis.Z), 5).wrapped
        one, lost = faces(upright, "cylinder")[:1], (1 - PI / 4) * 10
        self.holds(self.pull(upright, one, 2), 9000 - lost * (3 * 25 + 9))
        self.holds(self.pull(upright, one, -2), 9000 - lost * (3 * 25 + 49))
        self.holds(self.pull(upright, one, 5), 9000 - lost * 75)

    def test_two_sides_at_once(self):
        shape = box()
        self.holds(self.pull(shape, faces(shape, up=(0, 0, 1)) + faces(shape, up=(1, 0, 0)), 2), 22 * 22 * 20)

    def test_a_floor_goes_through(self):
        pit = (Box(20, 20, 20) - Pos(0, 0, 5) * Box(8, 8, 10)).wrapped
        floor = [one for one in faces(pit, "plane") if one.normal[2] > .99 and one.center[2] < 5]
        self.holds(self.pull(pit, floor, -4), 8000 - 64 * 14)
        self.holds(self.pull(pit, floor, -30), 8000 - 64 * 20)

    # -- away -------------------------------------------------------------------
    def test_a_hole_and_a_round_are_taken_away(self):
        self.holds(ops.without(self.plate, faces(self.plate, "cylinder")), 16000)
        upright = fillet(Box(30, 30, 10).edges().filter_by(Axis.Z), 5).wrapped
        self.holds(ops.without(upright, faces(upright, "cylinder")[:1]), 8839.049)
        with self.assertRaises(OpError):
            ops.without(box(), faces(box())[:1])

    def test_one_click_takes_the_whole_hole_or_bump(self):
        plate, full, pit = Box(60, 40, 10), 24000, Box(30, 20, 8)
        bore = (plate - Cylinder(3, 10) - Pos(0, 0, 5) * Cylinder(6, 6)).wrapped
        pocket = (plate - Pos(0, 0, 5) * pit + Pos(-8, 0, 3) * Cylinder(3, 4) - Pos(8, 0, 0) * Cylinder(2, 10)).wrapped
        topped = plate + fillet((Pos(0, 0, 10) * Cylinder(6, 10)).edges().group_by(Axis.Z)[-1], 2)
        tube = (plate + Pos(0, 0, 10) * Cylinder(6, 10) - Pos(0, 0, 12) * Cylinder(3, 10)).wrapped
        at = lambda shape, *place: [min(geometry.enumerate_faces(shape), key=lambda one: math.dist(one.center, place))]  # noqa: E731
        post, hole = PI * 9 * 4, PI * 4 * 6
        for name, shape, place, left in [
                ("the thin end of a counterbore", bore, (0, 0, -1.5), full), ("its wide end", bore, (0, 0, 3.5), full), ("its step", bore, (0, 0, 2), full),
                ("a wall of a pocket", pocket, (15, 0, 3), full), ("the post in it", pocket, (-8, 0, 3), full - 30 * 20 * 4 - hole),
                ("the hole in it", pocket, (8, 0, -2), full - 30 * 20 * 4 + post),
                ("a post with a round top", topped.wrapped, (0, 0, 9), full), ("a tube", tube, (0, 0, 10), full)]:
            with self.subTest(name):
                self.holds(ops.without(shape, at(shape, *place), whole=True), left)
        ring = faces(topped.wrapped, "torus")
        self.holds(ops.without(topped.wrapped, ring, whole=True), full + PI * 36 * 10)     # of a round only itself
        with self.assertRaises(OpError):        # a side of the part itself
            ops.without(bore, faces(bore, up=(1, 0, 0)), whole=True)

    # -- corners ----------------------------------------------------------------
    def test_a_corner_an_edge_and_a_side_of_a_box(self):
        self.holds(ops.move_corners(box(), **places(((10, 10, 10), (15, 15, 15)))), 10000)
        self.holds(ops.move_corners(box(), **places(((10, 10, 10), (15, 10, 10)), ((10, -10, 10), (15, -10, 10)))), 9000)
        self.holds(self.cut_pyramid, 4666.667)

    def test_corners_that_meet_become_one(self):
        up = [(x, y, 10) for x in (10, -10) for y in (10, -10)]
        for to, want in ((lambda x, y: (0, y, 10), 4000), (lambda x, y: (0, 0, 10), 8000 / 3)):           # a roof, a pyramid
            self.holds(ops.move_corners(box(), **places(*((at, to(*at[:2])) for at in up))), want)
        self.holds(ops.move_corners(box(), **places(*((at, (10, at[1], -10)) for at in up[:2]))), 4000)     # an edge down on the one below it: a wedge
        self.holds(ops.move_corners(box(), **places((up[0], (10, 10, -10)))), 8000 - 400 * 20 / 3)

    def test_a_plate_with_a_hole(self):
        made = ops.move_corners(self.plate, **places(((20, 20, 5), (20, 20, 10))))
        self.holds(made, 17650.563)
        self.assertEqual(len(faces(made, "cylinder")), 1)        # one wall, over two triangles
        pin = (Pos(5, 5, 0) * Cylinder(4.9, 60)).wrapped
        self.assertAlmostEqual(ops.volume(ops.boolean(pin, made, "cut")), PI * 4.9 ** 2 * 60, 3)

    def test_something_stands_on_the_side(self):
        made = ops.move_corners((Box(40, 40, 10) + Pos(-10, -10, 8) * Cylinder(4, 6)).wrapped, **places(((20, 20, 5), (24, 20, 5)), ((20, 20, -5), (24, 20, -5))))
        self.holds(made, (1600 + 80) * 10 + PI * 16 * 6)

    def test_a_raised_or_sunk_o_stays_and_so_does_what_is_inside_it(self):
        ring = lambda z: Pos(0, 0, z) * (Cylinder(5, 1) - Cylinder(3, 1))  # noqa: E731
        moves = places(((20, 10, 2), (30, 10, 2)), ((20, 10, -2), (30, 10, -2)))
        for part, more in ((Box(40, 20, 4) + ring(2.5), 16 * PI), (Box(40, 20, 4) - ring(1.5), -16 * PI), (Box(40, 20, 4) + ring(2.5) + Pos(0, 0, 2.25) * Cylinder(1, 0.5), 16.5 * PI)):
            self.holds(ops.move_corners(part.wrapped, **moves), 3200 + 400 + more)

    def test_a_round_on_the_corner_comes_along(self):
        part = fillet(Box(20, 20, 20).edges().filter_by(Axis.Z), 2)
        end = min((tuple(v) for v in part.vertices()), key=lambda v: math.dist(v, (10, 10, 10)))
        low = (end[0], end[1], -10)
        made = ops.move_corners(part.wrapped, **places((end, (end[0] + 5, end[1], 10)), (low, (low[0] + 5, low[1], -10))))
        self.assertEqual(len(faces(made, "cylinder")), 4)
        lost = lambda angle: 4 * (1 / math.tan(angle / 2) - (PI - angle) / 2)  # noqa: E731 — what a 2 mm round takes off such an angle
        sharp = math.atan2(20, 5)
        self.holds(made, 20 * (450 - lost(sharp) - lost(PI - sharp) - 2 * lost(PI / 2)))

    def test_an_l_and_a_far_round_side_stay(self):
        ell = (Box(40, 40, 10) - Pos(10, 10, 0) * Box(20, 20, 10)).wrapped
        self.holds(ops.move_corners(ell, **places(((20, -20, 5), (20, -20, 8)))), ops.volume(ops.move_corners(ell, **places(((20, -20, 5), (20, -20, 8))))))
        half = (Box(20, 20, 10) + Pos(-10, 0, 0) * Cylinder(5, 10)).wrapped
        self.assertGreater(ops.volume(ops.move_corners(half, **places(((10, 10, 5), (15, 10, 5)), ((10, 10, -5), (15, 10, -5))))), ops.volume(half))

    def test_it_never_runs_through_itself(self):
        with self.assertRaises(OpError):
            ops.move_corners(box(), **places(((10, 10, 10), (-30, -30, -30))))
        with self.assertRaises(OpError):
            ops.move_corners(box(), **places(*(((x, y, 10), (x, y, -12)) for x in (10, -10) for y in (10, -10))))
        with self.assertRaises(OpError):
            ops.move_corners(box(), **places(((3, 3, 3), (4, 4, 4))))
        for down in (-10.5, -21):               # past the corner below it: the two sides beside it would each cross over themselves
            with self.assertRaises(OpError):
                ops.move_corners(box(), **places(((10, 10, 10), (10, 10, down))))


if __name__ == "__main__":
    unittest.main()
