"""Hollowing a part out: what is left are the points closer than the wall to a face that stays.

The kernel's own way (`BRepOffsetAPI_MakeThickSolid`) fails on every other part that has holes or bosses, and some of
those times it hands the part back as it was and calls that done. The wall can be put together from its pieces instead:
a slab behind each face that stays, a rod along each inner edge and a ball at each inner corner. Made of triangles
that is quick and does not fail, but it is no part to go on with, so it judges. Made exactly it takes some seconds, and
is there for when the kernel's own way was wrong."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import manifold3d as m3
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Mode
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe, BRepOffsetAPI_MakeThickSolid
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism, BRepPrimAPI_MakeSphere
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_JoinType
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt, gp_Vec

from . import geometry, mesh_fallback, ops, tessellate
from .errors import InputError, OpError
from .occt import ShapeList

NEAR = 0.015            # of the wall: how far the exact answer may be from the one in triangles
PIECES_MAX = 80         # the kernel takes a tenth of a second for each
PATIENCE_S = 8
PLAIN = ("plane", "cylinder", "cone", "sphere", "torus")       # half a minute goes into a free-form one
FINE = (0.1, 0.35)      # length and angle the triangles may stray
SIDES = 16              # of a rod
BENDS = 24              # rods along a round edge


@dataclass
class _Wall:
    """What the wall is made of."""
    thickness: float
    faces: list = field(default_factory=list)       # that stay
    inner: list = field(default_factory=list)       # edges the material runs around, as at the foot of a boss
    rims: list = field(default_factory=list)        # (edge, face that stays, how far it goes on) at a slanted opening


def hollow(body, opened: list, thickness: float):
    """The part as a wall of that thickness, open where the faces in `opened` were."""
    if thickness <= 0:
        raise OpError("shell thickness must be > 0")
    parts = _parts(body, opened, thickness)
    whole, wall = ops.volume(body), _in_triangles(body, parts).volume()
    if wall > whole * (1 - 1e-4):
        raise InputError(f"a wall of {thickness:g} mm fills this part, so there is nothing to hollow out",
                         hint="Use a thinner wall, or open a bigger face.")
    for way in (_by_the_kernel, _in_pieces):
        try:
            made = way(body, opened, parts)
        except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
            continue
        if made is not None and ops._has_solid(made) and ops._sound(made) and abs(ops.volume(made) - wall) <= NEAR * wall:
            return made
    raise OpError(f"this part cannot be hollowed out to a wall of {thickness:g} mm from there",
                  hint="Hollow it out before the holes and small shapes go in, or try another wall or another face.")


def _parts(body, opened: list, thickness: float) -> _Wall:
    parts = _Wall(thickness)
    gone = [info.face for info in opened]
    parts.faces = [info for info in geometry.enumerate_faces(body) if not any(info.face.IsSame(face) for face in gone)]
    bends = geometry.Bends(body, 1)
    for info in geometry.enumerate_edges(body):
        beside, out, in_ = bends.at(info.edge)
        if in_:
            parts.inner.append(info)
        elif out:
            open_side = [face for face in beside if any(face.IsSame(other) for other in gone)]
            stays = [face for face in beside if not any(face.IsSame(other) for other in gone)]
            if len(open_side) == len(stays) == 1:
                lean = _lean(info, stays[0], open_side[0])
                if 1e-4 < lean < 0.9:       # behind a face that leans in, the slab ends short of the opening
                    parts.rims.append((info, stays[0], open_side[0], thickness * lean / math.sqrt(1 - lean * lean)))
    return parts


def _lean(info, face, opening) -> float:
    curve = BRepAdaptor_Curve(info.edge)
    middle = (curve.FirstParameter() + curve.LastParameter()) / 2
    return float(geometry.way_out(info.edge, face, middle) @ geometry.way_out(info.edge, opening, middle))


def _along(info) -> list[tuple[float, np.ndarray]]:
    """Places on an edge: its ends, and between them as many as its bend needs."""
    curve = BRepAdaptor_Curve(info.edge)
    steps = 1 if info.curve_type == "line" else BENDS
    return [(at, np.array(curve.Value(at).Coord())) for at in np.linspace(curve.FirstParameter(), curve.LastParameter(), steps + 1)]


def _onward(info, face, opening, at: float) -> np.ndarray:
    """The way a face would go on past its edge at the opening."""
    out, up = geometry.way_out(info.edge, face, at), geometry.way_out(info.edge, opening, at)
    onward = up - out * (up @ out)
    return onward / np.linalg.norm(onward)


# -- from triangles -----------------------------------------------------------

def _in_triangles(body, parts: _Wall) -> m3.Manifold:
    BRepTools.Clean_s(body)         # a finer mesh would be kept
    BRepMesh_IncrementalMesh(body, FINE[0], False, FINE[1], True)
    wall, clouds = parts.thickness, []
    for info in parts.faces:
        net = tessellate.triangles_of(info.face)
        if net is not None:
            corners, away, index = net[:3]
            behind = corners - wall * away / np.linalg.norm(away, axis=1)[:, None]
            clouds += [np.vstack([corners[three], behind[three]]) for three in index]
    ball = np.asarray(m3.Manifold.sphere(wall, SIDES).to_mesh().vert_properties)[:, :3]
    for info in parts.inner:
        places = [place for _at, place in _along(info)]
        clouds += [np.vstack([ball + a, ball + b]) for a, b in zip(places, places[1:])]
    for info, face, opening, more in parts.rims:
        ribs = []
        for at, place in _along(info):
            past, back = place + more * _onward(info, face, opening, at), wall * geometry.way_out(info.edge, face, at)
            ribs.append(np.array([place, past, place - back, past - back]))
        clouds += [np.vstack(pair) for pair in zip(ribs, ribs[1:])]
    points, triangles = mesh_fallback.shape_to_mesh(body, FINE[0])
    solid = m3.Manifold(m3.Mesh(vert_properties=points, tri_verts=triangles))
    if solid.is_empty():
        raise OpError("the part is not closed, so it cannot be hollowed out")
    return solid ^ m3.Manifold.batch_boolean([m3.Manifold.hull_points(cloud) for cloud in clouds], m3.OpType.Add)


# -- exact --------------------------------------------------------------------

def _by_the_kernel(body, opened: list, parts: _Wall):
    away = ShapeList()
    for info in opened:
        away.Append(info.face)
    maker = BRepOffsetAPI_MakeThickSolid()
    maker.MakeThickSolidByJoin(body, away, -parts.thickness, 1.0e-3)
    maker.Build()
    return ops.heal(maker.Shape()) if maker.IsDone() else None


def _in_pieces(body, _opened, parts: _Wall):
    """Take the wall off the part, one kind of piece at a time; what is left is the hollow."""
    if len(parts.faces) + len(parts.inner) > PIECES_MAX or any(info.surface_type not in PLAIN for info in parts.faces):
        return None
    wall, begun = parts.thickness, time.monotonic()
    flat = [_slab(info, wall) for info in parts.faces if info.normal is not None]
    round_ = [_slab(info, wall) for info in parts.faces if info.normal is None]
    for info, face, opening, more in parts.rims:
        if info.curve_type != "line" or geometry._face_metrics(face)[0] != "plane":
            continue            # a sliver at a round opening, too small for the judge
        (first, a), (_last, b) = _along(info)
        past = more * _onward(info, face, opening, first)
        flat.append(_prism([a, b, b + past, a + past], -wall * geometry.way_out(info.edge, face, first)))
    ends: dict = {}
    for info in parts.inner:
        for end in info.endpoints:
            ends.setdefault(tuple(round(v, 5) for v in end), []).append(end)
    rods = [_rod(info, wall) for info in parts.inner]
    balls = [BRepPrimAPI_MakeSphere(gp_Pnt(*meet[0]), wall).Shape() for meet in ends.values() if len(meet) > 1]
    inside = body
    for kind in (flat, round_, rods, balls):
        together = ops.boolean_all(inside, kind, "cut") if len(kind) > 1 else None
        if together is not None:
            inside = together
            continue
        for piece in kind:
            if time.monotonic() - begun > PATIENCE_S:
                return None
            inside = _cut(inside, piece)
    return _cut(body, inside)


def _cut(body, tool):
    for shift in (0.0, ops.NUDGE_MM):
        made, fits = ops._combined(body, [ops._nudged(tool, shift)], "cut")
        if fits and ops._has_solid(made):
            return made
    raise OpError("the pieces of the wall do not add up")


def _slab(info, wall: float):
    if info.normal is not None:
        return ops._prism_from_face(info.face, geometry.outward_vec(info, -wall))
    maker = BRepOffset_MakeOffset()
    maker.Initialize(info.face, -wall, 1e-4, BRepOffset_Mode.BRepOffset_Skin, False, False, GeomAbs_JoinType.GeomAbs_Arc, True, False)
    maker.MakeOffsetShape()
    if not maker.IsDone():
        raise OpError("the kernel cannot thicken this face")
    return maker.Shape() if ops.volume(maker.Shape()) > 0 else maker.Shape().Reversed()


def _rod(info, wall: float):
    if info.curve_type == "line":
        start, end = map(np.array, info.endpoints)
        length = float(np.linalg.norm(end - start))
        return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*start), gp_Dir(*(end - start))), wall, length).Shape()
    curve, start, along = BRepAdaptor_Curve(info.edge), gp_Pnt(), gp_Vec()
    curve.D1(curve.FirstParameter(), start, along)
    ring = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(start, gp_Dir(along)), wall)).Edge()
    disc = BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(ring).Wire()).Face()
    return BRepOffsetAPI_MakePipe(BRepBuilderAPI_MakeWire(info.edge).Wire(), disc).Shape()


def _prism(corners, along):
    outline = BRepBuilderAPI_MakePolygon()
    for corner in corners:
        outline.Add(gp_Pnt(*map(float, corner)))
    outline.Close()
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(outline.Wire()).Face(), gp_Vec(*map(float, along))).Shape()
