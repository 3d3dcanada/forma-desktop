"""What an AI needs to work on a part as a person does: the part in words, and steps said by face and place.

`describe` says what a body is, its steps with their numbers, and its faces and edges with an id and a name.
`work` takes a list of small changes and makes them one undo step, out of the same ops the studio sends.
The online AI, a person's own AI over MCP and the installed app's own models all come through here.
"""
from __future__ import annotations

import json
import math

import numpy as np

from . import catalogue, kernel, net
from .document import Document, rotation
from .errors import InputError

bodies, geometry, net_steps, scene = (kernel.Late(name) for name in ("bodies", "geometry", "net_steps", "scene"))

FACES, EDGES = 60, 80               # the largest ones; a part with more is read by looking at it
LONG = 600                          # letters of one size, such as the outline of a drawing
SIDES = (((0, 0, 1), "top"), ((0, 0, -1), "bottom"), ((0, -1, 0), "front"), ((0, 1, 0), "back"), ((-1, 0, 0), "left"), ((1, 0, 0), "right"))
KINDS = {"script": "made by a script", "features": "built by steps", "import": "a CAD file that was brought in",
         "mesh": "a 3D model made of triangles, without true faces or edges. Drawing on it, holes, cutting, joining, resizing and hollowing work; rounding an edge, pushing a face or another shape of the model itself do not"}
ON_TRIANGLES = "On triangles these steps work: hole, any shape added or cut, text, resize, hollow, mend, fill, lighten, trim, mirror and the patterns."


# ------------------------------------------------------------------------------ in words
def _n(value) -> str:
    return f"{round(float(value), 2) + 0.0:g}"


def _at(place) -> str:
    return " ".join(map(_n, place))


def _short(value) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    return text if len(text) <= LONG else f"{text[:80]}... ({len(text)} letters, not shown)"


def names(body: dict, entry: dict) -> dict[str, str]:
    """Every face as a person would call it, by its short id: "top face". Sides are as the part stands in the project."""
    turned, found, out = np.array(rotation(body["transform"]["rot"])), {}, {}
    for face in entry["faces"]:
        short = face["id"].split(".")[-1]
        if face["surfaceType"] == "plane" and face.get("normal"):
            way = turned @ np.array(face["normal"])
            side = next((name for axis, name in SIDES if way @ np.array(axis) > 0.985), None)
            out[short] = f"flat face looking {side}" if side else "slanted face"
            far = float(way @ (turned @ np.array(face["center"])))
            if side and (side not in found or far > found[side][0] + 1e-6 or far > found[side][0] - 1e-6 and face["area"] > found[side][1]):
                found[side] = far, face["area"], short
        else:
            across = f", {_n(2 * face['radius'])} mm across" if face.get("radius") else ""
            out[short] = f"{'round' if face['surfaceType'] == 'cylinder' else face['surfaceType']} face{across}"
    for side, (_, _, short) in found.items():
        out[short] = f"{side} face"
    return out


def _holes(document: Document, body: dict) -> set[str]:
    """The round faces that lie around a hole and not around the part."""
    if body["kind"] == "mesh":
        return set()
    from OCP.TopAbs import TopAbs_REVERSED
    with bodies.KERNEL:
        return {f"f{one.ordinal}" for one in geometry.enumerate_faces(document.shape(body)) if one.surface_type == "cylinder" and one.face.Orientation() == TopAbs_REVERSED}


def _edge(edge: dict) -> str:
    if edge.get("radius"):
        return f"{'circle' if edge.get('closed') else 'arc'}, {_n(2 * edge['radius'])} mm across, middle {_at(edge['axis']['origin'] if edge.get('axis') else edge['center'])}"
    if edge["curveType"] == "line" and edge.get("start") and edge.get("end"):
        return f"straight, from {_at(edge['start'])} to {_at(edge['end'])}"
    return f"{edge['curveType']}, {_n(edge['length'])} mm long, middle {_at(edge['center'])}"


def _step(step: dict, number: int) -> str:
    kind = step["type"]
    if kind == "script":
        return f"{number}. {step['id']}: the script"
    params = {key: value for key, value in step["params"].items() if not key.startswith("_") and value is not None}
    if kind == "group":
        return f"{number}. {step['id']}: another part, {step.get('name') or 'joined'}, {step['mode']}"
    words = [f"{number}. {step['id']}: {kind}"]
    if step.get("name"):
        words.append(f"called {step['name']}")
    if kind not in catalogue.MODIFIERS:
        words.append({"add": "adds", "cut": "cuts", "intersect": "keeps the overlap"}[step["mode"]])
    words += [f"{key} {_short(value)}" for key, value in params.items()]
    transform = step.get("transform") or {}
    if transform.get("pos"):
        words.append(f"at {_at(transform['pos'])}")
    if transform.get("rot") and transform["rot"] not in ([0, 0, 0], {"x": 0, "y": 0, "z": 0}):
        words.append(f"turned {_short(transform['rot'])}")
    if step.get("suppressed"):
        words.append("TURNED OFF")
    if step.get("lost"):
        words.append("STANDS STILL: the face or edge it was on is gone")
    return ", ".join(words)


def body_of(document: Document, body_id: str) -> dict:
    body = next((one for one in document.bodies if one["id"] == body_id), None)
    if body is None:
        raise InputError(f"there is no body {body_id!r}", hint=f"There is: {', '.join(b['id'] for b in document.bodies) or 'nothing yet'}.")
    return body


def describe(document: Document, body_id: str, whole: bool = True, picked: dict | None = None) -> str:
    """One body in words. Not `whole`: what it is and its steps, without the faces and edges."""
    body = body_of(document, body_id)
    entry, transform = document.entry(body), body["transform"]
    out = [f"It is {KINDS[body['kind']]}." + (" It is LOCKED: it stays as it is until the person unlocks it." if body["locked"] else "")
           + ("" if body["visible"] else " It is hidden.") + (" It is a HOLE: not made itself, there to be cut out of another part." if body.get("hole") else "") + (f" It is in the group {body['group']}." if body.get("group") else "")]
    measured = entry["measured"]
    if whole and measured.get("bbox_min"):
        out.append(f"In its own measure it goes from {_at(measured['bbox_min'])} to {_at(measured['bbox_max'])}." +
                   (f" Its own zero stands at {_at(transform['pos'])} in the project{f', turned {_at(transform['rot'])} degrees about X, Y and Z' if any(transform['rot']) else ''}."
                    if any(transform["pos"]) or any(transform["rot"]) else ""))
    if body.get("features"):
        out.append("Its steps, first to last:\n" + "\n".join(_step(step, number) for number, step in enumerate(body["features"], 1)))
        if body.get("rollback"):
            out.append(f"It is shown only up to {body['rollback']}.")
    if body.get("notes"):
        out.append("Notes that stand on it, for people, not a part of its shape:\n" + "\n".join(
            f"{note.get('text') or 'a line that was drawn'}, at {_at(note['points'][0])}, on a side that looks {_at(note['out'])}" for note in body["notes"]))
    if whole and body["kind"] != "mesh" or whole and entry["faces"]:
        called, holes = names(body, entry), _holes(document, body)
        faces, edges = sorted(entry["faces"], key=lambda f: -f["area"]), sorted(entry["edges"], key=lambda e: -e["length"])
        rows = []
        for face in faces[:FACES]:
            short = face["id"].split(".")[-1]
            place = face["center"]
            if face.get("axis"):      # its middle, not how far its axis goes
                axis, origin = np.array(face["axis"]["dir"]), np.array(face["axis"]["origin"])
                place = origin + axis * float((np.array(face["center"]) - origin) @ axis)
            rows.append(f"{short}: {'inside of a round hole' + called[short][len('round face'):] if short in holes else called[short]}, middle {_at(place)}")
        out.append(f"{'Its flat sides' if body['kind'] == 'mesh' else 'Its faces'}, largest first:\n" + "\n".join(rows) + (f"\nand {len(faces) - FACES} smaller ones" if len(faces) > FACES else ""))
        if edges:
            out.append("Its edges, longest first:\n" + "\n".join(f"{edge['id'].split('.')[-1]}: {_edge(edge)}" for edge in edges[:EDGES]) + (f"\nand {len(edges) - EDGES} shorter ones" if len(edges) > EDGES else ""))
    said = picked and touched(document, body, picked)
    if said:
        out.append(f"The person has {said} selected.")
    return "\n".join(out)


def touched(document: Document, body: dict, picked: dict) -> str | None:
    """What the person clicked, by its id and its name. None for the whole body, and for what is not there."""
    kind, name = picked.get("kind"), str(picked.get("id") or "").split(".")[-1]
    entry = document.entry(body)
    if kind == "face" and name in (called := names(body, entry)):
        return f"{'the inside of a round hole' if name in _holes(document, body) else 'the ' + called[name]} ({name})"
    if kind == "edge":
        edge = next((one for one in entry["edges"] if one["id"].split(".")[-1] == name), None)
        return edge and f"an edge ({name}: {_edge(edge)})"
    if kind == "point":                 # the end of an edge
        edge, end = (*name.split(":"), "")[:2]
        at = next((one.get(end) for one in entry["edges"] if one["id"].split(".")[-1] == edge), None)
        return at and f"the corner at {' '.join(f'{round(v, 3) + 0.0:g}' for v in at)}"
    if kind == "feature":
        at = next((i for i, step in enumerate(body.get("features") or [], 1) if step["id"] == picked.get("id")), None)
        return at and f"the step {_step(body['features'][at - 1], at)}"
    return None


# ------------------------------------------------------------------------------ steps by face and place
ASKED = {"add": ("type", "params", "mode", "on", "at", "turn", "name"), "change": ("step", "params", "mode", "on", "at", "turn", "off", "name"),
         "delete": ("step",), "order": ("step", "before"), "place": ("by", "turn", "stand"), "look": ("name", "color", "group", "hole"),
         "note": ("text", "on", "at"), "combine": ("with", "mode", "keep"), "apart": (), "split": ("normal", "at", "pieces", "pins")}


# What a model has to know to write such a list. The online AI has the same in online/src/agent.ts, in its own words.
GUIDE = """Each change has "do":
add: a step. type, params, mode (add, cut, intersect), on (ids of a face or edges, ["f3"]), at [x,y,z] (without it the middle of the face), turn (degrees).
change: step (its id), and only what is new: params, mode, on, at, turn, off (true turns it off), name.
delete: step. order: step, before (the step it goes before).
place: moves the whole part. by [x,y,z], turn [x,y,z] degrees about its middle, stand true puts it down on Z 0.
look: name, color "#rrggbb", hole true (it is there to be cut out of others, and is not made). combine: with ["b2"], mode, keep. apart: what was combined into it comes out again. note: text, on a side, at [x,y,z] (without it the middle of the side): words for the person on the picture and the drawing, never in the part. split: normal, at [mm along it] or pieces, pins (diameter).
Places are in the measure of the part itself, mm, Z up. Cylinder, box, cone and sphere have their middle at the place, unless they stand on a face.
Shapes: box size [x,y,z]; cylinder radius, height; cone radius1, radius2, height; sphere radius; tube outer_r, inner_r, height; prism sides, radius, height; rounded_box size, radius; slot length, width, height; wedge size; torus major_r, minor_r.
hole: diameter, depth (0 goes through), kind plain, counterbore (cb_diameter, cb_depth), countersink (cs_diameter, cs_angle), tapped or insert. text: text, letter_height, depth; mode cut engraves it.
On edges (on: ["e3","e7"], or a face for all its edges): fillet size; chamfer size, and size2 or angle when its sides differ (side [x,y,z]: size is on the side that looks that way); both take only true for just those edges and none that run on from them. On a face, flat or round, or several: pushpull distance, less than 0 goes in, how "follow" lets the sides beside it go on. And without on a side (whole true) takes the hole, the bump or the round it belongs to away, and the part closes over it. without takes a round, a hole or a bump away and the part closes over it. On one face: shell thickness, that face is open; draft angle.
reshape by [x,y,z] moves corners and the sides beside them go along, or to, a place for each: on an edge or a side by its id for all its corners, or on places such as [[20,20,5]] for corners.
On the whole part: linear_pattern count, spacing, direction; circular_pattern count, angle, origin, axis; mirror origin, normal; trim origin, normal, the side the normal points to stays.
On triangles only: resize size [120,null,null] or factor [2,2,2]; hollow wall, drain; mend; fill; lighten triangles."""


def work(document: Document, body_id: str, asked, *, actor: str = "agent", label: str | None = None, base_rev: int | None = None) -> dict:
    """All of these changes to one body, or none, as one undo step."""
    body, one = plan(document, body_id, asked)
    if one["op"] == "batch":
        label = label or f"{len(asked)} changes to {body['name']}"
    return document.op(one["op"], one.get("body"), one["args"], actor=actor, label=label, base_rev=base_rev)


def plan(document: Document, body_id: str, asked) -> tuple[dict, dict]:
    """(the body, the one op that makes all of these changes)."""
    if not isinstance(asked, list) or not asked or not all(isinstance(one, dict) for one in asked):
        raise InputError("steps must be a list of at least one change", hint=f"Each has do: {', '.join(ASKED)}.")
    body = body_of(document, body_id)
    if body["locked"]:
        raise InputError(f"{body['name']} is locked, so it stays as it is", hint="Only the person can unlock it. Say so.")
    ops, notes = [], list(body.get("notes") or [])
    for number, one in enumerate(asked, 1):
        do = one.get("do")
        if do not in ASKED:
            raise InputError(f"change {number} has no do that is known: {do!r}", hint=f"Use one of: {', '.join(ASKED)}.")
        catalogue.check_keys(one, ("do", *ASKED[do]), f"change {number}, {do}")
        if do == "note":
            notes.append(_note(document, body, one))
            ops.append({"body": body_id, "op": "body.update", "args": {"notes": list(notes)}})
            continue
        ops.append({"body": body_id, **_op(document, body, do, {key: value for key, value in one.items() if value is not None})})
    return body, ops[0] if len(ops) == 1 else {"op": "batch", "args": {"ops": ops}}


def _op(document: Document, body: dict, do: str, one: dict) -> dict:
    if do == "add":
        kind, params = one.get("type"), dict(one.get("params") or {})
        if kind == "resize":
            params = _resized(document.entry(body)["measured"], params)
        args = {"type": kind, "params": params, "mode": one.get("mode") or ("cut" if kind == "hole" else "add"), "name": one.get("name")}
        if kind in catalogue.MODIFIERS:
            args.pop("mode")
            args["target"] = target_of(kind, one.get("on"), document.shape(body))
        else:
            args["transform"] = placed(document, body, kind, params, args["mode"], one)
        return {"op": "feature.add", "args": {key: value for key, value in args.items() if value is not None}}
    if do == "change":
        step = _named(body, one.get("step"))
        args = {"id": step["id"], **{key: one[key] for key in ("params", "mode", "name") if key in one}}
        if {"profile", "profiles"} & set(args.get("params") or {}) and "_drawing" in step["params"]:
            args["params"] = {**args["params"], "_drawing": None}     # the drawing it was made from says something else now
        if "off" in one:
            args["suppressed"] = one["off"]
        if step["type"] in catalogue.MODIFIERS:
            if one.get("on"):
                args["target"] = target_of(step["type"], one["on"], document.shape(body))
        elif {"on", "at", "turn"} & set(one):
            args["transform"] = placed(document, body, step["type"], {**step["params"], **(one.get("params") or {})}, one.get("mode") or step["mode"], one)
        return {"op": "feature.update", "args": args}
    if do == "delete":
        return {"op": "feature.delete", "args": {"id": _named(body, one.get("step"))["id"]}}
    if do == "order":
        return {"op": "feature.reorder", "args": {"id": _named(body, one.get("step"))["id"], "before": one.get("before")}}
    if do == "place":
        return {"op": "body.update", "args": {"transform": _moved(document, body, one)}}
    if do == "look":
        return {"op": "body.update", "args": {key: value for key, value in one.items() if key != "do"}}
    if do == "combine":
        others = one.get("with")
        return {"op": "body.combine", "args": {**{key: one[key] for key in ("mode", "keep") if key in one}, "with": [others] if isinstance(others, str) else others}}
    if do == "apart":
        return {"op": "body.apart", "args": {}}
    pins = one.get("pins")
    return {"op": "body.split", "args": {**{key: one[key] for key in ("normal", "at", "pieces") if key in one}, **({"pins": {"diameter": pins} if catalogue.is_number(pins) else pins} if pins else {})}}


def _note(document: Document, body: dict, one: dict) -> dict:
    on = one.get("on")
    on = on[0] if isinstance(on, list) and on else on
    if not on or not one.get("text"):
        raise InputError("a note needs text, and on: the side it stands on", hint='Such as {"do": "note", "on": "f3", "text": "keep this side flat"}.')
    at = None if one.get("at") is None else np.array(catalogue.vector(one["at"], "at"))
    normal, middle = _face(document, body, on, at)
    where = middle if at is None else at - normal * float((at - middle) @ normal)
    return {"text": one["text"], "points": [[round(float(v), 4) for v in where]], "out": [round(float(v), 6) for v in normal]}


def _named(body: dict, name) -> dict:
    for step in body.get("features") or []:
        if step["id"] == name:
            return step
    have = ", ".join(step["id"] for step in body.get("features") or [])
    raise InputError(f"{body['name']} has no step {name!r}", hint=f"Its steps are {have}." if have else "It is made by a script or a file. Add a step to it, or change its script.")


def _resized(measured: dict, params: dict) -> dict:
    """`size` in mm for a model of triangles. A side that is left out as null grows with the others."""
    if "size" not in params:
        return params
    want = params.pop("size")
    if not isinstance(want, (list, tuple)) or len(want) != 3 or not any(want):
        raise InputError("size must be three sizes in mm, null for a side that goes along", hint="Such as [120, null, null].")
    factor = [catalogue.is_number(w) and w / have for w, have in zip(want, measured["size"])]
    along = next(value for value in factor if value)
    low, high = measured["bbox_min"], measured["bbox_max"]
    return {"factor": [value or along for value in factor], "origin": [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]], **params}


def placed(document: Document, body: dict, kind: str, params: dict, mode: str, one: dict) -> dict:
    """Where a shape goes, in the measure of the body. `on` a face it stands on it, or goes into it when it cuts."""
    at, turn, on = one.get("at"), one.get("turn"), one.get("on")
    at = None if at is None else np.array(catalogue.vector(at, "at"))
    if isinstance(turn, (int, float)) and not isinstance(turn, bool):
        turn = [0, 0, turn]
    turn = [0.0, 0.0, 0.0] if turn is None else catalogue.vector(turn, "turn")
    if not on:
        return {**({} if at is None else {"pos": [float(v) for v in at]}), **({"rot": dict(zip("xyz", turn))} if one.get("turn") is not None or at is None and turn != [0, 0, 0] else {})}
    normal, middle = _face(document, body, on[0] if isinstance(on, list) else on, at)
    where = middle if at is None else at - normal * float((at - middle) @ normal)
    if kind not in ("hole", "text", "sketch", "revolve", "loft", "sweep"):        # those begin at the face by themselves
        with bodies.KERNEL:
            from .occt import tight
            checked = catalogue.feature_input(kind, params=params, transform=None, mode=mode, target=None)
            box = tight(scene.evaluate([scene.Feature(id="tried", type=kind, params=checked["params"])]))
        where = where + normal * -(box[5] if mode == "cut" else box[2])
    u, w = _axes(normal)
    spin = math.radians(turn[2])
    u, w = u * math.cos(spin) + w * math.sin(spin), w * math.cos(spin) - u * math.sin(spin)
    return {"pos": [round(float(v), 6) + 0.0 for v in where], "rot": dict(zip("xyz", _turn(np.array([u, w, normal]).T)))}


def _face(document: Document, body: dict, name: str, at) -> tuple[np.ndarray, np.ndarray]:
    """Which way a face looks, and a point on it."""
    shape = document.shape(body)
    if isinstance(shape, net.Net):
        side = net_steps.flat_side(shape, {"selector": name})
        return np.array(side["normal"], float), np.array(side["center"], float)
    with bodies.KERNEL:
        found = geometry.resolve_face(shape, selector=name)
    if found.surface_type == "plane":
        return np.array(found.normal, float), np.array(found.center, float)
    face = next(one for one in document.entry(body)["faces"] if one["ordinal"] == found.ordinal)
    if found.surface_type != "cylinder" or at is None:
        raise InputError(f"{name} is not flat", hint="Take a flat face, or give at with a point on a round one." if found.surface_type == "cylinder" else "Take a flat face, or leave on away and give at and turn.")
    axis, origin = np.array(face["axis"]["dir"], float), np.array(face["axis"]["origin"], float)
    foot = origin + axis * float((at - origin) @ axis)
    out = at - foot
    if np.linalg.norm(out) < 1e-6:
        raise InputError(f"at lies on the axis of {name}", hint="Give a point on its surface.")
    normal = out / np.linalg.norm(out)
    return normal, foot + normal * face["radius"]


def _axes(normal: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Right and up on a face, as somebody who looks at it sees them."""
    if abs(normal[2]) > 0.999:
        u = np.array([1.0, 0, 0])
    else:
        u = np.cross([0, 0, 1.0], normal)
        u /= np.linalg.norm(u)
    return u, np.cross(normal, u)


def _turn(m: np.ndarray) -> list[float]:
    """Degrees about the fixed X, then Y, then Z axis: the other way round from document.rotation."""
    y = math.asin(max(-1.0, min(1.0, -m[2, 0])))
    x, z = (math.atan2(m[2, 1], m[2, 2]), math.atan2(m[1, 0], m[0, 0])) if abs(m[2, 0]) < 1 - 1e-9 else (0.0, math.atan2(-m[0, 1], m[1, 1]))
    return [round(math.degrees(value), 6) + 0.0 for value in (x, y, z)]


def _moved(document: Document, body: dict, one: dict) -> dict:
    """The body turned about its middle, moved, and with `stand` put down on Z 0."""
    if not {"by", "turn", "stand"} & set(one):
        raise InputError("place needs by, turn or stand")
    pos, rot, box = np.array(body["transform"]["pos"], float), np.array(rotation(body["transform"]["rot"])), document.entry(body)["measured"]
    middle = (np.array(box["bbox_min"]) + np.array(box["bbox_max"])) / 2
    if one.get("turn") is not None:
        centre, rot = rot @ middle + pos, np.array(rotation(catalogue.vector(one["turn"], "turn"))) @ rot
        pos = centre - rot @ middle
    if one.get("by") is not None:
        pos = pos + np.array(catalogue.vector(one["by"], "by"))
    turned = _turn(rot)
    if one.get("stand"):
        shape = document.shape(body)
        if isinstance(shape, net.Net):
            low = float((shape.points @ rot[2]).min())
        else:
            from .occt import tight
            with bodies.KERNEL:
                low = tight(bodies.place(shape, {"pos": [0, 0, 0], "rot": turned}))[2]
        pos[2] = -low
    return {"pos": [round(float(v), 6) + 0.0 for v in pos], "rot": turned}


# ------------------------------------------------------------------------------ faces and edges by id
def target_of(kind: str, target, shape):
    """An id from a picture or a list ("f7", ["e3", "e4"]) as the document wants it: the number, plus
    what that face or edge looks like, so a renumbered part cannot send the edit elsewhere."""
    if target in (None, "", [], {}) or kind not in ("pushpull", "shell", "fillet", "chamfer", "draft", "reshape", "without"):
        return target or None
    if kind == "reshape" and not isinstance(shape, net.Net):
        return _corners_of(target, shape)
    if isinstance(target, dict):
        target = target.get("face") or target.get("edges") or target.get("edge") or target.get("faces") or target
        if isinstance(target, dict) or any(isinstance(one, dict) for one in target):
            return target
    wanted = [t.strip() for t in target.split(",")] if isinstance(target, str) else list(target)
    if isinstance(shape, net.Net):                   # its flat sides have numbers and no fingerprint; the rest refuses by itself
        return {"selector": wanted[0]}
    if kind in ("fillet", "chamfer"):
        return {"edges": [{"selector": f"e{e.ordinal}", "fingerprint": {
            "curveType": e.curve_type, "length": e.length, "center": list(e.center)}} for e in pick_edges(shape, wanted)]}
    if len(wanted) != 1 and kind not in ("draft", "pushpull", "without"):
        raise InputError(f"{kind} takes one face", hint='Give one id, such as "f7".')
    found = [geometry.resolve_face(shape, selector=one) for one in wanted]
    marks = [{"selector": f"f{face.ordinal}", "fingerprint": {
        "surfaceType": face.surface_type, "area": face.area, "center": list(face.center)}} for face in found]
    return marks[0] if len(marks) == 1 else {"faces": marks}


def _corners_of(target, shape) -> dict:
    """The corners of edges and sides by their ids, and those that are nearest to places."""
    from .reshape import ends
    if isinstance(target, dict):
        return target
    target = target.split(",") if isinstance(target, str) else [target] if catalogue.is_number(target[0]) else target
    there, found = ends(shape), []
    for one in target:
        if isinstance(one, str):
            for edge in pick_edges(shape, [one.strip()]):
                found += [end for end in edge.endpoints or ()]
        else:
            place = np.array(catalogue.vector(one, "a corner"), float)
            near = min(there, key=lambda end: np.linalg.norm(end - place), default=None)
            if near is None or np.linalg.norm(near - place) > 0.5:
                raise InputError(f"there is no corner at {list(one)}", hint=f"The nearest is at {[round(float(v), 3) for v in near]}." if near is not None else None)
            found.append(near)
    return {"corners": [{"at": list(at)} for at in dict.fromkeys(tuple(round(float(v), 6) + 0.0 for v in end) for end in found)]}


def pick_edges(shape, wanted: list[str]) -> list:
    """The edges with these ids. A face id means the edges around that face."""
    edges, picked = {e.ordinal: e for e in geometry.enumerate_edges(shape)}, []
    for name in wanted:
        if geometry.parse_face_ordinal(name):
            picked += _edges_of_face(shape, name)
            continue
        number = geometry.parse_edge_ordinal(name)
        if number not in edges:
            raise InputError(f"there is no edge {name!r}", hint=f"Edges go from e1 to e{len(edges)}.")
        picked.append(number)
    return [edges[n] for n in dict.fromkeys(picked) if n in edges]


def _edges_of_face(shape, name) -> list[int]:
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp, TopExp_Explorer
    from .occt import ShapeMap
    every = ShapeMap()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, every)
    explorer, found = TopExp_Explorer(geometry.resolve_face(shape, selector=name).face, TopAbs_EDGE), []
    while explorer.More():
        found.append(every.FindIndex(explorer.Current()))
        explorer.Next()
    return found
