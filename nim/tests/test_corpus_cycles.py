"""Every cycle is banked, and a fail followed by a pass is a repair pair (WO-124).

The R5 night threw away 25 (broken code, failing measurement, corrected code) triples because
only successes were recorded. These tests hold the row and the pairing to that shape.

Run: ./.venv/bin/python -m unittest nim.tests.test_corpus_cycles
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)

from nim import corpus  # noqa: E402

ON = {"GARY_CORPUS": "1"}
OFF = {"GARY_CORPUS": ""}

BROKEN = "from build123d import *\ndef gen_step():\n    return Box(20, 20, 20)\n"
FIXED = "from build123d import *\ndef gen_step():\n    return Box(20, 20, 20) - Cylinder(3, 30)\n"


def _fail(root, ts, code=BROKEN, **kw):
    return corpus.record_cycle(
        project="demo", filename="cube.py", code=code,
        expected={"bbox": [20, 20, 20], "volume": 7151.5},
        measured={"size": [20, 20, 20], "volume": 8000.0},
        assertion="fail",
        assertion_detail="Volume is wrong: measured 8000.00 mm3, required 7151.50 mm3",
        errors=["Volume is wrong: measured 8000.00 mm3, required 7151.50 mm3"],
        elapsed_s=12.5, provider="nvidia", forma_root=root, ts=ts, **kw)


def _pass(root, ts, code=FIXED, **kw):
    return corpus.record_cycle(
        project="demo", filename="cube.py", code=code,
        expected={"bbox": [20, 20, 20], "volume": 7151.5},
        measured={"size": [20, 20, 20], "volume": 7151.5},
        assertion="pass", assertion_detail=None, errors=[],
        elapsed_s=9.0, provider="nvidia", forma_root=root, ts=ts, **kw)


class CorpusCycles(unittest.TestCase):
    def test_disabled_writes_nothing(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, OFF):
            self.assertIsNone(_fail(root, 1000))
            self.assertFalse(os.path.exists(corpus.corpus_path(root)))
            self.assertEqual(corpus.pairs(root), [])

    def test_fail_then_pass_yields_one_pair_carrying_the_numbers(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, ON):
            _fail(root, 1000)
            _pass(root, 1090)
            found = corpus.pairs(root)
            self.assertEqual(len(found), 1)
            pair = found[0]
            self.assertEqual(pair["before"], BROKEN)
            self.assertEqual(pair["after"], FIXED)
            self.assertEqual(pair["seconds_between"], 90.0)
            self.assertEqual(pair["failure"]["measured"]["volume"], 8000.0)
            self.assertEqual(pair["failure"]["expected"]["volume"], 7151.5)
            self.assertIn("Volume is wrong", pair["failure"]["assertion_detail"])

    def test_pass_only_yields_no_pair(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, ON):
            _pass(root, 1000)
            _pass(root, 1010)
            self.assertEqual(corpus.pairs(root), [])

    def test_row_shape_and_hash(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, ON):
            _fail(root, 1000)
            with open(corpus.corpus_path(root)) as fh:
                row = json.loads(fh.read().splitlines()[0])
            self.assertEqual(row["kind"], "cycle")
            self.assertEqual(row["project"], "demo")
            self.assertEqual(row["filename"], "cube.py")
            self.assertEqual(row["path"], "code")
            self.assertEqual(row["elapsed_s"], 12.5)
            import hashlib
            self.assertEqual(row["code_sha256"], hashlib.sha256(BROKEN.encode()).hexdigest())

    def test_pairs_do_not_cross_files(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, ON):
            _fail(root, 1000)
            corpus.record_cycle(project="demo", filename="other.py", code=FIXED,
                                assertion="pass", errors=[], forma_root=root, ts=1010)
            self.assertEqual(corpus.pairs(root), [])

    def test_a_gen_error_row_is_a_failure_even_with_no_assertion(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, ON):
            corpus.record_cycle(project="demo", filename="cube.py", code=BROKEN,
                                assertion="none", errors=["SyntaxError: invalid syntax"],
                                forma_root=root, ts=1000)
            _pass(root, 1005)
            found = corpus.pairs(root)
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["failure"]["errors"], ["SyntaxError: invalid syntax"])

    def test_stats_counts_cycles_pairs_and_pass_rate(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, ON):
            _fail(root, 1000)
            _fail(root, 1010)
            _pass(root, 1020)
            s = corpus.stats(root)
            self.assertEqual(s["cycles"], 3)
            self.assertEqual(s["pairs"], 2)  # both failures pair with the pass that followed
            self.assertAlmostEqual(s["passRate"], 1 / 3, places=4)

    def test_no_ship_sources_are_held_back_from_the_export(self):
        # WO-138: CAD-Coder rows are tagged (new rows by `source`, old rows by their project
        # name) and the default export leaves them out; own work and CADGenBench stay.
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, ON):
            _fail(root, 1000)                                   # own work
            _pass(root, 1010)
            for ts, kw in ((2000, {"source": "cadcoder"}),      # tagged
                           (3000, {"project": "_bench_cadcoder"})):   # pre-field row
                base = dict(project=kw.get("project", "demo"), filename=f"cc_{ts}.py",
                            forma_root=root, source=kw.get("source"))
                corpus.record_cycle(code=BROKEN, assertion="fail", errors=["x"], ts=ts, **base)
                corpus.record_cycle(code=FIXED, assertion="pass", errors=[], ts=ts + 5, **base)
            corpus.record_cycle(project="_bench_cadgenbench", filename="cgb_1.py", code=BROKEN,
                                assertion="fail", errors=["x"], forma_root=root, ts=4000,
                                source="cadgenbench")
            corpus.record_cycle(project="_bench_cadgenbench", filename="cgb_1.py", code=FIXED,
                                assertion="pass", errors=[], forma_root=root, ts=4005,
                                source="cadgenbench")
            shipped = corpus.pairs(root)
            self.assertEqual(sorted(p["source"] or "own" for p in shipped), ["cadgenbench", "own"])
            everything = corpus.pairs(root, ships_only=False)
            self.assertEqual(len(everything), 4)
            self.assertEqual(sum(1 for p in everything if p["source"] == "cadcoder"), 2)
            s = corpus.stats(root)
            self.assertEqual((s["pairs"], s["pairsAll"]), (2, 4))
            self.assertEqual(s["bySource"], {"own": 2, "cadcoder": 4, "cadgenbench": 2})
            self.assertEqual(s["noShipSources"], ["cadcoder"])
            with open(corpus.corpus_path(root)) as fh:
                first = json.loads(fh.readline())
            self.assertIsNone(first["source"])                  # own work carries the field, empty


if __name__ == "__main__":
    unittest.main()
