"""WO-137: every timeout on the generate paths is caught where it fires, returns
ok:false with a message the caller can act on, and records exactly one corpus cycle.

The verification of 2026-09-06 drove each of these four sites with an injected TimeoutExpired:
the exception escaped the tool and zero cycles were recorded. These tests are that probe, kept.
"""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from forma_cad.errors import OpTimeout
from forma_mcp.tests.test_review_boundaries import Tools
from forma_mcp.tools import blueprint, cad, pipeline
from forma_mcp.warm import WarmTimeout
from nim import corpus, generate

CODE = "def gen_step():\n    return None\n"


def _server(root):
    server = Tools()
    cad.register_cad_tools(server, root)
    pipeline.register_pipeline_tools(server, root)
    return server


class Timeouts(unittest.TestCase):
    def test_a_part_that_never_ends_is_stopped_reported_and_recorded(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(corpus, "record_cycle") as rec:
            started = time.monotonic()
            out = json.loads(_server(root).gary_generate(
                project="p", filename="x.py", code="def gen_step():\n    while True: pass\n", timeout_s=10))
            took = time.monotonic() - started
        self.assertFalse(out["ok"])
        self.assertIn("generate exceeded 10 s", out["errors"][0])
        self.assertLess(took, 25, "ten seconds of work plus, at most, one kernel load")
        self.assertEqual(rec.call_count, 1)

    def test_generate_runs_under_the_callers_cap(self):
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(cad, "call", side_effect=WarmTimeout("over")) as call, \
             mock.patch.object(corpus, "record_cycle") as rec:
            out = json.loads(_server(root).gary_generate(
                project="p", filename="x.py", code=CODE, timeout_s=250))
        self.assertIn("exceeded 250 s", out["errors"][0])
        self.assertEqual(call.call_args.kwargs["timeout"], 250)
        self.assertEqual(rec.call_count, 1)

    def test_pipeline_forwards_timeout_to_the_description_path(self):
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(generate, "generate_from_description",
                               return_value={"ok": False, "errors": ["probe"]}) as gen:
            _server(root).gary_pipeline(project="p", filename="x.py",
                                         description="a cube", timeout_s=250)
        self.assertEqual(gen.call_args.kwargs.get("timeout_s"), 250)

    def test_pipeline_blueprint_timeout_is_a_failed_step_not_an_escape(self):
        code = "from build123d import *\ndef gen_step():\n    return Box(20, 20, 20)\n"
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(blueprint, "call", side_effect=WarmTimeout("over")), \
             mock.patch.object(corpus, "record_cycle") as rec:
            out = json.loads(_server(root).gary_pipeline(project="p", filename="x.py", code=code))
        self.assertFalse(out["ok"])
        self.assertIn("generate", out["steps_completed"])
        failed = {f["step"]: f["errors"][0] for f in out["steps_failed"]}
        self.assertIn("timed out (120s)", failed["blueprint"])
        self.assertEqual(rec.call_count, 1)

    def test_nim_inspect_timeout_is_an_inspect_error_the_loop_records(self):
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(generate.worker, "call", side_effect=OpTimeout("it did not finish")):
            inspection, err = generate._run_inspect(root + "/STEP/x.step")
        self.assertIsNone(inspection)
        self.assertIn("inspection exceeded 60 s", err)

        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(generate.providers, "select_effective", return_value=("fake", {})), \
             mock.patch.object(generate, "chat", return_value=CODE), \
             mock.patch.object(generate, "_run_step", return_value=(True, "")), \
             mock.patch.object(generate, "_run_inspect",
                               return_value=(None, "inspection exceeded 60 s")), \
             mock.patch.object(corpus, "record_cycle") as rec:
            out = generate._repair_loop([], root + "/projects/p", "x.py")
        self.assertFalse(out["ok"])
        self.assertEqual(rec.call_count, generate.MAX_ATTEMPTS,
                         "every attempt that fails on inspection is a recorded cycle")

    def test_nim_run_step_timeout_is_a_message(self):
        with tempfile.TemporaryDirectory() as root:
            script = os.path.join(root, "x.py")
            with open(script, "w") as f:
                f.write("while True: pass\n")
            ok, out = generate._run_step(script, root + "/x.step", 1)
        self.assertFalse(ok)
        self.assertIn("generate exceeded 1 s", out)


if __name__ == "__main__":
    unittest.main()
