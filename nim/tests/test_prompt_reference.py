from pathlib import Path
import re
import unittest
from forma_cad import scripts
from nim import prompts


class PromptReference(unittest.TestCase):
    def test_active_vendor_reference_is_injected(self):
        root = Path(__file__).resolve().parents[2]
        reference = root / "skills/cad/references/build123d-modeling.md"
        self.assertEqual(Path(prompts.REFERENCE_PATH), reference)
        text = reference.read_text()
        sent = prompts.build_system_prompt("marine enclosure")
        for part in re.split(r"(?m)^(?=## )", text)[1:]:
            name = part[3:].splitlines()[0]
            self.assertEqual(name not in ("Contents", "Colour and materials"), part.strip() in sent, name)
        self.assertEqual(Path(prompts.MARINE_DATA_DIR), root / "domains/marine/data")

    def test_the_fixed_text_stays_short(self):
        """Every request pays for it: 21,900 characters were 9,040 tokens of Claude."""
        text = prompts.build_system_prompt("a bracket")
        self.assertLess(len(text), 13_800)
        for left_out in ("Colour and materials", "Cheat Sheet", "# build123d modeling patterns"):
            self.assertNotIn(left_out, text)
        self.assertIn("Cheat Sheet", prompts.for_model(text, "ollama"))
        self.assertEqual(text, prompts.for_model(text, "openai-compat"))

    def test_every_example_runs_and_has_sizes_to_change(self):
        """A model writes what it is shown. With the numbers inside the function or in the calls, its part
        had nothing to change in the tree."""
        examples = re.findall(r"```python\n(.*?)```", prompts.FEW_SHOT_EXAMPLES, re.S)
        self.assertEqual(4, len(examples))
        for code in examples:
            with self.subTest(code.splitlines()[2]):
                sizes = {size["name"]: size["value"] for size in scripts.dimensions(code)}
                self.assertGreaterEqual(len(sizes), 3)
                for size in scripts.dimensions(code):
                    self.assertRegex(code, rf"(?m)^{size['name']} = [\d.]+  # \w")     # at the top, with a label
                part = self.made(code)
                self.assertEqual((1, True), (len(part.solids()), part.is_valid))
                for name, value in sizes.items():       # and every one of them does something
                    other = self.made(scripts.set_dimension(code, name, value * 1.1)[0])
                    self.assertGreater(abs(part.volume - other.volume) + abs(part.matrix_of_inertia[0][0] - other.matrix_of_inertia[0][0]), 0.01, name)

    def test_the_line_for_letters(self):
        line = re.search(r"`(body = text_on\(.*)`", prompts.BASE_SYSTEM)[1]
        code = f"from build123d import *\nfrom garycad import text_on\n\ndef gen_step():\n    body = Box(60, 40, 10)\n    {line}\n    return body\n"
        self.assertTrue(23900 < self.made(code).volume < 23990)

    @staticmethod
    def made(code: str):
        there = {}
        exec(code, there)       # our own text, written in nim/prompts.py
        return there["gen_step"]()


if __name__ == "__main__":
    unittest.main()
