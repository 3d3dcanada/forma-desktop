"""A stranger's script computes, and that is all it can do (apart.py). Here the filter in the kernel is tried in a fork of
this process; the other user and the warden are only in the container, where online/test/online.test.mjs tries them."""
import json
import os
import platform
import subprocess
import sys
import unittest

from forma_cad import apart, document, makers, worker
from forma_cad.contract import measure_shape
from forma_cad.errors import InputError

BOX = "\ndef gen_step():\n    from build123d import Box\n    return Box(1, 2, 3)\n"
REFUSED = {
    "writes a file": "open('/tmp/garycad-apart', 'w')",
    "adds to one": "open(__import__('sys').executable, 'ab')",
    "makes a folder": "import os; os.mkdir('/tmp/garycad-apart')",
    "deletes": "import os; os.unlink('/etc/hostname')",
    "renames": "import os; os.rename('/etc/hostname', '/tmp/x')",
    "opens a line": "import socket; socket.create_connection(('127.0.0.1', 4193), 1)",
    "starts a program": "import subprocess; subprocess.run(['true'])",
    "becomes another program": "import os; os.execv('/bin/true', ['true'])",
    "goes on as a second process": "import os; os.fork()",
    "sends a signal": "import os; os.kill(os.getppid(), 0)",
    "asks the kernel itself": "import ctypes, os; c = ctypes.CDLL(None, use_errno=True); c.socket(2, 1, 0) < 0 and (_ for _ in ()).throw(PermissionError(ctypes.get_errno(), 'refused'))",
    "sets the filter aside": "import ctypes; c = ctypes.CDLL(None, use_errno=True); c.prctl(22, 0, 0, 0, 0) < 0 and (_ for _ in ()).throw(PermissionError(ctypes.get_errno(), 'refused'))",
}


@unittest.skipUnless(sys.platform == "linux" and platform.machine() == "x86_64", "the filter is for the container online")
class Apart(unittest.TestCase):
    def build(self, *jobs: tuple[str, bool]) -> list[dict]:
        """Each script in a fork of a process of its own. This one has threads by now, and a fork of it may wait for ever."""
        done = subprocess.run([sys.executable, "-m", "forma_cad.tests.test_apart"], input=json.dumps(jobs), capture_output=True, text=True, timeout=300)
        return [json.loads(line) for line in done.stdout.splitlines()] or self.fail(done.stderr)

    def test_every_maker_of_ours_measures_the_same(self):
        codes = {f"{maker['id']} {body['piece']}": makers.script(maker["code"], body["piece"], makers.usual(maker)) for maker in makers.listed() for body in maker["bodies"]}
        answers = self.build(*[(code, closed) for code in codes.values() for closed in (True, False)])
        for name, inside, outside in zip(codes, answers[::2], answers[1::2], strict=True):
            with self.subTest(name):
                self.assertEqual(outside["size"], inside.get("size"), inside)
                self.assertAlmostEqual(outside["volume"], inside["volume"], places=6)

    def test_what_it_cannot_do(self):
        for what, answer in zip(REFUSED, self.build(*[(line + BOX, True) for line in REFUSED.values()]), strict=True):
            with self.subTest(what):
                self.assertIn("PermissionError", answer.get("error", "it could"))

    def test_an_answer_is_never_trusted(self):
        for data in (b"", b"J", b"J[]", b"J{}", b"\x80\x04N.", b'J{"error": {"a": 1}, "line": "x"}'):
            self.assertIsInstance(apart.read(data)["error"], str)
        self.assertEqual(b"shape", apart.read(b"Sshape"))

    def test_here_it_is_not_offered(self):
        made = worker.run(BOX, "gen_step", stranger=True)
        self.assertEqual((False, "a maker from the site works only in GaryCAD online"), (made.ok, made.error))


class Marked(unittest.TestCase):
    def test_who_made_it(self):
        self.assertEqual({"id": "m1", "name": "Hook"}, document._maker({"id": "m1", "name": "Hook"}))
        for wrong in ("m1", {}, {"id": "m1"}, {"id": "m1", "name": 3}, {"id": "m1", "name": "Hook", "trusted": "yes"}, {"id": "m1", "name": "x" * 201}):
            with self.assertRaises(InputError):
                document._maker(wrong)
        self.assertTrue(document._strange({"script": "makers/hook.py"}))
        self.assertTrue(document._strange({"script": "source/hook.py", "maker": {}}))
        self.assertFalse(document._strange({"script": "source/hook.py"}))


def _alone() -> None:
    """What `build` starts: jobs on stdin, an answer a line."""
    worker._get_ready()
    for code, closed in json.load(sys.stdin):
        read, write = os.pipe()
        if os.fork() == 0:
            try:
                if closed:
                    apart._refuse()
                answer = measure_shape(worker.as_shape(worker.execute(code, "gen_step", None, "maker.py", saved=False)))
            except BaseException as exc:  # noqa: BLE001
                answer = worker.said(exc)
            os.write(write, json.dumps(answer).encode())
            os._exit(0)
        os.close(write)
        with os.fdopen(read, "rb") as f:
            print(f.read().decode())
        os.wait()


if __name__ == "__main__":
    _alone()
