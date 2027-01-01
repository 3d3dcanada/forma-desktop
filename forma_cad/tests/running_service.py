"""A real GaryCAD service in its own process, with its own empty data folder."""
from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class RunningService:
    def __init__(self, **env):
        self.folder = tempfile.TemporaryDirectory(prefix="garycad-test-")
        self.data = Path(self.folder.name)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.log = open(self.data / "service.log", "w")
        self.started = time.monotonic()
        self.process = subprocess.Popen(
            [sys.executable, "-m", "forma_cad.service"], cwd=ROOT, stdout=self.log, stderr=self.log,
            env={**os.environ, "GARY_DATA_DIR": str(self.data), "GARY_CAD_PORT": str(self.port), **env})
        while self.process.poll() is None:
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                return
            except OSError:
                time.sleep(0.01)
        raise RuntimeError(f"service did not start: {self.logged()}")

    def logged(self) -> str:
        return (self.data / "service.log").read_text()

    def request(self, method: str, path: str, body=None, timeout=60, raw=False):
        """(status, parsed JSON or the raw bytes)."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
            connection.request(method, path, data, {"X-Forma-Client": "forma-studio", "Content-Type": "application/json"})
            reply = connection.getresponse()
            content = reply.read()
            return reply.status, content if raw else json.loads(content)
        finally:
            connection.close()

    def post(self, path: str, body: dict, **options) -> dict:
        return self.request("POST", path, body, **options)[1]

    def get(self, path: str, **options) -> dict:
        return self.request("GET", path, **options)[1]

    def stop(self):
        self.process.terminate()
        self.process.wait(10)
        self.log.close()
        self.folder.cleanup()
