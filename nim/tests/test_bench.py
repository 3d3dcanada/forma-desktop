"""WO-131's missing gate (closed by WO-140): the benchmark harness's fixture loader, image
downscale, Chamfer comparison and validity scorer, each against fakes. Nothing here touches the
network, a provider, or the real datasets directory.

Run: ./.venv/bin/python -m unittest nim.tests.test_bench
"""
import base64
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from nim import bench


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


class FixtureLoader(unittest.TestCase):
    def test_loader_reads_generation_and_editing_fixtures_apart(self):
        with tempfile.TemporaryDirectory() as data:
            _write(os.path.join(data, "101", "description.yaml"),
                   "input_type: text+image\ndescription: Reproduce the geometry from the drawing.\n"
                   "input_files: [input.png]\n")
            _write(os.path.join(data, "101", "input.png"), "")
            _write(os.path.join(data, "205", "description.yaml"),
                   "task_type: editing\ninput_type: text+step\ndescription: Add a hole.\n")
            _write(os.path.join(data, "notes.txt"), "not a fixture")
            with mock.patch.object(bench, "CADGENBENCH_DATA", data):
                gen = bench.load_cadgenbench()
                edit = bench.load_cadgenbench(task="editing")
                limited = bench.load_cadgenbench(limit=1)
        self.assertEqual([f["id"] for f in gen], ["101"])
        self.assertEqual(gen[0]["task"], "generation")
        self.assertEqual(gen[0]["input_type"], "text+image")
        self.assertEqual(gen[0]["input_files"], ["input.png"])
        self.assertEqual(gen[0]["description"], "Reproduce the geometry from the drawing.")
        self.assertEqual([f["id"] for f in edit], ["205"])
        self.assertEqual(edit[0]["task"], "editing")
        self.assertEqual(len(limited), 1)

    def test_loader_is_empty_when_the_dataset_is_not_on_disk(self):
        with mock.patch.object(bench, "CADGENBENCH_DATA", "/nonexistent/forma-bench"):
            self.assertEqual(bench.load_cadgenbench(), [])


class DrawingInline(unittest.TestCase):
    def test_a_small_png_goes_inline_as_png(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "small.png")
            Image.new("RGB", (64, 64), (255, 255, 255)).save(path)
            url = bench._data_url(path)
        self.assertTrue(url.startswith("data:image/png;base64,"))

    def test_a_big_png_is_downscaled_to_jpeg_under_the_limit(self):
        import numpy as np
        from PIL import Image
        rng = np.random.default_rng(0)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "big.png")
            # Noise does not compress: a 1024 x 768 noise PNG is well over the inline limit.
            Image.fromarray(rng.integers(0, 255, (768, 1024, 3), dtype=np.uint8)).save(path)
            raw = os.path.getsize(path)
            url = bench._data_url(path, max_bytes=150_000)
        self.assertGreater(raw, 150_000)
        self.assertTrue(url.startswith("data:image/jpeg;base64,"))
        body = base64.b64decode(url.split(",", 1)[1])
        self.assertLess(len(body), raw)
        im = Image.open(__import__("io").BytesIO(body))
        self.assertLessEqual(max(im.size), bench.MAX_IMAGE_EDGE)


class Chamfer(unittest.TestCase):
    def test_same_solid_is_close_and_a_shifted_one_is_farther(self):
        import trimesh
        with tempfile.TemporaryDirectory() as tmp:
            a = os.path.join(tmp, "a.stl")
            b = os.path.join(tmp, "b.stl")
            c = os.path.join(tmp, "c.stl")
            trimesh.creation.box((10, 10, 10)).export(a)
            trimesh.creation.box((10, 10, 10)).export(b)
            shifted = trimesh.creation.box((10, 10, 10))
            shifted.apply_translation((5, 0, 0))
            shifted.export(c)
            same = bench._chamfer(a, b, samples=1500)
            far = bench._chamfer(a, c, samples=1500)
        self.assertIsNotNone(same)
        self.assertLess(same, 1.0)             # random surface samples of one cube: sub-mm
        self.assertGreater(far, same * 2)      # a 5 mm shift is a real distance
        self.assertIsNone(bench._chamfer("/nonexistent.stl", a))


class ValidityScorer(unittest.TestCase):
    def _fake_scorer(self, analyze):
        pkg = types.ModuleType("cadgenbench")
        common = types.ModuleType("cadgenbench.common")
        validity = types.ModuleType("cadgenbench.common.validity")
        validity.analyze_step = analyze
        pkg.common = common
        common.validity = validity
        return mock.patch.dict(sys.modules, {"cadgenbench": pkg, "cadgenbench.common": common,
                                             "cadgenbench.common.validity": validity})

    def test_scorer_output_is_flattened_into_the_row(self):
        report = types.SimpleNamespace(
            validation=types.SimpleNamespace(is_valid=True, is_watertight=True,
                                             topology_errors=["e%d" % i for i in range(12)]),
            measurements=types.SimpleNamespace(
                solid_count=1, shell_count=1, face_count=6, volume=7999.9999,
                bounding_box=types.SimpleNamespace(size_x=20.0, size_y=20.004, size_z=20.0)))
        with self._fake_scorer(lambda path: report):
            out = bench.cadgenbench_validity("/any.step")
        self.assertEqual(out["is_valid"], True)
        self.assertEqual(out["solid_count"], 1)
        self.assertEqual(out["face_count"], 6)
        self.assertEqual(out["volume"], 8000.0)
        self.assertEqual(out["bbox"], [20.0, 20.0, 20.0])
        self.assertEqual(len(out["topology_errors"]), 10)   # capped at ten

    def test_an_unscoreable_candidate_is_an_error_not_a_crash(self):
        def boom(path):
            raise RuntimeError("STEP read failed")
        with self._fake_scorer(boom):
            out = bench.cadgenbench_validity("/any.step")
        self.assertEqual(out, {"error": "STEP read failed"})


if __name__ == "__main__":
    unittest.main()
