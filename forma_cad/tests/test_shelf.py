"""Every shape of the shelf: its volume against a sum, its place, and that it cuts out of a box as a hole."""
import json
import math
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "studio/apps/web/src/doc"
HOOK = "import{registerHooks}from'node:module';registerHooks({resolve(s,c,n){return n(/^\\.\\.?\\/[^.]+$/.test(s)?s+'.ts':s,c)}})"
SHAPES = "from.SHAPES.map((s)=>({type:s.type,label:s.label,script:s.script,params:s.script?null:from.firstParams(s)}))"
pi = math.pi


def studio(file, value):
    """A list out of the studio's own source: what is tested is what a person gets."""
    code = f"import('./{file}.ts').then((from)=>console.log(JSON.stringify({value})))"
    return json.loads(subprocess.run(["node", "--import", "data:text/javascript," + HOOK, "-e", code], cwd=SOURCE, capture_output=True, text=True, check=True).stdout)


def frustum(a, b, h):
    return pi * h * (a * a + a * b + b * b) / 3


def zone(a, b, h):
    return pi * h * (3 * a * a + 3 * b * b + h * h) / 6


def fine(solid):
    """The volume by small triangles."""
    at, corners = solid.tessellate(0.005, 0.05)
    return sum(at[i].dot(at[j].cross(at[k])) for i, j, k in corners) / 6


def _dish(a, b, h, wall):
    up = (a * a - b * b + h * h) / (2 * h)
    ball = math.hypot(b, up) - wall
    inside = [math.sqrt(ball * ball - (z - up) ** 2) for z in (wall, h)]
    return zone(a, b, h) - zone(*inside, h - wall)


def _round_cone(foot, r, h):
    up = h - r
    turn = math.atan2(-up, foot) + math.acos(r / math.hypot(foot, up))
    x, z = r * math.cos(turn), up + r * math.sin(turn)
    return frustum(foot, x, z) + pi * (h - z) ** 2 * (3 * r - (h - z)) / 3


def _diamond(across, table, h, n):
    wide, top = (n / 2 * (d / 2) ** 2 * math.sin(2 * pi / n) for d in (across, table))
    return wide * 0.68 * h / 3 + 0.32 * h * (wide + top + math.sqrt(wide * top)) / 3


# What each comes to with the sizes it begins with.
SUMS = {
    "star": lambda f: 5 * 15 * 6.5 * math.sin(pi / 5) * 6,
    "heart": lambda f: (30 / (1 + math.sqrt(0.5))) ** 2 * (1 + pi / 4) * 6,
    "arrow": lambda f: (9 * 24 + 22 * 16 / 2) * 5,
    "ring_part": lambda f: pi * (20 ** 2 - 12 ** 2) * 8 / 3,
    "pie": lambda f: pi * 20 ** 2 * 8 / 6,
    "plus": lambda f: (2 * 30 * 10 - 100) * 8,
    "hexagon": lambda f: (math.sqrt(3) / 2 * 900 - pi * 25) * 5,
    "half_ring": lambda f: pi * 16 * pi * 16,
    "arch": lambda f: (40 * 30 - 24 * 10 - pi * 144 / 2) * 12,
    "stairs": lambda f: 20 * 40 * 24 * 5 / 8,
    "l_bar": lambda f: (20 * 4 + 16 * 4) * 40,
    "t_bar": lambda f: (24 * 4 + 16 * 4) * 40,
    "u_bar": lambda f: (24 * 4 + 2 * 16 * 4) * 40,
    "i_bar": lambda f: (2 * 20 * 4 + 16 * 4) * 40,
    "egg": lambda f: 2 / 3 * pi * 121 * 30,
    "dish": lambda f: _dish(25, 12, 14, 2),
    "round_cone": lambda f: _round_cone(11, 3.5, 26),
    "spring": lambda f: pi * 1.25 ** 2 * math.hypot(27.5, 6 * 2 * pi * 8.75),
    "screw_thread": lambda f: __import__("domains.mechanisms.threads", fromlist=["x"]).thread_area(12, 1.75) * 25,
    "funnel": lambda f: pi * 2 * (18 * (2 * 6 - 2) + 27 * (25 + 6 - 2)),
    "slanted_box": lambda f: 30 * 24 * (20 + 8) / 2,
    "diamond": lambda f: _diamond(26, 15, 22, 8),
    "dome": lambda f: 2 / 3 * pi * (17 ** 3 - 15 ** 3),
    "honeycomb": lambda f: (60 * 45 - (f - 6) / 6 * math.sqrt(3) / 2 * 49) * 4,
    "grid": lambda f: (60 * 45 - 24 * (57.5 / 6 - 2.5) * (42.5 / 4 - 2.5)) * 4,
    "wave": lambda f: 60 * 2 * 40,
    "box": lambda f: 8000, "cylinder": lambda f: pi * 2000, "sphere": lambda f: 4 / 3 * pi * 1000, "half_sphere": lambda f: 2 / 3 * pi * 1000,
    "cone": lambda f: pi * 100 * 20 / 3, "tube": lambda f: pi * (81 - 25) * 14, "wedge": lambda f: 20 * 20 * 12 / 2, "pyramid": lambda f: 8000 / 3,
    "torus": lambda f: 2 * pi ** 2 * 10 * 9, "prism": lambda f: 3 * math.sqrt(3) / 2 * 100 * 12, "round_roof": lambda f: pi * 15 * 15 / 2 * 40,
    "slot": lambda f: (16 * 10 + pi * 25) * 8, "rounded_box": lambda f: (600 - (4 - pi) * 9) * 10,
}


class Shelf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from forma_cad.scene import Feature, _build_primitive

        def make(shape):
            if not shape.get("script"):
                return _build_primitive(Feature(id="one", type=shape["type"], params=shape["params"]))
            space: dict = {}
            exec(shape["script"], space)  # our own text
            return space["gen_step"]().wrapped
        cls.shapes = {}
        for shape in studio("shapes", SHAPES):
            try:
                cls.shapes[shape["type"]] = shape, make(shape)
            except Exception as error:  # say which one
                raise AssertionError(f"{shape['type']}: {error}") from error

    def test_every_volume(self):
        from forma_cad import geometry, occt
        from OCP.BRepCheck import BRepCheck_Analyzer
        for kind, (shape, made) in self.shapes.items():
            if kind in ("text", "gear"):  # these have tests of their own
                continue
            with self.subTest(kind):
                from build123d import Shape
                solid = Shape.cast(made) if not hasattr(made, "volume") else made
                self.assertTrue(BRepCheck_Analyzer(solid.wrapped).IsValid())
                self.assertEqual(len(solid.solids()), 1)
                volume = fine(solid) if kind == "wave" else solid.volume  # the kernel's own sum over a long wavy side is 0.4 % off
                self.assertAlmostEqual(volume / SUMS[kind](len(solid.faces())), 1, delta=2e-3 if kind == "spring" else 1e-4 if kind in ("wave", "screw_thread") else 1e-5)
                if shape.get("script"):
                    box = solid.bounding_box()
                    self.assertAlmostEqual(box.min.Z, 0, delta=0.02)
                    if kind != "ring_part" and kind != "pie":
                        self.assertAlmostEqual(box.center().X, 0, delta=0.05)

    def test_every_one_is_a_hole_too(self):
        from build123d import Align, Box, Part, Pos, Shape
        for kind, (_, made) in self.shapes.items():
            with self.subTest(kind):
                tool = Part() + Shape.cast(made)
                box, size = tool.bounding_box(), tool.bounding_box().size
                block = Pos(*box.center()) * Box(size.X + 10, size.Y + 10, size.Z + 10, align=Align.CENTER)
                left = block - tool
                self.assertAlmostEqual((block.volume - left.volume) / tool.volume, 1, delta=2e-3)


class Joints(unittest.TestCase):
    """Two halves share nothing when they are together, and hold when one is pulled."""

    @classmethod
    def setUpClass(cls):
        def make(code):
            space: dict = {}
            exec(code, space)  # our own text
            return space["gen_step"](), space
        cls.halves = {one["type"]: (make(one["script"]), make(one["mate"]["script"])[0] if one.get("mate") else None) for one in studio("joints", "from.JOINTS")}

    def shared(self, a, b):
        both = a & b
        return sum(solid.volume for solid in both.solids()) if both else 0

    def test_each_is_one_solid(self):
        for name, ((one, _), mate) in self.halves.items():
            for half in (one, mate):
                if half:
                    self.assertTrue(half.is_valid, name)
                    self.assertEqual(len(half.solids()), 1, name)
                    self.assertAlmostEqual(half.bounding_box().min.Z, 0, places=5)

    def test_a_pin_goes_in_half_way(self):
        from build123d import Align, Box, Pos
        (pin, _), hole = self.halves["pin"]
        block = Box(20, 20, 20, align=(Align.CENTER, Align.CENTER, Align.MIN)) - hole
        self.assertLess(self.shared(Pos(0, 0, -8) * pin, block), 1e-6)
        self.assertGreater(self.shared(Pos(0.2, 0, -8) * pin, block), 0.5)  # and does not wander

    def test_a_dovetail_slides_and_does_not_lift(self):
        from build123d import Align, Box, Pos
        (tail, _), slot = self.halves["dovetail"]
        block = Box(30, 25, 12, align=(Align.CENTER, Align.CENTER, Align.MIN)) - slot
        self.assertLess(self.shared(tail, block), 1e-6)
        self.assertLess(self.shared(Pos(0, 7, 0) * tail, block), 1e-6)
        self.assertGreater(self.shared(Pos(0, 0, -0.6) * tail, block), 1)

    def test_a_clip_bends_no_further_than_it_may_and_catches(self):
        from build123d import Align, Box, Pos
        (arm, space), window = self.halves["snap"]
        t, hook, room, thick = (space[key] for key in ("thickness", "hook", "room", "wall"))
        free = arm.bounding_box().max.Z - t - 2.4 * hook
        self.assertAlmostEqual(1.5 * t * hook / free ** 2, 0.009, places=5)  # PLA
        wall = Pos(0, t + 0.1, t + 1) * Box(30, thick, 60, align=(Align.CENTER, Align.MIN, Align.MIN)) - Pos(0, t + 0.1 + thick / 2, t + free - room) * window
        self.assertLess(self.shared(arm, wall), 1e-6)
        self.assertGreater(self.shared(Pos(0, 0, -0.6) * arm, wall), 1)
        self.assertGreater(hook - 0.1 - 0.5, 0.5)  # what is left of the catch when the print is a quarter millimetre off on both sides
