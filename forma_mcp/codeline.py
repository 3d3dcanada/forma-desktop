"""An edit on a part that was made by code becomes a few lines of that code.

The script stays the whole truth about the part: the next step, a person in the studio and a run
without GaryCAD all see the same fillet, and its size has a name that can be changed by hand.
"""
from __future__ import annotations

import json
import re

from forma_cad import catalogue
from forma_cad.errors import InputError

_WAYS = {"add": "+=", "cut": "-=", "intersect": "&="}
_DOWN = "align=(Align.CENTER, Align.CENTER, Align.MAX)"
KINDS = ("fillet", "chamfer", "shell", "pushpull", "mirror", "linear_pattern", "circular_pattern", "hole", "text", "box", "cylinder", "sphere", "cone")


def lines(kind: str, var: str, args: dict, shape, taken) -> str:
    """The lines that make this edit on the variable `var`, whose shape is `shape` now."""
    if kind not in KINDS:
        known = kind in catalogue.PRIMITIVES or kind in catalogue.MODIFIERS
        raise InputError(f"{kind} cannot be added to a part made by code" if known else f"there is no edit {kind!r}",
                         hint=f"Write it as a step for gary_run, or use one of {', '.join(KINDS)}.")
    given = catalogue.feature_input(kind, params=args.get("params"), transform=args.get("transform"), mode=args.get("mode"),
                                    target=_checked(kind, args.get("target")))
    params = {**{p.name: p.default for p in catalogue.MODIFIER_PARAMS.get(kind, ()) if p.name != "target"}, **(given["params"] or {})}
    return _MAKERS.get(kind, _solid)(kind, var, params, args.get("target"), given, shape, _Names(taken))


def _checked(kind, target):
    """The catalogue wants its own form; the ids are looked up here."""
    return {"selector": "f1" if kind in ("shell", "pushpull") else "e1"} if target and kind in ("fillet", "chamfer", "shell", "pushpull") else target


class _Names:
    def __init__(self, taken):
        self.taken = set(taken)

    def new(self, stem: str) -> str:
        number = 1
        while f"{stem}_{number}" in self.taken:
            number += 1
        self.taken.add(f"{stem}_{number}")
        return f"{stem}_{number}"


def _n(value) -> str:
    return f"{round(float(value), 4) + 0.0:g}" if abs(float(value)) < 1e5 else repr(float(value))


def _point(values) -> str:
    return "(" + ", ".join(_n(v) for v in values) + ")"


# ------------------------------------------------------------------------------ which edge, which face
def _ids(target) -> list[str]:
    if isinstance(target, dict):
        target = target.get("edges") or target.get("edge") or target.get("face") or target.get("selector") or target
    if isinstance(target, str):
        target = target.split(",")
    if not isinstance(target, (list, tuple)):
        raise InputError("say what it acts on", hint='Give target as ids from gary_look, such as "f7" or ["e3", "e4"].')
    return [t.get("selector", "") if isinstance(t, dict) else str(t).strip() for t in target]


def _edges(var: str, shape, target) -> tuple[str, int]:
    from build123d import Axis, Edge, Solid
    from .store import pick_edges
    picked = pick_edges(shape, _ids(target))
    if not picked:
        raise InputError("no edge was picked", hint='Give target as edge ids, such as ["e3", "e4"]; a face id takes the edges around it.')
    whole = Solid(shape)
    wanted = [e.edge for e in picked]
    # A description of the whole group survives a changed size better than places do.
    every = whole.edges()
    if len(picked) > 1:
        for words, group in [("edges()", every), *((f"edges().filter_by(Axis.{a})", every.filter_by(getattr(Axis, a))) for a in "XYZ"),
                             *((f"edges().group_by(Axis.{a})[{i}]", every.group_by(getattr(Axis, a))[i]) for a in "ZXY" for i in (-1, 0))]:
            if len(group) == len(wanted) and all(any(g.wrapped.IsSame(w) for w in wanted) for g in group):
                return f"{var}.{words}", len(picked)
    places = [_point(Edge(e).position_at(0.4)) for e in wanted]
    if len(places) == 1:
        return f"{var}.edges().sort_by_distance({places[0]})[0]", 1
    return f"[{var}.edges().sort_by_distance(at)[0] for at in [{', '.join(places)}]]", len(picked)


def _face(var: str, shape, target, what: str, flat: bool = False) -> str:
    from forma_cad import geometry
    ids = _ids(target)
    if len(ids) != 1:
        raise InputError(f"{what} takes one face", hint='Give one id, such as "f7".')
    face = geometry.resolve_face(shape, selector=ids[0])
    if flat and face.surface_type.lower() != "plane":
        raise InputError(f"{ids[0]} is not flat", hint="Push or pull a flat face, or change the size in the code.")
    return _this_face(var, shape, face.face)


def _this_face(var: str, shape, face) -> str:
    from build123d import Axis, Solid
    every = Solid(shape).faces()
    for axis in "ZXY":
        ordered = every.sort_by(getattr(Axis, axis))
        for index in (-1, 0):
            if ordered[index].wrapped.IsSame(face):
                return f"{var}.faces().sort_by(Axis.{axis})[{index}]"
    return f"{var}.faces().sort_by_distance({_point(_on(face))})[0]"


def _on(face) -> list[float]:
    """A place on the face itself; the middle of a ring is not."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from build123d import Vertex
    from .picture import mesh_of_shape
    triangles = mesh_of_shape(face).points
    import numpy as np
    size = np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1)
    near = BRepExtrema_DistShapeShape(face, Vertex(*triangles[size.argmax()].mean(axis=0)).wrapped).PointOnShape1(1)
    return [near.X(), near.Y(), near.Z()]


# ------------------------------------------------------------------------------ the lines
def _round_off(kind, var, params, target, given, shape, names):
    picked, count = _edges(var, shape, target)
    size = names.new(kind)
    return f"# {kind.capitalize()} on {count} edge{'s' if count > 1 else ''}\n{size} = {_n(params['size'])}\n{var} = {kind}({picked}, {size})"


def _shell(kind, var, params, target, given, shape, names):
    open_at = f", openings={_face(var, shape, target, 'shell')}" if target else ""
    size = names.new("wall")
    return f"# Hollow\n{size} = {_n(params['thickness'])}\n{var} = offset({var}, -{size}{open_at}, kind=Kind.INTERSECTION)"


def _pushpull(kind, var, params, target, given, shape, names):
    by = float(params["distance"])
    if params.get("how") == "follow":
        raise InputError("a script's own steps pull straight", hint="Leave out how, or change the size in the code.")
    if not by:
        raise InputError("distance is 0, so nothing would change", hint="Give a distance in mm; negative goes into the part.")
    size, face = names.new("pull" if by > 0 else "push"), _face(var, shape, target, "pushpull", flat=True)
    if by > 0:
        return f"# Pull a face out\n{size} = {_n(by)}\n{var} += extrude({face}, {size})"
    return f"# Push a face in\n{size} = {_n(-by)}\n{var} -= extrude({face}, -{size})"


def _mirror(kind, var, params, target, given, shape, names):
    plane = f"Plane({_point(params['origin'])}, z_dir={_point(params['normal'])})"
    return f"# Mirror\n{var} {'+=' if params['combine'] else '='} mirror({var}, {plane})"


def _pattern(kind, var, params, target, given, shape, names):
    import math
    count, by = names.new("count"), names.new("spacing")
    length = math.hypot(*params["direction"])
    if not length:
        raise InputError("direction has no length", hint="Such as [1, 0, 0].")
    step = ", ".join(f"{_n(v / length)} * {by} * n" if v else "0" for v in params["direction"])
    return f"# Repeat in a row\n{count} = {int(params['count'])}\n{by} = {_n(params['spacing'])}\n{var} += [Pos({step}) * {var} for n in range(1, {count})]"


def _around(kind, var, params, target, given, shape, names):
    count, angle = names.new("count"), float(params["angle"])
    if int(params["count"]) < 2 or not any(params["axis"]):
        raise InputError("a pattern around an axis needs a count of 2 or more and an axis", hint='Such as {"count": 6, "axis": [0, 0, 1]}.')
    whole = abs(abs(angle) - 360) < 1e-9
    axis = f"Axis({_point(params['origin'])}, {_point(params['axis'])})"
    return (f"# Repeat around an axis\n{count} = {int(params['count'])}\n"
            f"{var} += [{var}.rotate({axis}, {_n(angle)} / {count if whole else f'({count} - 1)'} * n) for n in range(1, {count})]")


def _placed(params, transform) -> str:
    transform = transform or {}
    if transform.get("scale") not in (None, 1, 1.0) or transform.get("mirror") not in (None, [1, 1, 1]):
        raise InputError("scale and mirror are not used on a part made by code", hint="Give the real sizes.")
    words, centre = [], params.get("center") or (0, 0, 0)
    pos = transform.get("pos") or (0, 0, 0)
    rot = transform.get("rot") or {}
    turn = []
    if rot.get("axis") is not None:
        turn = [f"Location({_point(rot.get('origin') or (0, 0, 0))}, {_n(rot.get('angle_deg') or 0)}, {_point(rot['axis'])})"] if rot.get("angle_deg") else []
        if turn and any(rot.get("origin") or ()):
            raise InputError("a turn about another origin is not used on a part made by code", hint="Give pos and a turn about the shape's own middle.")
    else:
        turn = [f"Rot({a.upper()}={_n(rot[a])})" for a in "zyx" if rot.get(a)]
    if not turn:
        pos, centre = [p + c for p, c in zip(pos, centre)], (0, 0, 0)
    if any(pos):
        words.append(f"Pos{_point(pos)}")
    words += turn
    if any(centre):
        words.append(f"Pos{_point(centre)}")
    return "".join(w + " * " for w in words)


def _hole(kind, var, params, target, given, shape, names):
    from forma_cad import geometry
    sizes = catalogue.hole_sizes(params)
    low, high = geometry.bbox(shape)
    deep = sizes["depth"] or 2 * sum(b - a for a, b in zip(low, high))
    size, at = names.new("hole"), _placed({}, given["transform"])
    out = [f"# {sizes['kind'].capitalize() if sizes['kind'] != 'plain' else 'Drilled'} hole", f"{size} = {_n(sizes['diameter'])}  # Hole diameter",
           f"{var} -= {at}Cylinder({size} / 2, {_n(deep)}, {_DOWN})"]
    if sizes["kind"] == "counterbore":
        out.append(f"{var} -= {at}Cylinder({_n(sizes['cb_diameter'])} / 2, {_n(sizes['cb_depth'])}, {_DOWN})")
    elif sizes["kind"] == "countersink":
        out.append(f"{var} -= {at}Cone({size} / 2, {_n(sizes['cs_diameter'])} / 2, {_n(sizes['cs_depth'])}, {_DOWN})")
    return "\n".join(out)


def _letters(kind, var, params, target, given, shape, names):
    from forma_cad import script_edit
    raised, params = (given["mode"] or "add") != "cut", given["params"]
    if given["mode"] == "intersect":
        raise InputError("a text is engraved or raised", hint='Give mode "cut" or "add".')
    _, face, at, turn = script_edit.text_place(shape, given)
    text, size, depth = names.new("text"), names.new("text_height"), names.new("text_depth")
    return (f"# {'Raise' if raised else 'Engrave'} a text\nfrom garycad import text_on\n{text} = {json.dumps(params['text'], ensure_ascii=False)}\n"
            f"{size} = {_n(params.get('letter_height') or 8)}  # Letter height\n{depth} = {_n(params.get('depth') or 0.6)}  # Text depth\n"
            f"{var} = text_on({var}, face={_this_face(var, shape, face.wrapped)}, text={text}, at={_point(at)}, height={size}, depth={depth}"
            f"{script_edit.text_options(params, 'add' if raised else 'cut', turn)})")


def _solid(kind, var, params, target, given, shape, names):
    way = _WAYS[given["mode"] or "add"]
    if kind == "box":
        made = f"Box({', '.join(_n(v) for v in params['size'])})"
        named = ""
    elif kind == "cone":
        made, named = f"Cone({_n(params['radius1'])}, {_n(params['radius2'])}, {_n(params['height'])})", ""
    else:
        size = names.new("hole" if kind == "cylinder" and way == "-=" else kind)
        named = f"{size} = {_n(2 * params['radius'])}  # {'Hole' if size.startswith('hole') else kind.capitalize()} diameter\n"
        made = f"Cylinder({size} / 2, {_n(params['height'])})" if kind == "cylinder" else f"Sphere({size} / 2)"
    words = {"+=": "Add a", "-=": "Cut a", "&=": "Keep what is inside a"}[way]
    return f"# {words} {kind}\n{named}{var} {way} {_placed(params, given['transform'])}{made}"


_MAKERS = {"fillet": _round_off, "chamfer": _round_off, "shell": _shell, "pushpull": _pushpull, "mirror": _mirror,
           "linear_pattern": _pattern, "circular_pattern": _around, "hole": _hole, "text": _letters}


def words(code: str) -> str:
    """The first line of an edit, for the history."""
    return re.sub(r"^# ", "", code.partition("\n")[0])
