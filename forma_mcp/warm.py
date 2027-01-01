"""The server's side of the warm CAD process.

Loading the CAD kernel takes seconds and real geometry work takes milliseconds, so one child
process loads the kernel once and does everything: builds, measures, checks and draws. It is a
separate process because OpenCASCADE can crash or run for ever, and because it runs code an agent
wrote. If it dies or runs over its time, the call fails with a reason and the next call gets a
fresh process. The protocol server itself never imports the kernel.

`call("package.module:function", ...)` runs any GaryCAD function there and returns its JSON value.
"""
from __future__ import annotations

import atexit
import itertools
import json
import os
import queue
import re
import subprocess
import threading

START_TIMEOUT_S = 180   # the first start on a cold disk has been measured at 45 s


class WarmError(RuntimeError):
    """A call failed inside the warm process. `kind` is the exception's class name there."""

    def __init__(self, message: str, kind: str = "Error", detail: dict | None = None):
        super().__init__(message)
        self.kind = kind
        self.detail = detail or {}


class WarmTimeout(WarmError):
    pass


class WarmCrashed(WarmError):
    pass


# What the CAD kernel links to and a Linux server without a desktop may not have.
_LIBRARIES = {"libGL.so.1": ("libgl1", "mesa-libGL"), "libX11.so.6": ("libx11-6", "libX11"), "libexpat.so.1": ("libexpat1", "expat")}


def _missing_library(message: str) -> str | None:
    found = re.search(r"(lib[\w.+-]+): cannot open shared object file", message)
    if not found:
        return None
    name = found.group(1)
    said = f"this computer has no {name}, which the CAD kernel needs"
    if name in _LIBRARIES:
        apt, dnf = _LIBRARIES[name]
        return f"{said}. Install it and try again: `apt install {apt}` on Debian and Ubuntu, `dnf install {dnf}` on Fedora"
    return f"{said}. Install the system package that has it and try again"


class _Process:
    """One child and the calls that wait for it."""

    def __init__(self, popen):
        self.popen = popen
        self.waiting: dict[int, queue.Queue] = {}
        self.alive = True
        self.writing = threading.Lock()
        threading.Thread(target=self._read, name="garycad-warm-replies", daemon=True).start()

    def _read(self):
        for raw in self.popen.stdout:
            try:
                reply = json.loads(raw)
            except ValueError:
                continue
            if "ask" in reply:
                threading.Thread(target=self._answer, args=(reply["ask"],), name="garycad-service-call", daemon=True).start()
                continue
            box = self.waiting.pop(reply.get("id"), None)
            if box is not None:
                box.put(reply)
        self.popen.stdout.close()
        self.alive = False
        for box in list(self.waiting.values()):
            box.put(None)

    def _answer(self, asked: dict):
        """The child has no network. It asks for a change to be made by the running GaryCAD service."""
        from . import service
        try:
            answer = service.answer(asked)
        except Exception as error:  # noqa: BLE001 - the child waits for an answer, whatever happened
            answer = {"status": 0, "reply": {"ok": False, "error": f"the GaryCAD service could not be asked: {error}"}}
        try:
            self._write({"answer": answer})
        except (OSError, ValueError):
            pass                        # the child is gone; its call already failed

    def _write(self, message: dict):
        with self.writing:
            self.popen.stdin.write((json.dumps(message) + "\n").encode())
            self.popen.stdin.flush()

    def send(self, request_id, target, args, kwargs) -> queue.Queue:
        box: queue.Queue = queue.Queue()
        self.waiting[request_id] = box
        if not self.alive:
            box.put(None)
            return box
        try:
            self._write({"id": request_id, "target": target, "args": args, "kwargs": kwargs})
        except OSError:
            box.put(None)
        return box

    def stop(self):
        self.alive = False
        if self.popen.poll() is None:
            self.popen.kill()
        self.popen.wait()
        try:
            self.popen.stdin.close()
        except OSError:
            pass                        # a request was still in the buffer


class Warm:
    def __init__(self):
        self._ids = itertools.count(1)
        self._turn = threading.Lock()       # the child does one thing at a time
        self._state = threading.Lock()
        self._current: _Process | None = None
        self._spawn_requests: queue.Queue | None = None
        self._closed = False

    # -- the child --------------------------------------------------------------------------
    def _spawner(self, requests: queue.Queue):
        """Linux ends the child when the THREAD that started it ends (PR_SET_PDEATHSIG, set in
        the child). Tool calls run on short-lived threads, so this lasting one starts it."""
        while True:
            box = requests.get()
            if box is None:
                return
            try:
                box.put(self._spawn())
            except Exception as error:  # noqa: BLE001 - handed to the caller, who raises it
                box.put(error)

    def _spawn(self) -> _Process:
        from forma_cad.cadgen_privacy import privacy_env
        from forma_cad.paths import GARY_ROOT
        from .tools._names import python_bin
        path = os.pathsep.join(p for p in (GARY_ROOT, os.environ.get("PYTHONPATH")) if p)
        return _Process(subprocess.Popen(
            [python_bin(), "-m", "forma_mcp.worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env=privacy_env({"PYTHONPATH": path, "GARY_WARM_PARENT": str(os.getpid())})))

    def start(self) -> _Process:
        """Start the child if there is none. Returns at once; the kernel loads behind it."""
        with self._state:
            if self._closed:
                raise WarmError("the server is closing")
            if self._current is not None and self._current.alive:
                return self._current
            if self._spawn_requests is None:
                self._spawn_requests = queue.Queue()
                threading.Thread(target=self._spawner, args=(self._spawn_requests,),
                                 name="garycad-warm-parent", daemon=True).start()
            box: queue.Queue = queue.Queue()
            self._spawn_requests.put(box)
            started = box.get()
            if isinstance(started, Exception):
                raise WarmError(f"the CAD process could not start: {started}")
            self._current = started
            return started

    def _discard(self, process):
        process.stop()
        with self._state:
            if self._current is process:
                self._current = None

    # -- calls ------------------------------------------------------------------------------
    def call(self, target: str, *args, timeout: float = 120, **kwargs):
        with self._turn:
            process = self.start()
            # Waiting for the kernel to load is not the caller's time.
            ready = self._send(process, "forma_mcp.worker:ready", (), {}, START_TIMEOUT_S)
            if ready is None:
                raise self._crashed(process, "while loading")
            reply = self._send(process, target, args, kwargs, timeout)
        if reply is None:
            raise self._crashed(process, "during this call")
        if reply["ok"]:
            return reply["value"]
        raise WarmError(_missing_library(reply["error"]) or reply["error"], reply.get("kind", "Error"), reply.get("detail"))

    def _send(self, process, target, args, kwargs, timeout):
        box = process.send(next(self._ids), target, args, kwargs)
        try:
            return box.get(timeout=timeout)
        except queue.Empty:
            self._discard(process)
            raise WarmTimeout(f"exceeded {timeout:g} s", "Timeout") from None

    def _crashed(self, process, when) -> WarmError:
        self._discard(process)
        if self._closed:
            return WarmError("the server is closing")
        code = process.popen.returncode
        why = {-9: "it was stopped, most likely for using too much memory", 137: "it was stopped, most "
               "likely for using too much memory", 134: "it aborted", -6: "it aborted",
               -11: "it crashed inside the geometry kernel"}.get(code, f"exit code {code}")
        return WarmCrashed(f"the CAD process ended {when}: {why}. The next call starts a fresh one.", "Crash")

    def cancel(self):
        """The client gave up on the running call. Stop the work, not just the waiting."""
        process = self._current
        if process is not None and self._turn.locked():
            self._discard(process)

    def close(self):
        with self._state:
            self._closed = True
            process, self._current = self._current, None
            if self._spawn_requests is not None:
                self._spawn_requests.put(None)
        if process is not None:
            process.stop()


warm = Warm()
call = warm.call
atexit.register(warm.close)
