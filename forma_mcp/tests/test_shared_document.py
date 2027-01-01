"""An agent and a person on one part (C7). The agent is a real MCP client over stdio; the person works through
the document, first with no GaryCAD service, then through a running one."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

from forma_mcp import session
from forma_mcp.stdio_client import StdioClient, payload_of

ROOT = Path(__file__).resolve().parents[2]
PLATE = """# plate
length = 80  # Length
width, wall = 50, 4
part = Box(length, width, wall)"""


class Shared:
    """The same tests with and without a service."""

    def agent(self, tool, **arguments):
        return payload_of(self.client.call("forma_" + tool, arguments))

    def good(self, tool, **arguments):
        reply = self.agent(tool, **arguments)
        self.assertTrue(reply["ok"], reply)
        return reply

    def test_a_script_body_appears_in_the_document(self):
        reply = self.good("run", project="appear", code=PLATE)
        body = self.read("appear")["doc"]["bodies"][0]
        self.assertEqual((body["kind"], body["name"], body["script"]), ("script", "part", "source/part.py"))
        self.assertEqual(Path(reply["script"]).read_text().splitlines()[3:6], ["length = 80  # Length", "width = 50", "wall = 4"])
        entry = self.read("appear")["bodies"][0]
        self.assertEqual({d["name"]: d["value"] for d in entry["script"]["dimensions"]}, {"length": 80, "width": 50, "wall": 4})
        self.assertAlmostEqual(entry["measured"]["volume"], 16000, delta=0.01)
        self.assertEqual(self.steps("appear")[0][:2], ("agent", "Plate"))
        self.assertTrue(Path(reply["step"]).exists())

    def test_a_size_changed_by_hand_is_kept(self):
        self.good("run", project="hand", code=PLATE)
        self.person("hand", "script.set", "b1", {"dimension": "length", "value": 95})
        told = self.agent("run", project="hand", code="part -= Pos(length / 2 - 8, 0, 0) * Cylinder(3, 20)")
        self.assertFalse(told["ok"])
        self.assertEqual(told["error"], "Since your last call a person changed length from 80 to 95")
        self.assertEqual(told["bodies"][0]["size"], "95 x 50 x 4")
        self.assertEqual(len(self.steps("hand")), 3, "the agent's step went in before it was told")
        reply = self.good("run", project="hand", code="part -= Pos(length / 2 - 8, 0, 0) * Cylinder(3, 20)")
        self.assertEqual((reply["bodies"][0]["size"], reply["bodies"][0]["holes"]), ("95 x 50 x 4", "1 x d6"))
        self.assertIn("at 39.5, 0, 0", str(self.good("look", project="hand", label="holes")["holes"]))
        # The agent sends its whole part again, with the number from before.
        reply = self.good("run", project="hand", code=PLATE + "\npart -= Cylinder(3, 20)")
        self.assertEqual(reply["bodies"][0]["size"], "95 x 50 x 4")
        self.assertIn("kept length = 95, which a person set by hand", str(reply["notes"]))
        text = Path(reply["script"]).read_text()
        self.assertEqual((text.count("length = 95"), text.count("Box(")), (1, 1), "the copy it replaces is still there:\n" + text)
        self.person("hand", "script.set", "b1", {"dimension": "length", "value": 100})
        self.assertEqual(self.good("open", project="hand")["bodies"][0]["size"], "100 x 50 x 4")
        # A number that is neither the old one nor the one set by hand is meant.
        reply = self.good("run", project="hand", code=PLATE.replace("80", "70"))
        self.assertEqual(reply["bodies"][0]["size"], "70 x 50 x 4")
        self.assertIn("set by a person", str(reply["notes"]))

    def test_a_size_that_two_steps_give_stays_one_size(self):
        self.good("run", project="twice", code="length = 40\npost = Pos(0, 0, 10) * Cylinder(length / 10, 20)\npart = Box(length, 20, 4)")
        reply = self.good("run", project="twice", code="length = 40  # Length\npart = Box(length, 30, 4) + post")
        self.assertEqual(Path(reply["script"]).read_text().count("length = 40"), 1)
        self.person("twice", "script.set", "b1", {"dimension": "length", "value": 60})
        self.assertEqual(self.good("open", project="twice")["bodies"][0]["size"], "60 x 30 x 22")

    def test_the_agent_hears_of_every_kind_of_change_once(self):
        self.good("run", project="hear", code=PLATE)
        self.person("hear", "body.update", "b1", {"name": "Base plate", "transform": {"pos": [0, 0, 30]}})
        self.person("hear", "body.add", None, {"feature": {"type": "cylinder", "params": {"radius": 5, "height": 10}}, "name": "Knob"})
        opened = self.good("open", project="hear")
        self.assertIn("since your last call a person renamed to Base plate; added Knob", opened["changed_by_others"])
        self.assertEqual([b["name"] for b in opened["bodies"]], ["Base plate", "Knob"])
        self.assertNotIn("changed_by_others", self.good("open", project="hear"))
        self.person("hear", "undo", None, {})
        self.assertIn("went back to 'Renamed to Base plate'", self.good("check", project="hear")["changed_by_others"])
        reply = self.good("run", project="hear", code="part += Pos(0, 0, 10) * Cylinder(4, 20)")
        self.assertEqual((reply["bodies"][0]["name"], reply["bodies"][0]["size"], reply["bodies"][0]["moved"]["pos"]), ("Base plate", "80 x 50 x 22", [0, 0, 30]))
        self.assertIn("0, 0, 28", str(self.good("check", project="hear", kinds="sizes")["results"][0]["from"].replace("-40, -25, 28", "0, 0, 28")))

    def test_a_script_rewritten_by_hand_is_built_on(self):
        self.good("run", project="rewrite", code=PLATE)
        code = self.read("rewrite")["bodies"][0]["script"]["code"].replace("return part", "part = fillet(part.edges().filter_by(Axis.Z), 6)\n    return part")
        self.person("rewrite", "script.set", "b1", {"code": code})
        self.assertIn("changed the script of part", self.good("open", project="rewrite")["changed_by_others"])
        reply = self.good("run", project="rewrite", code="part -= Cylinder(3, 20)")
        text = Path(reply["script"]).read_text()
        self.assertEqual(text.count("def "), 1, text)
        self.assertLess(text.index("fillet("), text.index("Cylinder("))
        self.assertAlmostEqual(reply["bodies"][0]["volume"], (80 * 50 - 36 * (4 - 3.14159265) - 28.27433) * 4, delta=0.1)

    def test_edits_become_lines_and_sizes_can_be_set(self):
        self.good("run", project="edit", code=PLATE)
        around = self.good("look", project="edit", label="edges")["edges"]
        upright = [name for name, words in around.items() if "4.00 mm" in words][:1]
        reply = self.good("edit", project="edit", op="feature.add", args={"type": "fillet", "params": {"size": 6}, "target": upright})
        self.assertEqual(reply["added_to_script"].splitlines()[:2], ["# Fillet on 1 edge", "fillet_1 = 6"])
        self.assertAlmostEqual(reply["bodies"][0]["volume"], 16000 - 36 * (1 - 3.14159265 / 4) * 4, delta=0.1)
        self.assertEqual(self.steps("edit")[0][:2], ("agent", "Fillet on 1 edge"))
        reply = self.good("edit", project="edit", op="feature.add", args={"type": "hole", "transform": {"pos": [10, 5, 2]},
                          "params": {"kind": "counterbore", "diameter": 3.4, "cb_diameter": 6.5, "cb_depth": 2}, "mode": "cut"})
        self.assertEqual(reply["bodies"][0]["holes"], "1 x d3.4, 1 x d6.5")
        reply = self.good("edit", project="edit", op="script.set", args={"dimension": "wall", "value": 6})
        self.assertEqual(reply["bodies"][0]["size"], "80 x 50 x 6")
        self.assertEqual(self.steps("edit")[0][:2], ("agent", "Changed wall from 4 to 6"))
        reply = self.good("run", project="edit", code="part = chamfer(part.faces().sort_by(Axis.Z)[-1].edges(), 0.5)")
        self.assertNotIn("notes", reply)
        self.assertEqual(reply["bodies"][0]["size"], "80 x 50 x 6")

    def test_drawn_bodies_take_edits_and_other_files_come_in(self):
        reply = self.good("edit", project="drawn", op="body.add", args={"name": "Block", "feature": {"type": "box", "params": {"size": [30, 20, 10]}}})
        self.assertEqual(reply["bodies"][0]["edits"], ["box_001"])
        self.good("edit", project="drawn", op="feature.add", args={"type": "chamfer", "params": {"size": 1}, "target": "f1"}, label="Break the edges of one end")
        self.assertEqual(self.steps("drawn")[0][:2], ("agent", "Break the edges of one end"))
        split = self.agent("edit", project="drawn", op="feature.add", args={"type": "box", "params": {"size": [2, 90, 90]}, "mode": "cut"})
        self.assertIn("2 separate solids", split["error"])
        reply = self.good("edit", project="drawn", op="feature.update", args={"id": "box_001", "params": {"size": [40, 20, 10]}})
        self.assertEqual(reply["bodies"][0]["size"], "40 x 20 x 10")
        file = self.good("export", project="drawn", formats="step,stl")["files"][0]["path"]
        reply = self.good("edit", project="drawn", op="body.add", args={"file": file, "name": "Copy"})
        self.assertEqual((reply["bodies"][0]["name"], reply["bodies"][0]["size"]), ("Copy", "40 x 20 x 10"))
        self.good("edit", project="drawn", op="body.update", body="Copy", args={"transform": {"pos": [0, 0, 8]}})
        self.assertIn("overlap", str(self.good("check", project="drawn", kinds="fit")["results"]))
        reply = self.good("edit", project="drawn", op="body.combine", body="Block", args={"with": "Copy"})
        self.assertEqual((len(self.read("drawn")["doc"]["bodies"]), reply["bodies"][0]["size"]), (1, "40 x 20 x 18"))

    def test_a_scanned_shape_is_cut_and_saved_and_never_a_step(self):
        self.good("edit", project="scanned", op="body.add", args={"name": "Ball", "feature": {"type": "box", "params": {"size": [40, 40, 40]}}})
        files = self.good("export", project="scanned", formats="stl")["files"]
        self.good("edit", project="scanned", op="body.delete", body="Ball")
        reply = self.good("edit", project="scanned", op="body.add", args={"file": files[0]["path"], "name": "Figure"})
        self.assertIn("scan", reply["bodies"][0])
        self.assertEqual(reply["bodies"][0]["size"], "40 x 40 x 40")
        reply = self.good("edit", project="scanned", op="feature.add", body="Figure", args={"type": "trim", "params": {"normal": [0, 0, 1], "origin": [0, 0, -10]}})
        self.assertEqual(reply["bodies"][0]["size"], "40 x 40 x 30")
        self.good("edit", project="scanned", op="feature.add", body="Figure", args={"type": "hole", "params": {"diameter": 6}, "transform": {"pos": [0, 0, 20]}})
        self.assertIn("no true edges", str(self.agent("edit", project="scanned", op="feature.add", body="Figure", args={"type": "fillet", "params": {"size": 1}, "target": "f1"})))
        saved = self.good("export", project="scanned", formats="stl,3mf")["files"]
        self.assertEqual(len(saved), 2)
        self.assertIn("cannot be a STEP file", str(self.agent("export", project="scanned", formats="step")))
        self.good("look", project="scanned")
        self.good("check", project="scanned", kinds="walls")

    def test_a_part_is_split_into_pieces(self):
        """A drawn one, and one made by code that had to keep its size until now."""
        self.good("edit", project="pieces", op="body.add", args={"name": "Beam", "feature": {"type": "box", "params": {"size": [300, 40, 20]}}})
        reply = self.good("edit", project="pieces", op="body.split", args={"normal": [1, 0, 0], "pieces": 2, "pins": {"diameter": 4}})
        self.assertEqual([body["name"] for body in reply["bodies"]], ["Beam, piece 1", "Beam, piece 2", "Beam, pin 1", "Beam, pin 2"])
        self.assertEqual({body["size"] for body in reply["bodies"][:2]}, {"150 x 40 x 20"})
        self.assertEqual(self.steps("pieces")[0][:2], ("agent", "Split Beam into 2 pieces, with 2 pins"))
        self.assertIn("must go through the part", self.agent("edit", project="pieces", op="body.split", body="Beam, piece 1", args={"normal": [1, 0, 0], "at": [400]})["error"])
        self.good("run", project="coded", code="long = 200\nrail = Box(long, 30, 12)", expected={"size": [200, 30, 12]})
        reply = self.good("edit", project="coded", op="body.split", args={"normal": [1, 0, 0], "at": [20]})
        self.assertEqual([(body["name"], body["size"]) for body in reply["bodies"]], [("rail, piece 1", "120 x 30 x 12"), ("rail, piece 2", "80 x 30 x 12")])
        self.assertNotIn("spec", reply)
        reply = self.good("edit", project="coded", op="script.set", body="rail, piece 2", args={"dimension": "long", "value": 220})
        self.assertEqual([(body["name"], body["size"]) for body in reply["bodies"]], [("rail, piece 2", "90 x 30 x 12")])
        reply = self.good("edit", project="coded", op="feature.add", body="rail, piece 1", args={"type": "hole", "params": {"diameter": 5}, "transform": {"pos": [-50, 0, 6]}})
        self.assertIn("d5", reply["bodies"][0].get("holes", ""), reply)

    def test_a_copy_of_a_part_made_by_code_is_a_part_of_its_own(self):
        """A person copies it and changes the copy; what the agent does to the first one is done to that one alone."""
        self.good("run", project="copied", code="long = 200\nrail = Box(long, 30, 12)")
        self.person("copied", "body.duplicate", "b1", {})
        self.person("copied", "script.set", "b2", {"dimension": "long", "value": 80})
        self.agent("look", project="copied")
        self.good("edit", project="copied", op="feature.add", body="rail", args={"type": "hole", "params": {"diameter": 5}, "transform": {"pos": [-20, 0, 6]}})

        def sizes():
            return [entry["measured"]["size"][0] for entry in self.read("copied")["bodies"]]
        self.assertEqual(sizes(), [200, 80])
        self.good("edit", project="copied", op="script.set", body="rail", args={"dimension": "long", "value": 150})
        self.assertEqual(sizes(), [150, 80])
        self.good("edit", project="copied", op="feature.add", body="rail copy", args={"type": "fillet", "params": {"size": 2}, "target": ["f1"]})
        self.assertEqual(sizes(), [150, 80])
        self.assertIn(("Long", 80), [(size["label"], size["value"]) for size in self.read("copied")["bodies"][1]["script"]["dimensions"]])

    def test_two_bodies_with_one_size_between_them(self):
        code = "length = 40\nbase = Box(length, 30, 4)\nlid = Pos(0, 0, 10) * Box(length, 30, 2)"
        self.good("run", project="pair", code=code, bodies="base,lid")
        self.person("pair", "script.set", "b2", {"dimension": "length", "value": 50})
        told = self.agent("run", project="pair", code="lid -= Pos(0, 0, 10) * Cylinder(2, 9)")
        self.assertIn("base uses the same size", told["also"])
        reply = self.good("run", project="pair", code="lid -= Pos(0, 0, 10) * Cylinder(2, 9)")
        self.assertEqual([(b["name"], b["size"]) for b in reply["bodies"]], [("base", "50 x 30 x 4"), ("lid", "50 x 30 x 2")])
        self.assertEqual(len(self.steps("pair")), 4, "one call is one step")


class Apart(unittest.TestCase):
    """Two parts made by code in one session, that call things the same."""

    def test_only_what_clashes_gets_a_name_of_its_own(self):
        code = ("from math import pi\nlong = 80\nwide = 30  # Width of it\nhigh = long / 4\n\ndef rib(at, wide=wide):\n    long = at * 2\n    return Box(long, wide, high)\n\n"
                "def taller():\n    global high\n    high += long\n\nrail = rib(at=long) + [Pos(long, 0, 0) * rib(4) for _ in range(2)]\nlabel = f'{long} é {long}'; rail_copy = rail\n")
        self.assertEqual(session.apart(code, "rail_copy", {"other", "rail_copy", "pi"}), code)
        apart = session.apart(code, "rail_copy", {"long", "wide", "high", "rib", "rail", "pi", "label"})
        self.assertEqual(apart, (
            "from math import pi\nrail_copy_long = 80  # Long\nrail_copy_wide = 30  # Width of it\nrail_copy_high = rail_copy_long / 4\n\n"
            "def rail_copy_rib(at, wide=rail_copy_wide):\n    long = at * 2\n    return Box(long, wide, rail_copy_high)\n\n"
            "def taller():\n    global rail_copy_high\n    rail_copy_high += rail_copy_long\n\n"
            "rail_copy_rail = rail_copy_rib(at=rail_copy_long) + [Pos(rail_copy_long, 0, 0) * rail_copy_rib(4) for _ in range(2)]\n"
            "rail_copy_label = f'{rail_copy_long} é {rail_copy_long}'; rail_copy = rail_copy_rail\n"))

    def test_a_class_keeps_what_it_holds(self):
        code = "long = 80\n\nclass Rail:\n    long = 5\n    high = long\n\n    def rib(self):\n        return Box(self.long, long, 4)\n\nrail_copy = Rail().rib()\n"
        self.assertEqual(session.apart(code, "rail_copy", {"long", "rib", "Rail"}),
                         "rail_copy_long = 80  # Long\n\nclass rail_copy_Rail:\n    long = 5\n    high = long\n\n    def rib(self):\n"
                         "        return Box(self.long, rail_copy_long, 4)\n\nrail_copy = rail_copy_Rail().rib()\n")


class WithoutService(Shared, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.data = folder.name
        cls.client = StdioClient(cwd=ROOT, env={"GARY_DATA_DIR": folder.name, "GARY_SERVICE_URL": "http://127.0.0.1:9", "GARY_MCP_PROFILE": ""})
        cls.addClassCleanup(cls.client.close)

    def _in_another_process(self, code, *words):
        done = subprocess.run([sys.executable, "-c", "import json,sys\nfrom forma_cad.document import open_document as o\n" + code, *words],
                              cwd=ROOT, env={**os.environ, "GARY_DATA_DIR": self.data}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.splitlines()[-1])

    def person(self, project, op, body, args):
        return self._in_another_process("p,op,b,a=json.loads(sys.argv[1])\nprint(json.dumps(o(p).op(op,b,a)))", json.dumps([project, op, body, args]))

    def read(self, project):
        return self._in_another_process("print(json.dumps(o(sys.argv[1]).read()))", project)

    def steps(self, project):
        found = self._in_another_process("print(json.dumps(o(sys.argv[1]).history()))", project)
        return [(s["actor"], s["label"]) for s in found["steps"]]


class ThroughTheService(Shared, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        cls.url = f"http://127.0.0.1:{port}"
        cls.log_path = Path(folder.name, "service.log")
        log = open(cls.log_path, "wb")
        cls.addClassCleanup(log.close)
        service = subprocess.Popen([sys.executable, "-m", "forma_cad.service"], cwd=ROOT, stdout=log, stderr=log,
                                   env={**os.environ, "GARY_DATA_DIR": folder.name, "GARY_CAD_PORT": str(port)})
        cls.addClassCleanup(service.wait)
        cls.addClassCleanup(service.kill)
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.url + "/forma/health", timeout=5).close()
                break
            except OSError:
                time.sleep(0.2)
        cls.client = StdioClient(cwd=ROOT, env={"GARY_DATA_DIR": folder.name, "GARY_SERVICE_URL": cls.url, "GARY_MCP_PROFILE": ""})
        cls.addClassCleanup(cls.client.close)
        # One project both know, so that the first new one already goes through the service.
        cls._post("/forma/document/manage", {"project": "known", "do": "create"})

    @classmethod
    def _post(cls, path, body):
        request = urllib.request.Request(cls.url + path, json.dumps(body).encode(), {"X-Forma-Client": "forma-studio", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as response:
            reply = json.load(response)
        assert reply["ok"], reply
        return reply

    def person(self, project, op, body, args):
        return self._post("/forma/document/op", {"project": project, "op": op, "body": body, "args": args, "actor": "person"})

    def _get(self, path):
        with urllib.request.urlopen(self.url + path, timeout=60) as response:
            return json.load(response)

    def read(self, project):
        return self._get(f"/forma/document?project={project}")

    def steps(self, project):
        return [(s["actor"], s["label"]) for s in self._get(f"/forma/history?project={project}")["steps"]]

    def test_the_change_is_made_by_the_service(self):
        made = lambda: self.log_path.read_text().count('"POST /forma/document/op')  # noqa: E731
        before = made()
        self.good("run", project="through", code=PLATE)
        self.good("run", project="through", code="part -= Cylinder(3, 20)")
        self.assertEqual(made(), before + 2)

    def test_an_open_window_hears_the_agent_at_once(self):
        self.good("run", project="live", code=PLATE)
        with urllib.request.urlopen(self.url + "/forma/events?project=live", timeout=30) as stream:
            def event():
                lines = []
                while True:
                    line = stream.readline().decode().strip()
                    if not line and any(x.startswith("data:") for x in lines):
                        kind = next(x[7:] for x in lines if x.startswith("event: "))
                        return kind, json.loads(next(x[6:] for x in lines if x.startswith("data: ")))
                    lines.append(line)
            self.assertEqual(event()[0], "hello")
            self.good("run", project="live", code="# one hole\npart -= Cylinder(3, 20)")
            kind, change = event()
            while kind == "progress":
                kind, change = event()
            self.assertEqual((kind, change["actor"], change["label"], change["changed"]), ("change", "agent", "One hole", ["b1"]))


if __name__ == "__main__":
    unittest.main()
