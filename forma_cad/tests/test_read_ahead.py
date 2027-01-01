"""The STEP files of one part are read side by side, and a bad one is still named at its own step."""
import os
import tempfile
import threading
import unittest
from unittest import mock

from forma_cad import mesh_import, stop
from forma_cad.scene import Feature


class ReadAhead(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        os.makedirs(os.path.join(self.root.name, "projects"))
        self.features = []
        for name in ("a", "b", "c"):
            source = f"projects/{self.id()}-{name}.step"
            open(os.path.join(self.root.name, source), "w").close()
            self.features.append(Feature(id=name, type="import", params={"source": source}))

    def test_two_are_read_at_the_same_time_and_none_twice(self):
        both, read = threading.Barrier(2, timeout=20), []

        def load(path):
            read.append(path)
            if len(read) < 3:
                both.wait()                 # goes on only when a second one is being read
            return path
        with mock.patch.object(mesh_import.step_in, "load", load), mock.patch.object(mesh_import.os, "cpu_count", lambda: 2):
            mesh_import.read_ahead(self.root.name, self.features)
            mesh_import.read_ahead(self.root.name, self.features)
        self.assertEqual(3, len(read))

    def test_a_bad_file_does_not_stop_the_others_and_stop_does(self):
        def load(path):
            if path.endswith("a.step"):
                raise mesh_import.ImportError_("damaged")
            return path
        with mock.patch.object(mesh_import.step_in, "load", load):
            mesh_import.read_ahead(self.root.name, self.features)
            with self.assertRaisesRegex(mesh_import.ImportError_, "damaged"):
                mesh_import.load_import_shape(self.root.name, self.features[0].params["source"])
            work = stop.Work()
            work.stop()
            with work, self.assertRaises(stop.Stopped):
                mesh_import.read_ahead(self.root.name, [*self.features, Feature(id="d", type="import", params={"source": "projects/d.step"})])


if __name__ == "__main__":
    unittest.main()
