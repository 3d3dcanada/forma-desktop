"""An unfenced reply that starts with the EXPECTED_ lines must keep them.

Run: ./.venv/bin/python -m unittest nim.tests.test_extract
"""

import os
import sys
import unittest

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)

from nim import measure  # noqa: E402
from nim.generate import _extract_python  # noqa: E402

BODY = "from build123d import *\n\ndef gen_step():\n    with BuildPart() as p:\n        Box(10, 20, 30)\n    return p.part\n"


class ExtractPython(unittest.TestCase):
    def test_fenced_reply_keeps_declared_target(self):
        reply = "Here is the part:\n```python\n# EXPECTED_BBOX_MM: 10 x 20 x 30\n# EXPECTED_VOLUME_MM3: 6000\n" + BODY + "```\n"
        code = _extract_python(reply)
        self.assertEqual(measure.parse_declared(code), {"bbox": [10.0, 20.0, 30.0], "volume": 6000.0})
        self.assertIn("def gen_step", code)

    def test_unfenced_reply_with_leading_target_lines_keeps_them(self):
        reply = "# EXPECTED_BBOX_MM: 10 x 20 x 30\n# EXPECTED_VOLUME_MM3: 6000\n" + BODY
        code = _extract_python(reply)
        self.assertEqual(measure.parse_declared(code), {"bbox": [10.0, 20.0, 30.0], "volume": 6000.0})
        self.assertTrue(code.startswith("# EXPECTED_BBOX_MM"))

    def test_unfenced_reply_with_prose_first_still_finds_the_code(self):
        reply = "Sure, this builds it.\n# EXPECTED_VOLUME_MM3: 6000\n" + BODY
        code = _extract_python(reply)
        self.assertNotIn("Sure,", code)
        self.assertEqual(measure.parse_declared(code), {"volume": 6000.0})


if __name__ == "__main__":
    unittest.main()
