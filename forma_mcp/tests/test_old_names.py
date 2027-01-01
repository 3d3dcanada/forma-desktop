"""What people had set up when GaryCAD was called FORMA works for one more version."""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from forma_cad.old_names import carry_over
from forma_mcp.server import build_server

ROOT = Path(__file__).resolve().parents[2]


class OldNames(unittest.TestCase):
    def test_a_tool_answers_to_its_old_name_and_is_listed_under_the_new_one(self):
        for which in ("core", "full"):
            tools = build_server(which)._tool_manager
            names = [tool.name for tool in tools.list_tools()]
            self.assertFalse([name for name in names if not name.startswith("gary_")])
            for name in names:
                self.assertIs(tools.get_tool("forma_" + name[5:]), tools.get_tool(name))
            self.assertIsNone(tools.get_tool("forma_nothing"))

    def test_a_call_by_the_old_name(self):
        said = asyncio.run(build_server("full").call_tool("forma_scene_types", {}))
        self.assertIn("cylinder", str(said))

    @unittest.skipUnless((ROOT / "scripts/old_name.py").is_file(), "that list is not part of this copy")
    def test_nothing_else_says_the_old_name(self):
        """What is left has a reason: python scripts/old_name.py"""
        done = subprocess.run([sys.executable, str(ROOT / "scripts/old_name.py")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_old_settings(self):
        env = {"FORMA_DATA_DIR": "/old", "FORMA_MODEL": "old", "GARY_MODEL": "new", "OTHER": "x"}
        carry_over(env)
        self.assertEqual((env["GARY_DATA_DIR"], env["GARY_MODEL"]), ("/old", "new"))

    def test_the_old_data_folder_setting_and_the_old_key_file(self):
        with tempfile.TemporaryDirectory() as home:
            keys = Path(home, ".config/3d3d/forma.env")
            keys.parent.mkdir(parents=True)
            keys.write_text("FORMA_MODEL=mine\n")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("GARY_", "FORMA_"))}
            code = "import forma_mcp; from forma_cad.paths import DATA_ROOT; from nim import config; print(DATA_ROOT, config.get('GARY_MODEL'), config.source_of('GARY_MODEL'))"
            done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env={**env, "HOME": home, "FORMA_DATA_DIR": home})
            self.assertEqual(done.stdout.split(), [os.path.realpath(home), "mine", str(keys)], done.stderr)


if __name__ == "__main__":
    unittest.main()
