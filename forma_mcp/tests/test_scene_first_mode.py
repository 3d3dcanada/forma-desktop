"""A subtractive first feature must not create material, in either replay lane."""

import unittest

from forma_cad import ops, scene


class FirstMode(unittest.TestCase):
    def test_cut_and_intersect_need_an_existing_body(self):
        for evaluate in (scene.evaluate, scene._evaluate_with_joints):
            for mode in ("cut", "intersect"):
                with self.subTest(evaluate=evaluate.__name__, mode=mode):
                    feature = scene.Feature(id="f1", type="cylinder",
                                            params={"radius": 5, "height": 10}, mode=mode)
                    with self.assertRaisesRegex(ops.OpError, "needs a solid"):
                        evaluate([feature])


if __name__ == "__main__":
    unittest.main()
