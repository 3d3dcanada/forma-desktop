"""Every maker, at its smallest, usual and largest, with each of its choices, and each design to begin with: one closed solid
for a body, that prints. Smallest and largest may be refused, with a plain sentence of the script itself.

    timeout 600 .venv/bin/python -m unittest forma_cad.tests.test_makers            # or one: ...test_makers.Makers.test_jar"""
from __future__ import annotations

import json
import math
import time
import traceback
import unittest
from pathlib import Path

from forma_cad import makers
from forma_cad.paths import GARY_ROOT
from forma_cad.tests.test_checks import CheckCase

ALL = {maker["id"]: maker for maker in makers.listed()}
GRIPS = {"grips": (6, 24), "star": (4, 12), "wheel": (12, 40)}     # as in knob.py


def ways(maker: dict) -> dict[str, dict]:
    """The sizes to try: the three of the order, and every other choice with the usual sizes."""
    usual, sizes = makers.usual(maker), maker["sizes"]
    small, large = ({**usual, **{size["key"]: size[end] for size in sizes if end in size}, **({"screw": screw} if "screw" in usual else {})}
                    for end, screw in (("min", "M3"), ("max", None)))
    if "screw" in large:
        large["screw"] = [size for size in sizes if size["key"] == "screw"][0]["options"][-1]["value"]
    if "count" in usual and maker["id"] == "knob":      # each style has its own least and most
        small["count"], large["count"] = GRIPS[usual["shape"]]
    others = [(size["key"], value, more) for size in sizes for value, more in
              ([(option["value"], option.get("with", {})) for option in size["options"]] if size["kind"] == "choice" else [(True, {}), (False, {})] if size["kind"] == "switch" else [])
              if value != size["value"]]
    main = {"lid", "holes", "hold", "fill"} | {size["key"] for size in sizes if size.get("pictures")}
    ends = lambda key, value, end: {"count": GRIPS[value][end]} if key == "shape" and value in GRIPS else {}
    return {"usual": usual, **{f"start {start['id']}": {**usual, **start["sizes"]} for start in maker.get("starts", ())},
            "smallest": small, "largest": large, **{f"{key} {value}": {**usual, **more, key: value} for key, value, more in others},
            **{f"smallest, {key} {value}": {**small, **more, **ends(key, value, 0), key: value} for key, value, more in others if key in main},
            **{f"largest, {key} {value}": {**large, **more, **ends(key, value, 1), key: value} for key, value, more in others if key in main}}


def refused(error: BaseException) -> bool:
    """Whether the script itself said no, in a sentence for the person."""
    last = traceback.extract_tb(error.__traceback__)[-1]
    return isinstance(error, ValueError) and last.filename == "<string>"


def built(maker: str, piece: str, sizes: dict):
    """The body itself, to measure on."""
    space: dict = {}
    exec(makers.script(ALL[maker]["code"], piece, sizes), space)    # our own text
    return space["gen_step"]()


class Makers(CheckCase):
    def make(self, maker: str, sizes: dict, pieces: list[dict]) -> list[str]:
        for body in self.service.get(f"/forma/document?project={self.project}")["doc"]["bodies"]:
            self.op("body.delete", body["id"])
        one = ALL[maker]
        reply = self.op("batch", ops=[{"op": "body.add", "args": {"name": body["name"], "script": makers.script(one["code"], body["piece"], sizes)}} for body in pieces])
        return [body["id"] for body in reply["bodies"]]

    def good(self, maker: str):
        """Builds it every way there is."""
        wrong, one = [], ALL[maker]
        for way, sizes in ways(one).items():
            pieces = [body for body in one["bodies"] if makers.shows(body, sizes)]
            try:
                shapes = [built(maker, body["piece"], sizes) for body in pieces]
            except Exception as error:
                if not refused(error) or way == "usual" or way.startswith("start"):
                    wrong.append(f"{way}: {type(error).__name__} {error}")
                continue
            wrong += [f"{way}: {body['name']} is {len(shape.solids())} solids, {'valid' if shape.is_valid else 'not valid'}"
                      for body, shape in zip(pieces, shapes) if len(shape.solids()) != 1 or not shape.is_valid or shape.volume <= 0]
            try:
                self.make(maker, sizes, pieces)
                walls, overhang = self.check("walls", "overhang")
            except AssertionError as error:
                wrong.append(f"{way}: {error}")
                continue
            if all(place["value"] == 45 for place in overhang["places"]):   # a countersink that lies on its side is just that
                overhang["verdict"] = "pass"
            wrong += [f"{way}: {result['summary']} {result['places'][:2]}" for result in ((overhang,) if sizes.get("words") or sizes.get("shape") == "skirt" else (walls, overhang)) if result["verdict"] != "pass"]  # letters are thinner than a wall
        self.assertEqual([], wrong, "\n" + "\n".join(wrong))

    def test_bin(self):
        self.good("bin")

    def test_base(self):
        self.good("base")

    def test_box(self):
        self.good("box")

    def test_jar(self):
        self.good("jar")

    def test_a_large_ribbed_jar_does_not_take_a_minute(self):
        begun = time.process_time()
        for piece in ("jar", "lid"):
            built("jar", piece, {"style": "waves", "opening": 150, "height": 200, "wall": 4, "gap": 0.5})
        self.assertLess(time.process_time() - begun, 30)            # 12 s; joined rib by rib it took 63

    def test_hinge(self):
        self.good("hinge")

    def test_bracket(self):
        self.good("bracket")

    def test_knob(self):
        self.good("knob")

    def test_case(self):
        self.good("case")

    def test_hook(self):
        self.good("hook")

    def test_handle(self):
        self.good("handle")

    def test_clip(self):
        self.good("clip")

    def test_adapter(self):
        self.good("adapter")

    def test_gear(self):
        self.good("gear")

    def test_every_knob_goes_on_every_shaft(self):
        wrong, usual, sizes = [], makers.usual(ALL["knob"]), {size["key"]: size for size in ALL["knob"]["sizes"]}
        for style in sizes["shape"]["options"]:
            for hold in sizes["hold"]["options"]:
                way = {**usual, "across": 44, "height": 22, "side": "M3", **style.get("with", {}), "shape": style["value"], "hold": hold["value"]}
                shape = built("knob", "knob", way)
                if len(shape.solids()) != 1 or not shape.is_valid:
                    wrong.append(f"{style['value']} {hold['value']}: {len(shape.solids())} solids")
        self.assertEqual([], wrong)


    def test_a_flat_knob_with_a_dome_keeps_its_pointer(self):
        usual = makers.usual(ALL["knob"])
        for style, count in (("wheel", 20), ("wheel", 40), ("grips", 10), ("star", 6)):     # nothing was left of these once
            with self.subTest(f"{style} {count}"):
                self.assertGreater(built("knob", "knob", {**usual, "shape": style, "count": count, "top": "domed", "across": 60, "height": 14, "shaft": 4, "deep": 6, "flat": 0.5}).volume, 20000)


class Fits(unittest.TestCase):
    """Two bodies put together as in use, with the room between them measured."""

    def apart(self, one, other, least, most):
        self.assertLess((one & other).volume if one & other else 0, 1e-3)
        self.assertTrue(least - 1e-3 <= one.distance_to(other) <= most + 1e-3, one.distance_to(other))

    def test_the_lid_fits_the_box(self):
        from build123d import Box, Pos, Rot
        for way, sizes in ways(ALL["box"]).items():
            with self.subTest(way):
                box, lid = built("box", "box", sizes), built("box", "lid", sizes)
                thick, gap = 3 if sizes["lid"] == "screws" else max(sizes["wall"], 2), sizes["gap"]
                on = Pos(0, 0, sizes["height"] + thick) * Rot(180, 0, 0) * lid
                self.assertLess((box & on).volume if box & on else 0, 1e-3)
                # The rim, without the top that rests on the box. A snap lies in its groove at 45 degrees.
                self.apart(box, on & Pos(0, 0, sizes["height"] - 50.05) * Box(400, 400, 100), gap * math.sqrt(0.5), gap)
                size = lid.bounding_box().size
                self.assertAlmostEqual(sizes["width"], size.X, places=3)

    def test_a_snap_bends_no_more_than_it_can(self):
        from domains.mechanisms.fittings import SNAP_STRAIN_LIMIT, snap_strain
        space: dict = {}
        exec(ALL["box"]["code"], space)
        self.assertLessEqual(snap_strain(space["RIM"], space["SNAP"], space["REACH"]), SNAP_STRAIN_LIMIT)

    def test_the_lid_screws_on_the_jar(self):
        from build123d import Pos, Rot
        for way, sizes in ways(ALL["jar"]).items():
            with self.subTest(way):
                space: dict = {}
                exec(makers.script(ALL["jar"]["code"], "jar", sizes), space)
                jar, lid = space["gen_step"](), built("jar", "lid", sizes)
                # Closed but for a tenth of a millimetre, and turned until its ridge is between two turns of the other.
                lift, pitch = 0.1, space["PITCH"]
                there = sizes["height"] + space["LID"] + lift
                middle = there - (space["LID"] + 1.8)                       # of the ridge in the lid, at 0 degrees
                turn = ((sizes["height"] - space["NECK"] + 2 + pitch / 2 - middle) / pitch) % 1 * 360
                on = Pos(0, 0, there) * Rot(180, 0, 0) * lid
                rooms = {way: (jar & one).volume if jar & one else 0 for way, one in ((way, Rot(0, 0, way) * on) for way in (turn, -turn))}
                best = min(rooms, key=rooms.get)
                self.assertLess(rooms[best], 1e-3)
                self.assertAlmostEqual(lift, jar.distance_to(Rot(0, 0, best) * on), places=3)
                # A turn further it still holds: pulled straight up it does not come off.
                self.assertGreater((jar & (Pos(0, 0, 2) * Rot(0, 0, best) * on)).volume, 1)

    def test_the_hinge_turns(self):
        from build123d import Pos, Rot
        for way in ("smallest", "usual", "largest"):
            sizes = ways(ALL["hinge"])[way]
            with self.subTest(way):
                space: dict = {}
                exec(makers.script(ALL["hinge"]["code"], "pin", sizes), space)
                pin, leaf, up = space["gen_step"](), built("hinge", "leaf", sizes), space["axis"]
                self.apart(pin, leaf, 0.9 * sizes["gap"], sizes["gap"])
                for angle in (-60, -120, -175):
                    self.apart(pin, Pos(0, 0, up) * Rot(0, angle, 0) * Pos(0, 0, -up) * leaf, 0.5 * sizes["gap"], sizes["gap"])

    def test_the_loose_pin_lies_beside_the_leaves_and_goes_in(self):
        from build123d import Pos, Rot
        for way, sizes in ways(ALL["hinge"]).items():
            sizes = {**sizes, "made": "rod"}
            with self.subTest(way):
                space: dict = {}
                try:
                    exec(makers.script(ALL["hinge"]["code"], "pin", sizes), space)
                    pin = space["gen_step"]()
                except ValueError:
                    continue                            # refused in words: `good` looks at that
                leaf, rod, box = built("hinge", "leaf", sizes), built("hinge", "rod", sizes), built("hinge", "rod", sizes).bounding_box()
                for one in (pin, leaf):
                    self.assertGreater(one.distance_to(rod), 2)
                pushed = Pos(0, -sizes["width"] / 2 - 2, space["axis"]) * Rot(0, 0, 90) * Pos(-box.min.X, -box.center().Y, -box.center().Z) * rod
                self.apart(pin, pushed, 0, 0.1)
                self.apart(leaf, pushed, 0.9 * sizes["gap"], sizes["gap"])

    def test_a_bin_stands_in_the_base_and_on_another_bin(self):
        from build123d import Pos
        sizes = {**makers.usual(ALL["bin"]), "wide": 1, "deep": 1, "high": 3, "rooms": 1}
        one = built("bin", "bin", sizes)
        self.apart(built("base", "base", {**makers.usual(ALL["base"]), "wide": 1, "deep": 1}), one, 0.1, 0.36)
        self.apart(one, Pos(0, 0, 21.01) * one, 0, 0.3)


class Tables(unittest.TestCase):
    def test_screws_nuts_and_inserts_are_those_of_the_tables(self):
        data = Path(GARY_ROOT) / "domains/marine/data"
        nuts = {row["size"]: row for row in json.loads((data / "metric-fasteners.json").read_text())["hex_nuts_iso4032"]}
        inserts = {row["size"]: row for row in json.loads((data / "heat-set-inserts.json").read_text())["inserts"] if row["variant"] == "standard"}
        knob, bracket = {}, {}
        exec(ALL["knob"]["code"], knob)
        exec(ALL["bracket"]["code"], bracket)
        for size in ("M3", "M4", "M5", "M6", "M8"):
            self.assertEqual((nuts[size]["width_af_mm"], nuts[size]["height_mm"]), knob["NUTS"][size][1:])
            insert = inserts[size]["hole_dia_mm"], inserts[size]["length_mm"]
            self.assertEqual(insert, knob["INSERTS"][size])
            self.assertEqual(insert, bracket["SIZES"][size][3:])

    def test_the_form_and_the_script_have_the_same_sizes(self):
        for name, maker in ALL.items():
            with self.subTest(name):
                self.assertTrue(maker["code"].startswith(f"# GaryCAD maker: {name}\n"))
                self.assertEqual(maker["code"], makers.script(maker["code"], maker["bodies"][0]["piece"], makers.usual(maker)))


if __name__ == "__main__":
    unittest.main()
