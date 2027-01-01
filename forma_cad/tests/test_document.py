"""The document of docs/CONTRACT.md, over a real service."""
from __future__ import annotations

import base64
import http.client
import json
import math
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import unittest
import unittest.mock

import numpy as np

from forma_cad import bodies, contract, geometry, ops, scene
from forma_cad.bodies import unpack
from forma_cad.tests.running_service import ROOT, RunningService


def box(*size, **more):
    return {"feature": {"type": "box", "params": {"size": list(size)}}, **more}


class Window(threading.Thread):
    """One open window: everything /forma/events says, in order."""

    def __init__(self, service: RunningService, project: str):
        super().__init__(daemon=True)
        self.heard: list[tuple[str, dict]] = []
        self.connection = http.client.HTTPConnection("127.0.0.1", service.port, timeout=30)
        self.connection.request("GET", f"/forma/events?project={project}")
        self.reply = self.connection.getresponse()
        self.start()
        self.wait(1)

    def run(self):
        name = None
        try:
            for line in self.reply:
                line = line.decode().strip()
                if line.startswith("event: "):
                    name = line[7:]
                elif line.startswith("data: "):
                    self.heard.append((name, json.loads(line[6:])))
        except (OSError, ValueError, AttributeError):
            pass

    def changes(self) -> list[dict]:
        return [data for name, data in self.heard if name == "change"]

    def wait(self, count: int, seconds: float = 10) -> None:
        until = time.monotonic() + seconds
        while len(self.heard) < count and time.monotonic() < until:
            time.sleep(0.01)
        if len(self.heard) < count:
            raise AssertionError(f"heard {len(self.heard)} of {count}: {self.heard}")


class DocumentCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = RunningService()
        cls.addClassCleanup(cls.service.stop)

    def setUp(self):
        self.project = self.id().rsplit(".", 1)[-1][:60]

    def op(self, op, body=None, *, expect=True, **args):
        extra = {key: args.pop(key) for key in ("actor", "label", "baseRev", "preview") if key in args}
        if "id_" in args:
            args["id"] = args.pop("id_")
        reply = self.service.post("/forma/document/op", {"project": self.project, "op": op, "args": args, **extra,
                                                         **({"body": body} if body else {})})
        self.assertEqual(expect, reply["ok"], reply)
        return reply

    def read(self, project=None, rev=None):
        return self.service.get(f"/forma/document?project={project or self.project}" + (f"&rev={rev}" if rev is not None else ""))

    def volume(self, body="b1", reply=None):
        return next(entry for entry in (reply or self.read())["bodies"] if entry["id"] == body)["measured"]["volume"]

    def mesh(self, entry, quality="fine"):
        which = f"preview={entry['preview']}" if "preview" in entry else f"rev={entry['rev']}"
        status, data = self.service.request(
            "GET", f"/forma/body/mesh?project={self.project}&body={entry['id']}&{which}&quality={quality}", raw=True)
        self.assertEqual(200, status, data[:300])
        return unpack(data)


def mesh_volume(mesh) -> float:
    a, b, c = (mesh["positions"][mesh["index"][:, k]].astype(float) for k in range(3))
    return float(np.einsum("ij,ij->", a, np.cross(b, c)) / 6)


class Events(DocumentCase):
    def test_two_windows_hear_a_person_and_an_agent_in_order_and_undo_crosses_between_them(self):
        windows = [Window(self.service, self.project) for _ in range(2)]
        self.assertEqual([("hello", {"rev": 0})] * 2, [window.heard[0] for window in windows])
        self.op("body.add", **box(40, 30, 10, name="Plate"), actor="person")
        self.op("feature.add", "b1", type="cylinder", params={"diameter": 6, "height": 20}, mode="cut", actor="agent",
                label="Drilled the hole")
        self.op("body.add", **box(5, 5, 5), actor="agent")
        self.op("body.update", "b2", transform={"pos": [0, 0, 30]}, actor="person")
        self.op("undo", actor="agent")          # the person's move
        self.op("undo", actor="person")         # the agent's box
        self.op("undo", actor="person")         # the agent's hole
        self.assertAlmostEqual(12000, self.volume(), places=2)
        self.op("redo", actor="agent")
        self.assertAlmostEqual(12000 - math.pi * 9 * 10, self.volume(), places=2)
        for window in windows:
            window.wait(9)
            self.assertEqual(windows[0].changes(), window.changes())
        self.assertEqual(
            [(1, "person", "Added Plate", ["b1"], []), (2, "agent", "Drilled the hole", ["b1"], []),
             (3, "agent", "Added a 5 x 5 x 5 mm box", ["b2"], []), (4, "person", "Moved Box", ["b2"], []),
             (5, "agent", "Undid: Moved Box", ["b2"], []), (6, "person", "Undid: Added a 5 x 5 x 5 mm box", [], ["b2"]),
             (7, "person", "Undid: Drilled the hole", ["b1"], []), (8, "agent", "Redid: Drilled the hole", ["b1"], [])],
            [(c["rev"], c["actor"], c["label"], c["changed"], c["removed"]) for c in windows[0].changes()])

    def test_a_window_that_stops_reading_holds_nobody_up(self):
        import socket
        asleep = socket.create_connection(("127.0.0.1", self.service.port))
        asleep.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
        asleep.sendall(f"GET /forma/events?project={self.project} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        self.op("body.add", **box(5, 5, 5))
        window = Window(self.service, self.project)
        started = time.monotonic()
        for number in range(40):
            self.op("body.update", "b1", name=f"n{number}", label="x" * 5000)
        self.assertLess(time.monotonic() - started, 5)
        window.wait(41)
        asleep.close()

    def test_a_change_by_another_program_is_heard(self):
        self.op("body.add", **box(5, 5, 5))
        window = Window(self.service, self.project)
        code = ("from forma_cad import document\n"
                f"document.open_document({self.project!r}).op('body.update', 'b1', {{'name': 'Cap'}}, actor='agent')")
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, timeout=60,
                       env={**os.environ, "GARY_DATA_DIR": str(self.service.data)})
        window.wait(2)
        self.assertEqual({"rev": 2, "actor": "agent", "label": "Renamed to Cap", "changed": ["b1"], "removed": []},
                         window.changes()[0])
        self.assertEqual("Cap", self.op("body.update", "b1", visible=False)["doc"]["bodies"][0]["name"])

    def test_long_work_says_so_and_a_reader_does_not_wait_for_it(self):
        self.op("body.add", **box(5, 5, 5))
        window = Window(self.service, self.project)
        slow = "import time\nfrom build123d import *\ndef gen_step():\n    time.sleep(3)\n    return Box(1, 2, 3)\n"
        thread = threading.Thread(target=lambda: self.op("body.add", script=slow, name="Slow", actor="agent"))
        thread.start()
        window.wait(2)
        started = time.monotonic()
        self.assertEqual(1, self.read()["doc"]["rev"])
        self.assertLess(time.monotonic() - started, 0.5)
        thread.join()
        window.wait(4)
        self.assertEqual([("progress", "start"), ("change", None), ("progress", "done")],
                         [(name, data.get("phase")) for name, data in window.heard[1:]])


class Bodies(DocumentCase):
    def test_a_change_to_one_body_among_twenty_builds_only_that_one(self):
        for number in range(20):
            self.op("body.add", **box(10 + number, 10, 10), transform={"pos": [0, 20 * number, 0]})
            self.op("feature.add", f"b{number + 1}", type="cylinder", params={"radius": 2, "height": 20}, mode="cut")
        before = {entry["id"]: entry for entry in self.read()["bodies"]}
        built = self.service.data / "projects" / self.project / ".build"
        folders = set(os.listdir(built))
        started = time.monotonic()
        reply = self.op("feature.update", "b7", id_="cylinder_014", params={"radius": 3})
        took = time.monotonic() - started
        self.assertEqual(["b7"], reply["changed"])
        self.assertEqual(["b7"], [entry["id"] for entry in reply["bodies"]])
        self.assertEqual({f"b7-{reply['rev']}"}, set(os.listdir(built)) - folders)
        after = {entry["id"]: entry for entry in self.read()["bodies"]}
        self.assertEqual({"b7"}, {key for key in after if after[key] != before[key]})
        self.assertAlmostEqual(16 * 100 - math.pi * 9 * 10, after["b7"]["measured"]["volume"], places=2)
        self.assertLess(took, 0.5)

    def test_only_what_follows_the_changed_step_is_built_again(self):
        from unittest import mock

        from forma_cad import document, paths, scene
        name = "_replay"
        self.addCleanup(shutil.rmtree, os.path.join(paths.PROJECTS_ROOT, name), True)
        doc = document.open_document(name)
        doc.op("body.add", args=box(40, 40, 10))
        for x in (-10, 0, 10):
            doc.op("feature.add", "b1", {"type": "hole", "params": {"diameter": 3}, "transform": {"pos": [x, 0, 5]}})
        with mock.patch.object(scene, "_make_primitive_shape", wraps=scene._make_primitive_shape) as made:
            doc.op("feature.update", "b1", {"id": "hole_003", "params": {"diameter": 4}})
        self.assertEqual(["hole_003", "hole_004"], [call.args[0].id for call in made.call_args_list])

    def test_moving_keeps_the_body_rev_and_builds_nothing(self):
        made = self.op("body.add", **box(10, 10, 10))["bodies"][0]
        moved = self.op("body.update", "b1", transform={"pos": [5, 0, 0], "rot": [0, 0, 90]})
        self.assertEqual(made["rev"], moved["bodies"][0]["rev"])
        self.assertEqual({"pos": [5, 0, 0], "rot": [0, 0, 90]}, moved["doc"]["bodies"][0]["transform"])
        self.assertEqual([-5, -5, -5], moved["bodies"][0]["measured"]["bbox_min"])

    def test_the_mesh_is_the_body(self):
        entry = self.op("body.add", **box(40, 30, 10))["bodies"][0]
        entry = self.op("feature.add", "b1", type="hole", params={"diameter": 8}, transform={"pos": [5, 0, 5]})["bodies"][0]
        fine, draft = self.mesh(entry), self.mesh(entry, "draft")
        self.assertAlmostEqual(1, mesh_volume(fine) / entry["measured"]["volume"], delta=0.001)
        self.assertGreater(len(fine["index"]), len(draft["index"]))
        self.assertEqual([face["id"] for face in entry["faces"]], [face["id"] for face in fine["header"]["faces"]])
        self.assertEqual({edge["id"] for edge in entry["edges"]}, {edge["id"] for edge in fine["header"]["edges"]})
        bore = next(face for face in entry["faces"] if face["surfaceType"] == "cylinder")
        self.assertAlmostEqual(4, bore["radius"])
        self.assertAlmostEqual(5, bore["axis"]["origin"][0])
        part = next(face for face in fine["header"]["faces"] if face["id"] == bore["id"])
        corners = fine["positions"][fine["index"][part["first"]:part["first"] + part["count"]].ravel()]
        np.testing.assert_allclose(4, np.hypot(corners[:, 0] - 5, corners[:, 1]), atol=1e-5)
        rims = [edge for edge in entry["edges"] if edge["curveType"] == "circle"]
        self.assertEqual([(4, True)] * 2, [(edge["radius"], edge["closed"]) for edge in rims])
        status, _ = self.service.request("GET", f"/forma/body/mesh?project={self.project}&body=b1&rev=99", raw=True)
        self.assertEqual(404, status)

    def test_combine_keeps_the_steps_of_both(self):
        self.op("body.add", **box(20, 20, 20), transform={"pos": [100, 0, 0], "rot": [0, 0, 90]})
        self.op("body.add", feature={"type": "cylinder", "params": {"radius": 3, "height": 50}}, name="Pin",
                transform={"pos": [100, 5, 0], "rot": [0, 90, 0]})
        reply = self.op("body.combine", "b1", **{"with": ["b2"], "mode": "cut"})
        self.assertEqual((["b1"], ["b2"]), (reply["changed"], reply["removed"]))
        self.assertAlmostEqual(8000 - math.pi * 9 * 20, self.volume(reply=reply), places=2)
        # The pin lies along the world's X at y = 5. The box is turned 90 degrees, so in its own frame
        # that is along Y at x = 5.
        bore = next(face for face in reply["bodies"][0]["faces"] if face["surfaceType"] == "cylinder")
        self.assertAlmostEqual(5, bore["axis"]["origin"][0], places=6)
        self.assertAlmostEqual(1, abs(bore["axis"]["dir"][1]), places=6)
        group = reply["doc"]["bodies"][0]["features"][1]
        self.assertEqual(("group", "Pin", 3), (group["type"], group["name"], group["params"]["_children"][0]["params"]["radius"]))
        self.assertEqual(["b1", "b2"], [body["id"] for body in self.op("undo")["doc"]["bodies"]])

    def test_a_hole_is_cut_out_and_comes_out_again_where_it_stood(self):
        self.op("body.add", **box(20, 20, 20), transform={"pos": [100, 0, 0], "rot": [0, 0, 90]})
        self.op("body.add", **box(20, 20, 20), transform={"pos": [130, 0, 0], "rot": [0, 0, 0]})
        place = {"pos": [115, 5, 0], "rot": [10, 80, 0]}
        self.op("body.add", feature={"type": "cylinder", "params": {"radius": 3, "height": 60}}, name="Pin", hole=True, transform=place)
        self.assertEqual([None, None, True], [body.get("hole") for body in self.read()["doc"]["bodies"]])
        self.op("batch", ops=[{"op": "body.combine", "body": "b1", "args": {"with": ["b3"], "mode": "cut", "keep": True}},
                              {"op": "body.combine", "body": "b2", "args": {"with": ["b3"], "mode": "cut"}}])
        self.assertLess(self.volume("b1"), 7600)
        reply = self.op("body.apart", "b1", **{"with": ["b2"]})
        found = self.read()["doc"]["bodies"]
        self.assertEqual(3, len(found))                     # the one hole through both is one hole again
        self.assertAlmostEqual(8000, self.volume("b1"), places=3)
        self.assertAlmostEqual(8000, self.volume("b2"), places=3)
        pin = found[2]
        self.assertEqual(("Pin", True), (pin["name"], pin["hole"]))
        for key in ("pos", "rot"):
            for want, got in zip(place[key], pin["transform"][key]):
                self.assertAlmostEqual(want, got, places=5)
        self.assertAlmostEqual(math.pi * 9 * 60, self.volume(pin["id"]), places=2)
        self.assertNotIn("error", reply)
        self.assertNotIn("hole", self.op("body.update", pin["id"], hole=False)["doc"]["bodies"][2])

    def test_duplicate_delete_and_an_id_is_never_used_twice(self):
        self.op("body.add", **box(1, 2, 3))
        self.assertAlmostEqual(6, self.volume("b2", self.op("body.duplicate", "b1")))
        self.op("body.delete", "b2")
        self.assertEqual(["b3"], self.op("body.add", **box(1, 1, 1))["changed"])

    def test_copies_are_counted_in_their_names(self):
        self.op("body.add", **box(1, 2, 3), name="Foot")
        for op, body in (("body.duplicate", "b1"), ("body.duplicate", "b2"), ("body.duplicate", "b1")):
            self.op(op, body)
        self.assertEqual(["Foot", "Foot copy 3", "Foot copy", "Foot copy 2"], [body["name"] for body in self.read()["doc"]["bodies"]])

    def test_paste_makes_what_was_copied_and_not_what_became_of_it(self):
        copied = self.op("body.add", **box(1, 2, 3), name="Foot", color="#112233")["bodies"][0]
        self.op("feature.update", "b1", id_="box_001", params={"size": [9, 9, 9]})
        note = [{"id": "b1", "rev": copied["rev"], "transform": {"pos": [20, 0, 0]}}]
        reply = self.op("body.paste", bodies=note)
        self.assertEqual((["b2"], "Pasted Foot"), (reply["changed"], reply["step"]["label"]))
        self.assertAlmostEqual(6, self.volume("b2", reply))
        made = reply["doc"]["bodies"][1]
        self.assertEqual(("Foot copy", "#112233", [20, 0, 0]), (made["name"], made["color"], made["transform"]["pos"]))
        # Cut out, it can still be put back, under its own name, and changed further.
        self.op("batch", ops=[{"op": "body.delete", "body": "b1"}, {"op": "body.delete", "body": "b2"}])
        self.assertEqual("Foot", self.op("body.paste", bodies=note)["doc"]["bodies"][0]["name"])
        self.assertAlmostEqual(60, self.volume("b3", self.op("feature.update", "b3", id_="box_001", params={"size": [10, 2, 3]})))
        self.assertEqual([], self.op("undo") and self.op("undo")["doc"]["bodies"])

    def test_paste_into_another_project_brings_the_files_along(self):
        self.op("body.add", **box(4, 5, 6), name="Foot")
        self.op("feature.add", "b1", type="hole", mode="cut", params={"diameter": 2, "depth": 0}, transform={"pos": [0, 0, 3]})
        self.op("body.add", script="from build123d import *\nwidth = 7\ndef gen_step():\n    return Box(width, 2, 2)\n", entry="gen_step", name="Bar")
        step = self.service.post("/forma/document/export", {"project": self.project, "bodies": ["b1"], "format": "step"})
        data = base64.b64encode(self.service.request("GET", step["url"], raw=True)[1]).decode()
        self.service.post("/forma/document/import", {"project": self.project, "filename": "bought.step", "data_b64": data})
        self.op("body.update", "b1", locked=True, visible=False)
        here = self.read()["bodies"]
        self.assertEqual(3, len(here))
        other = self.service.post("/forma/document/manage", {"do": "create", "name": "other"})["name"]
        self.addCleanup(self.service.post, "/forma/document/manage", {"do": "delete", "project": other})
        ask = {"project": other, "op": "body.paste", "args": {"from": self.project, "bodies": [{"id": one["id"], "rev": one["rev"]} for one in here]}}
        reply = self.service.post("/forma/document/op", ask)
        self.assertTrue(reply["ok"], reply)
        self.assertEqual([one["measured"] for one in here], [one["measured"] for one in reply["bodies"]])
        self.assertEqual("Pasted 3 bodies", reply["step"]["label"])
        self.assertEqual([(True, False)] * 3, [(body["visible"], body["locked"]) for body in reply["doc"]["bodies"]])
        # It stands on its own there: the project it came from can go.
        self.service.post("/forma/document/manage", {"do": "delete", "project": self.project})
        for body, op, args in (("b3", "feature.add", {"type": "hole", "mode": "cut", "params": {"diameter": 1, "depth": 0}, "transform": {"pos": [1, 1, 3]}}),
                               ("b2", "script.set", {"dimension": "width", "value": 8}), ("b1", "feature.update", {"id": "box_001", "params": {"size": [5, 5, 6]}})):
            reply = self.service.post("/forma/document/op", {"project": other, "op": op, "body": body, "args": args})
            self.assertTrue(reply["ok"], reply)
        refused = self.service.post("/forma/document/op", ask)
        self.assertEqual(("what was copied is no longer there", "Copy it again."), (refused["error"], refused["hint"]))

    def test_a_wrong_paste_is_refused(self):
        self.op("body.add", **box(1, 2, 3))
        for bodies, words in ((None, "a list"), ([], "a list"), (["b1"], "object"), ([{"id": "b9", "rev": 1}], "no longer there"),
                              ([{"id": "b1", "rev": 1, "size": 3}], "size"), ([{"id": "b1", "rev": 1}, {"id": "../b1", "rev": 1}], "no longer there")):
            self.assertIn(words, self.op("body.paste", expect=False, bodies=bodies)["error"])
        self.assertEqual(1, len(self.read()["bodies"]))

    def test_a_locked_body_stays_as_it_is(self):
        self.op("body.add", **box(1, 2, 3))
        self.op("body.update", "b1", locked=True)
        for op, args in (("body.delete", {}), ("body.update", {"transform": {"pos": [1, 0, 0]}}),
                         ("feature.update", {"id_": "box_001", "params": {"width": 9}})):
            self.assertIn("locked", self.op(op, "b1", expect=False, **args)["error"])
        self.op("body.update", "b1", locked=False)
        self.op("body.delete", "b1")


class Features(DocumentCase):
    def test_a_fillet_on_a_picked_edge_follows_the_box(self):
        entry = self.op("body.add", **box(20, 20, 10))["bodies"][0]
        edge = next(e for e in entry["edges"] if abs(e["start"][2] - e["end"][2]) > 9)
        reply = self.op("feature.add", "b1", type="fillet", params={"radius": 3}, target={"edges": [{"selector": edge["id"]}]})
        less = (4 - math.pi) / 4 * 9 * 10
        self.assertAlmostEqual(4000 - less, self.volume(reply=reply), places=2)
        reply = self.op("feature.update", "b1", id_="box_001", params={"length": 50})
        self.assertAlmostEqual(10000 - less, self.volume(reply=reply), places=2)

    def test_push_pull_suppress_reorder_and_rollback(self):
        entry = self.op("body.add", **box(10, 10, 10))["bodies"][0]
        top = next(face for face in entry["faces"] if face["normal"] == [0, 0, 1])
        self.assertAlmostEqual(1500, self.volume(reply=self.op(
            "feature.add", "b1", type="pushpull", params={"distance": 5}, target={"selector": top["id"]})))
        self.assertAlmostEqual(1500 - math.pi * 15, self.volume(reply=self.op(
            "feature.add", "b1", type="cylinder", params={"radius": 1, "height": 40}, mode="cut")), places=2)
        self.assertAlmostEqual(1000 - math.pi * 10, self.volume(reply=self.op(
            "feature.update", "b1", id_="pushpull_002", suppressed=True)), places=2)
        self.op("feature.update", "b1", id_="pushpull_002", suppressed=False)
        self.assertAlmostEqual(1000, self.volume(reply=self.op("body.update", "b1", rollback="box_001")))
        self.assertAlmostEqual(1500 - math.pi * 15, self.volume(reply=self.op("body.update", "b1", rollback=None)), places=2)
        self.op("feature.reorder", "b1", id_="cylinder_003", before="pushpull_002")
        self.assertEqual(["box_001", "cylinder_003", "pushpull_002"],
                         [f["id"] for f in self.read()["doc"]["bodies"][0]["features"]])
        self.assertAlmostEqual(1500, self.volume(reply=self.op("feature.delete", "b1", id_="cylinder_003")))

    def test_every_kind_of_hole(self):
        self.op("body.add", **box(40, 40, 10))
        bore = math.pi * 2 ** 2 * 10
        for params, gone in (({"diameter": 4}, bore), ({"diameter": 4, "depth": 6, "kind": "tapped", "size": "M5"}, bore * 0.6),
                             ({"diameter": 4, "depth": 5, "kind": "insert"}, bore / 2),
                             ({"diameter": 4, "kind": "counterbore", "cb_diameter": 8, "cb_depth": 3}, math.pi * (4 * 7 + 16 * 3)),
                             ({"diameter": 4, "kind": "countersink", "cs_diameter": 8, "cs_angle": 90},
                              math.pi * (4 * 8 + 2 * (16 + 8 + 4) / 3))):
            with self.subTest(params):
                reply = self.op("feature.add", "b1", type="hole", mode="cut", params=params, transform={"pos": [5, 5, 5]})
                self.assertAlmostEqual(16000 - gone, self.volume(reply=reply), places=2)
                self.op("undo")
        side = self.op("feature.add", "b1", type="hole", params={"diameter": 4}, transform={"pos": [20, 0, 0], "rot": [0, 90, 0]})
        self.assertAlmostEqual(16000 - math.pi * 4 * 40, self.volume(reply=side), places=2)
        self.assertIn("cb_diameter", self.op("feature.add", "b1", type="hole", expect=False,
                                             params={"kind": "counterbore", "diameter": 9, "cb_diameter": 5})["error"])


class Changes(DocumentCase):
    def test_a_refused_change_leaves_no_trace(self):
        self.op("body.add", **box(10, 10, 10))
        before = self.read()
        folder = self.service.data / "projects" / self.project
        text = (folder / "scene.json").read_text()
        for op, body, args, word in (
                ("body.add", None, {"feature": {"type": "box", "params": {"size": [1, 1, 1], "colour": 1}}}, "colour"),
                ("feature.add", "b1", {"type": "fillet", "params": {"size": 90}, "target": {"selector": "o1.e1"}}, "fillet"),
                ("feature.add", "b1", {"type": "cylinder", "params": {"radius": 90, "height": 90}, "mode": "cut"}, ""),
                ("feature.add", "b9", {"type": "box"}, "b9"),
                ("feature.update", "b1", {"id": "box_001", "params": {"width": -4}}, "width"),
                ("feature.delete", "b1", {"id": "box_001"}, "nothing"),
                ("body.update", "b1", {"transform": {"postion": [1, 2, 3]}}, "postion"),
                ("body.move", "b1", {}, "body.move"), ("undo", None, {"steps": 2}, "steps"),
                ("batch", None, {"ops": [{"op": "body.update", "body": "b1", "args": {"name": "X"}},
                                         {"op": "body.delete", "body": "b7"}]}, "b7")):
            with self.subTest(op, args=args):
                reply = self.service.post("/forma/document/op", {"project": self.project, "op": op, "body": body, "args": args})
                self.assertFalse(reply["ok"], reply)
                self.assertIn(word.lower(), reply["error"].lower())
        self.assertEqual(before, self.read())
        self.assertEqual(text, (folder / "scene.json").read_text())

    def test_several_at_once_are_one_step(self):
        reply = self.op("batch", ops=[{"op": "body.add", "args": box(10, 10, 10)}, {"op": "body.add", "args": box(5, 5, 5)},
                                      {"op": "body.update", "body": "b2", "args": {"transform": {"pos": [0, 0, 9]}}}])
        self.assertEqual((1, ["b1", "b2"]), (reply["rev"], reply["changed"]))
        self.assertEqual([], self.op("undo")["doc"]["bodies"])

    def test_an_older_rev_is_refused_with_409(self):
        self.op("body.add", **box(1, 1, 1))
        self.op("body.update", "b1", name="A")
        status, reply = self.service.request("POST", "/forma/document/op", {
            "project": self.project, "op": "body.update", "body": "b1", "args": {"name": "B"}, "baseRev": 1})
        self.assertEqual((409, 2, "conflict"), (status, reply["rev"], reply["kind"]))
        self.op("body.update", "b1", name="B", baseRev=2)

    def test_a_preview_saves_nothing(self):
        self.op("body.add", **box(10, 10, 10))
        window = Window(self.service, self.project)
        before = self.read()
        reply = self.op("feature.update", "b1", id_="box_001", params={"height": 25}, preview=True)
        self.assertAlmostEqual(2500, self.volume(reply=reply))
        self.assertAlmostEqual(2500, mesh_volume(self.mesh(reply["bodies"][0], "draft")), places=2)
        same = self.op("feature.update", "b1", id_="box_001", params={"height": 10}, preview=True)
        self.assertAlmostEqual(1000, mesh_volume(self.mesh(same["bodies"][0], "draft")), places=2)
        self.assertEqual(before, self.read())
        self.assertEqual(2, self.op("feature.update", "b1", id_="box_001", params={"height": 25})["rev"])
        window.wait(2)
        self.assertEqual(1, len(window.changes()))

    def test_restore_is_a_step_of_its_own(self):
        self.op("body.add", **box(10, 10, 10))
        self.op("feature.update", "b1", id_="box_001", params={"height": 20})
        self.op("body.add", **box(5, 5, 5))
        reply = self.op("restore", rev=1, actor="agent")
        self.assertEqual((4, "Went back to version 1", ["b1"], ["b2"]),
                         (reply["rev"], reply["step"]["label"], reply["changed"], reply["removed"]))
        self.assertAlmostEqual(1000, self.volume())
        self.assertEqual([4, 3, 2, 1, 0], [s["rev"] for s in self.service.get(f"/forma/history?project={self.project}")["steps"]])
        self.assertIn("already", self.op("restore", rev=1, expect=False)["error"])
        self.op("undo")
        self.assertEqual(2, len(self.read()["bodies"]))
        self.assertIn("no version 99", self.op("restore", rev=99, expect=False)["error"])
        self.assertIn("batch", self.op("batch", ops=[{"op": "restore", "args": {"rev": 1}}], expect=False)["error"])

    def test_the_history_says_sizes_and_sides(self):
        def said(*args, **more):
            return self.op("feature.add", "b1", *args, **more)["step"]["label"]
        self.op("body.add", **box(60, 40, 10))
        self.assertEqual("Added a 5 mm hole, top face", said(type="hole", params={"diameter": 5}, transform={"pos": [10, 0, 5]}))
        self.assertEqual("Added an M5 counterbored hole, top face",
                         said(type="hole", params={"size": "M5", "kind": "counterbore"}, transform={"pos": [-10, 0, 5]}))
        self.assertEqual("Cut an 8 x 30 mm cylinder out", said(type="cylinder", params={"diameter": 8, "height": 30}, mode="cut",
                                                                transform={"pos": [20, 10, 0]}))
        upright = [{"selector": edge["id"]} for edge in self.read()["bodies"][0]["edges"]
                   if edge["curveType"] == "line" and abs(edge["length"] - 10) < 1e-6 and abs(edge["center"][0]) == 30]
        self.assertEqual("Rounded 4 edges, 2.5 mm", said(type="fillet", params={"radius": 2.5}, target={"edges": upright}))
        self.assertEqual("Added Lug", said(type="box", params={"size": [5, 5, 20]}, name="Lug"))

    def test_history_looks_back_and_goes_back(self):
        self.op("body.add", **box(10, 10, 10))
        first = self.read()["bodies"][0]
        self.op("feature.update", "b1", id_="box_001", params={"height": 20}, actor="agent")
        self.op("body.update", "b1", name="Tall")
        steps = self.service.get(f"/forma/history?project={self.project}")["steps"]
        self.assertEqual([(3, "person", "Renamed to Tall"), (2, "agent", "Changed box"), (1, "person", "Added a 10 x 10 x 10 mm box"),
                          (0, "person", "New project")], [(s["rev"], s["actor"], s["label"]) for s in steps])
        self.assertEqual([first], self.read(rev=1)["bodies"])
        self.assertAlmostEqual(1000, mesh_volume(self.mesh(first)), places=2)
        reply = self.op("goto", rev=1)
        self.assertEqual((4, "Went back to: Added a 10 x 10 x 10 mm box", [first]), (reply["rev"], reply["step"]["label"], reply["bodies"]))
        self.assertTrue(reply["canRedo"])
        self.op("redo")
        self.assertEqual(404, self.service.request("GET", f"/forma/document?project={self.project}&rev=77")[0])

    def test_everything_is_still_there_after_a_restart_and_without_the_build_folder(self):
        self.op("body.add", **box(10, 10, 10))
        self.op("body.add", script="from build123d import *\nSIDE = 4\ndef gen_step():\n    return Box(SIDE, SIDE, SIDE)\n")
        self.op("feature.add", "b1", type="hole", params={"diameter": 2}, transform={"pos": [0, 0, 5]})
        before = self.read()
        shutil.rmtree(self.service.data / "projects" / self.project / ".build")
        code = ("import json; from forma_cad import document\n"
                f"d = document.open_document({self.project!r}); print(json.dumps([d.read(), d.op('undo')['step']]))")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, timeout=60, capture_output=True, text=True,
                             env={**os.environ, "GARY_DATA_DIR": str(self.service.data)}).stdout
        again, step = json.loads(out.splitlines()[-1])
        self.assertEqual({key: before[key] for key in again}, again)
        self.assertEqual("Undid: Added a 2 mm hole, top face", step["label"])


class Scripts(DocumentCase):
    CODE = ("from build123d import *\n\nWALL = 4  # Wall thickness\nLENGTH = 40.0\n\n\ndef gen_step():\n"
            "    part = Box(LENGTH, 20, WALL)\n    return part - Cylinder(2, 50)\n")

    def test_a_size_in_a_script(self):
        entry = self.op("body.add", script=self.CODE, name="Bracket", actor="agent")["bodies"][0]
        self.assertAlmostEqual(3200 - math.pi * 16, entry["measured"]["volume"], places=2)
        self.assertEqual([{"name": "WALL", "label": "Wall thickness", "value": 4, "line": 3},
                          {"name": "LENGTH", "label": "Length", "value": 40.0, "line": 4}], entry["script"]["dimensions"])
        self.assertEqual(["box", "hole"], [step["type"] for step in entry["script"]["features"]])
        reply = self.op("script.set", "b1", dimension="WALL", value=6)
        self.assertEqual(self.CODE.replace("WALL = 4", "WALL = 6"), reply["bodies"][0]["script"]["code"])
        self.assertAlmostEqual(4800 - math.pi * 24, self.volume(reply=reply), places=2)
        saved = self.service.data / "projects" / self.project / "source" / "bracket.py"
        self.assertIn("WALL = 6", saved.read_text())
        self.assertEqual(self.CODE, self.op("undo")["bodies"][0]["script"]["code"])
        self.assertEqual(self.CODE, saved.read_text())

    def test_a_script_that_fails_names_its_line_and_changes_nothing(self):
        self.op("body.add", script=self.CODE)
        reply = self.op("script.set", "b1", code=self.CODE.replace("Cylinder(2, 50)", "Cylinder(2, 50) / 0"), expect=False)
        self.assertIn("line 9", reply["error"])
        self.assertEqual(self.CODE, self.read()["bodies"][0]["script"]["code"])

    def test_a_script_is_combined_as_exact_geometry(self):
        self.op("body.add", **box(40, 20, 4))
        self.op("body.add", script=self.CODE)
        reply = self.op("body.combine", "b1", **{"with": ["b2"], "mode": "intersect"})
        self.assertAlmostEqual(3200 - math.pi * 16, self.volume(reply=reply), places=2)


class Projects(DocumentCase):
    def test_list_make_rename_copy_delete_and_picture(self):
        def manage(do, project=None, name=None):
            return self.service.post("/forma/document/manage", {"project": project, "do": do, "name": name})
        made = manage("create", name="My clip!")["name"]
        self.assertEqual("My-clip", made)
        self.assertEqual("My-clip-2", manage("create", name="My clip!")["name"])
        self.project = made
        self.op("body.add", **box(1, 2, 3))
        copied = manage("duplicate", made)["name"]
        self.assertAlmostEqual(6, self.volume(reply=self.read(copied)))
        self.assertEqual("Clip", manage("rename", copied, "Clip")["name"])
        self.assertEqual("Clip", self.read("Clip")["doc"]["name"])
        self.assertIn("already", manage("rename", "Clip", made)["error"])
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
        self.assertTrue(self.service.post("/forma/document/picture", {
            "project": made, "png_b64": base64.b64encode(png).decode()})["ok"])
        self.assertEqual((200, png), self.service.request("GET", f"/forma/document/picture?project={made}", raw=True))
        listed = {p["name"]: p for p in self.service.get("/forma/documents")["projects"]}
        self.assertEqual((1, True), (listed[made]["bodies"], listed[made]["picture"]))
        self.assertEqual((1, False), (listed["Clip"]["bodies"], listed["Clip"]["picture"]))
        manage("delete", "Clip")
        self.assertNotIn("Clip", [p["name"] for p in self.service.get("/forma/documents")["projects"]])

    def test_a_bought_part_comes_out_of_the_library(self):
        """One request, for a person and an agent alike. The project keeps its own copy, once."""
        parts = self.service.get("/forma/library")["parts"]
        bolt, mesh = (next((part for part in parts if part["file"].endswith(end)), None) for end in (".step", ".stl"))
        third = mesh or bolt                       # the public copy has no STL in its library
        source = f"library/{bolt['category']}/{bolt['file']}"
        added = self.op("body.add", source=source)
        self.op("body.add", source=source, name="Second one", transform={"pos": [50, 0, 0]})
        reply = self.op("body.add", source=f"library/{third['category']}/{third['file']}", name="Third one")
        self.assertEqual([bolt["name"][:1].upper() + bolt["name"][1:80], "Second one", "Third one"],
                         [body["name"] for body in reply["doc"]["bodies"]])
        self.assertEqual(1, added["rev"])
        kept = [body.get("source") or body["features"][0]["params"]["source"] for body in reply["doc"]["bodies"]]
        self.assertTrue(kept[0].startswith("imports/"), kept)
        self.assertEqual(kept[0], kept[1])
        original = pathlib.Path(__file__).parents[2] / "domains" / "marine" / "parts" / bolt["category"] / bolt["file"]
        self.assertAlmostEqual(ops.volume(geometry.load_shape(str(original))), self.volume(reply=added), places=2)
        self.assertGreater(reply["bodies"][0]["measured"]["volume"], 0)
        for wrong in ("library/no/such.step", "library/../../../README.md", "library/manifest.json", "library/"):
            refused = self.service.post("/forma/document/op", {"project": self.project, "op": "body.add", "args": {"source": wrong}})
            self.assertEqual((False, "bad_input"), (refused["ok"], refused["kind"]), refused)
            self.assertIn("library has no part", refused["error"])

    def test_parts_a_script_left_are_listed_and_opened_and_never_taken_away(self):
        import build123d as b
        folder = self.service.data / "projects" / self.project / "STEP"
        folder.mkdir(parents=True)
        b.export_step(b.Box(2, 3, 4), str(folder / f"{self.project}.step"))       # the name of the project's own export
        b.export_step(b.Box(5, 5, 5), str(folder / "Lid R2.step"))
        original = (folder / f"{self.project}.step").read_bytes()
        os.utime(folder / f"{self.project}.step", (1000, 1000))
        listed = lambda: next(p for p in self.service.get("/forma/documents")["projects"] if p["name"] == self.project)
        files = lambda: [file["source"] for file in self.service.get(f"/forma/document/files?project={self.project}")["files"]]
        self.assertEqual((0, 2), (listed()["bodies"], listed()["files"]))
        self.assertEqual(["STEP/Lid R2.step", f"STEP/{self.project}.step"], files())
        self.assertAlmostEqual(24, self.volume(reply=self.op("body.add", source=f"STEP/{self.project}.step")), places=3)
        self.assertAlmostEqual(125, self.volume("b2", self.op("body.add", source="STEP/Lid R2.step")), places=3)
        self.assertIn(original, [path.read_bytes() for path in folder.iterdir()])
        self.assertEqual((2, 2), (listed()["bodies"], listed()["files"]))
        self.service.request("GET", f"/forma/download?project={self.project}&format=step", raw=True)   # writes the export
        self.assertTrue((folder / f"{self.project}.step").is_file())
        self.assertEqual(2, len(files()))                                         # and that is no part of its own
        self.op("body.delete", "b2")
        self.assertFalse((folder / f"{self.project}.step").exists())
        self.assertEqual(2, len(files()))
        for wrong in ("STEP/../scene.json", "STEP/none.step", "STEP/"):
            refused = self.service.post("/forma/document/op", {"project": self.project, "op": "body.add", "args": {"source": wrong}})
            self.assertEqual((False, "bad_input"), (refused["ok"], refused["kind"]), refused)

    def test_a_long_build_has_no_limit_says_its_steps_and_can_be_stopped(self):
        """Cuts and adds in turn, so that every step is one of the kernel's own."""
        steps = [dict(id=f"s{i}", type="cylinder", params={"radius": 1 + i / 100, "height": 40}, mode="cut" if i % 2 else "add",
                      transform={"pos": [i % 10 * 5 - 22, i // 10 * 5 - 22, 0]}, name="", suppressed=False, target=None, children=[])
                 for i in range(40)]
        base = {**steps[0], "id": "base", "type": "box", "params": {"size": [60, 60, 10]}, "mode": "add", "transform": {}}
        folder = self.service.data / "projects" / self.project
        folder.mkdir(parents=True)
        (folder / "scene.json").write_text(json.dumps({"name": self.project, "next": 41, "features": [base, *steps]}))
        window = Window(self.service, self.project)
        replies = []
        opening = threading.Thread(target=lambda: replies.append(self.service.request("GET", f"/forma/document?project={self.project}")))
        opening.start()
        deadline = time.monotonic() + 60
        while not any("step" in (data.get("note") or "") for event, data in window.heard if event == "progress"):
            self.assertLess(time.monotonic(), deadline, window.heard)
            time.sleep(0.02)
        self.assertEqual(1, self.service.post("/forma/document/stop", {"project": self.project})["stopped"])
        opening.join(60)
        self.assertEqual("stopped", replies[0][1]["kind"], replies)
        self.assertGreater(self.volume(self.read()["doc"]["bodies"][0]["id"]), 36000)       # and it opens the next time

    def test_shapes_added_in_a_row_are_joined_at_once_and_measure_the_same(self):
        shapes = [scene.Feature(id=f"f{i}", type="box", params={"size": [10, 10, 10]}, transform={"pos": [i * 7, 0, 0]}) for i in range(6)]
        with unittest.mock.patch.object(ops, "boolean", side_effect=AssertionError("one at a time")):
            made = scene.evaluate(shapes, {})
        self.assertAlmostEqual(4500, ops.volume(made), places=6)       # 45 long: what overlaps counts once

    def test_a_step_file_comes_in_as_one_body_for_each_solid(self):
        import build123d as b
        lid, case = b.Pos(0, 0, 20) * b.Box(10, 10, 2), b.Box(10, 10, 10)
        lid.label, lid.color, case.label, case.color = "Lid", b.Color(1.0, 0, 0), "Case", b.Color(0, 0, 1.0)
        path = self.service.data / "both.step"
        b.export_step(b.Compound(label="Box", children=[lid, case]), str(path))
        reply = self.service.post("/forma/document/import", {
            "project": self.project, "filename": "both.step", "data_b64": base64.b64encode(path.read_bytes()).decode()})
        self.assertTrue(reply["ok"], reply)
        self.assertEqual([("Lid", "#ff0000", "import"), ("Case", "#0000ff", "import")],
                         [(body["name"], body["color"], body["kind"]) for body in reply["doc"]["bodies"]])
        self.assertEqual((1, [200, 1000]), (reply["rev"], [round(entry["measured"]["volume"], 3) for entry in reply["bodies"]]))
        self.assertEqual(19, reply["bodies"][0]["measured"]["bbox_min"][2])
        cut = self.op("feature.add", "b2", type="hole", params={"diameter": 2}, transform={"pos": [0, 0, 5]})
        self.assertEqual(["import", "hole"], [f["type"] for f in cut["doc"]["bodies"][1]["features"]])
        self.assertAlmostEqual(1000 - math.pi * 10, self.volume("b2", cut), places=2)


class OlderProjects(DocumentCase):
    """Version 1 projects, made by the scene.py that is still in use."""

    def older(self, name):
        project = scene.Project(str(self.service.data), name)
        project.add_feature("box", params={"size": [30, 20, 10]})
        project.add_feature("cylinder", params={"radius": 3, "height": 30}, mode="cut")
        edge = next(e for e in bodies.describe(scene.evaluate(project.features))["edges"] if e["length"] == 10)
        project.add_feature("fillet", params={"size": 2}, target={"selector": edge["id"]})
        return contract.measure_shape(scene.evaluate(project.features))

    def test_undo_and_redo_say_what_they_are_about(self):
        self.op("body.add", **box(20, 20, 10))
        moved = self.op("body.update", "b1", name="Foot", label="Named it Foot")
        self.assertEqual("Named it Foot", moved["undoes"])
        self.assertNotIn("redoes", moved)
        back = self.op("undo")
        self.assertEqual("Named it Foot", back["redoes"])
        first = self.op("undo")
        self.assertNotIn("undoes", first)

    def test_an_older_project_opens_upgrades_and_measures_the_same(self):
        measured = self.older(self.project)
        folder = self.service.data / "projects" / self.project
        old = (folder / "scene.json").read_bytes()
        opened = self.read()
        self.assertEqual((measured, old), (opened["bodies"][0]["measured"], (folder / "scene.json").read_bytes()))
        self.assertTrue(opened["canUndo"])
        reply = self.op("body.update", "b1", name="Block")
        self.assertEqual((old, 2), ((folder / "scene.v1.json").read_bytes(), json.loads((folder / "scene.json").read_text())["version"]))
        self.assertEqual(measured, reply["bodies"][0]["measured"])
        self.op("undo")
        self.assertAlmostEqual(6000 - math.pi * 90, self.volume(reply=self.op("undo")), places=2)

    def test_adopt_brings_older_bodies_into_one_document(self):
        measured = self.older("body-one"), self.older("body-two")
        before = (self.service.data / "projects" / "body-one" / "scene.json").read_bytes()
        reply = self.service.post("/forma/document/adopt", {
            "project": self.project, "from": ["body-one", "body-two"], "names": ["Left", "Right"], "colors": ["#112233"],
            "transforms": [None, {"pos": [50, 0, 0]}]})
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(list(measured), [entry["measured"] for entry in reply["bodies"]])
        self.assertEqual([("Left", "#112233", [0, 0, 0]), ("Right", "#2f7fd6", [50, 0, 0])],
                         [(b["name"], b["color"], b["transform"]["pos"]) for b in reply["doc"]["bodies"]])
        self.assertEqual(before, (self.service.data / "projects" / "body-one" / "scene.json").read_bytes())
        self.assertEqual([], self.op("undo")["doc"]["bodies"])
        self.assertNotIn("body-one", [p["name"] for p in self.service.get("/forma/documents")["projects"]])


class Unnamed(DocumentCase):
    """Edges and faces that have no lasting name are kept by where they are."""

    def edges(self, wanted):
        return [{"selector": edge["id"]} for edge in self.read()["bodies"][0]["edges"] if wanted(edge)]

    def test_a_chamfer_after_a_fillet(self):
        self.op("body.add", **box(60, 40, 10))
        upright = self.edges(lambda edge: abs(edge["start"][2] - edge["end"][2]) > 9)
        self.assertEqual(4, len(upright))
        self.op("feature.add", "b1", type="fillet", params={"radius": 3}, target={"edges": upright})
        top = self.edges(lambda edge: abs(edge["start"][2] - 5) < 1e-6 and abs(edge["end"][2] - 5) < 1e-6)
        self.assertEqual(8, len(top))
        reply = self.op("feature.add", "b1", type="chamfer", params={"distance": 1}, target={"edges": top})
        # Off the straight sides goes half a square mm along 54 and 34 mm, twice each; off the four corners together
        # what a cone from radius 3 to 2 leaves of a disc 1 mm high.
        lost = 54 + 34 + math.pi * (9 - (9 + 6 + 4) / 3)
        self.assertAlmostEqual((2400 - (4 - math.pi) * 9) * 10 - lost, reply["bodies"][0]["measured"]["volume"], places=2)
        # A change of width underneath builds both again on the same edges.
        reply = self.op("feature.update", "b1", id_="box_001", params={"size": [62, 40, 10]})
        self.assertAlmostEqual((2480 - (4 - math.pi) * 9) * 10 - lost - 2, reply["bodies"][0]["measured"]["volume"], places=2)

    def test_a_free_form_face_has_a_short_name(self):
        """And one that an older file calls by the kernel's own word is still found."""
        loft = scene._make_primitive_shape(scene.feature_from_dict({"id": "a", "type": "loft", "params": {}}))
        faces = geometry.enumerate_faces(loft)
        self.assertLessEqual({"bspline"}, {face.surface_type for face in faces})
        self.assertFalse([face.surface_type for face in faces if "GeomAbs" in face.surface_type])
        skin = next(face for face in faces if face.surface_type == "bspline")
        old = {"center": list(skin.center), "surfaceType": "GeomAbs_SurfaceType.GeomAbs_BSplineSurface", "area": skin.area}
        self.assertLess(geometry._fingerprint_distance(skin, old), 1e-6)

    def test_a_push_on_a_slanted_face(self):
        turn, lean = math.radians(10), math.pi * 100 / math.cos(math.radians(10))
        self.op("body.add", feature={"type": "cylinder", "params": {"diameter": 20, "height": 10}})
        reply = self.op("feature.add", "b1", type="box", params={"size": [40, 40, 10]}, mode="cut",
                        transform={"pos": [5 * math.sin(turn), 0, 2 + 5 * math.cos(turn)], "rot": [0, 10, 0]})
        before = reply["bodies"][0]["measured"]["volume"]
        self.assertAlmostEqual(math.pi * 100 * 7, before, places=2)
        (slanted,) = [face for face in self.read()["bodies"][0]["faces"] if face["normal"] and 0 < face["normal"][2] < 0.999]
        reply = self.op("feature.add", "b1", type="pushpull", params={"distance": 1}, target={"selector": slanted["id"]})
        self.assertAlmostEqual(before + lean, reply["bodies"][0]["measured"]["volume"], places=2)


class KernelLists(unittest.TestCase):
    def test_a_kernel_list_read_the_quick_way_holds_the_same(self):
        """`list()` takes 0.4 ms over a kernel list; with one for each edge, a mesh file of 5,000 triangles waited 5 s."""
        from forma_cad import occt, ops
        given = occt.ShapeList()
        for size in (1, 2, 3):
            given.Append(ops.make_primitive("box", {"size": [size, 1, 1]}))
        found = occt.items(given)
        self.assertEqual([True] * 3, [one.IsSame(other) for one, other in zip(found, list(given), strict=True)])
        self.assertEqual(3, given.Size())        # reading leaves the list as it was
        self.assertEqual([], occt.items(occt.ShapeList()))


class KernelCrash(DocumentCase):
    def test_a_step_that_crashes_the_kernel_changes_nothing(self):
        """These two rims bring the kernel down. The service used to go with it. At 1 mm each is now cut by itself."""
        self.op("body.add", feature={"type": "box", "params": {"size": [90, 30, 20]}})
        for kind, params, place in (
                ("cone", {"radius1": 5, "radius2": 0, "height": 10}, {"pos": [40, -15, 10], "rot": {"y": 90}}),
                ("hole", {"diameter": 5, "depth": 0}, {"pos": [-12.5, -10, 10]}),
                ("cone", {"radius1": 5, "radius2": 2.5, "height": 10}, {"pos": [37.5, -12.5, 0], "rot": {"x": 180}})):
            self.op("feature.add", "b1", type=kind, params=params, mode="cut", transform=place)
        before = self.read()
        rims = [edge for edge in before["bodies"][0]["edges"]
                if edge["curveType"] == "circle" and min(math.dist(edge["center"], place) for place in ((-12.5, -10, -10), (35, -11.8, 6.8))) < 0.1]
        self.assertEqual(2, len(rims))
        reply = self.op("feature.add", "b1", type="fillet", params={"size": 5}, target={"edges": [{"selector": rim["id"]} for rim in rims]}, expect=False)
        self.assertEqual(("crashed", "the CAD kernel crashed over this step, so nothing was changed"), (reply["kind"], reply["error"]))
        self.assertEqual(before["doc"]["rev"], self.read()["doc"]["rev"])
        self.op("feature.add", "b1", type="hole", params={"diameter": 4, "depth": 0}, mode="cut", transform={"pos": [0, 5, 10]})
        self.op("feature.add", "b1", type="fillet", params={"size": 1}, target={"edges": [{"selector": rim["id"]} for rim in rims]})


class LaterStepsFollow(DocumentCase):
    """Holes and sketches stay in their face, bevels on their edges. A plate made thicker used to close over its holes,
    and its bevel jumped to the edge that was nearest then."""

    HOLE = math.pi * 2.5 ** 2

    def hole(self, pos, rot=None, **params):
        return self.op("feature.add", "b1", type="hole", params={"diameter": 5, **params},
                       transform={"pos": pos, **({"rot": rot} if rot else {})})

    def places(self):
        body = self.read()["doc"]["bodies"][0]
        return [step["transform"]["pos"] for step in body["features"] if step["type"] == "hole"]

    def test_when_the_plate_gets_thicker_and_wider(self):
        self.op("body.add", **box(60, 40, 10))
        self.hole([10, 0, 5])
        self.hole([-10, 0, 5], depth=4)
        self.hole([0, 10, -5], [180, 0, 0], depth=3)
        self.hole([30, 0, 0], [0, 90, 0], depth=6)
        reply = self.op("feature.update", "b1", id_="box_001", params={"size": [70, 40, 16]})
        self.assertEqual("Changed box, 4 holes moved with it", reply["step"]["label"])
        np.testing.assert_allclose(self.places(), [[10, 0, 8], [-10, 0, 8], [0, 10, -8], [35, 0, 0]], atol=1e-9)
        self.assertAlmostEqual(70 * 40 * 16 - self.HOLE * (16 + 4 + 3 + 6), self.volume(), places=1)
        self.op("undo")
        self.assertAlmostEqual(60 * 40 * 10 - self.HOLE * (10 + 4 + 3 + 6), self.volume(), places=1)

    def test_a_place_sent_after_the_size_counts(self):
        """The studio sends the holes' new places itself, in the same batch. They are not moved twice."""
        self.op("body.add", **box(60, 40, 10))
        self.hole([10, 0, 5], depth=4)
        self.op("batch", ops=[{"op": "feature.update", "body": "b1", "args": {"id": "box_001", "params": {"size": [60, 40, 16]}}},
                              {"op": "feature.update", "body": "b1", "args": {"id": "hole_002", "transform": {"pos": [10, 0, 8]}}}])
        self.assertEqual([[10, 0, 8]], self.places())
        self.assertAlmostEqual(60 * 40 * 16 - self.HOLE * 4, self.volume(), places=1)

    def side(self, kind="plane", way=None, body=0):
        found = [face for face in self.read()["bodies"][body]["faces"] if face["surfaceType"] == kind and (way is None or np.dot(face["normal"], way) > 0.99)]
        return {"selector": found[0]["id"]}

    def test_a_pulled_side_stays_on_its_side(self):
        self.op("body.add", **box(20, 20, 20))
        both = {"faces": [self.side(way=[0, 0, 1]), self.side(way=[1, 0, 0])]}
        self.op("feature.add", "b1", type="pushpull", params={"distance": 2, "how": "follow"}, target=both)
        self.assertAlmostEqual(22 * 22 * 20, self.volume(), places=2)
        self.hole([0, 0, 12], depth=4)
        self.op("feature.update", "b1", id_="box_001", params={"size": [30, 20, 24]})
        self.assertAlmostEqual(32 * 20 * 26 - self.HOLE * 4, self.volume(), places=1)
        self.op("body.add", feature={"type": "cylinder", "params": {"radius": 10, "height": 20}})
        self.op("feature.add", "b2", type="pushpull", params={"distance": 2, "how": "follow"}, target=self.side("cylinder", body=1))
        self.assertAlmostEqual(math.pi * 144 * 20, self.volume("b2"), places=2)
        self.op("feature.update", "b2", id_=self.read()["doc"]["bodies"][1]["features"][0]["id"], params={"radius": 15, "height": 30})
        self.assertAlmostEqual(math.pi * 289 * 30, self.volume("b2"), places=2)

    def corner(self, *at, body="b1", before=None, **params):
        return self.op("feature.add", body, type="reshape", params=params, target={"corners": [{"at": list(one)} for one in at]}, **({"before": before} if before else {}))

    def test_a_corner_stays_pulled(self):
        self.op("body.add", **box(20, 20, 20))
        self.assertEqual("Moved a corner", self.corner((10, 10, 10), by=[5, 5, 5])["step"]["label"])
        self.assertAlmostEqual(10000, self.volume(), places=2)
        self.op("feature.update", "b1", id_="box_001", params={"size": [40, 20, 20]})
        step = self.read()["doc"]["bodies"][0]["features"][1]
        self.assertEqual([{"at": [20, 10, 10]}], step["target"]["corners"])
        self.assertAlmostEqual(16000 + 5 * (400 + 800 + 800) / 3, self.volume(), places=2)
        self.op("undo")
        self.op("feature.update", "b1", id_=step["id"], params={"by": [0, 0, 6]})
        self.assertAlmostEqual(8000 + 400 * 6 / 3, self.volume(), places=2)

    def test_a_side_made_smaller_follows_the_box(self):
        self.op("body.add", **box(20, 20, 20))
        around = [(-10, -10), (10, -10), (10, 10), (-10, 10)]
        self.assertEqual("Moved 4 corners", self.corner(*((x, y, 10) for x, y in around), to=[[x / 2, y / 2, 10] for x, y in around])["step"]["label"])
        self.assertAlmostEqual(4666.667, self.volume(), places=2)
        self.op("feature.update", "b1", id_="box_001", params={"size": [20, 20, 40]})
        self.assertAlmostEqual(2 * 4666.667, self.volume(), places=2)

    def test_what_is_on_a_moved_side_goes_with_it(self):
        self.op("body.add", **box(40, 40, 10))
        around = [(-20, -20, 5), (20, -20, 5), (20, 20, 5), (-20, 20, 5)]
        lifted = self.corner(*around, by=[0, 0, 4])["doc"]["bodies"][0]["features"][1]["id"]
        self.hole([5, 0, 9], depth=4)
        edge = next(one for one in self.read()["bodies"][0]["edges"] if np.allclose(one["center"], [20, 0, 9]))
        self.op("feature.add", "b1", type="fillet", params={"size": 2}, target={"edges": [{"selector": edge["id"]}]})
        rest = self.HOLE * 4 + (4 - math.pi) * 40
        self.assertAlmostEqual(1600 * 14 - rest, self.volume(), places=1)
        self.op("feature.update", "b1", id_=lifted, params={"by": [0, 0, 8]})
        self.assertAlmostEqual(1600 * 18 - rest, self.volume(), places=1)
        self.op("feature.update", "b1", id_="box_001", params={"size": [50, 40, 10]})
        self.assertAlmostEqual(2000 * 18 - rest, self.volume(), places=1)

    def test_a_corner_goes_before_the_round_that_is_on_it(self):
        self.op("body.add", **box(20, 20, 20))
        self.op("feature.add", "b1", type="fillet", params={"size": 2}, target={"edges": [{"selector": edge["id"]} for edge in self.read()["bodies"][0]["edges"]]})
        self.hole([0, 0, 10], depth=4)
        self.op("feature.add", "b1", expect=False, type="reshape", params={"by": [0, 0, 4]}, target={"corners": [{"at": [8, 8, 10]}]})
        round_id = self.read()["doc"]["bodies"][0]["features"][1]["id"]
        for by in ([0, 0, 4], [4, 0, 0], [-4, 0, 0]):
            self.corner((8, 8, 10), by=by, before=round_id)
            body = self.read()["doc"]["bodies"][0]
            self.assertEqual(["box", "reshape", "fillet", "hole"], [step["type"] for step in body["features"]])
            self.assertEqual([{"at": [10, 10, 10]}], body["features"][1]["target"]["corners"])
            # The hole is four deep from the highest place of its rim, so on a side that leans it takes a little less.
            self.assertAlmostEqual((8345.8 if max(by) > 0 else 7256.5) - self.HOLE * 4, self.volume(), delta=1 if by[2] == 0 else 25, msg=str(by))
            self.assertAlmostEqual(12 if by[2] else 10, body["features"][3]["transform"]["pos"][2], delta=0.6)
            floor = body["features"][3]["transform"]["pos"][2] - 4
            rim = [edge for edge in self.read()["bodies"][0]["edges"] if np.hypot(*edge["center"][:2]) < 2.6 and edge["center"][2] > floor + 1 and edge["curveType"] != "line"]
            self.assertTrue(rim, "it is open at the top")
            self.op("undo")

    def edge(self, *middle):
        return {"selector": min(self.read()["bodies"][0]["edges"], key=lambda one: math.dist(one["center"], middle))["id"]}

    def test_a_round_knows_its_step_and_becomes_a_bevel(self):
        self.op("body.add", **box(20, 20, 20))
        self.op("feature.add", "b1", type="fillet", params={"size": 2, "only": True}, target={"edges": [self.edge(10, 10, 0), self.edge(-10, -10, 0)]})
        self.op("feature.add", "b1", type="chamfer", params={"size": 1, "size2": 2, "only": True}, target={"edges": [self.edge(10, -2, 10)]})
        self.hole([0, 0, 10], depth=4)
        steps, faces = self.read()["doc"]["bodies"][0]["features"], self.read()["bodies"][0]["by"]
        self.assertEqual([(steps[1]["id"], 0, [10, 10, 0]), (steps[1]["id"], 1, [-10, -10, 0])], sorted(((one["step"], one["edge"], one["at"]) for one in faces.values() if one["step"] == steps[1]["id"]), key=lambda one: one[1]))
        self.assertEqual({0}, {one["edge"] for one in faces.values() if one["step"] == steps[2]["id"]})
        rest = 1 * 18 + self.HOLE * 4          # the bevel between the end and the round
        self.assertAlmostEqual(8000 - 2 * 20 * (4 - math.pi) - rest, self.volume(), delta=0.7)
        label = self.op("feature.update", "b1", id_=steps[1]["id"], type="chamfer")["step"]["label"]
        self.assertIn("Changed", label)
        changed = self.read()["doc"]["bodies"][0]["features"][1]
        self.assertEqual(("chamfer", {"size": 2, "only": True}), (changed["type"], changed["params"]))
        self.assertAlmostEqual(8000 - 2 * 20 * 2 - rest, self.volume(), delta=0.7)
        self.op("feature.update", "b1", id_=steps[1]["id"], target={"edges": changed["target"]["edges"][:1]})
        self.assertAlmostEqual(8000 - 20 * 2 - rest, self.volume(), delta=0.7)
        self.op("feature.update", "b1", expect=False, id_=steps[0]["id"], type="cylinder")

    def test_a_round_that_came_with_a_file_is_taken_off(self):
        import build123d as b
        made = b.Box(40, 30, 10) - b.Pos(5, 0, 0) * b.Cylinder(3, 10)
        made = b.fillet(made.edges().filter_by(b.Axis.Z).filter_by(b.GeomType.LINE).sort_by(b.Axis.X)[-2:], 4)
        folder = pathlib.Path(self.service.data) / "projects" / self.project / "STEP"
        folder.mkdir(parents=True, exist_ok=True)
        b.export_step(made, str(folder / "plate.step"))
        self.op("body.add", source="STEP/plate.step")
        whole, hole, corner = 12000, 90 * math.pi, (4 - math.pi) * 4 * 10
        self.assertAlmostEqual(whole - hole - 2 * corner, self.volume(), places=2)
        def take(*middle):
            face = min((one for one in self.read()["bodies"][0]["faces"] if one["surfaceType"] == "cylinder"), key=lambda one: math.dist(one["center"], middle))
            self.assertEqual("Took a side off", self.op("feature.add", "b1", type="without", target={"faces": [{"selector": face["id"]}]})["step"]["label"])
        take(19, 14, 0)
        self.assertAlmostEqual(whole - hole - corner, self.volume(), places=2)
        take(5, 0, 0)
        self.assertAlmostEqual(whole - corner, self.volume(), places=2)

    def test_corners_that_cannot_be(self):
        self.op("body.add", **box(20, 20, 20))
        for wrong in ({"by": [1, 0, 0], "to": [[1, 1, 1]]}, {}, {"by": [1, 0]}, {"to": [[1, 1, 1], [2, 2, 2]]}):
            reply = self.op("feature.add", "b1", expect=False, type="reshape", params=wrong, target={"corners": [{"at": [10, 10, 10]}]})
            self.assertEqual("bad_input", reply["kind"], reply)
        self.assertFalse(self.op("feature.add", "b1", expect=False, type="reshape", params={"by": [1, 0, 0]}, target={"corners": [{"at": [3, 3, 3]}]})["ok"])

    def test_a_pull_without_a_choice_is_straight(self):
        self.op("body.add", feature={"type": "wedge", "params": {"size": [20, 20, 20]}})
        before = self.volume()
        slope = next(face for face in self.read()["bodies"][0]["faces"] if face["normal"] and max(map(abs, face["normal"])) < 0.99)
        self.op("feature.add", "b1", type="pushpull", params={"distance": 3}, target={"selector": slope["id"]})
        self.assertAlmostEqual(before + 3 * slope["area"], self.volume(), places=2)

    def test_when_the_shape_moves_and_when_a_pushed_face_goes_further(self):
        self.op("body.add", feature={"type": "cylinder", "params": {"diameter": 40, "height": 10}})
        (top,) = [face for face in self.read()["bodies"][0]["faces"] if face["normal"] and face["normal"][2] > 0.99]
        self.op("feature.add", "b1", type="pushpull", params={"distance": 2}, target={"selector": top["id"]})
        self.hole([5, 0, 7], depth=4)
        self.op("feature.update", "b1", id_="pushpull_002", params={"distance": 6})
        self.assertEqual([[5, 0, 11]], self.places())
        self.op("feature.update", "b1", id_="cylinder_001", params={"height": 14})
        self.assertEqual([[5, 0, 13]], self.places())
        self.assertAlmostEqual(math.pi * 400 * 20 - self.HOLE * 4, self.volume(), places=1)
        # The floor of a pocket is a face too.
        self.op("body.add", **box(40, 40, 20))
        self.op("feature.add", "b2", type="box", params={"size": [20, 20, 10]}, mode="cut", transform={"pos": [0, 0, 10]})
        self.op("feature.add", "b2", type="hole", params={"diameter": 5, "depth": 3}, transform={"pos": [0, 0, 5]})
        pocket, drilled = (step["id"] for step in self.read()["doc"]["bodies"][1]["features"][1:])
        self.op("feature.update", "b2", id_=pocket, params={"size": [20, 20, 16]})
        self.assertAlmostEqual(40 * 40 * 20 - 20 * 20 * 8 - self.HOLE * 3, self.volume("b2"), places=1)
        # Something that has nothing to do with the hole leaves it where it is.
        self.op("feature.update", "b1", id_="cylinder_001", params={"diameter": 50})
        self.assertEqual([[5, 0, 13]], self.places())

    SQUARE = {"op": "extrude", "profiles": [[[-5, -5], [5, -5], [5, 5], [-5, 5]]]}

    def edges(self, wanted):
        return {"edges": [{"selector": edge["id"]} for edge in self.read()["bodies"][0]["edges"] if wanted(edge)]}

    def slanted(self):
        """The middles of the faces that a bevel makes."""
        return sorted(tuple(round(v, 3) + 0.0 for v in face["center"]) for face in self.read()["bodies"][0]["faces"]
                      if face["surfaceType"] == "cone" or face["normal"] and max(map(abs, face["normal"])) < 0.99)

    def test_a_bevel_stays_on_the_top_edge(self):
        self.op("body.add", **box(60, 40, 10), transform={"pos": [0, 0, 5]})
        self.op("feature.add", "b1", type="fillet", params={"radius": 3},
                target=self.edges(lambda edge: abs(edge["start"][2] - edge["end"][2]) > 9))
        self.op("feature.add", "b1", type="chamfer", params={"distance": 1},
                target=self.edges(lambda edge: abs(edge["start"][2] - 5) < 1e-6 and abs(edge["end"][2] - 5) < 1e-6))
        # Up from the bed, so that the bottom edges are nearer to where the top ones were.
        self.op("feature.update", "b1", id_="box_001", params={"size": [60, 40, 40]}, transform={"pos": [0, 0, 15]})
        self.assertEqual({34.5}, {round(at[2], 1) for at in self.slanted()})
        self.op("feature.update", "b1", id_="box_001", params={"size": [200, 150, 5]}, transform={"pos": [30, 0, -2.5]})
        self.assertEqual({-0.5}, {round(at[2], 1) for at in self.slanted()})
        self.assertEqual(8, len(self.slanted()))
        rounded = 200 * 150 - (4 - math.pi) * 9
        self.assertAlmostEqual(rounded * 5 - (194 + 144 + math.pi * (9 - 19 / 3)), self.volume(), places=1)

    def test_a_bevel_goes_with_its_hole(self):
        self.op("body.add", **box(80, 40, 10))
        for x in (-20, 0):
            self.hole([x, 0, 5])
        self.op("feature.add", "b1", type="chamfer", params={"distance": 1}, target=self.edges(
            lambda edge: edge["curveType"] == "circle" and abs(edge["center"][0]) < 1e-6 and edge["center"][2] > 4))
        self.op("feature.update", "b1", id_="hole_003", transform={"pos": [25, 3, 5]})      # -20 is nearer to 0 than 25 is
        self.assertEqual([(25, 3)], [at[:2] for at in self.slanted()])
        self.op("feature.update", "b1", id_="box_001", params={"size": [80, 40, 30]})
        ((x, y, z),) = self.slanted()
        self.assertEqual((25, 3), (x, y))
        self.assertGreater(z, 14)

    def test_sketches_and_what_stands_on_them(self):
        """Plate, a drawn boss on it, a hole in the boss, a drawn pocket on the plate's side."""
        self.op("body.add", **box(60, 40, 10))
        up = {"origin": [10, 0, 5], "normal": [0, 0, 1], "xdir": [1, 0, 0]}
        self.op("feature.add", "b1", type="sketch", params={**self.SQUARE, "plane": up, "amount": 8})
        self.hole([10, 0, 13], depth=6)
        side = {"origin": [-30, 0, 0], "normal": [-1, 0, 0], "xdir": [0, 1, 0]}
        flat = {"op": "extrude", "profiles": [[[-3, -2], [3, -2], [3, 2], [-3, 2]]]}
        self.op("feature.add", "b1", type="sketch", params={**flat, "plane": side, "amount": -4}, mode="cut")
        small = 60 * 40 * 10 + 100 * 8 - self.HOLE * 6 - 24 * 4
        self.assertAlmostEqual(small, self.volume(), places=1)
        reply = self.op("feature.update", "b1", id_="box_001", params={"size": [70, 40, 16]})
        self.assertEqual("Changed box, 1 hole and 2 sketches moved with it", reply["step"]["label"])
        self.assertAlmostEqual(small + (70 * 16 - 60 * 10) * 40, self.volume(), places=1)
        self.assertEqual(16, reply["bodies"][0]["measured"]["bbox_max"][2])
        # The boss itself gets higher: only its hole goes along.
        sketch = self.read()["doc"]["bodies"][0]["features"][1]["id"]
        reply = self.op("feature.update", "b1", id_=sketch, params={"amount": 12})
        self.assertEqual("Changed sketch, 1 hole moved with it", reply["step"]["label"])
        self.assertEqual([[10, 0, 20]], self.places())
        self.assertAlmostEqual(small + (70 * 16 - 60 * 10) * 40 + 400, self.volume(), places=1)

    def test_on_a_turned_shape(self):
        turn, height = math.radians(30), 10
        self.op("body.add", feature={"type": "box", "params": {"size": [40, 40, height]}, "transform": {"rot": [0, 30, 0]}})
        self.hole([5 * math.sin(turn), 0, 5 * math.cos(turn)], [0, 30, 0], depth=4)
        self.op("feature.update", "b1", id_="box_001", params={"size": [40, 40, 18]})
        np.testing.assert_allclose(self.places(), [[9 * math.sin(turn), 0, 9 * math.cos(turn)]], atol=1e-5)
        self.assertAlmostEqual(40 * 40 * 18 - self.HOLE * 4, self.volume(), places=1)

    def test_a_chain_of_changes_ends_where_a_fresh_part_does(self):
        """Forty changes of size, up and down, with a bevel, a boss and holes on top of each other."""
        import random
        dice = random.Random(7)
        size = [60, 40, 10]
        self.op("body.add", **box(*size))
        self.hole([-15, 5, 5])
        self.hole([-15, -8, 5], depth=3)
        self.op("feature.add", "b1", type="chamfer", params={"distance": 0.5}, target=self.edges(
            lambda edge: edge["curveType"] == "circle" and edge["center"][1] > 0 and edge["center"][2] > 4))
        self.op("feature.add", "b1", type="sketch", params={
            **self.SQUARE, "amount": 6, "plane": {"origin": [12, 0, 5], "normal": [0, 0, 1], "xdir": [1, 0, 0]}})
        self.hole([12, 0, 11], depth=5)
        extra = self.volume() - (24000 - self.HOLE * 10)
        # The body goes there in steps and back, and each time only the plate may have changed.
        for number in range(40):
            size = [dice.choice([50, 60, 75, 120]), dice.choice([32, 40, 90]), dice.choice([6, 10, 14, 45])]
            self.op("feature.update", "b1", id_="box_001", params={"size": size})
            thick = size[2]
            self.assertAlmostEqual(math.prod(size) - self.HOLE * thick + extra, self.volume(), places=1, msg=f"change {number}: {size}")
        self.assertEqual([thick / 2, thick / 2, thick / 2 + 6], [place[2] for place in self.places()])


if __name__ == "__main__":
    unittest.main()
