"""Hollowing out, against volumes worked out by hand. The kernel's own way gives some of these back as they were."""
import math
import unittest
from unittest import mock

import build123d as b

import forma_cad  # noqa: F401
from forma_cad import geometry, hollow, ops, worker
from forma_cad.errors import InputError


def face(shape, *normal):
    """The flat face that looks that way, the farthest one out."""
    def far(info):
        return sum(a * c for a, c in zip(info.center, normal))
    return max((info for info in geometry.enumerate_faces(shape)
                if info.normal and sum(a * c for a, c in zip(info.normal, normal)) > 0.99), key=far)


def solid(part):
    return part.solids()[0].wrapped


class Hollow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(worker.stop)

    def measure(self, part, normal, wall, wanted, places=2):
        shape = solid(part)
        made = ops.shell(shape, [face(shape, *normal)], wall)
        self.assertTrue(ops._sound(made))
        self.assertAlmostEqual(wanted, ops.volume(made), places=places)
        return made

    def test_a_tray_with_a_hole_in_it(self):
        """The hole gets a wall of its own."""
        block = b.Box(60, 40, 20) - b.Cylinder(5, 30)
        self.measure(block, (0, 0, 1), 2, 48000 - math.pi * 25 * 20 - (56 * 36 - math.pi * 49) * 18)

    def test_a_pocket_shut_in_from_all_sides(self):
        """The kernel gave this one back as it was."""
        block = b.Box(60, 40, 20) - b.Pos(10, 0, 0) * b.Box(8, 8, 8)
        # The wall of the pocket is rounded at its corners: a cube with 2 mm around it, which stands clear of the rest.
        around = 8 ** 3 + 6 * 64 * 2 + 12 * 8 * math.pi + 4 / 3 * math.pi * 8
        self.measure(block, (0, 0, 1), 2, 48000 - 512 - (56 * 36 * 18 - around))

    def test_an_inner_edge_has_a_round_wall(self):
        angle = b.Pos(0, 0, 5) * b.Box(60, 40, 10) + b.Pos(-25, 0, 20) * b.Box(10, 40, 40)
        hole = 56 * 6 + 6 * 36 - 6 * 6 + (4 - math.pi)
        self.measure(angle, (0, 1, 0), 2, 900 * 40 - hole * 38)

    def test_slanted_sides_reach_the_opening(self):
        """2 mm square to the side, all the way up."""
        lean = math.radians(10)
        part = b.extrude(b.Rectangle(60, 40), 30, taper=10)

        def block(low, high, inset):
            a, c = (60 - 2 * inset - 2 * z * math.tan(lean) for z in (low, high)), (40 - 2 * inset - 2 * z * math.tan(lean) for z in (low, high))
            (a0, a1), (c0, c1) = a, c
            return (high - low) / 6 * (a0 * c0 + a1 * c1 + (a0 + a1) * (c0 + c1))
        self.measure(part, (0, 0, 1), 2, block(0, 30, 0) - block(2, 30, 2 / math.cos(lean)), places=1)

    def test_the_pieces_alone_make_the_same_wall(self):
        """What takes over when the kernel's way is wrong, on parts that way gets right."""
        parts = {
            "box": (b.Box(60, 40, 20), 1e-6), "cup": (b.Cylinder(20, 30), 1e-6), "round corners": (b.fillet(b.Box(60, 40, 20).edges(), 5), None),
            "boss": (b.Box(60, 40, 20) + b.Pos(0, 0, 14) * b.Cylinder(6, 8), 1e-4),
            "slanted": (b.extrude(b.Rectangle(60, 40), 30, taper=10), 1e-6), "angle": (b.Box(60, 40, 10) + b.Pos(-25, 0, 20) * b.Box(10, 40, 30), 1e-6),
        }
        for name, (part, near) in parts.items():
            with self.subTest(name):
                shape = solid(part)
                opened = [face(shape, 0, 0, 1)]
                right = ops.volume(ops.shell(shape, opened, 2))
                with mock.patch.object(hollow, "_by_the_kernel", lambda body, *_: body):      # "done", and nothing done
                    made = hollow.hollow(shape, opened, 2)
                self.assertTrue(ops._sound(made))
                self.assertAlmostEqual(right, ops.volume(made), delta=right * (near or hollow.NEAR))

    def test_a_wall_that_leaves_no_room(self):
        shape = solid(b.Box(60, 40, 3))
        with self.assertRaisesRegex(InputError, "a wall of 2 mm fills this part"):
            ops.shell(shape, [face(shape, 1, 0, 0)], 2)

    def test_what_cannot_be_done_is_refused(self):
        shape = solid(b.Box(60, 40, 20))
        for wrong in (lambda body, *_: body, lambda *_: None, mock.Mock(side_effect=RuntimeError)):
            with mock.patch.object(hollow, "_by_the_kernel", wrong), mock.patch.object(hollow, "_in_pieces", wrong), \
                    self.assertRaisesRegex(ops.OpError, "cannot be hollowed out to a wall of 2 mm") as refused:
                hollow.hollow(shape, [face(shape, 0, 0, 1)], 2)
            self.assertIn("Hollow it out before", refused.exception.hint)


if __name__ == "__main__":
    unittest.main()
