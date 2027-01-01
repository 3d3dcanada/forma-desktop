"""POST /forma/check over a real service, against numbers worked out by hand."""
from __future__ import annotations

import math
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from forma_cad import printcheck, printers, slicers
from forma_cad.errors import InputError
from forma_cad.tests.running_service import RunningService
from forma_cad.tests.test_document import DocumentCase, Window, box

SLICER = slicers.prusa()


class CheckCase(DocumentCase):
    def check(self, *kinds, expect=True, **more):
        begun = time.monotonic()
        reply = self.service.post("/forma/check", {"project": self.project, "kinds": list(kinds), **more})
        self.took = time.monotonic() - begun
        self.assertEqual(expect, reply["ok"], reply)
        return reply["results"] if expect and len(kinds) > 1 else reply["results"][0] if expect else reply

    def part(self, *size, at=(0, 0, 0), rot=(0, 0, 0), **more):
        """A box standing on `at`, its middle above it."""
        reply = self.op("body.add", **box(*size), **more, transform={"pos": [at[0], at[1], at[2] + size[2] / 2], "rot": list(rot)})
        return reply["bodies"][-1]["id"]

    def cut(self, body, *size, at=(0, 0, 0)):
        self.op("feature.add", body, type="box", params={"size": list(size)}, mode="cut", transform={"pos": list(at)})

    def fuse(self, body, *size, at=(0, 0, 0)):
        self.op("feature.add", body, type="box", params={"size": list(size)}, mode="add", transform={"pos": list(at)})


class OnePart(CheckCase):
    def test_the_plate_with_30_holes_answers_in_under_a_second(self):
        plate = self.part(120, 80, 6)
        for i in range(30):
            self.op("feature.add", plate, type="cylinder", params={"diameter": 5, "height": 20}, mode="cut",
                    transform={"pos": [-50 + 20 * (i % 6), -30 + 15 * (i // 6), 0]})
        for _ in range(2):
            walls, overhang = self.check("walls", "overhang")
            self.assertLess(self.took, 1.0)
            self.assertEqual(("pass", "pass"), (walls["verdict"], overhang["verdict"]), (walls, overhang))
        self.assertIn("6 mm", walls["summary"])

    def test_a_thin_wall_is_found_and_shown_where_it_is(self):
        # A tray whose +X wall is 0.8 mm. The body is turned and moved: the place is still in its own frame.
        tray = self.part(40, 30, 20, at=(100, 0, 0), rot=(0, 0, 90))
        self.cut(tray, 37.2, 26, 20, at=(0.6, 0, 2))          # from -18 to 19.2
        walls = self.check("walls")
        self.assertEqual("fail", walls["verdict"], walls)
        place = walls["places"][0]
        self.assertAlmostEqual(0.8, place["value"], places=3)
        self.assertEqual(tray, place["body"])
        self.assertTrue(19.2 - 1e-3 <= place["at"][0] <= 20 + 1e-3, place)
        self.assertEqual("1 wall is thinner than 1.2 mm. The thinnest is 0.8 mm.", walls["summary"])

    def test_a_countersink_on_its_side_reads_as_the_45_degrees_it_has(self):
        for angle, wanted in ((90, "pass"), (80, "fail")):
            plate = self.part(60, 10, 60)
            self.op("feature.add", plate, type="hole", params={"kind": "countersink", "diameter": 5, "cs_diameter": 18, "cs_angle": angle},
                    mode="cut", transform={"pos": [0, -5, 0], "rot": [90, 0, 0]})
            self.assertEqual(wanted, self.check("overhang", bodies=[plate])["verdict"], angle)

    def test_a_round_wall_is_not_thinner_for_its_triangles(self):
        self.op("body.add", feature={"type": "cylinder", "params": {"diameter": 40, "height": 20}})
        self.op("feature.add", "b1", type="cylinder", params={"diameter": 37.6, "height": 30}, mode="cut")
        self.assertEqual("pass", self.check("walls")["verdict"])
        self.op("feature.add", "b1", type="cylinder", params={"diameter": 37.7, "height": 30}, mode="cut")
        thin = self.check("walls")
        self.assertEqual("fail", thin["verdict"])
        self.assertAlmostEqual(1.15, thin["places"][0]["value"], delta=0.01)

    def test_the_least_wall_can_be_told(self):
        self.part(40, 30, 3)
        self.assertEqual("Every wall is at least 1.2 mm. The thinnest is 3 mm.", self.check("walls")["summary"])
        self.assertEqual("pass", self.check("walls", wall=3)["verdict"])
        thick = self.check("walls", wall=6.5)
        self.assertEqual(("fail", 3), (thick["verdict"], thick["places"][0]["value"]))
        self.assertIn("thinner than 6.5 mm", thick["summary"])

    def test_a_shelf_needs_support_until_it_is_turned_over(self):
        part = self.part(10, 10, 20)
        self.fuse(part, 40, 10, 4, at=(0, 0, 8))               # a T: 15 mm out on each side, underside at 6
        over = self.check("overhang")
        self.assertEqual("fail", over["verdict"], over)
        self.assertEqual(2, len(over["places"]))
        for place in over["places"]:
            self.assertAlmostEqual(6, place["at"][2], places=3)
            self.assertGreater(abs(place["at"][0]), 5)
            self.assertEqual(90, place["value"])
        self.assertIn("300 mm²", over["summary"])
        self.op("body.update", part, transform={"pos": [0, 0, 0], "rot": [180, 0, 0]})
        self.assertEqual("pass", self.check("overhang")["verdict"])

    def test_a_slope_and_a_bridge(self):
        cone = self.op("body.add", feature={"type": "cone", "params": {"radius1": 5, "radius2": 25, "height": 10}})["bodies"][-1]["id"]
        slope = self.check("overhang", bodies=[cone])
        self.assertEqual("fail", slope["verdict"])
        self.assertAlmostEqual(math.degrees(math.atan2(20, 10)), slope["places"][0]["value"], delta=0.5)
        for width, verdict in ((14, "pass"), (30, "fail")):
            gate = self.part(width + 10, 10, 20)
            self.cut(gate, width, 20, 15, at=(0, 0, -2.5))
            bridge = self.check("overhang", bodies=[gate])
            self.assertEqual(verdict, bridge["verdict"], bridge)
        self.assertAlmostEqual(30, bridge["places"][0]["value"], delta=0.1)
        self.assertAlmostEqual(5, bridge["places"][0]["at"][2], places=3)

    def test_room_on_the_printer_and_the_one_list(self):
        config = self.service.get("/forma/config")
        self.assertEqual(printers.listed(), config["printers"])
        self.assertEqual([300, 300], [config["bed"]["x"], config["bed"]["y"]])
        for one in config["printers"][:-1]:
            self.assertTrue(one["link"].startswith("https://"), one)
        self.part(310, 20, 10)
        self.assertIn("turned", self.check("room")["summary"])          # along the diagonal of 300 x 300
        small = self.check("room", printer={"id": "flashforge-adventurer-5m"})
        self.assertEqual("fail", small["verdict"])
        self.assertTrue(small["places"])
        self.assertEqual("pass", self.check("room", printer={"size": [320, 30, 20]})["verdict"])
        high = self.check("room", printer={"size": [320, 30, 8]})
        self.assertAlmostEqual(2, high["places"][0]["value"], places=3)

    def test_what_it_stands_on(self):
        ask = lambda: self.service.post("/forma/check", {"project": self.project, "kinds": ["stand"]})["results"][0]
        for feature, turn, verdict, said in (({"type": "box", "params": {"size": [20, 20, 20]}}, [0, 0, 0], "pass", "It stands on 400 mm²."),
                                             ({"type": "sphere", "params": {"radius": 15}}, [0, 0, 0], "fail", "It stands on one point."),
                                             ({"type": "box", "params": {"size": [20, 20, 20]}}, [45, 0, 0], "fail", "It stands on one point.")):
            with self.subTest(feature=feature["type"], turn=turn):
                self.op("body.add", name="One", feature=feature, transform={"pos": [0, 0, 0], "rot": turn})
                found = ask()
                self.assertEqual((verdict, said), (found["verdict"], found["summary"]))
                self.op("undo")
        arm = self.op("body.add", name="Arm", feature={"type": "box", "params": {"size": [10, 10, 40]}}, transform={"pos": [0, 0, 0]})["changed"][0]
        self.op("feature.add", arm, type="box", params={"size": [80, 10, 10]}, mode="add", transform={"pos": [40, 0, 15]})
        self.assertIn("tips over", ask()["summary"])

    def test_what_is_refused(self):
        self.part(10, 10, 10)
        for more, says in (({"kinds": []}, "at least one"), ({"kinds": ["wall"]}, "'wall'"),
                           ({"kinds": ["walls"], "bodies": ["b9"]}, "'b9'"),
                           ({"kinds": ["walls"], "wall": 0}, "a wall of 0 mm"),
                           ({"kinds": ["room"], "printer": {"id": "x"}}, "'x'"), ({"kinds": ["room"], "printer": {"id": "own"}}, "size"),
                           ({"kinds": ["room"], "printer": {"size": [1, 2]}}, "three numbers"),
                           ({"kinds": ["fit"], "clearance": 50}, "50 mm"), ({"kinds": ["fit"], "gap": 1}, "gap")):
            status, reply = self.service.request("POST", "/forma/check", {"project": self.project, **more})
            self.assertLess(status, 500)
            self.assertFalse(reply["ok"], reply)
            self.assertIn(says, reply["error"])

    def test_no_body_and_a_hidden_one(self):
        self.assertEqual("unknown", self.check("walls")["verdict"])
        thin = self.part(20, 20, 0.5)
        self.op("body.update", thin, visible=False)
        self.assertEqual("unknown", self.check("walls")["verdict"])
        self.assertEqual("fail", self.check("walls", bodies=[thin])["verdict"])


class TwoParts(CheckCase):
    def box_and_lid(self, gap):
        """A box with a hole of 100 x 80, and a lid with a plug that much smaller on each side, resting on the rim."""
        case = self.part(104, 84, 30)
        self.cut(case, 100, 80, 30, at=(0, 0, 2))
        lid = self.part(104, 84, 3, at=(0, 0, 30))
        self.fuse(lid, 100 - 2 * gap, 80 - 2 * gap, 5, at=(0, 0, -4))
        return case, lid

    def test_a_lid_that_is_a_tenth_too_big(self):
        case, lid = self.box_and_lid(-0.1)
        overlap, fit = self.check("interference", "fit")
        self.assertEqual("fail", overlap["verdict"])
        self.assertAlmostEqual((100.2 * 80.2 - 100 * 80) * 5, sum(p["value"] for p in overlap["places"]), places=3)
        x, y, z = overlap["places"][0]["at"]                    # in the box's own frame: its middle is at z 15
        self.assertTrue(10 - 1e-6 <= z <= 15 + 1e-6 and 49.9 < max(abs(x), abs(y) + 10) < 50.2, overlap["places"])
        self.assertEqual((case, lid), (overlap["places"][0]["body"], overlap["places"][0]["other"]))
        self.assertEqual("fail", fit["verdict"])
        self.assertEqual([-0.1] * 4, [p["value"] for p in fit["places"]])
        self.assertIn("0.1 mm too big", fit["summary"])

    def test_a_pair_that_fits_says_its_true_gap(self):
        self.box_and_lid(0.23)
        overlap, fit = self.check("interference", "fit", clearance=0.2)
        self.assertEqual(("pass", "pass"), (overlap["verdict"], fit["verdict"]), (overlap, fit))
        self.assertAlmostEqual(0.23, fit["places"][0]["value"], places=6)
        self.assertIn("0.23 mm", fit["summary"])
        tight = self.check("fit", clearance=0.3)
        self.assertEqual("fail", tight["verdict"])
        self.assertEqual(4, len(tight["places"]))

    def test_a_lid_that_only_has_to_move(self):
        _case, lid = self.box_and_lid(0.2)
        self.op("body.update", lid, transform={"pos": [0.15, 0, 31.5]})
        fit = self.check("fit")
        self.assertEqual("fail", fit["verdict"])
        self.assertAlmostEqual(0.05, fit["places"][0]["value"], places=6)
        self.assertIn("move one of them 0.15 mm", fit["summary"])

    def test_a_round_peg(self):
        for radius, turn in ((4.85, 0), (5.05, 0), (4.85, 37)):
            self.project = f"peg{int(radius * 100)}_{turn}"
            plate = self.part(30, 30, 20)
            self.op("feature.add", plate, type="cylinder", params={"radius": 5, "height": 60}, mode="cut")
            self.op("body.add", feature={"type": "cylinder", "params": {"radius": radius, "height": 40}},
                    transform={"pos": [0, 0, 10], "rot": [0, 0, turn]})
            fit = self.check("fit", clearance=0.1)
            self.assertAlmostEqual(5 - radius, fit["places"][0]["value"], places=4)
            self.assertEqual("pass" if radius < 5 else "fail", fit["verdict"])
            at = fit["places"][0]["at"]
            self.assertAlmostEqual(5, math.hypot(*at[:2]), delta=0.05)
        overlap = self.op("body.update", "b2", transform={"pos": [3, 0, 10]}) and self.check("interference")
        self.assertEqual("fail", overlap["verdict"])

    def test_resting_is_no_fit_and_one_body_neither(self):
        self.part(20, 20, 5)
        self.assertEqual("unknown", self.check("fit")["verdict"])
        self.assertEqual("pass", self.check("interference")["verdict"])
        top = self.part(20, 20, 5, at=(0, 0, 5))
        overlap, fit = self.check("interference", "fit")
        self.assertEqual(("pass", "unknown"), (overlap["verdict"], fit["verdict"]), fit)
        self.assertIn("rest on each other", fit["summary"])
        self.op("body.update", top, transform={"pos": [0, 0, 7.8]})
        self.assertAlmostEqual(0.3, self.check("fit")["places"][0]["value"], places=6)
        self.op("body.update", top, transform={"pos": [90, 0, 7.8]})
        self.assertEqual("unknown", self.check("fit")["verdict"])

    def test_one_body_inside_another(self):
        self.part(20, 20, 20)
        self.part(10, 10, 10, at=(0, 0, 5))
        overlap = self.check("interference")
        self.assertAlmostEqual(1000, overlap["places"][0]["value"], places=3)
        self.assertIn("1000.0 mm³", overlap["summary"])


class Slicing(CheckCase):
    def finished(self, job):
        until = time.monotonic() + 120
        while time.monotonic() < until:
            reply = self.service.get(f"/forma/check?project={self.project}&job={job}")
            if reply["done"]:
                return reply["result"]
            time.sleep(0.05)
        self.fail("the slice never ended")

    @unittest.skipUnless(SLICER, "no slicer on this machine")
    def test_a_slice_is_a_job_and_shows_where_support_reaches(self):
        part = self.part(10, 10, 20, at=(40, 0, 0), rot=(0, 0, 90))
        window = Window(self.service, self.project)
        reply = self.service.post("/forma/check", {"project": self.project, "kinds": ["walls", "slice"]})
        self.assertEqual(["pass", "unknown"], [r["verdict"] for r in reply["results"]])
        self.assertEqual("pass", self.finished(reply["job"])["verdict"])
        window.wait(3 + 2 * any(data.get("job") == "check" for _, data in window.heard))
        said = [data for name, data in window.heard if name == "progress" and data["job"].startswith("slice")]
        self.assertEqual(["start", "done"], [data["phase"] for data in said])
        self.assertEqual("pass", said[-1]["result"]["verdict"])
        self.fuse(part, 40, 10, 4, at=(0, 0, 8))
        result = self.finished(self.service.post("/forma/check", {"project": self.project, "kinds": ["slice"]})["job"])
        self.assertEqual("fail", result["verdict"], result)
        x, y, z = result["places"][0]["at"]                     # under the arm, in the part's own frame
        self.assertTrue(5 < abs(x) < 21 and abs(y) < 7 and 4 < z < 6.3, result)
        self.assertIn("g of PLA", result["summary"])

    def test_a_slicer_that_breaks_is_no_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = Path(folder, "prusa-slicer")
            broken.write_text("#!/bin/sh\necho 'cannot read the file' >&2\nexit 1\n")
            broken.chmod(broken.stat().st_mode | stat.S_IXUSR)
            mesh = printcheck.solid_mesh([[0, 0, 0], [9, 0, 0], [0, 9, 0], [0, 0, 9]], [[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])
            result = printcheck.sliced(mesh, printers.PRINTERS[0], {"name": "PrusaSlicer", "argv": [str(broken)]})
        self.assertEqual("unknown", result["verdict"])
        self.assertIn("cannot read the file", result["summary"])


class NoSlicer(CheckCase):
    @classmethod
    def setUpClass(cls):
        cls.empty = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.empty.cleanup)
        cls.service = RunningService(PATH=cls.empty.name, HOME=cls.empty.name)
        cls.addClassCleanup(cls.service.stop)

    @unittest.skipIf(os.path.exists("/Applications/PrusaSlicer.app"), "a slicer is installed for everyone")
    def test_slice_is_unknown_and_the_others_answer(self):
        self.part(10, 10, 10)
        reply = self.service.post("/forma/check", {"project": self.project, "kinds": ["slice", "walls"]})
        self.assertNotIn("job", reply)
        self.assertEqual([("slice", "unknown"), ("walls", "pass")], [(r["kind"], r["verdict"]) for r in reply["results"]])
        self.assertIn("PrusaSlicer is not installed", reply["results"][0]["summary"])


class Never(unittest.TestCase):
    """A check that could not be made is `unknown`."""

    def test_an_open_surface(self):
        square = printcheck.solid_mesh([[0, 0, 0], [9, 0, 0], [9, 9, 0], [0, 9, 0], [0, 0, 9]], [[0, 2, 1], [0, 3, 2], [0, 1, 4]])
        self.assertEqual("unknown", printcheck.walls(square)["verdict"])

    def test_a_bed_from_the_environment(self):
        os.environ["GARY_BED_MM"] = "250x220"
        self.addCleanup(os.environ.pop, "GARY_BED_MM")
        self.assertEqual([250, 220, 220], printers.find()["size"])
        os.environ["GARY_BED_MM"] = "big"
        with self.assertRaises(InputError):
            printers.find()

    def test_a_body_is_read_as_it_stands(self):
        points = np.array([[0, 0, 0], [9, 0, 0], [0, 9, 0], [0, 0, 5]])
        turned = printcheck.solid_mesh(points, [[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]], [[0, 0, 1], [0, 1, 0], [-1, 0, 0]])
        self.assertAlmostEqual(9, turned.extents[2])


if __name__ == "__main__":
    unittest.main()
