"""The 3D card of gary_look, and that apps which do not know such cards get what they always got."""
import base64
import json
import os
import re
import struct
import tempfile
import unittest
import zlib

import numpy as np

from forma_mcp import card
from forma_mcp.stdio_client import StdioClient, text_of

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOWS_CARDS = {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}}
CODE = "wall = 2  # Wall\nbox = Box(40, 30, 20) - Pos(0, 0, wall) * Box(36, 26, 20)\npin = Pos(30, 0, 5) * Cylinder(3, 10)"


def unpack(blob: str):
    data = zlib.decompress(base64.b64decode(blob))
    size = struct.unpack("<I", data[:4])[0]
    head, at = json.loads(data[4:4 + size]), 4 + size
    for body in head["bodies"]:
        for name, kind, count, wide in (("points", "<u2", body["corners"], 3), ("normals", "i1", body["corners"], 3), ("index", "<u4", body["triangles"], 3),
                                        ("at", "<u2", body["linePoints"], 3), ("ends", "<u4", body["lines"], 2)):
            body[name] = np.frombuffer(data, kind, count * wide, at).reshape(-1, wide)
            at += body[name].nbytes
    assert at == len(data), "bytes left over"
    return head


class Card(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        env = {"GARY_DATA_DIR": cls.home.name, "GARY_SERVICE_URL": "http://127.0.0.1:9"}
        cls.plain = StdioClient(env=env).__enter__()
        cls.knows = StdioClient(env=env, capabilities=KNOWS_CARDS).__enter__()
        made = cls.plain.call("gary_run", {"project": "tray", "code": CODE, "bodies": "box,pin"})
        assert not made.get("isError"), text_of(made)

    @classmethod
    def tearDownClass(cls):
        cls.plain.__exit__(None, None, None)
        cls.knows.__exit__(None, None, None)
        cls.home.cleanup()

    def read(self, uri):
        return self.knows.request("resources/read", {"uri": uri})["result"]["contents"][0]

    def test_an_app_without_cards_gets_the_same_reply(self):
        for arguments in ({"project": "tray"}, {"project": "tray", "body": "box", "cut": "x=0"}, {"project": "tray", "body": "box", "label": "holes"}, {"project": "none"}):
            without, with_ = (client.call("gary_look", arguments) for client in (self.plain, self.knows))
            self.assertEqual(without, with_)
            self.assertLessEqual(set(without), {"content", "isError"})
            self.assertLessEqual([c["type"] for c in without["content"]], ["text", "image"])
        self.assertEqual(self.plain.tools(), self.knows.tools())
        self.assertEqual([t["name"] for t in self.plain.tools() if "_meta" in t], ["gary_look"])

    def test_the_page_is_one_file_that_loads_nothing(self):
        page = self.read(card.PAGE)
        self.assertEqual(page["mimeType"], "text/html;profile=mcp-app")
        self.assertEqual(page["_meta"]["ui"]["csp"], {})
        html = page["text"]
        self.assertEqual(re.findall(r"https?://|\bsrc=|\bhref=|@import|url\(|\bfetch\(|XMLHttpRequest|WebSocket|importScripts", html), [])
        self.assertLess(len(html), 40_000)

    def test_the_part_it_draws_measures_like_the_part(self):
        head = unpack(self.read("ui://forma/part/tray/1")["blob"])
        self.assertEqual([b["name"] for b in head["bodies"]], ["box", "pin"])
        self.assertEqual(head["bodies"][0]["sizes"], [{"name": "wall", "label": "Wall", "value": 2}])
        for body, volume, low, high in zip(head["bodies"], (40 * 30 * 20 - 36 * 26 * 18, np.pi * 9 * 10), ((-20, -15, -10), (27, -3, 0)), ((20, 15, 10), (33, 3, 10))):
            points = body["points"] * head["step"] + head["low"]
            corners = points[body["index"]]
            self.assertAlmostEqual(np.einsum("ij,ij->", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])) / 6 / volume, 1, delta=0.03)
            np.testing.assert_allclose(points.min(axis=0), low, atol=0.02)
            np.testing.assert_allclose(points.max(axis=0), high, atol=0.02)
            across = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
            self.assertGreater(np.einsum("ij,ij->i", across, body["normals"][body["index"][:, 0]]).min(), 0)
            self.assertLess(body["ends"].max(), body["linePoints"])

    def test_it_shows_the_version_that_was_looked_at(self):
        made = self.plain.call("gary_run", {"project": "steps", "code": "part = Box(10, 10, 10)"})
        self.assertFalse(made.get("isError"))
        self.plain.call("gary_run", {"project": "steps", "code": "part = Box(20, 10, 10)"})
        for rev, wide in ((1, 10), (2, 20)):
            head = unpack(self.read(f"ui://forma/part/steps/{rev}")["blob"])
            self.assertAlmostEqual(head["high"][0] - head["low"][0], wide, places=3)

    def test_what_is_not_there_is_an_error_and_makes_nothing(self):
        for uri in ("ui://forma/part/nothing/1", "ui://forma/part/tray/99"):
            with self.assertRaises(KeyError):        # an error and no result
                self.read(uri)
        self.assertFalse(os.path.exists(os.path.join(self.home.name, "projects", "nothing")))

    def test_without_the_studio_there_is_no_address(self):
        self.assertEqual(json.loads(self.read("ui://forma/studio/tray")["text"]), {"url": None})


if __name__ == "__main__":
    unittest.main()
