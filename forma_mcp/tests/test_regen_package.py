"""Selector reads must cover every assembly occurrence."""

import tempfile
import unittest
from pathlib import Path

from forma_cad import regen


class WholePackage(unittest.TestCase):
    def test_selectorless_package_is_rebuilt_for_the_whole_entry(self):
        from build123d import Box, Compound, Pos, export_step
        with tempfile.TemporaryDirectory() as tmp:
            step = Path(tmp) / "assembly.step"
            export_step(Compound(children=[Box(10, 10, 10), Pos(40, 0, 0) * Box(10, 10, 10)]), str(step))
            regen.render_package(step).mkdir(parents=True)
            self.assertFalse((regen.render_package(step) / "topology.glb").exists())
            self.assertIsNone(regen.topology_glb_path(step))
            manifest = regen.read_bundle_manifest(step)
            self.assertEqual(manifest["stats"]["faceCount"], 12)
            self.assertEqual(regen.topology_glb_path(step).name, "topology.glb")


if __name__ == "__main__":
    unittest.main()
