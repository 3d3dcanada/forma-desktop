"""WO-A4: failures carry the real cause, and edited parts must measure correctly."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
from nim import edit, generate, providers


class RepairContract(unittest.TestCase):
    def test_http_auth_and_missing_endpoints_are_not_ready(self):
        for status in (401, 403, 404, 429, 500):
            with self.subTest(status=status), mock.patch.object(providers.httpx, "get", return_value=SimpleNamespace(status_code=status)):
                ok, why = providers.ready("openai-compat")
                self.assertFalse(ok)
                self.assertIn(str(status), why)

    def test_generation_reports_final_inspection_failure(self):
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(generate.providers, "select_effective", return_value=("offline", [])), \
             mock.patch.object(generate, "chat", return_value="def gen_step(): pass"), \
             mock.patch.object(generate, "_run_step", return_value=(True, "STEP written")), \
             mock.patch.object(generate, "_run_inspect", return_value=(None, "inspection failed: no solid")):
            result = generate._repair_loop([], root, "x.py")
        self.assertFalse(result["ok"])
        self.assertEqual(result["last_output"], "inspection failed: no solid")
        self.assertIn("inspection failed: no solid", result["error"])

    def test_edit_requires_measurement(self):
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(generate.providers, "select_effective", return_value=("offline", [])), \
             mock.patch.object(generate, "chat", return_value="def gen_step(): pass"), \
             mock.patch.object(generate, "_run_step", return_value=(True, "STEP written")), \
             mock.patch.object(generate, "_run_inspect", return_value=({}, None)), \
             mock.patch("nim.measure.measure_step", return_value=None):
            result = edit.edit_from_instruction("original", "make it taller", root, "x.py")
        self.assertFalse(result["ok"])
        self.assertIn("could not be measured", result["last_output"])

    def test_failed_edit_restores_original_source_and_step(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            step = Path(root, "STEP", "x.step")
            step.parent.mkdir()
            step.write_bytes(b"original STEP")
            def candidate(*args):
                step.write_bytes(b"failed candidate STEP")
                return True, "candidate written"
            with mock.patch.object(generate.providers, "select_effective", return_value=("offline", [])), \
                 mock.patch.object(generate, "chat", return_value="def gen_step(): pass"), \
                 mock.patch.object(generate, "_run_step", side_effect=candidate), \
                 mock.patch.object(generate, "_run_inspect", return_value=({}, None)), \
                 mock.patch("nim.measure.measure_step", return_value=None):
                result = edit.edit_from_instruction("original source", "taller", root, "x.py")
            self.assertFalse(result["ok"])
            self.assertEqual(step.read_bytes(), b"original STEP")
            self.assertEqual(Path(root, "x.py").read_text(), "original source")

    def test_edit_refuses_escaping_filename_before_provider(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(generate.providers, "select_effective") as select:
            result = edit.edit_from_instruction("original", "taller", root, "../escape.py")
        self.assertFalse(result["ok"])
        select.assert_not_called()


if __name__ == "__main__":
    unittest.main()
