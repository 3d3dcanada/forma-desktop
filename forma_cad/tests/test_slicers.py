"""Send to slicer: which slicers are found, and that the file opens in a program that lives on without GaryCAD."""
from __future__ import annotations

import json
import os
import signal
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from forma_cad import slicers
from forma_cad.errors import InputError, NotFound
from forma_cad.quote import link
from forma_cad.tests.running_service import RunningService
from forma_cad.tests.test_document import box

# Says how it was started, then stays open as a window would.
STAYS = """#!{python}
import json, os, sys, time
seen = {{"argv": sys.argv[1:], "session": os.getsid(0) == os.getpid(), "pid": os.getpid(), "env": sorted(os.environ)}}
with open({log!r} + ".new", "w") as f:
    json.dump(seen, f)
os.rename({log!r} + ".new", {log!r})
time.sleep(60)
"""


def program(path: Path, text: str = "#!/bin/sh\nexit 0\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


class Found(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.bin = Path(folder.name, "home"), Path(folder.name, "bin")
        self.home.mkdir()
        self.bin.mkdir()
        here = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.bin), "GARY_SLICER": ""})
        here.start()
        self.addCleanup(here.stop)
        only_here = mock.patch.object(slicers, "FLATPAKS", ("~/.local/share/flatpak",))
        only_here.start()
        self.addCleanup(only_here.stop)

    def names(self):
        return [one["name"] for one in slicers.installed()]

    def flatpak(self, app, branch):
        (self.home / ".local/share/flatpak/app" / app / "x86_64" / branch / "active").mkdir(parents=True)

    def test_none(self):
        self.assertEqual([], slicers.installed())
        self.assertIsNone(slicers.prusa())
        with self.assertRaisesRegex(NotFound, "no slicer is installed"):
            slicers.pick()

    def test_programs_and_appimages(self):
        program(self.bin / "bambu-studio")
        old = program(self.home / "Applications" / "OrcaSlicer_Linux_V2.2.0.AppImage")
        new = program(self.home / "Applications" / "orca" / "OrcaSlicer_Linux_V2.3.0.AppImage")
        os.utime(old, (1, 1))
        program(self.home / "PrusaSlicer-2.9.6-x64.AppImage").chmod(0o644)      # nobody said it may run
        self.assertEqual({"OrcaSlicer": [str(new)], "Bambu Studio": [str(self.bin / "bambu-studio")]},
                         {one["name"]: one["argv"] for one in slicers.installed()})
        self.assertEqual("Bambu Studio", slicers.pick("Bambu Studio")["name"])
        with self.assertRaises(InputError) as refused:
            slicers.pick("Cura")
        self.assertEqual("Installed here: OrcaSlicer, Bambu Studio.", refused.exception.hint)

    def test_flatpaks_are_shown_the_folder(self):
        self.flatpak("com.prusa3d.PrusaSlicer", "beta")
        self.flatpak("com.prusa3d.PrusaSlicer", "stable")
        self.assertEqual([], self.names(), "without flatpak itself they do not run")
        program(self.bin / "flatpak")
        self.assertEqual(["flatpak", "run", "--filesystem=/some/folder", "--branch=stable", "com.prusa3d.PrusaSlicer"],
                         slicers.command(slicers.prusa(), "/some/folder"))

    def test_the_owner_chooses(self):
        program(self.bin / "prusa-slicer")
        mine = program(self.home / "tools" / "my-orca-slicer.sh")
        with mock.patch.dict(os.environ, {"GARY_SLICER": "~/tools/my-orca-slicer.sh"}):
            self.assertEqual(["OrcaSlicer", "PrusaSlicer"], self.names())
            self.assertEqual([str(mine)], slicers.pick()["argv"])
        mine.rename(mine.with_name("kiri"))
        with mock.patch.dict(os.environ, {"GARY_SLICER": "~/tools/kiri"}):
            self.assertEqual(["kiri", "PrusaSlicer"], self.names())


class Opened(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.log = self.folder / "started.json"
        self.fake = program(self.folder / "OrcaSlicer", STAYS.format(python=sys.executable, log=str(self.log)))

    def serve(self, slicer) -> RunningService:
        service = RunningService(GARY_SLICER=str(slicer), HOME=str(self.folder), PATH="/nowhere", PYTHONNOUSERSITE="1")
        self.addCleanup(lambda: service.process.poll() is None and service.stop())
        return service

    def part(self, service):
        for name, x in (("Lid", 0), ("Pan & rim", 100)):
            reply = service.post("/forma/document/op", {"project": "p", "op": "body.add",
                                                        "args": {**box(20, 20, 5), "name": name, "transform": {"pos": [x, 0, 2.5]}}})
            self.assertTrue(reply["ok"], reply)
        return reply["bodies"][-1]["id"]

    def test_it_opens_the_3mf_and_outlives_forma(self):
        service = self.serve(self.fake)
        config = service.get("/forma/config")
        self.assertEqual(({"name": "OrcaSlicer"}, ["OrcaSlicer"]), (config["slicer"], config["slicers"]))
        second = self.part(service)
        reply = service.post("/forma/document/slicer", {"project": "p", "bodies": [second]})
        self.assertEqual((True, "OrcaSlicer", "Pan rim.3mf"), (reply["ok"], reply.get("app"), reply.get("filename")), reply)
        seen = json.loads(self.log.read_text())
        self.addCleanup(self.close, seen["pid"])
        (path,) = seen["argv"]          # the file, and no word that would slice it
        self.assertEqual(service.data / "projects/p/exports/Pan rim.3mf", Path(path))
        with zipfile.ZipFile(path) as made:
            self.assertEqual(1, made.read("3D/3dmodel.model").count(b"<mesh>"))
        self.assertTrue(seen["session"], "a program apart")
        self.assertEqual([], [key for key in seen["env"] if key.startswith(("PYTHON", "GARY_", "FORMA_"))])
        every = service.post("/forma/document/slicer", {"project": "p", "slicer": "OrcaSlicer"})
        self.assertEqual("p.3mf", every["filename"])
        self.addCleanup(self.close, json.loads(self.log.read_text())["pid"])
        service.stop()
        time.sleep(0.2)
        os.kill(seen["pid"], 0)         # raises when it is gone

    @staticmethod
    def close(pid):
        os.kill(pid, signal.SIGKILL)

    def test_one_that_cannot_start_is_named(self):
        service = self.serve(program(self.folder / "PrusaSlicer", "#!/bin/sh\nexit 3\n"))
        self.part(service)
        reply = service.post("/forma/document/slicer", {"project": "p"})
        self.assertFalse(reply["ok"])
        self.assertEqual("PrusaSlicer closed again at once (code 3)", reply["error"])
        self.assertIn("open p.3mf from the project's exports folder", reply["hint"])
        self.assertIn("is not installed", service.post("/forma/document/slicer", {"project": "p", "slicer": "Cura"})["error"])
        self.assertIn("there is no body", service.post("/forma/document/slicer", {"project": "p", "bodies": ["b9"]})["error"])

    def test_one_that_hands_the_file_over_is_fine(self):
        service = self.serve(program(self.folder / "PrusaSlicer"))
        self.part(service)
        self.assertTrue(service.post("/forma/document/slicer", {"project": "p"})["ok"])

    @unittest.skipUnless(sys.platform == "linux", "the program that opens a folder has another name here")
    def test_having_it_printed(self):
        """The files, the words and the page. The name comes through whole, and nothing is opened but the folder."""
        opener = program(self.folder / "xdg-open", STAYS.format(python=sys.executable, log=str(self.log)))
        service = RunningService(HOME=str(self.folder), PATH=str(opener.parent), PYTHONNOUSERSITE="1")
        self.addCleanup(service.stop)
        self.assertIn("nothing was exported", service.post("/forma/document/folder", {"project": "p"})["error"])
        second = self.part(service)
        service.post("/forma/document/op", {"project": "p", "op": "body.update", "body": second, "args": {"name": "Théière & lid"}})
        reply = service.post("/forma/document/quote", {"project": "p", "bodies": [second]})
        self.assertEqual("Théière & lid, 20 x 20 x 5 mm (0.79 x 0.79 x 0.2 in)", reply["detail"], reply)
        self.assertEqual(["Théière lid.stl", "Théière lid.step"], reply["files"])
        self.assertEqual("p, 2 bodies, 120 x 20 x 5 mm (4.72 x 0.79 x 0.2 in)", service.post("/forma/document/quote", {"project": "p"})["detail"])
        self.assertFalse(self.log.exists(), "nothing is opened by itself")
        self.assertTrue(service.post("/forma/document/folder", {"project": "p"})["ok"])
        for _ in range(100):
            if self.log.exists() and self.log.read_text():
                break
            time.sleep(0.1)
        seen = json.loads(self.log.read_text())
        self.addCleanup(self.close, seen["pid"])
        self.assertEqual([str(service.data / "projects/p/exports")], seen["argv"])
        self.assertEqual({"Théière lid.stl", "Théière lid.step", "p.stl", "p.step"}, set(os.listdir(seen["argv"][0])))
        address = link(reply["detail"], 2)
        self.assertEqual([reply["detail"] + ", 2 pieces"], parse_qs(urlsplit(address).query)["detail"])
        self.assertTrue(address.startswith(reply["page"]))

    @unittest.skipIf(any(Path(root).expanduser().exists() for root in slicers.FLATPAKS), "a Flatpak may be found")
    def test_without_a_slicer(self):
        service = self.serve(self.folder / "nothing")
        config = service.get("/forma/config")
        self.assertEqual((None, []), (config["slicer"], config["slicers"]))
        reply = service.post("/forma/document/slicer", {"project": "p"})
        self.assertEqual((False, "not_found"), (reply["ok"], reply["kind"]))
        self.assertIn("export a 3MF", reply["hint"])


if __name__ == "__main__":
    unittest.main()
