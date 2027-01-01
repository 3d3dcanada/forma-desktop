"""A plain request resolves to the modelled part with its table dimensions (WO-117).

Run: ./.venv/bin/python -m unittest forma_mcp.tests.test_fastener_lookup
"""

import os
import sys
import unittest

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)

from forma_mcp.tools import fasteners  # noqa: E402


class FastenerModel(unittest.TestCase):
    def test_m6_socket_head_cap_screw_reads_iso4762_from_the_table(self):
        r = fasteners.resolve("M6 socket head cap screw, 20 mm long")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["class"], "SocketHeadCapScrew")
        self.assertEqual(r["fastener_type"], "iso4762")
        self.assertEqual(r["size"], "M6-1")
        self.assertEqual(r["length_mm"], 20.0)
        self.assertAlmostEqual(r["head_diameter_mm"], 10.22, places=2)   # ISO 4762 dk max for M6
        self.assertAlmostEqual(r["head_height_mm"], 6.0, places=2)       # ISO 4762 k for M6
        self.assertIn('SocketHeadCapScrew(size="M6-1", length=20, fastener_type="iso4762")', r["snippet"])

    def test_nut_washer_bearing_and_thread(self):
        nut = fasteners.resolve("M8 nut")
        self.assertEqual((nut["class"], nut["size"]), ("HexNut", "M8-1.25"))
        washer = fasteners.resolve("M6 washer")
        self.assertEqual((washer["class"], washer["fastener_type"]), ("PlainWasher", "iso7089"))
        bearing = fasteners.resolve("608 bearing")
        self.assertEqual(bearing["size"], "M8-22-7")
        self.assertTrue(bearing["ok"], bearing)
        thread = fasteners.resolve("M10x1.5 thread 30 long")
        self.assertEqual((thread["major_diameter_mm"], thread["pitch_mm"], thread["length_mm"]), (10.0, 1.5, 30.0))

    def test_unknown_requests_explain_what_is_needed(self):
        r = fasteners.resolve("a widget")
        self.assertFalse(r["ok"])
        self.assertIn("kinds", r)
        r = fasteners.resolve("socket head cap screw")
        self.assertFalse(r["ok"])
        self.assertIn("sizes", r)

    def test_prompt_gains_the_hardware_block_only_when_asked(self):
        from nim.prompts import build_system_prompt
        self.assertIn("bd_warehouse", build_system_prompt("a bracket with two M6 socket head cap screws"))
        self.assertNotIn("bd_warehouse", build_system_prompt("a plain 40 mm cube"))


if __name__ == "__main__":
    unittest.main()
