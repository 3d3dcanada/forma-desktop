"""The eight core tools, driven the way an agent drives them: over stdio, from an empty folder."""
import base64
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock
from urllib.parse import unquote

from forma_mcp.stdio_client import StdioClient, payload_of, text_of

ROOT = Path(__file__).resolve().parents[2]
CORE = {"gary_open", "gary_run", "gary_edit", "gary_look", "gary_check", "gary_find", "gary_history", "gary_export"}


def picture_of(result):
    from PIL import Image
    images = [c for c in result["content"] if c["type"] == "image"]
    return [Image.open(io.BytesIO(base64.b64decode(c["data"]))) for c in images]


class Core(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.data = Path(folder.name).resolve()
        cls.client = StdioClient(cwd=ROOT, env={"GARY_DATA_DIR": str(cls.data), "GARY_MCP_PROFILE": "",
                                                "GARY_SERVICE_URL": "http://127.0.0.1:9"})
        cls.addClassCleanup(cls.client.close)

    def call(self, tool, /, **arguments):
        result = self.client.call("forma_" + tool, arguments)
        reply = payload_of(result)
        self.assertEqual(result["isError"], not reply["ok"], reply)
        self.assertNotIn("structuredContent", result, "the same content twice")
        size = len(text_of(result)) / 3.0      # C4 evidence: the real tokenizer gives 3 to 4 characters a token here
        for image in picture_of(result):
            size += image.width * image.height / 750
        self.assertLess(size, 1500, f"{tool} answers with too much")
        return reply, picture_of(result)

    def good(self, tool, /, **arguments):
        reply, pictures = self.call(tool, **arguments)
        self.assertTrue(reply["ok"], reply)
        return reply, pictures

    def bad(self, tool, /, *words, **arguments):
        reply, pictures = self.call(tool, **arguments)
        self.assertFalse(reply["ok"], reply)
        for word in words:
            self.assertIn(word, json.dumps(reply))
        return reply, pictures

    # -- C4 -------------------------------------------------------------------------------
    def test_a_new_user_gets_eight_small_tools_with_annotations(self):
        tools = self.client.tools()
        self.assertEqual({t["name"] for t in tools}, CORE)
        wire = json.dumps([{"name": t["name"], "description": t["description"], "input_schema": t["inputSchema"]} for t in tools],
                          separators=(",", ":"))
        self.assertLess(len(wire), 7300, "benchmarks/tokens.py: 7,000 characters are about 1,550 tokens; the limit is 1,800")
        for tool in tools:
            self.assertNotIn("outputSchema", tool)
            self.assertIsNotNone(tool["annotations"]["readOnlyHint"])
        self.assertEqual({t["name"] for t in tools if t["annotations"]["readOnlyHint"]}, {"gary_look", "gary_check", "gary_find"})
        self.assertNotRegex(self.client.info["instructions"], "Prusa|NVIDIA")

    def test_a_drawn_part_is_changed_by_steps_in_one_go(self):
        self.good("edit", project="steps", op="body.add", args={"name": "Plate", "feature": {"type": "box", "params": {"size": [40, 20, 6]}}})
        told = self.good("open", project="steps", show="steps")[0]["steps"]
        top = next(line.split(":")[0] for line in told.splitlines() if ": top face" in line)
        said = self.good("edit", project="steps", op="steps", args={"steps": [{"do": "add", "type": "hole", "params": {"diameter": 5, "depth": 0}, "on": [top]},
                                                                               {"do": "place", "by": [0, 0, 10]}]})
        self.assertIn("hole", self.good("open", project="steps", show="steps")[0]["steps"])
        self.good("history", project="steps", do="undo")
        self.assertNotIn("hole", self.good("open", project="steps", show="steps")[0]["steps"], said)
        self.bad("edit", "no step", project="steps", op="steps", args={"steps": [{"do": "delete", "step": "hole_9"}]})

    def test_a_wrong_request_says_what_is_allowed(self):
        self.good("run", project="wrong", code="part = Box(10, 10, 10)")
        self.bad("open", "letters, digits", project="../up")
        self.bad("look", "front", "azimuth", project="wrong", view="sideways")
        self.bad("look", "x=0", project="wrong", cut="sideways")
        self.bad("look", "6 faces", project="wrong", zoom="f99")
        self.bad("look", "0 to 1", project="wrong", compare="never")
        self.bad("check", "overhang", project="wrong", kinds="beauty")
        self.bad("edit", "fillet", project="wrong", op="feature.add", args={"type": "filet"})
        self.bad("edit", "size", project="wrong", op="feature.add", args={"type": "fillet", "params": {"width": 2}, "target": "e1"})
        self.bad("edit", "e1 to e12", project="wrong", op="feature.add", args={"type": "fillet", "params": {"size": 2}, "target": "e99"})
        self.bad("export", "3mf", project="wrong", formats="iges")
        self.bad("run", "wall_min", project="wrong", code="x = 1", expected={"colour": 3})
        self.bad("history", "goto", project="wrong", do="goto")
        self.bad("find", "Did you mean", name="tool:fillett")

    def test_find_is_short_until_one_is_named(self):
        self.assertGreater(self.good("find")[0]["kinds"]["part"], 2000)
        first = self.good("find", query="cable gland")[0]
        self.assertLessEqual(len(first["matches"]), 20)
        second = self.good("find", query="cable gland", page=2)[0]
        self.assertFalse(set(first["matches"]) & set(second["matches"]))
        screw = self.good("find", name="hardware:M6 socket head cap screw 20 long")[0]
        reply, _ = self.good("run", project="screw", code=screw["snippet"], bodies="screw")
        self.assertEqual(reply["bodies"][0]["solids"], 1)

    def test_long_answers_stay_short(self):
        """self.call fails on any reply over the limit."""
        many = 40
        self.good("run", project="many", bodies=",".join(f"b{i}" for i in range(many)),
                  code="\n".join(f"b{i} = Pos({i * 9}, 0, 0) * Box(10, 10, 10)" for i in range(many)))
        opened = self.good("open", project="many")[0]
        self.assertEqual(len(opened["bodies"]), 10)
        self.assertIn("30 more", opened["more_bodies"])
        checked = self.good("check", project="many", kinds="sizes,fit")[0]
        self.assertEqual(checked["verdict"], "fail")
        self.assertEqual(checked["passed"]["sizes"], many)
        wrong = next(row for row in checked["results"] if row["check"] == "overlap")
        self.assertEqual((len(wrong["places"]), wrong["verdict"]), (5, "fail"))
        self.assertGreater(wrong["more_places"], 10)
        written = self.good("export", project="many", formats="step,stl")[0]
        self.assertEqual(len(os.listdir(written["folder"])), 2 * many)
        self.good("run", project="holes", code="part = Box(200, 200, 8) - GridLocations(15, 15, 12, 12) * Cylinder(3, 20)")
        shown = self.good("look", project="holes", label="holes", view="top")[0]
        self.assertIn("of 144", shown["shown"])

    def test_a_long_script_comes_in_pages_that_join_up(self):
        reply, _ = self.good("run", project="script", code="part = Box(1, 2, 3)\n" + "\n".join(f"part += Pos({i / 1000}, 0, 0) * Box(1, 2, 3)  # line {i}" for i in range(120)))
        pages, at = [], 1
        while True:
            answer = self.good("open", project="script", show="code", page=at)[0]
            pages.append(answer["code"])
            if "next" not in answer:
                break
            at += 1
        self.assertGreater(at, 1)
        self.assertEqual("".join(pages), Path(reply["script"]).read_text())
        self.bad("open", "Use page 1 to", project="script", show="code", page=99)

    # -- C5 -------------------------------------------------------------------------------
    def test_run_and_look_answer_with_a_picture_and_its_path(self):
        reply, pictures = self.good("run", project="see", code="part = Box(60, 40, 10) - Pos(15, 5, 0) * Cylinder(4, 20)")
        self.assertEqual(len(pictures), 1)
        self.assertGreater(len(set(pictures[0].convert("RGB").getdata())), 20, "an empty picture")
        with open(reply["picture"], "rb") as stream:
            self.assertEqual(struct.unpack(">II", stream.read()[16:24]), pictures[0].size)

    def test_an_edit_made_with_a_label_changes_that_face(self):
        self.good("run", project="label", code="part = Box(60, 40, 10) + Pos(20, 0, 10) * Box(20, 40, 12)")
        reply, pictures = self.good("look", project="label", label="faces")
        self.assertEqual(len(pictures), 1)
        tops = {name: words for name, words in reply["faces"].items() if "facing +z" in words}
        self.assertEqual(len(tops), 2, reply)
        step = next(name for name, words in tops.items() if "1600 mm2" in words)
        self.assert_labels_stand_on_their_faces(pictures[0], reply["faces"], "label")
        before = self.good("check", project="label", kinds="sizes")[0]["results"][0]
        after, _ = self.good("edit", project="label", op="feature.add",
                             args={"type": "pushpull", "params": {"distance": 3}, "target": step})
        self.assertEqual(after["bodies"][0]["size"], "60 x 40 x 21")         # the other top still sets the height
        self.assertAlmostEqual(after["bodies"][0]["volume"], before["volume"] + 40 * 40 * 3, places=0)

    def assert_labels_stand_on_their_faces(self, image, names, project):
        """Paint each named face red in the same view: the ink of its label is there or has a line to it."""
        from forma_cad.geometry import load_shape
        from forma_mcp import labels, picture
        mesh = picture.mesh_of_shape(load_shape(str(self.data / "projects" / project / "STEP" / f"{project}.step")))
        spots = labels.face_spots(picture.draw(mesh, "iso", image.size), mesh)
        shown = image.convert("RGB")
        for name in names:
            number = int(name[1:])
            painted = picture.finished(picture.draw(mesh, "iso", image.size, face_colours={number: (255, 0, 0)}))
            x, y = (int(v) for v in spots[number][:2])
            red, green, blue = painted.getpixel((x, y))
            self.assertGreater(red, green + 60, f"{name} is not at {x}, {y}")
            near = [shown.getpixel((x + dx, y + dy)) for dx in range(-14, 15) for dy in range(-10, 11)
                    if 0 <= x + dx < shown.width and 0 <= y + dy < shown.height]
            self.assertTrue(any(sum(abs(a - b) for a, b in zip(p, labels.FACE_INK)) < 40 for p in near), f"no label at {name}")

    def test_letters_on_a_part_made_by_code(self):
        plain = self.good("run", project="letters", code="part = Box(60, 40, 10) - Pos(20, 10, 0) * Cylinder(3, 20)")[0]["bodies"][0]
        text = {"type": "text", "mode": "cut", "params": {"text": "Bilge \"5\"", "letter_height": 5}, "transform": {"pos": [-5, 0, 5]}}
        made = self.good("edit", project="letters", op="feature.add", args=text)[0]
        self.assertIn('text_1 = "Bilge \\"5\\""\ntext_height_1 = 5', made["added_to_script"])
        self.assertTrue(20 < plain["volume"] - made["bodies"][0]["volume"] < 40, made)
        deep = self.good("edit", project="letters", op="script.set", args={"dimension": "text_depth_1", "value": 1.2})[0]["bodies"][0]
        self.assertAlmostEqual(2, (plain["volume"] - deep["volume"]) / (plain["volume"] - made["bodies"][0]["volume"]), places=2)
        raised = self.good("edit", project="letters", op="feature.add", args={
            "type": "text", "mode": "add", "params": {"text": "AFT", "letter_height": 4}, "transform": {"pos": [30, 0, 0], "rot": {"axis": [1, 1, 1], "angle_deg": 120}}})[0]
        self.assertEqual("60.6 x 40 x 10", raised["bodies"][0]["size"])
        self.bad("edit", "no flat face", project="letters", op="feature.add", args={**text, "transform": {"pos": [0, 0, 9]}})

    def test_cut_zoom_edges_holes_and_compare(self):
        self.good("run", project="views", code="part = Box(40, 40, 20)", snapshot="solid")
        self.good("run", project="views", code="part -= Pos(10, 0, 0) * Cylinder(3, 30)")
        holes = self.good("look", project="views", label="holes", view="top")[0]["holes"]
        self.assertEqual(len(holes), 1)
        self.assertIn("d6, 20 deep", next(iter(holes.values())))
        from forma_mcp.picture import CUT
        _, (cut,) = self.good("look", project="views", cut="y=0")
        orange = sum(1 for p in cut.convert("RGB").getdata() if sum(abs(a - b) for a, b in zip(p, CUT)) < 30)
        self.assertGreater(orange, 5000)
        edges = self.good("look", project="views", zoom=next(iter(holes)), label="edges")[0]["edges"]
        self.assertTrue(any("circle" in words for words in edges.values()), edges)
        reply, (both,) = self.good("look", project="views", compare="solid")
        self.assertIn("holes d6: 0 -> 1", reply["changed"])
        green = sum(1 for r, g, b in both.convert("RGB").getdata() if g > r + 40 and g > b + 20)
        self.assertGreater(green, 50, "the change is not coloured")

    # -- C6 -------------------------------------------------------------------------------
    def test_enclosure_in_six_steps_with_a_mistake_in_the_fourth(self):
        # By hand: shell 19,088; four posts 19 high, each less the two slivers inside the walls, 3,621.3;
        # screw holes 15 deep, 424.1; cable hole through 2 mm of wall, 100.5.
        spec = {"size": [80, 50, 24], "volume": 22184.7, "solids": 1, "wall_min": 2,
                "holes": [{"diameter": 3, "count": 4}, {"diameter": 8, "count": 1}]}
        run = lambda code, **more: self.call("run", project="enclosure", code=code, **more)  # noqa: E731
        one, _ = run("# outside\nL, W, H, T = 80, 50, 24, 2\nLOW = (Align.CENTER, Align.CENTER, Align.MIN)\npart = Box(L, W, H, align=LOW)", expected=spec)
        self.assertIn("3 of 6 met", one["spec"])
        two, _ = run("# hollow\npart -= Pos(0, 0, T) * Box(L - 2 * T, W - 2 * T, H, align=LOW)", snapshot="shell")
        self.assertTrue(two["ok"], two)
        three, _ = run("# posts\nposts = [Pos(x, y, 0) for x in (-34.5, 34.5) for y in (-19.5, 19.5)]\nfor p in posts:\n    part += p * Cylinder(4, H - 3, align=LOW)", snapshot="posts")
        self.assertTrue(three["ok"], three)
        # On purpose: the cutter is far too long and too wide, so it takes a wall away and splits the part.
        four, pictures = run("part -= Box(L + 10, 12, 100)")
        self.assertFalse(four["ok"])
        self.assertIn("separate solids", four["error"])
        self.assertEqual(four["accepted"]["volume"], three["bodies"][0]["volume"])
        self.assertNotEqual(four["refused"]["volume"], four["accepted"]["volume"])
        self.assertTrue(four["differs"])
        self.assertEqual(len(pictures), 1, "both parts side by side")
        kept, _ = self.good("check", project="enclosure", kinds="sizes")
        self.assertEqual(kept["results"][0]["volume"], three["bodies"][0]["volume"], "the accepted part was replaced")
        back, _ = self.call("run", project="enclosure", restore="posts")
        self.assertEqual(back["rev"], three["rev"])
        five, _ = run("# screw holes\nfor p in posts:\n    part -= p * Pos(0, 0, 6) * Cylinder(1.5, H, align=LOW)")
        self.assertTrue(five["ok"], five)
        self.assertIn("of 6 met", five["spec"])
        six, _ = run("# cable\npart -= Pos(L / 2, 0, 13) * Rot(0, 90, 0) * Cylinder(4, 10)")
        self.assertTrue(six["ok"], six)
        self.assertEqual(six["spec"], "met (6 of 6)", six)
        self.assertEqual(self.good("check", project="enclosure", kinds="spec,walls")[0]["verdict"], "pass")
        # The script it leaves runs on its own and makes the same part.
        code = self.good("open", project="enclosure", show="code")[0]["code"]
        names: dict = {}
        exec(compile(code, "enclosure.py", "exec"), names)
        self.assertAlmostEqual(names["gen_step"]().volume, six["bodies"][0]["volume"], places=1)
        self.assertNotIn("100)", code, "the refused step is in the script")

    def test_names_survive_a_failure_and_a_new_process(self):
        self.good("run", project="lives", code="size = 20\npart = Box(size, size, size)\nhole = Cylinder(3, 50)")
        failed, _ = self.bad("run", "line 2", project="lives", code="size = 99\npart -= holl")
        self.assertIn("Did you mean hole?", failed["hint"])
        # In place: the refused step moves a shape that is kept from before.
        self.bad("run", "separate solids", project="lives", code="hole.position = (9, 9, 0)\npart += Pos(90, 0, 0) * Box(size, 5, 5)")
        crashed = payload_of(self.client.call("gary_run", {"project": "lives", "code": "while True: pass", "timeout_s": 1}))
        self.assertIn("stopped after 1 s", crashed["error"])
        reply, _ = self.good("run", project="lives", code="part -= hole")
        self.assertEqual(reply["bodies"][0]["size"], "20 x 20 x 20")
        self.assertEqual(self.good("look", project="lives", label="holes")[0]["holes"].popitem()[1], "d6, 20 deep, at 0, 0, 0")

    def test_a_changed_spec_is_open_and_an_unchanged_one_is_kept(self):
        self.good("run", project="want", code="part = Box(10, 10, 10)", expected={"size": [10, 10, 10]})
        self.bad("run", "size was right", project="want", code="part = Box(12, 10, 10)")
        reply, _ = self.good("run", project="want", code="part = Box(12, 10, 10)", expected={"size": [14, 10, 10]})
        self.assertIn("open: size", reply["spec"])
        reply, _ = self.good("run", project="want", code="part = Box(14, 10, 10)")
        self.assertTrue(reply["spec"].startswith("met"), reply)

    def test_several_bodies_and_how_they_fit(self):
        self.good("run", project="fit", bodies="base,lid", expected={"base": {"size": [40, 30, 10]}, "lid": {"size": [40, 30, 3]}},
                  code="base = Box(40, 30, 10)\nlid = Pos(0, 0, 6.6) * Box(40, 30, 3)")
        self.assertIn("The gap between base and lid is 0.1 mm", json.dumps(self.good("check", project="fit", kinds="fit")[0]))
        self.good("run", project="fit", code="lid = Pos(0, 0, 6) * Box(40, 30, 3)")
        self.assertIn("overlap by 600.0", json.dumps(self.good("check", project="fit", kinds="fit")[0]))

    def test_overhang_is_a_real_one(self):
        self.good("run", project="hang", code="part = Box(40, 20, 30) - Rot(0, 90, 0) * Cylinder(4, 60)")
        self.assertEqual(self.good("check", project="hang", kinds="overhang")[0]["verdict"], "pass")
        self.good("run", project="hang", code="part = Box(40, 20, 5) + Pos(0, 0, -15) * Box(8, 20, 30)")
        self.assertEqual(self.good("check", project="hang", kinds="overhang")[0]["verdict"], "fail")
        self.bad("run", "Part has fillet", project="hang", code="part = part.filet(2)")

    def test_a_number_alone_does_not_pass_for_a_change(self):
        self.good("run", project="alone", code="wide = 40\npart = Box(wide, 20, 5)")
        reply = self.good("run", project="alone", code="wide = 60")[0]
        self.assertEqual(reply["bodies"][0]["size"], "40 x 20 x 5")
        self.assertIn("still built with wide = 40", json.dumps(reply))
        resized = self.good("edit", project="alone", op="script.set", args={"dimension": "wide", "value": 60})[0]
        self.assertEqual(resized["bodies"][0]["size"], "60 x 20 x 5")
        reply = self.good("run", project="alone", code="part -= Pos(wide / 2 - 5, 0, 0) * Cylinder(2, 20)")[0]
        self.assertAlmostEqual(reply["bodies"][0]["volume"], 6000 - 3.14159265 * 4 * 5, places=1)

    def test_a_step_that_leaves_nothing_is_refused(self):
        self.good("run", project="nothing", code="part = Box(20, 20, 5)")
        for code in ("part -= Box(50, 50, 50)", "part = 7"):
            reply = self.call("run", project="nothing", code=code)[0]
            self.assertFalse(reply["ok"], code)
            self.assertIn("nothing is left of part", reply["error"])
        self.assertEqual(self.good("run", project="nothing", code="part -= Cylinder(2, 20)")[0]["bodies"][0]["holes"], "1 x d4")

    def test_an_edit_can_bring_the_new_numbers(self):
        self.good("run", project="grown", code="thick = 6\npart = Box(80, 50, thick)", expected={"size": [80, 50, 6]})
        change = {"project": "grown", "op": "script.set", "args": {"dimension": "thick", "value": 8}}
        self.assertFalse(self.call("edit", **change)[0]["ok"])
        self.assertFalse(self.call("edit", **change, expected={"solids": 1})[0]["ok"])
        reply = self.good("edit", **change, expected={"size": [80, 50, 8]})[0]
        self.assertIn("met", reply["spec"])
        self.assertEqual(self.good("check", project="grown", kinds="spec")[0]["verdict"], "pass")

    def test_find_gives_the_holes_for_a_screw(self):
        reply = self.good("find", name="hardware:M5 socket head cap screw 20 long")[0]
        self.assertEqual((reply["clearance_hole_mm"], reply["tapping_hole_mm"]), (5.5, 4.2))
        self.assertIn("clearance hole 5.5 mm", json.dumps(self.good("find", query="M5 clearance hole")[0]))
        self.assertIn("tapping hole 3.3 mm", json.dumps(self.good("find", query="tapping hole M4")[0]))

    def test_places_are_where_the_document_has_them(self):
        self.good("run", project="turned", code="part = Box(40, 20, 5) + Pos(0, 0, -15) * Box(8, 20, 30)")
        self.good("edit", project="turned", op="body.update", args={"transform": {"pos": [100, 0, 0], "rot": [0, 0, 90]}})
        row = self.good("check", project="turned", kinds="overhang")[0]["results"][0]
        for place in row["places"]:
            self.assertAlmostEqual(place["at"][0], 100, delta=10)
            self.assertAlmostEqual(place["at"][2], -2.5, delta=0.1)

    def test_undo_redo_and_versions_that_stay(self):
        self.good("run", project="time", code="part = Box(10, 10, 10)")
        self.good("run", project="time", code="part = Box(20, 10, 10)")
        self.assertEqual(self.good("history", project="time", do="undo")[0]["bodies"][0]["size"], "10 x 10 x 10")
        self.assertEqual(self.good("history", project="time", do="redo")[0]["bodies"][0]["size"], "20 x 10 x 10")
        versions = self.good("history", project="time")[0]["versions"]
        self.assertEqual([v["label"] for v in versions][-1], "New project")
        self.bad("run", "gets a new number", project="time", restore="77")
        small = next(v["rev"] for v in versions if v["rev"] and v["rev"] != versions[0]["rev"])
        self.assertEqual(self.good("history", project="time", do="goto", version=str(small))[0]["bodies"][0]["size"], "10 x 10 x 10")
        self.good("run", project="time", code="part += Pos(0, 0, 10) * Box(4, 4, 12)", snapshot="tall")
        after = self.good("history", project="time")[0]["versions"]
        self.assertEqual([v["rev"] for v in after][2:], [v["rev"] for v in versions], "going back lost a version")
        # Undone steps go when something new is made, as in every program. A snapshot does not.
        self.good("history", project="time", do="undo")
        self.good("run", project="time", code="part += Pos(9, 0, 0) * Box(10, 4, 4)")
        self.assertEqual(self.good("history", project="time")[0]["other_snapshots"], ["tall"])
        back = self.good("run", project="time", restore="tall", code="part -= Cylinder(1, 90)")[0]
        self.assertEqual((back["bodies"][0]["size"], back["bodies"][0]["holes"]), ("10 x 10 x 21", "1 x d2"))

    def test_export_writes_files_that_open(self):
        import trimesh
        self.good("run", project="out", code="part = Box(30, 20, 10) - Cylinder(4, 20)")
        reply, _ = self.good("export", project="out", formats="quote")
        self.assertEqual([".stl", ".step"], [os.path.splitext(file["path"])[1] for file in reply["files"]])
        self.assertRegex(unquote(reply["page"]), r"^https://3d3d\.ca/quote\?for=printing&detail=.+ x .+ mm \(.+ in\), 1 piece$")
        self.assertIn("nothing has been sent", reply["tell"])
        reply, _ = self.good("export", project="out", formats="step,stl,3mf,glb,drawing")
        files = {os.path.splitext(f["path"])[1]: f["path"] for f in reply["files"]}
        self.assertEqual(set(files), {".step", ".stl", ".3mf", ".glb", ".dxf", ".pdf"})
        for kind in (".stl", ".3mf"):
            mesh = trimesh.load(files[kind], force="mesh")
            self.assertTrue(mesh.is_watertight, kind)
            self.assertAlmostEqual(mesh.volume, 6000 - 3.14159 * 160, delta=8)


class Profile(unittest.TestCase):
    def test_the_profile_is_core_unless_asked_or_installed_with_the_desktop_app(self):
        from forma_mcp import server
        with mock.patch.dict(os.environ, {"GARY_MCP_PROFILE": ""}):
            self.assertEqual(server.profile(), "core")
            with mock.patch.object(server, "APP_ROOT", os.path.join("usr", "lib", "GaryCAD", "app")):
                self.assertEqual(server.profile(), "full")
        with mock.patch.dict(os.environ, {"GARY_MCP_PROFILE": "full"}):
            self.assertEqual(server.profile(), "full")
        with mock.patch.dict(os.environ, {"GARY_MCP_PROFILE": "tiny"}), self.assertRaises(SystemExit):
            server.profile()


if __name__ == "__main__":
    unittest.main()
