"""A failed tessellation cannot publish a new STEP."""

import tempfile
import shutil
import unittest
from pathlib import Path
from unittest import mock

from forma_cad import regen, scene


class RegenRollback(unittest.TestCase):
    def test_failed_scene_regen_preserves_step_features_and_bundle(self):
        with tempfile.TemporaryDirectory() as root:
            proj = scene.Project(root, "p")
            feature = proj.add_feature("box", params={"size": [10, 10, 10]})
            step = Path(proj.step_path).read_bytes()
            glb = Path(proj.glb_path).read_bytes()
            def fail(path):
                shutil.rmtree(regen.render_package(path))
                raise RuntimeError("injected mesh failure after package removal")
            with mock.patch.object(regen, "regenerate_topology", side_effect=fail):
                with self.assertRaises(RuntimeError):
                    proj.update_feature(feature.id, params={"size": [20, 10, 10]})
            self.assertEqual(proj.features[0].params["size"], [10, 10, 10])
            self.assertEqual(Path(proj.step_path).read_bytes(), step)
            self.assertEqual(Path(proj.glb_path).read_bytes(), glb)


if __name__ == "__main__":
    unittest.main()
