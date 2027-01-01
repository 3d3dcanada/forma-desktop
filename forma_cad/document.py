"""One document per project: every body, who changed what, and the way back.

`projects/<name>/scene.json` (version 2) is the document. `docs/CONTRACT.md`
is what the studio and the agents rely on; this module is the
one place that changes a document, whoever asks.

    projects/<name>/scene.json          the document as it is now
    projects/<name>/source/<part>.py    the script of each script body
    projects/<name>/imports/            files brought in
    projects/<name>/.history/           steps.json, and the bodies of each step in a file of their own
    projects/<name>/.build/<body>-<rev>/   what was built: entry.json, exact.brep, draft.mesh, fine.mesh

.build can be deleted at any time; a missing part of it is built again from the history.

Reading a saved document needs no CAD kernel. `scene`, `bodies` and the other kernel modules are
reached through `kernel.Late`, so the first call that builds something waits for the kernel."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import itertools
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zlib
from collections import ChainMap, OrderedDict
from urllib.parse import urlencode

from . import catalogue, events, kernel, net, paths, script_step, slicers, stop, worker
from .errors import InputError, NotFound, OpError

scene, bodies, geometry, ops, mesh_import, net_steps = map(kernel.Late, ("scene", "bodies", "geometry", "ops", "mesh_import", "net_steps"))

NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}")
COLORS = ("#d41820", "#2f7fd6", "#e0a020", "#3aa35c", "#8a5cd0", "#d0662a")
STILL = {"pos": [0, 0, 0], "rot": [0, 0, 0]}
HISTORY_CAP = 1000            # steps kept; the oldest go first
BUILDS_CAP = 400              # folders under .build
BUILDS_BYTES = 1 << 30        # and what they take: a body of a million triangles is 40 MB each time
SHAPES_CAP = 64               # exact shapes kept in memory, per project
NETS_CAP = 6_000_000          # and triangles of bodies that are made of them
PREVIEWS_CAP = 8
SLOW_S = 0.7                  # a build longer than this is reported as progress
PICTURE_CAP = 4 * (1 << 20)

_FEATURE_KEYS = ("id", "name", "type", "params", "mode", "transform", "target", "suppressed")
_COMMON = ("name", "color", "visible", "locked", "transform", "group", "hole", "notes")
MOST_NOTES, MOST_POINTS, MOST_LETTERS = 100, 500, 200           # on one body, in one line, in one note
OPS = {
    "body.add": ("name", "color", "transform", "hole", "feature", "script", "entry", "source", "from", "maker"),
    "body.update": (*_COMMON, "rollback"),
    "body.delete": (),
    "body.duplicate": (),
    "body.paste": ("from", "bodies"),
    "body.combine": ("with", "mode", "keep"),
    "body.apart": ("with",),
    "body.split": ("normal", "at", "pieces", "pins"),
    "body.to_cad": (),
    "feature.add": ("type", "params", "mode", "transform", "target", "name", "before"),
    "feature.update": ("id", "params", "transform", "mode", "name", "suppressed", "target", "type"),
    "feature.delete": ("id",),
    "feature.reorder": ("id", "before"),
    "script.set": ("code", "dimension", "value", "step"),
    "batch": ("ops",),
    "undo": (), "redo": (), "goto": ("rev",), "restore": ("rev",),
}


class Conflict(InputError):
    """The caller's `baseRev` is older than the document."""

    kind = "conflict"

    def __init__(self, rev: int):
        super().__init__("the project changed since you read it", hint="Read the document again, then make the change.")
        self.rev = rev


class Superseded(OpError):
    """A preview that a newer one overtook."""

    kind = "superseded"


# -- opening ------------------------------------------------------------------

_open: dict[tuple[str, str], "Document"] = {}
_opening = threading.Lock()


def open_document(name) -> "Document":
    """The one Document of this project in this process, holding what is on disk now."""
    name = check_name(name)
    key = (paths.PROJECTS_ROOT, name)
    with _opening:
        document = _open.get(key)
        if document is None:
            document = _open[key] = Document(name)
    document.refresh()
    return document


def _forget(name: str) -> None:
    with _opening:
        _open.pop((paths.PROJECTS_ROOT, name), None)


def check_name(name) -> str:
    name = name.strip() if isinstance(name, str) else ""
    if not NAME_RE.fullmatch(name):
        raise InputError(f"{name!r} is not a project name" if name else "a project name is needed",
                         hint="Use letters, numbers, - and _, at most 64 of them.")
    return name


def _write(path: str, text: str) -> None:
    """All of the file or none of it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    waiting = f"{path}.{os.getpid()}.new"
    with open(waiting, "w", encoding="utf-8", newline="") as f:      # a script keeps its own line ends
        f.write(text)
    os.replace(waiting, path)


def _read(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Document:
    def __init__(self, name: str):
        self.name = name
        self.folder = os.path.join(paths.PROJECTS_ROOT, name)
        # `writing` is held for a whole change, building included. `lock` is held only while the fields
        # below are read or swapped, so a reader never waits for someone else's build.
        self.writing = threading.RLock()
        self.lock = threading.RLock()
        self.previewing = threading.Lock()
        self.rev = 0
        self.bodies: list[dict] = []
        self.next = {"body": 1, "feature": 1, "state": 1}
        self.steps: list[dict] = []
        self.at = 0
        self.version = 2
        self.warnings: list[str] = []
        self._seen = None                    # the stat of scene.json this was read from
        self._shapes: OrderedDict = OrderedDict()
        self._entries: dict = {}
        self._previews: OrderedDict = OrderedDict()
        self._wanted_preview = 0
        self._numbers = threading.Lock()
        self._works: dict = {}               # what is being built now, and whether it is only a preview
        self._start_over()

    # -- files ----------------------------------------------------------------
    def path(self, *parts) -> str:
        return os.path.join(self.folder, *parts)

    @contextlib.contextmanager
    def turn(self):
        """One writer at a time, in this process and in any other that has the project open."""
        with self.writing:
            os.makedirs(self.folder, exist_ok=True)
            with open(self.path(".lock"), "a+b") as handle:
                _lock_file(handle)
                try:
                    self.refresh()
                    yield
                finally:
                    _unlock_file(handle)

    def _stamp(self):
        try:
            stat = os.stat(self.path("scene.json"))
            return stat.st_mtime_ns, stat.st_size, stat.st_ino
        except FileNotFoundError:
            return None

    def refresh(self) -> None:
        """Read the files again when something else wrote them, and tell the listeners what changed."""
        with self.lock:
            stamp = self._stamp()
            if stamp == self._seen:
                return
            first, before, old = self._seen is None, self.bodies, self.rev
            if stamp is None:
                self._start_over()
            else:
                data = _read(self.path("scene.json"))
                self.warnings = []
                if data.get("version", 1) == 2:
                    self._read_v2(data)
                else:
                    self._read_v1(data)
            self._seen = stamp
            if not first and self.rev != old:
                step = self.steps[self.at]
                self._publish(*_difference(before, self.bodies), step["actor"], step["label"])

    def listen(self) -> tuple[events.Listener, int]:
        """A listener that hears every change after the rev that comes with it."""
        with self.lock:
            return events.listen(self.name), self.rev

    def _start_over(self) -> None:
        self.version, self.rev, self.bodies, self.at, self.warnings = 2, 0, [], 0, []
        self.next = {"body": 1, "feature": 1, "state": 1}
        self.steps = [{"rev": 0, "actor": "person", "label": "New project", "at": time.time(), "bodies": [], "state": []}]
        self._entries.clear()
        self._shapes.clear()

    def _read_v2(self, data: dict) -> None:
        self.version, self.rev = 2, int(data.get("rev", 0))
        self.next = {"body": 1, "feature": 1, "state": 1, **data.get("next", {})}
        self.bodies = [self._body_from_file(body) for body in data.get("bodies", [])]
        try:
            history = _read(self.path(".history", "steps.json"))
            self.steps, self.at = history["steps"], history["at"]
            if self.steps[self.at]["rev"] != self.rev:      # the program stopped between the two files
                self.at = [step["rev"] for step in self.steps].index(self.rev)
        except (OSError, ValueError, KeyError, IndexError):
            # A document copied here without its history, or written by hand.
            self.steps = [{"rev": self.rev, "actor": "person", "label": "Opened", "at": time.time(),
                           "bodies": [b["id"] for b in self.bodies], "state": copy.deepcopy(self.bodies)}]
            self.at = 0

    def _body_from_file(self, given: dict) -> dict:
        known = {"id", "rev", "kind", "features", "script", "entry", "source", "hash", "rollback", "from", "maker", *_COMMON}
        unknown = sorted(set(given) - known)
        if unknown:
            self.warnings.append(f"{given.get('id')}: ignored unknown {', '.join(map(repr, unknown))}")
        body = {"name": given.get("id"), "color": COLORS[0], "visible": True, "locked": False,
                **{key: value for key, value in given.items() if key in known}}
        body["transform"] = {**STILL, **(body.get("transform") or {})}
        body.setdefault("rev", self.rev)
        if body["kind"] == "script":
            with open(self.path(body["script"]), encoding="utf-8", newline="") as f:
                body["code"] = f.read()
        for feature in body.get("features", []):
            self.warnings += [f"{body['id']} {feature.get('id')}: {problem}" for problem in catalogue.feature_warnings(
                feature.get("type"), feature.get("params"), feature.get("transform"))]
        return body

    def _read_v1(self, data: dict) -> None:
        """A version 1 file is one body named after the project. Its undo list becomes the first steps."""
        self.version = 1
        try:
            past = _read(self.path(".scene_history.json"))
        except (OSError, ValueError):
            past = {}
        when = os.path.getmtime(self.path("scene.json"))
        now = {"features": data.get("features", []), "next": data.get("next", 1)}
        undone = list(reversed(past.get("redo", [])))
        states = [*past.get("undo", []), now, *undone]
        self.at = len(states) - 1 - len(undone)
        self.steps = []
        for number, state in enumerate(states):
            features = [_feature_from_v1(feature, self.name) for feature in state["features"]]
            # Undone steps come before the current one in number, so the current one has the highest.
            rev = len(states) if number == self.at else number + 1 - (number > self.at)
            # A version 1 file does not count its changes. The number comes from the steps themselves,
            # so that one number never stands for two shapes.
            body_rev = zlib.crc32(json.dumps(features, sort_keys=True).encode()) >> 1
            body = [{"id": "b1", "rev": body_rev, "name": self.name, "color": COLORS[0], "visible": True, "locked": False,
                     "transform": copy.deepcopy(STILL), "kind": "features", "features": features}] if features else []
            self.steps.append({"rev": rev, "actor": "person", "at": when, "bodies": ["b1"] if body else [], "state": body,
                               "label": "Opened an older project" if number == self.at else "Earlier change"})
        self.rev = len(states)
        self.bodies = copy.deepcopy(self.steps[self.at]["state"])
        self.next = {"body": 2, "feature": max(int(state.get("next", 1)) for state in states), "state": 1}

    def _save(self) -> None:
        """Write the document and its history. scene.json goes last: until it is there, a reader sees
        the document as it was."""
        if self.version == 1:
            self._put_v1_aside()
        for step in self.steps:
            if "file" not in step:
                step["file"] = f"{self.next['state']}.json"
                self.next["state"] += 1
                _write(self.path(".history", step["file"]), json.dumps(step["state"]))
        for step in self.steps:
            step.pop("state", None)
        _write(self.path(".history", "steps.json"), json.dumps({"at": self.at, "steps": self.steps}))
        for body in self.bodies:
            for script in scripts_of(body):          # for the others that import it, and for the person to read
                _write(self.path(script["script"]), script["code"])
        _write(self.path("scene.json"), json.dumps(
            {**self.as_json(self.bodies, self.rev), "next": self.next,
             "bodies": [{key: value for key, value in body.items() if key != "code"} for body in self.bodies]}, indent=2))
        self._seen = self._stamp()
        kept = {step["file"] for step in self.steps} | {"steps.json"}
        for old in set(os.listdir(self.path(".history"))) - kept:
            if old.endswith(".json"):
                os.remove(self.path(".history", old))
        # The STEP beside it was written from an older state. step_file() writes a new one on request.
        self._clear_step()
        self._clear_old_builds()

    def _clear_step(self) -> None:
        """Remove the STEP that step_file() wrote. One of the same name that a script wrote is a part of its own:
        it is kept beside it, under the time it was made."""
        path = self.path("STEP", f"{self.name}.step")
        with contextlib.suppress(FileNotFoundError):
            if _is_export(self.folder, self.name):
                os.remove(path)
            else:
                made = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(os.path.getmtime(path)))
                os.replace(path, self.path("STEP", f"{self.name}-{made}.step"))

    def _put_v1_aside(self) -> None:
        if not os.path.exists(self.path("scene.v1.json")):
            shutil.copy2(self.path("scene.json"), self.path("scene.v1.json"))
        with contextlib.suppress(FileNotFoundError):
            os.replace(self.path(".scene_history.json"), self.path(".scene_history.v1.json"))
        self.version = 2

    def _state(self, step: dict) -> list[dict]:
        return copy.deepcopy(step["state"]) if "state" in step else _read(self.path(".history", step["file"]))

    # -- reading --------------------------------------------------------------
    def as_json(self, state: list[dict], rev: int) -> dict:
        """The document as CONTRACT.md writes it."""
        return {"version": 2, "name": self.name, "units": "mm", "rev": rev,
                "bodies": [_without_code({key: value for key, value in body.items() if key != "rev"}) for body in state]}

    def read(self, rev: int | None = None) -> dict:
        with self.lock:
            state, shown = self.bodies, self.rev
            if rev is not None and rev != self.rev:
                step = self._step(rev)
                state, shown = self._state(step), step["rev"]
            reply = {"ok": True, "doc": self.as_json(state, shown), "bodies": [], **self._ways(),
                     **({"warnings": list(self.warnings)} if self.warnings else {})}
        reply["bodies"] = [self.entry(body) for body in state]
        return reply

    def _ways(self) -> dict:
        """Whether there is a step to take back or do again, and what it was."""
        back, on = self.at > 0, self.at < len(self.steps) - 1
        return {"canUndo": back, "canRedo": on, **({"undoes": self.steps[self.at]["label"]} if back else {}),
                **({"redoes": self.steps[self.at + 1]["label"]} if on else {})}

    def history(self) -> dict:
        with self.lock:
            return {"ok": True, "steps": [{key: step[key] for key in ("rev", "actor", "label", "at", "bodies")}
                                          for step in reversed(self.steps[:self.at + 1])]}

    def _step(self, rev) -> dict:
        for step in self.steps[:self.at + 1]:
            if step["rev"] == rev:
                return step
        raise NotFound(f"there is no version {rev} of this project",
                       hint="Read the history for the versions that can still be opened.")

    def entry(self, body: dict) -> dict:
        """The body's measurements, faces and edges: from memory, from .build, or built now."""
        key = (body["id"], body["rev"])
        made = self._entries.get(key)
        if made is None:
            try:
                made = self._entries[key] = _read(self._built(*key, "entry.json"))
            except (OSError, ValueError):
                made = self._build(body)[1]
        return self._with_script(body, made)

    @staticmethod
    def _with_script(body: dict, made: dict) -> dict:
        entry = {"id": body["id"], "rev": body["rev"], **made}
        found = _script_steps(body)
        if found:
            from . import scripts
            entry["scripts"] = [{**({"step": step["id"], "name": step["name"]} if step else {}), "code": script["code"],
                                 "dimensions": scripts.dimensions(script["code"], script["entry"]),
                                 "features": scripts.features(script["code"], script["entry"])} for step, script in found]
            entry["script"] = entry["scripts"][0]
        return entry

    def mesh(self, body_id: str, rev: int | None = None, quality: str = "fine", preview: str | None = None) -> bytes:
        if quality not in ("draft", "fine"):
            raise InputError(f"mesh quality must be draft or fine, not {quality!r}")
        if preview is not None:
            made = self._previews.get(preview)
            if made is None or made["body"] != body_id:
                raise NotFound("that preview is gone", hint="Ask for a new preview.")
            return _drawn(made["shape"], quality, made["entry"])
        path = self._built(body_id, rev, f"{quality}.mesh")
        try:
            with open(path, "rb") as f:
                return f.read()
        except OSError:
            pass
        body = self._body_at(body_id, rev)
        with self.at_work(f"Getting {body['name']} on the screen", "screen"):
            data = _drawn(self.shape(body), quality, self.entry(body))
        _write_bytes(path, data)
        return data

    def _body_at(self, body_id: str, rev) -> dict:
        """The body as it was when it had this rev, wherever in the history that is."""
        with self.lock:
            for state in itertools.chain([self.bodies], map(self._state, reversed(self.steps))):
                for body in state:
                    if body["id"] == body_id and body["rev"] == rev:
                        return body
        raise NotFound(f"there is no body {body_id!r} at rev {rev}", hint="Read the document again.")

    # -- building -------------------------------------------------------------
    def _built(self, body_id: str, rev, name: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_]{1,40}", str(body_id)) or not isinstance(rev, int):
            raise NotFound(f"there is no body {body_id!r} at rev {rev}", hint="Read the document again.")
        return self.path(".build", f"{body_id}-{rev}", name)

    def shape(self, body: dict):
        """The exact shape of a body, in its own frame."""
        key = (body["id"], body["rev"])
        with self.lock:
            if key in self._shapes:
                self._shapes.move_to_end(key)
                return self._shapes[key]
        try:
            with open(self._built(*key, "exact.npz"), "rb") as f:
                shape = net.unpacked(f.read())
            self._keep(key, shape)
            return shape
        except OSError:
            pass
        kernel.wait()
        try:
            with open(self._built(*key, "exact.brep"), "rb") as f:
                shape = worker.read_brep(f.read())
        except OSError:
            return self._build(body)[0]
        self._keep(key, shape)
        return shape

    def _keep(self, key, shape) -> None:
        with self.lock:
            self._shapes[key] = shape
            while len(self._shapes) > SHAPES_CAP or len(self._shapes) > 1 and sum(
                    one.weight for one in self._shapes.values() if isinstance(one, net.Net)) > NETS_CAP:
                self._shapes.popitem(last=False)

    def _build(self, body: dict) -> tuple:
        """Build a body at its rev and save what came out."""
        shape, entry = self._make(body, self._cache(body["id"]))
        self._put(body, shape, entry)
        return shape, entry

    def _put(self, body: dict, shape, entry: dict) -> None:
        key = (body["id"], body["rev"])
        self._keep(key, shape)
        self._entries[key] = entry
        if isinstance(shape, net.Net):
            _write_bytes(self._built(*key, "exact.npz"), net.packed(shape))
        else:
            _write_bytes(self._built(*key, "exact.brep"), worker.write_brep(shape))
        _write(self._built(*key, "entry.json"), json.dumps(entry))

    def _cache(self, body_id: str) -> dict:
        """The replay cache of one body (scene.evaluate): only what follows the changed feature is built."""
        cache = scene._CACHE_REGISTRY.setdefault((paths.DATA_ROOT, f"{self.name}/{body_id}"), {})
        if len(cache) > scene._CACHE_MAX_ENTRIES:
            cache.clear()
        return cache

    def _make(self, body: dict, cache) -> tuple:
        """(exact shape, entry) of a body as it stands. The one place a body is built."""
        with self.at_work(f"Building {body['name']}", preview=isinstance(cache, ChainMap)):
            if body["kind"] == "script":
                shape = script_step.run(body["code"], body["entry"], self.path(body["script"]), _strange(body))
                features = []
            else:
                features = [self._as_feature(feature) for feature in _active(body)]
                for script in script_step.within(features):
                    script_step.shape(script)       # before the kernel is taken: it can be long
                worker.warm()       # the first bevel then does not wait for it
                with bodies.KERNEL:
                    ops.take_degraded_notice()      # one left by a build that failed is not about this body
                    shape = net_steps.evaluate(features, cache) if features else None
                if isinstance(shape, net.Net):
                    return shape, net.describe(shape)
                if shape is None or not worker.count_solids(shape):
                    raise OpError(f"{body['name']} would have nothing in it",
                                  hint="Keep at least one shape that adds material, or delete the body.")
            entry = bodies.describe(shape)
            if not isinstance(cache, ChainMap):
                from . import follow
                with bodies.KERNEL:
                    made = follow.rounds(features, cache)
                if made:
                    entry["by"] = made
            degraded = ops.take_degraded_notice() or mesh_import.simplified(features)
            if degraded:
                entry["degraded"] = degraded
            return shape, entry

    @contextlib.contextmanager
    def at_work(self, words: str | None = None, job: str = "build", preview: bool = False):
        """Long work: the windows hear what it is at, and can stop it. Inside of such work this only says what comes now."""
        with contextlib.ExitStack() as held:
            if not stop.busy():
                work = stop.Work(held.enter_context(events.progress(job, words or "Working", after=SLOW_S)))
                with self._numbers:
                    self._works[work] = preview
                held.callback(self._over, work)
                held.enter_context(work)
            if words:
                held.enter_context(stop.part(words))
            yield

    def _over(self, work) -> None:
        with self._numbers:
            del self._works[work]

    def stop(self, previews_only: bool = False) -> int:
        """End what is being built, between two of its steps. Nothing of it is saved."""
        with self._numbers:
            works = [work for work, preview in self._works.items() if preview or not previews_only]
        for work in works:
            work.overtaken = previews_only
            work.stop()
        return len(works)

    def _as_feature(self, stored: dict):
        """A stored feature as scene.py replays it. File names are kept relative to the project."""
        given = {key: value for key, value in stored.items() if key not in ("suppressed", "lost")}
        given["shrink"] = bool(stored.get("shrink"))
        given["params"] = _map_sources(given.get("params") or {}, self._from_project)
        given["transform"] = given.get("transform") or {}
        given["mode"] = given.get("mode") or "add"
        return scene.feature_from_dict(given)

    def _from_project(self, source: str) -> str:
        return f"projects/{self.name}/{source}" if source.startswith(("imports/", ".build/", "source/", "makers/")) else source

    def _clear_old_builds(self) -> None:
        folder = self.path(".build")
        try:
            found = [entry for entry in os.scandir(folder) if entry.is_dir()]
        except FileNotFoundError:
            return
        sizes = {entry.path: sum(os.path.getsize(file.path) for file in os.scandir(entry.path)) for entry in found}
        room = sum(sizes.values())
        if len(found) <= BUILDS_CAP and room <= BUILDS_BYTES:
            return
        current = {f"{body['id']}-{body['rev']}" for body in self.bodies}
        found = sorted((entry for entry in found if entry.name not in current), key=lambda entry: entry.stat().st_mtime)
        left = len(found)
        for entry in found:
            if left <= BUILDS_CAP // 2 and room <= BUILDS_BYTES // 2:
                break
            shutil.rmtree(entry.path, ignore_errors=True)
            left, room = left - 1, room - sizes[entry.path]
        self._entries = {key: value for key, value in self._entries.items() if f"{key[0]}-{key[1]}" in current}

    # -- changing -------------------------------------------------------------
    def op(self, op: str, body: str | None = None, args: dict | None = None, *, actor: str = "person",
           label: str | None = None, base_rev: int | None = None, preview: bool = False) -> dict:
        """One change, one undo step. Refused changes raise an OpError and leave everything as it was."""
        args = {} if args is None else args
        self._check_op(op, args)
        if actor not in ("person", "agent"):
            raise InputError(f"actor must be person or agent, not {actor!r}")
        if preview:
            return self._preview(op, body, args, actor, label, base_rev)
        self.stop(previews_only=True)        # what is only looked at does not keep a change waiting
        with self.turn(), self.at_work():
            if base_rev is not None and base_rev < self.rev:
                raise Conflict(self.rev)
            if op in ("undo", "redo", "goto"):
                return self._travel(op, args, actor)
            change = _Change(self)
            text = change.apply(op, body, args)
            return self._commit(change, actor, label or text)

    @staticmethod
    def _check_op(op, args) -> None:
        if op not in OPS:
            raise InputError(f"there is no operation {op!r}", hint=f"Use one of: {', '.join(OPS)}.")
        if not isinstance(args, dict):
            raise InputError(f"args must be an object, not {args!r}")
        catalogue.check_keys(args, OPS[op], op)

    def _commit(self, change: "_Change", actor: str, label: str) -> dict:
        rev = self.rev + 1
        for body, shape, entry in change.build(rev):    # raises when a body cannot be made; nothing is saved yet
            self._put(body, shape, entry)
        changed, removed = _difference(self.bodies, change.bodies)
        step = {"rev": rev, "actor": actor, "label": label, "at": time.time(), "bodies": changed + removed,
                "state": copy.deepcopy(change.bodies)}
        with self.lock:
            kept = (self.steps[:self.at + 1] + [step])[-HISTORY_CAP:]
            return self._become(change.bodies, rev, kept, len(kept) - 1, change.next, (changed, removed, actor, label))

    def _become(self, state: list, rev: int, steps: list, at: int, following: dict, news: tuple) -> dict:
        """Take the new state, on disk and here, tell the listeners, and answer. All of it or none."""
        old = self.bodies, self.rev, self.steps, self.at, self.next
        self.bodies, self.rev, self.steps, self.at, self.next = state, rev, steps, at, dict(following)
        try:
            self._save()
        except BaseException:
            self.bodies, self.rev, self.steps, self.at, self.next = old
            raise
        self._publish(*news)
        return self._reply(self.bodies, *news)

    def _travel(self, op: str, args: dict, actor: str) -> dict:
        if op == "goto":
            to = self.steps.index(self._step(args.get("rev")))
        else:
            to = self.at + (1 if op == "redo" else -1)
            if not 0 <= to < len(self.steps):
                raise InputError(f"there is nothing to {op}")
        label = {"undo": f"Undid: {self.steps[self.at]['label']}", "redo": f"Redid: {self.steps[to]['label']}",
                 "goto": f"Went back to: {self.steps[to]['label']}"}[op]
        state = self._state(self.steps[to])
        for body in state:
            self.entry(body)       # built before anything is saved, should .build have been cleared
        with self.lock:
            rev = self.rev + 1
            steps = [{**step, "rev": rev} if number == to else step for number, step in enumerate(self.steps)]
            return self._become(state, rev, steps, to, self.next, (*_difference(self.bodies, state), actor, label))

    def _publish(self, changed: list, removed: list, actor: str, label: str) -> None:
        events.publish(self.name, "change", {"rev": self.rev, "actor": actor, "label": label,
                                             "changed": changed, "removed": removed})

    def _reply(self, state: list, changed: list, removed: list, actor: str, label: str, previews: dict | None = None) -> dict:
        previews = previews or {}
        return {"ok": True, "rev": self.rev, "changed": changed, "removed": removed,
                "bodies": [previews.get(body["id"]) or self.entry(body) for body in state if body["id"] in changed],
                "step": {"rev": self.rev, "actor": actor, "label": label},
                "doc": self.as_json(state, self.rev), **self._ways()}

    def _preview(self, op, body, args, actor, label, base_rev) -> dict:
        """Build a change and save nothing. While the hand moves, previews come faster than they build;
        one that has been overtaken while it waited gives up its turn."""
        if op in ("undo", "redo", "goto", "restore"):
            raise InputError(f"{op} has no preview")
        with self._numbers:
            self._wanted_preview += 1
            number = self._wanted_preview
        with self.previewing:
            if number != self._wanted_preview:
                raise Superseded("a newer preview took its place")
            with self.lock:
                if base_rev is not None and base_rev < self.rev:
                    raise Conflict(self.rev)
                rev, change = self.rev, _Change(self, preview=True)
            try:
                with self.at_work(preview=True):
                    text = change.apply(op, body, args)
                    built = list(change.build(rev))
            except stop.Overtaken:
                raise Superseded("a change took its place") from None
            entries = {}
            for made, shape, entry in built:
                token = f"p{number}{made['id']}"
                self._previews[token] = {"body": made["id"], "shape": shape, "entry": entry}
                entries[made["id"]] = {**self._with_script(made, entry), "preview": token}
            while len(self._previews) > PREVIEWS_CAP + len(entries):
                self._previews.popitem(last=False)
            changed, removed = _difference(self.bodies, change.bodies)
            # A size dragged back to what it was is still a body the caller waits for.
            changed = [made["id"] for made in change.bodies if made["id"] in changed or made["id"] in entries]
            return self._reply(change.bodies, changed, removed, actor, label or text, entries)

    # -- the older routes -------------------------------------------------------
    def as_features(self) -> list[dict]:
        """The document as one version 1 feature list, for the drawing, printing and download routes
        that read a project that way. Each body is a group standing where the document has it."""
        out, state = [], [body for body in self.bodies if body["kind"] != "mesh"]
        for body in state:
            children = [{**feature, "params": _map_sources(feature["params"], self._from_project)}
                        for feature in self.exact_features(body)]
            for child in children:
                child.pop("suppressed", None)
                child.pop("lost", None)
            if len(state) == 1 and body["transform"] == STILL:
                return children
            out.append({"id": body["id"], "type": "group", "name": body["name"], "params": {"_children": children},
                        "transform": _placement(body["transform"]), "mode": "add"})
        return out

    def step_file(self) -> str | None:
        """The whole document as one STEP file, for the routes that read a project's STEP. Written when
        it is asked for; every change removes it."""
        path, state = self.path("STEP", f"{self.name}.step"), [body for body in self.bodies if body["kind"] != "mesh"]
        if not state:
            return None
        if self.version == 2 and not _is_export(self.folder, self.name):
            self._clear_step()
        if not os.path.exists(path):
            whole = bodies.together([bodies.place(self.shape(body), body["transform"]) for body in state])
            waiting = f"{path}.{threading.get_ident()}.step"
            geometry.write_shape(whole, waiting)
            os.replace(waiting, path)
            _write(self.path(".build", "step.json"), json.dumps(_stamp_of(path)))
        return path

    def exact_features(self, body: dict) -> list[dict]:
        """The features of a body. A script's part goes in as the exact file it built."""
        if body["kind"] != "script":
            return [copy.deepcopy(feature) for feature in _active(body)]
        path = self._built(body["id"], body["rev"], "exact.step")
        if not os.path.exists(path):
            geometry.write_shape(self.shape(body), path)
        return [_feature("exact_1", "import", {"source": os.path.relpath(path, self.folder).replace(os.sep, "/")})]


# -- one change ---------------------------------------------------------------

class _Change:
    """A copy of the bodies that an op works on. Nothing of it is kept unless the op succeeds."""

    def __init__(self, document: Document, preview: bool = False):
        self.document = document
        self.bodies = copy.deepcopy(document.bodies)
        self.next = dict(document.next)
        self.preview = preview
        self.dirty: list[str] = []        # bodies whose geometry has to be built, in order
        self.caches: dict[str, ChainMap] = {}
        self.made: dict[str, tuple] = {}  # body id -> (shape, entry) for one that is already built

    # -- finding things
    def body(self, body_id) -> dict:
        for body in self.bodies:
            if body["id"] == body_id:
                return body
        if body_id is None:
            raise InputError("this needs a body", hint="Give body with an id from the document.")
        raise NotFound(f"there is no body {body_id!r}",
                       hint=f"The bodies are {', '.join(b['id'] for b in self.bodies) or 'none yet'}.")

    def open_body(self, body_id) -> dict:
        body = self.body(body_id)
        if body["locked"]:
            raise InputError(f"{body['name']} is locked", hint="Unlock it first.")
        return body

    def feature(self, body: dict, feature_id) -> dict:
        for feature in body["features"]:
            if feature["id"] == feature_id:
                return feature
        raise NotFound(f"{body['name']} has no step {feature_id!r}",
                       hint=f"Its steps are {', '.join(f['id'] for f in body['features'])}.")

    def feature_id(self, kind: str) -> str:
        number = self.next["feature"]
        self.next["feature"] += 1
        return f"{kind}_{number:03d}"

    def touch(self, body: dict) -> None:
        if body["id"] not in self.dirty:
            self.dirty.append(body["id"])
        self.made.pop(body["id"], None)
        if "features" in body:            # a body is a mesh for as long as one of its steps is
            body["kind"] = "mesh" if net_steps.has_mesh(body["features"]) else "features"

    # -- building
    def build(self, rev: int) -> list[tuple]:
        out = []
        for body_id in self.dirty:
            body = next((b for b in self.bodies if b["id"] == body_id), None)
            if body is None:
                continue          # deleted later in the same batch
            shape, entry = self.made.get(body_id) or self.document._make(body, self.cache(body_id))
            body["rev"] = rev
            out.append((body, shape, entry))
        return out

    def cache(self, body_id: str):
        if not self.preview:
            return self.document._cache(body_id)
        # What a preview builds is thrown away with it, or a minute of dragging would fill the cache.
        return self.caches.setdefault(body_id, ChainMap({}, self.document._cache(body_id)))

    # -- the ops
    def apply(self, op: str, body_id: str | None, args: dict) -> str:
        """Make the change on the copy. Returns the words for it in the history."""
        return getattr(self, op.replace(".", "_"))(body_id, args)

    def batch(self, _body, args: dict) -> str:
        listed = args.get("ops")
        if not isinstance(listed, list) or not listed:
            raise InputError("batch needs ops: a list of at least one {op, body, args}")
        words = []
        for number, one in enumerate(listed, 1):
            if not isinstance(one, dict):
                raise InputError(f"operation {number} of the batch must be an object, not {one!r}")
            catalogue.check_keys(one, ("op", "body", "args"), f"operation {number} of the batch")
            if one.get("op") in ("undo", "redo", "goto", "restore", "batch"):
                raise InputError(f"{one['op']} cannot be part of a batch")
            given = one.get("args") or {}
            self.document._check_op(one.get("op"), given)
            words.append(self.apply(one["op"], one.get("body"), given))
        return words[0] if len(words) == 1 else f"{len(words)} changes"

    def restore(self, _body, args: dict) -> str:
        """An earlier version again, as a new step: what came after it stays in the history."""
        step = self.document._step(args.get("rev"))
        self.bodies = self.document._state(step)
        if self.bodies == self.document.bodies:
            raise InputError(f"the project is as it was in version {step['rev']} already")
        for body in self.bodies:
            self.document.entry(body)       # built before anything is saved, should .build have been cleared
        return f"Went back to version {step['rev']}"

    def body_add(self, _body, args: dict) -> str:
        given = [key for key in ("feature", "script", "source") if args.get(key) is not None]
        if len(given) != 1:
            raise InputError("body.add needs one of feature, script or source" if not given else
                             f"body.add was given {' and '.join(given)}", hint="Give exactly one of them.")
        number = self.next["body"]
        self.next["body"] += 1
        body = {"id": f"b{number}", "rev": 0, "name": None, "color": COLORS[(number - 1) % len(COLORS)],
                "visible": True, "locked": False, "transform": copy.deepcopy(STILL)}
        if given == ["feature"]:
            feature = args["feature"]
            if not isinstance(feature, dict):
                raise InputError(f"feature must be an object, not {feature!r}")
            catalogue.check_keys(feature, ("type", "params", "mode", "transform", "name"), "feature")
            if feature.get("type") in catalogue.MODIFIERS or feature.get("mode") in ("cut", "intersect") \
                    or feature.get("type") == "hole":
                raise InputError("a body starts with a shape that adds material", hint="Add a box, cylinder or sketch first.")
            made = self.new_feature(body, feature)
            body.update(kind="features", features=[made])
            what = feature["type"].replace("_", " ")
        elif given == ["script"]:
            if args.get("maker") is not None:
                body["maker"] = _maker(args["maker"])
            body.update(self.script_fields(args["script"], args.get("entry"), args.get("name"), stranger="maker" in body))
            what = body["entry"].replace("_", " ") if body["entry"] != "gen_step" else "part"
        else:
            given_file = self.document_source(args["source"])
            if given_file["source"].endswith(net.ENDING):
                body.update(kind="mesh", features=[_feature(self.feature_id("mesh"), "mesh", given_file)])
            else:
                body.update(kind="import", **given_file)
            if args.get("from") is not None:
                if not isinstance(args["from"], str) or not re.fullmatch(r"[\w-]{1,100}", args["from"]):
                    raise InputError("from must be the id of a model in My Things")
                body["from"] = args["from"]
            what = _library_name(args["source"]) or os.path.splitext(os.path.basename(args["source"]))[0]
        body["name"] = f"{what[:1].upper()}{what[1:]}"
        self.set_common(body, {key: args[key] for key in ("name", "color", "transform", "hole") if args.get(key) is not None})
        self.bodies.append(body)
        self.touch(body)
        if given == ["feature"] and args.get("name") is None:
            return _added(body["features"][0]) or f"Added {body['name']}"
        return f"Added {body['name']}"

    def script_fields(self, code, entry, name, *, stranger: bool = False) -> dict:
        if not isinstance(code, str) or not code.strip():
            raise InputError("script must be the text of a Python script")
        from . import scripts
        entry = scripts.find_entry(code, entry)
        stem = re.sub(r"[^A-Za-z0-9_]+", "_", name if isinstance(name, str) and name else entry).strip("_").lower() or "part"
        taken = {script["script"] for state in (self.bodies, *map(self.document._state, self.document.steps))
                 for body in state for script in scripts_of(body)}
        # Beside the others it could be imported by one of the person's own scripts, and would then not run apart.
        folder = "makers" if stranger else "source"
        path, number = f"{folder}/{stem}.py", 2
        while path in taken:
            path, number = f"{folder}/{stem}_{number}.py", number + 1
        return {"kind": "script", "script": path, "entry": entry, "code": code}

    def document_source(self, source) -> dict:
        if not isinstance(source, str):
            raise InputError(f"source must be the name of a file in the project, not {source!r}")
        if source.startswith("library/"):
            source = _from_library(self.document, source)
        elif source.startswith("STEP/"):
            source = _from_step_folder(self.document, source)
        path = os.path.realpath(self.document.path(source))
        if not path.startswith(os.path.realpath(self.document.path("imports")) + os.sep) or not os.path.isfile(path):
            raise InputError(f"there is no file {source!r} in this project",
                             hint="Bring it in with /forma/document/import, or name one under imports/ or library/.")
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        return {"source": os.path.relpath(path, os.path.realpath(self.document.folder)).replace(os.sep, "/"), "hash": digest}

    def set_common(self, body: dict, args: dict) -> None:
        for key, value in args.items():
            if key == "transform":
                body["transform"] = {**body["transform"], **_body_transform(value)}
            elif key in ("visible", "locked"):
                if not isinstance(value, bool):
                    raise InputError(f"{key} must be true or false, not {value!r}")
                body[key] = value
            elif key == "hole":             # it is there to be cut out of others, and is no part of what is made
                if not isinstance(value, bool):
                    raise InputError(f"hole must be true or false, not {value!r}")
                body.pop("hole", None)
                if value:
                    body["hole"] = True
            elif key == "color":
                if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                    raise InputError(f"color must be like #d41820, not {value!r}")
                body[key] = value.lower()
            elif key == "notes":            # words and lines on its sides, never a part of its shape
                body.pop("notes", None)
                if notes := _notes(value):
                    body["notes"] = notes
            elif key == "group":            # bodies with the same word here are picked and moved together
                if value is None:
                    body.pop("group", None)
                elif isinstance(value, str) and 0 < len(value.strip()) <= 60:
                    body["group"] = value.strip()
                else:
                    raise InputError("a group's name must be 1 to 60 characters, or null to take the body out of it")
            elif key == "name":
                if not isinstance(value, str) or not value.strip() or len(value.strip()) > 80:
                    raise InputError("a body's name must be 1 to 80 characters")
                body[key] = value.strip()

    def body_update(self, body_id, args: dict) -> str:
        if not args:
            raise InputError("body.update was given nothing to change",
                             hint=f"Give one of {', '.join(OPS['body.update'])}.")
        body = self.body(body_id)
        if body["locked"] and args.get("locked") is not False and {"transform", "rollback"} & set(args):
            self.open_body(body_id)
        noted = len(body.get("notes") or [])
        self.set_common(body, {key: value for key, value in args.items() if key != "rollback"})
        noted = len(body.get("notes") or []) - noted
        if "rollback" in args:
            if "features" not in body:
                raise InputError(f"{body['name']} has no steps to go back in")
            if args["rollback"] is None:
                body.pop("rollback", None)
            else:
                body["rollback"] = self.feature(body, args["rollback"])["id"]
            self.touch(body)
        for key, words in (("name", f"Renamed to {body['name']}"), ("transform", f"Moved {body['name']}"),
                           ("rollback", f"Rolled back {body['name']}" if args.get("rollback") else f"Showed all of {body['name']}"),
                           ("visible", f"{'Showed' if body['visible'] else 'Hid'} {body['name']}"),
                           ("locked", f"{'Locked' if body['locked'] else 'Unlocked'} {body['name']}"),
                           ("hole", f"Made {body['name']} {'a hole' if body.get('hole') else 'solid'}"),
                           ("notes", f"{'Wrote a note on' if noted > 0 else 'Took a note off' if noted < 0 else 'Changed a note on'} {body['name']}"),
                           ("group", f"Put {body['name']} in {body['group']}" if body.get("group") else f"Took {body['name']} out of its group")):
            if key in args:
                return words
        return f"Changed {body['name']}"

    def body_delete(self, body_id, _args) -> str:
        body = self.open_body(body_id)
        self.bodies.remove(body)
        return f"Deleted {body['name']}"

    def twin_of(self, body: dict, name: str, after: dict) -> dict:
        """A body of its own with the same steps or script, behind `after` in the list."""
        twin = copy.deepcopy(body)
        twin.update(id=f"b{self.next['body']}", name=name, locked=False)
        if after is body:
            twin.pop("group", None)
        self.next["body"] += 1
        if body["kind"] == "script":
            twin.update(self.script_fields(body["code"], body["entry"], name, stranger=_strange(body)))
        self.own_scripts(twin)
        self.bodies.insert(self.bodies.index(after) + 1, twin)
        return twin

    def body_duplicate(self, body_id, _args) -> str:
        body = self.body(body_id)
        twin = self.twin_of(body, self.free_name(body["name"]), body)
        built = self.made.get(body_id) if body_id in self.dirty else \
            (self.document.shape(body), {**self.document.entry(body)})
        self.touch(twin)
        if built:
            made = {key: value for key, value in built[1].items() if key not in ("id", "rev", "script")}
            self.made[twin["id"]] = (built[0], made)
        return f"Copied {body['name']}"

    def body_paste(self, _body, args: dict) -> str:
        """Bodies of this project or of another, as they were when they were copied: a note of which ones is enough."""
        listed = args.get("bodies")
        if not isinstance(listed, list) or not listed:
            raise InputError("body.paste needs bodies: a list of at least one {id, rev}")
        groups = {}
        old = self.document if args.get("from") in (None, self.document.name) else open_document(args["from"])
        for number, one in enumerate(listed, 1):
            if not isinstance(one, dict):
                raise InputError(f"body {number} must be an object with id and rev, not {one!r}")
            catalogue.check_keys(one, ("id", "rev", "transform"), f"body {number}")
            try:
                body = copy.deepcopy(old._body_at(one.get("id"), one.get("rev")))
            except NotFound:
                raise NotFound("what was copied is no longer there", hint="Copy it again.") from None
            words = f"Pasted {body['name']}" if len(listed) == 1 else f"Pasted {len(listed)} bodies"
            body.update(visible=True, locked=False, name=self.free_name(body["name"]))
            if body.get("group"):           # copies that were together stay together, apart from the first ones
                taken = {one.get("group") for one in self.bodies} - set(groups.values())
                body["group"] = groups.setdefault(body["group"], next(name for name in itertools.chain(
                    [body["group"]], (f"{body['group'][:54]} {number}" for number in itertools.count(2))) if name not in taken))
            self.set_common(body, {key: one[key] for key in ("transform",) if one.get(key) is not None})
            self.bring(old, body)
        return words

    def bring(self, old: Document, body: dict) -> None:
        """Put a copy of a body of `old` in here, under an id of its own, with its files and its shape."""
        built = old.shape(body), {key: value for key, value in old.entry(body).items() if key not in ("id", "rev", "script")}
        body["id"] = f"b{self.next['body']}"
        self.next["body"] += 1
        if old is not self.document:
            _bring_files(self.document, old, body)
        if body["kind"] == "script":
            body.update(self.script_fields(body["code"], body["entry"], body["name"], stranger=_strange(body)))
        self.own_scripts(body)
        for feature in body.get("features", []):
            number = re.search(r"_(\d+)$", feature["id"])
            self.next["feature"] = max(self.next["feature"], int(number[1]) + 1 if number else 0)
        self.bodies.append(body)
        self.touch(body)
        self.made[body["id"]] = built

    def free_name(self, name: str) -> str:
        """The name itself when no body has it, or else that of its next copy."""
        taken, bare, number = {body["name"] for body in self.bodies}, re.sub(r" copy( \d+)?$", "", name)[:70], 1
        while name in taken:
            name, number = f"{bare} copy" + (f" {number}" if number > 1 else ""), number + 1
        return name

    def body_combine(self, body_id, args: dict) -> str:
        """The other bodies go into this one as groups with their own steps still in them."""
        body, mode = self.open_body(body_id), catalogue.check_mode(args.get("mode") or "add")
        others = args.get("with")
        if not isinstance(others, list) or not others:
            raise InputError("body.combine needs with: a list of the bodies to combine into this one")
        if not isinstance(args.get("keep", False), (bool, type(None))):
            raise InputError(f"keep must be true or false, not {args['keep']!r}")
        if len(set(map(str, others))) != len(others) or body_id in others:
            raise InputError("a body cannot be combined with itself", hint="Pick a second body.")
        self.as_drawn(body)
        for other_id in others:
            other = self.body(other_id) if args.get("keep") else self.open_body(other_id)
            children = self.steps_of(other)
            for child in children:
                child["id"] = self.feature_id(child["type"])
            was = {"_color": other["color"], **({"_hole": True} if other.get("hole") else {})}      # for body.apart
            group = _feature(self.feature_id("group"), "group", {"_children": children, **was}, mode=mode,
                             transform=_relative(body["transform"], other["transform"]), name=other["name"])
            if args.get("keep"):
                self.own_scripts({"features": [group]})
            self.insert(body, group)
            if not args.get("keep"):       # its notes come along, and know which step to leave with
                body["notes"] = [*(body.get("notes") or []), *({**note, "with": group["id"]} for note in _carried(other.get("notes"), other["transform"], body["transform"]))]
                if not body["notes"]:
                    body.pop("notes")
            if other.get("from"):          # part of it is somebody's model now, and My Things has to know which
                body.setdefault("from", other["from"])
            if other.get("maker"):
                body.setdefault("maker", other["maker"])
            if not args.get("keep"):
                self.bodies.remove(other)
        self.touch(body)
        return f"{ {'add': 'Joined', 'cut': 'Cut', 'intersect': 'Kept the overlap of'}[mode] } {body['name']}"

    def body_apart(self, body_id, args: dict) -> str:
        """What was combined into these bodies comes out again, each where it stands. One hole that went through several comes out once."""
        others = args.get("with") or []
        if not isinstance(others, list):
            raise InputError("with must be a list of bodies")
        out, seen, frames = [], set(), [self.open_body(one) for one in dict.fromkeys([body_id, *others])]
        for frame in frames:
            for group in [step for step in (frame.get("features") or [])[1:] if step["type"] == "group"]:
                steps, params = group["params"]["_children"], group["params"]
                place = _placed(frame["transform"], group.get("transform") or {})
                looks = json.dumps([group.get("name"), _nameless(steps), [round(value, 4) for value in place["pos"] + place["rot"]]], sort_keys=True)
                frame["features"].remove(group)
                if frame.get("rollback") == group["id"]:
                    frame.pop("rollback")
                gone = [{key: value for key, value in note.items() if key != "with"} for note in frame.get("notes") or [] if note.get("with") == group["id"]]
                if gone:
                    frame["notes"] = [note for note in frame["notes"] if note.get("with") != group["id"]]
                    if not frame["notes"]:
                        frame.pop("notes")
                if looks in seen:
                    continue
                seen.add(looks)
                number = self.next["body"]
                self.next["body"] += 1
                one = {"id": f"b{number}", "rev": 0, "name": group.get("name") or "Part", "color": params.get("_color") or COLORS[(number - 1) % len(COLORS)],
                       "visible": True, "locked": False, "transform": place, "kind": "mesh" if any(step["type"] == "mesh" for step in steps) else "features", "features": steps}
                if params.get("_hole"):
                    one["hole"] = True
                if gone:
                    one["notes"] = _carried(gone, frame["transform"], place)
                self.bodies.append(one)
                self.touch(one)
                out.append(one)
        if not out:
            raise InputError(f"nothing was combined into {frames[0]['name']}")
        said = ""
        for frame in frames:
            self.touch(frame)
            said = self.settle(frame) or said
        return f"Took {out[0]['name'] if len(out) == 1 else f'{len(out)} parts'} out of {frames[0]['name'] if len(frames) == 1 else f'{len(frames)} bodies'}{said}"

    def body_split(self, body_id, args: dict) -> str:
        """The body in pieces, each with all its steps and a cut of its own, and with holes for loose pins."""
        from . import split
        body = self.open_body(body_id)
        name, shape = body["name"], self.shape_of(body)
        if isinstance(shape, net.Net):
            net.solid(shape)               # an open one says what to do about it
        with bodies.KERNEL:
            turn, at = split.levels(shape, args)
            tries = split.pin_sizes(args.get("pins"))
            stop.say(f"Cutting {name}")
            pieces = split.cut(shape, turn, at)
            if tries:
                stop.say("Placing the pegs" if tries is split.PEGS else "Placing the pins")
            holes, places = [[] for _ in pieces], []
            for number, level in enumerate(at):
                found, depth, sizes = split.lined_up(pieces, shape, turn, at, number, tries)
                places += [(place, depth, sizes) for place in found]
                for piece, way in ((number, turn[:, 2]), (number + 1, -turn[:, 2])):
                    holes[piece] += [{"type": "hole", "params": {"kind": "plain", "diameter": sizes["diameter"] + 2 * sizes["gap"], "depth": depth},
                                      "transform": {"pos": _round(place), "rot": split.turn_to(way)}} for place in found]
        self.as_drawn(body)
        bare = re.sub(r", piece \d+$", "", name)[:60]
        if name == bare:
            body["name"] = self.next_name(f"{bare}, piece")
        parts = [body]
        for _ in pieces[1:]:
            parts.append(self.twin_of(body, self.next_name(f"{bare}, piece"), parts[-1]))
        for number, part in enumerate(parts):
            cuts = [{"type": "trim", "params": {"origin": _round(turn[:, 2] * at[place]), "normal": _round(turn[:, 2] * way)}}
                    for place, way in ((number - 1, 1), (number, -1)) if 0 <= place < len(at)]
            self.with_steps(part, shape, [*cuts, *holes[number]])
            if part.get("notes"):          # each stays with the piece that it is on
                part["notes"] = [note for note in part["notes"] if sum(sum(float(a) * b for a, b in zip(turn[:, 2], note["points"][0])) > level for level in at) == number]
                if not part["notes"]:
                    part.pop("notes")
        last = parts[-1]
        for place, depth, sizes in places:
            last = self.add_pin(body, last, bare, {"pos": _round(place), "rot": split.turn_to(turn[:, 2])}, sizes["diameter"], 2 * depth - split.GAP_MM)
        word = "peg" if tries is split.PEGS else "pin"
        pins = f", with {len(places)} {word}{'s' * (len(places) > 1)}" if places else f", no room for {word}s" if tries else ""
        return f"Split {name} into {len(pieces)} pieces{pins}"

    def with_steps(self, body: dict, shape, steps: list[dict]) -> None:
        """More steps on a body, one after the other. `shape` is the body as it is."""
        if body["kind"] != "mesh":
            scene.begin_with(self.cache(body["id"]), [self.document._as_feature(feature) for feature in _active(body)], shape)
        for step in steps:
            self.insert(body, self.new_feature(body, step, _active(body)))
        self.touch(body)

    def next_name(self, bare: str) -> str:
        """"Plate, piece 3" when there are two."""
        taken, number = {body["name"] for body in self.bodies}, 1
        while f"{bare} {number}" in taken:
            number += 1
        return f"{bare} {number}"

    def add_pin(self, body: dict, last: dict, bare: str, place: dict, diameter: float, length: float) -> dict:
        """A pin where it will sit, as a body of its own, with its ends bevelled so that it finds the hole."""
        number = self.next["body"]
        self.next["body"] += 1
        pin = {"id": f"b{number}", "rev": 0, "name": self.next_name(f"{bare}, pin"), "color": "#9aa3af",
               "visible": True, "locked": False, "transform": copy.deepcopy(body["transform"]), "kind": "features", "features": []}
        self.insert(pin, self.new_feature(pin, {"type": "cylinder", "params": {"radius": diameter / 2, "height": length}, "transform": place}))
        with bodies.KERNEL:
            made = scene.evaluate([self.document._as_feature(feature) for feature in pin["features"]], self.cache(pin["id"]))
            ends = [{"selector": f"e{edge.ordinal}"} for edge in geometry.enumerate_edges(made) if edge.curve_type == "circle"]
        self.insert(pin, self.new_feature(pin, {"type": "chamfer", "params": {"size": round(min(0.5, diameter / 8), 2)}, "target": {"edges": ends}}, pin["features"]))
        self.bodies.insert(self.bodies.index(last) + 1, pin)
        self.touch(pin)
        return pin

    def shape_of(self, body: dict):
        """The exact shape of a body as it stands in this change."""
        if body["id"] in self.dirty:
            return (self.made.get(body["id"]) or self.document._make(body, None))[0]
        return self.document.shape(body)

    def steps_of(self, body: dict) -> list[dict]:
        """A body's features, to put inside another. A script goes in as it is, with its sizes."""
        if body["kind"] != "script":
            return [copy.deepcopy(feature) for feature in _active(body)]
        step = _feature("script", "script", {**{key: body[key] for key in ("code", "entry", "script")}, **({"apart": True} if _strange(body) else {})}, name=body["name"])
        script_step.keep(self.document._as_feature(step).params, self.shape_of(body))
        return [step]

    def own_scripts(self, body: dict) -> None:
        """Files of their own for the scripts among the steps of a copy."""
        for script in script_step.within(body.get("features") or []):
            stem = os.path.splitext(os.path.basename(script["script"]))[0]
            script["script"] = self.script_fields(script["code"], script["entry"], stem, stranger=bool(script.get("apart")))["script"]

    def as_drawn(self, body: dict) -> None:
        """Let a file's or a script's part take drawn steps: the file or the script becomes the first one."""
        if "features" in body:
            return
        features = self.steps_of(body)
        features[0].update(id=self.feature_id(features[0]["type"]), **({"name": None} if features[0]["type"] == "script" else {}))
        for key in ("source", "hash", "script", "entry", "code"):
            body.pop(key, None)
        body.update(kind="features", features=features)

    def insert(self, body: dict, feature: dict) -> None:
        """At the end, or after the step the body is rolled back to."""
        if body.get("rollback"):
            at = body["features"].index(self.feature(body, body["rollback"])) + 1
            body["features"].insert(at, feature)
            body["rollback"] = feature["id"]
        else:
            body["features"].append(feature)

    def new_feature(self, body: dict, given: dict, before: list[dict] | None = None) -> dict:
        """A checked feature. `before` is what it is added to; a face or edge is looked up there."""
        kind = given.get("type")
        if body.get("kind") == "mesh":
            net_steps.refuse(kind)
        elif kind in catalogue.MESH_MODIFIERS:
            raise InputError(f"{kind} works on a shape made of triangles, and this one has true faces", hint="Change its sizes, or use Shell.")
        checked = catalogue.feature_input(kind, params=given.get("params"), transform=given.get("transform"),
                                          mode=given.get("mode"), target=given.get("target"))
        if kind in ("group", "joint", "script"):
            raise InputError(f"a {kind} is not added this way", hint="Use body.combine to put one body into another.")
        if kind == "import":
            checked["params"] = {**checked["params"], **self.document_source(checked["params"]["source"])}
        target = checked["target"] and self.named_target(body, kind, checked["target"], before or [])
        return _feature(self.feature_id(kind), kind, checked["params"], mode=checked["mode"] or "add",
                        transform=checked["transform"], target=target, name=_feature_name(given.get("name")))

    def named_target(self, body: dict, kind: str, target: dict, before: list[dict]) -> dict:
        """The face or edges by a name that survives a change underneath them, when there is one. When
        there is none, by where they are: the click still works, and a later rebuild takes the nearest."""
        if body["kind"] == "mesh":
            side = net_steps.flat_side(self.shape_of(body), target)
            return {"fingerprint": {"center": _round(side["center"]), "normal": _round(side["normal"])}}
        if kind == "reshape":
            return target           # corners go by where they are, and follow.py brings them along
        features = [self.document._as_feature(feature) for feature in before]
        if script_step.within(before):       # its next version may have no outermost face of that name: follow.across finds it by where it is
            return self.placed_target(net_steps.evaluate(features, self.cache(body["id"])), kind, target)
        persist = scene._persist_edge_targets if kind in ("fillet", "chamfer") else scene._persist_face_target
        cache = self.cache(body["id"])
        try:
            return persist(features, target, cache)
        except geometry.TopologyReferenceError:
            return self.placed_target(scene._evaluate_impl(features, cache), kind, target)

    @staticmethod
    def placed_target(shape, kind: str, target: dict) -> dict:
        """The face or edges by where they are on this shape."""
        wanted = catalogue.aims(target)
        find = geometry.resolve_edge if kind in ("fillet", "chamfer") else geometry.resolve_face
        found = [geometry.fingerprint(find(shape, selector=one.get("selector"), fingerprint=one.get("fingerprint")))
                 for one in wanted]
        unique = list({json.dumps(one, sort_keys=True): {"fingerprint": one} for one in found}.values())
        return {"edges": unique} if kind in ("fillet", "chamfer") else {"faces": unique} if "faces" in target else unique[0]

    def drawn(self, body_id) -> dict:
        body = self.open_body(body_id)
        if "features" not in body:
            raise InputError(f"{body['name']} is made by {'a script' if body['kind'] == 'script' else 'a file'}, so it has no steps",
                             hint="Change a size in the script instead." if body["kind"] == "script" else "Add a step to it first.")
        return body

    @staticmethod
    def not_the_script(body: dict, feature: dict, doing: str) -> None:
        if feature["type"] == "script":
            raise InputError(f"every later step of {body['name']} stands on its script, so it cannot be {doing}",
                             hint="Change its sizes or its text with script.set, or delete the whole part.")

    def feature_add(self, body_id, args: dict) -> str:
        body = self.open_body(body_id)
        self.as_drawn(body)
        if args.get("before") is not None:
            return self.move_before(body, args)
        feature = self.new_feature(body, args, _active(body))
        self.insert(body, feature)
        measured = None if body["id"] in self.dirty else self.document.entry(body)["measured"]
        self.touch(body)
        return not feature["name"] and _added(feature, measured) or f"Added {_called(feature)}"

    def body_to_cad(self, body_id, _args) -> str:
        """The older way: sewn into the CAD kernel from a simpler copy, with flat faces that tools can take hold of."""
        from . import exchange
        body = self.open_body(body_id)
        if body["kind"] != "mesh":
            raise InputError(f"{body['name']} is a CAD part already")
        shape = self.shape_of(body)
        net.solid(shape)
        path = self.document.path("imports", f".{body_id}.stl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        exchange.write_triangles(shape.points, shape.triangles, path)
        with open(path, "rb") as f:
            stored = _store(self.document, body["name"], ".stl", f.read())
        os.remove(path)
        for key in ("features", "rollback"):
            body.pop(key, None)
        body.update(kind="import", **self.document_source(stored))
        self.touch(body)
        return f"Turned {body['name']} into a CAD part"

    def move_before(self, body: dict, args: dict) -> str:
        """Corners that are moved before a round is made on them. What comes after goes along."""
        from . import follow
        later, listed = self.feature(body, args["before"]), _active(body)
        if args.get("type") != "reshape" or later not in listed[1:]:
            raise InputError("only corners are moved before another step, and never before the first", hint="Leave before out, and use feature.reorder.")
        number = listed.index(later)
        feature = self.new_feature(body, args, listed[:number])
        with bodies.KERNEL:
            own, changes = follow.before_it([self.document._as_feature(one) for one in listed], number, self.document._as_feature(feature), self.cache(body["id"]))
        feature.update(own)
        for step in listed:
            step.update(changes.get(step["id"], {}))
        body["features"].insert(body["features"].index(later), feature)
        self.touch(body)
        return _added(feature)

    def feature_update(self, body_id, args: dict) -> str:
        body = self.drawn(body_id)
        feature = self.feature(body, args.get("id"))
        if len(args) < 2:
            raise InputError("feature.update was given nothing to change",
                             hint=f"Give one of {', '.join(key for key in OPS['feature.update'] if key != 'id')}.")
        if set(args) - {"id", "name"}:
            self.not_the_script(body, feature, "changed this way")
        if args.get("type") not in (None, feature["type"]):
            self.turn_into(feature, args["type"])
        checked = catalogue.feature_input(feature["type"], params=args.get("params"), transform=args.get("transform"),
                                          mode=args.get("mode"), current=feature["params"])
        was = [self.document._as_feature(one) for one in _active(body)]
        if args.get("params") is not None:
            feature["params"] = {**feature["params"], **checked["params"]}
            if "size" in checked["params"]:
                feature.pop("shrink", None)
        if args.get("transform") is not None:
            feature["transform"] = {**feature["transform"], **checked["transform"]}
        if checked["mode"] is not None:
            feature["mode"] = checked["mode"]
        if "name" in args:
            feature["name"] = _feature_name(args["name"])
        if "suppressed" in args:
            if not isinstance(args["suppressed"], bool):
                raise InputError(f"suppressed must be true or false, not {args['suppressed']!r}")
            feature["suppressed"] = args["suppressed"]
        if args.get("target") is not None:
            target = catalogue.check_target(feature["type"], args["target"])
            before = body["features"][:body["features"].index(feature)]
            feature["target"] = self.named_target(body, feature["type"], target, [f for f in before if not f["suppressed"] and not f.get("lost")])
        if set(args) - {"id", "name"}:
            feature.pop("lost", None)
            self.touch(body)
        along = self.bring_along(body, was, feature["id"]) if {"params", "transform"} & set(args) else ""
        if set(args) - {"id", "name"}:
            along += self.settle(body, {feature["id"]})
        if "suppressed" in args and len(args) == 2:
            return f"Turned {'off' if feature['suppressed'] else 'on'} {_called(feature)}"
        return f"Renamed {_called(feature)}" if set(args) == {"id", "name"} else f"Changed {_called(feature)}{along}"

    @staticmethod
    def turn_into(feature: dict, kind) -> None:
        """A round becomes a bevel on the same edges, or the other way about, with the same size when no other is given."""
        if {feature["type"], kind} != {"fillet", "chamfer"}:
            raise InputError("only a round and a bevel turn into one another", hint="Delete the step and add another.")
        feature["type"] = kind
        feature["params"] = {key: feature["params"][key] for key in ("size", "only") if key in feature["params"]}

    def bring_along(self, body: dict, was: list, changed: str) -> str:
        """Keep the steps after a changed one on their faces and edges. The words for what moved."""
        now = _active(body)
        if len(was) != len(now) or body["kind"] == "mesh":
            return ""
        from . import follow
        with bodies.KERNEL:
            changes = follow.moved(was, [self.document._as_feature(one) for one in now], changed, self.cache(body["id"]))
        for step in now:
            step.update(changes.get(step["id"], {}))
        gone = [step["type"] for step in now if {"transform", "params"} & set(changes.get(step["id"], {}))]
        counts = [(gone.count(name), name) for name in ("hole", "sketch", "text")]
        words = [f"{count} {name}{('es' if name == 'sketch' else 's') * (count > 1)}" for count, name in counts if count]
        return f", {' and '.join(words)} moved with it" if words else ""

    def feature_delete(self, body_id, args: dict) -> str:
        body = self.drawn(body_id)
        feature = self.feature(body, args.get("id"))
        self.not_the_script(body, feature, "deleted")
        at = body["features"].index(feature)
        body["features"].remove(feature)
        if body.get("rollback") == feature["id"]:
            if at:
                body["rollback"] = body["features"][at - 1]["id"]
            else:
                body.pop("rollback")
        self.touch(body)
        return f"Deleted {_called(feature)}{self.settle(body)}"

    def feature_reorder(self, body_id, args: dict) -> str:
        body = self.drawn(body_id)
        feature = self.feature(body, args.get("id"))
        if "before" not in args:
            raise InputError("feature.reorder needs before: the step it goes in front of, or null for the end")
        before = args["before"] and self.feature(body, args["before"])
        for one in (feature, before):
            self.not_the_script(body, one or feature, "moved, and nothing goes before it")
        if before is not feature:
            body["features"].remove(feature)
            body["features"].insert(body["features"].index(before) if before else len(body["features"]), feature)
            self.touch(body)
        return f"Moved {_called(feature)}"

    def script_set(self, body_id, args: dict) -> str:
        from . import scripts
        body = self.open_body(body_id)
        found = _script_steps(body)
        if not found:
            raise InputError(f"{body['name']} is not made by a script", hint="Change its steps with feature.update.")
        if args.get("step") is not None:
            found = [one for one in found if one[0] and one[0]["id"] == args["step"]]
            if not found:
                raise NotFound(f"{body['name']} has no script {args['step']!r}")
        elif "dimension" in args:           # several joined into one: the first that has a size of that name
            found.sort(key=lambda one: args["dimension"] not in {size["name"] for size in scripts.dimensions(one[1]["code"], one[1]["entry"])})
        script = found[0][1]
        was = [self.document._as_feature(one) for one in _active(body)] if "features" in body else []
        if ("code" in args) == ("dimension" in args):
            raise InputError("script.set needs code for the whole script, or dimension with value for one number in it")
        if "code" in args:
            if not isinstance(args["code"], str) or not args["code"].strip():
                raise InputError("code must be the text of a Python script")
            if "value" in args:
                raise InputError("value goes with dimension, not with code")
            script["entry"] = scripts.find_entry(args["code"], None if args["code"] != script["code"] else script["entry"],
                                                 prefer=script["entry"])
            script["code"] = args["code"]
            words = f"Changed the script of {body['name']}"
        else:
            script["code"], words = scripts.set_dimension(script["code"], args["dimension"], args.get("value"), script["entry"])
        self.touch(body)
        return words + (self.stand_again(body, was) if was else "")

    def stand_again(self, body: dict, was: list) -> str:
        """The steps by hand on the part that a script makes now: each on its own face or edge again. One that has none
        any more stays in the list, with why, and waits for another. The words for what happened."""
        from . import follow
        now, cache = [self.document._as_feature(one) for one in _active(body)], self.cache(body["id"])
        for script in script_step.within(now):
            script_step.shape(script)               # first of all, and what is wrong with it is an error as ever
        changed = next(two.id for one, two in zip(was, now) if one != two) if was != now else None
        gone: dict = {}
        with bodies.KERNEL:
            if changed and body["kind"] != "mesh":
                changes = follow.across(was, now, changed, cache, gone)
                for step in body["features"]:
                    step.update(changes.get(step["id"], {}))
        self.mark(body, gone)
        return self.settle(body, wide=True)

    def settle(self, body: dict, own=frozenset(), wide: bool = False) -> str:
        """Try again what had lost its place, and leave out what has lost it now. With `wide`, for any reason: a step
        that does not fit on the new shape of a script is for the person to look at, and no reason to refuse the script."""
        from . import follow
        cache, evaluate, gone = self.cache(body["id"]), net_steps.evaluate, {}
        listed = [one for one in _active({**body, "features": [{**step, "lost": None} for step in body["features"]]})]
        with bodies.KERNEL:
            for number, step in enumerate(listed):
                kept = next(one for one in body["features"] if one["id"] == step["id"])
                if kept.get("lost") and body["kind"] != "mesh":
                    before = [self.document._as_feature(one) for one in listed[:number] if not self.feature(body, one["id"]).get("lost")]
                    with contextlib.suppress(OpError, ValueError, RuntimeError):
                        if follow.stands(self.document._as_feature(step), evaluate(before, cache)):
                            evaluate([*before, self.document._as_feature(step)], cache)
                            kept.pop("lost")
            steps = [self.document._as_feature(one) for one in _active(body)]
            if steps:
                follow.built(steps, cache, gone, own, *(() if wide else (geometry.TopologyReferenceError,)), evaluate=evaluate)
        self.mark(body, gone)
        waiting = sum(bool(step.get("lost")) for step in body["features"])
        return f". {waiting} step{'s' * (waiting > 1)} need{'s' * (waiting == 1)} another place" if waiting else ""

    @staticmethod
    def mark(body: dict, gone: dict) -> None:
        for step in body["features"]:
            if step["id"] in gone:
                step["lost"] = gone[step["id"]]


# -- small things --------------------------------------------------------------

def _script_steps(body: dict) -> list[tuple[dict | None, dict]]:
    """(the step, its script) for every script a body is made from. A part that is only a script has no step for it."""
    if body["kind"] == "script":
        return [(None, body)]

    def within(features):
        for feature in features:
            if feature["type"] == "script":
                yield feature, feature["params"]
            elif feature["type"] == "group":
                yield from within(feature["params"].get("_children") or [])
    return list(within(body.get("features") or []))


def scripts_of(body: dict) -> list[dict]:
    """The scripts a body is made from, each {code, entry, script}. Change one here and it is changed in the body."""
    return [script for _, script in _script_steps(body)]


def _without_code(body: dict) -> dict:
    """A body as it goes out: the text of a script is in its entry."""
    def bare(feature):
        params = {key: value for key, value in feature["params"].items() if key != "code"} if feature["type"] == "script" else feature["params"]
        if params.get("_children"):
            params = {**params, "_children": [bare(child) for child in params["_children"]]}
        return {**feature, "params": params}
    out = {key: value for key, value in body.items() if key != "code"}
    return {**out, "features": [bare(feature) for feature in body["features"]]} if "features" in body else out


def _strange(body: dict) -> bool:
    """Whether somebody else wrote its script. Either sign is enough: a script that runs apart by mistake does no harm."""
    return "maker" in body or str(body.get("script")).startswith("makers/")


def _maker(given) -> dict:
    """Who made it and what may be done with it, as the site says it."""
    if not isinstance(given, dict):
        raise InputError(f"maker must be an object, not {given!r}")
    catalogue.check_keys(given, ("id", "name", "by", "licence"), "maker")
    if not all(isinstance(value, str) and 0 < len(value) <= 200 for value in given.values()) or not {"id", "name"} <= set(given):
        raise InputError("maker needs an id and a name, and each word of it is a text")
    return dict(given)


def _drawn(shape, quality: str, entry: dict) -> bytes:
    return net.drawn(shape, entry["faces"], quality) if isinstance(shape, net.Net) else bodies.mesh(shape, quality)



def _feature(feature_id: str, kind: str, params: dict, *, mode: str = "add", transform: dict | None = None,
             target: dict | None = None, name: str | None = None) -> dict:
    return {"id": feature_id, "name": name, "type": kind, "params": params, "mode": mode,
            "transform": transform or {}, "target": target, "suppressed": False}


def _feature_name(name) -> str | None:
    if name is not None and not isinstance(name, str):
        raise InputError(f"a step's name must be text, not {name!r}")
    if name and len(name.strip()) > 80:
        raise InputError("a step's name is at most 80 characters")
    return (name or "").strip() or None


def _called(feature: dict) -> str:
    return feature.get("name") or {"trim": "the cut", "pushpull": "push/pull", "reshape": "the move of a corner", "without": "what was taken off"}.get(feature["type"]) or feature["type"].replace("_", " ")


def _added(feature: dict, measured: dict | None = None) -> str | None:
    """What a new step did, with its size, and for a hole the side of the body (as `measured` before it) it is in."""
    kind, sizes = feature["type"], feature["params"]
    edges = len((feature["target"] or {}).get("edges") or [1])
    many = f"{edges} edge{'s' * (edges > 1)}"
    if kind == "hole":
        size = sizes.get("size") or f"{_mm(sizes['diameter'])} mm" if sizes.get("size") or sizes.get("diameter") else None
        made = {"counterbore": "counterbored ", "countersink": "countersunk ", "tapped": "tapped ", "insert": "insert "}.get(sizes.get("kind"), "")
        return size and f"Added {_a(size)} {made}hole{_side(feature['transform'].get('pos') or [0, 0, 0], measured)}"
    if kind == "text":
        said = " ".join(sizes["text"].split())
        return f"{'Engraved' if feature['mode'] == 'cut' else 'Added'} the text \"{said if len(said) < 31 else said[:29] + '…'}\""
    if kind in ("fillet", "chamfer"):
        other = f" and {_mm(sizes['size2'])} mm" if sizes.get("size2") else f" at {_mm(sizes['angle'])}°" if sizes.get("angle") else ""
        return f"{'Rounded' if kind == 'fillet' else 'Chamfered'} {many}, {_mm(sizes['size'])} mm{other}" if "size" in sizes else None
    if kind == "shell":
        return f"Hollowed it out, walls {_mm(sizes['thickness'])} mm" if "thickness" in sizes else None
    if kind == "trim":
        return "Cut it off along a plane"
    if kind == "hollow":
        return f"Hollowed it out, walls {_mm(sizes.get('wall') or 2)} mm"
    if kind == "resize":
        factor = sizes["factor"]
        return f"Made it {_mm(factor[0] * 100)} % of its size" if len(set(factor)) == 1 else "Changed its size"
    if kind in _SAID:
        return _SAID[kind]
    if kind == "pushpull":
        return f"{'Pushed' if sizes['distance'] < 0 else 'Pulled'} a side {_mm(abs(sizes['distance']))} mm" if "distance" in sizes else None
    if kind == "reshape":
        count = len(catalogue.aims(feature["target"]))
        return f"Moved {count} corners" if count > 1 else "Moved a corner"
    size = sizes.get("size")
    if isinstance(size, (list, tuple)):
        size = " x ".join(map(_mm, size))
    elif isinstance(sizes.get("radius"), (int, float)):
        size = _mm(sizes["radius"] * 2) + (f" x {_mm(sizes['height'])}" if isinstance(sizes.get("height"), (int, float)) else "")
    else:
        return None
    name = kind.replace("_", " ")
    return f"Cut {_a(size)} mm {name} out" if feature["mode"] == "cut" else f"Added {_a(size)} mm {name}"


_SAID = {"lighten": "Made it lighter", "mend": "Fixed the shape", "fill": "Filled the hollow", "without": "Took a side off"}


def _mm(value) -> str:
    return f"{round(float(value), 2):g}"


def _round(place) -> list[float]:
    return [round(float(value), 9) + 0.0 for value in place]


def _notes(given) -> list[dict]:
    """Checked and in one form: `[{text?, points, out, with?}]`. One point is a word there, more are a line."""
    if given is not None and not isinstance(given, list):
        raise InputError("notes must be a list", hint="An empty list takes them all off.")
    if len(given or []) > MOST_NOTES:
        raise InputError(f"a part has room for {MOST_NOTES} notes, not {len(given)}")
    out = []
    for number, one in enumerate(given or [], 1):
        what = f"note {number}"
        if not isinstance(one, dict):
            raise InputError(f"{what} must be an object with text, points and out, not {one!r}")
        catalogue.check_keys(one, ("text", "points", "out", "with"), what)
        text, points, out_way = one.get("text"), one.get("points"), catalogue.vector(one.get("out"), f"{what}, out")
        if text is not None and not isinstance(text, str) or isinstance(text, str) and len(text) > MOST_LETTERS:
            raise InputError(f"{what}: text must be words, at most {MOST_LETTERS} letters")
        text = " ".join("".join(letter if letter.isprintable() else " " for letter in text or "").split())
        if not isinstance(points, list) or not 1 <= len(points) <= MOST_POINTS or len(points) == 1 and not text:
            raise InputError(f"{what} needs a text at one point, or a line of 2 to {MOST_POINTS} points")
        if (long := math.hypot(*out_way)) < 1e-9:
            raise InputError(f"{what}: out must say which way the side looks, not [0, 0, 0]")
        if one.get("with") is not None and not isinstance(one["with"], str):
            raise InputError(f"{what}: with must be the id of a step")
        out.append({**({"text": text} if text else {}), "points": [[round(v, 4) + 0.0 for v in catalogue.vector(point, f"{what}, a point")] for point in points],
                    "out": [round(v / long, 6) + 0.0 for v in out_way], **({"with": one["with"]} if one.get("with") else {})})
    return out


def _carried(notes: list[dict] | None, old: dict, new: dict) -> list[dict]:
    """Notes of a body that stands at `old`, as a body that stands at `new` has them. They stay where they are."""
    place = _relative(new, old)
    turn = rotation([place["rot"][key] for key in "xyz"])
    def seen(at, off): return [round(sum(turn[i][k] * at[k] for k in range(3)) + off[i], 6) + 0.0 for i in range(3)]
    return [{**note, "points": [seen(point, place["pos"]) for point in note["points"]], "out": seen(note["out"], (0, 0, 0))} for note in notes or []]


def _a(size: str) -> str:
    return f"{'an' if re.match(r'8|M|1[18](?![0-9])', size) else 'a'} {size}"


def _side(at, measured: dict | None) -> str:
    """", top face" for a point that lies on a side of the body's box."""
    if not measured or measured.get("bbox_min") is None:
        return ""
    off = [(abs(at[axis] - measured[end][axis]), name) for axis, names in ((2, ("bottom", "top")), (1, ("front", "back")), (0, ("left", "right")))
           for end, name in zip(("bbox_min", "bbox_max"), names)]
    near, name = min(off, key=lambda one: one[0])
    return f", {name} face" if near < 0.05 else ""


def _active(body: dict) -> list[dict]:
    """The features a body is built from: not the suppressed ones, and none after the rollback."""
    if body["kind"] == "import":
        return [_feature("import", "import", {"source": body["source"], "hash": body["hash"]}, name=body["name"])]
    features = body["features"]
    if body.get("rollback"):
        ids = [feature["id"] for feature in features]
        features = features[:ids.index(body["rollback"]) + 1] if body["rollback"] in ids else features
    return [feature for feature in features if not feature.get("suppressed") and not feature.get("lost")]


def _difference(before: list[dict], after: list[dict]) -> tuple[list[str], list[str]]:
    old = {body["id"]: body for body in before}
    kept = {body["id"] for body in after}
    return ([body["id"] for body in after if body != old.get(body["id"])],
            [body_id for body_id in old if body_id not in kept])


def _map_sources(params: dict, change) -> dict:
    """`params` with the file name of every import in it changed, groups inside groups too."""
    out = dict(params)
    for key in ("source", "script"):
        if isinstance(out.get(key), str):
            out[key] = change(out[key])
    if out.get("_children"):
        out["_children"] = [{**child, "params": _map_sources(child.get("params") or {}, change)} for child in out["_children"]]
    return out


def _feature_from_v1(given: dict, project: str) -> dict:
    """A version 1 feature with its files named relative to the project."""
    mine = f"projects/{project}/"
    params = _map_sources(given.get("params") or {},
                          lambda source: source[len(mine):] if source.startswith(mine) else source)
    out = _feature(given["id"], given["type"], params, mode=given.get("mode") or "add",
                   transform=given.get("transform"), target=given.get("target"), name=given.get("name"))
    if given.get("shrink", given["type"] in ("fillet", "chamfer")):
        out["shrink"] = True
    if given.get("children"):
        out["children"] = given["children"]
    return out


def _body_transform(given) -> dict:
    if not isinstance(given, dict):
        raise InputError(f"transform must be an object such as {{\"pos\": [10, 0, 0]}}, not {given!r}")
    catalogue.check_keys(given, ("pos", "rot"), "a body's transform")
    checked = catalogue.check_transform(given)
    out = {}
    if checked.get("pos") is not None:
        out["pos"] = checked["pos"]
    if checked.get("rot") is not None:
        if "axis" in checked["rot"] or "angle_deg" in checked["rot"]:
            raise InputError("a body's rot is [x, y, z] in degrees")
        out["rot"] = [checked["rot"].get(key) or 0 for key in "xyz"]
    return out


def _placement(transform: dict) -> dict:
    """A body's transform as a feature's."""
    return {"pos": list(transform["pos"]), "rot": dict(zip("xyz", transform["rot"]))}


def rotation(rot) -> list[list[float]]:
    """The 3 x 3 matrix of degrees about the fixed X, then Y, then Z axis."""
    (cx, sx), (cy, sy), (cz, sz) = ((math.cos(math.radians(a)), math.sin(math.radians(a))) for a in rot)
    return [[cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
            [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
            [-sy, cy * sx, cy * cx]]


def _relative(frame: dict, other: dict) -> dict:
    """Where `other` stands as seen from `frame`, as a feature's transform."""
    a, b = rotation(frame["rot"]), rotation(other["rot"])
    away = [o - f for o, f in zip(other["pos"], frame["pos"])]
    pos = [sum(a[row][k] * away[row] for row in range(3)) for k in range(3)]
    m = [[sum(a[row][i] * b[row][j] for row in range(3)) for j in range(3)] for i in range(3)]
    return {"pos": [round(v, 9) + 0.0 for v in pos], "rot": dict(zip("xyz", _angles(m)))}


def _placed(frame: dict, inside: dict) -> dict:
    """The other way round: where a feature of a body that stands at `frame` is in the project, as a body's transform."""
    rot, pos = inside.get("rot") or {}, inside.get("pos") or [0, 0, 0]
    a, b = rotation(frame["rot"]), rotation([rot.get(key) or 0 for key in "xyz"] if isinstance(rot, dict) else rot)
    m = [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return {"pos": [round(frame["pos"][i] + sum(a[i][k] * pos[k] for k in range(3)), 9) + 0.0 for i in range(3)], "rot": _angles(m)}


def _angles(m) -> list[float]:
    """Degrees about the fixed X, then Y, then Z axis."""
    y = math.asin(max(-1.0, min(1.0, -m[2][0])))
    if abs(m[2][0]) < 1 - 1e-12:
        x, z = math.atan2(m[2][1], m[2][2]), math.atan2(m[1][0], m[0][0])
    else:                     # looking straight along an axis, X and Z turn the same way
        x, z = 0.0, math.atan2(-m[0][1], m[1][1])
    return [round(math.degrees(v), 9) + 0.0 for v in (x, y, z)]


def _nameless(steps: list[dict]) -> list:
    """Steps without the ids that every copy gets anew."""
    return [{**{key: value for key, value in step.items() if key != "id"},
             "params": {**step["params"], **({"_children": _nameless(step["params"]["_children"])} if step["params"].get("_children") else {})}} for step in steps]


def _write_bytes(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    waiting = f"{path}.{os.getpid()}.{threading.get_ident()}.new"
    with open(waiting, "wb") as f:
        f.write(data)
    os.replace(waiting, path)


if os.name == "nt":
    import msvcrt

    def _lock_file(handle) -> None:
        handle.seek(0)
        while True:
            try:
                return msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            except OSError:
                time.sleep(0.05)

    def _unlock_file(handle) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock_file(handle) -> None:
        fcntl.flock(handle, fcntl.LOCK_EX)

    def _unlock_file(handle) -> None:
        fcntl.flock(handle, fcntl.LOCK_UN)


# -- whole projects -------------------------------------------------------------

def _stamp_of(path: str) -> list[int]:
    stat = os.stat(path)
    return [stat.st_mtime_ns, stat.st_size]


def _is_export(folder: str, name: str) -> bool:
    """Whether STEP/<name>.step is what step_file() wrote, and not a part that a script put there."""
    try:
        return _read(os.path.join(folder, ".build", "step.json")) == _stamp_of(os.path.join(folder, "STEP", f"{name}.step"))
    except (OSError, ValueError):
        return False


def _step_files(name: str) -> list[str]:
    """The parts a script or an agent wrote into the project's STEP folder, without the project's own export."""
    project = os.path.join(paths.PROJECTS_ROOT, name)
    folder = os.path.join(project, "STEP")
    try:
        found = [os.path.join(folder, file) for file in os.listdir(folder) if file.endswith(".step") and not file.startswith(".")]
    except OSError:
        return []
    own = os.path.join(folder, f"{name}.step")
    if own in found and (_is_export(project, name) or _drawn_before(project)):
        found.remove(own)
    return found


def _drawn_before(project: str) -> bool:
    """A project of version 1 with something in it: its STEP is the drawing."""
    try:
        data = _read(os.path.join(project, "scene.json"))
        return data.get("version", 1) == 1 and bool(data.get("features"))
    except (OSError, ValueError):
        return False


def files(project) -> dict:
    """Those parts, the last one written first."""
    name = check_name(project)
    found = [{"name": os.path.basename(path)[:-5], "source": f"STEP/{os.path.basename(path)}", "modified": os.path.getmtime(path)}
             for path in _step_files(name)]
    return {"ok": True, "files": sorted(found, key=lambda file: (-file["modified"], file["name"]))}


def listing() -> dict:
    """Every project a person would know, the last one touched first."""
    found = []
    try:
        names = os.listdir(paths.PROJECTS_ROOT)
    except FileNotFoundError:
        names = []
    for name in names:
        path = os.path.join(paths.PROJECTS_ROOT, name, "scene.json")
        if name.startswith(("body-", "_")) or not NAME_RE.fullmatch(name):
            continue
        files = _step_files(name)
        if not os.path.isfile(path):
            if files:        # made by a script outside the studio: nothing is drawn yet, and its parts are there
                found.append({"name": name, "modified": max(os.path.getmtime(file) for file in files), "bodies": 0,
                              "files": len(files), "picture": False})
            continue
        try:
            data = _read(path)
        except (OSError, ValueError):
            continue
        count = len(data.get("bodies", [])) if data.get("version", 1) == 2 else int(bool(data.get("features")))
        found.append({"name": name, "modified": os.path.getmtime(path), "bodies": count, "files": len(files),
                      "picture": os.path.isfile(os.path.join(paths.PROJECTS_ROOT, name, "picture.png"))})
    found.sort(key=lambda project: (-project["modified"], project["name"]))
    return {"ok": True, "projects": found}


def _free_name(wanted) -> str:
    """`wanted` as a project name nothing has yet."""
    if wanted is not None and not isinstance(wanted, str):
        raise InputError(f"name must be text, not {wanted!r}")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", wanted or "").strip("-_")[:56] or "untitled"
    name, number = stem, 2
    while os.path.exists(os.path.join(paths.PROJECTS_ROOT, name)):
        name, number = f"{stem}-{number}", number + 1
    return name


def manage(project, do, name=None) -> dict:
    if do == "create":
        made = Document(_free_name(name or project))
        with made.turn():
            made._save()
        return {"ok": True, "name": made.name}
    if do not in ("rename", "duplicate", "delete"):
        raise InputError(f"do must be create, rename, duplicate or delete, not {do!r}")
    document = open_document(project)
    if not os.path.isdir(document.folder):
        raise NotFound(f"there is no project {document.name!r}", hint="Pick one from the list.")
    if do == "duplicate":
        with document.turn():
            made = _free_name(name or f"{document.name}-copy")
            target = os.path.join(paths.PROJECTS_ROOT, made)
            shutil.copytree(document.folder, target, ignore=shutil.ignore_patterns(".lock", "*.new"))
            _rename_in_files(target, document.name, made)
        return {"ok": True, "name": made}
    if do == "delete":
        with document.writing, document.lock:
            shutil.rmtree(document.folder)
            _forget(document.name)
        return {"ok": True, "name": document.name}
    if not isinstance(name, str) or not name.strip():
        raise InputError("rename needs name")
    made = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")[:64]
    target = os.path.join(paths.PROJECTS_ROOT, check_name(made))
    if made != document.name:
        if os.path.exists(target):
            raise InputError(f"there already is a project {made!r}", hint="Pick another name.")
        with document.writing, document.lock:
            os.rename(document.folder, target)
            _rename_in_files(target, document.name, made)
            _forget(document.name)
    return {"ok": True, "name": made}


def send_out(project, kind, chosen=None, face=None, apart=False, printer=None) -> dict:
    """Write bodies to a file in the project's exports folder: those chosen, or every one that is shown.
    They stand where the document has them. A DXF or an SVG is the outline of one flat face. `apart` gives each body a file of its
    own in a zip, or in a 3MF a plate of its own on `printer`."""
    from . import exchange
    if kind not in exchange.FORMATS:
        raise InputError(f"GaryCAD cannot write {kind!r}", hint=f"Use one of: {', '.join(exchange.FORMATS)}.")
    if kind not in exchange.OF_A_FACE and face is not None:
        raise InputError(f"a face goes with a DXF or an SVG, not with {kind.upper()}")
    if kind in exchange.OF_A_FACE:
        if not isinstance(face, dict) or set(face) != {"body", "id"}:
            raise InputError(f"{'an SVG' if kind == 'svg' else 'a DXF'} is drawn from one flat face", hint="Send face as {body, id}, with the id of a flat face.")
        chosen = [face["body"]]
    document = open_document(project)
    taken = _taken(document, chosen)
    name = taken[0]["name"] if len(taken) == 1 else document.name
    name = " ".join(re.sub(r"[^\w -]+", " ", name).split())[:60].strip() or document.name
    apart = apart and len(taken) > 1
    if apart and kind not in ("stl", "3mf"):
        raise InputError(f"bodies are kept apart in an STL or a 3MF, not in a {kind.upper()}")
    path = document.path("exports", f"{name}{'.zip' if apart and kind == 'stl' else exchange.FORMATS[kind]}")
    with events.progress("export", f"Writing {os.path.basename(path)}", after=SLOW_S):
        shapes = [document.shape(body) for body in taken]
        scanned = [body["name"] for body, shape in zip(taken, shapes) if isinstance(shape, net.Net)]
        if scanned and kind in ("step", *exchange.OF_A_FACE):
            raise InputError(f"{scanned[0]} is a scanned shape, and {kind.upper()} holds only true faces and edges",
                             hint="Save it as STL, 3MF or GLB. Or turn it into a CAD part first.")
        with bodies.KERNEL:
            if kind in exchange.OF_A_FACE:
                (exchange.write_dxf if kind == "dxf" else exchange.write_svg)(_face(shapes[0], face["id"]), path)
            else:
                parts = [{"name": body["name"], "color": body["color"], "shape": bodies.place(shape, body["transform"])}
                         for body, shape in zip(taken, shapes)]
                if not apart:
                    exchange.write(parts, kind, path)
                elif kind == "stl":
                    exchange.write_each(parts, path)
                else:
                    from . import printers
                    exchange.write(parts, kind, path, plate=printers.find(printer)["size"])
    query = urlencode({"project": document.name, "name": os.path.basename(path)})
    more = {}
    if kind == "glb":           # what My Things has to know about it: a GLB is trusted for its shape only
        boxes = [bodies.box(part["shape"]) for part in parts]
        more = {"mm": round(max(max(box[k + 3] for box in boxes) - min(box[k] for box in boxes) for k in range(3)), 4),
                "from": next((body["from"] for body in taken if body.get("from")), None)}
    return {"ok": True, "filename": os.path.basename(path), "url": f"/forma/document/file?{query}", "bytes": os.path.getsize(path), **more}


def _taken(document, chosen) -> list[dict]:
    """The bodies that go into a file: those chosen, or every one that is shown."""
    document.refresh()
    with document.lock:
        now = copy.deepcopy(document.bodies)
    known = {body["id"]: body for body in now}
    if chosen is None:
        taken = [body for body in now if body.get("visible", True) and not body.get("hole")]
    else:
        for body_id in chosen:
            if not isinstance(body_id, str) or body_id not in known:
                raise InputError(f"there is no body {body_id!r}", hint=f"The bodies are: {', '.join(known) or 'none'}.")
        taken = [known[body_id] for body_id in dict.fromkeys(chosen)]
    if not taken:
        raise InputError("there is nothing to export", hint="Add a body, or show one that is hidden.")
    return taken


def for_quote(project, chosen=None) -> dict:
    """The STL and the STEP that 3D3D prints from, and the words that go with them. Nothing is sent."""
    from .quote import PAGE, words
    document = open_document(project)
    taken = _taken(document, chosen)
    kinds = ("stl",) if any(body["kind"] == "mesh" for body in taken) else ("stl", "step")
    files = [send_out(project, kind, chosen)["filename"] for kind in kinds]
    shapes = [document.shape(body) for body in taken]
    with bodies.KERNEL:
        boxes = [bodies.box(bodies.place(shape, body["transform"])) for body, shape in zip(taken, shapes)]
    size = [max(box[i + 3] for box in boxes) - min(box[i] for box in boxes) for i in range(3)]
    return {"ok": True, "files": files, "page": PAGE, "detail": words(taken[0]["name"] if len(taken) == 1 else document.name, size, len(taken))}


def show_folder(project) -> dict:
    """Open the project's exports folder in the file manager of this computer."""
    folder = open_document(project).path("exports")
    if not os.path.isdir(folder):
        raise NotFound("nothing was exported from this project yet", hint="Save a file first.")
    if sys.platform == "win32":
        os.startfile(folder)
    else:
        opener = subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        threading.Thread(target=opener.wait, name="file manager", daemon=True).start()    # so that it leaves no zombie
    return {"ok": True}


def to_slicer(project, chosen=None, name=None) -> dict:
    """Open bodies in the slicer on this computer, as the 3MF that send_out writes. The person slices it there."""
    slicer = slicers.pick(name)
    filename = send_out(project, "3mf", chosen)["filename"]
    slicers.open_file(slicer, open_document(project).path("exports", filename))
    return {"ok": True, "app": slicer["name"], "filename": filename}


def _face(shape, name):
    """The face a selector such as o1.f3 names."""
    number, faces = geometry.parse_face_ordinal(name if isinstance(name, str) else None), geometry.enumerate_faces(shape)
    if not number or number > len(faces):
        raise InputError(f"there is no face {name!r} on that body", hint="Pick a flat face and try again.")
    return faces[number - 1].face


def exported(project, name) -> tuple[bytes, str]:
    """A file that send_out wrote: (its bytes, its name)."""
    document = open_document(project)
    if name and os.path.basename(name) == name and not name.startswith("."):
        try:
            with open(document.path("exports", name), "rb") as f:
                return f.read(), name
        except OSError:
            pass
    raise NotFound("that file is not there any more", hint="Export it again.")


def _rename_in_files(folder: str, old: str, new: str) -> None:
    """The project's own name is in scene.json, in a version 1 file also in the paths of its files, and
    on the STEP file made from it."""
    for file in ("scene.json", "scene.v1.json", ".scene_history.json"):
        path = os.path.join(folder, file)
        if os.path.isfile(path):
            data = _read(path)
            if data.get("name") == old:
                data["name"] = new
            _write(path, json.dumps(data, indent=2).replace(f'"projects/{old}/', f'"projects/{new}/'))
    step = os.path.join(folder, "STEP", f"{old}.step")
    if os.path.isfile(step):
        os.replace(step, os.path.join(folder, "STEP", f"{new}.step"))


def save_picture(project, data: bytes) -> dict:
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > PICTURE_CAP:
        raise InputError("the picture must be a PNG of at most 4 MB")
    document = open_document(project)
    if not os.path.isdir(document.folder):
        raise NotFound(f"there is no project {document.name!r}")
    _write_bytes(document.path("picture.png"), data)
    return {"ok": True}


def adopt(project, sources, names=None, colors=None, transforms=None) -> dict:
    """Copy older one-body projects into this document, as one step. They stay where they are."""
    if not isinstance(sources, list) or not sources:
        raise InputError("adopt needs from: a list of project names")
    for what, given in (("names", names), ("colors", colors), ("transforms", transforms)):
        if given is not None and (not isinstance(given, list) or len(given) > len(sources)):
            raise InputError(f"{what} must be a list with one entry for each project in from")
    document = open_document(project)
    olds = []
    for source in sources:
        old = open_document(source)
        if old.name == document.name:
            raise InputError("a project cannot adopt itself")
        if not old.bodies:
            raise NotFound(f"there is nothing in the project {old.name!r}")
        olds.append(old)
    with document.turn():
        change = _Change(document)
        for number, old in enumerate(olds):
            for body in copy.deepcopy(old.bodies):
                body["color"] = COLORS[(change.next["body"] - 1) % len(COLORS)]
                for key, given in (("name", names), ("color", colors), ("transform", transforms)):
                    if given and number < len(given) and given[number] is not None:
                        change.set_common(body, {key: given[number]})
                change.bring(old, body)
        reply = document._commit(change, "person", "Opened an older project")
    return {**reply, "bodies": document.read()["bodies"]}


def _bring_files(document: Document, old: Document, body: dict) -> None:
    """Copy the files a body was made from, and point the body at the copies."""
    def bring(source: str) -> str:
        if source.startswith(("source/", "makers/")):
            return source                   # a script: its text comes along, and own_scripts gives it a file
        path = os.path.realpath(old.path(source) if source.startswith("imports/") else os.path.join(paths.DATA_ROOT, source))
        if not path.startswith(os.path.realpath(paths.PROJECTS_ROOT) + os.sep):
            raise InputError(f"{old.name} uses a file outside the projects: {os.path.basename(source)}")
        target = f"imports/{os.path.basename(path)}"
        if not os.path.exists(document.path(target)):
            os.makedirs(document.path("imports"), exist_ok=True)
            shutil.copy2(path, document.path(target))
        elif not _same_file(path, document.path(target)):
            stem, ext = os.path.splitext(os.path.basename(path))
            target = f"imports/{stem}-{body['id']}{ext}"
            shutil.copy2(path, document.path(target))
        return target
    if body["kind"] == "import":
        body["source"] = bring(body["source"])
    for feature in body.get("features", []):
        feature["params"] = _map_sources(feature["params"], bring)


def _from_library(document: Document, source: str) -> str:
    """A copy of `library/<category>/<file>` in the project, under the name that `bring_in` would give it."""
    path = os.path.realpath(os.path.join(paths.LIBRARY_ROOT, source.removeprefix("library/")))
    stem, ext = os.path.splitext(os.path.basename(path))
    if not path.startswith(paths.LIBRARY_ROOT + os.sep) or ext.lower() not in (".step", ".stp", ".stl") or not os.path.isfile(path):
        raise InputError(f"the library has no part {source!r}", hint="GET /forma/library lists them: library/<category>/<file>.")
    with open(path, "rb") as f:
        data = f.read()
    if data.startswith(b"version https://git-lfs"):
        raise InputError(f"the file of {stem} was not downloaded with the code", hint="Run git lfs pull in GaryCAD's folder.")
    if ext.lower() == ".stl":
        from . import mesh_in
        (part,) = mesh_in.parts(path, data)
        return _store(document, stem, net.ENDING, net.packed(net.mended(part["points"], part["triangles"])[0]))
    return _store(document, stem, ext.lower(), data)


def _from_step_folder(document: Document, source: str) -> str:
    """A copy of a part in the project's STEP folder, so that a script which writes it again does not change the drawing."""
    path = next((path for path in _step_files(document.name) if source == f"STEP/{os.path.basename(path)}"), None)
    if path is None:
        raise InputError(f"there is no file {source!r} in this project", hint="GET /forma/document/files lists them.")
    with open(path, "rb") as f:
        return _store(document, os.path.basename(path)[:-5], ".step", f.read())


def _library_name(source: str) -> str | None:
    """What the library calls this part."""
    if not source.startswith("library/"):
        return None
    for part in paths.library_parts():
        if source == f"library/{part.get('category')}/{part.get('file') or part['id'] + '.step'}":
            return (part.get("name") or part["id"])[:80]
    return None


def _store(document: Document, stem: str, ext: str, data: bytes) -> str:
    """Keep a file in the project. Its name goes by what is in it, so the same file is kept once."""
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", stem)[:60].strip("_") or "part"
    stored = f"imports/{safe}-{hashlib.sha256(data).hexdigest()[:8]}{ext}"
    if not os.path.exists(document.path(stored)):
        _write_bytes(document.path(stored), data)
    return stored


def _same_file(a: str, b: str) -> bool:
    with open(a, "rb") as one, open(b, "rb") as other:
        return one.read() == other.read()


def bring_in(project, filename, data: bytes, actor: str = "person", mm: float | None = None, origin: str | None = None) -> dict:
    """Store a file in the project and add one body for each solid in it, as one step. One that is too heavy to work on is
    refused with a lighter copy at hand: {steps, before, after}. A batch of those steps brings the copy in.
    `mm` is how long its longest side is, for a file whose own size means nothing. It then stands on the bed in the
    middle. `origin` is the id of the model in My Things that it is."""
    if not isinstance(filename, str) or not filename.strip():
        raise InputError("import needs a file: none was given", hint="Send filename with data_b64.")
    stem, ext = os.path.splitext(os.path.basename(filename.replace("\\", "/")))
    ext = ext.lower()
    from . import mesh_in
    exact = ext in (".step", ".stp", ".brep")
    if not exact and ext not in mesh_in.FORMATS:
        raise InputError(f"GaryCAD cannot open {ext or 'a file without an ending'}",
                         hint="Use a STEP, BREP, STL, 3MF, OBJ or GLB file.")
    if not data:
        raise InputError(f"{filename} is empty", hint="Export or download it again.")
    document, label = open_document(project), f"Opened {os.path.basename(filename)}"[:200]
    with document.at_work(f"Opening {os.path.basename(filename)}", "import"):
        if not exact:
            parts = mesh_in.parts(filename, data)
            return _bring_nets(document, stem, mesh_in.sized(parts, mm) if mm else parts, label, actor, origin)
        from . import step_in
        stored = _store(document, stem, ext, data)
        parts = step_in.parts(document.path(stored))
        listed = []
        for number, part in enumerate(parts, 1):
            source = stored
            if len(parts) > 1 or ext == ".brep":
                source = f"{os.path.splitext(stored)[0]}-{number}.step"
                if not os.path.exists(document.path(source)):
                    geometry.write_shape(part["shape"], document.path(source))
            listed.append((source, part["name"], part.get("color")))
    return document.op("batch", None, {"ops": _adding(stem, listed)}, actor=actor, label=label)


def _adding(stem: str, listed: list[tuple], origin: str | None = None) -> list[dict]:
    """The steps that add these files, each {source, name, color}."""
    steps = []
    for number, (source, name, color) in enumerate(listed, 1):
        name = name or (stem[:80] if len(listed) == 1 else f"{stem[:74]} {number}")
        steps.append({"op": "body.add", "args": {"source": source, "name": name, **({"color": color} if color else {}), **({"from": origin} if origin else {})}})
    return steps


def _bring_nets(document: Document, stem: str, parts: list[dict], label: str, actor: str, origin: str | None = None) -> dict:
    """The parts of a mesh file as bodies that keep every triangle, and what had to be done to them in the label."""
    whole, notes, listed = sum(len(part["triangles"]) for part in parts), [], []
    heavy, before = whole > net.WORK_MAX, None
    if heavy:
        stop.say(f"{whole:,} triangles: making a lighter copy")
        before = _seen([net.Net(part["points"], part["triangles"], False) for part in parts])
    lone, many, light = len(parts) == 1 and not parts[0]["name"], len(parts) > 1, []
    while parts:                      # each is let go when it is done: two million triangles are 100 MB
        part = parts.pop(0)
        found, note = net.mended(part.pop("points"), part.pop("triangles"))
        if note:
            notes.append(f"{part['name']}: {note}" if many and part["name"] else note)
        if heavy:
            found = net.lighter(found, max(1000, round(net.LIGHT * found.weight / whole)))
            light.append(found)
        for one in net.apart(found) if lone else [found]:
            listed.append((_store(document, stem, net.ENDING, net.packed(one)), part["name"], part.get("color")))
    label = ". ".join([label, *dict.fromkeys(notes)])[:200]
    if not heavy:
        return {**document.op("batch", None, {"ops": _adding(stem, listed, origin)}, actor=actor, label=label), "note": ". ".join(dict.fromkeys(notes)) or None}
    left = sum(one.weight for one in light)
    return {"ok": False, "kind": "heavy", "error": f"This file has {whole:,} triangles, and GaryCAD works with up to {net.WORK_MAX:,}",
            "hint": f"A lighter copy with {left:,} is ready.", "label": f"{label}, made lighter"[:200], "steps": _adding(stem, listed, origin),
            "triangles": whole, "lighter": left, "before": before, "after": _seen(light)}


def _seen(nets: list) -> str:
    """A small picture of these, as a data address."""
    import base64
    return "data:image/png;base64," + base64.b64encode(net.picture(nets)).decode()
