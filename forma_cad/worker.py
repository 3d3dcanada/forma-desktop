"""Builds scripts in a process of their own, from one that already has the CAD kernel loaded.

    from forma_cad import worker
    built = worker.run(code, "gen_step", timeout=60, step="part.step")
    built.ok, built.measured, built.printed, built.shape, built.error, built.line

A warm process imports build123d once and forks for each job, so a job starts in milliseconds. A
script that crashes the kernel, never ends, or eats the memory takes only its own fork with it.
Windows cannot fork: there a small pool of started processes stands ready. One that finishes its job
is used again; one that crashed or overran is replaced.

`call("module:function", {...}, timeout)` runs any importable function the same way. Its arguments and
its result must pickle. The function runs with the kernel warm and may import what it likes. Inside of a
`stop.Work`, stopping that ends the job at once."""
from __future__ import annotations

import atexit
import io
import os
import pickle
import queue
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from dataclasses import dataclass, field

from . import stop as stopping
from .errors import InputError, OpError, OpTimeout
from .paths import child_python

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POOL_SIZE = 2
PRINTED_LIMIT = 20_000      # characters of a script's own output that are kept
MEMORY_SHARE = 0.6          # of the machine's memory, for one job
REPLY_LIMIT = 1 << 30       # bytes
ROOTED = "GARY_WORKER_FD"   # online.main: the line to the warm process, which is root there
_FRAME = struct.Struct("!Q")


class WorkerDied(OpError):
    """The job took its process down: a crash in the kernel, or no memory left."""

    kind = "crashed"


class JobError(OpError):
    """The job raised. `line` is the line of the script it came from, when it came from one."""

    def __init__(self, message: str, *, line: int | None = None, error_kind: str = "op_failed", hint=None):
        super().__init__(message, hint=hint)
        self.line = line
        self.kind = error_kind


@dataclass
class Built:
    """What a script made. `shape` is read into this process the first time it is asked for."""

    ok: bool
    printed: str = ""
    measured: dict | None = None      # size, bbox, volume (contract.measure_shape), solids, faces, edges
    error: str | None = None
    hint: str | None = None
    kind: str | None = None           # op_failed, bad_input, op_timeout or crashed
    line: int | None = None           # of the script, 1-based
    step: str | None = None           # the STEP file, when one was asked for
    seconds: float = 0.0
    brep: bytes | None = field(default=None, repr=False)
    _shape: object = field(default=None, repr=False)

    @property
    def shape(self):
        if self._shape is None and self.brep:
            self._shape = read_brep(self.brep)
        return self._shape


# -- what a caller uses -------------------------------------------------------

def run(code: str, entry: str | None = None, timeout: float = 60, *, step: str | None = None,
        folder: str | None = None, filename: str = "script.py", stranger: bool = False) -> Built:
    """Build a script in a child process. `entry` is the function that returns the part; left out, it is
    `gen_step`, or the script's only `@model`. `folder` is where the script may import its neighbours
    from. With `step`, the exact file is written there. A `stranger`'s script runs apart (apart.py)."""
    started = time.monotonic()
    printed: list[str] = []
    step = os.path.abspath(step) if step else None
    try:
        if stranger:
            result = call("forma_cad.worker:finish", {"brep": _apart(code, entry, timeout, printed), "step": step}, timeout)
        else:
            result = call("forma_cad.worker:build", {"code": code, "entry": entry, "folder": folder, "filename": filename, "step": step},
                          timeout, printed=printed)
        made = Built(True, **result)
    except stopping.Stopped:
        raise
    except OpError as exc:
        made = Built(False, error=str(exc), hint=exc.hint, kind=exc.kind, line=getattr(exc, "line", None))
    made.printed = "".join(printed)
    made.seconds = round(time.monotonic() - started, 3)
    return made


def call(target: str, arguments: dict | None = None, timeout: float = 60, *, printed: list | None = None,
         keep: bool = True):
    """Run `module:function` with these keyword arguments in a child, and return what it returns.
    Raises OpTimeout, WorkerDied, or JobError with the message of whatever it raised. `keep=False` is for
    a function that changes its process: no later job gets that one."""
    reply = pickle.loads(_reply({"target": target, "arguments": arguments or {}, "timeout": timeout}, printed, keep))
    if "error" in reply:
        raise JobError(reply["error"], line=reply["line"], error_kind=reply["kind"], hint=reply["hint"])
    return reply["result"]


def _apart(code: str, entry: str | None, timeout: float, printed: list) -> bytes:
    """The shape a stranger's script makes, as bytes. They are never unpickled."""
    from . import apart

    if not os.environ.get(ROOTED):
        raise InputError("a maker from the site works only in GaryCAD online")
    made = apart.read(_reply({"apart": True, "arguments": {"code": code, "entry": entry}, "timeout": timeout}, printed, False))
    if isinstance(made, dict):
        raise JobError(made["error"], line=made["line"], error_kind=made["kind"], hint=made["hint"])
    return made


def _reply(request: dict, printed: list | None, keep: bool) -> bytes:
    timeout = request["timeout"]
    with tempfile.TemporaryFile() as output:
        try:
            job = _host().job(output)
            try:
                with stopping.during(job.stop):
                    job.send(pickle.dumps(request))
                    return job.receive(time.monotonic() + timeout)
            except TimeoutError:
                raise OpTimeout(f"it did not finish in {timeout:g} seconds",
                                hint="Look for a loop that never ends, or build something simpler first.") from None
            except (EOFError, ConnectionError, BrokenPipeError):
                raise WorkerDied("the script crashed the CAD kernel or ran out of memory",
                                 hint="Take out the last thing you added and build again.") from None
            finally:
                job.end(keep)
        finally:
            if printed is not None:
                printed.append(_tail(output))


def warm() -> None:
    """Start the warm process now, so that the first job does not wait for it."""
    _host()


def stop() -> None:
    global _running
    with _starting:
        if _running:
            _running.stop()
        _running = None


def _tail(output) -> str:
    size = output.seek(0, io.SEEK_END)
    output.seek(max(0, size - PRINTED_LIMIT))
    text = output.read().decode("utf-8", "replace")
    return ("...\n" if size > PRINTED_LIMIT else "") + text


# -- the warm process, seen from the caller -----------------------------------

_running = None
_starting = threading.Lock()


def _host():
    global _running
    with _starting:
        if _running is None or not _running.alive():
            forks = hasattr(os, "fork") and os.environ.get("GARY_WORKER") != "pool"
            _running = _ForkHost() if forks else _PoolHost()
            atexit.register(stop)
        return _running


def _environment() -> dict:
    from .cadgen_privacy import privacy_env
    # A process that forks must have one thread; numpy's helpers would be a second.
    return privacy_env({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                        "PYTHONPATH": os.pathsep.join(filter(None, [ROOT, os.environ.get("PYTHONPATH")]))})


class _ForkHost:
    """One warm process that forks. Each job gets its own socket, handed over the control socket."""

    def __init__(self):
        self.lock, self.process = threading.Lock(), None
        if os.environ.get(ROOTED):          # online it is there already, and this process is not the one that may start it
            self.control = socket.socket(fileno=int(os.environ[ROOTED]))
            return
        self.control, theirs = socket.socketpair()
        with theirs:
            self.process = subprocess.Popen(
                [child_python(), "-m", "forma_cad.worker", "fork", str(theirs.fileno())], cwd=ROOT,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                pass_fds=[theirs.fileno()], env=_environment(), start_new_session=True)

    def alive(self) -> bool:
        return self.process is None or self.process.poll() is None

    def job(self, output) -> "_SocketJob":
        ours, theirs = socket.socketpair()
        with theirs, self.lock:
            socket.send_fds(self.control, [b"j"], [theirs.fileno(), output.fileno()])
        return _SocketJob(ours)

    def stop(self) -> None:
        self.control.close()      # the warm process ends when this closes, also when we crash
        if self.process is None:
            return
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()


class _SocketJob:
    def __init__(self, connection):
        self.connection = connection
        self.pid = None

    def send(self, data: bytes) -> None:
        self.connection.sendall(_FRAME.pack(len(data)) + data)

    def receive(self, deadline: float) -> bytes:
        # The time to start the warm process is not the script's. The clock starts when the fork
        # says hello.
        self.connection.settimeout(120)
        waited = time.monotonic()
        (self.pid,) = _FRAME.unpack(self._exactly(_FRAME.size, None))
        deadline += time.monotonic() - waited
        (size,) = _FRAME.unpack(self._exactly(_FRAME.size, deadline))
        if size > REPLY_LIMIT:
            raise EOFError
        return self._exactly(size, deadline)

    def _exactly(self, size: int, deadline: float | None) -> bytes:
        parts = bytearray()
        while len(parts) < size:
            if deadline is not None:
                self.connection.settimeout(max(0.001, deadline - time.monotonic()))
            piece = self.connection.recv(min(1 << 20, size - len(parts)))
            if not piece:
                raise EOFError
            parts += piece
        return bytes(parts)

    def stop(self) -> None:
        """End it from another thread. The one that waits in `receive` hears that nothing comes any more."""
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def end(self, keep: bool = True) -> None:
        self.connection.close()                       # a fork never does a second job
        if self.pid:
            try:
                os.killpg(self.pid, signal.SIGKILL)   # and whatever the script itself started
            except (ProcessLookupError, PermissionError):
                pass


class _PoolHost:
    """Started processes standing ready."""

    def __init__(self):
        self.ready: queue.Queue = queue.Queue()
        self.stopped = False
        for _ in range(POOL_SIZE):
            self.ready.put(_PipeJob(self))

    def alive(self) -> bool:
        return not self.stopped

    def job(self, output) -> "_PipeJob":
        job = self.ready.get()
        job.output = output
        return job

    def stop(self) -> None:
        self.stopped = True
        while not self.ready.empty():
            self.ready.get().kill()


class _PipeJob:
    def __init__(self, host: _PoolHost):
        self.host = host
        self.output = None
        self.done = False
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.process = subprocess.Popen([child_python(), "-m", "forma_cad.worker", "pool"], cwd=ROOT, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_environment(), creationflags=flags)

    def send(self, data: bytes) -> None:
        self.process.stdin.write(_FRAME.pack(len(data)) + data)
        self.process.stdin.flush()

    def receive(self, deadline: float) -> bytes:
        frames: queue.Queue = queue.Queue()

        def read():
            for _ in range(3):              # hello, what the script printed, the reply
                frames.put(_read_frame(self.process.stdout))
        threading.Thread(target=read, daemon=True).start()
        waited = time.monotonic()
        self._next(frames, waited + 120)
        deadline += time.monotonic() - waited
        self.output.write(self._next(frames, deadline))
        reply = self._next(frames, deadline)
        self.done = True
        return reply

    @staticmethod
    def _next(frames, deadline: float) -> bytes:
        try:
            frame = frames.get(timeout=max(0.001, deadline - time.monotonic()))
        except queue.Empty:
            raise TimeoutError from None
        if frame is None:
            raise EOFError
        return frame

    def stop(self) -> None:
        self.process.kill()

    def end(self, keep: bool = True) -> None:
        if self.done and keep and not self.host.stopped:
            self.done = False
            self.host.ready.put(self)
            return
        self.kill()
        if not self.host.stopped:
            self.host.ready.put(_PipeJob(self.host))

    def kill(self) -> None:
        self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()


def _read_frame(stream) -> bytes | None:
    head = stream.read(_FRAME.size)
    if len(head) < _FRAME.size:
        return None
    (size,) = _FRAME.unpack(head)
    data = stream.read(size)
    return data if len(data) == size else None


# -- the warm process itself --------------------------------------------------

def _get_ready() -> None:
    """Import the kernel and run each slow first time once, so that no job pays for it. No boolean
    here, nor a check on every core: OCCT starts threads for one, a fork does not take them along, and the fork's own first
    boolean would then wait for them for ever."""
    import logging

    from .cadgen_privacy import enforce_privacy
    enforce_privacy()
    _leave_no_core()
    from . import occt  # noqa: F401 — a script's import_step and export_step are mended by it
    logging.getLogger("build123d").setLevel(logging.ERROR)
    folder = tempfile.mkdtemp(prefix="garycad-warm-")
    try:
        build("from build123d import *\ndef gen_step():\n    return fillet(Box(1, 1, 1).edges(), 0.1)",
              None, None, "warm.py", os.path.join(folder, "warm.step"))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _serve_forks(control: socket.socket) -> None:
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)     # finished forks are cleared away by the system
    _get_ready()
    while True:
        try:
            word, handles, _, _ = socket.recv_fds(control, 1, 2)
        except InterruptedError:
            continue
        if not word:
            return
        if os.fork() == 0:
            control.close()
            _run_fork(*handles)
        for handle in handles:
            os.close(handle)


def _run_fork(connection_handle: int, output_handle: int) -> None:
    os.setsid()
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    connection = socket.socket(fileno=connection_handle)
    stream = connection.makefile("rwb")
    stream.write(_FRAME.pack(os.getpid()))
    stream.flush()
    request = _read_frame(stream)
    if request is None:
        os._exit(0)
    request = pickle.loads(request)
    if request.get("apart"):
        from . import apart
        apart.run(connection, request, output_handle)
    if os.environ.get("GARY_USER"):                   # root is only for putting a script apart
        from .online import step_down
        step_down()
    # The caller ends a job that overruns. This is for when the caller itself is gone.
    signal.alarm(int(request["timeout"]) + 10)
    _limit_memory()
    os.dup2(output_handle, 1)
    os.dup2(output_handle, 2)
    os.close(output_handle)
    reply = _answer(request)
    stream.write(_FRAME.pack(len(reply)) + reply)
    stream.flush()
    os._exit(0)


def _serve_pool() -> None:
    """A pool process: jobs from stdin one after another, replies on the pipe that was stdout."""
    pipe = os.fdopen(os.dup(1), "wb")
    with tempfile.TemporaryFile() as output:
        os.dup2(output.fileno(), 1)
        os.dup2(output.fileno(), 2)
        _get_ready()
        home, path = os.getcwd(), list(sys.path)
        while (request := _read_frame(sys.stdin.buffer)) is not None:
            output.seek(0)
            output.truncate()
            pipe.write(_FRAME.pack(0))
            pipe.flush()
            loaded = set(sys.modules)
            reply = _answer(pickle.loads(request))
            for frame in (_tail(output).encode(), reply):
                pipe.write(_FRAME.pack(len(frame)) + frame)
            pipe.flush()
            # The next script must not find this one's folder, or a `params` it imported.
            os.chdir(home)
            sys.path[:] = path
            for name in set(sys.modules) - loaded:
                source = getattr(sys.modules[name], "__file__", None) or ""
                if not any(source.startswith(folder) for folder in path if folder):
                    del sys.modules[name]


def _leave_no_core() -> None:
    """A crash is answered at once. Ubuntu hands a dying process to its crash reporter, which holds it for over a second,
    and the job then looks as if it took too long. The kernel skips such a reporter when the limit is 1; 0 does not do it."""
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    except (ImportError, ValueError, OSError):
        pass   # Windows has none of this, and a lower limit that is already set stays


def _limit_memory() -> None:
    import resource

    with open("/proc/self/statm") if os.path.exists("/proc/self/statm") else io.StringIO("0") as f:
        now = int(f.read().split()[0]) * resource.getpagesize()
    machine = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    try:
        resource.setrlimit(resource.RLIMIT_AS, (now + int(machine * MEMORY_SHARE),) * 2)
    except (ValueError, OSError):
        pass   # macOS has no such limit


def _answer(request: dict) -> bytes:
    import importlib

    try:
        module, _, name = request["target"].partition(":")
        result = getattr(importlib.import_module(module), name)(**request["arguments"])
        return pickle.dumps({"result": result})
    except BaseException as exc:  # noqa: BLE001 — SystemExit included; whatever it is, the caller hears it
        return pickle.dumps(said(exc))
    finally:
        sys.stdout.flush()
        sys.stderr.flush()


def said(exc: BaseException) -> dict:
    """An error of a job, in the words the caller gets."""
    words = str(exc).strip() or type(exc).__name__
    if isinstance(exc, MemoryError):
        words = "it needs more memory than one part may use"
    elif isinstance(exc, (NameError, AttributeError, ImportError)):
        words = list(traceback.TracebackException.from_exception(exc).format_exception_only())[-1].strip()   # it knows "Did you mean"
    elif not isinstance(exc, OpError):
        words = f"{type(exc).__name__}: {words}" if str(exc).strip() else words
    return {"error": words, "kind": getattr(exc, "kind", "op_failed"), "hint": getattr(exc, "hint", None), "line": getattr(exc, "line", None)}


# -- building a script (runs in the child) ------------------------------------

def build(code: str, entry: str | None, folder: str | None, filename: str, step: str | None) -> dict:
    value = execute(code, entry, folder, filename)
    return _finished(as_shape(value), step, value)


def finish(brep: bytes, step: str | None) -> dict:
    """The same for a shape that a stranger's script made."""
    return _finished(as_shape(read_brep(brep)), step)


def _finished(shape, step: str | None, value=None) -> dict:
    from .contract import measure_shape
    from .geometry import enumerate_edges, enumerate_faces, write_shape

    if step:
        os.makedirs(os.path.dirname(step), exist_ok=True)
        if getattr(value, "wrapped", None) is not None and getattr(value, "children", None):
            from build123d import export_step
            export_step(value, step)      # keeps the names and colours of the parts in it
        else:
            write_shape(shape, step)
    measured = measure_shape(shape)
    measured["solids"] = count_solids(shape)
    measured["faces"] = len(enumerate_faces(shape))
    measured["edges"] = len(enumerate_edges(shape))
    return {"measured": measured, "step": step, "brep": write_brep(shape)}


def execute(code: str, entry: str | None, folder: str | None, filename: str, *, saved: bool = True):
    """Run the script and call its entry. An error carries the script's own line number. `saved=False` writes nothing."""
    import types

    from . import occt  # noqa: F401 — it mends import_step and export_step, which the script may use
    module = types.ModuleType("forma_script")
    module.__file__ = os.path.join(folder, filename) if folder else filename
    sys.modules["forma_script"] = module
    if folder:
        os.chdir(folder)
        sys.path.insert(0, folder)
    if not saved:
        return _run(code, entry, module, filename)
    # A model decorator asks for a saved file. A script that is only text gets one for the run.
    with tempfile.TemporaryDirectory(prefix="garycad-script-") as kept:
        path = module.__file__
        if not os.path.isfile(path):
            path = os.path.join(kept, os.path.basename(filename))
            with open(path, "w", encoding="utf-8") as f:
                f.write(code)
        return _run(code, entry, module, path)


def _run(code: str, entry: str | None, module, path: str):
    import linecache

    linecache.cache[path] = (len(code), None, code.splitlines(True), path)
    try:
        exec(compile(code, path, "exec"), module.__dict__)
        make = _entry(vars(module), entry)
        value = make()
        if hasattr(make, "__xbf_model__"):
            value = value.shape
        if value is None:
            raise InputError(f"{make.__name__}() returned nothing: it must return the part it built",
                             hint="End the function with `return part`.")
        return value
    except BaseException as exc:
        exc.line = _line_of(exc, path)
        raise


def _entry(names: dict, entry: str | None):
    if entry:
        if callable(names.get(entry)):
            return names[entry]
        raise InputError(f"the script has no function called {entry!r}")
    if callable(names.get("gen_step")):
        return names["gen_step"]
    models = [value for value in names.values() if callable(value) and hasattr(value, "__xbf_model__")]
    if len(models) == 1:
        return models[0]
    raise InputError("the script does not say which function makes the part",
                     hint="Name it gen_step(), and have it return the finished part.")


def _line_of(exc: BaseException, path: str) -> int | None:
    if isinstance(exc, SyntaxError) and exc.filename == path:
        return exc.lineno
    line, trace = None, exc.__traceback__
    while trace:
        if trace.tb_frame.f_code.co_filename == path:
            line = trace.tb_lineno
        trace = trace.tb_next
    return line


def as_shape(value):
    """The kernel shape inside whatever a script returns: a build123d object or builder, a list of
    them, or a bare kernel shape."""
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound, TopoDS_Shape

    for name in ("shape", "part", "sketch", "line"):        # a model's handle, a BuildPart, BuildSketch or BuildLine
        if not hasattr(value, "wrapped") and getattr(value, name, None) is not None:
            value = getattr(value, name)
    shape = getattr(value, "wrapped", value)
    if isinstance(shape, (list, tuple)):
        parts = [as_shape(item) for item in shape]
        if len(parts) == 1:
            return parts[0]
        shape, builder = TopoDS_Compound(), BRep_Builder()
        builder.MakeCompound(shape)
        for part in parts:
            builder.Add(shape, part)
    if not isinstance(shape, TopoDS_Shape) or shape.IsNull():
        raise InputError(f"the script returned {type(value).__name__}, not a part",
                         hint="Return a build123d part, or a list of them.")
    if not count_solids(shape):
        raise InputError("the script made no solid: there is nothing to print or measure",
                         hint="Extrude or revolve the sketch, and check that a cut does not remove everything.")
    return shape


def count_solids(shape) -> int:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    explorer, count = TopExp_Explorer(shape, TopAbs_SOLID), 0
    while explorer.More():
        count += 1
        explorer.Next()
    return count


def write_brep(shape) -> bytes:
    """The shape as bytes, without its triangles: those are made again for each use."""
    from OCP.BinTools import BinTools, BinTools_FormatVersion

    stream = io.BytesIO()
    BinTools.Write_s(shape, stream, False, False, BinTools_FormatVersion.BinTools_FormatVersion_CURRENT)
    return stream.getvalue()


def read_brep(data: bytes):
    from OCP.BinTools import BinTools
    from OCP.TopoDS import TopoDS_Shape

    shape = TopoDS_Shape()
    BinTools.Read_s(shape, io.BytesIO(data))
    return shape


if __name__ == "__main__":
    # Run as a module this file is `__main__`; use the importable copy, so that a class pickled
    # here is the class the caller has.
    from forma_cad import worker

    if sys.argv[1] == "fork":
        worker._serve_forks(socket.socket(fileno=int(sys.argv[2])))
    else:
        worker._serve_pool()
