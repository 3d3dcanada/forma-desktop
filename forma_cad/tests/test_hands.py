"""The part in words, and steps said by face and place: what an AI works with (hands.py)."""
from __future__ import annotations

import base64
import re

from forma_cad.tests.test_document import DocumentCase

SCRIPT = "from build123d import *\n\nwall = 4  # Wall\n\ndef gen_step():\n    return Box(40, 20, wall)\n"


class Hands(DocumentCase):
    def setUp(self):
        super().setUp()
        self.op("body.add", name="Plate", feature={"type": "box", "params": {"size": [40, 20, 5]}}, transform={"pos": [0, 0, 2.5]})

    def work(self, body, *steps, expect=True, **more):
        reply = self.service.post("/forma/document/steps", {"project": self.project, "body": body, "steps": list(steps), **more})
        self.assertEqual(expect, reply["ok"], reply)
        return reply

    def words(self, body="b1", picked=None):
        return self.service.post("/forma/document/read", {"project": self.project, "bodies": [body], **({"picked": {"body": body, **picked}} if picked else {})})["bodies"][body]

    def face(self, name, body="b1"):
        return re.search(rf"^(f\d+): {name},", self.words(body), re.M)[1]

    def bodies(self):
        return self.read()["doc"]["bodies"]

    def test_a_hole_on_a_face_then_larger_then_gone(self):
        self.work("b1", {"do": "add", "type": "hole", "params": {"diameter": 6}, "on": self.face("top face"), "at": [5, 0, 0]}, label="A hole")
        self.assertAlmostEqual(self.volume(), 4000 - 9 * 3.14159265 * 5, 2)
        words = self.words(picked={"kind": "feature", "id": "hole_002"})
        for part in ("built by steps", "inside of a round hole, 6 mm across, middle 5 0 0", "2. hole_002: hole, cuts, diameter 6, at 5 0 2.5", "The person has the step 2. hole_002"):
            self.assertIn(part, words)
        self.assertIn("The person has the top face (", self.words(picked={"kind": "face", "id": f"o1.{self.face('top face')}"}))
        self.work("b1", {"do": "change", "step": "hole_002", "params": {"diameter": 8}})
        self.assertAlmostEqual(self.volume(), 4000 - 16 * 3.14159265 * 5, 2)
        self.op("undo")
        self.op("undo")
        self.assertEqual((len(self.bodies()[0]["features"]), self.volume()), (1, 4000), "each was one step back")

    def test_shapes_stand_on_every_side_and_cut_into_it(self):
        for side in ("top", "bottom", "front", "back", "left", "right"):
            face = self.face(f"{side} face")
            self.work("b1", {"do": "add", "type": "box", "params": {"size": [2, 2, 3]}, "on": face})
            self.assertAlmostEqual(self.volume(), 4012, 3, side)
            self.op("undo")
            self.work("b1", {"do": "add", "type": "cylinder", "params": {"radius": 1, "height": 1}, "mode": "cut", "on": face})
            self.assertAlmostEqual(self.volume(), 4000 - 3.14159265, 2, side)
            self.op("undo")

    def test_a_note_stands_on_a_side_and_changes_nothing(self):
        words, line = {"points": [[10, 0, 2.5]], "out": [0, 0, 2], "text": " keep\nflat "}, {"points": [[0, -10, 0], [4, -10, 1], [8, -10, 0]], "out": [0, -1, 0]}
        before = self.read()["bodies"][0]
        self.assertEqual("Wrote a note on Plate", self.op("body.update", "b1", notes=[words, line])["step"]["label"])
        kept = self.bodies()[0]["notes"]
        self.assertEqual([{"text": "keep flat", "points": [[10, 0, 2.5]], "out": [0, 0, 1]}, line], kept)
        self.assertEqual(before, self.read()["bodies"][0], "the part was made anew for a note")
        self.assertIn("keep flat, at 10 0 2.5, on a side that looks 0 0 1", self.words())
        self.work("b1", {"do": "note", "on": self.face("bottom face"), "text": "glue here"}, {"do": "note", "on": self.face("top face"), "at": [1, 2, 9], "text": "logo"})
        self.assertEqual([[0, 0, -2.5], [1, 2, 2.5]], [note["points"][0] for note in self.bodies()[0]["notes"][2:]])
        for wrong in ([{"points": [[0, 0, 0]], "out": [0, 0, 1]}], [{**words, "text": "a" * 201}], [{**words, "out": [0, 0, 0]}], [{**words, "ink": 1}], "words", [{**line, "points": [[0, 0, 0]] * 501}]):
            self.op("body.update", "b1", expect=False, notes=wrong)
        self.assertEqual(4, len(self.bodies()[0]["notes"]))
        self.op("body.duplicate", "b1")
        self.assertEqual(4, len(self.bodies()[1]["notes"]))
        self.op("body.update", "b1", notes=[])
        self.assertNotIn("notes", self.bodies()[0])

    def test_a_note_goes_where_its_side_goes(self):
        self.op("body.add", name="Pin", feature={"type": "box", "params": {"size": [4, 4, 20]}}, transform={"pos": [15, 0, 10], "rot": [0, 0, 90]})
        self.op("body.update", "b2", notes=[{"points": [[2, 0, 5]], "out": [1, 0, 0], "text": "front"}])
        self.op("body.combine", "b1", **{"with": ["b2"]})
        [note] = self.bodies()[0]["notes"]
        self.assertEqual(([[15, 2, 12.5]], [0, 1, 0], self.bodies()[0]["features"][1]["id"]), (note["points"], note["out"], note["with"]))
        self.op("body.apart", "b1")
        self.assertNotIn("notes", self.bodies()[0])
        self.assertEqual([{"points": [[2, 0, 5]], "out": [1, 0, 0], "text": "front"}], self.bodies()[1]["notes"])
        self.op("body.update", "b1", notes=[{"points": [[x, 0, 2.5]], "out": [0, 0, 1], "text": f"at {x}"} for x in (-15, 15)])
        self.op("body.split", "b1", normal=[1, 0, 0], pieces=2)
        self.assertEqual([["at -15"], ["at 15"]], [[note["text"] for note in body["notes"]] for body in self.bodies()[:2]])

    def test_several_at_once_are_one_step(self):
        edges = [edge["id"].split(".")[-1] for edge in self.read()["bodies"][0]["edges"] if edge["length"] == 5]
        made = self.work("b1", {"do": "add", "type": "fillet", "params": {"size": 2}, "on": edges}, {"do": "look", "color": "#112233"}, {"do": "place", "by": [0, 0, 10]}, label="Rounded")
        self.assertEqual({"rev": 2, "actor": "agent", "label": "Rounded"}, made["step"])
        self.assertAlmostEqual(self.volume(), 4000 - (16 - 3.14159265 * 4) * 5, 2)
        self.op("undo")
        self.assertEqual((4000, [0, 0, 2.5]), (self.volume(), self.bodies()[0]["transform"]["pos"]))

    def test_corners_by_an_edge_a_side_and_a_place(self):
        edge = next(one["id"].split(".")[-1] for one in self.read()["bodies"][0]["edges"] if one["center"] == [20, 0, 2.5])
        for on, more in (([[20, 10, 2.5]], 800 * 5 / 3), (edge, 800 * 5 / 2), (self.face("top face"), 800 * 5)):
            self.work("b1", {"do": "add", "type": "reshape", "params": {"by": [0, 0, 5]}, "on": on})
            self.assertAlmostEqual(self.volume(), 4000 + more, 2, on)
            self.op("undo")
        self.assertIn("nearest", self.work("b1", {"do": "add", "type": "reshape", "params": {"by": [0, 0, 5]}, "on": [[3, 3, 3]]}, expect=False)["hint"])

    def test_turned_about_its_middle_and_put_down(self):
        self.work("b1", {"do": "place", "turn": [90, 0, 0], "stand": True})
        self.assertEqual([0, 0, 10], [round(v, 3) for v in self.bodies()[0]["transform"]["pos"]])
        looked_up = next(face["id"].split(".")[-1] for face in self.read()["bodies"][0]["faces"] if face["normal"][2] > 0.9)
        self.assertEqual(looked_up, self.face("front face"))

    def test_a_script_and_triangles(self):
        self.op("body.add", name="Lid", script=SCRIPT)
        self.assertIn("made by a script", self.words("b2"))
        self.work("b2", {"do": "add", "type": "hole", "params": {"diameter": 4}, "on": self.face("top face", "b2")})
        self.assertEqual(["script", "hole"], [step["type"] for step in self.bodies()[1]["features"]], "its script is still its script")
        sent = self.service.post("/forma/document/export", {"project": self.project, "bodies": ["b1"], "format": "stl"})
        _, data = self.service.request("GET", sent["url"], raw=True)
        self.service.post("/forma/document/import", {"project": self.project, "filename": "scan.stl", "data_b64": base64.b64encode(data).decode()})
        self.assertIn("made of triangles", self.words("b3"))
        self.work("b3", {"do": "add", "type": "resize", "params": {"size": [80, None, None]}})
        self.assertEqual([80, 40, 10], [round(v, 2) for v in self.read()["bodies"][2]["measured"]["size"]])
        self.assertIn("no true edges", str(self.work("b3", {"do": "add", "type": "fillet", "params": {"size": 1}, "on": ["e1"]}, expect=False)))

    def test_what_is_locked_stays_and_what_changed_meanwhile_wins(self):
        self.assertEqual("conflict", self.work("b1", {"do": "look", "color": "#112233"}, baseRev=0, expect=False)["kind"])
        self.op("body.update", "b1", locked=True)
        for one in ({"do": "look", "color": "#112233"}, {"do": "place", "by": [1, 0, 0]}, {"do": "add", "type": "hole"}, {"do": "look", "locked": False}):
            self.assertIn("locked", self.work("b1", one, expect=False)["error"])
