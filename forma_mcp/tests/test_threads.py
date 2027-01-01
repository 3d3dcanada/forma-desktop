"""Real threads are one closed solid of the right volume (C9), and the parts library has what it lists."""
import json
import math
import os
import tempfile
import unittest

from forma_cad.paths import GARY_ROOT


def slices(diameter, pitch, clearance=0.0, inside=0.0, steps=20000):
    """The thread's volume for each mm of length, added up from its profile along the axis."""
    ridge = 0.625 * math.sqrt(3) / 2 * pitch
    total = 0.0
    for i in range(steps):
        z = (i + 0.5) / steps                       # one pitch: root P/4, flank 5/16, crest P/8, flank 5/16
        up = 0 if z < 0.25 else (z - 0.25) / 0.3125 if z < 0.5625 else 1 if z < 0.6875 else (1 - z) / 0.3125
        radius = max(diameter / 2 - ridge + ridge * up + clearance, inside)
        total += math.pi * radius * radius
    return total / steps


class Threads(unittest.TestCase):
    def check(self, part, volume, within=0.0005):
        import trimesh
        from build123d import export_stl
        self.assertEqual(len(part.solids()), 1)
        self.assertTrue(part.is_valid)
        self.assertAlmostEqual(part.volume / volume, 1, delta=within)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "part.stl")
            export_stl(part, path, tolerance=0.02, angular_tolerance=0.2)
            self.assertTrue(trimesh.load(path).is_watertight)

    def test_a_rod_and_a_tapped_hole(self):
        from build123d import Align, Box
        from domains.mechanisms.threads import thread, thread_area
        self.assertAlmostEqual(thread_area(8, 1.25), slices(8, 1.25), places=3)
        for diameter, pitch, length in ((3, 0.5, 10), (8, 1.25, 30), (20, 2.5, 33.3)):
            with self.subTest(diameter=diameter):
                self.check(thread(diameter, pitch, length), slices(diameter, pitch) * length)
        block = Box(20, 20, 12, align=(Align.CENTER, Align.CENTER, Align.MIN)) - thread(8, 1.25, 12, clearance=0.2)
        self.check(block, 4800 - slices(8, 1.25, 0.2) * 12)

    def test_screws_and_nuts_of_the_library(self):
        from bd_warehouse.fastener import CounterSunkScrew, HexHeadScrew, HexNut, PanHeadScrew, SocketHeadCapScrew
        from domains.mechanisms.threads import threaded
        for screw in (HexHeadScrew("M8-1.25", 30, fastener_type="iso4017"), SocketHeadCapScrew("M5-0.8", 16), CounterSunkScrew("M4-0.7", 12), PanHeadScrew("M3-0.5", 10)):
            with self.subTest(screw=type(screw).__name__):
                part = threaded(screw)
                size, was = part.bounding_box(), screw.bounding_box()
                self.assertAlmostEqual(size.min.Z, was.min.Z, places=3)
                self.assertAlmostEqual(size.max.Z, was.max.Z, places=3)
                self.assertGreater(part.volume, screw.volume)
                self.check(part, part.volume)
        plain = HexNut("M8-1.25")
        nut = threaded(plain)
        self.check(nut, plain.volume + (math.pi * 16 - slices(8, 1.25, 0.1)) * 6.8)

    def test_impossible_threads_are_refused(self):
        from domains.mechanisms.threads import thread
        for wrong in ((8, 0, 10), (2, 5, 10), (8, 1.25, 0)):
            with self.assertRaises(ValueError):
                thread(*wrong)

    def test_find_offers_them(self):
        from forma_mcp import find
        self.assertIn("mechanism:threads.threaded", find.find("threaded")[0]["matches"])
        self.assertIn("threaded(screw)", find.details("hardware:M8 hex head bolt 30 long")["real_thread"])
        names = {}
        exec("from build123d import *\npart = Box(20, 20, 12, align=(Align.CENTER, Align.CENTER, Align.MIN))\n"
             + find.details("hardware:M8 iso thread internal 12 long")["snippet"], names)
        self.assertEqual(len(names["part"].solids()), 1)


class Library(unittest.TestCase):
    def test_every_part_has_its_file_and_every_file_its_part(self):
        root = os.path.join(GARY_ROOT, "domains", "marine", "parts")
        with open(os.path.join(root, "manifest.json"), encoding="utf-8") as stream:
            index = json.load(stream)
        listed = {os.path.join(p["category"], p.get("file") or p["id"] + ".step") for p in index["parts"]}
        self.assertEqual(index["total"], len(index["parts"]))
        self.assertEqual({name for name in listed if not os.path.exists(os.path.join(root, name))}, set())
        there = {os.path.join(c, f) for c in os.listdir(root) if os.path.isdir(os.path.join(root, c)) for f in os.listdir(os.path.join(root, c))
                 if f.endswith(".step")}
        self.assertEqual({name for name in there - listed if not name.startswith("3d3d")}, set())


if __name__ == "__main__":
    unittest.main()
