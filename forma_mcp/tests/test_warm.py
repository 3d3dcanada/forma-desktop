"""The warm CAD process: quick, limited, and never left behind (C3)."""
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from forma_mcp.stdio_client import StdioClient, payload_of
from forma_mcp.warm import Warm, WarmCrashed, WarmError, WarmTimeout

ROOT = Path(__file__).resolve().parents[2]
PLATE = """from build123d import *
def gen_step():
    return Box(60, 40, {h}) - Pos(20, 10, 0) * Cylinder(3, 20)
"""


def children(pid) -> list[int]:
    found = subprocess.run(["ps", "-e", "-o", "pid=,ppid="], capture_output=True, text=True).stdout
    pairs = [tuple(map(int, line.split())) for line in found.splitlines()]
    below = [child for child, parent in pairs if parent == pid]
    return below + [deeper for child in below for deeper in children(child)]


def alive(pid) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except FileNotFoundError:
        return False
    except NotADirectoryError:
        return False


def gone(pids, within=5) -> bool:
    end = time.time() + within
    while time.time() < end:
        if not any(alive(p) for p in pids):
            return True
        time.sleep(0.05)
    return False


class Limits(unittest.TestCase):
    """One warm process for the class; each test runs part code in it."""

    @classmethod
    def setUpClass(cls):
        cls.warm = Warm()
        cls.addClassCleanup(cls.warm.close)
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def build(self, body, timeout=60, warm=None):
        source = self.folder / "part.py"
        source.write_text("from build123d import *\n" + body)
        return (warm or self.warm).call("forma_mcp.kernel:build_file", str(source), str(self.folder / "part.step"),
                                        timeout=timeout)

    def refused(self, body) -> str:
        with self.assertRaises(WarmError) as caught:
            self.build(body)
        return str(caught.exception)

    def test_part_code_is_kept_from_network_programs_and_other_folders(self):
        inside = "def gen_step():\n    {}\n    return Box(1, 1, 1)\n"
        self.assertIn("network", self.refused(inside.format(
            "import socket; socket.create_connection(('127.0.0.1', 9), 1)")))
        self.assertIn("other programs", self.refused(inside.format("import os; os.system('true')")))
        self.assertIn("other programs", self.refused(inside.format("import subprocess; subprocess.run(['true'])")))
        target = Path.home() / "forma-must-not-exist"
        self.assertIn("may not write", self.refused(inside.format(f"open({str(target)!r}, 'w')")))
        self.assertFalse(target.exists())
        self.build(inside.format("pass"))           # and ordinary code still runs

    @unittest.skipUnless(sys.platform.startswith("linux"), "the hard memory limit is a Linux one")
    def test_a_part_that_eats_memory_is_refused(self):
        self.assertIn("memory", self.refused("def gen_step():\n    x = bytearray(40 * 2**30)\n    return Box(1, 1, 1)\n"))
        self.build("def gen_step():\n    return Box(1, 1, 1)\n")

    def test_a_call_that_runs_over_is_stopped_and_the_next_one_works(self):
        warm = Warm()
        self.addCleanup(warm.close)
        first = warm.start().popen.pid
        with self.assertRaises(WarmTimeout):
            self.build("def gen_step():\n    while True: pass\n", timeout=1, warm=warm)
        self.assertTrue(gone([first]))
        self.build("def gen_step():\n    return Box(1, 1, 1)\n", warm=warm)

    def test_a_crash_is_reported_and_the_next_call_works(self):
        warm = Warm()
        self.addCleanup(warm.close)
        with self.assertRaises(WarmCrashed) as caught:
            self.build("def gen_step():\n    import os; os.abort()\n", warm=warm)
        self.assertIn("aborted", str(caught.exception))
        self.build("def gen_step():\n    return Box(1, 1, 1)\n", warm=warm)


@unittest.skipUnless(sys.platform.startswith("linux"), "reads /proc")
class NothingLeftBehind(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.client = StdioClient(cwd=ROOT, env={"GARY_DATA_DIR": folder.name, "GARY_MCP_PROFILE": "full"})
        self.addCleanup(self.client.close)

    def plate(self, height=6):
        return payload_of(self.client.call("gary_generate", {
            "project": "p", "filename": "plate", "code": PLATE.format(h=height), "expected": '{"bbox":[60,40,%d]}' % height}))

    def busy(self):
        """Start a part that never ends, and return once the warm process is running it."""
        body = "import pathlib\ndef gen_step():\n    pathlib.Path(__file__).with_suffix('.go').touch()\n    while True: pass\n"
        folder = Path(self.client_data()) / "projects" / "p"
        threading.Thread(target=self._swallow, args=(body,), daemon=True).start()
        end = time.time() + 60
        while not (folder / "forever.go").exists():
            self.assertLess(time.time(), end, "the endless part never started")
            time.sleep(0.05)

    def client_data(self):
        environ = Path(f"/proc/{self.client.process.pid}/environ").read_bytes().split(b"\0")
        return next(e for e in environ if e.startswith(b"GARY_DATA_DIR=")).split(b"=", 1)[1].decode()

    def _swallow(self, body):
        try:
            self.client.call("gary_generate", {"project": "p", "filename": "forever", "code": body})
        except Exception:  # noqa: BLE001 - the server is taken away on purpose
            pass

    def test_quick_and_clean_after_a_normal_end(self):
        self.assertLess(self.client.initialize_s, 3, "evidence/C3.txt has the real figure, under 1 s")
        self.assertTrue(self.client.tools())
        first = self.plate()
        self.assertTrue(first["ok"], first)
        self.assertTrue(os.path.isfile(first["result"]["preview_png"]))
        started = time.time()
        self.assertTrue(self.plate(8)["ok"])
        self.assertLess(time.time() - started, 6, "evidence/C3.txt has the real figure, under 3 s")
        below = children(self.client.process.pid)
        self.assertTrue(below)
        self.assertEqual(self.client.close(), 0)
        self.assertTrue(gone(below), below)

    def test_client_disconnects_while_a_part_builds(self):
        self.busy()
        below = children(self.client.process.pid)
        started = time.time()
        self.client.close(timeout=10)
        self.assertLess(time.time() - started, 8, "the server must not wait for the part")
        self.assertTrue(below and gone(below), below)

    def test_server_is_killed_while_a_part_builds(self):
        self.busy()
        below = children(self.client.process.pid)
        self.client.process.send_signal(signal.SIGKILL)
        self.assertTrue(below and gone(below), below)

    def test_server_is_asked_to_stop(self):
        self.plate()
        below = children(self.client.process.pid)
        self.client.process.send_signal(signal.SIGTERM)
        self.assertTrue(below and gone(below), below)


if __name__ == "__main__":
    unittest.main()
