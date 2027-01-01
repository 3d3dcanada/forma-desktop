import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from forma_mcp.tools import cad, pipeline
from forma_mcp.warm import call
from forma_mcp.tests.test_review_boundaries import Tools


class ReuseGeneratedStep(unittest.TestCase):
    def test_description_wrappers_do_not_run_generated_code_twice(self):
        for register, tool in ((cad.register_cad_tools, "gary_generate"),
                               (pipeline.register_pipeline_tools, "gary_pipeline")):
            with self.subTest(tool=tool), tempfile.TemporaryDirectory() as root:
                step = Path(root) / "projects/p/STEP/x.step"
                source = Path(root) / "part.py"
                source.write_text("from build123d import *\ndef gen_step():\n    return Box(1, 1, 1)\n")
                call("forma_mcp.kernel:build_file", str(source), str(step))
                before = step.read_bytes()
                # The model's code need not define gen_step, so running it again would fail.
                generated = {"ok": True, "code": "# nothing to run", "step_path": str(step)}
                server = Tools()
                register(server, root)
                with mock.patch("nim.generate.generate_from_description", return_value=generated):
                    result = json.loads(getattr(server, tool)("p", "x.py", description="a part"))
                self.assertTrue(result["ok"], result)
                self.assertEqual(step.read_bytes(), before, "the checked STEP was regenerated")


if __name__ == "__main__":
    unittest.main()
