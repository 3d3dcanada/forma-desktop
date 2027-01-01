"""The first step of a part that was made by code: the script, with its named sizes. Steps by hand stand on it.

    params = {"code": the text, "entry": the function that makes the part, "script": where its file is, "apart": True}

`apart` is there when somebody else wrote it: it then runs as apart.py says, whoever's part it is in now. What a script
makes is kept, here and in the project's .build, so that a step on top of it never waits for the script again."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections import OrderedDict

from . import paths, worker

TIMEOUT_S = 120            # as long as an agent has to try a script out before it goes in here
KEPT = 40

_shapes: OrderedDict = OrderedDict()
_lock = threading.Lock()


def within(features) -> list[dict]:
    """The params of every script among these steps, those inside groups too. Steps as dicts or as scene.Feature."""
    found = []
    for feature in features:
        kind, params = (feature["type"], feature.get("params")) if isinstance(feature, dict) else (feature.type, feature.params)
        if kind == "script":
            found.append(params)
        elif kind == "group":
            found += within((params or {}).get("_children") or [])
    return found


def run(code: str, entry: str, path: str, stranger: bool):
    """The shape that a script makes. `path` is its file in the project, beside those it may import."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    built = worker.run(code, entry, TIMEOUT_S, folder=os.path.dirname(path), filename=os.path.basename(path), stranger=stranger)
    if not built.ok:
        where = f"line {built.line}: " if built.line else ""
        raise worker.JobError(f"{where}{built.error}", line=built.line, error_kind=built.kind, hint=built.hint)
    return built.shape


def shape(params: dict):
    key, path = _key(params), os.path.join(paths.DATA_ROOT, params["script"])
    with _lock:
        if key in _shapes:
            _shapes.move_to_end(key)
            return _shapes[key]
    file = _file(params, key)
    try:
        with open(file, "rb") as f:
            made = worker.read_brep(f.read())
    except OSError:
        made = run(params["code"], params["entry"], path, bool(params.get("apart")))
        _write(file, made)
    _remember(key, made)
    return made


def keep(params: dict, made) -> None:
    """Take `made` as what this script makes: it was built already, when it was a part by itself."""
    key = _key(params)
    _write(_file(params, key), made)
    _remember(key, made)


def _remember(key: str, made) -> None:
    with _lock:
        _shapes[key] = made
        while len(_shapes) > KEPT:
            _shapes.popitem(last=False)


def _file(params: dict, key: str) -> str:
    project = os.path.dirname(os.path.dirname(os.path.join(paths.DATA_ROOT, params["script"])))
    return os.path.join(project, ".build", f"script-{key}", "exact.brep")


def _write(path: str, made) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    waiting = f"{path}.{os.getpid()}.{threading.get_ident()}.new"
    with open(waiting, "wb") as f:
        f.write(worker.write_brep(made))
    os.replace(waiting, path)


def _key(params: dict) -> str:
    said = hashlib.sha256(json.dumps([params["code"], params["entry"], os.path.dirname(params["script"])]).encode())
    # shortcut: a neighbour it imports is part of it, one that the neighbour imports is not; when someone nests them, follow those too.
    folder = os.path.join(paths.DATA_ROOT, os.path.dirname(params["script"]))
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        stem, ext = os.path.splitext(name)
        if ext == ".py" and re.search(rf"\b(from|import)\s+{re.escape(stem)}\b", params["code"]):
            with open(os.path.join(folder, name), "rb") as f:
                said.update(f.read())
    return said.hexdigest()[:24]
