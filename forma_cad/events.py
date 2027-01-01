"""Who hears about a change: one queue per open window, filled by whoever makes the change.

Publishing never waits. A listener that stops reading is dropped when its queue is full; the client
opens the stream again and `hello {rev}` tells it what it missed."""
from __future__ import annotations

import queue
import threading
from contextlib import contextmanager

QUEUE_SIZE = 1000

_listeners: dict[str, set["Listener"]] = {}
_lock = threading.Lock()
_request = threading.local()


class Listener:
    def __init__(self, project: str):
        self.project = project
        self.queue: queue.Queue = queue.Queue(QUEUE_SIZE)
        self.dropped = False

    def next(self, timeout: float):
        """(event, data), or None when nothing happened for `timeout` seconds."""
        try:
            return self.queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
        with _lock:
            _listeners.get(self.project, set()).discard(self)
            if not _listeners.get(self.project):
                _listeners.pop(self.project, None)


def listen(project: str) -> Listener:
    listener = Listener(project)
    with _lock:
        _listeners.setdefault(project, set()).add(listener)
    return listener


def publish(project: str, event: str, data: dict) -> None:
    """Hand an event to every listener of the project, in the order publish() is called."""
    with _lock:
        for listener in list(_listeners.get(project, ())):
            try:
                listener.queue.put_nowait((event, data))
            except queue.Full:
                listener.dropped = True
                _listeners[project].discard(listener)


@contextmanager
def request(project: str | None, actor: str = "person", label: str = ""):
    """Remember whose request this thread is answering, so work deep inside it can report progress."""
    _request.now = (project, actor, label)
    try:
        yield
    finally:
        _request.now = None


@contextmanager
def progress(job: str, note: str | None = None, after: float = 0):
    """Say `start`, then `done` or `failed`, to the windows of the project this thread is working on.
    With `after`, work that is over within that many seconds says nothing."""
    project, actor, label = getattr(_request, "now", None) or (None, "person", "")
    said, over, last = [], threading.Event(), [note]
    order = threading.Lock()

    def say(phase: str, why: str | None = None):
        if project:
            data = {"job": job, "actor": actor, "label": label, "phase": phase}
            publish(project, "progress", {**data, "note": why} if why else data)

    def begin():
        with order:
            if not over.is_set():
                said.append(True)
                say("start", last[0])

    def end(phase: str, why: str | None = None):
        with order:
            over.set()
            if said:
                say(phase, why)
    timer = threading.Timer(after, begin) if after and project else None
    if timer:
        timer.daemon = True
        timer.start()
    else:
        begin()
    def tell(why: str):
        with order:
            last[0] = why
            if said and not over.is_set():
                say("running", why)
    try:
        yield tell
    except BaseException as exc:
        end("failed", str(exc))
        raise
    finally:
        if timer:
            timer.cancel()
    end("done")
