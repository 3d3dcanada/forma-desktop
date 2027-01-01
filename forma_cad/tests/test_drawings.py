"""Drawings: every size on the sheet, once and readable, and over a real service the files and the picture."""
from __future__ import annotations

import contextlib
import io
import math
import os
import random
import tempfile
import time
import unittest
from unittest import mock
from urllib.parse import urlencode

import ezdxf
import numpy as np
from build123d import (Align, Axis, Box, BuildPart, BuildSketch, Compound, Cone, CounterBoreHole, Cylinder, GeomType, GridLocations, Hole,
                       Location, Locations, Mode, Plane, Pos, Rot, SlotOverall, chamfer, export_step, extrude, fillet, offset)
from PIL import Image

from forma_cad import geometry, ops, sheet_picture, sheets
from forma_cad.errors import InputError
from forma_cad.tests.running_service import RunningService
from overlay.blueprint.scripts.blueprint import __main__ as blueprint, features, kept, section
from overlay.blueprint.scripts.blueprint.features import number
from overlay.blueprint.scripts.blueprint.projection import edge_points, project_view
from overlay.blueprint.scripts.blueprint.sheet import BLOCK_H, BLOCK_W, BORDER


def bracket():
    with BuildPart() as made:
        Box(120, 80, 8)
        with Locations((0, -36, 24)):
            Box(120, 8, 40)
        with Locations((0, 0, 4)), GridLocations(100, 40, 2, 2):
            CounterBoreHole(2.7, 4.75, 3)
        with Locations((0, 5, 4)):
            Hole(12.5, 8)
        with BuildSketch(Plane.XZ.offset(40)), Locations((-35, 24), (35, 24)):
            SlotOverall(24, 8)
        extrude(amount=-20, mode=Mode.SUBTRACT)
        fillet(made.edges().filter_by(Axis.Z).group_by(Axis.Y)[-1], 10)
    return made.part


def curved():
    with BuildPart() as made:
        Cylinder(60, 60)
        Cylinder(54, 60, mode=Mode.SUBTRACT)
        with Locations(Location((0, -60, -18), (90, 0, 0)), Location((0, -60, 18), (90, 0, 0))):
            Hole(8, 30)
        chamfer(made.edges().filter_by(lambda edge: edge.geom_type in (GeomType.BSPLINE, GeomType.OTHER)), 1)
    return made.part


def shaft():
    with BuildPart() as made:
        Cylinder(15, 30)
        with Locations((0, 0, 25)):
            Cylinder(10, 20)
        with Locations((0, 0, 45)):
            Cylinder(6, 20)
        chamfer(made.edges().filter_by(GeomType.CIRCLE).group_by(Axis.Z)[-1], 1)
        with Locations((0, 0, -15)):
            Hole(4, 25)
    return made.part


def enclosure():
    with BuildPart() as made:
        Box(100, 60, 30)
        fillet(made.edges().filter_by(Axis.Z), 6)
        offset(amount=-2, openings=made.faces().sort_by(Axis.Z)[-1])
        with Locations((0, 0, -13)), GridLocations(84, 44, 2, 2):
            Cylinder(3.5, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations((0, 0, 7)), GridLocations(84, 44, 2, 2):
            Hole(1.25, 12)
    return made.part


class Sheets(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def draw(self, part, *more, name="part"):
        """The sheet as drawn, and its DXF read back."""
        step, dxf = (os.path.join(self.folder, f"{name}.{kind}") for kind in ("step", "dxf"))
        export_step(part, step)
        kept = []
        real = blueprint.draw

        def keep(*given):
            kept.append(real(*given))
        blueprint.draw = keep
        self.addCleanup(setattr, blueprint, "draw", real)
        with contextlib.redirect_stdout(io.StringIO()):
            blueprint.main([step, "-o", dxf, *more])
        blueprint.draw = real
        return kept[0], ezdxf.readfile(dxf).modelspace()

    def refuse(self, part, *more) -> str:
        said = io.StringIO()
        with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(said):
            self.draw(part, *more)
        self.assertNotEqual(0, stopped.exception.code)
        self.assertEqual(["part.step"], os.listdir(self.folder))
        return said.getvalue().splitlines()[-1]

    def sizes(self, space) -> list[str]:
        return sorted((size.dxf.text for size in space.query("DIMENSION")), key=lambda text: (len(text), text))

    def notes(self, space) -> list[str]:
        """The words at the end of the pointing lines."""
        return sorted(text.dxf.text for text in space.query('TEXT[layer=="DIMENSION"]'))

    def scale(self, sheet) -> float:
        paper, part = next(text for text, _ in sheet.words if ":" in text and text.replace(":", "").replace(".", "").isdigit()).split(":")
        return float(paper) / float(part)

    def assert_readable(self, sheet, space):
        """No text on another, none off the sheet or in the title block, and every distance as long as it says."""
        inside = [(BORDER, sheet.width - BORDER), (BORDER, sheet.height - BORDER)]
        for i, (text, (x0, y0, x1, y1)) in enumerate(sheet.words):
            self.assertTrue(inside[0][0] <= x0 and x1 <= inside[0][1] and inside[1][0] <= y0 and y1 <= inside[1][1], f"{text} is off the sheet")
            for other, (u0, v0, u1, v1) in sheet.words[i + 1:]:
                self.assertFalse(x0 < u1 - 0.1 and u0 < x1 - 0.1 and y0 < v1 - 0.1 and v0 < y1 - 0.1, f"{text} on {other}")
        scale = self.scale(sheet)
        for size in space.query("DIMENSION"):
            if size.dxf.dimtype & 7 == 0:
                a, b = size.dxf.defpoint2, size.dxf.defpoint3
                long = abs(a.y - b.y) if size.dxf.angle == 90 else abs(a.x - b.x)
                self.assertAlmostEqual(float(size.dxf.text.replace("%%c", "")), long / scale, delta=2e-3)

    def test_the_paper_and_the_dxf_are_the_same_drawing(self):
        from forma_mcp.pdf import write_pdf
        sheet, _ = self.draw(bracket(), "--pdf")
        pdf, again = os.path.join(self.folder, "part.pdf"), os.path.join(self.folder, "again.pdf")
        write_pdf(os.path.join(self.folder, "part.dxf"), again, sheet.width, sheet.height)
        with open(pdf, "rb") as one, open(again, "rb") as other:
            self.assertEqual(one.read(), other.read())

    def test_views_that_were_kept_give_the_same_sheet(self):
        def texts(*more):
            _, space = self.draw(curved(), "--section", "x=1", *more)
            return [(one.dxftype(), one.dxf.layer, [tuple(round(value, 5) for value in point) for point in one.get_points("xy")] if one.dxftype() == "LWPOLYLINE" else
                     str({key: value for key, value in one.dxfattribs().items() if key not in ("handle", "owner", "geometry", "dimstyle")})) for one in space]
        keep = os.path.join(self.folder, "views")
        fresh, first = texts(), texts("--keep", keep)
        self.assertEqual(["front.view", "iso.view", "right.view", "section-x-1.0.view", "top.view"], sorted(os.listdir(keep)))
        with mock.patch.object(kept, "project_view", side_effect=AssertionError("a second look")):
            second = texts("--keep", keep)
        self.assertEqual(fresh, first)
        self.assertEqual(fresh, second)
        with open(os.path.join(keep, "top.view"), "r+b") as f:
            f.truncate(500)
        self.assertEqual(fresh, texts("--keep", keep))

    def test_a_bevelled_hole_in_a_round_wall_does_not_take_long(self):
        """The kernel's curves there have 132 control points, and two that cover each other in a view took it seconds."""
        part = curved()
        started = time.monotonic()
        views = {name: project_view(part, name) for name in ("front", "top", "right")}
        self.assertLess(time.monotonic() - started, 6)                 # 1.6 s alone, 8 s with the heavy curves
        for name, reach in (("front", (60, 30)), ("top", (60, 60)), ("right", (60, 30))):
            for value, wanted in zip(views[name].bbox_2d, (-reach[0], -reach[1], *reach)):
                self.assertAlmostEqual(wanted, value, delta=2e-3)

    def test_a_bracket_can_be_made_from_its_sheet(self):
        sheet, space = self.draw(bracket())
        self.assert_readable(sheet, space)
        self.assertEqual(["8", "8", "10", "15", "20", "25", "25", "28", "48", "50", "50", "70", "80", "120"], self.sizes(space))
        self.assertEqual(["%%c25 THRU", "2X R10", "2X SLOT 24 X 8 THRU", "4X %%c5.4 THRU", "CBORE %%c9.5 X 3 DEEP"], self.notes(space))

    def test_a_shaft_has_its_diameters_lengths_and_bore(self):
        sheet, space = self.draw(shaft())
        self.assert_readable(sheet, space)
        self.assertEqual(["20", "30", "70", "%%c30"], self.sizes(space))
        self.assertEqual(["%%c12", "%%c20", "%%c8 X 25 DEEP FAR SIDE", "1 X 45%%d"], self.notes(space))

    def test_close_places_are_given_from_one_edge(self):
        sheet, space = self.draw(enclosure())
        self.assert_readable(sheet, space)
        self.assertEqual(sorted(["0", "2", "8", "92", "98", "100", "0", "2", "8", "52", "58", "60", "2", "20", "30"], key=lambda t: (len(t), t)),
                         self.sizes(space))
        self.assertEqual(["4X %%c2.5 X 12 DEEP", "4X %%c7", "4X R4", "4X R6"], self.notes(space))

    def test_any_plate_is_readable_and_has_every_hole_once(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                dice = random.Random(seed)
                size = [dice.choice((40, 90, 160)), dice.choice((30, 60, 110)), dice.choice((4, 10, 25))]
                part, holes = Box(*size), {}
                for x in dice.sample(range(-size[0] // 2 + 8, size[0] // 2 - 7, 9), 3):
                    y, radius = dice.randrange(-size[1] // 2 + 7, size[1] // 2 - 6), dice.choice((1.5, 2, 2.6))
                    part -= Pos(x, y, 0) * Cylinder(radius, 99)
                    holes[f"%%c{ops_number(2 * radius)} THRU"] = holes.get(f"%%c{ops_number(2 * radius)} THRU", 0) + 1
                sheet, space = self.draw(part, "--sheet", dice.choice(("A4", "A3")))
                self.assert_readable(sheet, space)
                self.assertEqual(sorted(f"{count}X {words}" if count > 1 else words for words, count in holes.items()), self.notes(space))

    def test_circles_are_circles_and_views_line_up(self):
        part = Box(40, 30, 6) - Pos(8, 4, 0) * Cylinder(3, 10)
        _, space = self.draw(part, "--views", "front,top,bottom", "--sheet", "A2")
        circles = [circle for circle in space.query("CIRCLE") if circle.dxf.layer == "OUTLINE"]
        self.assertEqual(2, len(circles))
        above, under = sorted((circle.dxf.center for circle in circles), key=lambda at: -at.y)
        self.assertAlmostEqual(above.x, under.x, places=6)                   # X runs the same way in both
        self.assertEqual(1, len({round(circle.dxf.radius, 6) for circle in circles}))

    def test_a_section_shows_the_cut_faces_at_their_size(self):
        """The hatched area over the square of the scale is what the plane really cuts."""
        sheet, space = self.draw(enclosure(), "--section", "x=42")
        self.assert_readable(sheet, space)
        texts = [text.dxf.text for text in space.query("TEXT")]
        self.assertIn("SECTION A-A", texts)
        self.assertEqual(3, texts.count("A"))            # at both ends of the line, and the revision
        cut = sum(abs(ring_area(path.vertices)) * (1 if path.path_type_flags & 1 else -1)
                  for hatch in space.query("HATCH") if hatch.dxf.layer == "HATCH" for path in hatch.paths.paths)
        walls = 2 * 2 * 28 + 60 * 2                      # two walls and the floor
        pins = 2 * (7 * 20 - 2.5 * 12)
        self.assertAlmostEqual(walls + pins, cut / self.scale(sheet) ** 2, delta=0.05)

    def test_nothing_shows_through_a_cut_face(self):
        """The kernel calls a piece of a rounded edge behind the cut visible."""
        shell = Pos(0, -120, 0) * Box(125, 60, 125) & (Cylinder(124.647, 200) - Cylinder(117.647, 200))
        shell -= Pos(0, -120, 0) * Rot(90, 0, 0) * Cylinder(12.5, 60)
        shell = fillet([edge for edge in shell.edges() if edge.bounding_box().size.Z < 26 and edge.bounding_box().size.Z > 24], 1.5)
        view, faces = section.cut(Compound([shell.solid()]), "z", 45.5)
        middle = -(math.sqrt(117.647 ** 2 - 62.5 ** 2) + 124.647) / 2
        for edge in view.visible + view.smooth:          # all else is under the cut
            x, y = edge_points(edge, 2)[1]
            off = min(abs(abs(x) - 62.5), *(abs(math.hypot(x, y + middle) - radius) for radius in (117.647, 124.647)))
            self.assertLess(off, 0.01, (x, y))

    def test_a_slanted_hole_has_its_size_depth_and_tilt(self):
        """In a curved cover, as on a mast: the holes stand square to the curve, two to each side."""
        shell = Cylinder(105, 60) - Cylinder(95, 80)
        shell &= Pos(0, -100, 0) * Box(120, 60, 60)
        for side in (-1, 1):
            for z in (-15, 15):
                x = side * 40
                at = Plane((x, -math.sqrt(105 ** 2 - x ** 2), z), x_dir=(0, 0, 1), z_dir=(x, -math.sqrt(105 ** 2 - x ** 2), 0))
                if z > 0:
                    shell -= at * Pos(0, 0, -5) * Cylinder(3, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
                else:
                    shell -= at * Cylinder(2, 40)
                    shell -= at * Pos(0, 0, -1.5) * Cone(0, 6, 6)          # 90 degrees, 9 wide at the face
                    shell -= at * Pos(0, 0, -10) * (Cylinder(6, 2) - Cylinder(4, 2))
        sheet, space = self.draw(shell)
        self.assert_readable(sheet, space)
        notes = self.notes(space)
        self.assertEqual(["2X %%c4 THRU TILTED 22.39%%d", "2X %%c6 X 5 DEEP TILTED 22.39%%d", "2X GROOVE %%c8 TO %%c12 X 1 DEEP FAR SIDE TILTED 22.39%%d",
                          "CSK %%c9 X 90%%d", "R105", "R95"], notes)
        self.assertEqual(["15", "20", "30", "60", "80", "120", "31.345"], self.sizes(space))

    def test_a_slanted_countersink_is_measured_on_its_axis(self):
        """In a flat face its rim is a long oval: at 29 degrees it reaches out 21 mm where the sink is 9 wide."""
        hole = Plane((0, 0, 5), z_dir=(math.sin(math.radians(29)), 0, math.cos(math.radians(29))))
        plate = Box(80, 80, 10) - hole * Cylinder(2, 60) - hole * Pos(0, 0, -4.5) * Cone(0, 34.5, 34.5, align=(Align.CENTER, Align.CENTER, Align.MIN))
        _, space = self.draw(plate)
        self.assertEqual(["%%c4 THRU TILTED 29%%d", "CSK %%c9 X 90%%d"], self.notes(space))

    def test_a_sink_on_one_side_of_a_slanted_hole_is_not_left_out(self):
        """The drill comes out of the face beside its sink, so both begin at the same height."""
        up = (Align.CENTER, Align.CENTER, Align.MIN)
        for turn in range(0, 360, 30):
            for side in (1, -1):
                lean, way = math.radians(30), math.radians(turn + 10)
                hole = Plane((0, side * 90, 0), z_dir=(math.sin(lean) * math.cos(way), side * math.cos(lean), math.sin(lean) * math.sin(way)))
                shell = (Cylinder(90, 80) - Cylinder(76, 90)) & Pos(0, side * 80, 0) * Box(80, 60, 80)
                shell = shell - hole * Pos(0, 0, -24) * Cylinder(2.8, 60, align=up) - hole * Pos(0, 0, -4.4) * Cone(0, 34.4, 34.4, align=up)
                (one,) = features.read(shell.solid().wrapped).slanted
                with self.subTest(turn=turn, side=side):
                    self.assertEqual(["%%c5.6 THRU", "CSK %%c8.8 X 90%%d"], one.thing.words(one.way[1] * side > 0))

    def test_a_groove_around_a_hole_is_a_groove(self):
        plate = Box(60, 60, 10) - Cylinder(5, 20) - Pos(0, 0, 4) * (Cylinder(12, 2) - Cylinder(10, 2))
        sheet, space = self.draw(plate)
        self.assert_readable(sheet, space)
        self.assertEqual(["%%c10 THRU", "GROOVE %%c20 TO %%c24 X 2 DEEP"], self.notes(space))
        self.assertEqual(["10", "30", "30", "60", "60"], self.sizes(space))

    def test_each_part_has_a_number_of_its_own(self):
        numbers = set()
        for name in ("junction_box", "junction_box_cover", "junction_box_gasket"):
            sheet, _ = self.draw(Box(20, 20, 5), "--revision", "B", name=name)
            words = [text for text, _ in sheet.words]
            self.assertIn("B", words)
            numbers.add(next(text for text in words if text.startswith("DWG-")))
        self.assertEqual({"DWG-3D3D-JUNCTION_BOX", "DWG-3D3D-JUNCTION_BOX_COVER", "DWG-3D3D-JUNCTION_BOX_GASKET"}, numbers)

    def test_what_cannot_be_drawn_writes_nothing(self):
        self.assertIn("Unknown drawing view 'diagonal'", self.refuse(Box(1, 2, 3), "--views", "diagonal"))
        self.assertIn("such as z=10", self.refuse(Box(1, 2, 3), "--section", "10"))
        self.assertIn("goes from 0 to 30", self.refuse(Pos(0, 0, 15) * Box(10, 10, 30), "--section", "z=31"))
        self.assertIn("No standard scale fits", self.refuse(Box(1, 2, 3e6)))

    def test_an_assembly_gets_the_size_of_the_whole(self):
        sheet, space = self.draw(Compound(children=[Box(40, 30, 6), Pos(0, 0, 8) * Cylinder(5, 10)]))
        self.assert_readable(sheet, space)
        self.assertEqual(["16", "30", "40"], self.sizes(space))
        self.assertTrue(any(text.startswith("2 PARTS.") for text, _ in sheet.words))

    def test_a_long_title_stays_in_its_cell(self):
        long = "A LONG MANUFACTURING TITLE " * 12
        sheet, space = self.draw(Box(40, 30, 6), "--title", long, "--material", long, "--tolerance", long, "--dwg-number", long)
        self.assert_readable(sheet, space)
        self.assertGreaterEqual(min(text.dxf.height for text in space.query("TEXT")), 1.6)
        for _, (x0, y0, x1, _) in sheet.words:
            if y0 < BORDER + BLOCK_H and x0 > sheet.width - BORDER - BLOCK_W:
                self.assertLess(x1, sheet.width - BORDER)

    def test_a_print_can_be_measured(self):
        import pymupdf
        self.draw(Box(100, 40, 10), "--pdf", "--views", "top")
        with pymupdf.open(os.path.join(self.folder, "part.pdf")) as pdf:
            lines = [points for drawing in pdf[0].get_drawings() for kind, *points in drawing["items"] if kind == "l"]
        widths = [abs(a.x - b.x) * 25.4 / 72 for a, b, *_ in lines if abs(a.y - b.y) < 0.01]
        self.assertTrue(any(abs(width - 200) < 0.02 for width in widths), sorted(widths)[-5:])       # 100 mm at 2:1


def ring_area(points) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1])) / 2


def ops_number(value: float) -> str:
    return f"{value:g}"


class Drawn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # An empty folder in place of PATH: the picture may need no program that a computer can lack.
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.service = RunningService(PATH=folder.name)
        cls.addClassCleanup(cls.service.stop)

    def draw(self, shape, project, **more):
        folder = os.path.join(self.service.data, "projects", project, "STEP")
        os.makedirs(folder, exist_ok=True)
        geometry.write_shape(shape, os.path.join(folder, f"{project}.step"))
        query = "".join(f"&{key}={value}" for key, value in more.items())
        reply = self.service.get(f"/forma/blueprint?project={project}{query}")
        self.assertTrue(reply["ok"], reply)
        return reply

    def picture(self, reply) -> np.ndarray:
        status, data = self.service.request("GET", reply["previewUrl"], raw=True)
        self.assertEqual(200, status)
        return np.asarray(Image.open(io.BytesIO(data)).convert("L"))

    def test_the_picture_is_the_page_and_follows_it(self):
        first = self.picture(self.draw(ops.make_primitive("box", {"size": [80, 50, 12]}), "plate"))
        self.assertEqual((1754, 2480), first.shape)          # A3 at 150 dots an inch
        self.assertEqual(255, first[5, 5])
        self.assertLess(first.min(), 10)
        self.assertGreater((first < 128).mean(), 0.003)
        started = time.monotonic()
        again = self.picture(self.draw(ops.make_primitive("box", {"size": [40, 50, 12]}), "plate"))
        self.assertLess(time.monotonic() - started, 2)       # a Python of its own took four seconds
        self.assertFalse(np.array_equal(first, again))

    def test_what_cannot_be_drawn_is_refused_in_one_sentence(self):
        self.draw(ops.make_primitive("box", {"size": [80, 50, 12]}), "refused", title="-5%20degrees")
        for query, word in (("section=z=99", "z=99"), ("section=up", "up"), ("sheet=A9", "A9"), ("views=inside", "inside")):
            status, reply = self.service.request("GET", f"/forma/blueprint?project=refused&{query}")
            self.assertEqual((400, False), (status, reply["ok"]), reply)
            self.assertIn(word, reply["error"])
            self.assertNotIn("usage", reply["error"])
            self.assertLess(len(reply["error"]), 200)


class OfAProject(unittest.TestCase):
    """The sheets of a document: some of its bodies together, one by itself, or a set with one sheet for each."""
    @classmethod
    def setUpClass(cls):
        cls.service = RunningService()
        cls.addClassCleanup(cls.service.stop)

    def op(self, op, body=None, **args):
        reply = self.service.post("/forma/document/op", {"project": self.project, "op": op, **({"body": body} if body else {}), "args": args})
        self.assertTrue(reply["ok"], reply)
        return reply

    def start(self, name):
        self.project = name
        self.assertTrue(self.service.post("/forma/document/manage", {"do": "create", "name": name})["ok"])

    def add(self, size, at=(0, 0, 0), rot=(0, 0, 0), name=None):
        return self.op("body.add", feature={"type": "box", "params": {"size": size}}, transform={"pos": at, "rot": rot}, name=name)["changed"][0]

    def draw(self, **query):
        status, reply = self.service.request("GET", f"/forma/blueprint?{urlencode({'project': self.project, 'name': 'drawing', **query})}")
        return reply if status == 200 else (status, reply)

    def read(self, reply):
        """(the numbers of its sizes, all other words) of a sheet's DXF."""
        status, data = self.service.request("GET", reply["dxfUrl"], raw=True)
        self.assertEqual(200, status)
        space = ezdxf.read(io.StringIO(data.decode())).modelspace()
        return sorted(float(size.dxf.text) for size in space.query("DIMENSION")), [text.dxf.text for text in space.query("TEXT")]

    def pages(self, reply):
        import pymupdf
        status, data = self.service.request("GET", reply["pdfUrl"], raw=True)
        self.assertEqual(200, status)
        return [page.rect for page in pymupdf.open(stream=data, filetype="pdf")]

    def test_a_note_stands_on_the_sheet_and_not_in_the_part(self):
        self.start("noted")
        plate = self.add([80, 50, 10], (100, 0, 0), name="Plate")
        self.op("body.update", plate, notes=[{"points": [[20, 10, 5]], "out": [0, 0, 1], "text": "Keep this side flat"}, {"points": [[0, 0, -5]], "out": [0, 0, -1], "text": "Glue here"},
                                              {"points": [[-10, -25, 0], [0, -25, 3], [10, -25, 0]], "out": [0, -1, 0]}])
        reply = self.draw(bodies=plate, views="front,top")
        space = ezdxf.read(io.StringIO(self.service.request("GET", reply["dxfUrl"], raw=True)[1].decode())).modelspace()
        words = [text.dxf.text for text in space.query("TEXT")]
        self.assertIn("Keep this side flat", words)
        self.assertIn("NOTE ON THE BOTTOM: Glue here", words)
        [line] = [one for one in space.query("LWPOLYLINE") if one.dxf.layer == "DIMENSION"]
        (a, _), (b, high), (c, low) = ((x, y) for x, y, *_ in line.get_points())
        self.assertAlmostEqual(b - a, c - b, 6)
        self.assertAlmostEqual((c - a) / 20, (high - low) / 3, 6)
        self.assertEqual([80, 50, 10], reply["measured"]["size"])
        two = self.draw(bodies=f"{plate},{self.add([10, 10, 10], name='Knob')}")
        self.assertIn("Keep this side flat", self.read(two)[1])

    def test_one_body_of_several_gets_its_sizes(self):
        self.start("two")
        box, lid = self.add([80, 55, 32], name="Box"), self.add([80, 55, 8], (0, 0, 32), name="Lid")
        sizes, words = self.read(self.draw(bodies=f"{box},{lid}"))
        self.assertIn("2 PARTS. THE SIZES OF EACH BELONG ON A SHEET OF ITS OWN.", words)
        reply = self.draw(bodies=lid)
        sizes, words = self.read(reply)
        self.assertEqual([8, 55, 80], sizes)
        self.assertEqual([80, 55, 8], reply["measured"]["size"])
        self.assertIn("Lid", words)
        self.assertIn("DWG-3D3D-TWO-2", words)

    def test_a_hidden_body_stays_out(self):
        self.start("hidden")
        self.add([80, 55, 32])
        self.op("body.update", self.add([200, 200, 8], (0, 0, 32)), visible=False)
        self.assertEqual([32, 55, 80], self.read(self.draw(bodies="shown"))[0])

    def test_a_body_that_leans_in_the_project_stands_straight_on_its_sheet(self):
        self.start("leaning")
        body = self.add([60, 40, 10], (5, 6, 7), (0, 30, 20))
        self.assertEqual([10, 40, 60], self.read(self.draw(bodies=body))[0])
        self.op("body.update", body, transform={"pos": [0, 0, 0], "rot": [90, 0, 0]})
        self.assertEqual([60, 10, 40], self.draw(bodies=body)["measured"]["size"])

    def test_a_section_goes_through_the_middle_unless_a_place_is_given(self):
        self.start("cut")
        body = self.add([80, 55, 32], (100, 0, 0))
        self.assertEqual({"axis": "x", "at": 100, "from": 60, "to": 140}, self.draw(bodies=body, section="x")["section"])
        reply = self.draw(bodies=body, section="z=5")
        self.assertEqual({"axis": "z", "at": 5}, {key: reply["section"][key] for key in ("axis", "at")})
        self.assertIn("SECTION A-A", " ".join(self.read(reply)[1]))
        self.assertIsNone(self.draw(bodies=body)["section"])

    def test_what_the_title_block_says(self):
        self.start("titled")
        words = self.read(self.draw(bodies=self.add([80, 55, 32]), revision="C", by="A. Person", title="Base & plate"))[1]
        for word in ("C", "A. Person", "Base & plate"):
            self.assertIn(word, words)

    def test_a_set_has_a_sheet_for_each_part_once(self):
        self.start("set")
        self.add([80, 55, 32], name="Box")
        foot = self.add([10, 10, 5], (0, 0, -5), name="Foot")
        self.op("body.duplicate", foot)
        self.op("body.update", self.add([5, 5, 5], name="Tool"), visible=False)
        reply = self.draw(each=1, sheet="A4", title="Case")
        self.assertEqual([("Case", 3), ("Box", 1), ("Foot", 2)], [(sheet["title"], sheet["pieces"]) for sheet in reply["sheets"]])
        words = self.read(reply)[1]
        self.assertIn("SHEET 2: Box", words)
        self.assertIn("SHEET 3: Foot, 2 PIECES", words)
        self.assertIn("1/3 A4", words)
        self.assertEqual([(842, 595)] * 3, [(round(page.width), round(page.height)) for page in self.pages(reply)])
        status, picture = self.service.request("GET", reply["previewUrl"], raw=True)
        self.assertEqual((1240, 1754), np.asarray(Image.open(io.BytesIO(picture))).shape[:2])

    def test_what_is_asked_wrongly_is_refused(self):
        self.start("wrong")
        status, reply = self.draw(bodies="shown")
        self.assertEqual((404, "not_found"), (status, reply["kind"]), reply)
        body = self.add([80, 55, 32])
        for query, word in (({"bodies": "b9"}, "b9"), ({"bodies": body, "section": "x=500"}, "500"), ({"bodies": body, "section": "w"}, "w"),
                            ({"bodies": body, "revision": "LONGER THAN IT CAN BE"}, "revision")):
            status, reply = self.draw(**query)
            self.assertEqual((400, "bad_input"), (status, reply["kind"]), reply)
            self.assertIn(word, reply["error"])


class DrawnAgain(unittest.TestCase):
    def test_a_sheet_drawn_again_while_its_picture_is_painted(self):
        with tempfile.TemporaryDirectory() as folder:
            step, dxf, pdf = (os.path.join(folder, f"part.{kind}") for kind in ("step", "dxf", "pdf"))
            geometry.write_shape(ops.make_primitive("box", {"size": [80, 50, 12]}), step)

            def drawn(size):
                with contextlib.redirect_stdout(io.StringIO()):
                    blueprint.main([step, "-o", dxf, "--pdf", "--sheet", size])

            def paint(source, picture):
                real(source, picture)
                drawn("A4")

            drawn("A3")
            real, pages = sheet_picture.draw, []
            with mock.patch.object(sheet_picture, "draw", paint):
                pages.append(Image.open(io.BytesIO(sheets.picture(pdf))).size)
            for _ in range(2):
                pages.append(Image.open(io.BytesIO(sheets.picture(pdf))).size)
            self.assertEqual([(2480, 1754), (1754, 1240), (1754, 1240)], pages)
            self.assertEqual(["part.dxf", "part.pdf", "part.step", "part_preview.png"], sorted(os.listdir(folder)))


class Painted(unittest.TestCase):
    """What the painter makes of the marks that forma_mcp/pdf.py writes. One dot is 0.1 mm here."""
    def paint(self, marks: str) -> np.ndarray:
        from forma_mcp.pdf import _document
        with tempfile.TemporaryDirectory() as folder:
            pdf, png = os.path.join(folder, "a.pdf"), os.path.join(folder, "a.png")
            with open(pdf, "wb") as f:
                f.write(_document(marks.encode(), 40, 20))
            sheet_picture.draw(pdf, png, dpi=254)
            return 255 - np.asarray(Image.open(png)).astype(float)

    def test_lines_and_holes_have_their_true_size(self):
        pen = "0 0 0 RG 0 0 0 rg {} w "
        ring = self.paint(pen.format(1) + "5 5 m 25 5 l 25 15 l 5 15 l 5 5 l h 10 8 m 20 8 l 20 12 l 10 12 l 10 8 l h f*")
        self.assertEqual((200, 400), ring.shape)
        self.assertAlmostEqual(20 * 10 - 10 * 4, ring.sum() / 255 / 100, delta=1.5)      # the hole stays white
        self.assertEqual([255, 0, 0], [ring[199 - 60, 60], ring[199 - 100, 150], ring[199 - 100, 300]])
        line = self.paint(pen.format(1) + "5 10 m 35 10 l S")
        self.assertAlmostEqual(30 * 1 + np.pi / 4, line.sum() / 255 / 100, delta=0.8)       # with its round ends
        curve = self.paint(pen.format(0.5) + "5 5 m 5 15 15 15 15 5 c S")
        self.assertGreater(curve[199 - 125, 97:103].max(), 200)                             # its top is at 3/4 of the way
        self.assertEqual(0, self.paint(pen.format(1) + "1 1 m 1 1 l h f*").sum())

    def test_a_pdf_of_another_program_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf = os.path.join(folder, "a.pdf")
            for data in (b"", b"%PDF-1.7\nhello", b"/MediaBox [0 0 10 10] /Length 3 /Filter /FlateDecode >>\nstream\nabc"):
                with open(pdf, "wb") as f:
                    f.write(data)
                with self.assertRaises(InputError):
                    sheet_picture.draw(pdf, os.path.join(folder, "a.png"))
            self.assertEqual(["a.pdf"], os.listdir(folder))
