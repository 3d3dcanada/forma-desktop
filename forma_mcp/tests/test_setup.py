"""`garycad setup` in a made-up home folder: every app's file, with other people's entries already in it."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest

from forma_mcp import launch, place, setup
from forma_mcp.setup import APPS, Computer

ROOT = Path(__file__).resolve().parents[2]
JSON_WITH_OTHERS = '''{
    "theme": "dark — ünïcode",
    "%s": {
        "other": {"command": "/bin/other", "args": ["-x"], "env": {"TOKEN": "keep-me"}}
    },
    "last": [1, 2.50, null]
}
'''
TOML_WITH_OTHERS = '''# my settings
model = "some-model"   # keep this comment

[mcp_servers.other]
command = "/bin/other"
env = { TOKEN = "keep-me" }

[profiles.fast]
effort = "low"
'''
YAML_WITH_OTHERS = '''# my settings
active_provider: someone
extensions:
  # built in
  developer:
    enabled: true
    type: builtin

  other:
    type: stdio
    cmd: /bin/other   # keep this comment
GOOSE_MODE: "smart_approve"
'''


class FakeHome(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()

    def computer(self, system="linux"):
        return Computer(system, str(self.home), {})

    def run_setup(self, *words, pc=None, answer=None):
        said = []
        code = setup.main(list(words), pc=pc or self.computer(), ask=lambda _: answer, say=lambda text="": said.append(str(text)))
        return code, "\n".join(said)

    def start_text(self, app):
        return {"toml": TOML_WITH_OTHERS, "yaml": YAML_WITH_OTHERS}.get(app.form) or JSON_WITH_OTHERS % app.form.partition(":")[2]

    def test_every_app_on_every_system(self):
        for system in ("linux", "darwin", "win32"):
            for app in APPS:
                with self.subTest(app=app.key, system=system):
                    pc = self.computer(system)
                    path = Path(app.files(pc)[0])
                    path.parent.mkdir(parents=True, exist_ok=True)
                    before = self.start_text(app)
                    path.write_text(before, encoding="utf-8")
                    path.chmod(0o640)
                    self.assertIn(app, setup.found(pc))

                    code, said = self.run_setup(app.key, "--print", pc=pc)
                    self.assertEqual((code, path.read_text(encoding="utf-8")), (0, before), "--print wrote something")
                    self.assertIn(str(path), said)

                    code, said = self.run_setup(app.key, pc=pc)
                    self.assertEqual(code, 0, said)
                    after = path.read_text(encoding="utf-8")
                    self.check_entry(app, before, after)
                    copies = list(path.parent.glob(path.name + ".before-garycad-*"))
                    self.assertEqual([c.read_text(encoding="utf-8") for c in copies], [before])
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
                    self.assertNotIn("keep-me", said, "somebody's token was shown")

                    self.assertIn("nothing to change", self.run_setup(app.key, pc=pc)[1])
                    self.assertEqual(self.run_setup(app.key, "--full", pc=pc)[0], 0)
                    self.assertIn("GARY_MCP_PROFILE", path.read_text(encoding="utf-8"))
                    self.assertEqual(self.run_setup(app.key, "--remove", pc=pc)[0], 0)
                    self.assertEqual(self.data(app, path.read_text(encoding="utf-8")), self.data(app, before))
                    if app.form in ("yaml", "toml"):
                        self.assertEqual(path.read_text(encoding="utf-8").strip(), before.strip())
                    for file in path.parent.iterdir():
                        if file.is_file():
                            file.unlink()

    def data(self, app, text):
        if app.form == "toml":
            return tomllib.loads(text)
        if app.form == "yaml":
            import yaml
            return yaml.safe_load(text)
        return json.loads(text)

    def check_entry(self, app, before, after):
        old, new = self.data(app, before), self.data(app, after)
        group = {"toml": "mcp_servers", "yaml": "extensions"}.get(app.form) or app.form.partition(":")[2]
        entry = new[group].pop("garycad")
        self.assertEqual(old, new, "another entry changed")
        command = [entry.get("command") or entry["cmd"], *entry["args"]]
        self.assertEqual(command, launch.command())
        if app.form != "yaml" and app.form != "toml":
            self.assertEqual(list(old), list(new), "the order changed")
        else:
            for comment in re.findall(r"#.*", before):
                self.assertIn(comment, after)

    def test_the_entry_of_the_old_name_goes(self):
        for app in APPS:
            with self.subTest(app=app.key):
                entry = app.entry(["/old/forma"])
                kind, _, group = app.form.partition(":")
                old = {"json": setup._json, "toml": setup._toml, "yaml": setup._yaml}[kind]("", group, entry, "forma")
                self.assertIn("forma", old)
                self.assertTrue(setup.current(old, app.form))
                self.assertEqual(self.data(app, setup.changed(old, app.form, entry)), self.data(app, setup.changed("", app.form, entry)))

    def test_files_that_are_not_there_yet(self):
        for app in APPS:
            with self.subTest(app=app.key):
                pc = self.computer()
                self.assertEqual(self.run_setup(app.key, pc=pc)[0], 0)
                self.data(app, Path(app.files(pc)[0]).read_text(encoding="utf-8"))

    def test_a_file_it_cannot_read_is_left_alone(self):
        texts = {"json": '{\n  // a comment\n  "a": 1\n}\n', "toml": "not toml = = \n", "yaml": "extensions: {a: {enabled: true}}\n"}
        for app in APPS:
            with self.subTest(app=app.key):
                path = Path(app.files(self.computer())[0])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(texts[app.form.partition(":")[0]])
                code, said = self.run_setup(app.key)
                self.assertEqual(code, 1)
                self.assertIn("left alone", said)
                self.assertIn("garycad", said, "it shows what to add by hand")
                self.assertEqual(path.read_text(), texts[app.form.partition(":")[0]])
                self.assertEqual(len(list(path.parent.glob(path.name + "*"))), 1)

    def test_it_asks_and_touches_only_what_was_picked(self):
        (self.home / ".cursor").mkdir()
        (self.home / ".gemini").mkdir()
        code, said = self.run_setup(answer="2")
        self.assertEqual(code, 0)
        self.assertIn("1  Cursor", said)
        self.assertFalse((self.home / ".cursor" / "mcp.json").exists())
        self.assertTrue((self.home / ".gemini" / "settings.json").exists())
        for answer in ("", "9", "nonsense"):
            self.run_setup(answer=answer)
        self.assertFalse((self.home / ".cursor" / "mcp.json").exists())
        self.assertEqual(self.run_setup("notepad")[0], 2)

    def test_the_skill_goes_where_the_app_reads_skills(self):
        ours = Path(setup.SKILL).read_text(encoding="utf-8")
        self.assertRegex(ours, r"\A---\nname: garycad\ndescription: .{60,1000}\n---\n")
        where = {"claude-code": ".claude/skills", "codex": ".agents/skills", "cursor": ".cursor/skills", "vscode": ".copilot/skills",
                 "windsurf": ".codeium/windsurf/skills", "goose": ".agents/skills", "gemini": ".agents/skills"}
        self.assertEqual({a.key for a in APPS if a.skills}, set(where))
        for key, folder in where.items():
            path = self.home / folder / "garycad" / "SKILL.md"
            self.assertIn(str(path), self.run_setup(key, "--print")[1])
            self.assertEqual(self.run_setup(key)[0], 0)
            self.assertEqual(path.read_text(encoding="utf-8"), ours)
        shared = self.home / ".agents/skills/garycad/SKILL.md"
        self.assertIn("Goose uses it", self.run_setup("codex", "--remove")[1])
        self.run_setup("goose", "--remove")
        self.assertTrue(shared.exists())
        self.run_setup("gemini", "--remove")
        self.assertFalse(shared.parent.exists())

    def test_somebody_elses_skill_is_not_lost(self):
        path = self.home / ".cursor/skills/garycad/SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("my own")
        self.run_setup("cursor")
        self.assertEqual([c.read_text() for c in path.parent.glob("SKILL.md.before-garycad-*")], ["my own"])
        path.write_text("changed by hand")
        self.assertIn("left alone", self.run_setup("cursor", "--remove")[1])
        self.assertEqual(path.read_text(), "changed by hand")

    def test_a_linked_settings_file_stays_linked(self):
        real = self.home / "dotfiles.json"
        real.write_text("{}")
        (self.home / ".cursor").mkdir()
        (self.home / ".cursor" / "mcp.json").symlink_to(real)
        self.run_setup("cursor")
        self.assertTrue((self.home / ".cursor" / "mcp.json").is_symlink())
        self.assertIn("garycad", json.loads(real.read_text())["mcpServers"])


class Starting(unittest.TestCase):
    def test_the_command_it_writes_starts_from_any_folder(self):
        from forma_mcp.stdio_client import StdioClient
        with tempfile.TemporaryDirectory() as tmp, StdioClient(launch.command(), cwd=tmp, env={"GARY_DATA_DIR": tmp, "PYTHONPATH": ""}) as client:
            self.assertEqual(client.info["serverInfo"], {"name": "garycad", "version": place.version()})

    def test_the_repository_settings_work_in_any_clone(self):
        text = (ROOT / ".mcp.json").read_text()
        self.assertNotRegex(text, r"/home/|/Users/|[A-Z]:\\\\")
        servers = json.loads(text)["mcpServers"]
        self.assertEqual(list(servers), ["garycad"])
        from forma_mcp.stdio_client import StdioClient
        entry = servers["garycad"]
        words = [entry["command"], *(a.replace("${CLAUDE_PROJECT_DIR:-.}", str(ROOT)) for a in entry["args"])]
        with tempfile.TemporaryDirectory() as tmp, StdioClient(words, cwd=tmp, env={"GARY_DATA_DIR": tmp, **entry["env"]}) as client:
            self.assertEqual(len(client.tools()), 27)

    def test_the_command_line(self):
        ask = lambda *words: subprocess.run([sys.executable, "-m", "forma_mcp", *words], cwd=ROOT, capture_output=True, text=True)  # noqa: E731
        self.assertEqual(ask("--version").stdout, f"garycad {place.version()}\n")
        self.assertIn("doctor", ask("--help").stdout)
        self.assertEqual(ask("fly").returncode, 2)

    def test_a_tool_without_its_extra_gives_the_line_to_run(self):
        from forma_mcp.contract import _missing_extra
        for tool, extra in (("gary_generate", "gen"), ("gary_printer_upload", "printer")):
            payload = {"ok": False, "errors": ["ModuleNotFoundError: No module named 'httpx'"]}
            _missing_extra(tool, payload)
            self.assertIn(place.install_line(extra), payload["error"])
            self.assertIn(extra, place.install_line(extra))

    def test_an_installed_package_keeps_projects_with_the_desktop_app(self):
        for system, end in (("linux", ".local/share/ca.3d3d.forma"), ("darwin", "Library/Application Support/ca.3d3d.forma"),
                            ("win32", "AppData/Roaming/ca.3d3d.forma")):
            self.assertEqual(place.user_data(system, "/h", {}).replace(os.sep, "/"), "/h/" + end)


if __name__ == "__main__":
    unittest.main()
