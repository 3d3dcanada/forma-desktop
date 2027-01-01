"""What build123d brings in for rare jobs waits until one of them asks."""
import subprocess
import sys
import unittest

LOOK = """
import sys, forma_cad, build123d as b
assert not {"sklearn", "IPython", "scipy.stats"} & set(sys.modules), "brought in on import"
part = b.Box(10, 10, 10)
assert "Edge" in b.topology.shape_core.pretty(part.edges()) and "IPython" in sys.modules
import numpy, sklearn.cluster
from build123d import brep_from_stl
assert brep_from_stl.DBSCAN(eps=1, min_samples=1).fit(numpy.zeros((3, 2))).labels_.tolist() == [0, 0, 0]
assert sklearn.cluster.KMeans                       # a script that wants the library itself gets all of it
"""


class Light(unittest.TestCase):
    def test_the_rare_libraries_wait_and_then_work(self):
        done = subprocess.run([sys.executable, "-c", LOOK], capture_output=True, text=True, timeout=120)
        self.assertEqual(0, done.returncode, done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
