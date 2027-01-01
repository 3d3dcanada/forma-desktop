"""What a part looks like from a side: its visible, hidden and tangent edges, as exact curves.

Hidden-line compound selection is adapted from cadgen.eng_drawing at v0.7.17,
Copyright (c) 2026 Thompson Labs LLC, MIT. See UPSTREAM-LICENSE.txt.
"""

from dataclasses import dataclass, field

from build123d import GeomType, Vector, import_step
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_CurveType

from forma_cad.occt import tight

HEAVY = 5, 40            # degree and control points of a curve. Where a bevelled hole goes through a round wall the kernel makes 14 and 132
FINE = 1e-3              # mm, how far a drawn line may be from the exact one


@dataclass
class ProjectedView:
    """The edges of a view, as exact curves around the middle of the part."""
    name: str
    visible: list = field(default_factory=list)
    smooth: list = field(default_factory=list)       # where a round runs into a flat face: not an edge one can feel
    hidden: list = field(default_factory=list)
    bbox_2d: tuple = (0, 0, 0, 0)  # min_x, min_y, max_x, max_y


# Pure view DIRECTIONS, not camera positions. A projection aims at the CENTER of the
# shape, so a fixed origin like (0, -100, 0) against a part whose center sits at
# z=18 gave a view axis tilted ~10 degrees off horizontal — every "front view" was actually a
# tilted view, and on a tall assembly the tilt reached ~22 degrees.
# The camera is now placed along the axis FROM the shape's own center, so front is front.
STANDARD_VIEWS = {
    "front":  {"dir": (0, -1, 0), "up": (0, 0, 1)},
    "back":   {"dir": (0, 1, 0),  "up": (0, 0, 1)},
    "right":  {"dir": (1, 0, 0),  "up": (0, 0, 1)},
    "left":   {"dir": (-1, 0, 0), "up": (0, 0, 1)},
    "top":    {"dir": (0, 0, 1),  "up": (0, 1, 0)},
    "bottom": {"dir": (0, 0, -1), "up": (0, -1, 0)},
    "iso":    {"dir": (1, -1, 1), "up": (0, 0, 1)},
}


def load_step(filepath):
    return import_step(filepath)


def corners(model) -> tuple[Vector, Vector]:
    """The lowest and the highest corner of the box around it. build123d's own box counts parts of a ball that were cut away."""
    box = tight(model.wrapped)
    return Vector(*box[:3]), Vector(*box[3:])


def project_view(model, view_name):
    if view_name not in STANDARD_VIEWS:
        raise ValueError(f"Unknown view: {view_name}. Use: {list(STANDARD_VIEWS.keys())}")

    view_cfg = STANDARD_VIEWS[view_name]
    direction = Vector(*view_cfg["dir"]).normalized()
    up = Vector(*view_cfg["up"])

    low, high = corners(model)
    center = (low + high) / 2
    distance = max((high - low).length * 3.0, 100.0)

    # One line may come back for each face beside it, and both visible and hidden. It is drawn once, as the first.
    seen, kinds = set(), []
    for edges in _drawing_projection(_lighter(model.wrapped), center + direction * distance, up, center):
        kinds.append([edge for edge in edges if not ((key := _edge_key(edge)) in seen or seen.add(key))])
    bounds = [edge.bounding_box() for edges in kinds for edge in edges]
    if not bounds:
        raise ValueError(f"{view_name} projection contains no drawable edges")
    return ProjectedView(view_name, *kinds, (min(b.min.X for b in bounds), min(b.min.Y for b in bounds),
                                             max(b.max.X for b in bounds), max(b.max.Y for b in bounds)))


def _edge_key(edge):
    if edge.geom_type == GeomType.CIRCLE and edge.is_closed:
        center = edge.arc_center
        return ('circle', round(center.X, 6), round(center.Y, 6), round(edge.radius, 6))
    points = tuple((round(x, 6), round(y, 6)) for x, y in edge_points(edge, 8))
    return ('edge', min(points, points[::-1]))


def _lighter(shape):
    """The shape with light curves in place of heavy ones, for its pictures alone. Two heavy ones that cover each other in a view took the
    kernel seconds: 16 s for the four views of a box with one bevelled cable hole."""
    from OCP.GeomAbs import GeomAbs_Shape
    from OCP.ShapeCustom import ShapeCustom, ShapeCustom_RestrictionParameters
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from forma_cad.occt import as_edge
    edges = TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_EDGE)
    while edges.More():
        curve = BRepAdaptor_Curve(as_edge(edges.Current()))
        if curve.GetType() == GeomAbs_CurveType.GeomAbs_BSplineCurve:
            exact = curve.BSpline()
            if exact.Degree() > HEAVY[0] and exact.NbPoles() > HEAVY[1]:
                break
        edges.Next()
    else:
        return shape
    smooth = GeomAbs_Shape.GeomAbs_C1
    try:
        light = ShapeCustom.BSplineRestriction_s(shape, FINE, FINE, 5, 100, smooth, smooth, True, True, ShapeCustom_RestrictionParameters())
    except Exception:       # the kernel could not: the heavy ones are as good, and slower
        return shape
    return shape if light.IsNull() else light


def _drawing_projection(shape, origin, up, center):
    """Project hidden sharp edges and silhouettes, excluding hidden tangencies.

    Adapted from text-to-cad v0.7.17 cadgen.eng_drawing (MIT). A hidden
    cylinder seam or fillet transition is not a manufactured feature boundary.
    """
    from build123d import Edge
    from build123d.topology import downcast
    from OCP.BRepLib import BRepLib
    from OCP.gp import gp_Ax1, gp_Ax2
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer

    hlr = HLRBRep_Algo()
    hlr.Add(shape)
    camera = gp_Ax2()
    camera.SetAxis(gp_Ax1(origin.to_pnt(), (origin-center).normalized().to_dir()))
    camera.SetYDirection(up.normalized().to_dir())
    hlr.Projector(HLRAlgo_Projector(camera))
    hlr.Update()
    hlr.Hide()
    shapes = HLRBRep_HLRToShape(hlr)

    def edges(compound):
        found = []
        if compound is None or compound.IsNull():
            return found
        explorer = TopExp_Explorer(downcast(compound), TopAbs_ShapeEnum.TopAbs_EDGE)
        while explorer.More():
            edge = downcast(explorer.Current())
            # HLR curves are initially 2D; construct 3D curves before sampling.
            BRepLib.BuildCurves3d_s(edge, 1e-9)
            found.append(Edge(edge))
            explorer.Next()
        return found
    return (edges(shapes.VCompound()) + edges(shapes.OutLineVCompound()), edges(shapes.Rg1LineVCompound()),
            edges(shapes.HCompound()) + edges(shapes.OutLineHCompound()))


def edge_points(edge, pieces=64) -> list[tuple[float, float]]:
    curve = BRepAdaptor_Curve(edge.wrapped)
    first, last = curve.FirstParameter(), curve.LastParameter()
    pieces = 1 if curve.GetType() == GeomAbs_CurveType.GeomAbs_Line else pieces
    points = (curve.Value(first + (last - first) * i / pieces) for i in range(pieces + 1))
    return [(point.X(), point.Y()) for point in points]
