import unittest
from forma_cad import ops, scene


class ModeValidation(unittest.TestCase):
    def test_unknown_mode_cannot_silently_add_material(self):
        base = scene.Feature(id="b", type="box", params={"size": [10, 10, 10]})
        bad = scene.Feature(id="c", type="cylinder", params={"radius": 2, "height": 20}, mode="subtract")
        for features in ([bad], [base, bad]):
            with self.subTest(count=len(features)), self.assertRaisesRegex(ops.OpError, "unknown combine mode"):
                scene.evaluate(features)


if __name__ == "__main__":
    unittest.main()
