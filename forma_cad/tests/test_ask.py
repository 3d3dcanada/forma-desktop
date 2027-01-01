"""A typed request, from the words to the part: with a stand-in model on this computer, so nothing is paid and nothing is sent.

Run: ./.venv/bin/python -m unittest forma_cad.tests.test_ask
"""
from __future__ import annotations

import http.client
import json
import os
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from forma_cad.tests.model_server import BOX, ModelServer
from forma_cad.tests.running_service import RunningService
from nim import client, providers

LOCAL = {"provider": "ollama", "model": "coder:7b"}
WRONG = "from build123d import *\n\ndef gen_step():\n    return Boxx(1, 2, 3)\n"


class Asking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory(prefix="garycad-home-")     # where the settings go
        cls.model = ModelServer("")
        cls.service = RunningService(HOME=cls.home.name, OLLAMA_HOST=cls.model.url, NVIDIA_API_KEY="", GARY_PROVIDER="ollama")
        cls.addClassCleanup(cls.home.cleanup)
        cls.addClassCleanup(cls.model.stop)
        cls.addClassCleanup(cls.service.stop)

    def ask(self, *answers, wait=0, pace=0.0, path="generate", **body):
        self.model.answers, self.model.wait, self.model.pace = list(answers), wait, pace
        self.model.asked.clear()
        self.model.left = 0
        body = {"description": "a plate"} | body if path == "generate" else body
        return self.service.post(f"/forma/ai/{path}", {**LOCAL, **body})

    def test_words_become_a_part(self):
        made = self.ask(f"Here it is:\n```python\n{BOX.format(40, 20, 6)}```", description="a plate 40 x 20 x 6")
        self.assertEqual([made["ok"], made["attempts"], made["measured"]["size"]], [True, 1, [40, 20, 6]])
        self.assertTrue(made["step"].startswith("ISO-10303-21"))
        self.assertNotIn("doubt", made)
        self.assertEqual(self.model.asked[0]["messages"][-1]["content"], "a plate 40 x 20 x 6")

    def test_any_other_ai_is_set_up_in_the_app(self):
        save = lambda name, value: self.service.post("/forma/provider/key", {"name": name, "value": value})["result"]["providers"]["openai-compat"]
        self.assertEqual(save("GARY_AI_URL", self.model.url.removeprefix("http://") + "/v1/chat/completions")["base_url"], self.model.url + "/v1")
        self.assertFalse(save("GARY_AI_KEY", "a-key-of-somebody")["ready"])
        own = save("GARY_AI_MODEL", "some/model")
        self.assertEqual([own["ready"], own["model"], "a-key-of-somebody" in json.dumps(own)], [True, "some/model", False])
        made = self.ask(BOX.format(40, 20, 6), provider="openai-compat", model=None)
        self.assertEqual([made["ok"], self.model.asked[0]["model"], self.model.keys[-1]], [True, "some/model", "Bearer a-key-of-somebody"])
        self.assertEqual(save("GARY_AI_URL", "openrouter.ai/api/v1/")["base_url"], "https://openrouter.ai/api/v1")
        self.assertFalse(self.service.post("/forma/provider/key", {"name": "GARY_AI_URL", "value": "not an address"}).get("ok"))

    def test_a_mistake_goes_back_to_the_model(self):
        made = self.ask(WRONG, BOX.format(1, 2, 3))
        self.assertEqual([made["ok"], made["attempts"]], [True, 2])
        self.assertIn("Did you mean: 'Box'? (line 4: return Boxx(1, 2, 3))", self.model.asked[1]["messages"][-1]["content"])

    def test_the_last_try_begins_again_the_simple_way(self):
        located = "from build123d import *\n\ndef gen_step():\n    return Box(60, 40, 5) - Hole(radius=3, depth=5, location=(0, 0))\n"
        made = self.ask(located, WRONG, BOX.format(1, 2, 3))
        self.assertEqual([made["ok"], made["attempts"]], [True, 3])
        first, second = (sent["messages"][-1]["content"] for sent in self.model.asked[1:])
        self.assertIn("(line 4: return Box(60, 40, 5) - Hole(radius=3, depth=5, location=(0, 0)))", first)
        self.assertIn("A shape takes no place.", first)                  # what is wrong with this very line
        self.assertNotIn("Do not mend that module", first)
        self.assertIn("Do not mend that module", second)
        self.assertTrue(second.split("\nReturn ONLY")[0].rstrip().endswith("is: a plate"))   # what was asked for comes last
        lazy = self.ask(WRONG, WRONG, second[second.index("from build123d"):])       # a small model gave the example back
        self.assertEqual([lazy["ok"], lazy["kind"]], [False, "not_made"])
        self.ask(WRONG, path="edit", code=BOX.format(1, 2, 3), instruction="make it taller")
        self.assertFalse(any("Do not mend that module" in str(sent["messages"]) for sent in self.model.asked))   # a person's script is not begun again

    def test_a_part_that_was_drawn_is_changed_by_steps(self):
        op = lambda name, args, body=None: self.service.post("/forma/document/op", {"project": "drawn", "op": name, "body": body, "args": args})
        body = op("body.add", {"name": "Plate", "feature": {"type": "box", "params": {"size": [40, 20, 6]}}})["changed"][0]
        op("feature.add", {"type": "hole", "params": {"diameter": 5, "depth": 0}, "mode": "cut", "transform": {"pos": [0, 0, 3]}}, body)
        now = lambda: next(b for b in self.service.get("/forma/document?project=drawn")["doc"]["bodies"] if b["id"] == body)
        hole, wish = now()["features"][1]["id"], {"path": "steps", "project": "drawn", "body": body, "instruction": "make the hole 8 mm"}
        good = json.dumps({"steps": [{"do": "change", "step": hole, "params": {"diameter": 8}}]})
        made = self.ask('{"steps": [{"do": "change", "step": "hole_9", "params": {"diameter": 8}}]}', f"Here:\n```json\n{good}\n```", **wish)
        self.assertEqual([made["ok"], made["attempts"], made["changed"]], [True, 2, [body]])
        self.assertEqual([now()["kind"], now()["features"][1]["params"]["diameter"]], ["features", 8])
        self.assertIn(f"{hole}: hole", self.model.asked[0]["messages"][-1]["content"])
        self.assertIn("has no step 'hole_9'", self.model.asked[1]["messages"][-1]["content"])
        self.assertEqual(self.service.get("/forma/history?project=drawn")["steps"][0]["label"], "Asked: make the hole 8 mm")
        no = self.ask('{"cannot": "It has no lid."}', **wish)
        self.assertEqual([no["ok"], no["kind"], no["error"]], [False, "not_made", "It has no lid."])
        # What the person did to this part meanwhile wins.
        out: list = []
        asked = threading.Thread(target=lambda: out.append(self.ask(good.replace("8", "9"), wait=2, **wish)))
        asked.start()
        time.sleep(0.8)
        op("feature.update", {"id": hole, "params": {"diameter": 6}}, body)
        asked.join()
        self.assertEqual([out[0]["ok"], out[0]["kind"], now()["features"][1]["params"]["diameter"]], [False, "conflict", 6])
        op("body.update", {"locked": True}, body)
        self.assertIn("locked", self.ask(good, **wish)["error"])

    def test_a_part_of_another_size_comes_with_a_doubt(self):
        plain = BOX.format(80, 50, 18)
        made = self.ask(plain, description="a plate 60x40x5 mm with 2 round corners")
        self.assertEqual([made["ok"], made["doubt"]], [True, "It came out as 80 x 50 x 18 mm. You asked for 60 x 40 x 5 mm."])
        made = self.ask(plain, description="a knob 30 mm across and 12 mm high")
        self.assertEqual(made["doubt"], "It came out as 80 x 50 x 18 mm. None of these sizes is in your request.")
        for right in ("a plate 80 x 50 mm, 18 thick", "a block of 5 x 8 x 1,8 cm", "a block 8 by 5 cm and 20 high", "a bracket", "a stand for an M8 screw, 18 mm high and 12 deep"):
            self.assertNotIn("doubt", self.ask(plain, description=right), right)

    def test_a_hole_of_another_size_goes_back_to_the_model(self):
        """The first part a real model of 2 GB made: a 6 mm hole was asked for, it wrote 6 as the radius, and GaryCAD said fine."""
        plate, post = "from build123d import *\n\ndef gen_step():\n    return Box(60, 40, 5){}\n", " + Pos(20, 0, 3) * Cylinder(3, 6)"
        wanted, wide = "a plate 60 x 40 x 5 mm with a 6 mm hole in the middle", " - Cylinder(6, 20)"
        made = self.ask(plate.format(wide), plate.format(" - Cylinder(3, 20)"), description=wanted)
        self.assertEqual([made["ok"], made["attempts"], made["measured"]["holes"]], [True, 2, [6]])
        told = self.model.asked[1]["messages"][-1]["content"]
        self.assertIn("diameter of 6 mm. The part has one of 12 mm. This line has the diameter where the radius goes: `return Box(60, 40, 5)", told)
        self.assertIn("Write 3 there in place of 6.", told)
        self.assertNotIn("doubt", made)
        made = self.ask(plate.format(post), description=wanted)          # a round post is not a hole
        self.assertEqual([made["ok"], made["attempts"], made["doubt"]], [True, 3, "You asked for a 6 mm hole. The part has no round hole."])
        self.ask(plate.format(wide), description="a plate with a 6 mm deep hole and 4 holes for M5")
        self.assertEqual(len(self.model.asked), 1)

    def test_letters_that_got_lost_go_back_to_the_model(self):
        """`text_on` gives a new part. On a line of its own it changes nothing, and nothing failed."""
        sign = ("from build123d import *\n{}\ndef gen_step():\n    part = Box(80, 30, 4)\n"
                "    {}text_on(part, face=part.faces().sort_by(Axis.Z)[-1], text=\"BILGE\")\n    return part\n")
        known = "from garycad import text_on\n"
        made = self.ask(sign.format("", ""), sign.format(known, ""), sign.format(known, "part = "), description="a sign 80 x 30 x 4 mm with BILGE on it")
        self.assertEqual([made["ok"], made["attempts"]], [True, 3])
        self.assertTrue(9500 < made["measured"]["volume"] < 9590, made["measured"])
        self.assertIn("Add `from garycad import text_on` at the top", self.model.asked[1]["messages"][-1]["content"])
        self.assertIn("line 6 does not keep it", self.model.asked[2]["messages"][-1]["content"])
        made = self.ask(sign.format(known, ""), description="a sign 80 x 30 x 4 mm with BILGE on it")
        self.assertEqual([made["ok"], made["doubt"]], [True, "The text is not on the part."])

    def test_a_script_is_changed_as_asked(self):
        made = self.ask(BOX.format(40, 20, 11), path="edit", code=BOX.format(40, 20, 6), instruction="make it 5 mm taller")
        self.assertEqual(made["measured"]["size"], [40, 20, 11])
        self.assertIn("make it 5 mm taller", self.model.asked[0]["messages"][-1]["content"])

    def test_a_second_request_takes_under_a_second(self):
        self.ask(BOX.format(1, 1, 1))
        started = time.monotonic()
        self.assertTrue(self.ask(BOX.format(2, 2, 2))["ok"])
        self.assertLess(time.monotonic() - started, 1)

    def test_two_who_ask_at_once_get_their_own(self):
        def by_words(messages):
            time.sleep(0.2)
            size = int(messages[-1]["content"])
            return BOX.format(size, size, size)
        self.model.answers, self.model.wait, got = [by_words], 0, {}
        def ask(size):
            got[size] = self.service.post("/forma/ai/generate", {**LOCAL, "description": str(size)})
        asking = [threading.Thread(target=ask, args=(size,)) for size in (11, 22, 33)]
        for one in asking:
            one.start()
        for one in asking:
            one.join()
        self.assertEqual({size: made["measured"]["size"][0] for size, made in got.items()}, {11: 11, 22: 22, 33: 33})

    def test_a_part_that_builds_is_not_thrown_away_over_the_models_own_sums(self):
        made = self.ask("# EXPECTED_BBOX_MM: 40, 20, 10\n# EXPECTED_VOLUME_MM3: 8000\n" + BOX.format(40, 20, 6))
        self.assertEqual([made["ok"], len(self.model.asked), made["measured"]["volume"]], [True, 3, 4800])
        self.assertEqual(made["doubt"], "The model meant 40 x 20 x 10 mm and 8,000 mm³. It came out as 40 x 20 x 6 mm and 4,800 mm³.")

    def test_what_it_cannot_make_is_said_in_words(self):
        made = self.ask(WRONG)
        self.assertEqual([made["ok"], made["kind"], len(self.model.asked)], [False, "not_made", 3])
        self.assertEqual(made["error"], "The model did not get this part to work in 3 tries. The last mistake: NameError: name 'Boxx' is not defined. Did you mean: 'Box'? (line 4: return Boxx(1, 2, 3))")
        opened = self.ask("from build123d import *\n\ndef gen_step():\n    return import_step('gone.step')\n")
        self.assertNotIn(tempfile.gettempdir(), json.dumps(opened))

    def test_the_model_gets_room_for_all_of_it(self):
        """Ollama gives 4,096 tokens by itself, which is less than the instructions and an answer: it refused every request."""
        self.assertTrue(self.ask(BOX.format(60, 40, 5))["ok"])
        sent = self.model.asked[0]
        asked = sum(len(one["content"]) for one in sent["messages"]) / 2.4        # code has more tokens than prose
        self.assertGreater(asked, 4096)
        self.assertLess(asked + sent["options"]["num_predict"], sent["options"]["num_ctx"])
        self.assertEqual([sent["options"]["num_ctx"], sent["options"]["num_predict"]], [16384, 8192])

    def test_each_failure_of_the_model_says_what_to_do(self):
        for answer, error, hint in (
                ((404, {"error": {"message": "not found"}}), "Ollama has no model called coder:7b", "Get it with: ollama pull coder:7b"),
                ((401, {}), "Ollama did not accept the key", "Save the key again under Models."),
                ((500, {}), "Ollama has a problem of its own (error 500)", "Wait a minute and try again."),
                ((400, {"error": "this model cannot do that"}), "Ollama refused the request: this model cannot do that", "Take another model."),
                ((200, {"hello": 1}), "Ollama answered with something that is no reply", "Look at its address.")):
            with self.subTest(answer=answer):
                made = self.ask(answer)
                self.assertEqual([made["ok"], made["kind"], made["error"], made["hint"]], [False, "no_model", error, hint])

    def calling(self, path, body):
        caller = http.client.HTTPConnection("127.0.0.1", self.service.port)
        caller.request("POST", f"/forma/ai/{path}", json.dumps({**LOCAL, **body}), {"X-Forma-Client": "forma-studio", "Content-Type": "application/json"})
        return caller

    def until(self, true, seconds=20):
        end = time.monotonic() + seconds
        while not true():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)

    def test_hanging_up_ends_it_and_the_model_too(self):
        making, changing = ("generate", {"description": "a plate"}), ("edit", {"code": BOX.format(1, 1, 1), "instruction": "taller"})
        for (path, body), wait, pace in ((making, 60, 0.0), (changing, 60, 0.0), (making, 0, 0.5)):     # before it begins, and while it writes
            with self.subTest(path=path, pace=pace):
                self.model.answers, self.model.wait, self.model.pace, self.model.left = [BOX.format(1, 1, 1)], wait, pace, 0
                self.model.asked.clear()
                caller = self.calling(path, body)
                self.until(lambda: self.model.asked)
                caller.close()
                self.until(lambda: self.model.left, 3)

    def test_hanging_up_ends_a_build_that_never_does(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder, "pid")
            self.model.answers, self.model.wait = [f"import os\nwith open({str(note)!r}, 'w') as f:\n    f.write(str(os.getpid()))\nwhile True: pass"], 0
            self.model.pace = 0.0
            self.model.asked.clear()
            caller = self.calling("generate", {"description": "x"})
            self.until(lambda: note.exists() and note.read_text())
            caller.close()
            pid = int(note.read_text())

            def gone():
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
            self.until(gone, 3)
            time.sleep(0.3)
            self.assertEqual(len(self.model.asked), 1)
        self.assertNotIn("Traceback", self.service.logged())

    def heard(self, *answers, **how):
        listening = http.client.HTTPConnection("127.0.0.1", self.service.port, timeout=5)
        listening.request("GET", "/forma/events?project=heard")
        stream, notes = listening.getresponse(), []
        self.assertTrue(self.ask(*answers, **how, project="heard", job="ask-1", label="Your request")["ok"])
        while not notes or notes[-1][0] != "done":
            line = stream.readline().decode()
            if line.startswith("data:") and "ask-1" in line:
                heard = json.loads(line[5:])
                self.assertEqual([heard["job"], heard["label"]], ["ask-1", "Your request"])
                notes.append((heard["phase"], heard.get("note")))
        listening.close()
        return [note for _, note in notes]

    def test_the_windows_of_the_project_hear_what_it_is_at(self):
        self.assertEqual(self.heard(WRONG, BOX.format(1, 2, 3)), ["the model is getting ready", "the model is at work", "building it",
                                                       "the model is mending it, try 2 of 3", "building it", "measuring it", None])

    def test_a_slow_model_is_seen_to_get_on(self):
        notes = " ".join(map(str, self.heard(BOX.format(1, 2, 3), pace=0.3)))       # a note each second
        lines = [int(many) for many in re.findall(r"the model has written (\d+) lines", notes)]
        self.assertEqual([len(lines) > 1, lines], [True, sorted(set(lines))])


class Address(unittest.TestCase):
    def test_the_address_that_is_saved_is_the_one_that_is_used(self):
        model = ModelServer("", models=("coder:7b", "nomic-embed-text:latest"))
        with tempfile.TemporaryDirectory(prefix="garycad-home-") as home:
            service = RunningService(HOME=home, NVIDIA_API_KEY="", OLLAMA_HOST="", OLLAMA_BASE_URL="")
            try:
                for name, value in (("OLLAMA_HOST", model.url), ("OLLAMA_BASE_URL", model.url + "/v1")):
                    saved = service.post("/forma/provider/key", {"name": name, "value": value})
                    self.assertTrue(saved["result"]["providers"]["ollama"]["ready"], name)
                self.assertEqual(service.get("/forma/ollama/models")["models"], ["coder:7b"])
                refused = service.post("/forma/provider/key", {"name": "OLLAMA_HOST", "value": "http://no way"})
                self.assertEqual([refused["ok"], refused["hint"]], [False, "It looks like http://localhost:11434."])
            finally:
                service.stop()
                model.stop()

    def test_a_model_asked_for_by_name_is_the_only_one(self):
        """What is meant for this computer must not go to a cloud because this computer does not answer."""
        home = {"GARY_FALLBACK": "nvidia", "NVIDIA_API_KEY": "a-key", "OLLAMA_HOST": "127.0.0.1:9", "GARY_PROVIDER": "ollama"}
        with mock.patch.dict(os.environ, home):
            self.assertEqual(providers.select_effective("ollama")[0], "ollama")
            self.assertEqual(providers.select_effective()[0], "nvidia")      # nobody said which

    def test_a_picture_goes_the_way_ollama_takes_it(self):
        words, picture = {"type": "text", "text": "read this"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}
        sent = client._to_ollama({"model": "m", "messages": [{"role": "user", "content": [words, picture]}], "temperature": 0, "top_p": 1})
        self.assertEqual(sent["messages"], [{"role": "user", "content": "read this", "images": ["QUJD"]}])

    def test_every_way_to_write_it(self):
        for text, url in (("", "http://localhost:11434"), ("0.0.0.0", "http://localhost:11434"), ("127.0.0.1:11500", "http://127.0.0.1:11500"),
                          ("http://localhost:11434/v1/", "http://localhost:11434"), ("https://box.local/ollama", "https://box.local/ollama")):
            with mock.patch.dict(os.environ, {"OLLAMA_HOST": text or " "}):
                self.assertEqual(providers.ollama_url(), url, text)


if __name__ == "__main__":
    unittest.main()
