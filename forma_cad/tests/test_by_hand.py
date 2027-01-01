"""Loft, sweep and draft from what was drawn, and bodies in a group.

Run: ./.venv/bin/python -m unittest forma_cad.tests.test_by_hand
"""
from __future__ import annotations

import math

from forma_cad.tests.test_document import DocumentCase, box

SQUARE = [["L", -10, -10], ["L", 10, -10], ["L", 10, 10], ["L", -10, 10]]


def ring(radius):
    return [["L", radius, 0], ["A", 0, radius, -radius, 0], ["A", 0, -radius, radius, 0]]


def level(z):
    return {"origin": [0, 0, z], "normal": [0, 0, 1], "xdir": [1, 0, 0]}


ACROSS = {"origin": [0, 0, 0], "normal": [1, 0, 0], "xdir": [0, 1, 0]}        # looks along X, where the path starts
BEND = [["L", 0, 0], ["L", 30, 0], ["A", 37.0710678, 2.9289322, 40, 10], ["L", 40, 40]]


class ByHand(DocumentCase):
    def add(self, kind, params, **more):
        return self.op("body.add", feature={"type": kind, "params": params, **more})

    def test_outlines_make_the_solid_that_was_worked_out(self):
        self.add("loft", {"ruled": True, "sections": [{"plane": level(0), "profile": ring(10)}, {"plane": level(30), "profile": ring(5)}]})
        self.assertAlmostEqual(math.pi * 30 / 3 * (100 + 50 + 25), self.volume("b1"), places=1)
        length = 60 + math.pi * 5
        self.add("sweep", {"profile": {"plane": ACROSS, "profiles": [ring(3), ring(2)]}, "path": {"plane": "XY", "profile": BEND}})
        self.assertAlmostEqual(math.pi * 5 * length, self.volume("b2"), places=1)
        self.add("sweep", {"profile": {"plane": ACROSS, "profiles": [ring(2)]}, "path": {"plane": "XY", "closed": True, "profile": [
            ["L", 0, 0], ["L", 30, 0], ["L", 30, 30], ["L", 0, 30]]}})
        self.assertAlmostEqual(math.pi * 4 * 120, self.volume("b3"), places=1)
        said = self.op("body.add", feature={"type": "sweep", "params": {"profile": SQUARE, "path": {"plane": "XY", "profile": BEND}}}, expect=False)
        self.assertIn("one form", str(said))

    def test_they_stay_on_the_face_they_were_drawn_on(self):
        self.op("body.add", **box(60, 60, 10))
        top = self.read()["bodies"][0]["measured"]["bbox_max"][2]
        at = {"pos": [0, 0, top]}
        self.op("feature.add", "b1", type="loft", mode="add", transform=at, params={"ruled": True, "sections": [
            {"plane": level(0), "profile": ring(10)}, {"plane": level(20), "profile": ring(5)}]})
        self.op("feature.add", "b1", type="sweep", mode="cut", transform=at, params={
            "profile": {"plane": ACROSS, "profiles": [ring(2)]}, "path": {"plane": "XY", "profile": [["L", -30, 20], ["L", 30, 20]]}})
        before = self.volume()
        first = self.read()["doc"]["bodies"][0]["features"][0]["id"]
        self.op("feature.update", "b1", id_=first, params={"size": [60, 60, 14]})
        steps = self.read()["doc"]["bodies"][0]["features"]
        self.assertEqual([top + 2] * 2, [step["transform"]["pos"][2] for step in steps[1:]])
        self.assertAlmostEqual(before + 60 * 60 * 4, self.volume(), places=1)

    def test_several_sides_get_a_slope_in_one_step(self):
        self.op("body.add", **box(20, 20, 20))
        entry = self.read()["bodies"][0]
        low = entry["measured"]["bbox_min"][2]
        sides = [{"selector": face["id"]} for face in entry["faces"] if face.get("normal") and abs(face["normal"][0]) > 0.9]
        self.assertEqual(2, len(sides))
        self.op("feature.add", "b1", type="draft", target={"faces": sides}, params={
            "angle": 5, "pull_dir": [0, 0, 1], "neutral_origin": [0, 0, low], "neutral_normal": [0, 0, 1]})
        self.assertAlmostEqual(8000 * (1 - math.tan(math.radians(5))), self.volume(), places=1)
        first = self.read()["doc"]["bodies"][0]["features"][0]["id"]
        self.op("feature.update", "b1", id_=first, params={"size": [30, 20, 20]})
        self.assertAlmostEqual(12000 - 8000 * math.tan(math.radians(5)), self.volume(), places=1)
        self.assertFalse(self.op("feature.add", "b1", type="shell", target={"faces": sides}, params={"thickness": 1}, expect=False)["ok"])

    def test_a_group_is_one_step_and_its_copies_are_a_group_of_their_own(self):
        for _ in range(3):
            self.op("body.add", **box(5, 5, 5))
        self.op("batch", ops=[{"op": "body.update", "body": body, "args": {"group": "Legs"}} for body in ("b1", "b2")])

        def groups():
            return [body.get("group") for body in self.read()["doc"]["bodies"]]
        self.assertEqual(["Legs", "Legs", None], groups())
        revs = {body["id"]: body["rev"] for body in self.read()["bodies"]}
        self.op("body.paste", bodies=[{"id": body, "rev": revs[body]} for body in ("b1", "b2")])
        self.assertEqual(["Legs", "Legs", None, "Legs 2", "Legs 2"], groups())
        self.op("body.duplicate", "b1")
        self.assertEqual(3, groups().count(None) + 1, groups())
        self.op("undo"), self.op("undo"), self.op("undo")
        self.assertEqual([None] * 3, groups())
        self.op("body.update", "b1", group="", expect=False)
