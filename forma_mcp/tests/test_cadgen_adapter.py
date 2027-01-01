"""WO-A1: preserve measured generation and offline pictures when the vendored library moves."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from forma_cad import cadgen_cli

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "forma_cad" / "cadgen_cli.py"


class CadgenAdapterTests(unittest.TestCase):
    def test_plain_generator_builds_inspects_and_invalidates_after_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "part.py"
            step = Path(directory) / "STEP" / "part.step"
            for width, depth in ((20, 10), (30, 10), (30, 15)):
                (source.parent / "dimensions.py").write_text(f"DEPTH = {depth}\n")
                source.write_text("from build123d import Box\nfrom dimensions import DEPTH\n"
                                  f"def gen_step():\n    return Box({width}, DEPTH, 4)\n")
                result = subprocess.run([sys.executable, str(ADAPTER), "gen", str(source),
                                         "--write", str(step)], capture_output=True,
                                        text=True, timeout=120)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = cadgen_cli.inspect_step(step)
                self.assertAlmostEqual(report["measured"]["volume"], width * depth * 4, places=4)
                self.assertAlmostEqual(report["measured"]["size"][0], width, places=4)
                self.assertEqual(report["tokens"][0]["summary"]["faceCount"], 6)
                self.assertEqual(len(report["tokens"][0]["planes"]), 6)
                self.assertIn(f"Box({width}", source.read_text())

    def test_timeout_stops_the_model_instead_of_leaving_a_child(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "slow.py"
            started, finished = Path(directory) / "started", Path(directory) / "finished"
            source.write_text(
                "from pathlib import Path\nimport time\n"
                "def gen_step():\n"
                f"    Path({str(started)!r}).touch()\n"
                "    time.sleep(1)\n"
                f"    Path({str(finished)!r}).touch()\n"
                "    from build123d import Box\n    return Box(1, 1, 1)\n")
            with subprocess.Popen([sys.executable, str(ADAPTER), "gen", str(source),
                                   "--write", str(Path(directory) / "slow.step")],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
                try:
                    deadline = time.monotonic() + 20
                    while not started.exists() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue(started.exists(), "the generator must start before testing its timeout")
                    with self.assertRaises(subprocess.TimeoutExpired):
                        process.communicate(timeout=0.05)
                finally:
                    process.kill()
                    process.communicate()
            time.sleep(1.2)
            self.assertFalse(finished.exists(), "an orphan model kept writing after its timeout")

    def test_invalid_generator_returns_concise_error(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "broken.py"
            source.write_text("def gen_step():\n    raise ValueError('bore radius must be positive')\n")
            result = subprocess.run([sys.executable, str(ADAPTER), "gen", str(source),
                                     "--write", str(Path(directory) / "part.step")],
                                    capture_output=True, text=True, timeout=120)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("bore radius must be positive", result.stderr)
            self.assertNotIn("Traceback (most recent call last)", result.stderr)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1)

    def test_a_picture_needs_no_browser(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as directory:
            source, step, png = (Path(directory) / name for name in ("part.py", "part.step", "part.png"))
            source.write_text("from build123d import Box\ndef gen_step():\n    return Box(20, 10, 4)\n")
            cadgen_cli.generate(source, step)
            result = subprocess.run([sys.executable, str(ADAPTER), "snapshot", "--input", str(step), "--output", str(png),
                                     "--camera", "top", "--width", "320", "--height", "200"],
                                    capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)["ok"])
            with Image.open(png) as image:
                self.assertEqual(image.size, (320, 200))
                self.assertGreater(len(image.convert("RGB").getcolors(1 << 20)), 2)

    def test_render_refuses_a_file_that_is_no_model(self):
        from forma_mcp.tests.test_review_boundaries import Tools
        from forma_mcp.tools.render import register_render_tools

        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / "part.step"
            model.write_text("placeholder")
            toolset = Tools()
            register_render_tools(toolset, str(ROOT))
            missing = str(Path(directory) / "missing.png")
            result = json.loads(toolset.gary_render(str(model), output_path=missing))
            self.assertFalse(result["ok"])
            self.assertIn("part.step", result["errors"][0])
            self.assertFalse(Path(missing).exists())


if __name__ == "__main__":
    unittest.main()
