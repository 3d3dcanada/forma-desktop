"""Any service that speaks OpenAI's way, by its address, its model and its key. With a stand-in on this computer.

Run: ./.venv/bin/python -m unittest nim.tests.test_own_ai
"""
import os
import tempfile
import unittest
from unittest import mock

from forma_cad.tests.model_server import BOX, ModelServer
from nim import client, config, generate, providers


class OwnAI(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory(prefix="garycad-own-")
        self.addCleanup(home.cleanup)
        self.home, file = home.name, os.path.join(home.name, "forma.env")
        clean = {name: value for name, value in os.environ.items() if not name.startswith(("GARY_", "FORMA_", "OPENAI_", "NVIDIA_", "OLLAMA_"))}
        for patch in (mock.patch.dict(os.environ, {**clean, "OPENAI_API_KEY": "key-of-the-environment"}, clear=True),
                      mock.patch.multiple(config, GARY_ENV=file, CONFIG_DIR=home.name, _FILE_SOURCES=[file])):
            patch.start()
            self.addCleanup(patch.stop)
        self.set = lambda **all: [config.set_key(name, value, file) for name, value in all.items()]

    def serve(self, *answers):
        server = ModelServer(*answers)
        self.addCleanup(server.stop)
        return server

    def test_it_is_asked_when_it_is_set_up_and_gets_nothing_it_may_refuse(self):
        self.assertEqual(providers.current(), "nvidia")
        server = self.serve("hello")
        self.set(GARY_AI_URL=server.url + "/v1", GARY_AI_MODEL="some/model", GARY_AI_KEY="k1")
        self.assertEqual(providers.select_effective()[0], providers.OWN)
        self.assertEqual(client.chat([{"role": "user", "content": "hi"}]), "hello")
        self.assertEqual([server.asked, server.keys], [[{"model": "some/model", "messages": [{"role": "user", "content": "hi"}]}], ["Bearer k1"]])

    def test_a_key_goes_to_its_own_address_only(self):
        self.set(GARY_AI_URL="https://one.example/v1", GARY_AI_MODEL="m")
        self.assertIsNone(providers.resolve(providers.OWN)["api_key"])          # not the one of the environment
        self.set(GARY_AI_KEY="k1", GARY_AI_URL="https://one.example/v1")
        self.assertEqual(providers.resolve(providers.OWN)["api_key"], "k1")
        self.set(GARY_AI_URL="https://two.example/v1")
        self.assertIsNone(providers.resolve(providers.OWN)["api_key"])

    def test_an_address_may_be_typed_short(self):
        for typed, meant in (("openrouter.ai/api/v1/", "https://openrouter.ai/api/v1"), ("localhost:1234/v1", "http://localhost:1234/v1"),
                             ("192.168.1.20:8000/v1", "http://192.168.1.20:8000/v1"), ("http://192.168.1.20:8000/v1/chat/completions", "http://192.168.1.20:8000/v1")):
            self.set(GARY_AI_URL=typed)
            self.assertEqual(providers.resolve(providers.OWN)["base_url"], meant)

    def test_ready_means_address_and_model(self):
        self.set(GARY_AI_URL="https://one.example/v1")
        self.assertFalse(providers.ready(providers.OWN)[0])
        self.set(GARY_AI_MODEL="m")
        self.assertTrue(providers.ready(providers.OWN)[0])                      # a service elsewhere is not rung up for it
        self.set(GARY_AI_URL="http://127.0.0.1:9/v1")
        self.assertFalse(providers.ready(providers.OWN, 0.3)[0])                # one on this computer is

    def test_a_refusal_names_the_service(self):
        prov = {"name": providers.OWN, "label": "x", "base_url": "https://one.example/v1", "is_cloud": True}
        self.assertEqual(client._refused(prov, "m", 401, "").plain, "one.example did not accept the key")
        self.assertEqual(client._refused({**prov, "is_cloud": False}, "m", 410, "").plain, "The model server has no model called m")

    def test_it_reads_a_drawing(self):
        server = self.serve(BOX.format(40, 20, 6))
        self.set(GARY_AI_URL=server.url + "/v1", GARY_AI_MODEL="sees")
        made = generate.generate_from_drawing("data:image/png;base64,AA==", "", self.home, "plate")
        self.assertTrue(made["ok"], made)
        self.assertEqual([server.asked[0]["model"], server.asked[0]["messages"][1]["content"][1]["type"]], ["sees", "image_url"])


if __name__ == "__main__":
    unittest.main()
