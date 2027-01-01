"""What the eight core tools do. Runs in the warm CAD process; forma_mcp/tools/core.py calls it.

Every function answers {"reply": {...}, "pictures": [path, ...]}. Replies are short on purpose:
what changed, what it measures, what is wrong, and what to do next.
"""
from __future__ import annotations

import os
import re

import numpy as np

from forma_cad import checks, document as documents
from forma_cad.errors import OpError
from . import codeline, facts as measure, labels, link, picture, session, spec as specs
from .explain import CodeError, hint_for
from .store import Store, find_body, names, own_script, target_of

PALETTE = [(196, 203, 212), (150, 190, 220), (222, 196, 150), (170, 208, 170), (214, 170, 176), (190, 180, 220)]
PAGE = 25
CODE_PAGE = 3600        # characters of a script in one reply, about 1,200 tokens
SHEET = (820, 640)


class Refused(RuntimeError):
    """Something the agent can put right. `detail` is the reply."""

    def __init__(self, message, **detail):
        super().__init__(message)
        self.detail = {"error": message, **{k: v for k, v in detail.items() if v not in (None, "", [], {})}}
        self.pictures = detail.pop("pictures", [])
        self.detail.pop("pictures", None)


def answer(name: str, arguments: dict, seen: dict | None = None) -> dict:
    """One tool call. Failures become a reply that says what to change. `seen` is the document as the
    agent last heard of it; what others changed since then is told before anything else happens."""
    store, pictures = None, []
    try:
        if name == "find" or not arguments.get("project"):
            reply, pictures = _TOOLS[name](**arguments)
        else:
            store = Store(arguments["project"], seen)
            if store.news and (name in ("run", "edit") or name == "history" and arguments.get("do") in ("undo", "redo", "goto")):
                raise _told_first(store)
            reply, pictures = _TOOLS[name](store, **{k: v for k, v in arguments.items() if k != "project"})
            if store.news:
                reply = {"changed_by_others": store.news, **reply}
        reply = {"ok": True, **reply}
    except Refused as error:
        reply, pictures = {"ok": False, **error.detail}, error.pictures
    except CodeError as error:
        reply = {"ok": False, **Refused(str(error), source=error.detail.get("source"), hint=error.detail.get("hint"),
                                        kept="Nothing changed; send the corrected step.").detail}
    except (RuntimeError, ValueError, OSError) as error:    # OpError and InputError are RuntimeErrors
        reply = {"ok": False, **Refused(str(error), hint=getattr(error, "hint", None) or hint_for(str(error))).detail}
    return {"reply": reply, "pictures": pictures, "seen": store.seen() if store else seen}


def _told_first(store: Store) -> Refused:
    """The agent planned its change before it knew of this one. It gets to look first."""
    state, detail = store.state, {}
    if state["bodies"]:
        detail = {**_bodies(store, state["bodies"]), "pictures": [_sheet(store, state["bodies"], "sheet")]}
    if store.behind:
        detail["also"] = f"{', '.join(store.behind)} uses the same size and follows it at your next step"
    return Refused(store.news[:1].upper() + store.news[1:], kept="Your call has changed nothing yet.",
                   hint="Send it again if it still fits; numbers set by hand are kept.", **detail)


# ------------------------------------------------------------------------------ shared
def _mm(values) -> str:
    return " x ".join(f"{v:g}" for v in np.round(np.asarray(values, dtype=float), 2) + 0.0)


def _holes(groups) -> str:
    return ", ".join(f"{g['count']} x d{g['diameter']:g}" for g in groups)


_known: dict[str, dict] = {}            # facts by shape key: the same shape is measured once
_walls: dict[str, dict | None] = {}


def _facts(store: Store, key: str) -> dict:
    if key not in _known:
        _known[key] = measure.facts(store.get(key))
    return _known[key]


def _wall(store: Store, key: str) -> dict | None:
    if key not in _walls:
        _walls[key] = measure.walls(_mesh(store, key))
    return _walls[key]


_meshes: dict[str, picture.Mesh] = {}


def _mesh(store: Store, key: str) -> picture.Mesh:
    if key not in _meshes:
        while len(_meshes) > 20:
            _meshes.pop(next(iter(_meshes)))
        _meshes[key] = picture.mesh_of_shape(store.get(key))
    return _meshes[key]


def _describe(store: Store, body: dict) -> dict:
    f = _facts(store, body["shape"])
    return {"id": body["id"], "name": body["name"], "size": _mm(f["size"]), "volume": round(f["volume"], 1),
            "solids": f["solids"], "faces": f["faces"], **({"holes": _holes(f["holes"])} if f["holes"] else {}),
            **({"edits": body["edits"]} if body["kind"] in ("features", "mesh") else {}),
            **({"scan": f["scan"]} if "scan" in f else {}),
            **({"moved": body["moved"]} if body["moved"] else {}), **({"hidden": True} if body["hidden"] else {}),
            **({} if f["valid"] else {"valid": False})}


def _rows(store: Store, state: dict, body: dict) -> list[dict]:
    wanted = state["spec"].get(body["name"])
    if not wanted:
        return []
    wall = _wall(store, body["shape"]) if "wall_min" in wanted else None
    return specs.check(wanted, _facts(store, body["shape"]), wall)


def _spec_lines(store: Store, state: dict) -> dict:
    lines = {b["name"]: specs.summary(_rows(store, state, b)) for b in state["bodies"] if state["spec"].get(b["name"])}
    return {"spec": lines if len(lines) > 1 else next(iter(lines.values()))} if lines else {}


def _place(store: Store, name: str) -> str:
    path = os.path.join(store.dir, "pictures")
    os.makedirs(path, exist_ok=True)
    return os.path.join(path, name + ".png")


def _body_mesh(store: Store, bodies: list[dict]):
    if len(bodies) == 1:
        return _mesh(store, bodies[0]["shape"]), None
    return picture.joined([_mesh(store, b["shape"]) for b in bodies]), PALETTE


def _fine(store: Store, bodies: list[dict], tolerance: float):
    """For a close look: round things stay round."""
    meshes = [picture.mesh_of_shape(store.get(b["shape"]), max(0.002, tolerance)) for b in bodies]
    return (meshes[0], None) if len(meshes) == 1 else (picture.joined(meshes), PALETTE)


def _sheet(store: Store, bodies: list[dict], name: str) -> str:
    mesh, colours = _body_mesh(store, bodies)
    return picture.save(picture.sheet(mesh, " + ".join(b["name"] for b in bodies)[:60], size=SHEET,
                                      colours=_cycle(colours, len(bodies))), _place(store, name))


def _cycle(colours, count):
    return [colours[i % len(colours)] for i in range(count)] if colours else None


def _differences(before: dict, after: dict) -> list[str]:
    """What is not the same between two sets of facts, in words."""
    out = []
    if any(abs(a - b) > 0.005 for a, b in zip(before["size"], after["size"])):
        out.append(f"size {_mm(before['size'])} -> {_mm(after['size'])}")
    if abs(before["volume"] - after["volume"]) > max(0.05, before["volume"] * 1e-6):
        share = 100 * (after["volume"] - before["volume"]) / before["volume"] if before["volume"] else 0
        out.append(f"volume {before['volume']:.1f} -> {after['volume']:.1f} ({share:+.1f} %)")
    if before["solids"] != after["solids"]:
        out.append(f"solids {before['solids']} -> {after['solids']}")
    old, new = ({g["diameter"]: g["count"] for g in f["holes"]} for f in (before, after))
    for d in sorted(set(old) | set(new)):
        if old.get(d, 0) != new.get(d, 0):
            out.append(f"holes d{d:g}: {old.get(d, 0)} -> {new.get(d, 0)}")
    return out


# ------------------------------------------------------------------------------ open
def open_project(store: Store | None = None, project: str = "", show: str = "", page: int = 1):
    if store is None:
        every = names()
        return {"projects": every[(page - 1) * PAGE:page * PAGE], "total": len(every),
                **({"next": f"page={page + 1}"} if len(every) > page * PAGE else {}),
                "hint": "Give a project name to open it. A new name makes a new project."}, []
    new = not store.exists
    if new:
        os.makedirs(store.dir, exist_ok=True)
    state = store.state
    if show == "code":
        entries = [b["entry"] for b in state["bodies"] if b["entry"]]
        if not entries:
            raise Refused("this project has no script", hint="Its parts were drawn or brought in, or it is empty. show=\"steps\" tells how they are made.")
        pages = _code_pages(store.script(state["steps"], entries))
        if not 1 <= page <= len(pages):
            raise Refused(f"the script has no page {page}", hint=f"Use page 1 to {len(pages)}.")
        return {"rev": store.rev, "code": pages[page - 1],
                **({"page": f"{page} of {len(pages)}"} if len(pages) > 1 else {}),
                **({"next": f"page={page + 1}"} if page < len(pages) else {})}, []
    if show == "steps":
        from forma_cad import hands
        pages = _code_pages("\n\n".join(f"{b['name']}, id {b['id']}. {hands.describe(store.document, b['id'])}" for b in store.document.bodies) or "Nothing yet.")
        if not 1 <= page <= len(pages):
            raise Refused(f"the steps have no page {page}", hint=f"Use page 1 to {len(pages)}.")
        return {"rev": store.rev, "steps": pages[page - 1], **({"page": f"{page} of {len(pages)}"} if len(pages) > 1 else {}), **({"next": f"page={page + 1}"} if page < len(pages) else {})}, []
    if show not in ("", "code", "steps"):
        raise Refused(f"show can be \"code\", \"steps\" or empty, not {show!r}")
    reply = {"project": store.project, "new": True} if new else {"project": store.project, "rev": store.rev}
    reply.update(_bodies(store, state["bodies"]))
    reply.update(_spec_lines(store, state))
    if store.notes["snapshots"]:
        reply["snapshots"] = list(store.notes["snapshots"])
    other = _older_files(store)
    if other:
        reply["other_files"] = other
    if not state["bodies"]:
        reply["next"] = "Build with gary_run: build123d code, one step at a time. The part is the variable `part`."
        return reply, []
    return reply, [_sheet(store, state["bodies"], "sheet")]


def _code_pages(code: str) -> list[str]:
    """Whole lines, so the pages put together are the script again."""
    pages = [""]
    for line in code.splitlines(keepends=True):
        if pages[-1] and len(pages[-1]) + len(line) > CODE_PAGE:
            pages.append("")
        pages[-1] += line
    return pages


def _bodies(store: Store, bodies: list[dict], most: int = 10) -> dict:
    """Every body when there are few; else the first ones with their numbers, and the names of the rest."""
    rest = [b["name"] for b in bodies[most:]]
    out = {"bodies": [_describe(store, b) for b in bodies[:most]]}
    if rest:
        out["more_bodies"] = f"{len(rest)} more: {', '.join(rest[:20])}{', ...' if len(rest) > 20 else ''}. gary_check with a body gives its numbers"
    return out


def _short_results(results: list[dict], most: int = 10) -> dict:
    """What is wrong first. When the list is long, what is right is counted instead of listed."""
    if len(results) <= most:
        return {"results": results}
    wrong = [r for verdict in ("fail", "unknown") for r in results if r["verdict"] == verdict]
    right: dict[str, int] = {}
    for row in results:
        if row["verdict"] == "pass":
            right[row["check"]] = right.get(row["check"], 0) + 1
    out = {"results": wrong[:most], "passed": right}
    if len(wrong) > most:
        out["not_shown"] = f"{len(wrong) - most} more that fail or are unknown"
    return {**out, "hint": "Give a body for all of its numbers."}


def _older_files(store: Store) -> list[str]:
    place = os.path.join(store.dir, "STEP")
    return [os.path.join(place, f) for f in sorted(os.listdir(place)) if f.lower().endswith((".step", ".stl")) and f != store.project + ".step"][:10] \
        if os.path.isdir(place) else []


# ------------------------------------------------------------------------------ run
def _script(store: Store, state: dict) -> str | None:
    """Where the script is: the file, or the folder when each body has its own."""
    files = [own["script"] for b in store.document.bodies if (own := own_script(b))]
    return store.document.path(files[0] if len(files) == 1 else "source") if files else None


def _still_solid(value) -> bool:
    from build123d import ShapeList
    return session.is_part(value) or isinstance(value, ShapeList) and any(session.is_part(item) for item in value)


def _wanted_names(state, code, results, bodies) -> list[str]:
    """Which variables are the parts: the ones asked for, else the ones kept so far and changed by
    this step, else `part`, else the last shape made."""
    made = session.made(code, results)
    if bodies:
        wanted = [b.strip() for b in bodies.split(",") if b.strip()]
        for name in wanted:
            if name not in results or not session.is_part(results[name]):
                raise Refused(f"there is no solid called {name!r} after this step",
                              hint=f"Solids made here: {', '.join(made) or 'none'}. Each name in bodies is a variable in the code.")
        return wanted
    kept = [b["entry"] for b in state["bodies"] if b["entry"]]
    if kept:
        return [name for name in kept if name in results and session.is_part(results[name])]
    for name in ("part", "result"):
        if name in results and session.is_part(results[name]):
            return [name]
    return made[-1:]


def run(store: Store, code: str = "", bodies: str = "", expected: dict | None = None, snapshot: str = "", restore: str = "", label: str = ""):
    session.checked(code)
    notes = []
    if restore:
        store.restore(restore)
        notes.append(f"restored {restore!r}")
    state = store.state
    if not code.strip():
        if expected:
            _set_spec(state, expected, bodies)
            store.keep_session(state)
        elif not (restore or snapshot):
            raise Refused("send code to run", hint="Or restore=\"<snapshot>\" to go back to one.")
        return _done(store, store.state, [], snapshot, notes, "")
    accepted = store.state
    code, hand, held = session.hold(code, store.made["hand"])
    notes += held
    if "gen_step" in session._bound(session.ast.parse(code)):
        code = session.as_step(code, "part")
    results, printed = session.step(store.project, state["steps"], code, store.dir)
    try:
        wanted = _wanted_names(state, code, results, bodies)
        state["steps"] = session.prune(state["steps"] + [session.tidy(session.one_per_line(code))], {n for n in results if n not in results["__given__"]})
        set_now = session._bound(session.ast.parse(code))
        gone = [b["name"] for b in accepted["bodies"] if b["entry"] in set_now and not _still_solid(results.get(b["entry"]))]
        if gone:
            raise Refused(f"nothing is left of {', '.join(gone)} after this step", kept=f"The accepted part is still version {store.rev}.",
                          hint="A cut took all of it away, or the name now holds something that is not a solid. To delete a body, use gary_edit body.delete.")
        ops, changed = _changes(store, state, results, wanted)
        if expected:
            _set_spec(state, expected, bodies)
        problems = []
        for body, old in changed:
            problems += _verdict(store, accepted, state, body, old)
        if problems:
            raise _refusal(store, changed, problems, printed)
        if ops:
            store.send(ops, label or _label_of(code))
            _same_as_built(store, state, changed)
    except Exception:
        session.refuse(results)
        raise
    session.keep(store.project, state["steps"], results)
    store.keep_session(state, hand)
    other = [n for n in session.made(code, results) if n not in {b["entry"] for b in state["bodies"]}]
    if other and not changed:
        notes.append(f"no body changed; {', '.join(other)} can be used in the next step, or kept with bodies=\"{other[-1]}\"")
    if not changed:
        notes += _still_built_with(state, code, results)
    before = {b["id"]: b["shape"] for b in accepted["bodies"]}
    return _done(store, store.state, [b["id"] for b, _ in changed], snapshot, notes, printed, _all_differences(store, before))


def _still_built_with(state, code, results) -> list[str]:
    """`width = 80` by itself sets a name for later steps. It does not change what was built with the old number."""
    from forma_cad import scripts
    set_now, said = session._bound(session.ast.parse(code)), {}
    for body in state["bodies"]:
        for size in scripts.dimensions(body["code"] or ""):
            name, new = size["name"], results.get(size["name"])
            if name in set_now and isinstance(new, (int, float)) and abs(new - size["value"]) > 1e-9:
                said.setdefault(name, f"{body['name']} is still built with {name} = {size['value']:g}. To change the part, use gary_edit "
                                      f'script.set {{"dimension": "{name}", "value": {new:g}}}')
    return list(said.values())


def _changes(store, state, results, wanted) -> tuple[list[dict], list[tuple]]:
    """What has to change in the document: (the ops, [(body as it would be, body as it is)])."""
    from .kernel import as_shape
    ops, changed = [], []
    for name in wanted:
        old = next((b for b in state["bodies"] if b["entry"] == name), None)
        script = store.script(state["steps"], [name])
        if old and old["code"] == script:
            continue
        body = old if old else {"id": None, "name": _free_name(state, name), "kind": "script", "entry": name, "edits": [], "moved": None, "hidden": False}
        before = dict(old) if old else None
        if body["edits"]:              # steps by hand stand on it, and they belong to the part as well
            body.update(shape=store.try_out("script.set", body["id"], {"code": script})[0][1], code=script)
        else:
            shape = as_shape(results[name])
            if body["moved"]:
                from forma_cad import bodies
                shape = bodies.place(getattr(shape, "wrapped", shape), body["moved"])
            body.update(shape=store.put(shape), code=script)
        if old:
            ops.append({"op": "script.set", "body": old["id"], "args": {"code": script}})
        else:
            state["bodies"].append(body)
            ops.append({"op": "body.add", "args": {"name": body["name"], "script": script, "entry": "gen_step"}})
        changed.append((body, before))
    return ops, changed


def _free_name(state, name: str) -> str:
    taken, number, free = {b["name"] for b in state["bodies"]}, 2, name
    while free in taken:
        free, number = f"{name}-{number}", number + 1
    return free


def _same_as_built(store, state, changed):
    """The document built the script by itself, from nothing. It must be the part that was just checked."""
    now = store.document.bodies
    fresh = iter(b["id"] for b in now[len(now) - sum(1 for b, _ in changed if b["id"] is None):])
    for body, _ in changed:
        body["id"] = body["id"] or next(fresh)
        view = store.view([b for b in now if b["id"] == body["id"]])[0]
        differs = _differences(_facts(store, body["shape"]), _facts(store, view["shape"]))
        if differs:
            store.send([{"op": "undo", "args": {}}], "")
            raise Refused(f"the script of {body['name']}, run from the start, gives another part than your steps did: {'; '.join(differs)}",
                          kept="Nothing changed.", hint="Do not change objects in place or use random numbers; give each result a name.")


def _label_of(code: str) -> str:
    said = next((line.strip("# ").strip() for line in code.splitlines() if line.strip().startswith("#")), "") or code.strip().splitlines()[0]
    return said[:1].upper() + said[1:]


def _all_differences(store, before: dict[str, str]) -> list[str]:
    bodies = store.state["bodies"]
    out = []
    for body in bodies:
        if before.get(body["id"]) not in (None, body["shape"]):
            words = _differences(_facts(store, before[body["id"]]), _facts(store, body["shape"]))
            out += [f"{body['name']}: {w}" if len(bodies) > 1 else w for w in words]
    return out


def _set_spec(state, expected, bodies):
    """`expected` for one body, or {body name: {...}, ...}."""
    names_ = {b["name"] for b in state["bodies"]} | {n.strip() for n in bodies.split(",") if n.strip()}
    if expected and set(expected) <= names_ and all(isinstance(v, dict) for v in expected.values()):
        per = expected
    else:
        mine = [n.strip() for n in bodies.split(",") if n.strip()] or [b["name"] for b in state["bodies"]]
        if len(mine) != 1:
            raise Refused("say which body the spec is for", hint=f'Such as expected={{"{(mine or ["part"])[0]}": {{"size": [60, 40, 10]}}}}.')
        per = {mine[0]: expected}
    for name, given in per.items():
        state["spec"][name] = specs.merged(state["spec"].get(name, {}), given)


def _verdict(store, accepted, state, body, old) -> list[str]:
    """Why this result must not replace the accepted part. Empty when it may."""
    now, problems = _facts(store, body["shape"]), []
    was = _facts(store, old["shape"]) if old and "scan" in now else None          # a scan may come with loose bits, or open
    allowed = state["spec"].get(body["name"], {}).get("solids", 1)
    if now["solids"] != allowed and not (was and now["solids"] <= was["solids"]):
        problems.append(f"{body['name']} is {now['solids']} separate solids, not {allowed}" if now["solids"] else f"{body['name']} has no solid")
    if not now["valid"] and (not was or was["valid"]):
        problems.append(f"{body['name']} is not a valid solid (the kernel's own check fails)")
    if old:
        lost = specs.broken(_rows(store, accepted, old), _rows(store, state, body))
        problems += [f"{body['name']}: {r['item']} was right and is now {specs._text(r['got'])}, wanted {specs._text(r['want'])}" for r in lost]
    return problems


def _refusal(store, tries, problems, printed):
    body, old = next(((b, o) for b, o in tries if o), tries[0])
    detail = {"refused": _describe(store, body), "printed": printed.strip()[-400:]}
    store.refuse(body)
    if any("separate solids" in p for p in problems):
        detail["hint"] = ("Shapes that only touch at an edge, or not at all, stay separate: let them overlap. "
                          "If separate pieces are meant, set expected={\"solids\": n} or keep each as its own body.")
    else:
        detail["hint"] = "Fix the step and send it again. If the change is meant, send the new numbers in expected."
    if not old:
        return Refused("; ".join(problems), kept="Nothing was kept.", pictures=[_sheet(store, [body], "refused")], **detail)
    detail["accepted"] = _describe(store, old)
    detail["differs"] = _differences(_facts(store, old["shape"]), _facts(store, body["shape"]))
    page, gone, came = labels.side_by_side(_mesh(store, old["shape"]), _mesh(store, body["shape"]), ("accepted", "refused"))
    path = picture.save(page, _place(store, "refused"))
    return Refused("; ".join(problems), kept=f"The accepted part is still version {store.rev}.", pictures=[path], **detail)


def _done(store, state, changed, snapshot, notes, printed, differences=()):
    if snapshot:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 _.-]{0,39}", snapshot):
            raise Refused(f"{snapshot!r} is not a snapshot name", hint="Start with a letter; letters, digits, spaces, _ . - are fine.")
        store.snapshot(snapshot)
        notes.append(f"snapshot {snapshot!r} is version {store.rev}")
    bodies = state["bodies"]
    reply = {"rev": store.rev, **_bodies(store, [b for b in bodies if b["id"] in changed or not changed])}
    if differences:
        reply["changed"] = list(differences)
    reply.update(_spec_lines(store, state))
    if printed.strip():
        reply["printed"] = printed.strip()[-600:]
    if notes:
        reply["notes"] = notes
    if not bodies:
        return reply, []
    path = _sheet(store, bodies, "sheet")
    script = _script(store, state)
    if script:
        reply["script"] = script
    reply["step"] = store.step_file()       # every body, standing where it stands
    return reply, [path]


# ------------------------------------------------------------------------------ edit
OPS = {"feature.add": ("type", "params", "mode", "transform", "target", "name"), "feature.update": ("id", "params", "transform", "mode", "name", "suppressed"),
       "feature.delete": ("id",), "script.set": ("dimension", "value"), "body.add": ("name", "feature", "file"),
       "body.update": ("name", "color", "visible", "transform"), "body.delete": (), "body.combine": ("with", "mode", "keep"),
       "body.split": ("normal", "at", "pieces", "pins"), "steps": ("steps",)}


def edit(store: Store, op: str, body: str = "", args: dict | None = None, expected: dict | None = None, label: str = ""):
    from forma_cad.catalogue import check_keys
    args = {} if args is None else args
    if op not in OPS:
        raise Refused(f"there is no op {op!r}", hint=f"Use one of {', '.join(OPS)}; undo and goto are in gary_history.")
    if not isinstance(args, dict):
        raise Refused("args must be an object", hint=f"{op} takes {', '.join(OPS[op]) or 'none'}.")
    check_keys(args, OPS[op], op)
    state = store.state
    item = None if op == "body.add" else find_body(state, body)
    if item and next(one for one in store.document.bodies if one["id"] == item["id"])["locked"]:
        raise Refused(f"{item['name']} is locked, so it stays as it is", hint="Only the person can unlock it. Say so.")
    if op == "steps":
        from forma_cad import hands
        one = hands.plan(store.document, item["id"], args.get("steps"))[1]
        if expected and any(step["do"] == "split" for step in args["steps"]):
            raise Refused("a split takes no expected numbers", hint="Send them for each piece afterwards, with gary_run or the next edit.")
        op, args, label = one["op"], one["args"], label or f"{len(args['steps'])} changes to {item['name']}"
    elif op == "feature.add" and item["kind"] == "script":
        return _edit_code(store, state, item, args, expected, label)
    elif op in ("feature.update", "feature.delete") and item["kind"] not in ("features", "mesh"):
        raise Refused(f"{item['name']} is made by {'code' if item['kind'] == 'script' else 'a file'}, so it has no edits to change",
                      hint="Change one of its sizes with script.set, send a step with gary_run, or undo with gary_history."
                      if item["kind"] == "script" else "Add an edit with feature.add first.")
    elif op == "body.add" and args.get("file"):
        return _bring_in(store, state, args)
    elif op == "body.add":
        feature = args.get("feature")
        if not isinstance(feature, dict) or "type" not in feature:
            raise Refused("body.add needs a feature or a file", hint='Such as {"feature": {"type": "box", "params": {"size": [40, 20, 5]}}}, or {"file": "/full/path/part.step"}.')
        args = {"feature": feature, "name": _free_name(state, args.get("name") or "part")}
    elif op == "feature.add":
        args = {**args, "target": target_of(args.get("type"), args.get("target"), store.document.shape(store.document.bodies[state["bodies"].index(item)]))}
        args = {k: v for k, v in args.items() if v is not None}
    elif op == "body.combine":
        others = [args.get("with")] if isinstance(args.get("with"), str) else args.get("with") or []
        args = {**args, "with": [find_body(state, other)["id"] for other in others]}
    elif op == "body.update" and args.get("name") and args["name"] != item["name"]:
        args = {**args, "name": _free_name(state, args["name"])}
    elif op == "body.split" and expected:
        raise Refused("body.split takes no expected numbers", hint="Send them for each piece afterwards, with gary_run or the next edit.")
    if expected and item:
        _set_spec(state, expected, item["name"])
    accepted, made = store.state, store.try_out(op, item and item["id"], args)
    problems, tries = [], []
    for body_id, key in made if op != "body.split" else ():      # the numbers of the spec were those of the whole part
        old = next((b for b in state["bodies"] if b["id"] == body_id), None)
        now = {**(old or {"id": body_id, "name": args.get("name"), "kind": "features", "entry": None, "edits": [], "moved": None, "hidden": False}), "shape": key}
        problems += _verdict(store, accepted, state, now, old)
        tries.append((now, old))
    if problems:
        raise _refusal(store, tries, problems, "")
    before = {b["id"]: b["shape"] for b in state["bodies"]}
    reply = store.send([{"op": op, "body": item and item["id"], "args": args}], label)
    store.adopt_own()
    if expected:
        now = store.state
        _set_spec(now, expected, item["name"] if item else args["name"])
        store.keep_session(now)
    if op == "body.split":
        now = store.state
        now["spec"].pop(next(b["name"] for b in now["bodies"] if b["id"] == item["id"]), None)
        store.keep_session(now)
    if not store.state["bodies"]:
        return {"rev": store.rev, "bodies": []}, []
    return _done(store, store.state, reply["changed"], "", [], "", _all_differences(store, before))


def _edit_code(store: Store, state: dict, item: dict, args: dict, expected: dict | None, label: str):
    """An edit on a part made by code is one more step of its code."""
    name = item["entry"]
    names_ = session.names_for(store.project, state["steps"], store.dir)
    code = codeline.lines(args.get("type"), name, args, store.document.shape(store.document.bodies[state["bodies"].index(item)]), names_)
    if type(names_[name]).__name__ == "BuildPart":
        code = f"{name} = {name}.part\n{code}"
    reply, pictures = run(store, code, expected={item["name"]: expected} if expected else None, label=label or codeline.words(code))
    return {"added_to_script": code, **reply}, pictures


def _bring_in(store: Store, state: dict, args: dict):
    """A STEP, STL or GLB file as new bodies, one for each solid in it."""
    path = args["file"]
    if args.get("feature") or not isinstance(path, str) or not os.path.isabs(path) or not os.path.isfile(path):
        raise Refused(f"there is no file {path!r}" if not args.get("feature") else "give feature or file, not both", hint="Give the full path of a STEP, STL or GLB file.")
    with open(path, "rb") as stream:
        reply = link.bring_in(store.project, os.path.basename(path), stream.read())
    if args.get("name") and len(reply["changed"]) == 1:
        store.document.refresh()
        store.rev = store.document.rev
        store.send([{"op": "body.update", "body": reply["changed"][0], "args": {"name": _free_name(state, args["name"])}}], "")
    store.document.refresh()
    store.adopt_own()
    return _done(store, store.state, reply["changed"], "", [], "")


# ------------------------------------------------------------------------------ look
def look(store: Store, body: str = "", view: str = "sheet", label: str = "", cut: str = "", zoom: str = "", compare: str = ""):
    state = store.state
    if not state["bodies"]:
        raise Refused("there is nothing to look at yet", hint="Build a part with gary_run first.")
    if compare:
        return _compare(store, state, body, compare, "iso" if view == "sheet" else view)
    bodies = [find_body(state, body)] if body or label or len(state["bodies"]) == 1 else state["bodies"]
    mesh, colours = _body_mesh(store, bodies)
    colours = _cycle(colours, len(bodies))
    title = " + ".join(b["name"] for b in bodies)[:60]
    plane, way = _cut(cut) if cut else (None, None)
    if view != "sheet":
        picture.camera_axes(view)
    if view == "sheet" and not (label or zoom or cut):
        return {"rev": store.rev, "bodies": [b["name"] for b in bodies], "size": _mm(mesh.bounds[1] - mesh.bounds[0])}, \
            [_sheet(store, bodies, "look")]
    camera = view if view != "sheet" else (way or "iso")
    reply = {"rev": store.rev, "body": title, "view": camera}
    centre = scale = None
    if zoom:
        centre, radius = _spot(store, bodies, zoom)
        scale = 640 / (4 * radius)
        mesh, _ = _fine(store, bodies, 0.4 / scale)
        reply["zoom"] = f"{_mm(centre).replace(' x ', ', ')}, about {4 * radius:g} mm across"
    size = (860, 640)
    shot = picture.draw(mesh, camera, size, colours=colours, cut=plane, centre=centre, scale=scale)
    image = picture.finished(shot)
    if label:
        reply.update(_label(store, bodies[0], mesh, shot, image, label))
    from PIL import ImageDraw
    pen = ImageDraw.Draw(image)
    if not zoom and isinstance(camera, str) and camera in picture.CAMERAS and camera != "iso" and not (cut or label):
        picture.add_dimensions(pen, shot, mesh.bounds)
    pen.text((8, 6), f"{title}   {camera}{'   cut at ' + cut if cut else ''}   {_mm(mesh.bounds[1] - mesh.bounds[0])} mm", fill=picture.INK, font=picture.font(14))
    return reply, [picture.save(image, _place(store, "look"))]


def _cut(text: str):
    """"x=10": (plane, the side to look from)."""
    match = re.fullmatch(r"\s*([xyzXYZ])\s*=\s*(-?\d+(?:\.\d+)?)\s*", text)
    if not match:
        raise Refused(f"cut {text!r} is not a plane", hint='Write an axis and a place in mm, such as "x=0" or "z=12.5".')
    axis, at = match.group(1).lower(), float(match.group(2))
    normal = {"x": (1, 0, 0), "y": (0, -1, 0), "z": (0, 0, 1)}[axis]
    return (normal, at * sum(normal)), {"x": "-30:25", "y": "-60:25", "z": "-60:55"}[axis]


def _spot(store, bodies, text: str):
    """A face, an edge or a point as (centre, radius in mm)."""
    from forma_cad import geometry
    numbers = re.findall(r"-?\d+(?:\.\d+)?", text)
    if re.fullmatch(r"\s*[fe]\d+\s*", text):
        if len(bodies) > 1:
            raise Refused("say which body that id belongs to", hint="Add body=\"<name>\".")
        shape, name = store.get(bodies[0]["shape"]), text.strip()
        if "scan" in _facts(store, bodies[0]["shape"]):
            found = next((f for f in _mesh(store, bodies[0]["shape"]).faces if f["id"] == f"o1.{name}" and "low" in f), None)
            if not found:
                raise Refused(f"a scanned shape has no {name}", hint="Label its faces to see its flat sides, or give a point.")
            low, high = found["low"], found["high"]
        elif name[0] == "f":
            info = geometry.resolve_face(shape, selector=name)
            low, high = geometry.bbox(info.face)
        else:
            info = geometry.resolve_edge(shape, selector=name)
            low, high = geometry.bbox(info.edge)
        low, high = np.asarray(low), np.asarray(high)
        return (low + high) / 2, max(2.0, float(np.linalg.norm(high - low)) / 2)
    if len(numbers) in (3, 4):
        values = [float(n) for n in numbers]
        return np.array(values[:3]), values[3] if len(values) == 4 and values[3] > 0 else 8.0
    raise Refused(f"zoom {text!r} is not a place", hint='Give a face or edge id ("f7"), or a point in mm "x,y,z" with an optional radius "x,y,z,5".')


def _label(store, body, mesh, shot, image, label) -> dict:
    from forma_cad import geometry
    shape = store.get(body["shape"])
    if label not in ("faces", "edges", "holes"):
        raise Refused(f"label {label!r} is not known", hint='Use "faces", "edges" or "holes".')
    if "scan" in _facts(store, body["shape"]) and label != "faces":
        raise Refused(f"a scanned shape has no {label} of its own", hint='Label its flat sides with "faces".')
    if label == "edges":
        spots, info = labels.edge_spots(shot, mesh), {e.ordinal: e for e in geometry.enumerate_edges(shape)}
        done = labels.write_labels(image, [(f"e{n}", spot, labels.EDGE_INK) for n, spot in sorted(spots.items())[:40]])
        words = {f"e{n}": f"{info[n].curve_type} {info[n].length:.2f} mm" for n in spots if f"e{n}" in done}
        total = len(info)
    elif label == "faces":
        spots = labels.face_spots(shot, mesh)
        done = labels.write_labels(image, [(f"f{n}", spot, labels.FACE_INK) for n, spot in sorted(spots.items())[:40]])
        info = {f["ordinal"]: f for f in mesh.faces}
        words = {f"f{n}": _face_words(info[n]) for n in spots if f"f{n}" in done}
        total = len(info)
    else:
        found = measure.holes(shape)
        spots = {}
        for hole in found:
            axis, at = np.asarray(hole["axis"]), np.asarray(hole["at"], dtype=float)
            ends = [at + axis * hole["depth"] / 2 * way for way in (1, -1)]
            near = max(ends, key=lambda p: float(shot.axes[2] @ p))
            x, y, _ = shot.project(near)[0]
            if 0 <= x < image.width and 0 <= y < image.height:
                spots[hole["face"]] = (f"{hole['face']} d{hole['diameter']:g}", (x, y, 0.0))
        spots = dict(sorted(spots.items(), key=lambda kv: int(kv[0][1:]))[:30])
        done = labels.write_labels(image, [(text, spot, labels.HOLE_INK) for text, spot in spots.values()])
        words = {h["face"]: f"d{h['diameter']:g}, {h['depth']:g} deep, at {_mm(h['at']).replace(' x ', ', ')}"
                 for h in found if h["face"] in spots and spots[h["face"]][0] in done}
        total = len(found)
    few = dict(sorted(words.items(), key=lambda kv: int(kv[0][1:])))      # exactly the labels in the picture
    reply = {label: few}
    if len(few) < total:
        reply["shown"] = f"{len(few)} of {total}; use another view, zoom or cut for the rest"
    return reply


def _face_words(face) -> str:
    way = ""
    if face.get("normal"):
        n = face["normal"]
        axis = int(np.argmax(np.abs(n)))
        way = f" facing {'+-'[n[axis] < 0]}{'xyz'[axis]}" if abs(n[axis]) > 0.999 else " sloped"
    return f"{face['surfaceType']}{way}, {face['area']:.0f} mm2"


def _compare(store, state, body, wanted, camera):
    now = find_body(state, body) if body or len(state["bodies"]) == 1 else state["bodies"][0]
    if wanted == "refused":
        tried = store.refused()
        if not tried:
            raise Refused("nothing was refused in this project")
        now = next((b for b in state["bodies"] if b["name"] == tried[0]), now)
        old, new, titles = now["shape"], tried[1], (f"version {store.rev}", "refused")
    else:
        step, bodies = store.find(wanted)
        rev = step["rev"]
        then = next((b for b in store.view(bodies) if b["id"] == now["id"]), None)
        if then is None:
            raise Refused(f"{now['name']} was not there in version {rev}")
        old, new, titles = then["shape"], now["shape"], (f"version {rev}", f"version {store.rev}")
    page, gone, came = labels.side_by_side(_mesh(store, old), _mesh(store, new), titles, camera=camera)
    return {"body": now["name"], "compared": list(titles),
            "changed": _differences(_facts(store, old), _facts(store, new)) or ["nothing that can be measured"],
            **({"new_faces": [f"f{n}" for n in came[:20]]} if came else {})}, [picture.save(page, _place(store, "compare"))]


# ------------------------------------------------------------------------------ check
KINDS = ("sizes", "spec", "walls", "overhang", "fit")


def check(store: Store, body: str = "", kinds: str = ""):
    state = store.state
    bodies = [find_body(state, body)] if body else state["bodies"]
    if not bodies:
        raise Refused("there is nothing to check yet", hint="Build a part with gary_run first.")
    asked = [k.strip() for k in kinds.split(",") if k.strip()] or [k for k in KINDS if k != "fit" or len(state["bodies"]) > 1]
    for kind in asked:
        if kind not in KINDS:
            raise Refused(f"there is no check {kind!r}", hint=f"Use any of {', '.join(KINDS)}.")
    results = []
    for item in bodies:
        name = {"body": item["name"]} if len(state["bodies"]) > 1 else {}
        f = _facts(store, item["shape"])
        for kind in asked:
            if kind == "sizes":
                results.append({**name, "check": "sizes", "verdict": "pass" if f["valid"] and f["solids"] else "fail",
                                "size": _mm(f["size"]), "from": _mm(f["min"]).replace(" x ", ", "), "volume": round(f["volume"], 1),
                                "solids": f["solids"], "holes": _holes(f["holes"]) or "none", "valid": f["valid"]})
            elif kind == "spec":
                rows = _rows(store, state, item)
                verdict = "unknown" if not rows or any(r["ok"] is None for r in rows) else "pass" if all(r["ok"] for r in rows) else "fail"
                results.append({**name, "check": "spec", "verdict": verdict, "summary": specs.summary(rows) if rows else "no spec saved; send one with gary_run expected={...}"})
        printed = [k for k in asked if k in ("walls", "overhang")]
        if printed:
            results += [{**name, **row} for row in _print_checks(store, state, item, printed)]
    if "fit" in asked:
        results += _check_fit(store, state, body, asked=bool(kinds.strip()))
    return {"rev": store.rev, **_short_results(results),
            "verdict": "fail" if any(r["verdict"] == "fail" for r in results) else "unknown" if any(r["verdict"] == "unknown" for r in results) else "pass"}, []


def _print_checks(store, state, item, kinds) -> list[dict]:
    """Walls and overhangs of one body, as the studio reports them."""
    out = []
    for found in checks.run(store.document, kinds, [item["id"]])["results"]:
        row = _told(found, [item])
        least = state["spec"].get(item["name"], {}).get("wall_min")
        if row["check"] == "walls" and row["verdict"] == "fail" and least and all(p["value"] >= least - 0.01 for p in found["places"]):
            row = {"check": "walls", "verdict": "pass", "summary": f"The thinnest wall is {min(p['value'] for p in found['places']):g} mm, and the spec allows {least:g} mm."}
        out.append(row)
    return out


def _check_fit(store, state, body, asked: bool) -> list[dict]:
    """Do bodies run into each other, and is there room where one goes into another?"""
    everyone = state["bodies"]
    if len(everyone) < 2:
        return [{"check": "fit", "verdict": "unknown", "summary": "fit needs two bodies; keep both with bodies=\"base,lid\""}]
    overlap, fit = checks.run(store.document, ["interference", "fit"], [b["id"] for b in everyone])["results"]
    if body:
        chosen = find_body(state, body)["id"]
        for found in (overlap, fit):
            theirs = [p for p in found["places"] if chosen in (p["body"], p.get("other"))]
            if found["verdict"] == "fail" and not theirs:
                found.update(verdict="pass", summary=f"Nothing wrong with {body}; other bodies have a problem.")
            found["places"] = theirs
    # Bodies laid out side by side have no fit to judge. That is only worth a line when it was asked.
    return [_told(overlap, everyone), *([_told(fit, everyone)] if asked or fit["verdict"] != "unknown" else [])]


def _told(found: dict, everyone: list[dict]) -> dict:
    """A result of forma_cad.checks in few words, its places where the document has them."""
    names, moved = {b["id"]: b["name"] for b in everyone}, {b["id"]: b["moved"] for b in everyone}
    rows = []
    for place in found["places"][:5]:
        at = np.array(place["at"], dtype=float)
        if moved.get(place["body"]):
            at = np.array(documents.rotation(moved[place["body"]]["rot"])) @ at + moved[place["body"]]["pos"]
        between = {"bodies": f"{names[place['body']]} / {names[place['other']]}"} if place.get("other") else {}
        rows.append({**between, "at": measure.round_list(at.tolist()), "note": place["note"]})
    more = len(found["places"]) - len(rows)
    said = found["summary"] if len(found["summary"]) <= 300 else found["summary"][:300].rsplit(" ", 1)[0] + " ..."
    usual = found["kind"] == "fit" and found["verdict"] == "fail"
    return {"check": "overlap" if found["kind"] == "interference" else found["kind"], "verdict": found["verdict"], "summary": said,
            **({"places": rows} if rows else {}), **({"more_places": more} if more > 0 else {}),
            **({"hint": f"{checks.printers.CLEARANCE_MM:g} mm on each side is what a printed part needs to go in by hand. A press fit may be tighter on purpose."} if usual else {})}


# ------------------------------------------------------------------------------ history
def history(store: Store, do: str = "list", version: str = "", page: int = 1):
    if do == "list":
        steps = store.document.history()["steps"]
        at = {step["rev"]: step["bodies"] for step in steps}
        named = {}
        for name, saved in store.notes["snapshots"].items():
            named.setdefault(saved["rev"] if saved["rev"] in at else None, []).append(name)
        undone = len(store.document.steps) - 1 - store.document.at
        return {"now": store.rev, "versions": [
            {"rev": step["rev"], "by": step["actor"], "label": step["label"], **({"snapshot": named[step["rev"]]} if step["rev"] in named else {})}
            for step in steps[(page - 1) * PAGE:page * PAGE]],
            **({"next": f"page={page + 1}"} if len(steps) > page * PAGE else {}),
            **({"undone": undone} if undone else {}), **({"other_snapshots": named[None]} if None in named else {})}, []
    if do == "compare":
        if not version:
            raise Refused("compare needs a version", hint="A number from the list, or a snapshot name.")
        return _compare(store, store.state, "", version, "iso")
    if do in ("undo", "redo"):
        store.travel(do)
    elif do == "goto":
        if not version:
            raise Refused("goto needs a version", hint="A number from the list, or a snapshot name.")
        store.restore(version)
    else:
        raise Refused(f"history cannot {do!r}", hint="Use list, undo, redo, goto or compare.")
    state = store.state
    if not state["bodies"]:
        return {"rev": store.rev, "bodies": []}, []
    return _done(store, state, [], "", [], "")


# ------------------------------------------------------------------------------ export
FORMATS = ("step", "stl", "3mf", "glb", "drawing", "quote")


def export(store: Store, formats: str = "step", body: str = "", folder: str = ""):
    state = store.state
    bodies = [find_body(state, body)] if body else state["bodies"]
    if not bodies:
        raise Refused("there is nothing to export yet", hint="Build a part with gary_run first.")
    asked = [f.strip().lower().lstrip(".") for f in formats.split(",") if f.strip()]
    asked = [{"dxf": "drawing", "pdf": "drawing", "stp": "step"}.get(f, f) for f in asked]
    printed = "quote" in asked
    asked = [f for f in asked if f != "quote"] + ((["stl"] if any("scan" in _facts(store, b["shape"]) for b in bodies) else ["stl", "step"]) if printed else [])
    for kind in asked:
        if kind not in FORMATS:
            raise Refused(f"there is no format {kind!r}", hint=f"Use any of {', '.join(FORMATS)}. A drawing is a DXF and a PDF.")
    if folder and not os.path.isabs(folder):
        raise Refused("folder must be a full path", hint="Leave it out to use the project's own exports folder.")
    target = folder or os.path.join(store.dir, "exports")
    os.makedirs(target, exist_ok=True)
    files, notes = [], []
    for kind in dict.fromkeys(asked):
        for item in bodies:
            files += _write(store, item, kind, target, notes, files)
    rows = [r for b in bodies for r in _rows(store, state, b) if not r["ok"]]
    if rows:
        notes.append("the part does not meet its spec yet: " + "; ".join(r["item"] for r in rows))
    listed = {"files": [{"path": p, "bytes": os.path.getsize(p)} for p in files]}
    if len(files) > 10:
        listed = {"folder": target, "written": f"{len(files)} files, {sum(os.path.getsize(p) for p in files)} bytes, named <body>.<format>",
                  "bodies": len(bodies)}
        notes = notes[:5] + ([f"{len(notes) - 5} more notes like these"] if len(notes) > 5 else [])
    return {**listed, **(_to_print(store, bodies) if printed else {}), **({"notes": notes} if notes else {})}, []


def _to_print(store, bodies) -> dict:
    """What the person needs to have 3D3D print it. Nothing is sent, and no page is opened."""
    from forma_cad.bodies import box as tight
    from forma_cad.quote import link, words
    boxes = [tight(store.get(body["shape"])) for body in bodies]
    size = [max(box[i + 3] for box in boxes) - min(box[i] for box in boxes) for i in range(3)]
    text = words(bodies[0]["name"] if len(bodies) == 1 else store.project, size, len(bodies))
    return {"page": link(text), "tell": "Give the person this link and say where the files are. They drop the STL or the STEP on the page and press Send there; "
                                        "nothing has been sent. The page says 1 piece; they can change it. You do not know the price."}


def _write(store, item, kind, target, notes, done) -> list[str]:
    from build123d import Solid, export_gltf, export_stl
    base = os.path.join(target, re.sub(r"[^A-Za-z0-9 _.-]+", "_", item["name"]).strip(" .") or item["id"])
    raw = store.get(item["shape"])
    from forma_cad.geometry import write_shape
    if "scan" in _facts(store, item["shape"]):
        if kind in ("step", "drawing"):
            raise Refused(f"{item['name']} is a scanned shape without true faces and edges, so it cannot be a {'STEP file' if kind == 'step' else kind}",
                          hint="Take stl, 3mf or glb.")
        from forma_cad import exchange
        return [exchange.write([{"name": item["name"], "shape": raw}], kind, f"{base}.{kind}")]
    if kind == "step":
        write_shape(raw, base + ".step")
        return [base + ".step"]
    shape = Solid(raw)
    if kind == "drawing":
        from .kernel import blueprint
        if base + ".step" not in done:
            write_shape(raw, base + ".step")
        blueprint([base + ".step", "-o", base + ".dxf", "--pdf", "--title", item["name"], "--material", "NOT GIVEN"])
        if base + ".step" not in done:
            os.remove(base + ".step")
        return [p for p in (base + ".dxf", base + ".pdf") if os.path.exists(p)]
    tolerance, path = 0.02, f"{base}.{kind}"
    if kind == "glb":
        if not export_gltf(shape, path, binary=True, linear_deflection=tolerance, angular_deflection=0.1):
            raise RuntimeError(f"{path} could not be written")
        return [path]
    if not export_stl(shape, base + ".stl", tolerance=tolerance, angular_tolerance=0.1):
        raise RuntimeError(f"{base}.stl could not be written")
    import trimesh
    mesh = trimesh.load(base + ".stl")          # read back and joined at its corners, as a slicer does
    if not mesh.is_watertight:
        notes.append(f"{item['name']}.{kind} is not watertight; check it before printing")
    if kind == "3mf":
        mesh.export(path)
        if not any(p == base + ".stl" for p in done):
            os.remove(base + ".stl")
    return [path]


from .find import find    # noqa: E402 - the catalogue has its own file

_TOOLS = {"open": open_project, "run": run, "edit": edit, "look": look, "check": check,
          "find": find, "history": history, "export": export}
