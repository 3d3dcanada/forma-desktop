"""A shape made ready to be written as STEP, so that other programs read back what was written.

Every program with the OCCT kernel (FreeCAD, slicers, build123d) can read a ball that stands on an edge or corner inside
out: where the edge of a round face runs through a pole of the ball, its reader takes the wrong side of the edge for the
face. A ball looks the same around any axis, so here such a face gets an axis whose poles lie elsewhere."""
from __future__ import annotations

import math
import os
import tempfile

from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_ExtPC
from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
from OCP.BRepTools import BRepTools_ReShape
from OCP.GeomAbs import GeomAbs_SurfaceType
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopAbs import TopAbs, TopAbs_ShapeEnum
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopoDS import TopoDS_Shape, TopoDS_Wire

from . import geometry, ops
from .occt import PlainStepReader, ShapeList, ShapeMap, as_edge, as_face, items, outline, sound

AXES = ((0.3, 0.5, 0.81), (-0.62, 0.37, 0.69), (0.71, -0.29, 0.64), (0.23, 0.83, -0.51), (-0.47, -0.41, 0.78))


def readable(shape: TopoDS_Shape) -> TopoDS_Shape:
    """The same shape, in a form that the kernel's plain reader reads back as it is. The shape itself when that does,
    and when nothing helps."""
    count, size = len(_balls(shape)), ops.volume(shape)
    if not count:
        return shape
    best, grade = shape, _read_back(shape, size)
    for first in range(len(AXES)):
        if grade == 2:
            break
        made = shape
        for i in range(count):
            made = _with_turned(made, i, AXES[first:] + AXES[:first], size)
        better = _read_back(made, size)
        if better > grade:
            best, grade = made, better
    return best


def _balls(shape) -> list:
    """Every ball face that has both an edge and a seam."""
    faces, found = ShapeMap(), []
    TopExp.MapShapes_s(shape, TopAbs_ShapeEnum.TopAbs_FACE, faces)
    for i in range(1, faces.Extent() + 1):
        face = as_face(faces.FindKey(i))
        surface = BRepAdaptor_Surface(face, False)
        if surface.GetType() == GeomAbs_SurfaceType.GeomAbs_Sphere and 0 < len(outline(face)) < len(_edges(face)):
            found.append((face, surface.Sphere()))
    return found


def _with_turned(shape, which: int, axes, size: float) -> TopoDS_Shape:
    """The shape with this ball on the first axis that leaves the shape sound and as large as it was."""
    balls = _balls(shape)
    for axis in axes if which < len(balls) else ():
        try:
            new = BRepTools_ReShape()
            _turn(new, *balls[which], axis)
            made = new.Apply(shape)
            if sound(made) and abs(ops.volume(made) - size) <= 1e-6 * abs(size):
                return made
        except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
            continue
    return shape


def make_readable(document) -> None:
    """The same for every part of a document that is about to be written. Names stay; so do colours, also those that
    are kept for the bodies inside a part."""
    from OCP.collections import Sequence_TDF_Label
    from OCP.TNaming import TNaming_Builder
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool
    tool, labels = XCAFDoc_DocumentTool.ShapeTool_s(document.Main()), Sequence_TDF_Label()
    tool.GetShapes(labels)
    changed = False
    for i in range(1, labels.Length() + 1):
        label = labels.Value(i)
        if not XCAFDoc_ShapeTool.IsSimpleShape_s(label):
            continue
        old = XCAFDoc_ShapeTool.GetShape_s(label)
        new = readable(old)
        if new.IsSame(old):
            continue
        inside = Sequence_TDF_Label()
        XCAFDoc_ShapeTool.GetSubShapes_s(label, inside)
        bodies = list(zip(geometry.solids_in(old), geometry.solids_in(new)))
        tool.SetShape(label, new)
        for j in range(1, inside.Length() + 1):
            kept = XCAFDoc_ShapeTool.GetShape_s(inside.Value(j))
            for body, other in bodies:
                if kept.IsSame(body):
                    TNaming_Builder(inside.Value(j)).Generated(other)
        changed = True
    if changed:
        tool.UpdateAssemblies()          # they hold the shapes of their parts, and names go by the shape


def _read_back(shape, size: float) -> int:
    """What the plain reader makes of it: 2 the same part, 1 as large but with flaws, 0 another part."""
    with tempfile.TemporaryDirectory(prefix="garycad-step-") as folder:
        path = os.path.join(folder, "part.step")
        writer = STEPControl_Writer()
        writer.Transfer(shape, STEPControl_AsIs)
        writer.Write(path)
        reader = PlainStepReader()
        reader.ReadFile(path)
        try:
            reader.TransferRoots()
            read = reader.OneShape()
            return (1 + sound(read)) if abs(ops.volume(read) - size) <= 1e-5 * abs(size) else 0
        except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
            return 0


def _edges(face) -> list:
    found, explorer = [], TopExp_Explorer(face, TopAbs_ShapeEnum.TopAbs_EDGE)
    while explorer.More():
        found.append(as_edge(explorer.Current()))
        explorer.Next()
    return found


def _turn(new: BRepTools_ReShape, face, ball, axis) -> None:
    """Put a piece of the same ball with another axis in the place of this face. An edge that its seam crosses is in two then."""
    whole = BRepPrimAPI_MakeSphere(gp_Ax2(ball.Location(), gp_Dir(*axis)), ball.Radius()).Face()
    border = outline(face)
    arguments, tools = ShapeList(), ShapeList()
    arguments.Append(whole)
    for edge in border:
        tools.Append(edge)
    cut = BRepAlgoAPI_Splitter()
    cut.SetArguments(arguments)
    cut.SetTools(tools)
    cut.SetNonDestructive(True)
    cut.Build()
    _, size, center, _ = geometry._face_metrics(face)
    pieces = ShapeMap()
    TopExp.MapShapes_s(cut.Shape(), TopAbs_ShapeEnum.TopAbs_FACE, pieces)
    for i in range(1, pieces.Extent() + 1):
        piece = as_face(pieces.FindKey(i))
        _, area, middle, _ = geometry._face_metrics(piece)
        if abs(area - size) <= 1e-4 * size and math.dist(center, middle) <= 1e-3 * ball.Radius():
            break
    else:
        raise ValueError("no piece of the ball is this face")
    out = face.Orientation() if BRepAdaptor_Surface(face, False).Sphere().Position().Direct() else TopAbs.Reverse_s(face.Orientation())
    new.Replace(face, piece.Oriented(out))
    corners = ShapeMap()
    for edge in border:
        TopExp.MapShapes_s(edge, TopAbs_ShapeEnum.TopAbs_VERTEX, corners)
    for i in range(1, corners.Extent() + 1):
        for other in items(cut.Modified(corners.FindKey(i))):
            new.Replace(corners.FindKey(i), other.Oriented(corners.FindKey(i).Orientation()))
    for edge in border:
        parts = items(cut.Modified(edge))
        if not parts:
            continue
        builder, wire = BRep_Builder(), TopoDS_Wire()
        builder.MakeWire(wire)
        for part in parts:
            builder.Add(wire, _along(as_edge(part), edge))
        new.Replace(edge, wire if len(parts) > 1 else _along(as_edge(parts[0]), edge))


def _along(part, edge):
    """This piece of an edge, in the direction of the whole."""
    a, b = BRepAdaptor_Curve(part), BRepAdaptor_Curve(edge)
    p, q, u, v = gp_Pnt(), gp_Pnt(), gp_Vec(), gp_Vec()
    a.D1((a.FirstParameter() + a.LastParameter()) / 2, p, u)
    b.D1(BRepExtrema_ExtPC(BRepBuilderAPI_MakeVertex(p).Vertex(), edge).Parameter(1), q, v)
    same = (u.Dot(v) > 0) == (part.Orientation() == edge.Orientation())
    return part if same else as_edge(part.Reversed())
