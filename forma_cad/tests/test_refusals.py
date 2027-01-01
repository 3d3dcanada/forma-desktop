"""A1: a mistake in a request is refused by name, never ignored and never an HTTP 500."""
from __future__ import annotations

import json
import os
import tempfile
import unittest

from forma_cad.errors import InputError, OpError
from forma_cad.scene import Project, evaluate
from forma_cad.contract import measure_shape
from forma_cad.tests.running_service import RunningService


class FeatureGate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.project = Project(self.root, "part").load()

    def size(self):
        return measure_shape(evaluate(self.project.features))["size"]

    def refused(self, words, act, *args, **kwargs):
        before = [f.id for f in self.project.features]
        with self.assertRaises(InputError) as caught:
            act(*args, **kwargs)
        for word in words:
            self.assertIn(word, str(caught.exception))
        self.assertEqual(before, [f.id for f in self.project.features])

    def test_unknown_transform_key_is_named_with_the_allowed_ones(self):
        self.refused(["'position'", "pos, rot, scale, mirror"], self.project.add_feature,
                     "box", transform={"position": [10, 0, 0]})
        box = self.project.add_feature("box")
        self.refused(["'translate'"], self.project.update_feature, box.id, transform={"translate": [1, 0, 0]})
        self.refused(["'wdith'"], self.project.batch_update_features, [{"id": box.id, "params": {"wdith": 5}}])
        self.refused(["'parms'"], self.project.batch_update_features, [{"id": box.id, "parms": {"size": [1, 1, 1]}}])

    def test_box_takes_sides_and_cylinder_takes_diameter(self):
        box = self.project.add_feature("box", params={"length": 30, "width": 20, "height": 10})
        self.assertEqual([30, 20, 10], self.size())
        self.project.update_feature(box.id, params={"height": 12})
        self.assertEqual([30, 20, 12], self.size())
        self.project.delete_feature(box.id)
        self.project.add_feature("cylinder", params={"diameter": 8, "height": 5})
        self.assertEqual([8, 8, 5], self.size())

    def test_both_forms_at_once_are_refused(self):
        self.refused(["both", "size", "length"], self.project.add_feature,
                     "box", params={"size": [1, 2, 3], "length": 1, "width": 2, "height": 3})
        self.refused(["both", "diameter", "radius"], self.project.add_feature,
                     "cylinder", params={"radius": 4, "diameter": 8, "height": 5})
        self.refused(["height is missing"], self.project.add_feature, "box", params={"length": 1, "width": 2})

    def test_rotation_as_a_list(self):
        self.project.add_feature("box", params={"size": [30, 20, 10]}, transform={"rot": [0, 0, 90]})
        self.assertEqual([20, 30, 10], self.size())

    def test_a_fillet_that_does_not_fit_is_refused_with_a_size_that_does(self):
        self.project.add_feature("box", params={"size": [20, 20, 4]})
        from forma_cad import geometry
        edge = next(e for e in geometry.enumerate_edges(evaluate(self.project.features))
                    if abs(e.center[2]) < 1e-6)
        self.refused(["50 mm does not fit"], self.project.add_feature,
                     "fillet", params={"size": 50}, target={"selector": f"e{edge.ordinal}"})

    def test_a_file_with_an_unknown_key_opens_with_a_warning(self):
        self.project.add_feature("box", params={"size": [30, 20, 10]})
        path = os.path.join(self.root, "projects", "part", "scene.json")
        with open(path) as f:
            scene = json.load(f)
        scene["features"][0]["transform"] = {"position": [5, 0, 0]}
        scene["features"][0]["colour"] = "red"
        with open(path, "w") as f:
            json.dump(scene, f)
        opened = Project(self.root, "part").load()
        self.assertEqual([30, 20, 10], measure_shape(evaluate(opened.features))["size"])
        said = " ".join(opened.state()["warnings"])
        self.assertIn("'position'", said)
        self.assertIn("'colour'", said)

    def test_a_kernel_error_is_an_op_error(self):
        with self.assertRaises(OpError):
            self.project.add_feature("sketch", params={"profile": [[0, 0], [0, 0], [0, 0]]})


class ServiceGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = RunningService()
        cls.addClassCleanup(cls.service.stop)
        cls.service.post("/forma/document/op", {"project": "part", "op": "body.add", "args": {"feature": {"type": "box", "params": {}}}})

    def test_unknown_body_key_is_named(self):
        for path, body, word in [
                ("/forma/document/op", {"project": "part", "op": "undo", "arg": {}}, "arg"),
                ("/forma/check", {"project": "part", "kind": ["walls"]}, "kind"),
                ("/forma/document/export", {"project": "part", "fromat": "stl"}, "fromat")]:
            with self.subTest(path):
                status, reply = self.service.request("POST", path, body)
                self.assertEqual((200, False, "bad_input"), (status, reply["ok"], reply["kind"]))
                self.assertIn(repr(word), reply["error"])
                self.assertIn("takes", reply["error"])
                self.assertTrue(reply["hint"])

    def test_import_without_a_file(self):
        status, reply = self.service.request("POST", "/forma/document/import", {"project": "part"})
        self.assertEqual(200, status)
        self.assertIn("import needs a file", reply["error"])

    def test_no_bad_input_is_a_500(self):
        """Every route that stays on this machine, with each of its keys set to each wrong thing."""
        from forma_cad.routes import ROUTES
        away = ("/forma/ai/", "/forma/provider/key", "/forma/document/slicer", "/forma/document/folder")
        good = {"project": "part", "op": "body.update", "body": "b1", "args": {}, "bodies": ["b1"], "kinds": ["walls"],
                "format": "step", "from": ["other"], "do": "create", "filename": "a.stl"}
        wrong = [None, "", "zzz", -1, 0, 1e300, True, [], {}, [None], ["a", "b", "c"], {"zzz": 1}, [[1]], [1, 2, 3]]
        tried = 0
        for path, keys in ROUTES.items():
            if path.startswith(away):
                continue
            bodies = [{}, *({**{k: good[k] for k in keys if k in good}, key: value} for key in keys for value in wrong)]
            for body in bodies:
                status, reply = self.service.request("POST", path, body)
                tried += 1
                self.assertLess(status, 500, f"{path} {body}: {reply}")
                if not reply["ok"]:
                    self.assertTrue(reply["error"], f"{path} {body}")
                    self.assertNotRegex(reply["error"], r"Traceback|object is not|NoneType|KeyError|/home/|/tmp/",
                                        f"{path} {body}")
        self.assertGreater(tried, 500)

    def test_every_post_route_is_in_the_table(self):
        import re
        from pathlib import Path
        from forma_cad import service
        from forma_cad.routes import ROUTES
        posts = Path(service.__file__).read_text().split("def do_POST")[1].split("    # -- helpers")[0]
        self.assertEqual(set(ROUTES), set(re.findall(r'"(/forma/(?!online/)[a-z_/-]+)"', posts)))


if __name__ == "__main__":
    unittest.main()
