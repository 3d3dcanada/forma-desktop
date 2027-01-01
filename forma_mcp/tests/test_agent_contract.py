"""WO-A4: published agent contracts match actual kernel and HTTP behavior."""
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from forma_cad import geometry, ops, scene, service, templates
from forma_mcp.tests.test_review_boundaries import Tools
from forma_mcp.tools import project
from forma_mcp.tools.scene import register_scene_tools


class AgentContract(unittest.TestCase):
    def catalogue(self):
        registry = Tools()
        register_scene_tools(registry, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
        return json.loads(registry.gary_scene_types())["result"]

    def test_catalogue_covers_all_scene_types_and_operations(self):
        cat = self.catalogue()
        covered = set(cat["primitives"]) | set(cat.get("operations", {}))
        self.assertEqual(covered, (scene.PRIMITIVES - {"script"}) | scene.JOINTS)
        self.assertEqual(set(cat["modifiers"]), scene.MODIFIERS)
        self.assertEqual(set(cat["modes"]), scene.COMBINE_MODES)

    def test_catalogue_covers_accepted_primitive_parameters(self):
        cat = self.catalogue()
        for kind, accepted in ops.PRIMITIVE_PARAMS.items():
            with self.subTest(kind=kind):
                self.assertEqual({p["name"] for p in cat["primitives"][kind]["params"]}, accepted)
        for kind in ("grommet", "torpedo", "teardrop", "ogive", "airfoil", "light_bezel"):
            schema = templates.GROMMET_PARAMS if kind == "grommet" else templates.PARAMETRIC_SCHEMAS[kind]
            actual = {p["name"]: p["default"] for p in cat["primitives"][kind]["params"]}
            self.assertEqual(actual, {p["key"]: p["default"] for p in schema}, kind)

    def test_catalogue_revolve_and_sketch_names_match_kernel(self):
        cat = self.catalogue()["primitives"]
        self.assertIn("points", {p["name"] for p in cat["revolve"]["params"]})
        self.assertTrue({"op", "angle", "amount"} <= {p["name"] for p in cat["sketch"]["params"]})

    def test_catalogue_box_defaults_match_actual_geometry(self):
        declared = next(p["default"] for p in self.catalogue()["primitives"]["box"]["params"] if p["name"] == "size")
        low, high = geometry.bbox(ops.make_primitive("box", {}))
        self.assertEqual(declared, [round(b-a, 4) for a, b in zip(low, high)])

    def test_loft_and_sweep_honor_the_accepted_center(self):
        for kind in ("loft", "sweep"):
            with self.subTest(kind=kind):
                base = geometry.bbox(ops.make_primitive(kind, {}))
                moved = geometry.bbox(ops.make_primitive(kind, {"center": [7, 11, 13]}))
                for before, after in zip(base, moved):
                    for a, b, delta in zip(before, after, (7, 11, 13)):
                        self.assertAlmostEqual(b-a, delta, places=4)

    def test_http_rejects_malformed_nonobject_and_invalid_length(self):
        for raw, length in ((b"{broken", "7"), (b"[]", "2"), (b"null", "4"), (b"{}", "-1"), (b"{}", "bad")):
            handler = service.Handler.__new__(service.Handler)
            handler.headers = {"Content-Length": length}
            handler.rfile = io.BytesIO(raw)
            with self.subTest(raw=raw, length=length), self.assertRaises(ValueError):
                handler._read_body()

    def test_http_metadata_includes_explicit_non_geometry_measurement(self):
        handler = service.Handler.__new__(service.Handler)
        handler.headers = {}
        handler.wfile = io.BytesIO()
        handler.send_response = mock.Mock()
        handler.send_header = mock.Mock()
        handler.end_headers = mock.Mock()
        handler._json(200, {"projects": []})
        result = json.loads(handler.wfile.getvalue())
        self.assertIs(result["ok"], True)
        self.assertIsNone(result["measured"])
        self.assertTrue(result["measurement_reason"])

    def response_handler(self):
        handler = service.Handler.__new__(service.Handler)
        handler.headers = {}
        handler.wfile = io.BytesIO()
        handler.send_response = mock.Mock()
        handler.send_header = mock.Mock()
        handler.end_headers = mock.Mock()
        handler._json = mock.Mock()
        handler._binary = mock.Mock()
        return handler

    def test_named_step_download_does_not_need_project_named_step(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root, mock.patch.object(service, "DATA_ROOT", root), \
             mock.patch.object(service, "PROJECTS_ROOT", os.path.join(root, "projects")):
            folder = Path(root) / "projects" / "onlypart" / "STEP"
            folder.mkdir(parents=True)
            (folder / "arm.step").write_bytes(b"ISO-10303-21; test fixture")
            handler = self.response_handler()
            handler._handle_download({"project": ["onlypart"], "name": ["arm"], "format": ["step"]})
            handler.send_response.assert_called_once_with(200)
            self.assertEqual(handler.wfile.getvalue(), b"ISO-10303-21; test fixture")

    def test_blueprint_missing_explicit_part_is_not_replaced_by_another(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root, mock.patch.object(service, "DATA_ROOT", root), \
             mock.patch.object(service, "PROJECTS_ROOT", os.path.join(root, "projects")), \
             mock.patch("subprocess.run", return_value=SimpleNamespace(returncode=1, stderr="fixture", stdout="")) as run:
            folder = Path(root) / "projects" / "onlypart" / "STEP"
            folder.mkdir(parents=True)
            (folder / "other.step").write_text("not the requested part")
            handler = self.response_handler()
            handler._handle_blueprint({"project": ["onlypart"], "stepFile": ["missing"]})
            self.assertEqual(handler._json.call_args.args[0], 404)
            run.assert_not_called()

    def test_static_resource_path_cannot_escape_to_prefix_sibling(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            public, private = Path(root) / "dist", Path(root) / "dist-private"
            public.mkdir(); private.mkdir()
            (private / "fixture.txt").write_text("outside static root")
            handler = self.response_handler()
            with mock.patch.object(service, "SKETCHFORGE_DIST", str(public)):
                handler._serve_static("/../dist-private/fixture.txt")
            self.assertEqual(handler._json.call_args.args[0], 403)
            handler._binary.assert_not_called()

    def test_project_creation_refuses_path_escape(self):
        with tempfile.TemporaryDirectory() as root:
            registry = Tools()
            project.register_project_tools(registry, root)
            result = json.loads(registry.gary_project_create("../outside"))
            self.assertFalse(result["ok"])
            self.assertFalse(os.path.exists(os.path.join(root, "outside")))

    def test_published_tool_failure_has_error_and_measured(self):
        from forma_mcp.server import server
        fn = server._tool_manager.get_tool("gary_lookup").fn
        result = json.loads(fn(category="absent", query="x"))
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"])
        self.assertIsNone(result["measured"])
        self.assertTrue(result["measurement_reason"])

    def test_published_tool_exception_is_structured(self):
        from forma_mcp.server import server
        fn = server._tool_manager.get_tool("gary_project_list").fn
        with mock.patch("forma_mcp.tools.project.os.path.isdir", return_value=True), \
             mock.patch("forma_mcp.tools.project.os.listdir", side_effect=OSError("unavailable test directory")):
            result = json.loads(fn())
        self.assertFalse(result["ok"])
        self.assertIn("unavailable test directory", result["error"])
        self.assertNotIn("Traceback", result["error"])


if __name__ == "__main__":
    unittest.main()
