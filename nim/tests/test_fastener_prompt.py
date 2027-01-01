import re
import unittest
from nim.prompts import FASTENER_CONTEXT


class FastenerPrompt(unittest.TestCase):
    def test_prompt_washer_example_constructs(self):
        from bd_warehouse.fastener import PlainWasher
        line = re.search(r"^washer = .+$", FASTENER_CONTEXT, re.M).group(0)
        scope = {"PlainWasher": PlainWasher}
        exec(line, scope)
        self.assertGreater(scope["washer"].volume, 0)


if __name__ == "__main__":
    unittest.main()
