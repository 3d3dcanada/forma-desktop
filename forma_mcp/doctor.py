"""`garycad doctor`: what works on this computer and what is missing."""
from __future__ import annotations

from contextlib import contextmanager
import os
import platform
import shutil
import sys
import tempfile
import time

from .place import ROOT, install_line, version

OK, OFF, BAD = "ok     ", "not set", "PROBLEM"


def main(words: list[str], say=print) -> int:
    if words:
        say("garycad doctor takes no words after it.")
        return 2
    bad = 0

    def line(state, what):
        nonlocal bad
        bad += state == BAD
        say(f"{state}  {what}")

    line(OK, f"GaryCAD {version()}, Python {platform.python_version()} on {platform.system()} {platform.machine()}, in {ROOT}")
    from forma_cad.paths import DATA_ROOT
    try:
        os.makedirs(DATA_ROOT, exist_ok=True)
        with tempfile.TemporaryFile(dir=DATA_ROOT):
            pass
        line(OK, f"projects are kept in {os.path.join(DATA_ROOT, 'projects')}")
    except OSError as error:
        line(BAD, f"cannot write to {DATA_ROOT} ({error.strerror}). Set GARY_DATA_DIR to a folder of your own")
    _part(line)
    from .launch import extras
    from .setup import current, found, here, read
    if extras() or os.path.isdir(os.path.join(ROOT, "domains", "marine", "parts", "fastener")):
        line(OK, "2,300 ready parts are installed")
    else:
        line(OFF, f"the 2,300 ready parts. To add them: {install_line('parts')}")
    _models(line)
    _printer(line)
    pc = here()
    apps = found(pc)
    for app in apps:
        has = any(current(read(path), app.form) for path in app.files(pc))
        line(OK if has else OFF, f"{app.title} {'has GaryCAD' if has else 'does not have GaryCAD yet. To add it: garycad setup ' + app.key}")
    if not apps:
        line(OFF, "no agent app found. garycad setup --help lists the ones it knows")
    say(f"\n{'Everything GaryCAD needs works.' if not bad else f'{bad} problem{chr(115) * (bad > 1)} to fix.'}")
    return 1 if bad else 0


@contextmanager
def _quiet():
    """The kernel prints a banner for each STEP file, to the error channel its process gets from this one."""
    kept, null = os.dup(2), os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 2)
    try:
        yield
    finally:
        os.dup2(kept, 2)
        os.close(kept)
        os.close(null)


def _part(line) -> None:
    """Build, measure, draw and read back a real part, the way an agent would."""
    from .warm import WarmError, call, warm
    started = time.monotonic()
    code = "part = Box(30, 20, 5) - Pos(8, 0, 0) * Cylinder(3, 10)"
    name = f"doctor-{os.getpid()}"
    from forma_cad.paths import PROJECTS_ROOT
    try:
        with _quiet():
            out = call("forma_mcp.shop:answer", "run", {"project": name, "code": code}, timeout=180)
        reply = out["reply"]
        body = reply["bodies"][0] if reply["ok"] else {}
        if abs(body.get("volume", 0) - 2858.6) < 0.2 and os.path.getsize(reply["step"]) and os.path.getsize(out["pictures"][0]):
            line(OK, f"a part was built, measured, drawn and written as STEP in {time.monotonic() - started:.1f} s, CAD kernel start included")
        else:
            line(BAD, f"the test part came out wrong: {reply}")
    except (WarmError, OSError) as error:
        line(BAD, f"the test part could not be built: {error}")
    finally:
        warm.close()
        shutil.rmtree(os.path.join(PROJECTS_ROOT, name), ignore_errors=True)


def _models(line) -> None:
    try:
        import httpx  # noqa: F401 - what the provider code talks with
        from nim.config import get
    except ImportError:
        line(OFF, f"parts from a written description. To add it: {install_line('gen')}")
        return
    if get("NVIDIA_API_KEY") or get("GARY_AI_URL"):
        line(OK, "a model provider is set, for parts from a written description")
    else:
        line(OFF, "no model provider key, and none is needed when an agent writes the code. For gary_generate from words: gary_set_key")


def _printer(line) -> None:
    try:
        import httpx  # noqa: F401 - what the printer tools talk with
    except ImportError:
        line(OFF, f"the printer. To add it: {install_line('printer')}")
        return
    if os.environ.get("PRUSALINK_HOST"):
        line(OK, f"printer address {os.environ['PRUSALINK_HOST']}, not contacted")
    else:
        line(OFF, "no printer. Set PRUSALINK_HOST and PRUSALINK_API_KEY for a printer with PrusaLink")
