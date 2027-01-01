"""A small scripted MCP client for the smoke run, the tests and the benchmark. It calls no model.

It checks the channel as strictly as a real client may: every line the server writes to stdout
has to be a JSON-RPC message, and anything else is kept in `stray`.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time


class ServerGone(RuntimeError):
    """The server closed its output before it answered."""


class StdioClient:
    PROTOCOL = "2025-11-25"

    def __init__(self, command=None, *, env=None, cwd=None, stderr=subprocess.DEVNULL,
                 capabilities=None):
        self.stray: list[str] = []
        self.notifications: list[dict] = []
        self._id = 0
        self._lines: queue.Queue = queue.Queue()
        self.started = time.time()
        self.process = subprocess.Popen(
            command or [sys.executable, "-m", "forma_mcp"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=stderr, cwd=cwd, env={**os.environ, **(env or {})})
        threading.Thread(target=self._read, daemon=True).start()
        self.info = self.request("initialize", {
            "protocolVersion": self.PROTOCOL, "capabilities": capabilities or {},
            "clientInfo": {"name": "garycad-scripted-client", "version": "1"}})["result"]
        self.initialize_s = time.time() - self.started
        self.notify("notifications/initialized")

    def _read(self):
        for raw in self.process.stdout:
            self._lines.put(raw)
        self._lines.put(None)

    def _send(self, message):
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        self.process.stdin.flush()

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def request(self, method, params=None, timeout=300) -> dict:
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
        deadline = time.time() + timeout
        while True:
            try:
                raw = self._lines.get(timeout=max(0.0, deadline - time.time()))
            except queue.Empty:
                raise TimeoutError(f"{method}: no answer in {timeout} s") from None
            if raw is None:
                raise ServerGone(f"{method}: server ended, exit code {self.process.wait(10)}")
            message = self._parse(raw)
            if message is None:
                continue
            if message.get("id") == self._id and "method" not in message:
                return message
            self.notifications.append(message)

    def _parse(self, raw: bytes):
        try:
            message = json.loads(raw)
            if raw.endswith(b"\r\n") or not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise ValueError
            return message
        except ValueError:
            self.stray.append(raw.decode("utf-8", "replace"))
            return None

    def tools(self) -> list[dict]:
        return self.request("tools/list")["result"]["tools"]

    def call(self, name, arguments=None, timeout=300) -> dict:
        """The tool result: {content, isError, structuredContent?}. A protocol error reads as
        a failed result, so callers handle one shape."""
        reply = self.request("tools/call", {"name": name, "arguments": arguments or {}}, timeout)
        if "error" in reply:
            return {"isError": True, "content": [{"type": "text", "text": reply["error"]["message"]}]}
        return reply["result"]

    def close(self, timeout=20) -> int:
        """End the session the way the specification says: close stdin, then wait."""
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            code = self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            code = self.process.wait()
        while True:
            try:
                raw = self._lines.get(timeout=2)
            except queue.Empty:
                break
            if raw is None:
                break
            self._parse(raw)
        return code

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def text_of(result: dict) -> str:
    return "\n".join(c["text"] for c in result.get("content", []) if c.get("type") == "text")


def payload_of(result: dict) -> dict:
    """The JSON object a tool answered with, or {"text": ...} when the answer is prose."""
    text = text_of(result)
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {"text": text}
    except ValueError:
        return {"text": text}
