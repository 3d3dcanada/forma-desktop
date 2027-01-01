"""An installed app that lost its domains folder. The agent tools must start and find all the same."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from forma_mcp.stdio_client import StdioClient, payload_of

ROOT = Path(__file__).resolve().parents[2]


class WithoutDomains(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.base = Path(folder.name).resolve()
        cls.app = cls.base / "app"
        for name in ("forma_cad", "forma_mcp", "garycad", "nim", "overlay", "skills"):
            shutil.copytree(ROOT / name, cls.app / name, ignore=shutil.ignore_patterns("tests", "__pycache__", "node_modules"))
        cls.linked = cls.base / "data"          # how the desktop app lays out its data folder
        cls.linked.mkdir()
        for name in os.listdir(cls.app):
            (cls.linked / name).symlink_to(cls.app / name)

    def client(self, root, profile):
        client = StdioClient(cwd=root, env={"GARY_DATA_DIR": str(self.base / "parts"), "GARY_MCP_PROFILE": profile, "PYTHONPATH": str(root)})
        self.addCleanup(client.close)
        return client

    def names(self, client):
        return {tool["name"] for tool in client.tools()}

    def test_the_full_set_starts_without_the_lookup(self):
        for root in (self.app, self.linked):
            names = self.names(self.client(root, ""))
            self.assertIn("gary_generate", names)
            self.assertNotIn("gary_lookup", names)
            self.assertEqual(len(names), 26)

    def test_the_core_set_finds_a_screw_and_a_shape(self):
        client = self.client(self.app, "core")
        self.assertIn("matches", payload_of(client.call("gary_find", {"query": "M3 socket head cap screw 10 long"})))
        found = payload_of(client.call("gary_find", {"name": "hardware:M3 socket head cap screw 10 long"}))
        self.assertIn("snippet", found)
        self.assertNotIn("real_thread", found)


if __name__ == "__main__":
    unittest.main()
