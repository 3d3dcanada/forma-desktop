"""The warm CAD process. Started by forma_mcp.warm; one request at a time, in order.

Run with: python -m forma_mcp.worker (JSON lines on stdin and stdout).
"""
from __future__ import annotations

import importlib
import json
import os
import queue
import sys
import threading


_channel = None
_answers: queue.Queue = queue.Queue()


def can_ask() -> bool:
    return _channel is not None


def ask(what: dict) -> dict | None:
    """Have the server process ask the GaryCAD service something (forma_mcp/service.py)."""
    _channel.writer.write(json.dumps({"ask": what}, default=str) + "\n")
    _channel.writer.flush()
    return _answers.get()


def ready() -> bool:
    return True


def _die_with_parent():
    """Closing the pipe ends this process, but only once Python gets a turn. Linux can end it at
    once, even in the middle of a long boolean, when the parent is killed."""
    if not sys.platform.startswith("linux"):
        return
    import ctypes
    ctypes.CDLL(None, use_errno=True).prctl(1, 9)   # PR_SET_PDEATHSIG, SIGKILL
    if os.getppid() != int(os.environ.get("GARY_WARM_PARENT", os.getppid())):
        os._exit(0)                                 # it was killed before the line above ran


def _preload(idle):
    """The kernel first, then whatever else a call may need, while nobody is waiting."""
    import build123d  # noqa: F401
    for name in ("trimesh", "PIL.ImageFont", "forma_cad.scene", "forma_mcp.picture", "forma_cad.lint",
                 "forma_mcp.shop", "bd_warehouse.fastener", "ezdxf"):
        if not idle():
            return
        try:
            importlib.import_module(name)
        except ImportError:
            pass        # an optional part; the tool that needs it says so


def _resolve(target: str):
    module, _, name = target.partition(":")
    if module.split(".")[0] not in ("forma_mcp", "forma_cad", "nim"):
        raise ValueError(f"not a GaryCAD function: {target}")
    return getattr(importlib.import_module(module), name)


def _answer(request: dict) -> dict:
    try:
        value = _resolve(request["target"])(*request["args"], **request["kwargs"])
        return {"id": request["id"], "ok": True, "value": value}
    except MemoryError:
        from . import limits
        return {"id": request["id"], "ok": False, "kind": "MemoryError", "error": limits.memory_message()}
    except Exception as error:  # noqa: BLE001 - one explicit error contract at the process boundary
        from forma_cad.contract import error_reason
        return {"id": request["id"], "ok": False, "kind": type(error).__name__,
                "error": error_reason(str(error) or type(error).__name__),
                "detail": getattr(error, "detail", None)}


def main():
    from .stdio import claim
    global _channel
    channel = _channel = claim()
    _die_with_parent()
    from . import limits
    limits.apply_to_process()
    requests: queue.Queue = queue.Queue()

    def read():
        for line in channel.reader:
            message = json.loads(line)
            if "answer" in message:
                _answers.put(message["answer"])
            else:
                requests.put(message)
        os._exit(0)                                 # the server is gone

    threading.Thread(target=read, daemon=True).start()
    if ask({"path": "/forma/health"}) is None:
        # No service, so the document builds its scripts from here, in a process that takes seconds to
        # start. It inherits the limits above.
        from forma_cad.worker import warm
        warm()
    try:
        _preload(requests.empty)
    except ImportError as error:
        print(f"the CAD kernel is not installed: {error}", file=sys.stderr)
    while True:
        reply = _answer(requests.get())
        channel.writer.write(json.dumps(reply, default=str) + "\n")
        channel.writer.flush()


if __name__ == "__main__":
    from forma_mcp import worker        # the module the others import, not this second copy of it
    worker.main()
