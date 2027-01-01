"""Taking hold of a part: a side is pulled and its neighbours go on, corners go somewhere else, and a hole or a round is taken away.

The kernel says "done" over wrong solids here, and its own test calls them valid: the top of a box that is rounded all over,
pulled 3 mm up, gave 19,015 mm³ in a box that holds 11,700. So each result is held against what the change can give, and what
cannot be is refused. A round beside what moves is taken off, and put back on the edge that is there afterwards."""
from __future__ import annotations

import math

import numpy as np
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire, BRepBuilderAPI_Sewing
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp_Face
from OCP.BRepLib import BRepLib
from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Mode
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_CurveType, GeomAbs_JoinType
from OCP.gp import gp_Pnt, gp_Vec
from OCP.ShapeFix import ShapeFix_Face, ShapeFix_Solid
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_SHELL, TopAbs_SOLID, TopAbs_VERTEX, TopAbs_WIRE
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS, TopoDS_Compound

from . import bevel, geometry, ops
from .errors import InputError, OpError
from .occt import ShapeMap, as_edge, as_face, as_shell, as_solid, tight

NEAR = 1e-4
TOO_FAR = "Pull it less far."
_AS = {TopAbs_EDGE: as_edge, TopAbs_FACE: as_face, TopAbs_SHELL: as_shell, TopAbs_SOLID: as_solid, TopAbs_VERTEX: TopoDS.Vertex}


def parts(shape, kind) -> list:
    found = ShapeMap()
    TopExp.MapShapes_s(shape, kind, found)
    return [_AS.get(kind, TopoDS.Wire)(found.FindKey(n)) for n in range(1, found.Extent() + 1)]


def ends(shape) -> np.ndarray:
    """Every corner of a shape, a row for each."""
    return np.array([BRep_Tool.Pnt_s(one).Coord() for one in parts(shape, TopAbs_VERTEX)]).reshape(-1, 3)


def _solid(shells: list):
    """One solid of its outside and the hollows in it, the right way round."""
    made = [ShapeFix_Solid().SolidFromShell(shell) for shell in shells]
    if len(made) == 1:
        solid = made[0]
        BRepLib.OrientClosedSolid_s(solid)
        return solid
    made.sort(key=lambda one: -abs(ops.volume(one)))
    whole = made[0]
    BRepLib.OrientClosedSolid_s(whole)
    for hollow in made[1:]:
        BRepLib.OrientClosedSolid_s(hollow)
        whole = ops.boolean(whole, hollow, "cut")
    return whole


def _alone(body, faces: list, make):
    """Do it to the one piece that has these faces, and keep the others beside it."""
    solids = parts(body, TopAbs_SOLID)
    if len(solids) < 2:
        return make(body)
    own = [solid for solid in solids if any(one.IsSame(face) for one in parts(solid, TopAbs_FACE) for face in faces)]
    if len(own) != 1:
        raise InputError("these sides are on pieces that do not touch", hint="Take them one after the other.")
    build, all_ = BRep_Builder(), TopoDS_Compound()
    build.MakeCompound(all_)
    for solid in solids:
        build.Add(all_, make(solid) if solid.IsSame(own[0]) else solid)
    return all_


# -- what is beside a side ----------------------------------------------------

class _Around:
    """The faces beside each other, and which of them run into one another without a corner."""

    def __init__(self, body):
        self.bends = geometry.Bends(body, 1.0)

    def beside(self, face, smooth: bool | None = None) -> list:
        found: list = []
        for edge in parts(face, TopAbs_EDGE):
            sides, out, in_ = self.bends.at(edge)
            if smooth is None or smooth != (out or in_):
                found += [side for side in sides if not side.IsSame(face) and not any(side.IsSame(one) for one in found)]
        return found


def _radius(face) -> float | None:
    """Of a round between two sides: how round it is."""
    on = BRepAdaptor_Surface(face)
    kind = geometry._SURFACE_TYPE.get(on.GetType(), "other")
    return on.Cylinder().Radius() if kind == "cylinder" else on.Torus().MinorRadius() if kind == "torus" else on.Sphere().Radius() if kind == "sphere" else None


def _is_flat(face) -> bool:
    return geometry._SURFACE_TYPE.get(BRepAdaptor_Surface(face).GetType(), "other") == "plane"


def _is_round(around: _Around, face) -> bool:
    """A round that runs into the sides beside it, and not a hole or a post."""
    return not _is_flat(face) and _radius(face) is not None and len([one for one in around.beside(face, smooth=True)]) >= 2


def _corners_of(face) -> list:
    return [np.array(BRep_Tool.Pnt_s(one).Coord()) for one in parts(face, TopAbs_VERTEX)]


def _rounds_at(around: _Around, sides: list) -> list:
    """The rounds that run into these sides, with the balls between them."""
    found: list = []
    has = lambda face: any(face.IsSame(one) for one in found)  # noqa: E731
    for side in sides:
        first = [face for face in around.beside(side, smooth=True) if not _is_flat(face)]
        for face in first:
            if not has(face):
                found.append(face)
        ends = _corners_of(side)
        for face in first:
            for ball in around.beside(face, smooth=True):
                if not _is_flat(ball) and not has(ball) and not any(ball.IsSame(one) for one in sides) \
                        and any(np.linalg.norm(a - b) < NEAR for a in _corners_of(ball) for b in ends):
                    found.append(ball)
    return found


def _bore(face):
    """The axis of a round hole: (a point on it, the way it goes), or None for anything else."""
    on = BRepAdaptor_Surface(face)
    if geometry._SURFACE_TYPE.get(on.GetType()) != "cylinder" or _out(face) > 0:
        return None
    axis = on.Cylinder().Axis()
    return np.array(axis.Location().Coord()), np.array(axis.Direction().Coord())


def _one_bore(a, b) -> bool:
    """Whether two round holes lie on one line, as the two of a counterbore do."""
    a, b = _bore(a), _bore(b)
    return a is not None and b is not None and np.linalg.norm(np.cross(a[1], b[1])) < 1e-4 and np.linalg.norm(np.cross(b[0] - a[0], a[1])) < 1e-3


def _whole(body, face) -> list:
    """All sides of the hole or the bump that a side belongs to. It ends where it stands in the middle of another side: that
    side has a second outline there. Empty when it is no such thing, but a side of the part itself."""
    edges = ShapeMap()
    TopExp.MapShapes_s(body, TopAbs_EDGE, edges)
    beside: dict = {}                           # {edge: [(a side at it, whether it lies on an inner outline of that side)]}
    for side in parts(body, TopAbs_FACE):
        outer = BRepTools.OuterWire_s(side)
        for wire in parts(side, TopAbs_WIRE):
            for edge in parts(wire, TopAbs_EDGE):
                beside.setdefault(edges.FindIndex(edge), []).append((side, not wire.IsSame(outer)))
    found, stands, last = [face], False, 0
    has = lambda side: any(side.IsSame(one) for one in found)  # noqa: E731
    while last < len(found):
        for edge in parts(found[last], TopAbs_EDGE):
            for side, within in beside.get(edges.FindIndex(edge), []):
                # Not from the hole to what it is in, but from there to what is in it. The step of a counterbore is no such end.
                step = within and _is_flat(side) and any(_one_bore(found[last], other) for rim in parts(side, TopAbs_EDGE) for other, _ in beside.get(edges.FindIndex(rim), []) if not other.IsSame(found[last]))
                if (not within or step) and not has(side):
                    found.append(side)
        last += 1
    for side in found:
        stands = stands or any(within and not has(other) for edge in parts(side, TopAbs_EDGE) for other, within in beside.get(edges.FindIndex(edge), []))
    return found if stands else []


def without(body, faces: list, whole: bool = False):
    """The part with these faces gone and its neighbours grown together: a hole is filled, a round taken off. With `whole` all
    of the hole or the bump goes that a face belongs to, and of a round only itself."""
    faces = [getattr(face, "face", face) for face in faces]
    if whole:
        around = _Around(body)
        for face in list(faces):
            faces += [one for one in ([] if _is_round(around, face) else _whole(body, face)) if not any(one.IsSame(other) for other in faces)]
    try:
        maker = BRepAlgoAPI_Defeaturing()
        maker.SetShape(body)
        for face in faces:
            maker.AddFaceToRemove(face)
        maker.SetRunParallel(False)
        maker.Build()
        made = maker.Shape() if maker.IsDone() else None
    except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
        made = None
    solids = parts(made, TopAbs_SOLID) if made is not None and not made.IsNull() else []
    if len(solids) == 1:
        made = solids[0]
    before = parts(body, TopAbs_FACE)
    if not solids or len(parts(made, TopAbs_FACE)) >= len(before) or not ops._sound(made) or len(solids) != len(parts(body, TopAbs_SOLID)):
        raise InputError("the part cannot close over it: the sides around it do not meet", hint="Take what is beside it away with it, or first.")
    return ops.heal(made)


# -- a side that is pulled ----------------------------------------------------

def pull(body, faces: list, distance: float):
    """Move sides of any kind along the way they look, and let their neighbours go on. More than nought adds material."""
    around, picked = _Around(body), [info.face for info in faces]
    if all(_is_round(around, face) for face in picked):
        return _alone(body, picked, lambda own: _other_round(own, picked, -distance))
    return _alone(body, picked, lambda own: _pulled(own, faces, distance, around))


def _pulled(body, faces: list, distance: float, around: _Around):
    closing = [info.face for info in faces if info.surface_type == "cylinder" and _radius(info.face) + _out(info.face) * distance <= NEAR]
    if closing and all(_out(face) < 0 for face in closing) and len(closing) == len(faces):
        return without(body, closing)       # a hole that is pulled shut
    rounds = _rounds_at(around, [info.face for info in faces])
    if not rounds:
        return _offset(body, faces, distance)
    sizes = [_radius(face) for face in rounds]
    if any(size is None for size in sizes):
        raise InputError("something that is not round runs into this side", hint="Pull it Straight Up, or take what is beside it off first.")
    bare = without(body, rounds)
    here = [_found(bare, info, 0) for info in faces]
    if any(one is None for one in here):
        raise InputError("the rounds beside this side cannot be taken off", hint="Pull it Straight Up.")
    marks = _marks_for(here, rounds, sizes)
    tall = _offset(bare, here, distance)
    after = [_found(tall, info, distance) for info in here]
    move = {id(info): np.array(info.normal) * distance if info.normal else np.zeros(3) for info in here}
    return _rounded_again(tall, after, [(place + move[id(info)], kind, size) for info, place, kind, size in marks])


def _marks_for(sides: list, rounds: list, sizes: list) -> list:
    """Which edge of the bare sides each round was on: (the side, its middle, its kind, the radius)."""
    marks = []
    for face, size in zip(rounds, sizes):
        _kind, _area, middle, _normal = geometry._face_metrics(face)
        edges = [(math.dist(edge.center, middle), side, edge) for side in sides for edge in _edges(side.face)]
        far, side, edge = min(edges, key=lambda one: one[0])
        if far > 3 * size:
            raise InputError("the rounds beside this side cannot be put back", hint="Pull it Straight Up.")
        if not any(np.linalg.norm(np.array(edge.center) - place) < NEAR for _side, place, _k, _s in marks):
            marks.append((side, np.array(edge.center), edge.curve_type, size))
    return marks


def _edges(face) -> list:
    return geometry.enumerate_edges(face)


def _rounded_again(body, sides: list, marks: list):
    """Put rounds on the edges that are where these were. Those of one size go on together, as they run on in each other."""
    for size in sorted({round(size, 6) for _place, _kind, size in marks}):
        own, edges = [mark for mark in marks if round(mark[2], 6) == size], geometry.enumerate_edges(body)
        picked: list = []
        for place, kind, _size in own:
            like = [edge for edge in edges if edge.curve_type == kind]
            best = min(like, key=lambda edge: math.dist(edge.center, place), default=None)
            if best is None:
                raise InputError("the rounds beside it have no edge to go back on", hint=TOO_FAR)
            if best not in picked:
                picked.append(best)
        body = bevel.bevel(body, picked, size, rounded=True)
    return body


def _other_round(body, faces: list, by: float):
    """A round that came without a step of its own gets another radius: less where material is added."""
    for face in faces:
        around, old = _Around(body), _radius(face)
        size = old + by * _out(face)
        middle = geometry._face_metrics(face)[2]
        bare = without(body, [face])
        if size <= NEAR:
            body = bare
            continue
        was = [np.array(edge.center) for edge in geometry.enumerate_edges(body)]
        new = [edge for edge in geometry.enumerate_edges(bare) if min(np.linalg.norm(np.array(edge.center) - one) for one in was) > NEAR]
        best = min(new, key=lambda edge: math.dist(edge.center, middle), default=None)
        if best is None or not around:
            raise InputError("this round cannot be changed by itself", hint="Take it off, and round the edge again.")
        body = bevel.bevel(bare, [best], size, rounded=True)
    return body


def _out(face) -> int:
    """1 for a post, where outward is away from its axis, and -1 for the wall of a hole."""
    on = BRepAdaptor_Surface(face)
    u, v = (on.FirstUParameter() + on.LastUParameter()) / 2, (on.FirstVParameter() + on.LastVParameter()) / 2
    point, normal = gp_Pnt(), gp_Vec()
    BRepGProp_Face(face).Normal(u, v, point, normal)
    kind = geometry._SURFACE_TYPE.get(on.GetType(), "other")
    if kind == "cylinder":
        axis = on.Cylinder().Axis()
        way = np.array(axis.Direction().Coord())
        from_ = np.array(point.Coord()) - np.array(axis.Location().Coord())
        from_ -= way * (from_ @ way)
    elif kind == "torus":
        ring = on.Torus()
        way, centre = np.array(ring.Axis().Direction().Coord()), np.array(ring.Location().Coord())
        flat = np.array(point.Coord()) - centre
        flat -= way * (flat @ way)
        from_ = np.array(point.Coord()) - centre - flat / np.linalg.norm(flat) * ring.MajorRadius()
    elif kind == "sphere":
        from_ = np.array(point.Coord()) - np.array(on.Sphere().Location().Coord())
    else:
        return 1
    return 1 if from_ @ np.array(normal.Coord()) > 0 else -1


def _offset(body, faces: list, distance: float):
    """The kernel's own offset of a few faces, held against what it can give."""
    try:
        maker = BRepOffset_MakeOffset()
        maker.Initialize(body, 0.0, 1e-4, BRepOffset_Mode.BRepOffset_Skin, False, False, GeomAbs_JoinType.GeomAbs_Intersection)
        for info in faces:
            maker.SetOffsetOnFace(info.face, distance)
        maker.MakeOffsetShape()
        shells = parts(maker.Shape(), TopAbs_SHELL) if maker.IsDone() else []
        made = ops.heal(_solid(shells)) if len(shells) == len(parts(body, TopAbs_SHELL)) else None
    except (OpError, InputError):
        raise
    except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
        made = None
    if made is None or not _can_be(body, made, faces, distance):
        raise InputError("this side cannot go that far with its neighbours going on", hint=TOO_FAR)
    return made


def _found(body, info, distance: float):
    """The side on another shape, `distance` further out."""
    faces = [one for one in geometry.enumerate_faces(body) if one.surface_type == info.surface_type]
    if info.normal is not None:
        way = np.array(info.normal)
        faces = [one for one in faces if np.array(one.normal) @ way > 1 - 1e-8 and abs((np.array(one.center) - info.center) @ way - distance) < 1e-3]
    elif info.surface_type == "cylinder":
        own, wanted = BRepAdaptor_Surface(info.face).Cylinder(), _radius(info.face) + _out(info.face) * distance
        way, at = np.array(own.Axis().Direction().Coord()), np.array(own.Axis().Location().Coord())

        def same(one) -> bool:
            axis = BRepAdaptor_Surface(one.face).Cylinder().Axis()
            return abs(_radius(one.face) - wanted) < 1e-3 and np.linalg.norm(np.cross(np.array(axis.Direction().Coord()), way)) < 1e-6 \
                and np.linalg.norm(np.cross(np.array(axis.Location().Coord()) - at, way)) < 1e-3
        faces = [one for one in faces if same(one)]
    return min(faces, key=lambda one: math.dist(one.center, info.center), default=None)


def _can_be(body, made, faces: list, distance: float) -> bool:
    """Whether a pull can have given this: every side is where it must be, and what was added is between its old and its new
    area times the way it went."""
    if not ops._sound(made) or len(parts(made, TopAbs_SOLID)) != len(parts(body, TopAbs_SOLID)):
        return False
    least = most = 0.0
    for info in faces:
        now = _found(made, info, distance)
        if now is None:
            return False
        two, loose = sorted((info.area, now.area)), info.surface_type not in ("plane", "cylinder")
        least += two[0] * (0.5 if loose else 0.98)
        most += two[1] * (1.5 if loose else 1.02)
    more, less = (made, body) if distance > 0 else (body, made)
    size, change = ops.volume(made), ops.volume(more) - ops.volume(less)
    left = _between(more, less)     # a floor that ran out through the bottom has more volume to lose than the part had there
    if left is None or abs(ops.volume(left) - change) > 1e-3 * max(1.0, change):
        return False
    low, high = np.array(tight(made)[:3]), np.array(tight(made)[3:])
    return least * abs(distance) - 1e-6 <= change <= most * abs(distance) + 1e-6 and size <= np.prod(high - low) * (1 + 1e-6)


# -- corners that go somewhere else -------------------------------------------

def corners(body, _picked: list, at: list, to: list):
    """Move corners, each from its place in `at` to the one in `to`. A side that is no longer flat becomes triangles."""
    places = [(np.array(a, "f8"), np.array(b, "f8")) for a, b in zip(at, to)]
    places = [(a, b) for a, b in places if np.linalg.norm(b - a) > 1e-9]
    if not places:
        return body
    around, there = _Around(body), ends(body)
    for a, _b in places:
        if min((np.linalg.norm(end - a) for end in there), default=1) > 1e-3:
            raise InputError("the corner that was moved is not there any more", hint="Move another one.")
    faces = [as_face(one) for one in parts(body, TopAbs_FACE)]
    near = [face for face in faces if any(np.linalg.norm(end - a) < 1e-3 for end in _corners_of(face) for a, _b in places)]
    return _alone(body, near, lambda own: _bare_corners(own, places, near, around))


def _bare_corners(body, places: list, near: list, around: _Around):
    sides = [face for face in near if _is_flat(face)]
    sides += [side for face in near if _is_round(around, face) for side in around.beside(face, smooth=True) if _is_flat(side)]     # they move too, once it is off
    rounds = _rounds_at(around, sides)
    rounds += [face for face in near if _is_round(around, face) and not any(face.IsSame(one) for one in rounds)]
    if not rounds:
        return _corners(body, places)
    sizes = [_radius(face) for face in rounds]
    if any(size is None for size in sizes):
        raise InputError("something that is not round is on this corner", hint="Move the corner first.")
    try:
        bare = without(body, rounds)
        there = ends(bare)
        moves: list = []
        for a, b in places:                 # where a round began the sharp corner is what the hand has hold of
            sharp = min(there, key=lambda end: np.linalg.norm(end - a))
            if not any(np.linalg.norm(sharp - old) < NEAR for old, _new in moves):
                moves.append((sharp, sharp + (b - a)))
        go = lambda point: next((new for old, new in moves if np.linalg.norm(old - point) < 1e-3), point)  # noqa: E731
        marks, was = [], [np.array(edge.center) for edge in geometry.enumerate_edges(body)]
        new = [edge for edge in geometry.enumerate_edges(bare) if min(np.linalg.norm(np.array(edge.center) - one) for one in was) > NEAR]
        for face, size in zip(rounds, sizes):
            middle = geometry._face_metrics(face)[2]
            edge = min(new, key=lambda one: math.dist(one.center, middle), default=None)
            if edge is None or edge.curve_type != "line":
                continue
            place = sum(go(np.array(end)) for end in edge.endpoints) / 2
            if not any(np.linalg.norm(place - one[0]) < NEAR for one in marks):
                marks.append((place, "line", size))
        return _rounded_again(_corners(bare, moves), [], marks)
    except OpError as exc:
        raise InputError(f"a round of {max(sizes):g} mm is on this corner, and cannot go with it", hint="Move the corner first, then round it.") from exc


def _corners(body, places: list):
    near = lambda p: next((k for k, (a, _b) in enumerate(places) if np.linalg.norm(a - p) < 1e-3), None)  # noqa: E731
    infos = geometry.enumerate_faces(body)
    touched = [info for info in infos if any(near(end) is not None for end in _corners_of(info.face))]
    if any(info.surface_type != "plane" for info in touched):
        raise InputError("this corner is on a round side", hint="Pull the side itself, or a corner between flat ones.")
    if any(_holes(info.face) for info in touched):
        try:                                        # what is in a side that only gets another outline stays where it is
            made = ops.heal(_moved(body, places, near, inside=True))
            if ops._sound(made) and len(parts(made, TopAbs_SOLID)) == 1:
                return made
        except InputError:
            pass
    pits = _pits(infos, touched)
    whole = without(body, pits) if pits else body
    made = _moved(whole, places, near)
    if pits:
        plug, bump = _between(whole, body), _between(body, whole)
        far = 3 * max(np.linalg.norm(b - a) for a, b in places)
        for info in geometry.enumerate_faces(plug) if plug is not None else ():
            side = next((one for one in touched if info.normal is not None and np.array(info.normal) @ one.normal > 1 - 1e-6
                         and abs((np.array(info.center) - one.center) @ one.normal) < 1e-6), None)
            if side is not None:
                plug = ops.boolean(plug, BRepPrimAPI_MakePrism(info.face, gp_Vec(*(np.array(side.normal) * far))).Shape(), "fuse")
        if plug is not None:
            made = ops.boolean(made, plug, "cut")
        if bump is not None:
            made = ops.boolean(made, bump, "fuse")
    made = ops.heal(made)
    if not ops._sound(made) or len(parts(made, TopAbs_SOLID)) != 1:
        raise InputError("the part would run through itself", hint="Move it less far.")
    return made


def _between(one, other):
    """What the first has and the second has not, or None."""
    try:
        made = ops.boolean(one, other, "cut")
    except OpError:
        return None
    return made if abs(ops.volume(made)) > 1e-6 else None


def _pits(infos: list, touched: list) -> list:
    """The walls and floors of the holes in these sides, and what stands on them: a raised O with the floor inside it too."""
    edges = lambda shape: parts(shape, TopAbs_EDGE)  # noqa: E731
    rims = [edge for info in touched for wire in _holes(info.face) for edge in edges(wire)]
    borders = [edge for info in touched for edge in edges(_rim(info.face))]
    rest = [info for info in infos if not any(info is one for one in touched)]
    first = [info for info in rest if any(edge.IsSame(rim) for edge in edges(info.face) for rim in rims)]

    def grown(meets) -> list:                       # its walls, and then what is behind them
        found, more = list(first), bool(first)
        while more:
            own = [edge for info in found for edge in edges(info.face)]
            new = [info for info in rest if not any(info is one for one in found)
                   and meets(any(edge.IsSame(one) for one in own) for edge in edges(_rim(info.face)))]
            found, more = [*found, *new], bool(new)
        return found

    # Where a hole comes out it is a hole in that side as well, and there it ends. One that runs into the outside is only its pocket.
    found = grown(any)
    return grown(all) if any(edge.IsSame(one) for info in found for edge in edges(info.face) for one in borders) else found


def _rim(face):
    from OCP.BRepTools import BRepTools
    return BRepTools.OuterWire_s(face)


def _holes(face) -> list:
    from OCP.TopAbs import TopAbs_WIRE
    rim = _rim(face)
    return [wire for wire in parts(face, TopAbs_WIRE) if not wire.IsSame(rim)]


def _moved(body, places: list, near, inside: bool = False):
    """The solid with its corners elsewhere: the sides that touch them are laid again, and the others stay as they are.
    With `inside` the holes in a side stay in it, which works as long as it stays in its plane."""
    sew, triangles, size = BRepBuilderAPI_Sewing(1e-5), [], ops.volume(body)
    for shape in parts(body, TopAbs_FACE):
        face = as_face(shape)
        if not any(near(end) is not None for end in _corners_of(face)):
            sew.Add(face)
            continue
        ring, edges = _ring(face)
        spots = [places[k][1] if (k := near(point)) is not None else point for point in ring]
        curves = {n: edge for n, edge in enumerate(edges) if BRepAdaptor_Curve(edge).GetType() != GeomAbs_CurveType.GeomAbs_Line}
        if any(near(ring[k]) is not None for n in curves for k in (n, (n + 1) % len(ring))):
            raise InputError("a round edge ends at this corner", hint="Take the round off first, or move another corner.")
        whole, fan = _poly(spots, curves), _fan(ring, near, geometry._face_metrics(face)[3])
        three = [[spots[k] for k in one] for one in fan]
        triangles += three
        size += sum(np.linalg.det(new) - np.linalg.det([ring[k] for k in one]) for new, one in zip(three, fan)) / 6
        if whole is not None:
            if _tangled(spots):
                raise InputError("the part would run through itself", hint="Move it less far.")
            sew.Add(_with_holes(whole, face) if inside and _holes(face) else whole)
            continue
        if curves:
            raise InputError("this side has a round edge, so it cannot be bent", hint="Move the corner along the side.")
        for one in three:
            flat = _poly(one)
            if flat is not None:            # three in a line are no side
                sew.Add(flat)
    sew.Perform()
    shells = parts(sew.SewedShape(), TopAbs_SHELL)
    if len(shells) != len(parts(body, TopAbs_SHELL)) or sew.NbFreeEdges():
        raise InputError("the part would not close any more", hint="Move it less far.")
    made = _solid(shells)
    if _crosses(triangles) or size <= 1e-9 or abs(ops.volume(made) - size) > 1e-6 * max(1.0, size):     # less than nought is inside out
        raise InputError("the part would run through itself", hint="Move it less far.")
    return made


def _ring(face) -> tuple[list, list]:
    """The corners around a side, and the edge that begins at each."""
    from OCP.BRepTools import BRepTools_WireExplorer
    out, edges, walk = [], [], BRepTools_WireExplorer(_rim(face), face)
    while walk.More():
        out.append(np.array(BRep_Tool.Pnt_s(walk.CurrentVertex()).Coord()))
        edges.append(walk.Current())
        walk.Next()
    return out, edges


def _poly(points: list, curves: dict | None = None):
    """A flat side of these corners, or None when they do not lie in one plane. `curves` are the edges that are not straight."""
    kept = [n for n, point in enumerate(points) if np.linalg.norm(point - points[(n + 1) % len(points)]) > 1e-6]     # corners that were put on each other are one
    curves, points = {n: curves[k] for n, k in enumerate(kept) if k in curves} if curves else None, [points[k] for k in kept]
    around = sum((np.cross(a, b) for a, b in zip(points, [*points[1:], *points[:1]])), np.zeros(3))
    if np.linalg.norm(around) < 1e-9:
        return None
    way = around / np.linalg.norm(around)
    if max(abs((point - points[0]) @ way) for point in points) > 1e-6:
        return None
    line = BRepBuilderAPI_MakeWire()
    for n, (a, b) in enumerate(zip(points, [*points[1:], points[0]])):
        line.Add((curves or {}).get(n) or BRepBuilderAPI_MakeEdge(gp_Pnt(*map(float, a)), gp_Pnt(*map(float, b))).Edge())
    if not line.IsDone():
        return None
    made = BRepBuilderAPI_MakeFace(line.Wire(), True)
    return made.Face() if made.IsDone() else None


def _with_holes(whole, face):
    """The new outline of a side with the holes that the old one had, when they are still inside it."""
    _type, _area, middle, normal = geometry._face_metrics(face)
    if max(abs((end - middle) @ normal) for end in ends(whole)) > 1e-6:
        raise InputError("the side leaves its plane", hint="Move it less far.")
    rim, maker = _rim(whole), BRepBuilderAPI_MakeFace(whole)
    for wire in _holes(face):
        spot = BRep_Tool.Pnt_s(parts(wire, TopAbs_VERTEX)[0])
        if BRepClass_FaceClassifier(whole, spot, 1e-6).State() != TopAbs_IN or BRepExtrema_DistShapeShape(wire, rim).Value() < 1e-6:
            raise InputError("a hole would run out of the side", hint="Move it less far.")
        maker.Add(wire)
    fix = ShapeFix_Face(maker.Face())
    fix.FixOrientation()
    return fix.Face()


def _tangled(points: list) -> bool:
    """Whether two edges around a flat side go through each other."""
    way = sum((np.cross(a, b) for a, b in zip(points, [*points[1:], points[0]])), np.zeros(3))
    side = lambda a, b, p: np.cross(b - a, p - a) @ way  # noqa: E731
    edges, slack = list(zip(points, [*points[1:], points[0]])), 1e-9 * (way @ way)
    return any(side(a, b, c) * side(a, b, d) < -slack and side(c, d, a) * side(c, d, b) < -slack
               for n, (a, b) in enumerate(edges) for c, d in edges[n + 1:])


def _fan(ring: list, near, normal) -> list:
    """Triangles of a side as places in its ring, from the first corner that moved where that works, and cut off one by one where it does not."""
    normal = np.array(normal)
    if sum((np.cross(a, b) for a, b in zip(ring, [*ring[1:], ring[0]])), np.zeros(3)) @ normal < 0:
        normal = -normal
    turn = lambda a, b, c: np.cross(ring[b] - ring[a], ring[c] - ring[a]) @ normal  # noqa: E731
    count, first = len(ring), next(k for k, point in enumerate(ring) if near(point) is not None)
    order = [(first + k) % count for k in range(count)]
    fan = [(order[0], order[k], order[k + 1]) for k in range(1, count - 1)]
    if all(turn(*three) > 1e-9 for three in fan):
        return fan
    left, out = order[:], []
    while len(left) > 3:
        for k in range(len(left)):
            a, b, c = left[k - 1], left[k], left[(k + 1) % len(left)]
            clear = all(min(turn(a, b, p), turn(b, c, p), turn(c, a, p)) <= 1e-9 for p in left if p not in (a, b, c))
            if turn(a, b, c) > 1e-9 and clear:
                out.append((a, b, c))
                del left[k]
                break
        else:
            raise InputError("this side cannot be bent", hint="Move the whole side instead.")
    return [*out, tuple(left)]


def _crosses(triangles: list) -> bool:
    """Whether two of the sides that were laid anew go through each other."""
    if not triangles:
        return False
    three = np.array(triangles, "f8")
    size = max(1.0, float(np.abs(three).max()))
    for n in range(len(three)):
        for m in range(n + 1, len(three)):
            if _hit(three[n], three[m], size * 1e-7) or _hit(three[m], three[n], size * 1e-7):
                return True
    return False


def _hit(one, two, slack: float) -> bool:
    """Whether an edge of the first goes through the inside of the second."""
    a, b, c = two
    way = np.cross(b - a, c - a)
    long = np.linalg.norm(way)
    if long < 1e-12:
        return False
    way = way / long
    for p, q in ((one[0], one[1]), (one[1], one[2]), (one[2], one[0])):
        dp, dq = (p - a) @ way, (q - a) @ way
        if dp * dq >= 0 or min(abs(dp), abs(dq)) < slack:
            continue
        at = p + (q - p) * dp / (dp - dq)
        if all(np.cross(v - u, at - u) @ way > slack * np.linalg.norm(v - u) for u, v in ((a, b), (b, c), (c, a))):
            return True
    return False
