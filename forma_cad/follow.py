"""Later steps that stay where they belong when an earlier one changes.

A hole, a text or a sketch stands on a face, by a plain point; a fillet, a chamfer or a push may know its edges and faces only by
where they were, and corners that were moved are only known so. When a step below them changes size or place, all of these move.
Without this a plate made thicker closes over its holes, and a bevel jumps to whichever edge is now nearest, and nothing says so.

A face counts when it is a side of a shape (or the inside of a cut) from an earlier step, a face that was pushed, or the
face where a part was cut through. What
stands on it moves straight in or out with it, never sideways. A round edge also goes along with the hole or the cylinder
it runs around.

`across` does the same for a step that is a script, whose faces no step names: they are found on the shape itself. What
finds no face or edge any more is `gone`: it stays in the list, with why, and is left out until it is put somewhere else."""
from __future__ import annotations

import copy
import math
from dataclasses import replace

import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface

from . import catalogue, geometry, reshape, scene, stop, templates
from .document import rotation
from .errors import OpError
from .occt import tight

NEAR_MM = 1e-3
SAME_WAY = 1 - 1e-8
_OUTLINES = ("sketch", "loft", "sweep")
_STILL_STEPS = {"fillet", "chamfer", "shell", "linear_pattern", "circular_pattern", "mirror", "draft"}


def moved(before: list, after: list, changed: str, cache) -> dict[str, dict]:
    """{id of a later step: the fields of it that change}, for two lists of the same scene features in which the
    step `changed` differs."""
    first = next((n for n, step in enumerate(before) if step.id == changed), len(before))
    if first == len(before) or before[first].type in _STILL_STEPS:
        return {}
    if before[first].type == "reshape":         # sides lean another way now: no step names them, so they are found on the shape
        try:
            return across(before, after, changed, cache, {})
        except (OpError, ValueError, RuntimeError):
            return {}
    later = [n for n in range(first + 1, len(before)) if _standing(before[n]) or _marks(before[n])]
    if before[first].type in ("hole", "text"):
        later = [n for n in later if _marks(before[n])]       # nothing stands on a hole, but its rim may have a bevel
    if not later:
        return {}
    now, out, old, new = list(after), {}, _Faces(cache), _Faces(cache)
    try:
        for number in range(later[-1] + 1):
            step = before[number]
            if number in later:
                change = _placed(step, old, new) if _standing(step) else _marked(before, now, number, old, new, cache)
                if change:
                    out[step.id] = change
                    now[number] = replace(now[number], **change)
            old.add(before, number)
            new.add(now, number, old if now[number] == step else None)
    except (OpError, ValueError, RuntimeError):
        pass                  # the build that follows says what is wrong
    return out


def _standing(step) -> bool:
    return step.type in ("hole", "text", *_OUTLINES) and _simple(step.transform)


def _simple(transform) -> bool:
    """Only a move and a turn, so that a place in the step is a place in the body."""
    transform = transform or {}
    return not {"axis", "angle_deg", "origin"} & set(transform.get("rot") or {}) \
        and transform.get("mirror") is None and transform.get("scale") in (None, 1)


def _marks(step) -> list[dict]:
    """The edges, the faces or the corners of a step that are known only by where they were."""
    if step.type == "reshape":
        return catalogue.aims(step.target)
    if step.type not in ("fillet", "chamfer", "pushpull", "draft", "without"):
        return []
    return [one for one in catalogue.aims(step.target) if one.get("fingerprint") and not one.get("topologyRef")]


def _frame(step):
    """(turn, origin) of a step: its local X, Y and Z are the columns of `turn`. For a drawing, those of its sheet."""
    transform = step.transform or {}
    rot = transform.get("rot") or {}
    turn = np.array(rotation([rot.get(axis) or 0 for axis in "xyz"]), "f8")
    at = np.array(transform.get("pos") or [0, 0, 0], "f8")
    if step.type == "sketch":
        drawn = _drawn_on(step)
        if drawn:
            turn, at = np.eye(3), np.zeros(3)
        sheet = templates._sketch_plane(drawn or step.params.get("plane", "XY"))
        at = at + turn @ np.array([*sheet.origin])
        turn = turn @ np.array([[*axis] for axis in (sheet.x_dir, sheet.y_dir, sheet.z_dir)]).T
    return turn, at


def _drawn_on(step) -> dict | None:
    """The sheet that the studio drew a turned sketch on. Its transform only brings the shape there."""
    drawing = step.params.get("_drawing")
    sheet = drawing.get("plane") if isinstance(drawing, dict) and step.params.get("op") == "revolve" else None
    return sheet if isinstance(sheet, dict) else None


class _Faces:
    """The faces that a step can stand on, and the axes of the round shapes, as the steps come by."""

    def __init__(self, cache):
        self.cache = cache
        self.faces: dict = {}        # key -> (normal, how far out along it, turn, origin, low, high in that frame)
        self.round: dict = {}        # id -> (axis, a point on it)
        self.corners: dict = {}      # (id, number) -> where a corner was moved to

    def add(self, steps: list, number: int, same: "_Faces | None" = None) -> None:
        step = steps[number]
        if step.type == "reshape":
            self.corners.update({(step.id, n): one for n, one in enumerate(_ends_of(step))})
            return
        if same is not None and step.type != "pushpull":
            self.faces.update({key: face for key, face in same.faces.items() if key[0] == step.id})
            if step.id in same.round:
                self.round[step.id] = same.round[step.id]
            return
        if step.type == "pushpull":
            shape, far = scene.evaluate(steps[:number], self.cache), float(step.params.get("distance", 0.0))
            for n, one in enumerate(catalogue.aims(step.target)):
                face = scene._resolve_modifier_face(shape, replace(step, target=one), steps, number, self.cache)
                if face.normal is not None:
                    normal, values = np.array(face.normal), tight(face.face)
                    low, high = np.array(values[:3]) + normal * far, np.array(values[3:]) + normal * far
                    self.faces[step.id, n] = normal, normal @ np.array(face.center) + far, np.eye(3), np.zeros(3), low, high
            return
        if step.type == "trim":
            inward = np.array(step.params.get("normal", [0, 0, 1]), "f8")
            outward = -inward / np.linalg.norm(inward)
            level = outward @ np.array(step.params.get("origin", [0, 0, 0]), "f8")
            # With the way it looks in the name: on a cut that was turned nothing keeps its place.
            self.faces[(step.id, *np.round(outward, 6))] = outward, level, np.eye(3), np.zeros(3), np.full(3, -np.inf), np.full(3, np.inf)
            return
        if step.type not in scene.PRIMITIVES or step.type == "text" or step.mode not in (None, "add", "cut"):
            return            # nothing stands on letters
        turn, at = _frame(step) if _simple(step.transform) else (np.eye(3), np.zeros(3))
        if step.type in ("hole", "cylinder", "tube", "cone"):
            if _simple(step.transform):
                self.round[step.id] = turn[:, 2], at
            if step.type == "hole":
                return
        low, high = _extent(scene._piece_solid(step), turn, at)
        outward = -1 if step.mode == "cut" else 1
        for axis in range(3):
            for side, corner in ((-1, low), (1, high)):
                normal = turn[:, axis] * side
                self.faces[step.id, axis, side] = normal * outward, normal * outward @ (at + turn[:, axis] * corner[axis]), turn, at, low, high

    def under(self, points, way) -> list:
        """The faces looking along `way` that one of the points lies in."""
        return [key for key, (normal, level, turn, at, low, high) in self.faces.items() if normal @ way > SAME_WAY and any(
            abs(level - normal @ point) < NEAR_MM and ((turn.T @ (point - at) >= low - NEAR_MM) & (turn.T @ (point - at) <= high + NEAR_MM)).all()
            for point in points)]

    def through(self, point) -> dict:
        """{normal: the faces} for every face the point lies in, whichever way they look."""
        out: dict = {}
        for normal, *_rest in self.faces.values():
            key = tuple(np.round(normal, 6) + 0.0)
            if key not in out:
                out[key] = self.under([point], normal)
        return {key: keys for key, keys in out.items() if keys}


def _extent(shape, turn, at):
    """The box around a shape in a frame of its own."""
    from OCP.gp import gp_Trsf
    from OCP.TopLoc import TopLoc_Location
    back, inverse = gp_Trsf(), turn.T
    shift = -inverse @ at
    back.SetValues(*(float(v) for row in range(3) for v in (*inverse[row], shift[row])))
    values = tight(shape.Moved(TopLoc_Location(back)))
    return np.array(values[:3]), np.array(values[3:])


def _rise(keys, old: _Faces, new: _Faces) -> float:
    """How far out a face has gone. Two shapes can share it: what stands on it starts at the one that now stands out
    furthest."""
    kept = [key for key in keys if key in new.faces]
    return max(new.faces[key][1] for key in kept) - old.faces[kept[0]][1] if kept else 0.0


def _points(step) -> tuple:
    """(the way it looks, the points where it touches what it stands on)."""
    turn, at = _frame(step)
    points = [at]
    if step.type in _OUTLINES:
        # The sheet's own origin can lie beside the face; the drawing does not.
        low, high = _extent(scene._piece_solid(step), turn, at)
        points.append(at + turn[:, :2] @ ((low + high) / 2)[:2])
    return turn[:, 2], points


def _placed(step, old: _Faces, new: _Faces) -> dict | None:
    way, points = _points(step)
    return _lifted(step, way * _rise(old.under(points, way), old, new))


def _lifted(step, by) -> dict | None:
    if np.abs(by).max() < 1e-9:
        return None
    transform = step.transform or {}
    there = {"transform": {**transform, "pos": _tidy(np.array(transform.get("pos") or [0, 0, 0], "f8") + by)}}
    if step.type == "sketch" and _drawn_on(step):
        sheet = _drawn_on(step)
        sheet = {**sheet, "origin": _tidy(np.array(sheet.get("origin") or [0, 0, 0], "f8") + by)}
        return {**there, "params": {**step.params, "_drawing": {**step.params["_drawing"], "plane": sheet}}}
    if step.type == "sketch" and isinstance(step.params.get("plane"), dict):
        rot = transform.get("rot") or {}
        inside = np.array(rotation([rot.get(axis) or 0 for axis in "xyz"])).T @ by
        plane = step.params["plane"]
        return {"params": {**step.params, "plane": {**plane, "origin": _tidy(np.array(plane.get("origin") or [0, 0, 0], "f8") + inside)}}}
    return there


def _marked(before: list, now: list, number: int, old: _Faces, new: _Faces, cache) -> dict | None:
    """The marks of a fillet, chamfer or push, taken again from the edges and faces as they are now."""
    step = before[number]
    if step.type == "reshape":
        go = _shift(None, old, new)
        return _corners_along(step, lambda at: go([at]), scene.evaluate(now[:number], cache))
    was, shape = scene.evaluate(before[:number], cache), scene.evaluate(now[:number], cache)
    find = geometry.resolve_edge if step.type in _ON_EDGES else geometry.resolve_face
    target = copy.deepcopy(step.target)
    for one in _marks(replace(step, target=target)):
        found = find(was, selector=one.get("selector"), fingerprint=one["fingerprint"])
        one["fingerprint"] = geometry.fingerprint(find(shape, fingerprint=_gone(found, old, new)))
        one.pop("selector", None)
    return {"target": target} if target != step.target else None


def _ends_of(step) -> list:
    """Where the corners of a step are when it is done."""
    if step.params.get("to"):
        return [np.array(one, "f8") for one in step.params["to"]]
    return [np.array(one["at"], "f8") + step.params["by"] for one in catalogue.aims(step.target)]


def _corners_along(step, go, shape) -> dict | None:
    """The corners of a step where they are now, and the places they were moved to as far from them as before. A corner that
    is not there keeps the place it would have, and the build says that it is gone."""
    was, ends = [np.array(one["at"], "f8") for one in catalogue.aims(step.target)], reshape.ends(shape)
    at = []
    for one in was:
        place = one + go(one)
        near = min(ends, key=lambda end: np.linalg.norm(end - place), default=place)
        at.append(near if np.linalg.norm(near - place) < LEFT_MM else place)
    if max(np.abs(a - b).max() for a, b in zip(was, at)) < 1e-9:
        return None
    change = {"target": {"corners": [{"at": _tidy(one)} for one in at]}}
    if step.params.get("to"):
        change["params"] = {**step.params, "to": [_tidy(np.array(to) + a - b) for to, a, b in zip(step.params["to"], at, was)]}
    return change


def _gone(found, old: _Faces, new: _Faces) -> dict:
    """The mark of an edge or a face at the place it must have now."""
    mark, go = geometry.fingerprint(found), _shift(found, old, new)
    if not hasattr(found, "endpoints"):
        by = go([found.center])
    elif found.curve_type == "line":
        ends = [np.array(end) for end in found.endpoints]
        start, end = (point + go([point]) for point in ends)
        by, mark["length"] = (start + end - ends[0] - ends[1]) / 2, float(np.linalg.norm(end - start))
    else:
        by = go(found.endpoints)          # a round corner goes with both the sides it joins
    mark["center"] = [float(v) for v in np.array(found.center) + by]
    return mark


def _shift(found, old: _Faces, new: _Faces):
    """A function that says how far points of an edge or a face have gone: with every face they lie in, and with the
    round shape that the edge runs around."""
    along = np.zeros(3)
    if getattr(found, "curve_type", None) == "circle":
        middle = np.array(found.center)
        for name, (axis, at) in old.round.items():
            if name in new.round and np.linalg.norm(np.cross(middle - at, axis)) < NEAR_MM:
                aside = new.round[name][1] - at
                along = aside - axis * (aside @ axis)
                break

    def go(points):
        for key, place in old.corners.items():
            if len(points) == 1 and key in new.corners and np.linalg.norm(place - points[0]) < NEAR_MM:
                return new.corners[key] - place
        faces: dict = {}
        for point in points:
            faces.update(old.through(np.array(point)))
        if not faces:
            return along
        normals = np.array(list(faces))
        rises = np.array([_rise(keys, old, new) for keys in faces.values()])
        return along + np.linalg.lstsq(normals, rises - normals @ along, rcond=1e-6)[0]
    return go


def _tidy(values) -> list[float]:
    return [round(float(v), 6) + 0.0 for v in values]


# -- a script below, that makes another shape now ---------------------------------

_ON_EDGES, _ON_FACES = {"fillet", "chamfer"}, {"pushpull", "shell", "draft", "without"}
LEFT_MM = 0.05              # further away than this it is another edge or face


def before_it(steps: list, number: int, step, cache) -> tuple[dict, dict]:
    """The corners of a move that goes in before the step of that number, and {id of a later step: the fields of it that
    change}: a round is made again on the edges that went along. On a rounded corner the hand holds the end of the round; the
    sharp corner that was there is what moves."""
    shape, place = scene.evaluate(steps[:number], cache), {}
    ends, reach = reshape.ends(shape), 3 * float(steps[number].params.get("size", 1))
    at = [np.array(one["at"], "f8") for one in catalogue.aims(step.target)]
    for one, there in zip(at, _ends_of(step)):
        sharp = min(ends, key=lambda end: np.linalg.norm(end - one))
        if np.linalg.norm(sharp - one) > reach:
            raise geometry.TopologyReferenceError("not-found", "the corner was not there before that step")
        place.setdefault(tuple(_tidy(sharp)), _tidy(sharp + there - one))
    own = {"target": {"corners": [{"at": list(one)} for one in place]}, "params": {"to": list(place.values())} if step.params.get("to") else step.params}
    step = replace(step, **own)
    was, plain = [*steps[:number], replace(step, params={"by": [0.0, 0.0, 1e-8]}), *steps[number:]], {}     # as good as still, and its sides in the order they have when it moves
    for n in range(number + 1, len(was)):       # names from before the move mean nothing after it: by where they are
        one = was[n]
        if one.type in _ON_EDGES | _ON_FACES and any(mark.get("topologyRef") for mark in catalogue.aims(one.target)):
            find, edges = scene._resolve_modifier_edges if one.type in _ON_EDGES else scene._resolve_modifier_face, one.type in _ON_EDGES
            under = scene.evaluate(was[:n], cache)
            found = find(under, one, was, n, cache) if edges else [find(under, replace(one, target=mark), was, n, cache) for mark in catalogue.aims(one.target)]
            marks = [{"fingerprint": geometry.fingerprint(mark)} for mark in found]
            plain[one.id] = {"target": {"edges": marks} if edges else {"faces": marks} if "faces" in one.target else marks[0]}
            was[n] = replace(one, **plain[one.id])
    now, gone = [*was[:number], step, *was[number + 1:]], {}
    changes = across(was, now, step.id, cache, gone)
    if gone:
        raise OpError("what comes after it would lose its place")
    return own, {**plain, **changes}


def across(before: list, after: list, changed: str, cache, gone: dict) -> dict[str, dict]:
    """{id of a later step: the fields of it that change}, as `moved` gives, when the script of the step `changed` makes
    another shape. The steps that lost their place go into `gone`: {id: why}."""
    first = next(n for n, step in enumerate(before) if step.id == changed)
    now, out, under = list(after), {}, first + 1
    own = scene.evaluate(before[:under], cache), built(now[:under], cache, gone)
    went = None
    if before[first].type == "reshape":         # every corner that did not go anywhere is where it was
        went = [(np.array(a, "f8"), np.array(b, "f8")) for a, b in zip(_ends_of(before[first]), _ends_of(after[first]))]
    for number in range(first + 1, len(before)):
        step, change = before[number], None
        if _standing(step):
            way, points = _points(step)
            # Most stand on the script's own part, so that is looked at before the steps between are built.
            for count in dict.fromkeys((under, number)):
                was = scene.evaluate(before[:count], cache)
                floor = _floor(geometry.enumerate_faces(was), points, way)
                if floor:
                    under = count
                    shape = built(now[:count], cache, gone)
                    top = _same_floor(floor, was, shape, points, way)
                    if top is None and went and (rise := _over(step, shape, way)) is not None:
                        change = _lifted(step, way * rise)
                    elif top is None:
                        gone[step.id] = "The face it was on is gone."
                    else:
                        change = _lifted(step, way * (way @ np.array(top.center) - way @ np.array(floor.center)))
                    break
        elif step.type == "reshape":
            shape = built(now[:number], cache, gone)
            change = _corners_along(step, _going(scene.evaluate(before[:number], cache), shape, own), shape)
            there = reshape.ends(shape)
            if any(np.linalg.norm(there - one["at"], axis=1).min(initial=1) > LEFT_MM for one in catalogue.aims((change or {}).get("target", step.target))):
                gone[step.id] = "The corner it was on is gone."
        elif step.type in _ON_EDGES | _ON_FACES and any(not one.get("topologyRef") for one in catalogue.aims(step.target)):
            was, shape = scene.evaluate(before[:number], cache), built(now[:number], cache, gone)
            target, find = copy.deepcopy(step.target), geometry.resolve_edge if step.type in _ON_EDGES else geometry.resolve_face
            for one in catalogue.aims(target):
                if one.get("topologyRef"):
                    continue
                found = _again(find(was, selector=one.get("selector"), fingerprint=one.get("fingerprint")), was, shape, own, went)
                if found is None:
                    gone[step.id] = f"The {'edge' if step.type in _ON_EDGES else 'face'} it was on is gone."
                    break
                one["fingerprint"] = geometry.fingerprint(found)
                one.pop("selector", None)
            change = {"target": target} if target != step.target else None
        if step.id not in gone and change:
            out[step.id] = change
            now[number] = replace(now[number], **change)
    return out


def built(steps: list, cache, gone: dict, own=(), kinds=(OpError, ValueError, RuntimeError), evaluate=None):
    """The shape of these steps without those that are gone. One that cannot be made any more is gone from now on,
    unless it is the first or one of `own`: then it is refused, as ever."""
    evaluate = evaluate or scene.evaluate
    while True:
        left = [step for step in steps if step.id not in gone]
        try:
            return evaluate(left, cache)
        except stop.Stopped:
            raise
        except kinds:
            gone.update([_first_wrong(left, cache, own, kinds, evaluate)])


def _first_wrong(steps: list, cache, own, kinds, evaluate) -> tuple[str, str]:
    for count in range(1, len(steps) + 1):
        try:
            evaluate(steps[:count], cache)
        except stop.Stopped:
            raise
        except kinds as exc:
            step = steps[count - 1]
            if count == 1 or step.id in own:
                raise
            if isinstance(exc, geometry.TopologyReferenceError):
                return step.id, f"The {'corner' if step.type == 'reshape' else 'edge' if step.type in _ON_EDGES else 'face'} it was on is gone."
            return step.id, f"It does not fit any more: {exc}"
    raise OpError("the steps could not be built one after the other")


def stands(step, shape) -> bool:
    """Whether what the step is on is exactly there: for one that was gone, before it is tried again."""
    if _standing(step):
        way, points = _points(step)
        return _floor(geometry.enumerate_faces(shape), points, way) is not None
    if step.type == "reshape":
        ends = reshape.ends(shape)
        return all(np.linalg.norm(ends - one["at"], axis=1).min(initial=1) < NEAR_MM for one in catalogue.aims(step.target))
    if step.type not in _ON_EDGES | _ON_FACES:
        return True
    find = geometry.resolve_edge if step.type in _ON_EDGES else geometry.resolve_face
    for one in catalogue.aims(step.target):
        if one.get("fingerprint") and not one.get("topologyRef"):
            mark = one["fingerprint"]
            if np.linalg.norm(np.array(find(shape, fingerprint=mark).center) - mark["center"]) > LEFT_MM:
                return False
    return True


def _flat(faces: list, way) -> list:
    return [face for face in faces if face.normal is not None and np.array(face.normal) @ way > SAME_WAY]


def _floor(faces: list, points, way):
    """The flat face that looks along `way` and has one of the points in it."""
    for point in points:
        for face in _flat(faces, way):
            if abs((np.array(face.center) - point) @ way) < NEAR_MM and geometry.distance_point_to_shape(face.face, point) < LEFT_MM:
                return face
    return None


def _same_floor(floor, was, shape, points, way):
    """That face on the other shape: the one of the same number when the two are laid out alike, else the nearest one that
    looks the same way over or under the points."""
    faces = geometry.enumerate_faces(shape)
    found = [faces[floor.ordinal - 1]] if _alike(was, shape) else []
    for face in [*found, *sorted(_flat(faces, way), key=lambda one: abs((np.array(one.center) - floor.center) @ way))]:
        by = way * ((np.array(face.center) - floor.center) @ way)
        if any(geometry.distance_point_to_shape(face.face, point + by) < LEFT_MM for point in points):
            return face
    return None


def _over(step, shape, way) -> float | None:
    """How far a step has to go to be on a side that leans now: what cuts begins at the highest place under it, so that it is
    open all around, and what is added at the lowest, so that no gap is left."""
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    turn, at = _frame(step)
    low, high = _extent(scene._piece_solid(step), turn, at)
    ray, far, rises = IntCurvesFace_ShapeIntersector(), 1e4, []
    ray.Load(shape, 1e-6)
    for x in np.linspace(low[0], high[0], 3):
        for y in np.linspace(low[1], high[1], 3):
            start = at + turn @ np.array([x, y, 0.0]) + way * far
            ray.Perform(gp_Lin(gp_Pnt(*map(float, start)), gp_Dir(*map(float, -way))), 0, 2 * far)
            hits = [ray.WParameter(n) for n in range(1, ray.NbPnt() + 1)]
            if hits:
                rises.append(far - min(hits))
    return (max if step.mode == "cut" else min)(rises) if rises else None


def _alike(was, shape) -> bool:
    """Whether two shapes have the same faces and edges in the same order, as when only a size of a script changed."""
    one, two = geometry.enumerate_faces(was), geometry.enumerate_faces(shape)
    if [face.surface_type for face in one] != [face.surface_type for face in two] \
            or any(a.normal is not None and np.dot(a.normal, b.normal) < 0.9 for a, b in zip(one, two)):
        return False
    return [edge.curve_type for edge in geometry.enumerate_edges(was)] == [edge.curve_type for edge in geometry.enumerate_edges(shape)]


def _again(found, was, shape, own, went=None):
    """The same edge or face on the other shape, or None when there is none. `own` is what the script itself made, then and
    now: its faces are looked for among its own, where nothing drawn later can be taken for one of them."""
    edge = hasattr(found, "endpoints")
    ones, alike = geometry.enumerate_edges(shape) if edge else geometry.enumerate_faces(shape), _alike(was, shape)
    same = ones[found.ordinal - 1] if alike else None
    if alike and not (edge and went):
        return same
    go = (lambda point: next((b - a for a, b in went if np.linalg.norm(a - point) < NEAR_MM), np.zeros(3))) if went else _going(was, shape, own)
    kind = found.curve_type if edge else found.surface_type
    place = np.array(found.center) + (sum(go(end) for end in found.endpoints) / 2 if edge else go(found.center))
    ones = [one for one in ones if (one.curve_type if edge else one.surface_type) == kind]
    best = min(ones, key=lambda one: np.linalg.norm(np.array(one.center) - place), default=None)
    if best is None:
        return None
    if edge:
        return best if np.linalg.norm(np.array(best.center) - place) < LEFT_MM else same
    # The middle of a face goes when another one grows into it. That it lies in the same plane, or is a round one there, is enough.
    if found.normal is not None:
        flat = [one for one in _flat(ones, np.array(found.normal)) if abs((np.array(one.center) - place) @ found.normal) < LEFT_MM]
        return min(flat, key=lambda one: np.linalg.norm(np.array(one.center) - place), default=None)
    return best if np.linalg.norm(np.array(best.center) - place) < 1 else None


def _going(was, shape, own):
    """A function that says how far a point of one shape has gone on the other."""
    pairs = [tuple(map(geometry.enumerate_faces, two)) for two in (own, (was, shape))]
    same = _alike(*own)

    def go(point):
        """With the flat faces it lies in."""
        point, rises = np.array(point), {}
        for old, new in pairs:
            for face in old:
                if face.normal is None or abs((np.array(face.center) - point) @ face.normal) > NEAR_MM or geometry.distance_point_to_shape(face.face, point) > LEFT_MM:
                    continue
                way = np.array(face.normal)
                key = tuple(np.round(way, 6) + 0.0)
                if key in rises:
                    continue
                there = new[face.ordinal - 1] if same and new is pairs[0][1] \
                    else min(_flat(new, way), key=lambda one: abs((np.array(one.center) - face.center) @ way), default=None)
                if there is not None:
                    rises[key] = (np.array(there.center) - face.center) @ way
        return np.linalg.lstsq(np.array(list(rises)), np.array(list(rises.values())), rcond=1e-6)[0] if rises else np.zeros(3)
    return go


# -- which step made a round ------------------------------------------------------

MANY = 2000                 # faces; a part of more is not looked through each time it changes


def rounds(steps: list, cache) -> dict[str, dict]:
    """{face: {step, edge, at}} for every side that a round or a bevel among these steps made: which of the step's edges it was,
    and the middle of that edge, which is not there any more."""
    found: dict = {}
    if not any(step.type in _ON_EDGES for step in steps):
        return found
    whole = scene.evaluate(steps, cache)
    faces = geometry.enumerate_faces(whole)
    if len(faces) > MANY:
        return found
    now = [_surface(info) for info in faces]
    for number, step in enumerate(steps):
        if step.type not in _ON_EDGES:
            continue
        before = scene.evaluate(steps[:number], cache)
        was, then = ([_surface(info) for info in geometry.enumerate_faces(shape)] for shape in (before, scene.evaluate(steps[:number + 1], cache)))
        edges = scene._resolve_modifier_edges(before, step, steps, number, cache)
        for info, surface in zip(faces, now):
            if (step.type == "fillet") == (surface[0] == "plane") or _among(surface, was) or not _among(surface, then):
                continue
            middle = np.array(info.center)
            which = min(range(len(edges)), key=lambda n: np.linalg.norm(middle - edges[n].center))
            found[f"o1.f{info.ordinal}"] = {"step": step.id, "edge": which, "at": _tidy(edges[which].center)}
    return found


def _among(surface: tuple, others: list) -> bool:
    return any(kind == surface[0] and np.abs(numbers - surface[1]).max() < 1e-4 for kind, numbers in others)


def _surface(info) -> tuple:
    """(kind, numbers) of what a face lies on, which stays the same when the face is cut smaller."""
    on, kind = BRepAdaptor_Surface(info.face), info.surface_type
    if kind == "plane":
        return kind, np.array([*info.normal, np.dot(info.normal, info.center)])
    if kind == "sphere":
        ball = on.Sphere()
        return kind, np.array([*ball.Location().Coord(), ball.Radius()])
    if kind not in ("cylinder", "cone", "torus"):
        return kind, np.array([*info.center, math.sqrt(info.area)])
    own = {"cylinder": on.Cylinder, "cone": on.Cone, "torus": on.Torus}[kind]()
    way, at = np.array(own.Axis().Direction().Coord()), np.array(own.Axis().Location().Coord())
    if tuple(np.round(way, 6)) < (0, 0, 0):
        way = -way
    if kind == "cylinder":
        return kind, np.array([*way, *(at - way * (at @ way)), own.Radius()])
    if kind == "cone":
        return kind, np.array([*way, *own.Apex().Coord(), abs(own.SemiAngle())])
    return kind, np.array([*way, *at, own.MajorRadius(), own.MinorRadius()])
