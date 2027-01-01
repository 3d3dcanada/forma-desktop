"""Work that can be ended from outside, and that says what it is at.

    work = stop.Work(tell)                  # tell("building the part")
    with work:                              # here it is done
        stop.say("building the part")
        with stop.during(connection.close):
            wait_for(connection)
    work.stop()                             # from another thread: the work raises Stopped

Outside of a Work all of this does nothing, so what uses it also runs by itself."""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

from .errors import OpError

_now: ContextVar["Work | None"] = ContextVar("work", default=None)


class Stopped(OpError):
    """Nobody waits for the answer any more."""

    kind = "stopped"

    def __init__(self):
        super().__init__("it was stopped")


class Overtaken(Stopped):
    """Something newer took its place."""


class Work:
    def __init__(self, tell=lambda note: None):
        self.tell = tell
        self.about = None           # what it is, before what it is at: "Building Lid, step 2 of 3"
        self.overtaken = False      # it was ended for something newer, and not by a person
        self.ended = threading.Event()
        self.ends: list = []
        self.lock = threading.Lock()

    def __enter__(self):
        self._before = _now.set(self)
        return self

    def __exit__(self, *_):
        _now.reset(self._before)

    def stop(self) -> None:
        with self.lock:             # an `end` is never called after its block is over
            self.ended.set()
            for end in self.ends:
                end()


def check() -> None:
    work = _now.get()
    if work and work.ended.is_set():
        raise Overtaken if work.overtaken else Stopped


def say(note: str) -> None:
    check()
    work = _now.get()
    if work:
        work.tell(f"{work.about}, {note}" if work.about else note)


def busy() -> bool:
    """Is this thread inside of a Work?"""
    return _now.get() is not None


@contextmanager
def part(words: str):
    """What the work is about in this block."""
    say(words)
    work = _now.get()
    before, work.about = work.about, words
    try:
        yield
    finally:
        work.about = before


def wait(seconds: float) -> None:
    work = _now.get()
    if work is None:
        time.sleep(seconds)
    elif work.ended.wait(seconds):
        check()


@contextmanager
def during(end):
    """While this block waits for something, stopping calls `end`, which has to make the wait return.
    Whatever the block raises because of that comes out as Stopped."""
    work = _now.get()
    if work is None:
        yield
        return
    with work.lock:
        work.ends.append(end)
    try:
        check()
        yield
    except Exception:
        check()
        raise
    finally:
        with work.lock:
            work.ends.remove(end)
    check()
