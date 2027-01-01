"""WO-A1: both service STL exits survive removal of cadgen._internal.stl."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock

from build123d import Box
import trimesh
from forma_cad import geometry, service


class ServiceStlTests(unittest.TestCase):
    def test_scene_download_writes_measured_stl_without_printer(self):
        with tempfile.TemporaryDirectory() as directory:
            step = Path(directory) / "source.step"
            geometry.write_shape(Box(20, 10, 4).wrapped, str(step))
            project = SimpleNamespace(features=[], step_path=str(step), step_dir=directory)
            handler = SimpleNamespace(_json=mock.Mock())
            with mock.patch.object(service, "Project") as factory, \
                 mock.patch("pathlib.Path.home", return_value=Path(directory)):
                factory.return_value.load.return_value = project
                service.Handler._handle_download(handler, {"project": ["probe"], "format": ["stl"]})
            status, result = handler._json.call_args.args
            self.assertEqual(status, 200)
            self.assertTrue(result["ok"])
            mesh = trimesh.load(result["saved_to"], force="mesh")
            self.assertTrue(mesh.is_watertight)
            self.assertAlmostEqual(mesh.volume, 800, places=4)
            self.assertAlmostEqual(result["measured"]["volume"], 800, places=4)
