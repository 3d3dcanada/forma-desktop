"""The names GaryCAD uses from OCCT that changed with version 8, in one place.

OCCT 8 replaced its generated collection classes (`TopTools_*`) with templates, whose Python
names spell out what they hold; renamed every downcast (`TopoDS.Face_s` is `TopoDS.Face`); and no
longer hands Python the numbers of a box in one call. Import those from here.

`tight` measures. OCCT 8's own `AddOptimal` can report a free-form shape smaller than it is
(github.com/Open-Cascade-SAS/OCCT/issues/1604), so the vendored `cad` package's measurement,
which does not, is used for every shape that has a free-form face. It also reports a part larger
than it is when a ball or ring on it was cut: a 20 mm box with a ball scooped out of its side came
out at 23 mm, the ball's far end counted in. So here a ball or ring counts only where its face is.

Importing this module also mends the kernel's STEP readers and its writer of named parts, for
everything in the process, a script's `import_step` and `export_step` included (`_mended`, `_careful`).
"""
from __future__ import annotations

import math
import sys

import OCP.STEPCAFControl
import OCP.STEPControl
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepTools import BRepTools
from OCP.collections import (
    DataMap_TCollection_AsciiString_TCollection_AsciiString as TextMap,
    IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as AncestorMap,
    IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as ShapeMap,
    List_TopoDS_Shape as ShapeList,
)
from OCP.ElSLib import ElSLib
from OCP.GeomAbs import GeomAbs_SurfaceType
from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec
from OCP.IFSelect import IFSelect_ReturnStatus
from OCP.Message import Message, Message_Gravity
from OCP.TCollection import TCollection_AsciiString
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_Orientation, TopAbs_ShapeEnum, TopAbs_State
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopoDS import TopoDS

__all__ = ["AncestorMap", "NamedStepReader", "NamedStepWriter", "ShapeList", "ShapeMap", "PlainStepReader", "StepReader", "as_edge", "as_face", "as_shell", "as_solid", "items", "limits", "loose", "outline", "sound", "tight"]

as_edge, as_face, as_shell, as_solid = TopoDS.Edge, TopoDS.Face, TopoDS.Shell, TopoDS.Solid

# The STEP reader and writer print a report of every file, into whatever this process prints.
for _printer in Message.DefaultMessenger_s().Printers():
    _printer.SetTraceLevel(Message_Gravity.Message_Fail)


_SEAM, _SHELLS, _SOLIDS = "FixShape.FixSeamMode", "FixShape.FixShellOrientationMode", "FixShape.FixSolidMode"
PlainStepReader = OCP.STEPControl.STEPControl_Reader        # what other programs with this kernel read with


def _mended(kind):
    """A STEP reader that gives back the part that is in the file.

    The kernel's own throws the seam of a round face away and then guesses on which side of its edge the face is: a ball
    on the corner of a box came back as a corner scooped out. And where a cavity touches the outside along a line, it
    makes the cavity a body of its own, which fills it."""
    class Reader(kind):
        def ReadFile(self, name, *more):  # noqa: N802 — the kernel's name for it
            status = super().ReadFile(name, *more)      # which forgets what was set before
            if status == IFSelect_ReturnStatus.IFSelect_RetDone:
                _set(self, _what_it_takes(name))
            return status
    Reader.__name__ = Reader.__qualname__ = kind.__name__
    return Reader


def _what_it_takes(path) -> dict[str, str]:
    """The settings that read the balls of this file right: the kernel's own, or those that keep the seams. Neither does
    for every part. What the file says is found by reading it without any repair: then the faces are not finished, but
    each has its edges, and the direction of an edge tells on which side of it the face lies."""
    with open(path, "rb") as file:
        text = file.read()
    fixes = {_SHELLS: "0"} if b"BREP_WITH_VOIDS" in text else {}
    if b"SPHERICAL_SURFACE" not in text:
        return fixes

    def read(settings: dict):
        reader = PlainStepReader()                      # a second reading by the same one crashes the kernel
        reader.ReadFile(path)
        _set(reader, settings)
        reader.TransferRoots()
        return reader.OneShape()
    try:
        told, seams = _beside_edges(read({_SOLIDS: "0"})), {**fixes, _SEAM: "1"}
        ordinary = _misread(read(fixes), told)
        return seams if ordinary and _misread(read(seams), told) < ordinary else fixes
    except Exception:  # noqa: BLE001 — a damaged file, on which the reading itself says what is wrong
        return fixes


def _set(reader, settings: dict[str, str]) -> None:
    fixes = TextMap()
    for name, value in settings.items():
        fixes.Bind(TCollection_AsciiString(name), TCollection_AsciiString(value))
    reader.SetShapeFixParameters(fixes)


def outline(face) -> list:
    """The edges one can see: neither a pole, which is an edge without length, nor the seam, which the face has twice."""
    edges, explorer = [], TopExp_Explorer(face, TopAbs_ShapeEnum.TopAbs_EDGE)
    while explorer.More():
        edges.append(as_edge(explorer.Current()))
        explorer.Next()
    return [edge for edge in edges if not BRep_Tool.Degenerated_s(edge) and sum(edge.IsSame(other) for other in edges) == 1]


def _balls(shape) -> list:
    """Every ball face, as (what tells it from other balls, the face, the ball). A part inside of a ball and one around
    it are two kinds."""
    found, explorer = [], TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_FACE)
    while explorer.More():
        face = as_face(explorer.Current())
        explorer.Next()
        surface = BRepAdaptor_Surface(face, False)
        if surface.GetType() == GeomAbs_SurfaceType.GeomAbs_Sphere:
            ball = surface.Sphere()
            found.append(((*(round(value, 3) for value in (*ball.Location().Coord(), ball.Radius())),
                           (face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED) != ball.Position().Direct()), face, ball))
    return found


def _beside_edges(shape) -> list:
    """(which ball, a point, whether the face is there), on both sides of the middle of every edge of a ball."""
    balls, points = _balls(shape), []
    for kind, face, ball in balls:
        centre, radius = gp_Vec(*ball.Location().Coord()), ball.Radius()
        others = [edge for other, near, _ in balls if other == kind and not near.IsSame(face) for edge in outline(near)]
        for edge in outline(as_face(face.Oriented(TopAbs_Orientation.TopAbs_FORWARD))):
            curve, at, along = BRepAdaptor_Curve(edge), gp_Pnt(), gp_Vec()
            first, last = curve.FirstParameter(), curve.LastParameter()
            curve.D1((first + last) / 2, at, along)
            across = (gp_Vec(*at.Coord()) - centre).Crossed(along)
            if (edge.Orientation() == TopAbs_Orientation.TopAbs_REVERSED) == ball.Position().Direct():
                across.Reverse()
            step = across.Normalized() * min(1e-2 * radius, 1e-1 * along.Magnitude() * (last - first))
            for side, inside in ((step, True), (step.Reversed(), False)):
                if inside or not any(edge.IsSame(other) for other in others):      # there the ball goes on in another face
                    out = (gp_Vec(*at.Coord()) - centre + side).Normalized() * radius + centre
                    points.append((kind, gp_Pnt(out.X(), out.Y(), out.Z()), inside))
    return points


def _misread(shape, told: list) -> int:
    """How many of those points are not as told."""
    faces = [(kind, face) for kind, face, _ in _balls(shape)]
    return sum(inside != any(kind == other and BRepClass_FaceClassifier(face, point, 1e-6).State() != TopAbs_State.TopAbs_OUT
                             for other, face in faces) for kind, point, inside in told)


def _careful(kind):
    """A STEP writer whose balls every reader takes the right way round (`step_out`)."""
    class Writer(kind):
        def Transfer(self, document, *more):  # noqa: N802 — the kernel's name for it
            if isinstance(document, TDocStd_Document):
                from .step_out import make_readable
                make_readable(document)
            return super().Transfer(document, *more)
    Writer.__name__ = Writer.__qualname__ = kind.__name__
    return Writer


StepReader = _mended(OCP.STEPControl.STEPControl_Reader)
NamedStepReader = _mended(OCP.STEPCAFControl.STEPCAFControl_Reader)
NamedStepWriter = _careful(OCP.STEPCAFControl.STEPCAFControl_Writer)
sys.modules["OCP.STEPControl"].STEPControl_Reader = StepReader
sys.modules["OCP.STEPCAFControl"].STEPCAFControl_Reader = NamedStepReader
sys.modules["OCP.STEPCAFControl"].STEPCAFControl_Writer = NamedStepWriter
# build123d has them already when it was imported before this.
if "build123d.importers" in sys.modules:
    sys.modules["build123d.importers"].STEPCAFControl_Reader = NamedStepReader
if "build123d.exporters3d" in sys.modules:
    sys.modules["build123d.exporters3d"].STEPCAFControl_Writer = NamedStepWriter


def sound(shape) -> bool:
    """On one core. The warm process reads and writes files as well, and once it has threads, every job that forks from it hangs."""
    return BRepCheck_Analyzer(shape, True, False).IsValid()


def items(shapes) -> list:
    """What a kernel list holds. Python's own `list()` takes 0.4 ms over one, however short it is: 40 times this."""
    rest, out = ShapeList(shapes), []
    while not rest.IsEmpty():
        out.append(rest.First())
        rest.RemoveFirst()
    return out


def limits(box) -> tuple[float, float, float, float, float, float]:
    """(xmin, ymin, zmin, xmax, ymax, zmax) of a box that is not empty."""
    low, high = box.CornerMin(), box.CornerMax()
    return low.X(), low.Y(), low.Z(), high.X(), high.Y(), high.Z()


def loose(shape) -> tuple[float, float, float, float, float, float]:
    """The quick box: it holds the shape, and may be larger than it by the kernel's tolerance."""
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    return limits(box)


def tight(shape) -> tuple[float, float, float, float, float, float]:
    """The measured box of the exact shape, whatever mesh it carries. This is the one for sizes."""
    from cad.engine.kernel.bounds import optimal_box
    faces = ShapeMap()
    TopExp.MapShapes_s(shape, TopAbs_ShapeEnum.TopAbs_FACE, faces)
    surfaces = [(face, BRepAdaptor_Surface(face, False)) for face in (as_face(faces.FindKey(i)) for i in range(1, faces.Extent() + 1))]
    if any(surface.GetType() not in _REACH for _, surface in surfaces):
        return limits(optimal_box(shape))
    box = Bnd_Box()
    for kind in (TopAbs_ShapeEnum.TopAbs_EDGE, TopAbs_ShapeEnum.TopAbs_VERTEX):
        found = ShapeMap()
        TopExp.MapShapes_s(shape, kind, found)
        for i in range(1, found.Extent() + 1):
            one = found.FindKey(i)
            if kind == TopAbs_ShapeEnum.TopAbs_VERTEX or not BRep_Tool.Degenerated_s(as_edge(one)):
                BRepBndLib.AddOptimal_s(one, box, False, False)
    size = list(limits(box))
    for face, surface in surfaces:
        for axis, point, u, v in _REACH[surface.GetType()](surface):
            if size[axis] <= point[axis] <= size[axis + 3]:
                continue
            if _on_face(face, surface, u, v):
                size[axis], size[axis + 3] = min(size[axis], point[axis]), max(size[axis + 3], point[axis])
    return tuple(size)


def _on_face(face, surface, u: float, v: float) -> bool:
    """Whether the place (u, v) of its surface is part of the face, and not on an edge of it."""
    u0, _, v0, _ = BRepTools.UVBounds_s(face)
    u = u0 + (u - u0) % math.tau                         # both go round; a face may begin anywhere
    if surface.IsVPeriodic():
        v = v0 + (v - v0) % math.tau
    return BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-9).State() == TopAbs_State.TopAbs_IN


def _no_reach(surface):
    """A flat, round or conical face goes nowhere further than its edges do."""
    return ()


def _reach_of_ball(surface):
    ball = surface.Sphere()
    centre, radius = _numbers(ball.Location()), ball.Radius()
    for axis in range(3):
        for side in (-radius, radius):
            point = [*centre]
            point[axis] += side
            yield axis, point, *ElSLib.Parameters_s(ball, gp_Pnt(*point))


def _reach_of_ring(surface):
    """Along an axis a ring goes furthest at the two ends of its tube on either side. Straight up from a ring that lies flat
    that is a whole circle: any one point of it will do, for where the circle leaves the face it meets an edge."""
    ring = surface.Torus()
    centre, up, across = (_numbers(what) for what in (ring.Location(), ring.Axis().Direction(), ring.XAxis().Direction()))
    for axis in range(3):
        out = [(i == axis) - up[axis] * up[i] for i in range(3)]
        length = sum(value * value for value in out) ** 0.5
        out = [value / length for value in out] if length > 1e-9 else across
        for side in (-ring.MajorRadius(), ring.MajorRadius()):
            for end in (-ring.MinorRadius(), ring.MinorRadius()):
                point = [centre[i] + side * out[i] + end * (i == axis) for i in range(3)]
                yield axis, point, *ElSLib.Parameters_s(ring, gp_Pnt(*point))


def _numbers(what) -> tuple[float, float, float]:
    return what.X(), what.Y(), what.Z()


_REACH = {
    GeomAbs_SurfaceType.GeomAbs_Plane: _no_reach,
    GeomAbs_SurfaceType.GeomAbs_Cylinder: _no_reach,
    GeomAbs_SurfaceType.GeomAbs_Cone: _no_reach,
    GeomAbs_SurfaceType.GeomAbs_Sphere: _reach_of_ball,
    GeomAbs_SurfaceType.GeomAbs_Torus: _reach_of_ring,
}
