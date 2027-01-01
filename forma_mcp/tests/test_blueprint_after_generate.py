"""The drawing exists the moment the part does (WO-118).

Runs the real blueprint package on a STEP written into a scratch project, the way
gary_generate does after every successful build. No model is called.
Run: ./.venv/bin/python -m unittest forma_mcp.tests.test_blueprint_after_generate
"""

import os
import shutil
import sys
import unittest

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)

from forma_mcp.tools.blueprint import draw_blueprint  # noqa: E402

PROJECT = "_test_blueprint"


class BlueprintAfterGenerate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project_dir = os.path.join(GARY_ROOT, "projects", PROJECT)
        shutil.rmtree(cls.project_dir, ignore_errors=True)
        os.makedirs(os.path.join(cls.project_dir, "STEP"))
        from build123d import Box, export_step
        cls.step = os.path.join(cls.project_dir, "STEP", "plate.step")
        export_step(Box(60, 40, 6), cls.step)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.project_dir, ignore_errors=True)

    def test_dxf_and_pdf_land_in_the_project_blueprints_dir(self):
        dxf = os.path.join(self.project_dir, "blueprints", "plate.dxf")
        r = draw_blueprint(self.step, dxf)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["paths"]["dxf"], dxf)
        self.assertTrue(os.path.exists(dxf))
        self.assertTrue(os.path.exists(r["paths"]["pdf"]))
        with open(dxf, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        self.assertIn("3D3D", text)
        self.assertNotIn("Fredericton", text)  # no location in the title block (house law)

    def test_the_pdf_is_the_sheet_at_its_true_size_with_its_letters(self):
        """A3 is 420 x 297 mm, and a 60 mm part at 2:1 is 120 mm on the paper: a print can be measured."""
        import pymupdf
        dxf = os.path.join(self.project_dir, "blueprints", "size.dxf")
        with pymupdf.open(draw_blueprint(self.step, dxf)["paths"]["pdf"]) as pdf:
            page = pdf[0]
            mm = 25.4 / 72
            self.assertAlmostEqual(page.rect.width * mm, 420, delta=0.1)
            self.assertAlmostEqual(page.rect.height * mm, 297, delta=0.1)
            lines = [(a, b) for d in page.get_drawings() for kind, *points in d["items"] if kind == "l" for a, b in [points[:2]]]
            wide = [abs(a.x - b.x) * mm for a, b in lines if abs(a.y - b.y) < 0.01]
            self.assertTrue(any(abs(w - 120) < 0.05 for w in wide), sorted(wide)[-5:])
            # A letter is a filled outline of many pieces; without a font each word is one empty box.
            letters = [d for d in page.get_drawings() if d["fill"] is not None and len(d["items"]) > 8]
            self.assertGreater(len(letters), 15)

    def test_missing_step_is_reported(self):
        r = draw_blueprint("/nonexistent/x.step", "")
        self.assertFalse(r["ok"])
        self.assertIn("not found", r["errors"][0])


if __name__ == "__main__":
    unittest.main()
