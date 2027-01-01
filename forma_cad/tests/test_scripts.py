"""A part that is a script takes the steps a person draws. They stand on it, and the script stays as it is."""
from __future__ import annotations

import math
import unittest

from forma_cad.tests.test_document import DocumentCase

BRACKET = '''"""A wall bracket."""
from build123d import *

WALL = 4        # Wall thickness
WIDTH = 40
HEIGHT = 30
DEPTH = 25


def gen_step():
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Box(WIDTH, DEPTH, WALL, align=low)                                       # base plate
    part += Pos(0, (DEPTH - WALL) / 2, 0) * Box(WIDTH, WALL, HEIGHT, align=low)
    part -= Pos(10, -4, 0) * Cylinder(2.5, 100)
    return part
'''
# The same bracket drawn by hand, in GaryCAD's own steps.
DRAWN = [{"type": "box", "params": {"size": [40, 25, 4]}, "transform": {"pos": [0, 0, 2]}},
         {"type": "box", "params": {"size": [40, 4, 30]}, "transform": {"pos": [0, 10.5, 15]}},
         {"type": "cylinder", "params": {"radius": 2.5, "height": 100}, "transform": {"pos": [10, -4, 0]}, "mode": "cut"}]
BUILDER = '''from build123d import *

WIDTH = 30


def gen_step():
    with BuildPart() as made:
        Box(WIDTH, 20, 5)
        fillet(made.edges().filter_by(Axis.Z), 2)
    return made.part
'''


def bracket_volume(wall: float) -> float:
    return 40 * 25 * wall + 40 * wall * (30 - wall) - math.pi * 2.5 ** 2 * wall


class ScriptCase(DocumentCase):
    def add(self, code=BRACKET, **more) -> dict:
        return self.op("body.add", script=code, name="Bracket", actor="agent", **more)["bodies"][0]

    def edge(self, body: dict, *center) -> dict:
        return next(edge for edge in body["edges"] if math.dist(edge["center"], center) < 0.01)

    def face(self, body: dict, *normal) -> dict:
        """The outermost flat face that looks that way."""
        ones = [face for face in body["faces"] if face.get("normal") and math.dist(face["normal"], normal) < 1e-6]
        return max(ones, key=lambda face: sum(a * b for a, b in zip(face["center"], normal)))

    def code(self, body="b1") -> str:
        return next(entry for entry in self.read()["bodies"] if entry["id"] == body)["script"]["code"]

    def saved(self) -> bytes:
        return (self.service.data / "projects" / self.project / "source" / "bracket.py").read_bytes()


class ByHand(ScriptCase):
    def steps(self, body="b1") -> list:
        return next(one for one in self.read()["doc"]["bodies"] if one["id"] == body).get("features", [])

    def draw_on(self) -> dict:
        """A pocket in the plate, a box on it, and a round corner."""
        body = self.add()
        self.op("feature.add", "b1", type="sketch", mode="cut", params={"profile": [[-16, -8], [-6, -8], [-6, 0], [-16, 0]], "amount": -2,
                "plane": {"origin": [0, 0, 4], "normal": [0, 0, 1]}})
        self.op("feature.add", "b1", type="box", params={"size": [6, 6, 8]}, transform={"pos": [16, 4, 6]})
        return self.op("feature.add", "b1", type="fillet", params={"size": 5}, target={"selector": self.edge(self.read()["bodies"][0], -20, -12.5, 2)["id"]})["bodies"][0]

    def test_all_that_was_drawn_is_there_when_a_size_of_the_script_changes(self):
        """The order's own test: a pocket, a box and a round edge, then another size, and back through all of it."""
        first = self.draw_on()
        kinds = ["script", "sketch", "box", "fillet"]
        self.assertEqual(kinds, [step["type"] for step in self.steps()])
        self.assertEqual(BRACKET, first["script"]["code"])
        # The wall grows half a millimetre into the box.
        more = lambda wall: -10 * 8 * 2 + 6 * 6 * (10 - wall) - 6 * (wall - 4) / 4 * (10 - wall) - 25 * (1 - math.pi / 4) * wall
        self.assertAlmostEqual(bracket_volume(4) + more(4), first["measured"]["volume"], places=1)
        thick = self.op("script.set", "b1", dimension="WALL", value=6)["bodies"][0]
        self.assertAlmostEqual(bracket_volume(6) + more(6) , thick["measured"]["volume"], places=1)
        self.assertEqual(BRACKET.replace("WALL = 4 ", "WALL = 6 "), thick["script"]["code"])
        self.assertEqual(kinds, [step["type"] for step in self.steps()])
        self.assertFalse([step for step in self.steps() if step.get("lost")])
        for _ in range(4):
            back = self.op("undo")
        self.assertAlmostEqual(bracket_volume(4), back["bodies"][0]["measured"]["volume"], places=1)
        self.assertEqual("script", back["doc"]["bodies"][0]["kind"])
        self.assertEqual(BRACKET.encode(), self.saved())

    def test_a_step_that_lost_its_face_waits_for_another(self):
        self.add()
        self.op("feature.add", "b1", type="hole", params={"diameter": 4, "depth": 3}, transform={"pos": [-8, 8.5, 20], "rot": [90, 0, 0]})
        flat = BRACKET.replace("    part += ", "    # part += ")
        reply = self.op("script.set", "b1", code=flat)
        self.assertIn("1 step needs another place", reply["step"]["label"])
        self.assertAlmostEqual(40 * 25 * 4 - math.pi * 2.5 ** 2 * 4, reply["bodies"][0]["measured"]["volume"], places=1)
        self.assertEqual("The face it was on is gone.", self.steps()[1]["lost"])
        self.op("script.set", "b1", code=BRACKET)                        # and when the wall is back, so is the hole
        self.assertNotIn("lost", self.steps()[1])
        self.op("script.set", "b1", code=flat)
        made = self.op("feature.update", "b1", id_=self.steps()[1]["id"], transform={"pos": [-8, -3, 4], "rot": [0, 0, 0]})["bodies"][0]
        self.assertAlmostEqual(40 * 25 * 4 - math.pi * 2.5 ** 2 * 4 - math.pi * 4 * 3, made["measured"]["volume"], places=1)

    def test_a_round_edge_that_no_longer_fits_is_no_reason_to_refuse_a_size(self):
        self.draw_on()
        self.op("script.set", "b1", dimension="WIDTH", value=50)
        self.assertFalse([step for step in self.steps() if step.get("lost")])
        self.op("script.set", "b1", dimension="DEPTH", value=4.5)
        self.assertIn("lost", self.steps()[3])
        self.assertGreater(self.volume(), 0)

    def test_the_script_itself_stays_first(self):
        self.draw_on()
        script, box = self.steps()[0]["id"], self.steps()[2]["id"]
        for refused in (("feature.delete", {"id_": script}), ("feature.update", {"id_": script, "suppressed": True}), ("feature.reorder", {"id_": box, "before": script})):
            self.assertIn("stands on its script", self.op(refused[0], "b1", expect=False, **refused[1])["error"])

    def test_two_scripts_in_one_part_keep_their_sizes(self):
        self.add()
        self.op("body.add", script=BUILDER, name="Plate", transform={"pos": [40, 0, 2.5]})
        made = self.op("body.combine", "b1", **{"with": ["b2"]})["bodies"][0]
        self.assertEqual([["WALL", "WIDTH", "HEIGHT", "DEPTH"], ["WIDTH"]], [[size["name"] for size in one["dimensions"]] for one in made["scripts"]])
        wide = self.op("script.set", "b1", step=made["scripts"][1]["step"], dimension="WIDTH", value=50)["bodies"][0]
        self.assertAlmostEqual(65 + 20, wide["measured"]["size"][0], places=3)
        self.assertEqual(BRACKET, wide["script"]["code"])

    def test_a_preview_keeps_nothing(self):
        body = self.add()
        reply = self.op("feature.add", "b1", type="fillet", params={"size": 2}, preview=True, target={"selector": self.edge(body, -20, -12.5, 2)["id"]})
        self.assertLess(reply["bodies"][0]["measured"]["volume"], body["measured"]["volume"])
        self.assertEqual("script", self.read()["doc"]["bodies"][0]["kind"])
        self.assertEqual(BRACKET.encode(), self.saved())

    def test_sizes_inside_the_function(self):
        """Models often write them there. A number that goes on changing in a loop is not one."""
        code = ("from build123d import *\n\n\ndef gen_step():\n    width, depth = 30, 20.5\n    height = 5  # How high\n    at = 0\n"
                "    with BuildPart() as made:\n        Box(width, depth, height)\n        for _ in range(3):\n            at += 4\n"
                "            with Locations((at, 0)):\n                Hole(1)\n    return made.part\n")
        body = self.add(code)
        self.assertEqual([("width", "Width", 30), ("depth", "Depth", 20.5), ("height", "How high", 5)],
                         [(size["name"], size["label"], size["value"]) for size in body["script"]["dimensions"]])
        wide = self.op("script.set", "b1", dimension="width", value=50)["bodies"][0]
        self.assertAlmostEqual((50 * 20.5 - 3 * math.pi) * 5, wide["measured"]["volume"], places=2)
        self.assertEqual(code.replace("= 30, 20.5", "= 50, 20.5"), wide["script"]["code"])
        self.assertEqual("Changed width from 30 to 50", self.service.get(f"/forma/history?project={self.project}")["steps"][0]["label"])
        # A step of its own sizes beside them.
        made = self.op("feature.add", "b1", type="fillet", params={"size": 2}, target={"selector": self.edge(wide, -25, -10.25, 0)["id"]})["bodies"][0]
        self.assertEqual({"width", "depth", "height"}, {size["name"] for size in made["script"]["dimensions"]})

    def test_sizes_a_model_of_the_cad_library_takes(self):
        code = ("import build123d as bd\nfrom cad import model\n\n\n@model\ndef plate(width: float = 30,  # How wide\n          *, height=5):\n"
                "    return bd.Box(width, 20, height)\n")
        body = self.add(code, entry="plate")
        self.assertEqual([("width", "How wide", 30), ("height", "Height", 5)], [(size["name"], size["label"], size["value"]) for size in body["script"]["dimensions"]])
        self.assertAlmostEqual(30 * 20 * 8, self.op("script.set", "b1", dimension="height", value=8)["bodies"][0]["measured"]["volume"], places=3)


if __name__ == "__main__":
    unittest.main()
