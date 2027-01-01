"""Corpus capture writes one JSONL line per passed part when GARY_CORPUS=1 (WO-119).

Run: ./.venv/bin/python -m unittest nim.tests.test_corpus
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


class Corpus(unittest.TestCase):
    def test_disabled_by_default_writes_nothing(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {"GARY_CORPUS": ""}):
            self.assertIsNone(corpus.record("generate", prompt="a cube", forma_root=root))
            self.assertFalse(os.path.exists(corpus.corpus_path(root)))

    def test_enabled_appends_one_line_with_the_measurement(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {"GARY_CORPUS": "1"}):
            entry = corpus.record(
                "generate", prompt="a 40 mm cube with a 10 mm hole",
                params={"code": "from build123d import *", "measured": {"volume": 60858.4}, "attempts": 1},
                provider="nvidia", project="demo", forma_root=root, ts=1,
            )
            self.assertIsNotNone(entry)
            with open(corpus.corpus_path(root)) as fh:
                lines = fh.read().splitlines()
            self.assertEqual(len(lines), 1)
            row = json.loads(lines[0])
            self.assertEqual(row["prompt"], "a 40 mm cube with a 10 mm hole")
            self.assertEqual(row["params"]["measured"]["volume"], 60858.4)
            self.assertEqual(row["project"], "demo")


if __name__ == "__main__":
    unittest.main()
