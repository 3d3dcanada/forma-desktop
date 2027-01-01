"""Files out and in, over a real service: every format is written, read back by someone else's reader, and measured."""
from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import unittest
import zipfile
from unittest import mock
from xml.etree import ElementTree

import numpy as np

from forma_cad import mesh_fallback, mesh_in, step_in, worker
from forma_cad.contract import measure_shape
from forma_cad.errors import InputError, OpTimeout
from forma_cad.tests.test_document import DocumentCase, box

PLATE = 60 * 40 * 8 - math.pi * 5 ** 2 * 8
PEG = math.pi * 6 ** 2 * 20
NAMES = {"Base & plate": "#2f7fd6", 'Peg "A"': "#d41820"}


class FileCase(DocumentCase):
    def setUp(self):
        super().setUp()
        self.op("body.add", **box(60, 40, 8), name="Base & plate", color="#2f7fd6", transform={"pos": [10, 20, 4], "rot": [0, 0, 90]})
        self.op("feature.add", "b1", type="cylinder", params={"diameter": 10, "height": 20}, mode="cut", transform={"pos": [12, 0, 0]})
        self.op("body.add", feature={"type": "cylinder", "params": {"diameter": 12, "height": 20}}, name='Peg "A"', color="#d41820",
                transform={"pos": [100, 0, 10]})
        # Turned 90 degrees, the 60 x 40 plate stands from -10 to 30 in X and from -10 to 50 in Y.
        self.low, self.high = [-10, -10, 0], [106, 50, 20]

    def out(self, kind, expect=True, **more):
        reply = self.service.post("/forma/document/export", {"project": self.project, "format": kind, **more})
        self.assertEqual(expect, reply["ok"], reply)
        if not expect:
            return reply
        status, data = self.service.request("GET", reply["url"], raw=True)
        self.assertEqual((200, reply["bytes"]), (status, len(data)))
        self.assertTrue(reply["filename"].endswith(f".{kind}"), reply)
        self.filename = reply["filename"]
        return data

    def bring(self, filename, data, project=None):
        return self.service.post("/forma/document/import", {"project": project or f"{self.project[:50]}_back", "filename": filename,
                                                            "data_b64": base64.b64encode(data).decode()})

    def assertBox(self, low, high, within):
        np.testing.assert_allclose([*low, *high], [*self.low, *self.high], atol=within)


class Out(FileCase):
    def test_step_is_exact(self):
        data = self.out("step")
        back = self.bring("both.step", data)
        self.assertTrue(back["ok"], back)
        bodies = {body["name"]: body for body in back["doc"]["bodies"]}
        self.assertEqual(NAMES, {name: body["color"] for name, body in bodies.items()})
        volumes = {body["name"]: entry["measured"]["volume"] for body, entry in zip(back["doc"]["bodies"], back["bodies"])}
        self.assertAlmostEqual(PLATE, volumes["Base & plate"], places=2)
        self.assertAlmostEqual(PEG, volumes['Peg "A"'], places=2)
        boxes = np.array([entry["measured"]["bbox_min"] + entry["measured"]["bbox_max"] for entry in back["bodies"]])
        self.assertBox(boxes[:, :3].min(axis=0), boxes[:, 3:].max(axis=0), 1e-6)

    def test_stl(self):
        import trimesh
        mesh = trimesh.load(io.BytesIO(self.out("stl")), file_type="stl")
        self.assertTrue(mesh.is_watertight)
        self.assertAlmostEqual(1, mesh.volume / (PLATE + PEG), delta=0.003)
        self.assertBox(*mesh.bounds, 0.03)

    def test_3mf_has_an_object_for_each_body_with_its_name_and_colour(self):
        data = self.out("3mf")
        archive = zipfile.ZipFile(io.BytesIO(data))
        self.assertIsNone(archive.testzip())
        root = ElementTree.fromstring(archive.read("3D/3dmodel.model"))
        space = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        self.assertEqual("millimeter", root.get("unit"))
        objects, colours = root.findall(f".//{space}object"), root.findall(f".//{space}base")
        self.assertEqual(NAMES, {o.get("name"): colours[int(o.get("pindex"))].get("displaycolor").lower() for o in objects})
        self.assertEqual(2, len(root.findall(f".//{space}item")))
        import trimesh
        scene = trimesh.load(io.BytesIO(data), file_type="3mf")
        self.assertEqual(2, len(scene.geometry))
        self.assertAlmostEqual(1, sum(mesh.volume for mesh in scene.geometry.values()) / (PLATE + PEG), delta=0.003)
        self.assertBox(*scene.bounds, 0.03)

    def test_glb_is_in_metres_with_y_up(self):
        import trimesh
        scene = trimesh.load(io.BytesIO(self.out("glb")), file_type="glb")
        (x, y, z), (x2, y2, z2) = scene.bounds * 1000
        self.assertBox([x, -z2, y], [x2, -z, y2], 0.03)
        parts = {part["name"]: part for part in mesh_in.parts("a.glb", self.out("glb"))}
        self.assertEqual(NAMES, {name: part["color"] for name, part in parts.items()})
        for name, volume in (("Base & plate", PLATE), ('Peg "A"', PEG)):
            self.assertAlmostEqual(1, _volume(parts[name]) / volume, delta=0.003)

    def test_dxf_of_a_flat_face(self):
        import ezdxf
        faces = self.read()["bodies"][0]["faces"]
        top = next(face for face in faces if face.get("normal") and face["normal"][2] > 0.99)
        drawing = ezdxf.read(io.StringIO(self.out("dxf", face={"body": "b1", "id": top["id"]}).decode()))
        self.assertEqual(4, drawing.units)                     # millimetres
        lines = drawing.modelspace().query("LINE")
        ends = np.array([[*line.dxf.start][:2] for line in lines] + [[*line.dxf.end][:2] for line in lines])
        np.testing.assert_allclose(sorted(np.ptp(ends, axis=0)), [40, 60], atol=1e-6)
        (circle,) = drawing.modelspace().query("CIRCLE")
        self.assertAlmostEqual(5, circle.dxf.radius)
        self.assertAlmostEqual(12, math.dist([*circle.dxf.center][:2], (ends.max(axis=0) + ends.min(axis=0)) / 2), places=6)
        round_one = next(face for face in faces if face["surfaceType"] == "cylinder")
        self.assertIn("flat face", self.out("dxf", False, face={"body": "b1", "id": round_one["id"]})["hint"])

    def test_svg_of_a_flat_face(self):
        faces = self.read()["bodies"][0]["faces"]
        top = next(face for face in faces if face.get("normal") and face["normal"][2] > 0.99)
        tree = ElementTree.fromstring(self.out("svg", face={"body": "b1", "id": top["id"]}).decode())
        self.assertEqual({"60mm", "40mm"}, {tree.get("width"), tree.get("height")})
        self.assertEqual(f"0 0 {tree.get('width')[:-2]} {tree.get('height')[:-2]}", tree.get("viewBox"))
        outer, hole = tree[0].get("d").split("Z")[:2]
        self.assertEqual((1, 4, 0), tuple(outer.count(mark) for mark in "MLA"))
        self.assertEqual((1, 0, 2), tuple(hole.count(mark) for mark in "MLA"))
        self.assertIn("A5 5 0 0", hole)
        self.assertIn("flat face", self.out("svg", False)["error"])

    def test_svg_of_every_kind_of_edge(self):
        import tempfile
        import build123d as b
        from forma_cad import exchange
        with b.BuildSketch() as drawn:
            b.SlotOverall(50, 20)
            with b.Locations((-12, 0)):
                b.Ellipse(6, 3, mode=b.Mode.SUBTRACT)
            with b.Locations((12, 0)):
                b.Rectangle(8, 8, mode=b.Mode.SUBTRACT)
            b.fillet(drawn.vertices().group_by(lambda v: abs(v.X - 12))[0], 2)
        for face in (drawn.sketch.face(), -drawn.sketch.face()):
            with tempfile.TemporaryDirectory() as folder:
                back = b.import_svg(exchange.write_svg(face.wrapped, os.path.join(folder, "a.svg")))
            loops = sorted((b.Face(wire) if isinstance(wire, b.Wire) else wire for wire in back), key=lambda one: -one.area)
            area = loops[0].area - sum(one.area for one in loops[1:]) if len(loops) > 1 else loops[0].area
            self.assertAlmostEqual(1, area / face.area, delta=1e-3)

    def test_one_body_some_and_the_shown_ones(self):
        self.op("body.add", **box(5, 5, 5), name="Hidden")
        self.op("body.update", "b3", visible=False)
        only = mesh_in.parts("a.3mf", self.out("3mf", bodies=["b2"]))
        self.assertEqual("Peg A.3mf", self.filename)
        self.assertEqual(['Peg "A"'], [part["name"] for part in only])
        self.assertEqual(2, len(mesh_in.parts("a.3mf", self.out("3mf"))))
        self.assertEqual(f"{self.project}.3mf", self.filename)
        self.assertEqual(2, len(mesh_in.parts("a.3mf", self.out("3mf", bodies=["b1", "b3"]))))

    def test_what_is_refused(self):
        self.assertIn("'obj'", self.out("obj", False)["error"])
        self.assertIn("'b9'", self.out("stl", False, bodies=["b9"])["error"])
        self.assertIn("nothing to export", self.out("stl", False, bodies=[])["error"])
        self.assertIn("face", self.out("dxf", False)["error"])
        self.assertIn("o1.f99", self.out("dxf", False, face={"body": "b1", "id": "o1.f99"})["error"])
        self.assertIn("SVG", self.out("stl", False, face={"body": "b1", "id": "o1.f1"})["error"])
        for name in ("../scene.json", "scene.json", ".history", ""):
            status, reply = self.service.request("GET", f"/forma/document/file?project={self.project}&name={name}")
            self.assertEqual((404, False), (status, reply["ok"]))


class In(FileCase):
    """What GaryCAD writes comes back the same, and files from elsewhere stand the right way up."""

    def test_every_mesh_format_comes_back(self):
        for kind in ("3mf", "glb"):
            back = self.bring(f"both.{kind}", self.out(kind), f"back_{kind}")
            self.assertTrue(back["ok"], back)
            self.assertEqual(NAMES, {body["name"]: body["color"] for body in back["doc"]["bodies"]}, kind)
            for entry, volume in zip(back["bodies"], (PLATE, PEG)):
                self.assertAlmostEqual(1, entry["measured"]["volume"] / volume, delta=0.003)
            self.assertEqual(1, len(self.service.get(f"/forma/history?project=back_{kind}")["steps"]) - 1)
        back = self.bring("both.stl", self.out("stl"), "back_stl")
        self.assertEqual(["both 1", "both 2"], [body["name"] for body in back["doc"]["bodies"]])
        for entry, volume in zip(back["bodies"], (PLATE, PEG)):
            self.assertAlmostEqual(1, entry["measured"]["volume"] / volume, delta=0.003)

    def test_pieces_and_hollows_of_a_mesh(self):
        """Pieces used to be lost: only the first closed one was kept."""
        from trimesh.creation import box as cube
        hollow, far = cube((20, 20, 20)), cube((5, 5, 5)).apply_translation((40, 0, 0))
        inside = cube((10, 10, 10))
        inside.invert()
        back = self.bring("two.stl", (hollow + inside + far).export(file_type="stl"))
        self.assertEqual([7000, 125], [entry["measured"]["volume"] for entry in back["bodies"]])
        one = (hollow + inside + far + cube((4, 4, 4)))
        shape = mesh_fallback.mesh_to_shape(one.vertices, one.faces)
        self.assertAlmostEqual(7000 + 125 + 64, measure_shape(shape)["volume"], places=3)

    def test_obj(self):
        cube = [f"v {x} {y} {z}" for x in (0, 10) for y in (0, 10) for z in (0, 10)]
        faces = ["f 1 2 4 3", "f 5 7 8 6", "f 1/1 5/2 6/3 2/4", "f 3//1 4//1 8//1 7//1", "f -8 -6 -2 -4", "f 2 6 8 4"]
        back = self.bring("cube.obj", "\n".join(["# a cube", "o Cube", *cube, *faces]).encode())
        self.assertAlmostEqual(1000, back["bodies"][0]["measured"]["volume"], places=3)
        self.assertEqual("Cube", back["doc"]["bodies"][0]["name"])
        grouped = mesh_in.parts("c.obj", "\n".join([*cube, "g side", *faces[:3], "g rest", *faces[3:]]).encode())
        self.assertEqual(1, len(grouped))
        self.assertAlmostEqual(1000, _volume(grouped[0]))

    def test_brep_text_and_binary(self):
        import tempfile
        from build123d import Box, Compound, Pos
        from OCP.BRepTools import BRepTools
        from forma_cad import worker
        two = Compound([Box(10, 10, 10), Pos(30, 0, 0) * Box(5, 5, 5)]).wrapped
        with tempfile.NamedTemporaryFile(suffix=".brep") as text:
            BRepTools.Write_s(two, text.name)
            written = text.read()
        for number, data in enumerate((written, worker.write_brep(two))):
            back = self.bring("two.brep", data, f"back_brep{number}")
            self.assertTrue(back["ok"], back)
            self.assertEqual([1000, 125], [entry["measured"]["volume"] for entry in back["bodies"]])
            self.assertEqual(6, len(back["bodies"][0]["faces"]))
        for damaged in (b"nothing", written[:len(written) // 2], worker.write_brep(two)[:400]):
            self.assertFalse(self.bring("bad.brep", damaged)["ok"])
        self.assertEqual("ready", self.service.get("/forma/health")["kernel"])

    def test_a_3mf_of_a_slicer_with_parts_in_other_files(self):
        """Inches, an object made of two moved copies out of a second file, one mirrored, and one not to be printed."""
        core = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'
        points = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)))
        triangles = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in ((0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)))
        parts = f'<model unit="inch" {core}><resources><object id="7" name="Corner"><mesh><vertices>{points}</vertices><triangles>{triangles}</triangles></mesh></object></resources><build/></model>'
        main = (f'<model unit="inch" {core}><resources><object id="1"><components>'
                '<component p:path="/3D/Objects/a.model" objectid="7" transform="1 0 0 0 1 0 0 0 1 2 0 0"/>'
                '<component p:path="/3D/Objects/a.model" objectid="7" transform="-1 0 0 0 1 0 0 0 1 0 0 0"/>'
                '</components></object></resources><build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 0 0 3"/><item objectid="1" printable="0"/></build></model>')
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr("3D/3dmodel.model", main)
            archive.writestr("3D/Objects/a.model", parts)
        found = mesh_in.parts("plate.3mf", packed.getvalue())
        self.assertEqual(["Corner", "Corner"], [part["name"] for part in found])
        for part in found:
            self.assertAlmostEqual(25.4 ** 3 / 6, _volume(part), places=6)
        np.testing.assert_allclose(found[0]["points"].min(axis=0), [50.8, 0, 76.2])
        np.testing.assert_allclose(found[1]["points"].min(axis=0), [-25.4, 0, 76.2])

    def test_a_damaged_file_adds_nothing(self):
        for name, data in (("a.3mf", b"PK not a zip"), ("a.obj", b"v 1 2 3\nf 1 2 9\n"), ("a.obj", b"hello"), ("a.glb", b"glTF...."),
                           ("a.stl", b"solid nothing"), ("a.dwg", b"x")):
            reply = self.bring(name, data)
            self.assertFalse(reply["ok"], name)
            self.assertNotIn("Traceback", json.dumps(reply))
        self.assertEqual([], self.service.get(f"/forma/document?project={self.project[:50]}_back")["bodies"])

    def test_a_step_file_that_crashes_the_kernel(self):
        """One line gone out of a sound file. The service used to go down with it."""
        whole = self.out("step").decode()
        lines = whole.split(";\n")
        directions = [at for at, line in enumerate(lines) if re.match(r"#\d+ = VECTOR", line)]
        replies = [self.bring("bad.step", ";\n".join(lines[:at] + lines[at + 1:]).encode()) for at in directions[:4]]
        crashed = [reply for reply in replies if not reply["ok"]]
        self.assertTrue(crashed)
        for reply in crashed:
            self.assertEqual(("bad_input", True), (reply["kind"], reply["error"].startswith("the file is damaged")), reply)
            self.assertTrue(reply["hint"])
        with mock.patch.object(worker, "call", side_effect=worker.WorkerDied("x")), self.assertRaisesRegex(InputError, "the CAD kernel crashed over it"):
            step_in.parts(__file__)
        with mock.patch.object(worker, "call", side_effect=OpTimeout("x")), self.assertRaisesRegex(InputError, "could not be read in 30 seconds"):
            step_in.load(__file__)
        self.assertTrue(self.bring("good.step", whole.encode())["ok"])

    def test_turned_into_a_cad_part_it_says_it_was_simplified(self):
        import trimesh
        ball = trimesh.creation.icosphere(subdivisions=5, radius=20)        # 20,480 triangles
        back = self.bring("ball.stl", ball.export(file_type="stl"), self.project)
        self.assertEqual(20480, back["bodies"][0]["mesh"]["triangles"])
        self.op("body.to_cad", "b3")
        entry = self.read()["bodies"][2]
        self.assertIn("20,480 triangles", entry["degraded"])
        self.assertAlmostEqual(1, entry["measured"]["volume"] / ball.volume, delta=0.01)
        with self.assertRaises(InputError):
            mesh_in.parts("a.stl", b"")


def _volume(part) -> float:
    a, b, c = (part["points"][part["triangles"][:, k]] for k in range(3))
    return float(np.einsum("ij,ij->", a, np.cross(b, c)) / 6)


if __name__ == "__main__":
    unittest.main()
