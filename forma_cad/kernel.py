"""The CAD kernel, loaded in the background so the service answers while it starts.

Importing the kernel and build123d takes three seconds from a warm disk, and longer from a cold one.
The service opens its port first, then loads the kernel here. A request that needs it waits; every
other request is answered at once."""
from __future__ import annotations

import ctypes
import glob
import importlib
import importlib.util
import os
import sys
import threading

from . import events

MODULES = ("geometry", "ops", "regen", "scene")
# These bring in build123d, which even a box is made with, so the kernel is not ready before them.
ALSO = ("templates", "tessellate", "lint", "bodies", "net_steps")

_ready = threading.Event()
_loading = threading.Lock()
_error: BaseException | None = None


def state() -> str:
    """"ready", "loading", or "failed" when the kernel cannot be imported on this machine."""
    return "failed" if _error else "ready" if _ready.is_set() else "loading"


def _load() -> None:
    global _error
    with _loading:
        if _ready.is_set():
            return
        try:
            _map_library()
            for name in MODULES + ALSO:
                importlib.import_module(f"forma_cad.{name}")
        except BaseException as exc:  # noqa: BLE001 — kept, and raised to every request that needs it
            _error = exc
            raise
        _error = None
        _ready.set()


def _map_library() -> None:
    """Bring the kernel's 270 MB of libraries into memory first. ctypes lets other threads run while it
    does that; `import` would hold them all, and the service with them, for as long as the disk takes."""
    spec = importlib.util.find_spec("OCP")
    folders = list(spec.submodule_search_locations or []) if spec else []
    for library in (path for folder in folders for path in glob.glob(os.path.join(folder, "OCP.*"))):
        try:
            ctypes.CDLL(library)
        except OSError:
            pass   # the import that follows reports a library that is really missing


def start(after: threading.Event | None = None, at_latest: float = 0.5) -> threading.Thread:
    """Load in a background thread. `after` lets the first request be answered before the import
    takes the interpreter; it never waits longer than `at_latest` seconds for it."""
    def work():
        if after is not None:
            after.wait(at_latest)
        try:
            _load()
        except BaseException as exc:  # noqa: BLE001
            sys.stderr.write(f"[garycad] the CAD kernel did not load: {type(exc).__name__}: {exc}\n")
    thread = threading.Thread(target=work, name="garycad-kernel", daemon=True)
    thread.start()
    return thread


def wait() -> None:
    """Return once the kernel is ready, loading it here when nothing else has started to."""
    if not _ready.is_set():
        with events.progress("kernel", "Starting the CAD kernel"):
            _load()


class Late:
    """A module of GaryCAD's that needs the kernel, imported when it is first used."""

    def __init__(self, name: str):
        self.__dict__["_name"] = f"forma_cad.{name}"

    def __getattr__(self, attribute):
        wait()
        return getattr(importlib.import_module(self._name), attribute)

    def __setattr__(self, attribute, value):
        wait()
        setattr(importlib.import_module(self._name), attribute, value)
