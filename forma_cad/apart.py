"""Runs a script that somebody else wrote: a maker from the site, in GaryCAD online.

The warm process of worker.py is root in the container, and only there. For such a script its fork stays behind as the
warden, and a second fork goes on as a user that owns nothing. That one can read the libraries and compute. It cannot write
a file, start a program, open a connection or see what the member has, because every system call it does not need for that
is refused. The warden ends it when the time is over or nobody waits any more.

Its answer is not trusted either: it is a shape in the kernel's own format, or a line of JSON, never a pickle."""
from __future__ import annotations

import ctypes
import json
import os
import select
import signal
import struct
import sys

USER = 65534                    # nobody
ANSWER_LIMIT = 200_000_000      # bytes
PRINTS_LIMIT = 1_000_000        # bytes a script may print
FILES = 128                     # open at one time
_FRAME = struct.Struct("!Q")


def possible() -> bool:
    """Whether this process can put a script apart: root on 64-bit Linux, which is only so in the container online."""
    return sys.platform == "linux" and os.uname().machine == "x86_64" and hasattr(os, "geteuid") and os.geteuid() == 0


# -- the warden ---------------------------------------------------------------

def run(connection, request: dict, output: int) -> None:
    """In the fork of the warm process. Ends the process."""
    if not possible():
        _send(connection, {"error": "this maker cannot run here", "kind": "bad_input"})
        os._exit(0)
    ended, alive = os.pipe()                    # hangs up when the script's process is gone, whichever way it went
    child = os.fork()
    if child == 0:
        try:
            os.close(ended)
            _work(connection, request, output)
        finally:
            os._exit(1)
    try:
        os.close(alive)
        watch = select.poll()
        watch.register(ended, 0)                # a hang-up is always told, and what is written there is not read
        watch.register(connection, select.POLLRDHUP | select.POLLHUP | select.POLLERR)      # the service sends nothing more: this is its end
        watch.poll((request["timeout"] + 5) * 1000)
    finally:
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)
        os._exit(0)


def _send(connection, answer: dict | bytes) -> None:
    data = b"S" + answer if isinstance(answer, bytes) else b"J" + json.dumps(answer).encode()
    connection.sendall(_FRAME.pack(len(data)) + data)


# -- the script's own process -------------------------------------------------

def _work(connection, request: dict, output: int) -> None:
    from . import worker

    os.dup2(output, 1)
    os.dup2(output, 2)
    code, entry = request["arguments"]["code"], request["arguments"]["entry"]
    try:
        close(int(request["timeout"]))
        shape = worker.as_shape(worker.execute(code, entry, None, "maker.py", saved=False))
        answer: dict | bytes = worker.write_brep(shape)
    except BaseException as exc:  # noqa: BLE001 — whatever it is, the person hears it
        answer = {name: value for name, value in worker.said(exc).items() if value is None or isinstance(value, (str, int))}
    _send(connection, answer)
    os._exit(0)


def read(data: bytes) -> dict | bytes:
    """What `_send` wrote, seen from the service. Anything else is an error of the script."""
    if data[:1] == b"S":
        return data[1:]
    try:
        said = json.loads(data[1:]) if data[:1] == b"J" else {}
        line = said.get("line")
        return {"error": str(said["error"])[:2000], "kind": str(said.get("kind") or "op_failed")[:40],
                "hint": str(said["hint"])[:2000] if said.get("hint") else None, "line": line if isinstance(line, int) else None}
    except (ValueError, KeyError, AttributeError, TypeError):
        return {"error": "the maker gave no answer", "kind": "op_failed", "hint": None, "line": None}


# -- the doors that close -----------------------------------------------------

def close(seconds: int) -> None:
    """From here on this process computes, and that is all."""
    import resource

    from .worker import _limit_memory
    signal.alarm(0)
    os.chdir("/")
    _limit_memory()
    for what, most in ((resource.RLIMIT_CPU, seconds + 5), (resource.RLIMIT_FSIZE, PRINTS_LIMIT), (resource.RLIMIT_NOFILE, FILES), (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(what, (most, most))
    os.setgroups([])
    os.setresgid(USER, USER, USER)
    os.setresuid(USER, USER, USER)
    # Without its warden it ends at once. This is asked after the change of user, which would take it back.
    if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() == 1:
        os._exit(1)
    _refuse()


# What Python, numpy and the CAD kernel need to compute and to read their own files (x86-64 numbers).
_ALLOWED = {
    0: "read", 1: "write", 3: "close", 4: "stat", 5: "fstat", 6: "lstat", 7: "poll", 8: "lseek", 9: "mmap", 10: "mprotect", 11: "munmap", 12: "brk",
    13: "rt_sigaction", 14: "rt_sigprocmask", 15: "rt_sigreturn", 16: "ioctl", 17: "pread64", 19: "readv", 20: "writev", 21: "access", 23: "select",
    24: "sched_yield", 25: "mremap", 28: "madvise", 32: "dup", 35: "nanosleep", 39: "getpid", 44: "sendto", 60: "exit", 63: "uname", 72: "fcntl",
    78: "getdents", 79: "getcwd", 89: "readlink", 96: "gettimeofday", 97: "getrlimit", 98: "getrusage", 99: "sysinfo", 100: "times", 102: "getuid", 104: "getgid",
    107: "geteuid", 108: "getegid", 110: "getppid", 131: "sigaltstack", 137: "statfs", 138: "fstatfs", 186: "gettid", 202: "futex", 204: "sched_getaffinity",
    217: "getdents64", 218: "set_tid_address", 219: "restart_syscall", 228: "clock_gettime", 229: "clock_getres", 230: "clock_nanosleep", 231: "exit_group",
    262: "newfstatat", 267: "readlinkat", 269: "faccessat", 270: "pselect6", 271: "ppoll", 273: "set_robust_list", 309: "getcpu", 318: "getrandom", 324: "membarrier",
    332: "statx", 334: "rseq", 439: "faccessat2",
}
_OPEN, _OPENAT, _CLONE, _CLONE3 = 2, 257, 56, 435
_WRITING = os.O_WRONLY | os.O_RDWR | getattr(os, "O_CREAT", 0) | os.O_TRUNC | os.O_APPEND
_CLONE_THREAD = 0x10000


def _refuse() -> None:
    """A filter in the kernel for every system call of this process: those above, reading files, and threads of its own."""
    allow, eperm, enosys, kill = 0x7FFF0000, 0x00050000 | 1, 0x00050000 | 38, 0x80000000
    load, equal, any_of, end = 0x20, 0x15, 0x45, 0x06                       # BPF: load a word, jump when equal, jump when a bit is set, return
    number, arch = 0, 4
    first = lambda i: 16 + 8 * i                                            # noqa: E731 — the low half of argument i
    rules = [(load, 0, 0, arch), (equal, 1, 0, 0xC000003E), (end, 0, 0, kill), (load, 0, 0, number)]
    rules += [rule for nr in _ALLOWED for rule in ((equal, 0, 1, nr), (end, 0, 0, allow))]
    for nr, flags in ((_OPEN, 1), (_OPENAT, 2)):                            # to read only
        rules += [(equal, 0, 4, nr), (load, 0, 0, first(flags)), (any_of, 0, 1, _WRITING), (end, 0, 0, eperm), (end, 0, 0, allow)]
    rules += [(equal, 0, 4, _CLONE), (load, 0, 0, first(0)), (any_of, 1, 0, _CLONE_THREAD), (end, 0, 0, eperm), (end, 0, 0, allow)]
    rules += [(equal, 0, 1, _CLONE3), (end, 0, 0, enosys), (end, 0, 0, eperm)]       # the C library then asks `clone`

    class Program(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ushort), ("rules", ctypes.c_char_p)]
    program = Program(len(rules), b"".join(struct.pack("=HBBI", *rule) for rule in rules))
    libc = ctypes.CDLL(None, use_errno=True)
    # PR_SET_NO_NEW_PRIVS, then PR_SET_SECCOMP with a filter
    if libc.prctl(38, 1, 0, 0, 0) or libc.prctl(22, 2, ctypes.byref(program), 0, 0):
        raise OSError(ctypes.get_errno(), "the maker could not be put apart")
