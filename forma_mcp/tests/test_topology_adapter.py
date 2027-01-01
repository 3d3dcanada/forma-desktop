"""The GaryCAD mesh keeps exact face identity across cadgen's surface package change."""
import json
import tempfile
import unittest
from pathlib import Path

from forma_cad import geometry, regen


class TopologyAdapter(unittest.TestCase):
    def test_full_shape_mesh_ranges_and_edit_freshness(self):
        import numpy as np
        import trimesh
        from build123d import Box, Compound, Cylinder, Pos, export_step
        with tempfile.TemporaryDirectory() as tmp:
            step = Path(tmp) / 'two.step'
            export_step(Compound(children=[Box(10, 20, 30), Pos(40, 0, 0) * Box(10, 20, 30)]), step)
            glb = regen.regenerate_topology(str(step))
            bundle = regen.read_bundle(glb)
            manifest = bundle.manifest
            self.assertEqual(manifest['stats']['faceCount'], 12)
            columns = {name:i for i,name in enumerate(manifest['tables']['faceColumns'])}
            mesh = trimesh.load(glb, force='mesh', process=False)
            total = 0
            exact = geometry.enumerate_faces(geometry.load_shape(str(step)))
            for row, face in zip(manifest['faces'], exact):
                start, count = row[columns['triangleStart']], row[columns['triangleCount']]
                self.assertEqual(start, total)
                self.assertGreater(count, 0)
                self.assertEqual(row[columns['ordinal']], face.ordinal)
                center = mesh.triangles_center[start:start+count].mean(axis=0)
                self.assertTrue(np.allclose(center, face.center, atol=1e-5))
                total += count
            self.assertEqual(total, len(mesh.faces))
            self.assertEqual(manifest['bbox']['min'], [-5.0, -10.0, -15.0])
            self.assertEqual(manifest['bbox']['max'], [45.0, 10.0, 15.0])
            self.assertGreater(len(bundle.buffers['edgePositions']), 0)
            export_step(Box(10, 20, 30) - Cylinder(2, 40), step)
            self.assertIsNone(regen.topology_glb_path(step))
            fresh = regen.read_bundle_manifest(step)
            self.assertEqual(fresh['stats']['faceCount'], 7)
            self.assertLess(fresh['measured']['volume'], 6000)

    def test_interrupted_mesh_selector_pair_is_rebuilt(self):
        from build123d import Box, export_step
        with tempfile.TemporaryDirectory() as tmp:
            step = Path(tmp) / 'part.step'
            export_step(Box(10, 10, 10), step)
            glb = regen.regenerate_topology(str(step))
            glb.write_bytes(b'interrupted GLB replacement')
            self.assertIsNone(regen.topology_glb_path(step))
            self.assertEqual(regen.read_bundle_manifest(step)['stats']['faceCount'], 6)
            self.assertEqual(glb.read_bytes()[:4], b'glTF')

    def test_failed_rebuild_restores_step_and_artifacts(self):
        from build123d import Box, export_step
        with tempfile.TemporaryDirectory() as tmp:
            step = Path(tmp) / 'part.step'
            export_step(Box(10, 10, 10), step)
            glb = regen.regenerate_topology(str(step))
            prior = step.read_bytes(), glb.read_bytes()
            with self.assertRaisesRegex(RuntimeError, 'intentional'):
                with regen.preserve_artifacts(str(step)):
                    step.write_text('broken')
                    glb.write_bytes(b'broken')
                    raise RuntimeError('intentional')
            self.assertEqual((step.read_bytes(), glb.read_bytes()), prior)
