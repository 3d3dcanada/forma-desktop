"""A body in pieces: nothing is lost or doubled, the pins go into both sides, and each piece can still be changed.

Run: ./.venv/bin/python -m unittest forma_cad.tests.test_split
"""
from __future__ import annotations

import base64
import io
import math
import pathlib
import tempfile
import unittest
import zipfile

import numpy as np
import trimesh

from forma_cad.tests.test_document import DocumentCase, box, mesh_volume
from forma_cad.tests.test_scripts import BRACKET

PIN = 4 / 2                                       # radius of a pin when nothing is said
HOLE = PIN + 0.2                                  # with the usual gap on each side
BEVEL = 2 * math.pi * 0.5 ** 2 * (PIN - 0.5 / 3)  # what the bevels take off both ends of a pin


def rod(radius, length):
    return math.pi * radius ** 2 * length


class Split(DocumentCase):
    def split(self, body="b1", way=(1, 0, 0), **args):
        return self.op("body.split", body, normal=list(way), **args)

    def names(self):
        return [body["name"] for body in self.read()["doc"]["bodies"]]

    def entries(self):
        return {entry["id"]: entry["measured"] for entry in self.read()["bodies"]}

    def beam(self, *size, **more):
        self.op("body.add", **box(*size, name="Beam", **more))
        return math.prod(size)

    def test_three_pieces_with_pins(self):
        whole = self.beam(300, 40, 20)
        reply = self.split(pieces=3, pins={})
        self.assertEqual("Split Beam into 3 pieces, with 4 pins", reply["step"]["label"])
        self.assertEqual([f"Beam, piece {n}" for n in (1, 2, 3)] + [f"Beam, pin {n}" for n in (1, 2, 3, 4)], self.names())
        made = self.entries()
        for number, holes in ((1, 2), (2, 4), (3, 2)):
            self.assertAlmostEqual(whole / 3 - holes * rod(HOLE, 8), made[f"b{number}"]["volume"], 2)
            self.assertAlmostEqual(100, made[f"b{number}"]["size"][0], 6)
        for number in (4, 5, 6, 7):
            self.assertAlmostEqual(rod(PIN, 15.6) - BEVEL, made[f"b{number}"]["volume"], 2)
        # every pin stands across a cut, half in each piece, and well inside the part
        for number, cut in ((4, -50), (5, -50), (6, 50), (7, 50)):
            low, high = np.array(made[f"b{number}"]["bbox_min"]), np.array(made[f"b{number}"]["bbox_max"])
            self.assertAlmostEqual(cut, (low[0] + high[0]) / 2, 5)
            self.assertTrue((low[1:] > [-20 + 1.2, -10 + 1.2]).all() and (high[1:] < [20 - 1.2, 10 - 1.2]).all(), (low, high))
        checked = self.service.post("/forma/check", {"project": self.project, "kinds": ["interference", "fit", "walls"], "clearance": 0.2})
        self.assertEqual(["pass"] * 3, [result["verdict"] for result in checked["results"]], checked)
        self.op("undo")
        self.assertEqual(["Beam"], self.names())
        self.assertAlmostEqual(whole, self.volume(), 6)

    def test_a_preview_leaves_the_document_alone(self):
        self.beam(300, 40, 20)
        self.op("feature.add", "b1", type="hole", params={"diameter": 6}, transform={"pos": [0, 0, 10]})
        before = self.read()
        shown = self.split(pieces=2, pins={}, preview=True)
        self.assertEqual(before, self.read())
        made = self.split(pieces=2, pins={})
        self.assertEqual([body["name"] for body in shown["doc"]["bodies"]], self.names())
        for one, other in zip(shown["bodies"], made["bodies"], strict=True):
            self.assertAlmostEqual(one["measured"]["volume"], other["measured"]["volume"], 6)
            self.assertAlmostEqual(1, mesh_volume(self.mesh(one)) / one["measured"]["volume"], delta=0.01)

    def test_cuts_at_places_of_ones_own(self):
        whole = self.beam(60, 40, 30, transform={"pos": [100, 0, 0], "rot": [0, 0, 90]})
        self.split(way=(0, 0, 2), at=[10, -5], pins=None)            # in the body's own frame, in any order
        made = self.entries()
        self.assertEqual([10, 15, 5], [round(made[f"b{n}"]["size"][2], 6) for n in (1, 2, 3)])
        self.assertAlmostEqual(whole, sum(entry["volume"] for entry in made.values()), 4)
        self.assertEqual(3, len(made))
        self.assertEqual({(100, 0, 0)}, {tuple(body["transform"]["pos"]) for body in self.read()["doc"]["bodies"]})

    def test_a_slanted_cut(self):
        whole = self.beam(120, 40, 20)
        self.split(way=(1, 0, 1), pieces=2, pins={"diameter": 3, "depth": 4, "gap": 0.1})
        made = self.entries()
        self.assertEqual(4, len(made))
        self.assertAlmostEqual(whole - 4 * rod(1.6, 4), made["b1"]["volume"] + made["b2"]["volume"], 1)

    def test_no_room_for_a_pin(self):
        self.beam(100, 4, 4)
        self.assertEqual("Split Beam into 2 pieces, no room for pins", self.split(pieces=2, pins={})["step"]["label"])
        self.op("undo")
        self.assertEqual("Split Beam into 2 pieces, with 1 pin", self.split(pieces=2, pins={"diameter": 1, "gap": 0})["step"]["label"])

    def test_pegs_as_thick_as_there_is_room_for(self):
        """5 mm pegs in 5.3 mm holes 8.5 mm deep, 3 mm ones where those do not fit, or none, and it says which."""
        for size, thick, count, said in (((120, 40, 30), 5, 2, "with 2 pegs"), ((60, 7, 7), 3, 1, "with 1 peg"), ((60, 4, 4), 0, 0, "no room for pegs")):
            with self.subTest(size):
                whole = self.beam(*size)
                body = self.read()["doc"]["bodies"][-1]["id"]
                reply = self.split(body, pieces=2, pins={"pegs": True})
                self.assertTrue(reply["step"]["label"].endswith(said), reply["step"]["label"])
                pieces, pegs = reply["bodies"][:2], reply["bodies"][2:]
                self.assertEqual(count, len(pegs))
                self.assertAlmostEqual(whole - 2 * count * rod(thick / 2 + 0.15, 8.5), sum(one["measured"]["volume"] for one in pieces), 2)
                for peg in pegs:
                    self.assertEqual([16.6, thick, thick], [round(mm, 3) for mm in peg["measured"]["size"]])

    def test_the_pieces_apart(self):
        """In a zip with a file for each, or in a 3MF on plates of their own with the pegs lying in front of the first."""
        self.beam(120, 40, 30)
        self.split(pieces=2, pins={"pegs": True})
        names, volumes = self.names(), [entry["measured"]["volume"] for entry in self.read()["bodies"]]
        ask = {"project": self.project, "apart": True, "printer": {"size": [200, 200, 200]}}
        reply = self.service.post("/forma/document/export", {**ask, "format": "stl"})
        self.assertEqual(f"{self.project}.zip", reply["filename"])
        packed = zipfile.ZipFile(io.BytesIO(self.service.request("GET", reply["url"], raw=True)[1]))
        self.assertEqual([f"{name}.stl" for name in names], packed.namelist())
        for name, volume in zip(packed.namelist(), volumes):
            mesh = trimesh.load(io.BytesIO(packed.read(name)), file_type="stl")
            self.assertTrue(mesh.is_watertight, name)
            self.assertAlmostEqual(1, mesh.volume / volume, 2)
        reply = self.service.post("/forma/document/export", {**ask, "format": "3mf"})
        scene = trimesh.load(io.BytesIO(self.service.request("GET", reply["url"], raw=True)[1]), file_type="3mf")
        low, high = zip(*(scene.geometry[name].bounds for name in names))
        self.assertEqual([0.0] * 4, [round(at[2], 3) for at in low])
        self.assertLess(high[0][0], 200)
        self.assertGreater(low[1][0], 240)                  # the second plate begins 1.2 plates further on
        for peg in (2, 3):                                  # lying down, clear of the piece and of each other
            self.assertEqual([16.6, 5, 5], [round(mm, 1) for mm in high[peg] - low[peg]])
            self.assertLess(high[peg][1], low[0][1])
        self.assertLess(high[3][1], low[2][1])
        for kind in ("step", "glb"):
            self.assertFalse(self.service.post("/forma/document/export", {**ask, "format": kind})["ok"])

    def test_pins_find_a_thin_wall(self):
        """An open tray: the cut goes through a floor and two walls, 4 mm thick, and through nothing in between."""
        self.beam(100, 60, 30)
        self.op("feature.add", "b1", type="box", mode="cut", params={"size": [92, 52, 30]}, transform={"pos": [0, 0, 4]})
        whole = self.volume()
        self.assertEqual("Split Beam into 2 pieces, with 2 pins", self.split(pieces=2, pins={"diameter": 1.2, "depth": 5, "gap": 0.1})["step"]["label"])
        made = self.entries()
        self.assertAlmostEqual(whole - 4 * rod(0.7, 5), made["b1"]["volume"] + made["b2"]["volume"], 1)

    def test_a_piece_can_be_split_again(self):
        self.beam(200, 100, 20)
        self.split(pieces=2, pins=None)
        self.split("b2", way=(0, 1, 0), pieces=2, pins=None)
        self.assertEqual(["Beam, piece 1", "Beam, piece 2", "Beam, piece 3"], self.names())

    def test_moving_a_cut_takes_its_holes_along(self):
        whole = self.beam(100, 40, 20)
        self.split(pieces=2, pins={})
        body = self.read()["doc"]["bodies"][0]
        self.assertEqual(["box", "trim", "hole", "hole"], [step["type"] for step in body["features"]])
        cut = body["features"][1]
        self.op("feature.update", "b1", id_=cut["id"], params={**cut["params"], "origin": [20, 0, 0]})
        self.assertAlmostEqual(whole * 0.7 - 2 * rod(HOLE, 8), self.volume(), 2)
        self.assertEqual([20, 20], [round(step["transform"]["pos"][0], 6) for step in self.read()["doc"]["bodies"][0]["features"][2:]])

    def test_an_end_taken_off(self):
        whole = self.beam(100, 40, 20)
        self.op("feature.add", "b1", type="trim", params={"origin": [10, 0, 0], "normal": [-1, 0, 0]})
        self.assertAlmostEqual(whole * 0.6, self.volume(), 5)
        refused = self.op("feature.add", "b1", expect=False, type="trim", params={"origin": [30, 0, 0], "normal": [-1, 0, 0]})
        self.assertIn("the cut does not go through the part", refused["error"])
        refused = self.op("feature.add", "b1", expect=False, type="trim", params={"origin": [30, 0, 0], "normal": [1, 0, 0]})
        self.assertIn("nothing is left", refused["error"])

    def test_a_part_made_by_code(self):
        self.op("body.add", script=BRACKET, name="Bracket")
        whole = self.volume()
        shown = self.split(at=[-2], pins={"diameter": 1.2, "depth": 4, "gap": 0.1}, preview=True)
        self.split(at=[-2], pins={"diameter": 1.2, "depth": 4, "gap": 0.1})
        doc, made = self.read()["doc"], self.entries()
        self.assertEqual(["features"] * 4, [body["kind"] for body in doc["bodies"]])
        self.assertAlmostEqual(whole - 4 * rod(0.7, 4), made["b1"]["volume"] + made["b2"]["volume"], 2)
        for one in shown["bodies"]:
            self.assertAlmostEqual(one["measured"]["volume"], made[one["id"]]["volume"], 3)
        self.op("script.set", "b1", dimension="HEIGHT", value=40)    # the two are parts of their own now
        self.assertAlmostEqual(30, self.entries()["b2"]["size"][2], 5)
        self.assertAlmostEqual(40, self.entries()["b1"]["size"][2], 5)

    def test_files(self):
        import build123d as b
        whole = b.Box(80, 30, 20) - b.Pos(0, 0, 5) * b.Cylinder(6, 40)
        with tempfile.TemporaryDirectory() as folder:
            for name, write in (("part.step", b.export_step), ("part.stl", b.export_stl)):
                with self.subTest(name):
                    path = pathlib.Path(folder, name)
                    write(whole, str(path))
                    reply = self.service.post("/forma/document/import", {
                        "project": self.project, "filename": name, "data_b64": base64.b64encode(path.read_bytes()).decode()})
                    self.assertTrue(reply["ok"], reply)
                    body = reply["changed"][0]
                    before = self.entries()[body]["volume"]
                    split = self.split(body, pieces=2, pins={"diameter": 3})
                    self.assertIn("into 2 pieces, with 2 pins", split["step"]["label"])
                    pieces = [entry["measured"]["volume"] for entry in split["bodies"]][:2]
                    self.assertAlmostEqual(before - 4 * rod(1.7, 6), sum(pieces), delta=before * 1e-4)

    def test_what_is_refused(self):
        self.beam(100, 40, 20)
        for args, words in (({"at": [60]}, "that goes from -50 to 50 mm this way"), ({"at": [0, 0.1]}, "apart from each other"), ({"pieces": 1}, "whole number from 2 to 20"),
                            ({"pieces": 2.5}, "whole number"), ({"pieces": 2, "at": [0]}, "both at and pieces"), ({"at": []}, "at must be a list"), ({"at": ["3"]}, "at must be a list"),
                            ({"normal": [0, 0, 0]}, "needs normal"), ({"normal": None}, "needs normal"), ({"pins": 4}, "pins must be an object"),
                            ({"pins": {"diameter": 0}}, "1 to 50 mm"), ({"pins": {"play": 1}}, "play"), ({"part": 1}, "part")):
            with self.subTest(args):
                reply = self.op("body.split", "b1", expect=False, **{"normal": [1, 0, 0], **args})
                self.assertIn(words, reply["error"])
        self.op("body.update", "b1", locked=True)
        self.assertIn("locked", self.op("body.split", "b1", expect=False, normal=[1, 0, 0])["error"])
        self.assertEqual(["Beam"], self.names())


if __name__ == "__main__":
    unittest.main()
