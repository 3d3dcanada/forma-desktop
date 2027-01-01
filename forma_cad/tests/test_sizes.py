"""The size of a part is the size of what is there. The kernel's own box also counts the side of a ball or a ring that
was cut away: a 20 mm box with a cup in its side measured 23 mm. And it stays so when it is split, saved and read."""
import math
import os
import tempfile
import unittest
from unittest import mock

from build123d import Box, Color, Compound, Cylinder, Plane, Pos, Rot, Sphere, Torus, export_step, import_step, mirror

from forma_cad import geometry, mesh_fallback, occt, ops, step_in, step_out, worker

HALF = Pos(0, -40, 0) * Box(80, 80, 80)


class Sizes(unittest.TestCase):
    PARTS = {
        "a cup in the side of a box": (Box(20, 20, 20) - Pos(0, -8, 0) * Sphere(5), (-10, -10, -10, 10, 10, 10)),
        "a ball with a flat side": (Sphere(10) - Pos(0, -18, 0) * Box(40, 20, 40), (-10, -8, -10, 10, 10, 10)),
        "a ball": (Sphere(10), (-10, -10, -10, 10, 10, 10)),
        "a ring": (Torus(20, 5), (-25, -25, -5, 25, 25, 5)),
        "a ring on its edge": (Rot(X=90) * Torus(20, 5), (-25, -5, -25, 25, 5, 25)),
        "half a ring": (Torus(20, 5) - HALF, (-25, 0, -5, 25, 25, 5)),
        "a groove around a pin": (Cylinder(10, 20) - Torus(10, 3), (-10, -10, -10, 10, 10, 10)),
        "a groove in the side of a box": (Box(20, 20, 20) - Pos(-8, 0, 0) * Rot(Y=90) * Torus(6, 3), (-10, -10, -10, 10, 10, 10)),
        "a mirrored half": (mirror(Pos(3, 14, 5) * (Sphere(10) - Pos(0, -18, 0) * Box(40, 20, 40)), Plane.XZ), (-7, -24, -5, 13, -6, 15)),
    }

    def test_only_what_is_there_counts(self):
        for name, (part, box) in self.PARTS.items():
            with self.subTest(name):
                for wanted, measured in zip(box, occt.tight(part.wrapped)):
                    self.assertAlmostEqual(wanted, measured, places=5)

    def test_a_tilted_ring(self):
        """The ring reaches as far as its circle and its tube do, along any direction."""
        turned = Rot(30, 40, 50)
        reach = [20 * math.sqrt(1 - along * along) + 5 for along in (turned * Pos(0, 0, 1)).position]
        for wanted, measured in zip([-one for one in reach] + reach, occt.tight((turned * Torus(20, 5)).wrapped)):
            self.assertAlmostEqual(wanted, measured, places=5)


class Halves(unittest.TestCase):
    """Splitting a part keeps it exact."""

    def split(self, part, origin, normal):
        halves = ops.split_by_plane(getattr(part, "wrapped", part), origin, normal)
        self.assertIsNone(ops.take_degraded_notice())
        return halves

    def test_round_holes_stay_round_and_nothing_is_lost(self):
        plate = Box(60, 40, 10) - Cylinder(6, 20) - Pos(20, 5, 0) * Cylinder(3, 20)
        for normal in ((1, 0, 0), (0, 0, 1), (1, 2, 0.5)):
            with self.subTest(normal=normal):
                halves = self.split(plate, (1, 0, 0), normal)
                self.assertAlmostEqual(plate.volume, sum(map(ops.volume, halves)), places=4)
                for half in halves:
                    kinds = [info.surface_type for info in geometry.enumerate_faces(half)]
                    self.assertIn("cylinder", kinds)
                    self.assertLess(len(kinds), 14)

    def test_each_half_is_on_its_side(self):
        above, under = self.split(Box(60, 40, 10) - Sphere(7), (0, 0, 2), (0, 0, 1))
        for measured, wanted in ((above, (2, 5)), (under, (-5, 2))):
            box = occt.tight(measured)
            self.assertAlmostEqual(wanted[0], box[2], places=6)
            self.assertAlmostEqual(wanted[1], box[5], places=6)

    def test_beside_the_part_there_is_no_half(self):
        above, under = self.split(Box(10, 10, 10), (0, 0, 30), (0, 0, 1))
        self.assertIsNone(above)
        self.assertAlmostEqual(1000, ops.volume(under), places=6)

    def test_a_part_of_triangles_goes_to_the_mesh_kernel(self):
        verts, tris = mesh_fallback.shape_to_mesh(Sphere(20).wrapped, 0.02)
        ball = mesh_fallback.mesh_to_shape(verts, tris)
        with mock.patch.object(ops, "_halves", side_effect=AssertionError):
            halves = self.split(ball, (0, 0, 5), (0, 0, 1))
        self.assertAlmostEqual(ops.volume(ball), sum(map(ops.volume, halves)), delta=0.05)

    def test_facets_are_said(self):
        bored = Box(20, 20, 20) - Cylinder(5, 30)
        with mock.patch.object(ops, "_halves", lambda *_: None), mock.patch("builtins.print"):
            halves = ops.split_by_plane(bored.wrapped, (0, 0, 0), (1, 0, 0))
        self.assertIn("could not split", ops.take_degraded_notice())
        self.assertAlmostEqual(bored.volume, sum(map(ops.volume, halves)), delta=bored.volume * 0.02)


class ThroughAFile(unittest.TestCase):
    """A STEP file gives back the part that went in. The kernel's reader takes the wrong side of a ball's edge when the
    edge runs through a pole: a ball on the corner of a box came back as a corner scooped out."""

    BOX = Box(40, 30, 20)
    PARTS = {
        "a ball on an edge": (BOX + Pos(20, 0, 10) * Sphere(5), 24000 + 0.75 * 500 / 3 * math.pi),
        "a ball on a corner": (BOX + Pos(20, 15, 10) * Sphere(5), 24000 + 0.875 * 500 / 3 * math.pi),
        "a scooped corner": (BOX - Pos(20, 15, 10) * Sphere(5), 24000 - 0.125 * 500 / 3 * math.pi),
        "two balls and a cavity": (BOX + Pos(20, 0, 10) * Sphere(5) + Pos(-20, 0, 10) * Sphere(5) - Sphere(4),
                                   24000 + 1.5 * 500 / 3 * math.pi - 256 / 3 * math.pi),
        "a ball cut through a plate": (Box(40, 50, 5) - Pos(-5, 15, 0) * Rot(Y=90) * Sphere(5), 10000 - 1375 / 12 * math.pi),
        "a cavity filled in part": (Box(40, 50, 10) - Pos(-5, -22.5, 0) * Sphere(2.5) + Pos(-5, -25, 5) * Box(20, 5, 10),
                                    20750 - 0.75 * 62.5 / 3 * math.pi),
    }

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "part.step")

    def plain(self) -> float:
        """The volume that another program with this kernel reads."""
        reader = occt.PlainStepReader()
        reader.ReadFile(self.path)
        reader.TransferRoots()
        return ops.volume(reader.OneShape())

    def test_forma_writes_what_any_reader_understands(self):
        for name, (part, volume) in self.PARTS.items():
            with self.subTest(name):
                self.assertAlmostEqual(volume, part.volume, places=4)
                geometry.write_shape(part.wrapped, self.path)
                self.assertAlmostEqual(volume, self.plain(), places=3)
                self.assertAlmostEqual(volume, ops.volume(geometry.load_shape(self.path)), places=3)

    def test_a_script_reads_and_writes_the_same_part(self):
        """`import_step` and `export_step` are build123d's own, in a process that has done nothing else yet."""
        part, volume = self.PARTS["a ball on a corner"]
        self.written_by_others(part)
        script = f"from build123d import *\ndef gen_step():\n    part = import_step({self.path!r})\n" \
                 f"    export_step(part, {self.path!r})\n    return part\n"
        self.assertAlmostEqual(volume, worker.build(script, None, None, "part.py", None)["measured"]["volume"], places=2)
        self.assertAlmostEqual(volume, self.plain(), places=3)

    def test_an_assembly_keeps_its_names_colours_and_places(self):
        ball, volume = self.PARTS["a ball on a corner"]
        parts = [Pos(0, 0, 0) * ball, Pos(100, 0, 0) * Rot(20, 30, 40) * ball, Pos(0, 100, 0) * Box(5, 5, 5)]
        for part, name, color in zip(parts, ("one", "two", "cube"), ("red", "blue", "green")):
            part.label, part.color = name, Color(color)
        inner = Compound(label="inner", children=parts[:2]).moved(Pos(0, 0, 50) * Rot(0, 90, 0))
        whole = Compound(label="whole", children=[inner, parts[2]])
        export_step(whole, self.path)
        self.assertAlmostEqual(2 * volume + 125, self.plain(), places=3)
        read = step_in.parts(self.path)
        self.assertEqual([("one", "#ff0000"), ("two", "#0000ff"), ("cube", "#008000")], [(one["name"], one["color"]) for one in read])
        for solid, one in zip(whole.solids(), read):
            for wanted, got in zip(occt.tight(solid.wrapped), occt.tight(one["shape"])):
                self.assertAlmostEqual(wanted, got, places=4)

    def written_by_others(self, part) -> None:
        with mock.patch("build123d.exporters3d.STEPCAFControl_Writer", occt.NamedStepWriter.__mro__[1]):
            export_step(part, self.path)

    def test_forma_reads_what_others_wrote(self):
        wrong = 0
        for name, (part, volume) in self.PARTS.items():
            with self.subTest(name):
                self.written_by_others(part)
                wrong += abs(self.plain() - volume) > 1
                self.assertAlmostEqual(volume, ops.volume(geometry.load_shape(self.path)), places=4)
                self.assertAlmostEqual(volume, import_step(self.path).volume, places=4)
                self.assertAlmostEqual(volume, sum(ops.volume(one["shape"]) for one in step_in.parts(self.path)), places=4)
        self.assertGreater(wrong, 1, "the kernel's reader is right now: occt._mended and step_out can go")

    def test_a_cavity_that_touches_the_outside_stays_empty(self):
        """A bore under the skin that touches a slot along a line. The kernel's reader made it a second body."""
        part = Box(40, 30, 10) - Pos(0, 0, 0) * Rot(Y=90) * Cylinder(2.5, 10) - Pos(0, 7.5, 0) * Box(10, 10, 20)
        export_step(part, self.path)
        read = geometry.load_shape(self.path)
        self.assertEqual(1, len(geometry.solids_in(read)))
        self.assertAlmostEqual(12000 - 62.5 * math.pi - 1000, ops.volume(read), places=4)

    def test_a_part_without_a_ball_is_written_as_it_is(self):
        with mock.patch.object(step_out, "_read_back", side_effect=AssertionError):
            for part in (self.BOX, self.BOX - Cylinder(4, 30), Sphere(5)):
                self.assertTrue(step_out.readable(part.wrapped).IsSame(part.wrapped))


if __name__ == "__main__":
    unittest.main()
