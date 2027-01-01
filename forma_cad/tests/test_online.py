"""GaryCAD online: what is closed, and a project that goes out as a tar and comes back the same."""
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from PIL import Image

from forma_cad import document, online, paths, service
from forma_cad.tests.model_server import BOX

CLIENT = {service.CLIENT_HEADER: service.CLIENT_TOKEN}


class Online(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        for patch in (mock.patch.object(paths, "PROJECTS_ROOT", self.folder.name), mock.patch.object(service, "PROJECTS_ROOT", self.folder.name),
                      mock.patch.object(online, "ON", True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.folder.cleanup)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), service.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, body=None):
        asked = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}", body, CLIENT)
        try:
            with urllib.request.urlopen(asked, timeout=30) as reply:
                return reply.read()
        except urllib.error.HTTPError as error:
            return error.read()

    def test_closed_online(self):
        for path in online.CLOSED:
            said = json.loads(self.ask(path, b"{}"))
            self.assertEqual((said["ok"], said["kind"]), (False, "not_online"), path)
        self.assertTrue(json.loads(self.ask("/forma/config"))["online"])
        self.assertIsNone(json.loads(self.ask("/forma/health"))["agentSetup"])

    def test_not_there_on_a_persons_own_computer(self):
        with mock.patch.object(online, "ON", False):
            self.assertFalse(json.loads(self.ask("/forma/online/projects"))["ok"])
            self.assertFalse(json.loads(self.ask("/forma/online/project?project=a", b"x"))["ok"])
            self.assertFalse(json.loads(self.ask("/forma/config"))["online"])
        self.assertEqual(service.HOST, "127.0.0.1")

    def test_a_project_comes_back_the_same(self):
        document.manage(None, "create", "Box")
        before = online.stamps()["projects"]
        self.assertEqual(list(before), ["Box"])
        tar = self.ask("/forma/online/project?project=Box")
        document.manage("Box", "delete")
        self.assertEqual(online.stamps()["projects"], {})
        self.assertTrue(json.loads(self.ask("/forma/online/project?project=Box", tar))["ok"])
        self.assertEqual(document.open_document("Box").read()["doc"]["name"], "Box")
        self.assertIn("already", json.loads(self.ask("/forma/online/project?project=Box", tar))["error"])

    def test_a_broken_tar_leaves_nothing(self):
        for bad in (b"not a tar", b""):
            self.assertFalse(json.loads(self.ask("/forma/online/project?project=Bad", bad))["ok"])
        with self.assertRaises(document.InputError):
            online.unpack("Short", io.BytesIO(b"x"), 10)
        self.assertEqual(os.listdir(self.folder.name), [])

    def test_a_change_changes_the_stamp(self):
        document.manage(None, "create", "Box")
        before = online.stamps()["projects"]["Box"]
        document.save_picture("Box", b"\x89PNG\r\n\x1a\n" + b"0" * 20)
        self.assertNotEqual(online.stamps()["projects"]["Box"], before)

    # ---- the AI that builds here looks at what it made ----

    def test_a_picture_of_everything_in_its_place(self):
        document.manage(None, "create", "Box")
        self.assertIn("nothing to look at", json.loads(self.ask("/forma/online/picture?project=Box"))["error"])
        at = document.open_document("Box")
        at.op("body.add", args={"script": BOX.format(40, 20, 5), "name": "Lid", "color": "#ff6a00"})
        at.op("body.add", args={"script": BOX.format(40, 20, 5), "name": "Box", "color": "#04d9c4", "transform": {"pos": [0, 0, 30], "rot": [0, 0, 90]}})
        one = self.ask("/forma/online/picture?project=Box")
        self.assertTrue(one.startswith(b"\x89PNG\r\n\x1a\n"))
        with Image.open(io.BytesIO(one)) as picture:
            seen = {name for name, colour in (("orange", (255, 106, 0)), ("teal", (4, 217, 196)))
                    if any(sum(abs(a / max(got) - b / max(colour)) for a, b in zip(got, colour)) < 0.2
                           for _, got in picture.convert("RGB").getcolors(1 << 24) if max(got) > 60)}
        self.assertEqual(seen, {"orange", "teal"}, "each body in its own colour")
        with mock.patch.object(online, "ON", False):
            self.assertFalse(json.loads(self.ask("/forma/online/picture?project=Box"))["ok"])


if __name__ == "__main__":
    unittest.main()
