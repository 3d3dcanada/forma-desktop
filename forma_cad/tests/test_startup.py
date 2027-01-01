"""A2: the service answers before the CAD kernel is there."""
from __future__ import annotations

import http.client
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from forma_cad.tests.running_service import RunningService


class ServiceStart(unittest.TestCase):
    def setUp(self):
        self.service = RunningService()
        self.addCleanup(self.service.stop)

    def test_answers_in_under_a_second_and_the_kernel_follows(self):
        health = self.service.get("/forma/health")
        took = time.monotonic() - self.service.started
        self.assertLess(took, 1.0)
        self.assertEqual("loading", health["kernel"])
        for path in ("/forma/documents", "/forma/parametric/catalog", "/forma/capabilities", "/forma/config"):
            begun = time.monotonic()
            self.assertTrue(self.service.request("GET", path)[0] == 200, path)
            # One import inside the kernel holds the interpreter for up to 0.8 s.
            self.assertLess(time.monotonic() - begun, 1.0, path)
        end = time.monotonic() + 60
        while self.service.get("/forma/health")["kernel"] != "ready":
            self.assertLess(time.monotonic(), end)
            time.sleep(0.05)

    def test_the_service_module_leaves_the_kernel_for_later(self):
        loaded = subprocess.run([sys.executable, "-c", "import sys, forma_cad.service; print('OCP' in sys.modules)"],
                                capture_output=True, text=True, timeout=60, check=True)
        self.assertEqual("False", loaded.stdout.strip())

    def test_the_line_that_connects_agent_apps_works(self):
        line = self.service.get("/forma/health")["agentSetup"]
        shown = subprocess.run([*shlex.split(line), "--print"], capture_output=True, text=True, timeout=60)
        self.assertEqual(0, shown.returncode, shown.stderr)
        self.assertIn('"garycad"', shown.stdout)

    def test_a_computer_without_the_gpu_gate_lets_a_local_model_through(self):
        from forma_cad import service
        with tempfile.TemporaryDirectory() as home, mock.patch.object(service, "_ollama_already_loaded", return_value=False):
            with mock.patch.dict(os.environ, {"HOME": home}):
                for name in ("GARY_ORA_RUNTIME", "GARY_ORA_GATE"):
                    os.environ.pop(name, None)
                self.assertTrue(service._ollama_gpu_gate("some:9b")[0])
                # Where the gate is installed, or named, it still decides, and a gate that cannot answer refuses.
                os.environ["GARY_ORA_GATE"] = os.path.join(home, "missing")
                self.assertFalse(service._ollama_gpu_gate("some:9b")[0])
                del os.environ["GARY_ORA_GATE"]
                gate, runtime = os.path.join(home, "ora-runtime/bin/ora-can-i-start"), os.path.join(home, ".local/bin/ora-runtime")
                for path, answer in ((runtime, 0), (gate, 1)):
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "w") as f:
                        f.write(f"#!/bin/sh\nexit {answer}\n")
                    os.chmod(path, 0o755)
                self.assertFalse(service._ollama_gpu_gate("some:9b")[0])

    def test_a_call_that_needs_the_kernel_waits_and_says_so(self):
        heard = []
        ready = threading.Event()

        def listen():
            connection = http.client.HTTPConnection("127.0.0.1", self.service.port, timeout=30)
            connection.request("GET", "/forma/events?project=part")
            reply = connection.getresponse()
            for line in reply:
                if line.startswith(b"event: hello"):
                    ready.set()
                if line.startswith((b"event: progress", b"data: {\"job\"")):
                    heard.append(line.decode())
                if b'"done"' in line:
                    return
        listener = threading.Thread(target=listen, daemon=True)
        listener.start()
        self.assertTrue(ready.wait(5))
        reply = self.service.post("/forma/document/op", {"project": "part", "op": "body.add", "args": {
            "feature": {"type": "box", "params": {"length": 10, "width": 20, "height": 30}}}})
        self.assertEqual([10, 20, 30], reply["bodies"][0]["measured"]["size"])
        listener.join(10)
        said = "".join(heard)
        self.assertIn('"job": "kernel"', said)
        self.assertLess(said.index('"start"'), said.index('"done"'))


if __name__ == "__main__":
    unittest.main()
