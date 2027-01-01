"""What is inside the wheels. Builds both, so it needs `uv`."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("uv"), "uv is not installed")
class Wheels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        done = subprocess.run([sys.executable, str(ROOT / "scripts/build_mcp.py"), folder.name], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        cls.folder = Path(folder.name)
        cls.tools = zipfile.ZipFile(next(cls.folder.glob("garycad-*.whl")))
        cls.parts = zipfile.ZipFile(next(cls.folder.glob("garycad_parts-*.whl")))
        cls.addClassCleanup(cls.tools.close)
        cls.addClassCleanup(cls.parts.close)

    def test_the_tools_are_small_and_the_parts_apart(self):
        names = self.tools.namelist()
        for needed in ("skills-garycad/garycad/SKILL.md", "garycad/__init__.py", "forma_mcp/card/look.html"):
            self.assertIn(needed, names)
        self.assertLess(os.path.getsize(self.tools.filename), 4_000_000)
        self.assertFalse([n for n in names if n.endswith((".step", ".stl")) or "/tests/" in n or "templates/junction" in n])
        for needed in ("forma_mcp/fonts/DejaVuSans.ttf", "domains/marine/parts/manifest.json", "overlay/upstream_tools/download_step_part.py"):
            self.assertIn(needed, names)
        self.assertGreater(len([n for n in self.parts.namelist() if n.endswith(".step")]), 2000)

    def test_nothing_private_goes_out(self):
        private = re.compile(rb"/home/(?!user/)\w+/|/Users/\w+/|nvapi-[\w-]{10}|sk-[A-Za-z0-9]{16}|[\w.]+@(?!example)[\w-]+\.(?:com|ca|ai)\b")
        found = []
        for archive in (self.tools, self.parts):
            for name in archive.namelist():
                if name.startswith(("forma_mcp/", "domains/")) and not name.endswith((".step", ".ttf")) and "/licences/" not in name:
                    found += [(name, m.group()) for m in private.finditer(archive.read(name))]
                self.assertNotIn("/3d3d/", name, "3D3D's own parts are not for the package")
        self.assertEqual(found, [])

    def test_nothing_of_ours_goes_out(self):
        import runpy
        check = runpy.run_path(str(ROOT / "packaging/public_domains.py"))["check"]
        for archive in (self.tools, self.parts):
            self.assertEqual([], check(Path(archive.filename)))
        for name in ("domains/mechanisms/threads.py", "domains/mechanisms/outline.py", "domains/marine/data/materials.json", "domains/marine/scripts/lookup.py"):
            self.assertIn(name, self.tools.namelist())

    def test_no_agpl_package_is_asked_for(self):
        meta = next(n for n in self.tools.namelist() if n.endswith("METADATA"))
        self.assertNotRegex(self.tools.read(meta).decode().lower(), r"requires-dist: (pymupdf|playwright)")


if __name__ == "__main__":
    unittest.main()
