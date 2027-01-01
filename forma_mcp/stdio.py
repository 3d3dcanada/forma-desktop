"""Keep the MCP channel clean.

File descriptor 1 is the JSON-RPC channel, and OpenCASCADE prints its STEP-writer banners from
C++ straight to descriptor 1, where `contextlib.redirect_stdout` cannot see them. `claim()` runs
before anything heavy is imported. It takes a private copy of both ends of the channel, then
points descriptor 1 at stderr and descriptor 0 at the null device. After that a print from
Python, from C++ or from a child process cannot reach the client, and a child process cannot
swallow a request by reading the server's stdin.
"""
from __future__ import annotations

import os
import sys
from typing import NamedTuple, TextIO


class Channel(NamedTuple):
    reader: TextIO
    writer: TextIO


def claim() -> Channel:
    # Newlines are fixed to "\n" and the encoding to UTF-8. Windows would otherwise write
    # "\r\n" in the local code page. Copies made by os.dup are not inherited by children.
    reader = open(os.dup(0), "r", encoding="utf-8", errors="replace", newline="\n")
    writer = open(os.dup(1), "w", encoding="utf-8", newline="\n")
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    try:
        os.dup2(2, 1)
    except OSError:  # started without a stderr, as some desktop launchers do
        os.dup2(null, 1)
        os.dup2(null, 2)
    os.close(null)
    sys.stdin = open(0, "r", closefd=False)
    sys.stdout = open(1, "w", encoding="utf-8", errors="replace", buffering=1, closefd=False)
    return Channel(reader, writer)
