"""WO-A1: a GaryCAD process cannot opt in to CAD or app telemetry."""
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[2]
POLICY = {
    "CAD_TELEMETRY": "0",
    "CADGEN_TELEMETRY": "0",
    "DO_NOT_TRACK": "1",
    "CAD_UPDATE_CHECK": "0",
    "GARY_TELEMETRY_HARD_DISABLE": "1",
}
OPT_IN = {name: "1" if value == "0" else "0" for name, value in POLICY.items()}


class TelemetryDisabled(unittest.TestCase):
    def run_child(self, code):
        result = subprocess.run(
            [sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT,
            env={**os.environ, **OPT_IN}, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout.strip())

    def test_entrypoints_override_inherited_opt_in(self):
        for package in ("forma_cad", "forma_mcp", "nim"):
            with self.subTest(package=package):
                found = self.run_child(f"""
                    import os, json
                    import {package}
                    print(json.dumps({{name: os.environ.get(name) for name in {list(POLICY)!r}}}))
                """)
                self.assertEqual(found, POLICY)

    def test_child_env_rejects_opt_in_overrides(self):
        found = self.run_child(f"""
            import json
            from forma_cad.cadgen_privacy import privacy_env
            env = privacy_env({OPT_IN!r})
            print(json.dumps({{name: env.get(name) for name in {list(POLICY)!r}}}))
        """)
        self.assertEqual(found, POLICY)

    def test_the_library_cannot_reach_its_server_or_its_telemetry(self):
        found = self.run_child("""
            import importlib, json
            import forma_cad
            refused = []
            for name in ("cad_server", "cad_server.analytics", "cad_server._internal.telemetry_send",
                         "cad_server.updates", "cad_mcp"):
                try:
                    importlib.import_module(name)
                except ModuleNotFoundError as error:
                    refused.append("GaryCAD does not run" in str(error))
            print(json.dumps(refused))
        """)
        self.assertEqual(found, [True] * 5)

    def test_a_whole_job_opens_no_connection_and_starts_no_server(self):
        """Build a model of the library's own kind, inspect it, export it and draw it, with every
        socket and every process it might start written down and refused."""
        found = self.run_child("""
            import json, os, sys, tempfile
            tried = []
            def watch(event, args):
                if event in ("socket.connect", "socket.getaddrinfo", "socket.bind", "subprocess.Popen", "os.exec",
                             "os.posix_spawn"):
                    # urllib3 asks once, on import, if this computer has IPv6. Nothing listens and nothing leaves.
                    if event == "socket.bind" and args[1] == ("::1", 0):
                        return
                    tried.append(f"{event} {args}")
                    raise PermissionError(event)
            sys.addaudithook(watch)
            from pathlib import Path
            from forma_cad import cadgen_cli
            with tempfile.TemporaryDirectory() as folder:
                source, step = Path(folder) / "part.py", Path(folder) / "part.step"
                source.write_text(
                    "from cad import step, model\\nfrom build123d import *\\n@step('own.step')\\ndef part():\\n"
                    "    return fillet((Box(20, 10, 4) - Cylinder(2, 9)).edges().filter_by(Axis.Z)[:1], 1)\\n")
                measured = cadgen_cli.generate(source, step)
                facts = cadgen_cli.inspect_step(step)
                made = cadgen_cli.export_mesh(step, {"stl": "", "3mf": "", "glb": ""})
                picture = cadgen_cli.snapshot(str(step), str(Path(folder) / "part.png"))
                print(json.dumps({"tried": tried, "volume": round(measured["volume"] - facts["measured"]["volume"], 3),
                                  "files": sorted(os.listdir(folder)), "ok": made["ok"] and picture["ok"],
                                  "server": [name for name in sys.modules if name.startswith(("cad_server", "cad_mcp"))]}))
        """)
        self.assertEqual(found["tried"], [])
        self.assertEqual(found["server"], [])
        self.assertTrue(found["ok"])
        self.assertAlmostEqual(found["volume"], 0, places=2)
        self.assertEqual(found["files"], ["part.3mf", "part.glb", "part.png", "part.py", "part.step", "part.stl"])


if __name__ == "__main__":
    unittest.main()
