import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from forma_mcp.tools import cad, pipeline
from forma_mcp.tools._names import generation_paths
from forma_mcp.tests.test_review_boundaries import Tools

class GenerationPaths(unittest.TestCase):
    def test_source_symlink_and_custom_output_cannot_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            outside = Path(tmp) / "outside.py"
            outside.write_text("unchanged")
            (project / "x.py").symlink_to(outside)
            with self.assertRaises(ValueError):
                generation_paths(str(project), "x.py")
            with self.assertRaises(ValueError):
                generation_paths(str(project), "y.py", str(Path(tmp) / "out.step"))
            self.assertEqual(outside.read_text(), "unchanged")

    def test_mac_rejects_filename_before_driver_or_deletion(self):
        from nim import mac
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(mac, "_run_driver") as run, \
             mock.patch.object(mac, "available", return_value=(True, "ready")):
            result = mac.generate_via_mac("test", root, "../outside.py", root)
            self.assertFalse(result["ok"], result)
            run.assert_not_called()

    def test_pipeline_rejects_escaping_names_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            server = Tools()
            pipeline.register_pipeline_tools(server, str(root))
            for project, filename in (("../../escape", "x.py"), ("p", "../../../escape.py"), ("p", ".py")):
                with self.subTest(project=project, filename=filename), mock.patch.object(pipeline, "call") as run:
                    result = json.loads(server.gary_pipeline(project, filename, code="# test"))
                    self.assertFalse(result["ok"], result)
                    run.assert_not_called()
            self.assertFalse((Path(tmp) / "escape.py").exists())


if __name__ == "__main__":
    unittest.main()
