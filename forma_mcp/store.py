"""The project an agent works on: the shared document, and what an agent needs beside it.

The bodies, their versions and the way back are in `forma_cad.document`, the same document the
studio shows, so an agent and a person work on one part. Kept beside it, in
projects/<name>/.forma/agent.json, is what only an agent uses: the steps its session was built in,
the saved spec, the snapshots by name, and the sizes a person set by hand.

The script in the document is the truth. When someone changed it, the session is brought up to
date from it (`_catch_up`), so a number changed by hand is there in the agent's next step.

Runs in the warm CAD process.
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import os
import re

from forma_cad import document as documents
from forma_cad import scripts
from forma_cad.errors import InputError, OpError
from forma_cad.hands import pick_edges, target_of  # noqa: F401 - the other modules here take them from this one
from forma_cad.paths import PROJECTS_ROOT

from . import link, session

SESSIONS_CAP = 400
_shapes: dict[str, object] = {}         # by key, a small cache
_sources: dict[str, tuple] = {}         # key -> (document, body), to read a shape again
_tried = itertools.count(1)


def folder(project: str) -> str:
    if not isinstance(project, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}", project):
        raise InputError(f"{project!r} is not a project name",
                         hint="Use 1 to 64 letters, digits, _ or -, such as \"wall-bracket\".")
    return os.path.join(PROJECTS_ROOT, project)


def names() -> list[str]:
    """Projects, newest first, also the ones that hold only files."""
    listed = [p["name"] for p in documents.listing()["projects"]]
    rest = [e for e in os.scandir(PROJECTS_ROOT) if e.is_dir() and not e.name.startswith(("_", ".", "body-"))
            and e.name not in listed] if os.path.isdir(PROJECTS_ROOT) else []
    return listed + [e.name for e in sorted(rest, key=lambda e: -e.stat().st_mtime)]


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:20]


def _text(code: str) -> str:
    """A script without its first line, which names the project."""
    return code.partition("\n")[2] if code.startswith('"""') and code.partition("\n")[0].count('"""') == 2 else code


def own_script(body: dict) -> dict | None:
    """The {code, entry, script} a body begins with; not one that was joined to it."""
    if body["kind"] == "script":
        return body
    first = (body.get("features") or [{}])[0]
    return first["params"] if first.get("type") == "script" else None


class Store:
    def __init__(self, project: str, seen: dict | None = None):
        self.project, self.dir = project, folder(project)
        self.exists = os.path.isdir(self.dir)
        self.document = documents.open_document(project)
        self.file = os.path.join(self.dir, ".forma", "agent.json")
        self.notes = {"texts": {}, "sessions": {}, "last": None, "snapshots": {}, "refused": None}
        if os.path.exists(self.file):
            with open(self.file, encoding="utf-8") as stream:
                self.notes.update(json.load(stream))
        self.news = self._news(seen)
        self.behind: list[str] = []      # names of bodies that follow a changed size at the next step
        self._read()

    # -- what is there now ------------------------------------------------------------------
    def _read(self):
        self.rev = self.document.rev
        self.made = self._catch_up()
        self._state = {"steps": self.made["steps"], "bodies": [self._view(b) for b in self.document.bodies],
                       "spec": {b["name"]: self.made["spec"][b["id"]] for b in self.document.bodies if self.made["spec"].get(b["id"])}}

    @property
    def state(self) -> dict:
        """A copy of what is there now, free to change."""
        return copy.deepcopy(self._state)

    def _view(self, body: dict, entries: dict | None = None) -> dict:
        """A body as the tools use it. `shape` is the key of its shape, standing where the document has it."""
        entries = self.made["entries"] if entries is None else entries
        keep = {k: body.get(k) for k in ("kind", "features", "rollback", "code", "entry", "source", "hash", "transform")}
        key = f"{_digest([self.dir, body['id'], body['rev'], keep])}"
        _sources[key] = (self.document, copy.deepcopy(body))
        own = own_script(body) or {}
        return {"id": body["id"], "name": body["name"], "kind": body["kind"], "entry": entries.get(body["id"]), "shape": key,
                "code": own.get("code"), "edits": [f["id"] for f in body.get("features", []) if f["type"] != "script"],
                "moved": None if body["transform"] == documents.STILL else body["transform"], "hidden": not body["visible"]}

    # -- shapes -----------------------------------------------------------------------------
    def get(self, key: str):
        """The shape behind a key, in the document's own space."""
        if key not in _shapes:
            if key not in _sources:
                raise RuntimeError(f"a shape of {self.project} is gone; open the project again")
            document, body = _sources[key]
            shape = document.shape(body)
            if body["transform"] != documents.STILL:
                from forma_cad import bodies
                shape = bodies.place(shape, body["transform"])
            self._remember(key, shape)
        return _shapes[key]

    def put(self, shape) -> str:
        """Hold a shape that is not in the document (yet)."""
        key = f"tried-{next(_tried)}"
        self._remember(key, getattr(shape, "wrapped", shape))
        return key

    @staticmethod
    def _remember(key, raw):
        _shapes[key] = raw
        while len(_shapes) > 60:
            _shapes.pop(next(iter(_shapes)))

    def refuse(self, body: dict):
        """Keep a refused shape, so it can still be looked at."""
        from forma_cad.net import Net
        if isinstance(self.get(body["shape"]), Net):
            return
        from OCP.BinTools import BinTools
        path = os.path.join(self.dir, ".forma", "refused.bin")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if BinTools.Write_s(self.get(body["shape"]), path):
            self.notes["refused"] = body["name"]
            self._write()

    def refused(self) -> tuple[str, str] | None:
        """(body name, shape key) of what was refused last."""
        path = os.path.join(self.dir, ".forma", "refused.bin")
        if not self.notes["refused"] or not os.path.exists(path):
            return None
        from OCP.BinTools import BinTools
        from OCP.TopoDS import TopoDS_Shape
        raw = TopoDS_Shape()
        BinTools.Read_s(raw, path)
        return self.notes["refused"], self.put(raw)

    def step_file(self) -> str:
        return self.document.step_file()

    # -- the session behind the scripts -------------------------------------------------------
    def _scripts(self) -> dict[str, dict]:
        """The code each part begins with, also when steps by hand stand on it."""
        return {b["id"]: {**b, **own} for b in self.document.bodies if (own := own_script(b))}

    def script(self, steps: list[str], entries: list[str]) -> str:
        return session.script(steps, entries, self.project)

    def _load(self, key) -> dict | None:
        found = self.notes["sessions"].get(key)
        return {**copy.deepcopy(found), "steps": [self.notes["texts"][h] for h in found["steps"]]} if found else None

    def _key(self) -> str:
        return _digest({i: _text(b["code"]) for i, b in self._scripts().items()})

    def _catch_up(self, by_person: bool = True) -> dict:
        """The steps that make the scripts as they are now. Known for everything the agent did; for
        what someone else changed they are brought up to date here."""
        now, key = self._scripts(), self._key()
        known = self._load(key)
        if known:
            return known
        made = self._load(self.notes["last"]) or {"steps": [], "entries": {}, "spec": {}, "hand": {}}
        for body_id, body in now.items():
            name = made["entries"].get(body_id)
            if name:
                old = self.script(made["steps"], [name])
                if _text(old) == _text(body["code"]):
                    continue
                if self._resize(made, name, old, body, by_person):
                    continue
            else:
                name = made["entries"][body_id] = _variable(body["name"], made["entries"].values())
            others = {theirs for i, theirs in made["entries"].items() if i != body_id and i in now}
            taken = {one for text in session.prune(made["steps"], others) for one in session.bound(text)} | others
            made["steps"].append(session.tidy(session.apart(session.as_step(body["code"], name, body["entry"]), name, taken)))
        made["entries"] = {i: n for i, n in made["entries"].items() if i in now}
        return made

    def _resize(self, made: dict, name: str, old: str, body: dict, by_person: bool) -> bool:
        """When only named sizes differ, set them in the steps too. False when it is more than that."""
        was, now = ({d["name"]: d["value"] for d in scripts.dimensions(code)} for code in (old, body["code"]))
        changed = {n: (was[n], now[n]) for n in was if n in now and was[n] != now[n]}
        steps = list(made["steps"])
        for size, (_, value) in changed.items():
            for number in reversed(range(len(steps))):
                if any(d["name"] == size for d in scripts.dimensions(steps[number])):
                    steps[number] = scripts.set_dimension(steps[number], size, value)[0]
                    break
        if not changed or _text(self.script(steps, [name])) != _text(body["code"]):
            return False
        for other, theirs in made["entries"].items():
            if theirs != name and self.script(made["steps"], [theirs]) != self.script(steps, [theirs]):
                self.behind.append(theirs)
        made["steps"] = steps
        for size, (before, after) in changed.items():
            if by_person:
                made["hand"][size] = {"was": before, "now": after}
            else:
                made["hand"].pop(size, None)
        return True

    def keep_session(self, state: dict, hand: dict | None = None):
        """Save the steps, the spec and the sizes set by hand for the document as it is now."""
        ids = {b["name"]: b["id"] for b in self.document.bodies}
        made = {"steps": state["steps"], "hand": self.made["hand"] if hand is None else hand,
                "entries": {b["id"]: b["entry"] for b in state["bodies"] if b.get("entry")},
                "spec": {ids[name]: wanted for name, wanted in state["spec"].items() if name in ids}}
        self._save(made)

    def adopt_own(self):
        """After an op of the agent's own: the sizes it changed are not ones a person set."""
        self.rev = self.document.rev
        self._save(self._catch_up(by_person=False))

    def _save(self, made: dict):
        key, notes = self._key(), self.notes
        hashes = [_digest(step) for step in made["steps"]]
        notes["texts"].update(zip(hashes, made["steps"]))
        notes["sessions"].pop(key, None)
        notes["sessions"][key] = {**made, "steps": hashes}
        notes["last"] = key
        while len(notes["sessions"]) > SESSIONS_CAP:
            notes["sessions"].pop(next(iter(notes["sessions"])))
        used = {h for s in notes["sessions"].values() for h in s["steps"]}
        notes["texts"] = {h: t for h, t in notes["texts"].items() if h in used}
        self._write()
        self._read()

    def _write(self):
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        with open(self.file + ".new", "w", encoding="utf-8") as stream:
            json.dump(self.notes, stream)
        os.replace(self.file + ".new", self.file)

    # -- changing the document ----------------------------------------------------------------
    def send(self, ops: list[dict], label: str) -> dict:
        """The changes as one step of the document's history, made by the running service when there
        is one, else here. Refused as a whole when someone else was faster."""
        one = ops[0] if len(ops) == 1 else {"op": "batch", "args": {"ops": ops}}
        try:
            reply = link.op(self.document, self.project, one, label[:120], self.rev)
        except documents.Conflict:
            raise InputError("someone changed the project while this ran, so nothing of yours was changed",
                             hint="Call gary_open to see it as it is now, then send your step again.") from None
        self.document.refresh()
        self.rev = self.document.rev
        return reply

    def try_out(self, op: str, body_id: str | None, args: dict) -> list[tuple[str, str]]:
        """Build a change without saving it. Returns (body id, shape key) of what it would change."""
        reply = self.document.op(op, body_id, args, actor="agent", preview=True)
        out = []
        for entry in reply["bodies"]:
            shape = self.document._previews[entry["preview"]]["shape"] if entry.get("preview") else None
            if shape is not None:
                where = next(b["transform"] for b in reply["doc"]["bodies"] if b["id"] == entry["id"])
                if where != documents.STILL:
                    from forma_cad import bodies
                    shape = bodies.place(shape, where)
                out.append((entry["id"], self.put(shape)))
        return out

    # -- versions -----------------------------------------------------------------------------
    def _steps(self) -> list[dict]:
        return self.document.steps[:self.document.at + 1]

    def find(self, wanted) -> tuple[dict, list[dict]]:
        """(step, its bodies) of a version by number or by snapshot name."""
        if wanted in self.notes["snapshots"]:
            saved = self.notes["snapshots"][wanted]
            return saved, copy.deepcopy(saved["bodies"])
        number = str(wanted).lstrip("rv")
        for step in self._steps():
            if number == str(step["rev"]):
                return step, self.document._state(step)
        revs = [step["rev"] for step in self._steps()]
        raise InputError(f"there is no snapshot or version {wanted!r}",
                         hint=f"Snapshots: {', '.join(self.notes['snapshots']) or 'none yet'}. Versions: {revs[0]} to {revs[-1]}; "
                              "a version you undo or redo to gets a new number, and gary_history lists them.")

    def view(self, bodies: list[dict]) -> list[dict]:
        return [self._view(body, {}) for body in bodies]

    def snapshot(self, name: str):
        """A copy of its own, so it is still there when the steps after it are gone."""
        self.notes["snapshots"][name] = {"rev": self.rev, "bodies": copy.deepcopy(self.document.bodies), "session": self.made}
        self._write()

    def restore(self, wanted):
        """Make the bodies as they were then. A new step, so what came in between is not lost."""
        step, state = self.find(wanted)
        what = repr(wanted) if wanted in self.notes["snapshots"] else f"version {step['rev']}"
        document = self.document
        if state == document.bodies:
            return
        there = next((one for one in self._steps() if one["rev"] == step["rev"] and document._state(one) == state), None)
        if there:
            self.send([{"op": "restore", "args": {"rev": there["rev"]}}], f"Went back to {what}")
        else:                              # a snapshot of a step that is no longer in the history
            with document.turn():
                if document.rev != self.rev:
                    raise InputError("someone changed the project just now", hint="Call gary_open to see it, then try again.")
                change = documents._Change(document)
                change.bodies = state
                document._commit(change, "agent", f"Went back to {what}")
            self.rev = document.rev
        if step.get("session") and not self._load(self._key()):
            self._save(step["session"])
        self._read()

    def travel(self, op: str):
        self.send([{"op": op, "args": {}}], "")
        self._read()

    # -- what others did ----------------------------------------------------------------------
    def seen(self) -> dict:
        step = self.document.steps[self.document.at]
        return {"rev": self.document.rev, "at": max(s["at"] for s in self.document.steps), "here": step["at"]}

    def _news(self, seen: dict | None) -> str:
        """What others changed since this agent's last call, in one line. Empty when nothing."""
        steps = self._steps()
        if seen is None:
            mine = [n for n, step in enumerate(steps) if step["actor"] == "agent"]
            if not mine:
                return ""
            later = steps[mine[-1] + 1:]
        else:
            if self.document.rev == seen["rev"]:
                return ""
            later = [step for step in steps if step["rev"] > seen["rev"] and step["at"] > seen["at"]]
        said = [(step["actor"], step["label"][:1].lower() + step["label"][1:]) for step in later]
        if seen is not None and steps[-1]["at"] <= seen["at"]:
            said.append(("person", f"went back to {steps[-1]['label']!r}"))
        if not said:
            return ""
        who = " and ".join(dict.fromkeys({"person": "a person", "agent": "another agent"}[actor] for actor, _ in said))
        words = [label for _, label in said]
        many = f" (and {len(words) - 5} changes before that)" if len(words) > 5 else ""
        return f"since your last call {who} {'; '.join(words[-5:])}{many}"


def _variable(name: str, taken) -> str:
    """A body's name as a name in the code."""
    base = re.sub(r"\W+", "_", name).strip("_").lower() or "part"
    base = f"part_{base}" if base[0].isdigit() else base
    free, number = base, 2
    while free in taken:
        free, number = f"{base}_{number}", number + 1
    return free


def find_body(state: dict, wanted: str) -> dict:
    """A body by id or name; the only one when none is named."""
    bodies = state["bodies"]
    if not wanted and len(bodies) == 1:
        return bodies[0]
    for body in bodies:
        if wanted in (body["id"], body["name"]):
            return body
    if not bodies:
        raise InputError("this project has no part yet", hint="Build one with gary_run, or gary_edit body.add.")
    have = ", ".join(f"{b['id']} ({b['name']})" for b in bodies)
    raise InputError(f"there is no body {wanted!r}" if wanted else "say which body", hint=f"Bodies: {have}.")
