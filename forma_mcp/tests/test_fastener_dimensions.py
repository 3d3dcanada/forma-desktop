import unittest

from forma_mcp.tools.fasteners import resolve


class FastenerDimensions(unittest.TestCase):
    def test_pitch_and_length_are_independent(self):
        for query, length in (("M6 x 1 socket head cap screw", 20),
                              ("M6 x 20 socket head cap screw", 20),
                              ("M6x1x30 socket head cap screw", 30),
                              ("M6 x 1 thread 30 long", 30)):
            with self.subTest(query=query):
                result = resolve(query)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["length_mm"], length)

    def test_unavailable_explicit_pitch_is_not_replaced_by_coarse(self):
        result = resolve("M6-0.123 socket head cap screw 20 long")
        self.assertFalse(result["ok"], result)


if __name__ == "__main__":
    unittest.main()
