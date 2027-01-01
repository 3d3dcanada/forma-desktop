"""The MAC lane brings a part back through GaryCAD's inspect + measure like any other lane (WO-120).

The driver subprocess is faked: it writes a real STEP (build123d) where MAC would and returns
MAC's result dict. No LLM is called.
Run: ./.venv/bin/python -m unittest nim.tests.test_mac_lane
"""

import os
import shutil
import sys
import unittest
from unittest import mock

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)

from nim import mac  # noqa: E402

PROJECT = "_test_mac_lane"


def _fake_driver(request, workdir, forma_root, models, timeout):
    from build123d import Box, Hole, BuildPart, export_step
    with BuildPart() as p:
        Box(40, 40, 40)
        Hole(radius=5)
    step = os.path.join(workdir, "temp_output_1.step")
    export_step(p.part, step)
    with open(os.path.join(workdir, "temp_design_1.py"), "w") as fh:
        fh.write("# EXPECTED_VOLUME_MM3: 60858.4\nfrom build123d import *\n")
    return {"step": step, "stl": None, "iterations": 1, "cwd": workdir, "returncode": 0, "log": "fake"}


class MacLane(unittest.TestCase):
    def setUp(self):
        # This test runs the real MAC lane against the real GARY_ROOT, so corpus capture has
        # to be off or every gate run banks a fake part in projects/_corpus (five of the six
        # rows in the live corpus on 2026-09-06 came from here).
        self._env = mock.patch.dict(os.environ, {"GARY_CORPUS": ""})
        self._env.start()
        self.project_dir = os.path.join(GARY_ROOT, "projects", PROJECT)
        shutil.rmtree(self.project_dir, ignore_errors=True)
        os.makedirs(self.project_dir)

    def tearDown(self):
        shutil.rmtree(self.project_dir, ignore_errors=True)
        self._env.stop()

    def test_part_lands_in_the_project_and_is_measured(self):
        with mock.patch.object(mac, "_run_driver", _fake_driver), \
             mock.patch.object(mac, "available", lambda: (True, "ready")):
            r = mac.generate_via_mac("40 mm cube with a 10 mm hole", self.project_dir, "cube.py", GARY_ROOT,
                                     expected={"bbox": [40, 40, 40], "volume": 60858.41})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["provider"], "mac")
        self.assertTrue(os.path.exists(os.path.join(self.project_dir, "STEP", "cube.step")))
        self.assertTrue(os.path.exists(os.path.join(self.project_dir, "cube.py")))
        self.assertEqual(r["assertion"], "pass")
        self.assertAlmostEqual(r["measured"]["volume"], 60858.41, places=1)
        self.assertEqual(r["attempts"], 1)

    def test_wrong_part_is_reported_not_accepted(self):
        with mock.patch.object(mac, "_run_driver", _fake_driver), \
             mock.patch.object(mac, "available", lambda: (True, "ready")):
            r = mac.generate_via_mac("40 mm cube, no hole", self.project_dir, "cube2.py", GARY_ROOT,
                                     expected={"bbox": [40, 40, 40], "volume": 64000})
        self.assertFalse(r["ok"])
        self.assertEqual(r["assertion"], "fail")
        self.assertIn("Volume is wrong", r["errors"][0])

    def test_unavailable_lane_says_why(self):
        with mock.patch.object(mac, "MAC_PYTHON", "/nonexistent/python"):
            r = mac.generate_via_mac("x", self.project_dir, "x.py", GARY_ROOT)
        self.assertFalse(r["ok"])
        self.assertIn("MAC venv missing", r["errors"][0])


if __name__ == "__main__":
    unittest.main()
