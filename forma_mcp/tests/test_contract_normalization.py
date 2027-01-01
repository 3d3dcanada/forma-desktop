"""Review regressions for geometry measurement and service-owned replies."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from forma_cad.contract import measure_mesh, result_payload
from forma_mcp.contract import _tool_measurement, DESCRIPTIONS
from forma_mcp.tests.test_review_boundaries import Tools
from nim import config


class Normalization(unittest.TestCase):
    def test_closed_mesh_with_inconsistent_winding_has_no_trusted_volume(self):
        import trimesh
        mesh = trimesh.creation.box(extents=[2, 3, 4])
        mesh.faces[0] = mesh.faces[0][::-1]
        self.assertTrue(mesh.is_watertight)
        self.assertFalse(mesh.is_volume)
        measured = measure_mesh(mesh)
        self.assertIsNone(measured["volume"])
        self.assertTrue(measured["volume_reason"])

    def test_download_measurement_reads_the_actual_upstream_result_shape(self):
        payload = result_payload({"ok": True, "result": {"downloads": [{"path": "/tmp/fixture.step"}]}})
        measured = {"size": [2, 3, 4], "volume": 24}
        with mock.patch("forma_mcp.contract._measure_file", side_effect=lambda p: measured if p == "/tmp/fixture.step" else None):
            _tool_measurement("gary_parts_download", payload, {})
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["measured"], measured)

    def test_config_refuses_line_injection_before_writing(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(config, "CONFIG_DIR", root):
            for name, value in (("bad\nINJECTED", "fixture"), ("GOOD", "fixture\nINJECTED=fixture"), ("bad=name", "fixture")):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    config.set_key(name, value, os.path.join(root, "config.env"))
            self.assertFalse(Path(root, "config.env").exists())

    def test_all_published_tools_have_compact_units_and_refusals(self):
        from forma_mcp.server import server
        for tool in server._tool_manager.list_tools():
            with self.subTest(tool=tool.name):
                self.assertIn(tool.name, DESCRIPTIONS)
                self.assertIn("mm", tool.description)
                self.assertLessEqual(len(tool.description.splitlines()), 2)

    def test_tracebacks_are_reduced_to_actionable_reason(self):
        result = result_payload({"ok": False, "errors": ["Traceback (most recent call last):\n  internal frame\nValueError: radius must be positive"]})
        self.assertEqual(result["error"], "ValueError: radius must be positive")
        self.assertEqual(result["errors"], [result["error"]])


if __name__ == "__main__":
    unittest.main()
