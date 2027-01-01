"""The two roots. Import them from here — never re-derive them.

GARY_ROOT  the install/source tree: code, skills/, domains/, docs/. In the packaged
            desktop app this is /usr/lib/garycad/app and it is READ-ONLY.
DATA_ROOT   the writable tree that owns projects/. In dev it IS GARY_ROOT. In the
            packaged app the Tauri shell sets GARY_DATA_DIR (e.g.
            ~/.local/share/ca.3d3d.forma) because GARY_ROOT cannot be written to.

Rule: anything under projects/ — scene.json, imports/, STEP/, the GLB — resolves
against DATA_ROOT. Anything that reads shipped code or data (nim's skills/cad/scripts,
the marine parts library) resolves against GARY_ROOT.

Getting this wrong is invisible in dev, because with GARY_DATA_DIR unset the two roots
are the same path and every check passes. In the installed app they diverge, and since
scene/import is the only way geometry reaches GaryCAD, resolving a project path against
GARY_ROOT fails every stateful GaryCAD call with

    import source escapes projects/: '../../../../home/you/.local/sh...'

which is what shipped in v1.0.0 (WO-55b). That is why these live in one module.
"""
from __future__ import annotations

import json
import os
import sys

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_ROOT = os.path.realpath(os.environ.get("GARY_DATA_DIR") or GARY_ROOT)
PROJECTS_ROOT = os.path.realpath(os.path.join(DATA_ROOT, "projects"))
LIBRARY_ROOT = os.path.realpath(os.path.join(GARY_ROOT, "domains", "marine", "parts"))


def library_parts() -> list[dict]:
    """The rows of the parts library. 3D3D's own parts have an index of their own, which only its own computers have."""
    rows = []
    for index in ("manifest.json", os.path.join("3d3d", "index.json")):
        try:
            with open(os.path.join(LIBRARY_ROOT, index), encoding="utf-8") as stream:
                rows += json.load(stream)["parts"]
        except FileNotFoundError:
            pass
    return rows


def child_python() -> str:
    """The Python that runs GaryCAD's child processes: GARY_PYTHON when the desktop shell sets it,
    else the one running now. Never `<repo>/.venv/bin/python`: the installed app has no .venv, and
    neither has a checkout whose Python lives elsewhere."""
    return os.environ.get("GARY_PYTHON") or sys.executable
