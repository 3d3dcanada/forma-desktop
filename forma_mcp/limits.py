"""What agent-written code may use while it runs in the warm process.

Time: the server stops the whole process when a call runs over (forma_mcp/warm.py).
Memory: a hard limit on Linux and a watcher elsewhere.
Network and other programs: refused for Python code by an audit hook, which Python cannot take
off again, and on Linux the process also leaves the network namespace when the system allows it.
Writing: Python may write only inside the GaryCAD data folder and the temporary folder.

These limits stop accidents and ordinary misuse. They are not a sandbox for hostile code: it runs
as you, it can read your files, and a determined attacker can get past a hook inside the same
process through native code. GARY_CODE_LIMITS=off lifts them for code you trust.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

_active = SimpleNamespace(on=False, roots=[])
_hooked = False
_memory_mb = 0

_REFUSED = {
    "socket.connect": "network", "socket.bind": "network", "socket.getaddrinfo": "network",
    "socket.gethostbyname": "network", "socket.sendto": "network",
    "subprocess.Popen": "other programs", "os.system": "other programs", "os.exec": "other programs",
    "os.posix_spawn": "other programs", "os.spawn": "other programs", "os.fork": "other programs",
    "os.forkpty": "other programs", "os.startfile": "other programs", "pty.spawn": "other programs",
    "ctypes.dlopen": "native libraries",
}
_WRITES = {"os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.truncate", "shutil.rmtree", "shutil.move",
           "os.link", "os.symlink", "os.chmod"}


class NotAllowed(PermissionError):
    pass


def enabled() -> bool:
    return os.environ.get("GARY_CODE_LIMITS", "on").lower() not in ("off", "0", "no")


def _roots() -> list[str]:
    from forma_cad.paths import DATA_ROOT
    return [os.path.realpath(DATA_ROOT), os.path.realpath(tempfile.gettempdir())]


def _inside(path) -> bool:
    if not isinstance(path, (str, bytes, os.PathLike)):
        return True                       # an open file descriptor
    real = os.path.realpath(os.fsdecode(path))
    return real == os.devnull or any(real == root or real.startswith(root + os.sep) for root in _active.roots)


def _hook(event, args):
    if not _active.on:
        return
    what = _REFUSED.get(event)
    if event == "ctypes.dlopen" and str(args[0]).startswith((sys.prefix, sys.base_prefix)):
        return                            # an installed geometry library loading its own part
    if what:
        raise NotAllowed(f"part code may not use {what}. Build geometry only; GaryCAD writes the files.")
    if event == "open":
        path, mode, flags = args
        writes = any(c in (mode or "") for c in "wax+") or bool((flags or 0) & (os.O_WRONLY | os.O_RDWR))
        # Python writes its own .pyc files while importing; those are not the part's doing.
        if writes and not _inside(path) and "__pycache__" not in str(path):
            raise NotAllowed(f"part code may not write to {path}. GaryCAD writes the STEP; use gary_export for copies.")
    elif event in _WRITES and not _inside(args[0]):
        raise NotAllowed(f"part code may not change {args[0]}")


@contextmanager
def guard():
    """Agent code runs inside this."""
    global _hooked
    if not enabled():
        yield
        return
    if not _hooked:
        sys.addaudithook(_hook)
        _hooked = True
    _active.roots, _active.on = _roots(), True
    try:
        yield
    finally:
        _active.on = False


def memory_message() -> str:
    return (f"the part needed more than {_memory_mb} MB of memory. Use fewer or simpler repeated features, "
            "or raise GARY_CODE_MEMORY_MB.")


def _default_memory_mb() -> int:
    try:
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**20
    except (ValueError, OSError, AttributeError):
        total = 8192
    return max(2048, min(6144, int(total * 0.6)))


def apply_to_process():
    global _memory_mb
    if not enabled():
        return
    _memory_mb = int(os.environ.get("GARY_CODE_MEMORY_MB") or _default_memory_mb())
    if sys.platform.startswith("linux"):
        import resource
        size = _memory_mb * 2**20
        resource.setrlimit(resource.RLIMIT_DATA, (size, size))
        _leave_network()
    else:
        threading.Thread(target=_watch_memory, daemon=True).start()


def _leave_network() -> bool:
    """Give this process a network namespace with nothing in it. Needs no root where user
    namespaces are allowed; where they are not, the audit hook is what remains."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    newnet, newuser = 0x40000000, 0x10000000
    if libc.unshare(newnet) == 0:
        return True
    uid, gid = os.getuid(), os.getgid()
    if libc.unshare(newuser | newnet) != 0:
        return False
    for name, line in (("setgroups", "deny"), ("uid_map", f"{uid} {uid} 1"), ("gid_map", f"{gid} {gid} 1")):
        try:
            with open(f"/proc/self/{name}", "w") as stream:
                stream.write(line)
        except OSError:
            pass
    return True


def _used_mb() -> float:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("peak", "working", "pp", "p", "npp", "np", "pagefile", "ppagefile")]
        counters = Counters(cb=ctypes.sizeof(Counters))
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.K32GetProcessMemoryInfo(wintypes.HANDLE(kernel.GetCurrentProcess()),
                                       ctypes.byref(counters), counters.cb)
        return counters.working / 2**20
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20   # bytes on macOS


def _watch_memory():
    while True:
        time.sleep(0.5)
        if _used_mb() > _memory_mb:
            print(memory_message(), file=sys.stderr)
            os._exit(137)
