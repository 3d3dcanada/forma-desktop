import json
import shutil
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from forma_mcp.tools import cad, pipeline

class Tools:
    def tool(self):
        def register(fn):
            setattr(self, fn.__name__, fn)
            return fn
        return register

class Boundaries(unittest.TestCase):
    def test_pipeline_requires_a_measurement_before_blueprinting(self):
        with tempfile.TemporaryDirectory() as root:
            server = Tools()
            pipeline.register_pipeline_tools(server, root)
            code = "from build123d import *\ndef gen_step():\n    return Box(1, 1, 1)\n"
            with mock.patch.object(cad, "measure_file", return_value=None):
                result = json.loads(server.gary_pipeline("p", "x.py", code=code))
            self.assertFalse(result["ok"], result)
            self.assertEqual(result["steps_failed"][0]["step"], "measure")
            self.assertNotIn("blueprint", result["steps_completed"])

    def test_a_scene_reply_cannot_pass_without_measurement(self):
        from forma_mcp import kernel, scene_local
        from forma_mcp.store import Store
        shutil.rmtree(Store("_test_unmeasured").dir, ignore_errors=True)
        with mock.patch.object(kernel, "measure", return_value=None):
            result = scene_local.apply("_test_unmeasured", "add", {"type": "box", "params": {"size": [1, 1, 1]}, "transform": {}, "mode": "add"})
        shutil.rmtree(Store("_test_unmeasured").dir, ignore_errors=True)
        self.assertFalse(result["ok"], result)
        self.assertIn("could not be measured", result["error"])

    def test_generate_does_not_accept_failed_measurement_or_target(self):
        with tempfile.TemporaryDirectory() as root:
            server = Tools()
            cad.register_cad_tools(server, root)
            code = "from build123d import *\ndef gen_step():\n    return Box(1, 1, 1)\n"
            with mock.patch.object(cad, "measure_file", return_value=None):
                result = json.loads(server.gary_generate("p", "x.py", code=code))
            self.assertFalse(result["ok"], result)
            self.assertIn("could not be measured", result["errors"][0])
            result = json.loads(server.gary_generate("p", "x.py", code=code, expected='{"volume":2}'))
            self.assertFalse(result["ok"], result)
            self.assertEqual(result["result"]["assertion"], "fail")

    def test_generate_rejects_invalid_expected_before_execution(self):
        with tempfile.TemporaryDirectory() as root:
            server = Tools()
            cad.register_cad_tools(server, root)
            with mock.patch.object(cad, "call") as run:
                result = json.loads(server.gary_generate("p", "x.py", code="# test", expected='{"bbox":[1,2]}'))
                self.assertFalse(result["ok"], result)
                run.assert_not_called()

if __name__ == "__main__":
    unittest.main()
