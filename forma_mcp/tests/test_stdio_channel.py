"""Nothing but JSON-RPC may reach the client: not a print from Python, from C++, or from a child.

The proof on the real tools is the smoke run. It drives each of them through a strict client and
fails without forma_mcp/stdio.py, because OpenCASCADE writes its STEP banners to descriptor 1.
"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

NOISY = """
import os, subprocess, sys
from forma_mcp.stdio import claim
channel = claim()
print("from python")
os.write(1, b"from C++\\n")
subprocess.run([sys.executable, "-c", "print('from a child')"])
inherited = subprocess.run([sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"],
                           stdout=subprocess.PIPE, text=True).stdout.strip()
channel.writer.write("request " + channel.reader.readline().strip() + " child read " + inherited + "\\n")
channel.writer.write("café\\n")
channel.writer.flush()
"""


class Channel(unittest.TestCase):
    def test_only_the_private_writer_reaches_the_client(self):
        run = subprocess.run([sys.executable, "-c", NOISY], input="ping\n".encode(),
                             capture_output=True, cwd=ROOT, timeout=60)
        self.assertEqual(run.stdout.decode("utf-8"), "request ping child read ''\ncafé\n")
        for line in (b"from python", b"from C++", b"from a child"):
            self.assertIn(line, run.stderr)

    def test_every_tool_answers_with_nothing_else_on_the_channel(self):
        run = subprocess.run([sys.executable, str(ROOT / "scripts/mcp_smoke.py")],
                             capture_output=True, text=True, cwd=ROOT, timeout=600)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertNotIn("not JSON-RPC", run.stdout)


if __name__ == "__main__":
    unittest.main()
