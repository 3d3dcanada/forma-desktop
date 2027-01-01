"""A mesh stays a mesh: every triangle of a file through open, work, undo and save, over a real service."""
from __future__ import annotations

import gzip
import hashlib
import http.client
import io
import json
import math
import pathlib
import re
import time
import unittest
from unittest import mock

import numpy as np

from forma_cad import document, events, mesh_in, net, net_hollow, printcheck, split, stop
from forma_cad.errors import InputError
from forma_cad.tests.test_document import DocumentCase, Window, box


def figure(subdivisions: int = 4, radius: float = 30):
    """A lumpy ball: no two triangles alike, a flat foot, closed."""
    import trimesh
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=1.0)
    x, y, z = ball.vertices.T
    far = radius * (1 + 0.12 * np.sin(3 * x + 1) * np.cos(4 * y) + 0.05 * np.sin(9 * z + 2 * x))
    points = ball.vertices * far[:, None]
    points[:, 2] = np.maximum(points[:, 2], -0.8 * radius)
    return points.astype("f4").astype("f8"), ball.faces


def stl(points, triangles) -> bytes:
    rows = np.zeros(len(triangles), mesh_in._FACET)
    rows["corners"] = points[triangles]
    return b"solid but binary".ljust(80) + len(rows).to_bytes(4, "little") + rows.tobytes()


def volume(points, triangles) -> float:
    a, b, c = (points[triangles[:, k]] for k in range(3))
    return float(np.einsum("ij,ij->", a, np.cross(b, c)) / 6)


def cube(size=20.0, at=(0, 0, 0)):
    corners = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], "f8") * size + at
    sides = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return corners, np.array(sides)


def star(teeth: int, radius: float = 30):
    """A flat wheel whose two faces are fans round one corner, with a crease at every tooth, as real parts have them."""
    turn, i = np.arange(teeth) / teeth * 2 * np.pi, np.arange(teeth)
    far, j = radius - i % 2, (i + 1) % teeth
    ring = np.stack([far * np.cos(turn), far * np.sin(turn), np.zeros(teeth)], axis=1)
    points = np.concatenate([ring, ring + [0, 0, 5], [[0, 0, 0], [0, 0, 5]]])
    low, high = np.full(teeth, 2 * teeth), np.full(teeth, 2 * teeth + 1)
    return points, np.concatenate([np.stack(one, axis=1) for one in ((i, j, j + teeth), (i, j + teeth, i + teeth), (j, i, low), (i + teeth, j + teeth, high))])


class Screen(unittest.TestCase):
    def test_a_part_with_creases_is_quick(self):
        body, _ = net.mended(*star(20_000))
        began = time.process_time()
        points, normals, t = net._soft(body.points, body.triangles.astype("i8"))
        self.assertLess(time.process_time() - began, 2)          # Manifold's own takes 8
        np.testing.assert_array_equal(points[t], body.points[body.triangles])
        self.assertEqual(6 * 20_000, len(points) - 2)            # a tooth has a sharp edge above, below and on each side

    def test_soft_and_sharp_as_manifold_has_them(self):
        import trimesh
        from scipy.spatial import cKDTree
        for name, (points, triangles) in {"figure": figure(4), "cube": cube(), "rod": (lambda one: (one.vertices, one.faces))(trimesh.creation.cylinder(10, 30, sections=96))}.items():
            with self.subTest(name):
                body, _ = net.mended(points, triangles)
                at, normals, t = net._soft(body.points, body.triangles.astype("i8"))
                laid = net.solid(body).calculate_normals(0, net.SHARP_DEG).to_mesh()
                data, theirs = np.asarray(laid.vert_properties), np.asarray(laid.tri_verts)
                self.assertEqual(len(data), len(at))
                # The corner of a triangle and its middle say which corner is which.
                key = lambda p, tri: np.concatenate([p[tri], np.repeat(p[tri].mean(axis=1, keepdims=True), 3, axis=1)], axis=2).reshape(-1, 6)
                far, near = cKDTree(key(data[:, :3], theirs)).query(key(at, t))
                self.assertLess(far.max(), 1e-3)
                self.assertGreater((normals[t.reshape(-1)] * data[theirs.reshape(-1)[near], 3:6]).sum(axis=1).min(), math.cos(math.radians(0.5)))


class NetCase(DocumentCase):
    def bring(self, name, data: bytes, expect=True, **more):
        """Sent as it is, the way a window does it."""
        address = "&".join(f"{key}={value}" for key, value in {"project": self.project, "filename": name, **more}.items())
        line = http.client.HTTPConnection("127.0.0.1", self.service.port, timeout=120)
        line.request("POST", f"/forma/document/import?{address}", data, {"X-Forma-Client": "forma-studio", "Content-Type": "application/octet-stream"})
        reply = json.loads(line.getresponse().read())
        line.close()
        self.assertEqual(expect, reply["ok"], reply)
        return reply

    def out(self, kind, **more) -> bytes:
        reply = self.service.post("/forma/document/export", {"project": self.project, "format": kind, **more})
        self.assertTrue(reply["ok"], reply)
        return self.service.request("GET", reply["url"], raw=True)[1]

    def entry(self, number=0) -> dict:
        return self.service.get(f"/forma/document?project={self.project}")["bodies"][number]

    def held(self, entry) -> str:
        """The mark of the body's file, byte for byte."""
        path = pathlib.Path(self.service.data) / "projects" / self.project / ".build" / f"{entry['id']}-{entry['rev']}" / "exact.npz"
        return hashlib.sha256(path.read_bytes()).hexdigest()


class Kept(NetCase):
    def test_every_triangle_comes_out_again(self):
        points, triangles = figure()
        reply = self.bring("figure.stl", stl(points, triangles))
        self.assertIsNone(reply["note"])
        entry = self.entry()
        self.assertEqual((len(triangles), True, 1, False), tuple(entry["mesh"][key] for key in ("triangles", "closed", "pieces", "crosses")))
        self.assertAlmostEqual(volume(points, triangles), entry["measured"]["volume"], delta=0.01)
        for kind in ("stl", "3mf", "glb"):
            (part,) = mesh_in.parts(f"a.{kind}", self.out(kind))
            back, note = net.mended(part["points"], part["triangles"])
            self.assertEqual((len(triangles), None), (back.weight, note), kind)
            self.assertAlmostEqual(1, volume(back.points, back.triangles) / volume(points, triangles), delta=1e-6)

    def test_a_million_and_more(self):
        """1,310,720 triangles, packed for the way: in, moved, saved, and the same."""
        points, triangles = figure(8)
        self.bring("figure.stl", gzip.compress(stl(points, triangles), 1), packed="gzip")
        self.op("body.update", "b1", transform={"pos": [100, 0, 0]})
        (part,) = mesh_in.parts("a.stl", self.out("stl"))
        self.assertEqual(len(triangles), len(part["triangles"]))
        self.assertAlmostEqual(1, volume(part["points"], part["triangles"]) / volume(points, triangles), delta=1e-5)
        drawn = self.service.request("GET", f"/forma/body/mesh?project={self.project}&body=b1&rev={self.entry()['rev']}&quality=fine", raw=True)[1]
        from forma_cad.bodies import unpack
        self.assertLessEqual(len(unpack(drawn)["index"]) // 3, net.SCREEN_MAX * 1.02)

    def test_two_surfaces_that_touch_along_an_edge_close_in_a_file(self):
        """A file knows places only: without help it reads back with four triangles at one edge."""
        block = np.array([[x, y, z] for x in (0, 10) for y in (0, 10) for z in (0, 10)], "f8")
        sides = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
        both = net.Net(np.concatenate([block, block + [10, 10, 0]]), np.concatenate([sides, sides + 8]), True)
        def most(body):
            _, t = net.welded(body.points.astype("f4"), body.triangles)
            edges = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
            return int(np.unique(edges, axis=0, return_counts=True)[1].max())
        made = net.clear(both)
        self.assertEqual((4, 2), (most(both), most(made)))
        self.assertLess(max(np.linalg.norm(both.points - at, axis=1).min() for at in made.points), net.CLEAR_MM + 1e-6)
        lone = net.Net(block, sides, True)
        self.assertIs(lone, net.clear(lone))

    def test_parts_that_stand_clear_are_bodies(self):
        one, two, crumb = cube(20), cube(5, (40, 0, 0)), cube(0.2, (0, 0, 30))
        points = np.concatenate([part[0] for part in (one, two, crumb)])
        triangles = np.concatenate([one[1], two[1] + 8, crumb[1] + 16])
        self.bring("plate.stl", stl(points, triangles))
        self.assertAlmostEqual(8000.008, self.entry(0)["measured"]["volume"], places=2)       # the crumb stays with the large one
        self.assertAlmostEqual(125, self.entry(1)["measured"]["volume"], places=2)
        self.op("feature.add", "b1", type="mend", params={"crumbs": 1})
        self.assertAlmostEqual(8000, self.entry(0)["measured"]["volume"], places=3)


class MyThings(NetCase):
    """A model goes out and comes back in, the way the Worker of GaryCAD online carries it."""

    def test_out_and_in_again_is_the_same_shape_and_size(self):
        points, triangles = figure()
        self.bring("fox.glb", self.glb(points, triangles), mm=80, **{"from": "model-1"})
        size = self.entry()["measured"]["size"]
        self.assertAlmostEqual(80, max(size), places=3)
        self.assertAlmostEqual(0, self.entry()["measured"]["bbox_min"][2], places=3)
        first = self.entry()["measured"]["volume"]
        self.op("body.split", "b1", normal=[0, 0, 1], pieces=2)
        self.op("body.add", **box(5, 5, 5))
        self.op("body.combine", self.entry(2)["id"], **{"with": [self.entry(1)["id"]]})
        out = self.service.post("/forma/document/export", {"project": self.project, "format": "glb", "bodies": [self.entry(1)["id"]]})
        self.assertEqual("model-1", out["from"], "a piece of it, joined to a box, still began as that model")
        again = self.service.post("/forma/document/manage", {"project": self.project, "do": "duplicate"})["name"]
        self.addCleanup(self.service.post, "/forma/document/manage", {"project": again, "do": "delete"})
        self.assertEqual("model-1", self.service.post("/forma/document/export", {"project": again, "format": "glb"})["from"], "also when it is read from the disk")
        self.op("undo"), self.op("undo"), self.op("undo")
        self.op("body.update", "b1", transform={"pos": [30, 0, 5], "rot": [0, 0, 90]})
        out = self.service.post("/forma/document/export", {"project": self.project, "format": "glb"})
        self.assertAlmostEqual(80, out["mm"], places=2)
        self.bring("fox.glb", self.service.request("GET", out["url"], raw=True)[1], mm=out["mm"])
        back = self.entry(1)
        self.assertAlmostEqual(1, back["measured"]["volume"] / first, places=4)
        self.assertEqual(len(triangles), back["mesh"]["triangles"])
        self.assertNotIn("from", self.service.get(f"/forma/document?project={self.project}")["doc"]["bodies"][1])

    def test_a_size_that_is_none(self):
        data = self.glb(*figure(2))
        for mm in ("-3", "20000", "wide", "nan"):
            self.bring("fox.glb", data, expect=False, mm=mm)

    @staticmethod
    def glb(points, triangles) -> bytes:
        """As an AI makes one: Y is up, and its longest side is about 1."""
        import trimesh
        x, y, z = (points / 100).T
        return trimesh.Trimesh(np.column_stack([x, z, -y]), triangles, process=False).export(file_type="glb")


class Work(NetCase):
    def setUp(self):
        super().setUp()
        self.points, self.triangles = figure()
        self.whole = volume(self.points, self.triangles)
        self.bring("figure.stl", stl(self.points, self.triangles))

    def test_cut_in_pieces_adds_up(self):
        self.op("body.split", "b1", normal=[1, 0.2, 0.4], pieces=3)
        pieces = [self.entry(number) for number in range(3)]
        self.assertTrue(all(piece["mesh"]["closed"] for piece in pieces))
        self.assertAlmostEqual(1, sum(piece["measured"]["volume"] for piece in pieces) / self.whole, delta=1e-4)

    def test_pegs_in_a_fine_scan_are_quick(self):
        points, triangles = figure(7)                       # 327,680 triangles, and thousands of edges around the cut
        body, _ = net.mended(points, triangles)
        turn, level = split.frame([0, 0, 1]), 0.0
        fine, rough = net._line(body.points, body.triangles, level + 1e-7), split._outline(body, turn, level)
        area = lambda line: float((line[:, 0, 0] * line[:, 1, 1] - line[:, 0, 1] * line[:, 1, 0]).sum()) / 2
        self.assertLess(len(rough), len(fine) / 4)
        self.assertAlmostEqual(1, area(rough) / area(fine), delta=1e-3)
        pieces, began = split.cut(body, turn, [level]), time.process_time()
        found, depth, _ = split.lined_up(pieces, body, turn, [level], 0, split.PEGS)
        self.assertLess(time.process_time() - began, 4)
        self.assertEqual((2, 8.5), (len(found), depth))
        self.assertGreater(float(np.linalg.norm(found[0] - found[1])), 35)

    def test_pins_take_their_own_room(self):
        self.op("body.split", "b1", normal=[0, 0, 1], at=[0], pins={"diameter": 5, "depth": 8.5, "gap": 0.15})
        self.assertIn("2 pins", self.service.get(f"/forma/history?project={self.project}")["steps"][0]["label"])
        pieces = [self.entry(number)["measured"]["volume"] for number in range(2)]
        self.assertAlmostEqual(4 * math.pi * 2.65 ** 2 * 8.5, self.whole - sum(pieces), delta=6)

    def test_no_skin_is_left_over_a_hole(self):
        """The place of a hole is rounded, so its mouth can lie a hair under the surface."""
        self.op("feature.add", "b1", type="trim", params={"origin": [0, 0, 5], "normal": [0, 0, -1]})
        self.op("feature.add", "b1", type="hole", params={"kind": "plain", "diameter": 3, "depth": 5}, transform={"pos": [0, 0, 4.9999]})
        (part,) = mesh_in.parts("a.stl", self.out("stl"))
        points, triangles = net.welded(part["points"], part["triangles"])
        self.assertEqual(1, net._parts(triangles, len(points))[0], "a skin makes the hole a hollow of its own")

    def test_a_hole_takes_away_its_own_volume(self):
        self.op("feature.add", "b1", type="hole", params={"kind": "plain", "diameter": 6, "depth": 10}, transform={"pos": [0, 0, 0]})
        self.assertAlmostEqual(math.pi * 9 * 10, self.whole - self.entry()["measured"]["volume"], delta=0.02 * math.pi * 90)
        self.op("feature.add", "b1", type="box", params={"size": [4, 4, 4]}, mode="cut", transform={"pos": [15, 0, 5]})
        self.assertAlmostEqual(math.pi * 90 + 64, self.whole - self.entry()["measured"]["volume"], delta=0.02 * math.pi * 90)

    def test_a_long_check_says_what_it_is_at_and_can_be_stopped(self):
        import threading
        self.bring("fine.stl", stl(*figure(7)))
        window, stopped = Window(self.service, self.project), []
        def stop():
            until = time.monotonic() + 60
            while time.monotonic() < until and not any(data.get("note") == "Looking at the walls" for _, data in window.heard):
                time.sleep(0.02)
            stopped.append(self.service.post("/forma/document/stop", {"project": self.project})["stopped"])
        waiting = threading.Thread(target=stop)
        waiting.start()
        reply = self.service.post("/forma/check", {"project": self.project, "kinds": ["walls"]})
        waiting.join()
        self.assertEqual((False, "stopped", [1]), (reply["ok"], reply.get("kind"), stopped), reply)
        self.assertEqual("pass", self.service.post("/forma/check", {"project": self.project, "kinds": ["stand"]})["results"][0]["verdict"])

    def test_with_a_cad_body_that_stays_changeable(self):
        self.op("body.add", **box(20, 20, 90), transform={"pos": [0, 0, 0]})
        self.op("body.combine", "b1", **{"with": ["b2"], "mode": "cut"})
        entry = self.entry()
        self.assertEqual("mesh", self.service.get(f"/forma/document?project={self.project}")["doc"]["bodies"][0]["kind"])
        first = self.whole - entry["measured"]["volume"]
        group = self.service.get(f"/forma/document?project={self.project}")["doc"]["bodies"][0]["features"][-1]
        self.assertEqual("box", group["params"]["_children"][0]["type"])
        self.op("undo")
        self.op("body.combine", "b2", **{"with": ["b1"], "mode": "cut"})          # and the other way round
        self.assertAlmostEqual(20 * 20 * 90 - first, self.entry()["measured"]["volume"], delta=1)

    def test_turned_sized_mirrored_and_in_rows(self):
        self.op("feature.add", "b1", type="resize", params={"factor": [2, 2, 2]})
        self.assertAlmostEqual(8, self.entry()["measured"]["volume"] / self.whole, delta=1e-6)
        self.op("feature.add", "b1", type="mirror", params={"normal": [0, 0, 1], "origin": [0, 0, 100], "combine": False})
        self.assertAlmostEqual(8, self.entry()["measured"]["volume"] / self.whole, delta=1e-6)
        self.op("feature.add", "b1", type="linear_pattern", params={"direction": [1, 0, 0], "spacing": 200, "count": 3})
        self.assertAlmostEqual(24, self.entry()["measured"]["volume"] / self.whole, delta=1e-5)
        self.assertEqual(3, self.entry()["mesh"]["pieces"])
        self.op("body.duplicate", "b1")
        self.assertEqual(self.entry(0)["mesh"], self.entry(1)["mesh"])

    def test_hollow_and_filled_again(self):
        self.op("feature.add", "b1", type="hollow", params={"wall": 3})
        entry = self.entry()
        self.assertTrue(entry["mesh"]["closed"] and entry["mesh"]["empty"] > 0.3, entry["mesh"])
        self.op("feature.add", "b1", type="fill", params={})
        self.assertAlmostEqual(1, self.entry()["measured"]["volume"] / self.whole, delta=1e-6)

    def test_undo_is_the_same_file_byte_for_byte(self):
        jobs = [("feature.add", {"type": "hole", "params": {"kind": "plain", "diameter": 5}, "transform": {"pos": [0, 0, 0]}}),
                ("feature.add", {"type": "trim", "params": {"origin": [0, 0, 0], "normal": [0, 0, 1]}}),
                ("feature.add", {"type": "lighten", "params": {"triangles": 2000}}),
                ("feature.add", {"type": "resize", "params": {"factor": [1.5, 1, 1]}}),
                ("body.split", {"normal": [0, 1, 0], "pieces": 2})]
        marks = [self.held(self.entry())]
        for name, args in jobs:
            self.op(name, "b1", **args)
            marks.append(self.held(self.entry()))
        self.assertEqual(len(marks), len(set(marks)))
        for mark in reversed(marks[:-1]):
            self.op("undo")
            self.assertEqual(mark, self.held(self.entry()))

    def test_made_again_from_its_steps_it_is_the_same(self):
        from forma_cad import net_steps, scene
        figure_net, _ = net.mended(self.points, self.triangles)
        steps = [scene.Feature("m", "mesh", {"source": "x"}, {}, "add"), scene.Feature("h", "hole", {"kind": "plain", "diameter": 6}, {}, "cut"),
                 scene.Feature("w", "hollow", {"wall": 3, "drain": 4}, {}, "add"), scene.Feature("l", "lighten", {"triangles": 3000}, {}, "add")]
        made = []
        with mock.patch.object(net_steps, "read", return_value=figure_net):
            for _ in range(2):
                net_steps._kept.clear()
                net._solids.clear()
                made.append(net.packed(net_steps.evaluate(steps)))
        self.assertEqual(*made)

    def test_what_needs_true_edges_says_so(self):
        for kind, params in (("fillet", {"radius": 1}), ("chamfer", {"size": 1}), ("pushpull", {"distance": 2})):
            reply = self.op("feature.add", "b1", expect=False, type=kind, params=params, target={"selector": "o1.f1"})
            self.assertEqual("This is a scanned shape. It has no true edges to round.", reply["error"])
        for kind in ("step",):
            reply = self.service.post("/forma/document/export", {"project": self.project, "format": kind})
            self.assertIn("scanned shape", reply["error"])
        self.op("body.to_cad", "b1")
        entry = self.entry()
        self.assertNotIn("mesh", entry)
        self.assertGreater(len(entry["faces"]), 100)

    def test_checks(self):
        reply = self.service.post("/forma/check", {"project": self.project, "kinds": ["walls", "overhang", "room"]})
        self.assertEqual("pass", reply["results"][0]["verdict"], reply)
        self.op("body.add", **box(30, 30, 30), transform={"pos": [0, 0, 0]})
        reply = self.service.post("/forma/check", {"project": self.project, "kinds": ["interference", "fit"]})
        self.assertEqual("fail", reply["results"][0]["verdict"], reply)
        self.op("body.update", "b2", transform={"pos": [60, 0, 0]})
        reply = self.service.post("/forma/check", {"project": self.project, "kinds": ["interference"]})
        self.assertEqual("pass", reply["results"][0]["verdict"], reply)


class Words(unittest.TestCase):
    def test_what_was_said_before_anybody_listened_is_the_first_thing_heard(self):
        heard = events.listen("words")
        self.addCleanup(heard.close)
        with events.request("words"), events.progress("build", "Working", after=0.3) as tell, stop.Work(tell):
            stop.say("Placing the pegs")
            time.sleep(0.6)
            with stop.part("Building Lid"):
                stop.say("cutting, step 1 of 2")
        notes = []
        while (one := heard.next(0)):
            notes.append(one[1].get("note"))
        self.assertEqual(["Placing the pegs", "Building Lid", "Building Lid, cutting, step 1 of 2", None], notes)


class Walls(unittest.TestCase):
    """The check before printing, on a scanned shape."""
    @staticmethod
    def made(points, triangles) -> net.Net:
        return net.mended(np.asarray(points), np.asarray(triangles))[0]

    def test_a_hollow_figure_has_the_wall_it_was_given(self):
        body = self.made(*figure(6))
        for wall in (0.8, 1.2, 2.0):
            with self.subTest(wall):
                shape = net_hollow.hollow(body, wall)
                thick, _, kind = printcheck._scanned(shape, wall + 0.3)
                self.assertAlmostEqual(wall, float(np.median(thick[:5000])), delta=0.02)
                self.assertAlmostEqual(wall, float(thick[kind == "wall"].min()), delta=0.06)
                self.assertEqual(wall < 1.1, printcheck.scan_walls(shape)["verdict"] == "fail")

    def test_a_hollow_too_small_for_its_drain_hole_stays_full(self):
        body = self.made(*cube(6))                               # 2 x 2 x 2 mm of room in walls of 2 mm
        self.assertLess(net.solid(net_hollow.hollow(body, 2.0)).volume(), 210)
        with self.assertRaisesRegex(InputError, "leave too little room inside for a drain hole of 4 mm"):
            net_hollow.hollow(body, 2.0, drain=4)
        self.assertLess(net.solid(net_hollow.hollow(self.made(*cube(20)), 2.0, drain=4)).volume(), 4000)

    def test_a_thin_spot_is_found_and_pointed_at(self):
        import manifold3d as m3
        shape = net_hollow.hollow(self.made(*figure(6, 50)), 2.0)
        self.assertEqual("pass", printcheck.scan_walls(shape)["verdict"])
        # From inside a pit of 3 x 3 mm that leaves 0.6 mm of the wall, on the side of the figure.
        front = shape.points[shape.points[:, 0].argmax()]
        pit = m3.Manifold.cube((6, 3, 3), True).translate((front - [3.6, 0, 0]).tolist())
        turn = split.frame([1, 0, 0])
        found = printcheck.scan_walls(net.of(net.solid(shape) - pit), turn.T)
        self.assertEqual("fail", found["verdict"], found)
        self.assertEqual(1, len(found["places"]), found)
        self.assertLess(float(np.linalg.norm(turn @ found["places"][0]["at"] - front)), 3)
        self.assertAlmostEqual(0.55, found["places"][0]["value"], delta=0.1)

    def test_an_edge_is_called_an_edge_and_a_tip_is_no_fault(self):
        import trimesh
        from shapely.geometry import Polygon
        def pressed(*corners):
            one = trimesh.creation.extrude_polygon(Polygon(corners), 30)
            return printcheck.scan_walls(self.made(one.vertices, one.faces))
        knife = pressed((0, 0), (20, 0), (0, 7))
        self.assertEqual(("fail", "1 edge runs out to nothing. The printer cannot make the last bit."), (knife["verdict"], knife["summary"]))
        blunt = pressed((0, 0), (20, 0), (20, 0.7), (0, 7.7))
        self.assertIn("1 place is thinner than 1.2 mm. The thinnest is 0.7 mm.", blunt["summary"])
        cone = trimesh.creation.cone(10, 30, sections=128)
        self.assertEqual("pass", printcheck.scan_walls(self.made(cone.vertices, cone.faces))["verdict"])
        plate = trimesh.creation.box((40, 40, 0.8))
        self.assertIn("The thinnest is 0.8 mm.", printcheck.scan_walls(self.made(plate.vertices, plate.faces))["summary"])

    def test_gaps_are_said_only_of_a_shape_with_gaps(self):
        one, two = cube(20), cube(20, (20, 20, 0))              # they touch along one edge, and each is closed
        touching = self.made(np.concatenate([one[0], two[0]]), np.concatenate([one[1], two[1] + 8]))
        self.assertTrue(touching.closed)
        self.assertEqual("pass", printcheck.scan_walls(touching)["verdict"])
        self.assertIn("gaps", printcheck.scan_walls(net.Net(one[0], one[1][:-1], False))["summary"])

    def test_a_part_that_is_small_all_over_does_not_fill_the_memory(self):
        import trimesh, tracemalloc
        plate = trimesh.creation.box((4, 4, 0.8))                # a plate that was saved in inches opens this small
        body, began = self.made(plate.vertices, plate.faces), time.process_time()
        found = printcheck.scan_walls(body)
        self.assertLess(time.process_time() - began, 2)
        self.assertEqual((1, 0.8), (len(found["places"]), found["places"][0]["value"]), found["summary"])
        spots = np.random.default_rng(1).random((40_000, 3)) * [4, 4, 0.1]
        tracemalloc.start()
        self.assertEqual([0], printcheck._heaps(spots, 3.6).tolist())
        self.assertLess(tracemalloc.get_traced_memory()[1], 60e6)
        tracemalloc.stop()

    def test_a_round_pin_is_as_thick_as_it_is(self):
        import manifold3d as m3
        for wide, verdict in ((1.4, "pass"), (0.8, "fail")):     # beside its middle a pin is thinner, and that is no wall
            with self.subTest(wide):
                one = m3.Manifold.cube((20, 20, 5), True) + m3.Manifold.cylinder(10, wide / 2, wide / 2, 64).translate((0, 0, 2))
                found = printcheck.scan_walls(net.of(one))
                self.assertEqual(verdict, found["verdict"], found["summary"])
                if verdict == "fail":
                    self.assertAlmostEqual(wide, found["places"][0]["value"], delta=0.07)

    def test_creases_do_not_slow_it_down(self):
        def took(body):
            began = time.process_time()
            printcheck.scan_walls(body)
            return time.process_time() - began
        smooth, creased = self.made(*figure(6)), self.made(*star(20_000))        # 80,000 triangles each
        plain, slow, again = took(smooth), took(creased), took(smooth)
        self.assertLess(slow, 6 * (plain + again))                               # 3 to 7 times one of them; one before and one after, as a busy PC slows all three


class Broken(NetCase):
    def test_each_gives_a_sentence(self):
        points, triangles = figure()
        holed = triangles[np.linalg.norm(points[triangles].mean(axis=1) - points[7], axis=1) > 4]
        self.assertEqual("Closed 1 hole", self.bring("holed.stl", stl(points, holed))["note"])
        self.assertAlmostEqual(1, self.entry(0)["measured"]["volume"] / volume(points, triangles), delta=0.01)
        half = triangles[points[triangles].mean(axis=1)[:, 0] > 5]
        cut = np.concatenate([half, triangles[:3]])
        self.assertIn("only be looked at", self.bring("torn.stl", stl(points + np.random.default_rng(1).normal(0, 2, points.shape), cut))["note"])
        entry = self.entry(1)
        self.assertEqual((False, None), (entry["mesh"]["closed"], entry["measured"]["volume"]))
        reply = self.op("feature.add", entry["id"], expect=False, type="trim", params={"origin": [0, 0, 0], "normal": [0, 0, 1]})
        self.assertIn("openings", reply["error"])
        self.assertIn("Fix", reply["hint"])

    def test_one_that_runs_through_itself(self):
        one, two = cube(20), cube(20, (10, 10, 10))
        self.bring("two.stl", stl(np.concatenate([one[0], two[0]]), np.concatenate([one[1], two[1] + 8])))
        self.assertTrue(self.entry()["mesh"]["crosses"])
        self.op("feature.add", "b1", type="mend", params={})
        self.assertEqual((False, 15000), (self.entry()["mesh"]["crosses"], round(self.entry()["measured"]["volume"])))

    def test_a_wall_inside_another_part_is_not_kept(self):
        one, two = cube(20), cube(20, (10, 10, 10))
        crossed, joined = (self.bring(name, stl(np.concatenate([one[0], two[0]]), np.concatenate([one[1], two[1] + 8]))) for name in ("a.stl", "b.stl"))
        self.op("feature.add", "b2", type="mend", params={})
        for body in ("b1", "b2"):
            self.op("feature.add", body, type="hollow", params={"wall": 2})
        first, second = (self.entry(n)["measured"]["volume"] for n in (0, 1))
        self.assertAlmostEqual(second, first, delta=1)
        # Two hollows of 16 that share one of 6 across, where the walls between them are gone.
        self.assertAlmostEqual(15000 - (2 * 16 ** 3 - 6 ** 3), second, delta=0.02 * 15000)

    def test_a_file_that_holds_everything_twice(self):
        points, triangles = figure(4)
        note = self.bring("twice.stl", stl(points, np.concatenate([triangles, triangles[:, [1, 2, 0]]])))["note"]
        self.assertIn(f"Took out {len(triangles):,} triangles that were there twice", note)
        entry = self.entry()
        self.assertEqual((len(triangles), True, 1), tuple(entry["mesh"][key] for key in ("triangles", "closed", "pieces")))
        self.assertAlmostEqual(1, entry["measured"]["volume"] / volume(points, triangles), delta=1e-5)
        # The other way round it is the inside of a shell without thickness, and stays what it is.
        points, triangles = cube(20)
        self.assertEqual(24, len(net._once(np.concatenate([triangles, triangles[:, ::-1]]), 8)))
        self.assertEqual(12, len(net._once(np.concatenate([triangles[:3, [2, 0, 1]], triangles]), 8)))

    def test_no_shape_at_all(self):
        for name, data, words in (("empty.stl", b"", "empty"), ("letter.stl", b"Dear Sir, here is no shape.\n" * 20, "is not an STL file"),
                                  ("none.stl", b"\0" * 84, "is not an STL"), ("half.stl", stl(*cube())[:300], "ends in the middle"),
                                  ("flat.obj", b"hello", "no triangles"), ("a.3mf", b"PK", "not a 3MF")):
            reply = self.bring(name, data, expect=False)
            self.assertIn(words, reply["error"], name)
            self.assertTrue(reply["hint"], name)

    def test_too_heavy_offers_a_lighter_copy(self):
        points, triangles = figure()
        with mock.patch.multiple(net, WORK_MAX=2000, LIGHT=1500), mock.patch.object(document, "_store", side_effect=lambda *a: "imports/x.npz"):
            reply = document.bring_in("heavy", "figure.stl", stl(points, triangles))
        self.assertEqual((False, "heavy", len(triangles)), (reply["ok"], reply["kind"], reply["triangles"]))
        self.assertAlmostEqual(1500, reply["lighter"], delta=60)
        from PIL import Image
        import base64
        for key in ("before", "after"):
            self.assertEqual((420, 320), Image.open(io.BytesIO(base64.b64decode(reply[key].split(",")[1]))).size)

    def test_a_packed_file_that_is_damaged_or_too_large(self):
        from forma_cad import service
        self.assertIn("did not arrive whole", self.bring("a.stl", gzip.compress(b"x" * 5000)[:-20], expect=False, packed="gzip")["error"])
        with mock.patch.object(service, "MAX_IMPORT_UNPACKED", 1000), self.assertRaisesRegex(InputError, "larger than"):
            service._unpacked(gzip.compress(b"x" * 5000))


class Memory(NetCase):
    def test_fifty_jobs_in_a_row(self):
        points, triangles = figure(5)
        self.bring("figure.stl", stl(points, triangles))

        def used() -> int:
            told = pathlib.Path(f"/proc/{self.service.process.pid}/status").read_text()
            return int(re.search(r"VmRSS:\s+(\d+)", told)[1]) // 1024
        jobs = [("hole", {"kind": "plain", "diameter": 5}), ("trim", {"origin": [0, 0, 0], "normal": [0, 0, 1]}), ("lighten", {"triangles": 5000}),
                ("resize", {"factor": [2, 2, 2]}), ("mirror", {"normal": [1, 0, 0], "origin": [50, 0, 0]})]
        sizes = []
        for number in range(25):
            kind, params = jobs[number % len(jobs)]
            self.op("feature.add", "b1", type=kind, params=params, transform={"pos": [number / 5, 0, 0]} if kind == "hole" else None)
            self.op("undo")
            sizes.append(used())
        # The first ones fill the caches: from then on it may not grow with every job.
        self.assertLess(sizes[-1] - sizes[9], 40, sizes)


if __name__ == "__main__":
    unittest.main()
