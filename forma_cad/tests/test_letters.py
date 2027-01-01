"""Letters on a part: the right height, the right depth, on every kind of place.

Run: ./.venv/bin/python -m unittest forma_cad.tests.test_letters
"""
from __future__ import annotations

import time
import unittest
from unittest import mock

import numpy as np

from forma_cad import geometry, lettering, ops, scene
from forma_cad.document import rotation
from forma_cad.errors import InputError
from forma_cad.occt import tight
from forma_cad.tests.running_service import RunningService

PLATE = ("box", {"size": [80, 30, 6]}, "add", {})


def words(text, mode="cut", pos=(0, 0, 3), rot=None, **sizes):
    return "text", {"text": text, **sizes}, mode, {"pos": list(pos), "rot": rot or {}}


def build(*steps):
    return scene.evaluate([scene.feature_from_dict({"id": f"f{n}", "type": kind, "params": params, "mode": mode, "transform": place})
                           for n, (kind, params, mode, place) in enumerate(steps)], {})


def solids(shape):
    import build123d as b
    return len(b.Compound(shape).solids())


class Letters(unittest.TestCase):
    def of(self, text, **sizes):
        """What the letters alone hold."""
        return ops.volume(lettering.solid({"text": text, **sizes}))

    def test_a_capital_is_as_high_as_it_says(self):
        for font in lettering.FONTS:
            low_x, low_y, low_z, high_x, high_y, high_z = tight(lettering.solid({"text": "H", "letter_height": 12, "depth": 2, "font": font}))
            self.assertAlmostEqual(high_y - low_y, 12, 2, font)
            self.assertAlmostEqual(high_y, 6, 2, font)                                   # its middle is the middle of the step
            self.assertAlmostEqual(low_x, -high_x, 2, font)
            self.assertAlmostEqual(low_z, 0, 6, font)
            self.assertAlmostEqual(high_z, 2, 6, font)

    def test_a_tail_does_not_push_the_line_up(self):
        plain, tails = (tight(lettering.solid({"text": text, "letter_height": 10}))[4] for text in ("HAH", "HAgpH"))
        self.assertAlmostEqual(plain, tails, 3)

    def test_lines_stand_where_they_are_told(self):
        def left_of(align):
            boxes = lettering._flat("H\nHHHH", 10, "plain", align)[1]
            upper = [box for box in boxes if box[1] > 0]
            return len(upper), upper[0][0] - min(box[0] for box in boxes), max(box[3] for box in boxes) - upper[0][3]
        for align, sides in (("left", lambda a, b: a < 0.001 < b), ("right", lambda a, b: b < 0.001 < a), ("center", lambda a, b: abs(a - b) < 0.001 < a)):
            count, left, right = left_of(align)
            self.assertEqual(count, 1)
            self.assertTrue(sides(left, right), (align, left, right))

    def test_engraved_and_raised_on_a_face(self):
        whole = ops.volume(build(PLATE))
        for font in lettering.FONTS:
            letters = self.of("Bilge pump\n12 V main", font=font, letter_height=5)
            with mock.patch.object(ops, "boolean", side_effect=AssertionError("the slow way")):
                sunk, up = (build(PLATE, words("Bilge pump\n12 V main", mode, font=font, letter_height=5)) for mode in ("cut", "add"))
            self.assertAlmostEqual(ops.volume(sunk), whole - letters, 1, font)
            self.assertAlmostEqual(ops.volume(up), whole + letters, 1, font)
            self.assertAlmostEqual(tight(up)[5], 3.6, 6)
            for shape in (sunk, up):
                self.assertTrue(ops._sound(shape), font)
                self.assertEqual(solids(shape), 1, font)

    def test_it_is_quick(self):
        build(PLATE, words("X"))
        before = time.perf_counter()
        build(("box", {"size": [220, 40, 6]}, "add", {}), words("The quick brown fox jumps over\nthe lazy dog 0123456789 (ABC)"))
        self.assertLess(time.perf_counter() - before, 5)                                 # 0.8 s; the kernel's own cut took 12

    def test_places_where_it_cannot_be_stitched(self):
        """Over an edge, over a hole, right through, and a ring with a letter in it."""
        whole, letters = ops.volume(build(PLATE)), self.of("GaryCAD")
        over = build(PLATE, words("GaryCAD", pos=(30, 0, 3)))
        self.assertTrue(whole - letters < ops.volume(over) < whole - letters / 2)
        drilled = (PLATE, ("hole", {"diameter": 5}, "cut", {"pos": [0, 0, 3]}))
        self.assertTrue(0 < ops.volume(build(*drilled)) - ops.volume(build(*drilled, words("GaryCAD"))) < letters)
        self.assertAlmostEqual(ops.volume(build(PLATE, words("©"))), whole - self.of("©"), 2)
        through = {font: solids(build(PLATE, words("BOA", depth=6, font=font))) for font in ("plain", "stencil")}
        self.assertEqual(through, {"plain": 5, "stencil": 1})                            # what a stencil is for
        for shape in (over, build(*drilled, words("GaryCAD")), build(PLATE, words("©"))):
            self.assertTrue(ops._sound(shape))
            self.assertEqual(solids(shape), 1)

    def test_on_a_slanted_face_the_letters_are_not_beside_it(self):
        """A place is written with four digits, so on a slanted face it is never quite on the face."""
        turn = {"x": 33.3, "y": 12.7, "z": 5}
        slanted, turned = ("box", {"size": [80, 30, 6]}, "add", {"rot": turn}), np.array(rotation([33.3, 12.7, 5]))
        for along in (2, 26):                                                            # on the face, and over its edge
            at = [round(float(v), 4) for v in turned @ np.array([along, 1, 3])]
            shape = build(slanted, words("MOTOR", "add", at, turn))
            self.assertEqual(solids(shape), 1)
            self.assertAlmostEqual(ops.volume(shape), 80 * 30 * 6 + self.of("MOTOR"), 1)

    def test_two_texts_and_more_steps(self):
        steps = PLATE, words("GaryCAD", pos=(0, 5, 3)), words("since 2026", "add", (0, -8, 3), letter_height=4)
        both, drilled = build(*steps), build(*steps, ("hole", {"diameter": 4}, "cut", {"pos": [35, 10, 3]}))
        self.assertAlmostEqual(ops.volume(both), 80 * 30 * 6 - self.of("GaryCAD") + self.of("since 2026", letter_height=4), 1)
        self.assertAlmostEqual(ops.volume(both) - ops.volume(drilled), np.pi * 4 * 6, 2)

    def test_what_it_cannot_write_is_said(self):
        for params, said in (({"text": " \n "}, "text needs at least one letter"), ({}, "text needs 'text'"), ({"text": "a" * 501}, "at most 500 letters, not 501"),
                             ({"text": "a", "font": "Arial"}, "must be one of plain, stencil, slab, mono, script"), ({"text": 7}, "must be text"),
                             ({"text": "a", "letter_height": 0}, "must be more than 0 mm"), ({"text": "a", "size": 5}, "has no parameter 'size'")):
            with self.assertRaises(InputError) as caught:
                from forma_cad import catalogue
                catalogue.feature_input("text", params=params)
            self.assertIn(said, str(caught.exception))
        with self.assertRaises(InputError) as caught:
            lettering.solid({"text": "5 Ж"})
        self.assertEqual((str(caught.exception), caught.exception.hint), ("the plain letters have no 'Ж'", "The mono letters have it."))
        with self.assertRaises(InputError) as caught:
            lettering.solid({"text": "漢"})
        self.assertEqual(caught.exception.hint, "Leave it out.")


class OnAScript(unittest.TestCase):
    """`text_on`, the line a script writes on a part with."""

    def test_every_side_and_way(self):
        import build123d as b
        from forma_cad.text import text_on
        part = b.Box(60, 40, 30) - b.Pos(20, 10, 0) * b.Cylinder(3, 90)
        part.label, part.color = "Case", b.Color("red")
        for number, face in enumerate(part.faces().filter_by(b.GeomType.PLANE)):
            for raised in (False, True):
                made = text_on(part, face=face, text="Aft\n12 V", at=(-4, 3), height=5, depth=0.8, raised=raised, font="slab", align="left", turn=20)
                letters = ops.volume(lettering.solid({"text": "Aft\n12 V", "letter_height": 5, "depth": 0.8, "font": "slab"}))
                self.assertAlmostEqual(made.volume, part.volume + (letters if raised else -letters), 2, number)
                self.assertTrue(made.is_valid)
                self.assertEqual((made.label, len(made.solids()), tuple(made.color)), ("Case", 1, tuple(part.color)))

    def test_it_reads_upright(self):
        """The bar of an L is at the bottom left, as somebody sees it who stands in front of that side."""
        import build123d as b
        from forma_cad.text import text_on, way_of
        part = b.Box(60, 40, 30)
        for way, right, up in (((0, -1, 0), (1, 0, 0), (0, 0, 1)), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((0, 1, 0), (-1, 0, 0), (0, 0, 1)),
                               ((-1, 0, 0), (0, -1, 0), (0, 0, 1)), ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (1, 0, 0), (0, -1, 0))):
            face = max(part.faces(), key=lambda one: one.normal_at().dot(b.Vector(*way)))
            letter = text_on(part, face=face, text="L", height=10, depth=1, raised=True) - part
            off = letter.center() - way_of(face).origin
            self.assertLess(off.dot(b.Vector(*right)), -0.3, way)
            self.assertLess(off.dot(b.Vector(*up)), -0.3, way)

    def test_what_it_cannot_do_is_said(self):
        import build123d as b
        from forma_cad.text import text_on
        post = b.Cylinder(10, 20)
        with self.assertRaisesRegex(InputError, "flat face"):
            text_on(post, face=post.faces().filter_by(b.GeomType.CYLINDER)[0], text="A")
        with self.assertRaisesRegex(InputError, "must say something"):
            text_on(post, face=post.faces().sort_by(b.Axis.Z)[-1], text=" \n")


class Mirrored(unittest.TestCase):
    def test_a_mirrored_shape_is_not_inside_out(self):
        """The kernel turned it the right way round by itself since OCCT 8, and GaryCAD turned it once more: added to a body it
        did nothing, and cut out of one it left only itself."""
        for kind, params in (("wedge", {"size": [8, 8, 8]}), ("cone", {"radius1": 3, "radius2": 1, "height": 3})):
            for mirror in ([-1, 1, 1], [1, -1, 1], [-1, -1, -1]):
                size = ops.volume(ops.make_primitive(kind, params))
                self.assertAlmostEqual(ops.volume(ops.transform_shape(ops.make_primitive(kind, params), mirror=mirror)), size, 6)
        added, cut = (build(PLATE, ("wedge", {"size": [8, 8, 8]}, mode, {"pos": [0, 0, high], "mirror": [-1, 1, 1]})) for mode, high in (("add", 7), ("cut", 0)))
        self.assertAlmostEqual(ops.volume(added), 80 * 30 * 6 + 256, 4)
        self.assertAlmostEqual(ops.volume(cut), 80 * 30 * 6 - 156, 4)


    def test_the_faces_of_a_mirrored_body_look_out(self):
        """They looked in, so a hole drilled in one went away from the body, into the air."""
        from forma_cad import bodies
        wedge = "wedge", {"size": [20, 10, 12]}, "add", {}
        for name, shape in {"step": build(wedge, ("mirror", {"origin": [0, 0, 0], "normal": [1, 0, 0], "combine": False}, "add", {})),
                            "place": build(("wedge", {"size": [20, 10, 12]}, "add", {"mirror": [-1, 1, 1]}))}.items():
            net, named = bodies.unpack(bodies.mesh(shape)), {face["id"]: face["normal"] for face in bodies.describe(shape)["faces"]}
            corners = net["positions"][net["index"]]
            drawn = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
            for part in net["header"]["faces"]:
                away = drawn[part["first"]:part["first"] + part["count"]].sum(0)
                self.assertGreater(np.dot(away / np.linalg.norm(away), named[part["id"]]), 0.9999, (name, part["id"]))


class InTheDocument(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = RunningService()
        cls.addClassCleanup(cls.service.stop)

    def op(self, op, args, body=None):
        reply = self.service.post("/forma/document/op", {"project": "letters", "op": op, "args": args, **({"body": body} if body else {})})
        self.assertTrue(reply["ok"], reply)
        return reply

    def test_the_letters_come_from_the_service(self):
        """The studio draws the words while they are typed, with the same letters that are cut."""
        for font in lettering.FONTS:
            status, data = self.service.request("GET", f"/forma/fonts/{font}.ttf", raw=True)
            self.assertEqual((status, data[:4]), (200, b"\0\1\0\0"), font)
        for wrong in ("no", "../plain", "%2e%2e/service", ""):
            self.assertIn(self.service.request("GET", f"/forma/fonts/{wrong}.ttf", raw=True)[0], (400, 404), wrong)

    def test_it_says_what_it_did_and_stays_on_its_face(self):
        made = self.op("body.add", {"name": "Plate", "feature": {"type": "box", "params": {"size": [80, 30, 6]}}})
        body, first = made["bodies"][0]["id"], made["doc"]["bodies"][0]["features"][0]["id"] if "doc" in made else None
        reply = self.op("feature.add", {"type": "text", "mode": "cut", "params": {"text": "GaryCAD"}, "transform": {"pos": [0, 0, 3]}}, body)
        self.assertEqual(reply["step"]["label"], 'Engraved the text "GaryCAD"')
        reply = self.op("feature.add", {"type": "text", "params": {"text": "a longer line of words,\nand one more", "letter_height": 3}, "transform": {"pos": [0, -9, 3]}}, body)
        self.assertEqual(reply["step"]["label"], 'Added the text "a longer line of words, and o…"')
        first = first or self.service.get("/forma/document?project=letters")["doc"]["bodies"][0]["features"][0]["id"]
        reply = self.op("feature.update", {"id": first, "params": {"size": [80, 30, 10]}}, body)
        self.assertEqual(reply["step"]["label"], "Changed box, 2 texts moved with it")
        entry = reply["bodies"][0]["measured"]
        self.assertAlmostEqual(entry["size"][2], 10.6, 4)


if __name__ == "__main__":
    unittest.main()
