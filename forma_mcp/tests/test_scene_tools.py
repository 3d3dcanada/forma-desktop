"""The scene tools build a part by calls, and every call measures what was built.

Pointed at a port where nothing runs, so the test never touches a running service.
Run: ./.venv/bin/python -m unittest forma_mcp.tests.test_scene_tools
"""

import asyncio
import json
import math
import os
import shutil
import sys
import unittest

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)
os.environ["GARY_SERVICE_URL"] = "http://127.0.0.1:9"

from forma_cad.paths import PROJECTS_ROOT  # noqa: E402

PROJECT = "_test_scene_tools"


def _call(server, name, **args):
    r = asyncio.run(server.call_tool(name, args))
    text = r[0][0].text if isinstance(r, tuple) else r[0].text
    return json.loads(text)


class SceneTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from forma_mcp.server import server
        cls.server = server
        shutil.rmtree(os.path.join(PROJECTS_ROOT, PROJECT), ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(os.path.join(PROJECTS_ROOT, PROJECT), ignore_errors=True)

    def test_catalogue_lists_box_and_cylinder_with_units(self):
        cat = _call(self.server, "gary_scene_types")["result"]
        self.assertIn("box", cat["primitives"])
        self.assertIn("cylinder", cat["primitives"])
        names = {p["name"] for p in cat["primitives"]["cylinder"]["params"]}
        self.assertTrue({"radius", "height"} <= names)
        self.assertIn("fillet", cat["modifiers"])
        self.assertEqual(cat["modes"], ["add", "cut", "intersect"])

    def test_box_then_hole_is_measured_after_every_call(self):
        box = _call(self.server, "gary_scene_add", project=PROJECT, type="box", params='{"size":[30,30,30]}')
        self.assertTrue(box["ok"], box)
        self.assertEqual(box["faces"], 6)
        self.assertEqual([round(v, 3) for v in box["measured"]["size"]], [30.0, 30.0, 30.0])
        self.assertAlmostEqual(box["measured"]["volume"], 27000.0, places=1)
        self.assertEqual(len(box["features"]), 1)

        hole = _call(self.server, "gary_scene_add", project=PROJECT, type="cylinder",
                     params='{"radius":5,"height":40}', mode="cut")
        self.assertTrue(hole["ok"], hole)
        self.assertEqual(hole["faces"], 7)
        self.assertAlmostEqual(hole["measured"]["volume"], 27000.0 - math.pi * 25 * 30, places=1)
        self.assertEqual(len(hole["features"]), 2)
        self.assertTrue(any(f["surfaceType"] == "cylinder" for f in hole["face_list"]))

        state = _call(self.server, "gary_scene_state", project=PROJECT)
        self.assertEqual(state["faces"], 7)
        self.assertTrue(os.path.exists(state["step_path"]))

        undone = _call(self.server, "gary_scene_undo", project=PROJECT)
        self.assertEqual(undone["faces"], 6)
        self.assertAlmostEqual(undone["measured"]["volume"], 27000.0, places=1)

    def test_project_name_cannot_escape_projects(self):
        for bad in ("../escape", "a/b", ".hidden", "x" * 65, ""):
            r = _call(self.server, "gary_scene_add", project=bad, type="box", params='{"size":[1,1,1]}')
            self.assertFalse(r["ok"], bad)
            self.assertIn("project", r["error"])
        r = _call(self.server, "gary_scene_state", project="../escape")
        self.assertFalse(r["ok"])

    def test_catalogue_lists_the_mesh_import_primitive(self):
        cat = _call(self.server, "gary_scene_types")["result"]
        self.assertIn("import", cat["primitives"])
        self.assertEqual(cat["primitives"]["import"]["params"][0]["name"], "source")

    def test_bad_params_are_reported_not_raised(self):
        r = _call(self.server, "gary_scene_add", project=PROJECT, type="box", params="not json")
        self.assertFalse(r["ok"])
        self.assertIn("not valid JSON", r["errors"][0])
        r = _call(self.server, "gary_scene_add", project=PROJECT, type="box", params='{"radius":5}')
        self.assertFalse(r["ok"])
        self.assertIn("no parameter", r["error"])


if __name__ == "__main__":
    unittest.main()
