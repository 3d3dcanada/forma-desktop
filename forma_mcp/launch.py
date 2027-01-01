"""How the GaryCAD that is running was started, so that an agent app can start the same one."""
from __future__ import annotations

import json
import os
import shutil
import sys
from importlib import metadata

from .place import ROOT, installed

PACKAGE = "garycad"
DATA_PACKAGE = "garycad-parts"


def _requirement() -> str:
    """The name to install: the package index's, or the wheel or folder it came from."""
    try:
        text = metadata.distribution(PACKAGE).read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return PACKAGE
    url = json.loads(text)["url"] if text else ""
    if not url.startswith("file:"):
        return f"{PACKAGE} @ {url}" if url else PACKAGE
    from urllib.parse import urlparse
    from urllib.request import url2pathname
    return url2pathname(urlparse(url).path)


def source() -> dict:
    """{kind: uvx | tool | pip, package, finds}. `finds` is where a wheel's sister packages are."""
    package = _requirement()
    prefix = os.path.realpath(sys.prefix).replace(os.sep, "/")
    kind = "tool" if "/uv/tools/" in prefix else "uvx" if "/archive-v0/" in prefix or "/environments-v" in prefix else "pip"
    finds = f'--find-links "{os.path.dirname(package)}" ' if os.path.isfile(package) else ""
    return {"kind": kind, "package": package, "finds": finds}


def extras() -> list[str]:
    try:
        metadata.distribution(DATA_PACKAGE)
        return ["parts"]
    except metadata.PackageNotFoundError:
        return []


def command() -> list[str]:
    """The command that starts this GaryCAD, with full paths: apps started from a desktop have a short PATH."""
    if not installed():
        return [sys.executable, os.path.join(ROOT, "forma_mcp", "start.py")]
    where = source()
    if where["kind"] == "uvx":
        uvx = shutil.which("uvx") or "uvx"
        more = ["--find-links", os.path.dirname(where["package"])] if where["finds"] else []
        wanted = extras()
        if wanted or where["package"] != PACKAGE:
            more += ["--from", where["package"] + (f"[{','.join(wanted)}]" if wanted else "")]
        return [uvx, *more, "garycad"]
    name = "garycad.exe" if os.name == "nt" else "garycad"
    script = os.path.join(os.path.dirname(sys.executable), name)
    return [script] if os.path.exists(script) else [sys.executable, "-m", "forma_mcp"]
