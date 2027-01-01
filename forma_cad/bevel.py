"""Rounding and bevelling edges, and knowing when the kernel got it wrong.

The kernel's makers (`BRepFilletAPI`) say "done" over one in ten of the parts that have holes near the edge, and hand
back a body that lost a hollow, gained a lump or does not close. How much a bevel takes off or fills in can be told
from the edges alone, so each result is held against that. What is wrong is made again one edge at a time, and a
straight or a round edge that still fails, or that is to be done without those that run on from it, is cut with a bar
of the right section."""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, replace

import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeVertex, BRepBuilderAPI_MakeWire
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
from OCP.GC import GC_MakeArcOfCircle
from OCP.GeomAbs import GeomAbs_Circle
from OCP.GCPnts import GCPnts_AbscissaPoint
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Vec
from OCP.TopAbs import TopAbs_IN, TopAbs_OUT, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp

from . import geometry, ops
from .errors import InputError, OpError
from .occt import ShapeMap, as_edge

PLACES = 8          # along an edge, where its faces are looked at
# A right result, over what the edges say it should be: from half of it, where a hole takes the rest, to a little
# more. In cubes of its size, what a bevel may leave at its ends, take beyond them, and take more all round a circle.
LEAST, MOST, SHORT, LONG, ROUND = 0.4, 1.05, 1.6, 0.8, 1.2


@dataclass(frozen=True)
class Cut:
    """What an edge gets: a round, or a bevel whose two sides may differ. `size` is measured on the face that looks most along `side`."""
    size: float
    rounded: bool
    size2: float | None = None
    angle: float | None = None
    side: tuple = (0.0, 0.0, 1.0)

    @property
    def widest(self) -> float:
        return self.size if self.rounded else max(self.size, self.size2 or 0, self.size * math.tan(math.radians(self.angle or 0)))

    def scaled(self, by: float) -> "Cut":
        return replace(self, size=self.size * by, size2=self.size2 and self.size2 * by)

    def backs(self, one, two) -> tuple[float, float]:
        """How far a bevel goes back from the edge over the faces that look along `one` and `two`."""
        if not (self.size2 or self.angle):
            return self.size, self.size
        first = self.leads(one, two)
        other = self.size2
        if not other:
            lean, meet = math.radians(self.angle), math.pi - math.acos(max(-1.0, min(1.0, float(one @ two))))
            if lean + meet > math.pi - 0.02:
                raise InputError(f"an angle of {self.angle:g} degrees never meets the other side of this edge", hint="Use a smaller angle.")
            other = self.size * math.sin(lean) / math.sin(lean + meet)
        return (self.size, other) if first else (other, self.size)

    def leads(self, one, two) -> bool:
        """Whether `size` is measured on the first of two faces. The small parts settle it when both look along `side` as much."""
        way = np.array(self.side, "f8") + (1e-6, 1e-5, 1e-4)
        return one @ way >= two @ way

    def __str__(self) -> str:
        return f"{self.size:g}{f' and {self.size2:g}' if self.size2 else ''} mm"


def bevel(body, edges: list, size: float, *, rounded: bool, shrink: bool = False, trusted: bool = True, only: bool = False,
          size2: float | None = None, angle: float | None = None, side=(0.0, 0.0, 1.0)):
    """Round (`rounded`) or bevel the edges at exactly `size`, or refuse and say what size does fit.

    The kernel goes on from an edge along all that follow it without a corner. With `only` it stops where the named edges end.

    Files saved before 2026-12-22 recorded the size that was asked for and were built at the smaller one that fitted, so
    they replay with `shrink` and come out as they always did. `trusted` is off after the kernel crashed over it."""
    what = "fillet radius" if rounded else "chamfer size"
    if size <= 0:
        raise OpError(f"{what} must be > 0")
    bends, trouble = geometry.Bends(body, 0.01), None
    for info in edges:
        if len(bends.at(info.edge)[0]) > 2:
            raise InputError("the part only touches itself along the edge around ({:.1f}, {:.1f}, {:.1f}), so there is nothing to bevel there"
                             .format(*info.center), hint="Move the hole or the shape that ends on that edge a little.")
    whole, named = Cut(size, rounded, size2, angle, tuple(side)), [info.edge for info in edges]
    for by in (1, 1 / 2, 1 / 4, 1 / 8):
        cut = whole.scaled(by)
        made, right, runs = _by_the_kernel(body, named, cut, trusted)
        if only and runs and sum(map(_length, itertools.chain(*runs))) > sum(map(_length, named)) + 1e-3:
            made, right, runs = None, False, [[edge] for edge in named]
        if not right and runs and (made is not None or not trusted if shrink else only or by == 1):
            again, where = _one_by_one(body, runs, cut, trusted)
            right, made, trouble = again is not None, again or made, trouble or where
        if right and (by == 1 or shrink) or shrink and made is not None:
            return made
        if right:
            raise InputError(f"a {what} of {whole} does not fit here; {cut} does",
                             hint=f"Use {cut.size:g} mm or less, or make the part bigger there.{_at(trouble, edges)}")
    raise InputError(f"a {what} of {whole} does not fit here, and neither does {size / 8:.3g} mm",
                     hint=f"{'Take the edges that run on from it too' if only else 'Pick other edges'}, or make the part bigger there.{_at(trouble, edges)}")


def _at(place, edges: list) -> str:
    """Which of several edges it is. The studio reads the place, and lights that edge."""
    return f" The trouble is at the edge around ({place[0]:.1f}, {place[1]:.1f}, {place[2]:.1f})." if place and len(edges) > 1 else ""


def _by_the_kernel(body, edges: list, cut: Cut, trusted: bool) -> tuple:
    """(what the kernel made or None, whether it is right, the runs of edges it took: a run goes on over smooth joins)."""
    maker, runs = (BRepFilletAPI_MakeFillet if cut.rounded else BRepFilletAPI_MakeChamfer)(body), []
    bends = geometry.Bends(body, 0.01) if cut.size2 or cut.angle else None
    try:
        for edge in edges:
            if bends is None:
                maker.Add(cut.size, edge)
                continue
            if maker.Contour(edge):
                continue        # it is on the run of one before it, and the size of a run is not set twice
            faces, middle = bends.at(edge)[0], _middle(edge)
            one, two = (geometry.way_out(edge, face, middle) for face in (faces[0], faces[-1]))
            face = faces[0] if cut.leads(one, two) else faces[-1]
            if cut.angle:
                cut.backs(one, two)
                maker.AddDA(cut.size, math.radians(cut.angle), edge, face)
            else:
                maker.Add(cut.size, cut.size2, edge, face)
        runs = [[as_edge(maker.Edge(run, at)) for at in range(1, maker.NbEdges(run) + 1)] for run in range(1, maker.NbContours() + 1)]
        if trusted:
            maker.Build()
        if not maker.IsDone():
            return None, False, runs
        made = ops.heal(maker.Shape())
        return made, _is_right(body, made, [edge for run in runs for edge in run], cut), runs
    except InputError:
        raise
    except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
        return None, False, runs


def _one_by_one(body, runs: list, cut: Cut, trusted: bool) -> tuple:
    """(the body, None), or (None, a place on the edge that cannot be done)."""
    for run in runs:
        edges = _left_of(body, run)
        if not edges:
            continue            # a bevel beside it took it away
        made, right, taken = _by_the_kernel(body, edges, cut, trusted)
        # Where an earlier round now runs smoothly into this edge, the kernel would go on around it.
        if right and sum(_length(edge) for chain in taken for edge in chain) < sum(map(_length, edges)) + 1e-3:
            body = made
            continue
        for edge in edges:
            try:
                made = _cut_with_a_bar(body, edge, cut)
                right = made is not None and _is_right(body, made, [edge], cut)
            except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
                right = False
            if not right:
                return None, _place(edge, 0.5)
            body = made
    return body, None


def _length(edge) -> float:
    return GCPnts_AbscissaPoint.Length_s(BRepAdaptor_Curve(edge))


def _middle(edge) -> float:
    curve = BRepAdaptor_Curve(edge)
    return (curve.FirstParameter() + curve.LastParameter()) / 2


def _place(edge, part: float) -> tuple:
    curve = BRepAdaptor_Curve(edge)
    return curve.Value(curve.FirstParameter() + part * (curve.LastParameter() - curve.FirstParameter())).Coord()


def _left_of(body, run: list) -> list:
    """The edges of a body that are still there from a run of edges it had, whole or cut shorter."""
    def on_the_run(edge) -> bool:
        spots = [BRepBuilderAPI_MakeVertex(gp_Pnt(*_place(edge, part))).Vertex() for part in (0.3, 0.6)]
        return any(all(BRepExtrema_DistShapeShape(spot, old).Value() < 1e-5 for spot in spots) for old in run)
    return [info.edge for info in geometry.enumerate_edges(body) if on_the_run(info.edge)]


# -- is it right --------------------------------------------------------------

def _is_right(body, made, edges: list, cut: Cut) -> bool:
    if ops._sound(body) and not ops._sound(made) or _hollows(made) != _hollows(body):
        return False
    bends, cube, off, on = geometry.Bends(body, 0.01), cut.widest ** 3, [0.0, 0.0], [0.0, 0.0]        # the least and the most of each
    for edge in edges:
        faces, out, in_ = bends.at(edge)
        amount, turned = _amount(edge, faces, cut)
        for change, there in ((off, out), (on, in_)):
            if there:
                change[0] += 0 if out and in_ else max(0, LEAST * amount - SHORT * cube)
                change[1] += MOST * amount + (LONG + ROUND * turned) * cube
    change = ops.volume(made) - ops.volume(body)
    return on[0] - off[1] <= change <= on[1] - off[0] and abs(change) > 1e-9


def _hollows(shape) -> int:
    """How many hollows are shut in it: a solid has one shell around it, and one more for each."""
    counts = []
    for kind in (TopAbs_SHELL, TopAbs_SOLID):
        found = ShapeMap()
        TopExp.MapShapes_s(shape, kind, found)
        counts.append(found.Extent())
    return counts[0] - counts[1]


def _amount(edge, faces: list, cut: Cut) -> tuple[float, float]:
    """How much a bevel takes off or fills in: its section times the length of the edge. And how far round the edge goes."""
    curve, total, turned, before = BRepAdaptor_Curve(edge), 0.0, 0.0, None
    first, step = curve.FirstParameter(), (curve.LastParameter() - curve.FirstParameter()) / PLACES
    for at in (first + step * (k + 0.5) for k in range(PLACES)):
        point, along = gp_Pnt(), gp_Vec()
        curve.D1(at, point, along)
        one, two = geometry.way_out(edge, faces[0], at), geometry.way_out(edge, faces[-1], at)
        turn = math.acos(max(-1.0, min(1.0, float(one @ two))))
        if cut.rounded:
            section = (math.tan(turn / 2) - turn / 2) * cut.size * cut.size
        else:
            section = math.sin(turn) / 2 * math.prod(cut.backs(one, two))
        total += section * along.Magnitude() * step
        turned += before.Angle(along) if before else 0
        before = along
    return total, turned / (2 * math.pi) * PLACES / (PLACES - 1)


# -- one edge by itself, with a bar -------------------------------------------

def _cut_with_a_bar(body, edge, cut: Cut):
    """For a straight edge between two flat faces, or a round one whose sides stand alike all the way: what the bevel takes off
    or fills in, as a bar of its section. None for any other, or when the size does not fit."""
    faces, out, in_ = geometry.Bends(body, 0.01).at(edge)
    curve = BRepAdaptor_Curve(edge)
    if out == in_ or len(faces) != 2:
        return None
    first, last = curve.FirstParameter(), curve.LastParameter()
    turned = curve.GetType() == GeomAbs_Circle
    start, end = (np.array(_place(edge, part)) for part in (0, 1))
    one, two = (geometry.way_out(edge, face, first) for face in faces)
    if turned:
        axis = curve.Circle().Axis()
        turn = _turning(np.array(axis.Direction().Coord()), np.array(axis.Location().Coord()))
    else:
        length = float(np.linalg.norm(end - start))
        if abs(length - _length(edge)) > 1e-6 or any(geometry._face_metrics(face)[0] != "plane" for face in faces):
            return None
        turn = lambda place, part, way=False: place if way else place + part * (end - start)  # noqa: E731
    span = last - first
    if turned and any(np.linalg.norm(geometry.way_out(edge, face, first + part * span) - turn(way, part * span, True)) > 1e-4
                      for face, way in zip(faces, (one, two)) for part in (0.3, 0.7, 1)):
        return None             # its sides lean another way further on
    meet = float(one @ two)
    side = math.sqrt(1 - meet * meet)
    into = [(one * meet - two) / side, (two * meet - one) / side]        # over each face, away from the edge
    if in_:
        into = [-way for way in into]
    backs = (cut.size * math.tan(math.acos(meet) / 2),) * 2 if cut.rounded else cut.backs(one, two)
    inside = BRepClass3d_SolidClassifier(body)
    for way, back in zip(into, backs):
        fits = 0
        for part in (k / 10 for k in range(1, 10)):
            place = turn(start + back * way, part * span if turned else part)
            inside.Perform(gp_Pnt(*map(float, place)), 1e-6)
            fits += inside.State() != TopAbs_OUT
        if fits < 5:
            return None         # the face is narrower than the bevel
    if not turned and out:
        along, back = (end - start) / length, max(backs)
        start, end = start - along * _free(inside, start, -along, one + two, back), end + along * _free(inside, end, along, one + two, back)
    feet = [start + back * way for way, back in zip(into, backs)]
    corners = [gp_Pnt(*map(float, place)) for place in (start, *feet)]
    sides = [BRepBuilderAPI_MakeEdge(corners[0], corners[1]).Edge(), None, BRepBuilderAPI_MakeEdge(corners[2], corners[0]).Edge()]
    if cut.rounded:
        towards = (one + two) if out else -(one + two)      # from the middle of the round to the edge
        centre = start - towards * cut.size / (1 + meet)
        top = centre + cut.size * towards / np.linalg.norm(towards)
        sides[1] = BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(corners[1], gp_Pnt(*map(float, top)), corners[2]).Value()).Edge()
    else:
        sides[1] = BRepBuilderAPI_MakeEdge(corners[1], corners[2]).Edge()
    section = BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(*sides).Wire()).Face()
    if turned:
        axis = curve.Circle().Axis()
        bar = BRepPrimAPI_MakeRevol(section, gp_Ax1(axis.Location(), axis.Direction()), span).Shape()
    else:
        bar = BRepPrimAPI_MakePrism(section, gp_Vec(*map(float, end - start))).Shape()
    made, fits = ops._combined(body, [bar], "cut" if out else "fuse")
    return made if fits else None


def _turning(axis, middle):
    """A function that turns a place, or with `way` a direction, about an axis."""
    def turn(place, angle: float, way: bool = False):
        off = place if way else place - middle
        turned = off * math.cos(angle) + np.cross(axis, off) * math.sin(angle) + axis * (axis @ off) * (1 - math.cos(angle))
        return turned if way else turned + middle
    return turn


def _free(inside, end, along, out, back: float) -> float:
    """How far past the end of an edge the bar may go on: over a slanted end, but not into a wall."""
    steps = 16
    for k in range(1, steps + 1):
        past = 2 * back * k / steps
        inside.Perform(gp_Pnt(*map(float, end + along * past - out * back * 0.01)), 1e-7)
        if inside.State() == TopAbs_IN:
            return 2 * back * (k - 1) / steps
    return 2 * back
