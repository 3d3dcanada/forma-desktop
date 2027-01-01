"""A2: a script builds in a child of a warm process and cannot take the caller down."""
from __future__ import annotations

import os
import random
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from forma_cad import worker
from forma_cad.contract import measure_shape

PLATE = """
from build123d import *

def gen_step():
    print("thirty holes")
    plate = Box(120, 80, 6)
    for i in range(6):
        for j in range(5):
            plate -= Pos(-50 + i * 20, -32 + j * 16, 0) * Cylinder(2.5, 10)
    return plate
"""
VOLUME = 120 * 80 * 6 - 30 * 3.141592653589793 * 2.5 ** 2 * 6


class Worker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        worker.stop()
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.addClassCleanup(worker.stop)

    def test_a_second_plate_with_its_step_file_takes_under_a_second(self):
        worker.run(PLATE)
        path = os.path.join(self.folder.name, "STEP", "plate.step")
        begun = time.monotonic()
        built = worker.run(PLATE, step=path)
        took = time.monotonic() - begun
        self.assertIsNone(built.error)
        self.assertEqual([120, 80, 6], built.measured["size"])
        self.assertAlmostEqual(VOLUME, built.measured["volume"], places=2)
        self.assertEqual((1, 36), (built.measured["solids"], built.measured["faces"]))
        self.assertEqual("thirty holes\n", built.printed)
        self.assertAlmostEqual(VOLUME, measure_shape(built.shape)["volume"], places=2)
        from forma_cad.geometry import load_shape
        self.assertAlmostEqual(VOLUME, measure_shape(load_shape(path))["volume"], places=2)
        self.assertLess(took, 1.0)

    def test_crash_loop_and_memory_stay_in_the_child(self):
        for script, kind, words in [
                ("import os\ndef gen_step():\n    os.kill(os.getpid(), 11)", "crashed", "crashed"),
                ("import os\ndef gen_step():\n    os._exit(0)", "crashed", "crashed"),
                ("def gen_step():\n    while True: pass", "op_timeout", "did not finish in 1 seconds"),
                ("def gen_step():\n    return bytearray(10 ** 13)", "op_failed", "more memory")]:
            with self.subTest(script):
                built = worker.run(script, timeout=1)
                self.assertEqual((False, kind), (built.ok, built.kind))
                self.assertIn(words, built.error)
        self.assertTrue(worker.run(PLATE).ok)

    def test_an_error_names_the_line(self):
        for script, line, words in [
                ("def gen_step():\n    a = 1\n    return a / 0", 3, "ZeroDivisionError"),
                ("from build123d import *\ndef gen_step(:\n", 2, "SyntaxError"),
                ("x = 1\n", None, "which function"),
                ("def gen_step():\n    return None", None, "returned nothing"),
                ("def gen_step():\n    return 5", None, "returned int, not a part"),
                ("from build123d import *\ndef gen_step():\n    return Rectangle(5, 5)", None, "no solid")]:
            with self.subTest(script):
                built = worker.run(script)
                self.assertFalse(built.ok)
                self.assertIn(words, built.error)
                self.assertEqual(line, built.line)

    def test_what_a_script_may_return(self):
        for body, volume in [("return Box(2, 2, 2)", 8),
                             ("return [Box(1, 1, 1), Pos(5, 0, 0) * Box(1, 1, 1)]", 2),
                             ("return Compound(children=[Box(1, 1, 1)])", 1),
                             ("with BuildPart() as part:\n        Box(3, 1, 1)\n    return part", 3),
                             ("return Box(2, 1, 1).wrapped", 2)]:
            with self.subTest(body):
                built = worker.run(f"from build123d import *\ndef gen_step():\n    {body}")
                self.assertIsNone(built.error)
                self.assertAlmostEqual(volume, built.measured["volume"], places=3)

    def test_a_script_finds_its_neighbours_and_no_other_scripts_leftovers(self):
        with open(os.path.join(self.folder.name, "params.py"), "w") as f:
            f.write("WIDTH = 7\n")
        script = "from build123d import *\nfrom params import WIDTH\ndef gen_step():\n    return Box(WIDTH, 1, 1)"
        self.assertEqual([7, 1, 1], worker.run(script, folder=self.folder.name).measured["size"])
        self.assertIn("No module named 'params'", worker.run(script).error)

    def test_any_function_can_run_in_the_child(self):
        self.assertNotEqual(os.getpid(), worker.call("os:getpid"))

    def test_a_job_that_changes_its_process_is_the_last_one_there(self):
        worker.call("random:seed", {"a": 1}, keep=False)
        first = random.Random(1).random()
        self.assertNotIn(first, [worker.call("random:random") for _ in range(worker.POOL_SIZE + 1)])


class PoolWorker(Worker):
    """The way Windows does it: processes that stand ready."""

    @classmethod
    def setUpClass(cls):
        patch = mock.patch.dict(os.environ, GARY_WORKER="pool")
        patch.start()
        cls.addClassCleanup(patch.stop)
        super().setUpClass()


@unittest.skipUnless(hasattr(os, "fork"), "Windows has no fork")
class WarmProcess(unittest.TestCase):
    def test_a_job_can_use_every_core(self):
        """The kernel's threads do not come along into a fork, which then waits for them for ever. So the warm process
        must never start them: a check on every core in the writing of its first file once stopped every fillet."""
        code = ("import os, signal\nfrom forma_cad import ops, worker\nworker._get_ready()\n"
                "if os.fork() == 0:\n"
                "    signal.alarm(20)\n"
                "    box, pin = ops.make_primitive('box', {'size': [9, 9, 9]}), ops.make_primitive('sphere', {'radius': 5})\n"
                "    os._exit(0 if ops._sound(ops.boolean(box, pin, 'cut')) else 3)\n"
                "print(os.waitstatus_to_exitcode(os.wait()[1]))")
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual("0", done.stdout.strip(), done.stderr[-400:])


class KernelImports(unittest.TestCase):
    def test_a_part_library_imported_first_does_not_lose_its_places(self):
        """The vendored cad package makes `import build123d` lazy in every process. With bd_warehouse
        imported before it, `with Locations(...)` was then ignored: a bearing's rings sat on its axis."""
        code = ("import forma_cad\nfrom bd_warehouse.bearing import SingleRowDeepGrooveBallBearing\n"
                "print(round(SingleRowDeepGrooveBallBearing('M8-22-7').volume, 1))")
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.stdout.strip(), "1659.0", done.stderr[-400:])


if __name__ == "__main__":
    unittest.main()
