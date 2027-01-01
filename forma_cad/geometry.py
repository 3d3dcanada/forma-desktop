"""Geometry core: STEP I/O and persisted topology reference resolution.

Face ordinals here mirror cadpy's `glb_mesh_payload.shape_glb_mesh_payload`
enumeration (raw `TopExp_Explorer(TopAbs_FACE)` order), which the linchpin probe
confirmed maps 1:1 to the manifest face `ordinal` and shares the same coordinate
frame. So selector "o1.f7" -> the 7th explorer face. We still verify against the
caller's fingerprint (centroid/normal/area/type) for legacy documents. New face
operations persist a source feature plus a semantic planar role. Replay resolves
that role against the rebuilt source and refuses deleted or ambiguous matches.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepOffset import BRepOffset_Analyse
from OCP.ChFiDS import ChFiDS_TypeOfConcavity
from OCP.GeomAbs import (
    GeomAbs_BezierSurface,
    GeomAbs_BSplineSurface,
    GeomAbs_Cone,
    GeomAbs_Cylinder,
    GeomAbs_OffsetSurface,
    GeomAbs_Plane,
    GeomAbs_Sphere,
    GeomAbs_SurfaceOfExtrusion,
    GeomAbs_SurfaceOfRevolution,
    GeomAbs_Torus,
)
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Dir, gp_Pnt, gp_Vec
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopoDS import TopoDS_Edge, TopoDS_Face, TopoDS_Shape
from OCP.BRepAdaptor import BRepAdaptor_Curve as _BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line

from .errors import InputError, OpError
from .occt import AncestorMap, ShapeMap, StepReader, as_edge, as_face, as_solid, items, limits, loose

_SURFACE_TYPE = {
    GeomAbs_Plane: "plane",
    GeomAbs_Cylinder: "cylinder",
    GeomAbs_Cone: "cone",
    GeomAbs_Sphere: "sphere",
    GeomAbs_Torus: "torus",
    GeomAbs_BSplineSurface: "bspline",
    GeomAbs_BezierSurface: "bezier",
    GeomAbs_SurfaceOfRevolution: "revolution",
    GeomAbs_SurfaceOfExtrusion: "extrusion",
    GeomAbs_OffsetSurface: "offset",
}
# Files saved before 2026-12-23 name the last five as the kernel prints them.
_SURFACE_NAMED = {str(kind): name for kind, name in _SURFACE_TYPE.items()}


@dataclass
class FaceInfo:
    """A resolved face plus the metrics used for fingerprint matching."""

    ordinal: int  # 1-based, matches manifest "o{occ}.f{ordinal}"
    face: TopoDS_Face
    surface_type: str
    area: float
    center: tuple[float, float, float]
    normal: tuple[float, float, float] | None  # outward; None for non-planar


@dataclass
class EdgeInfo:
    """A resolved edge plus the metrics used for fingerprint matching."""

    ordinal: int
    edge: TopoDS_Edge
    curve_type: str
    length: float
    center: tuple[float, float, float]
    endpoints: tuple[tuple[float, float, float], tuple[float, float, float]]


_CURVE_TYPE = {GeomAbs_Line: "line", GeomAbs_Circle: "circle"}


class TopologyReferenceError(OpError):
    """A persisted topology reference did not resolve to exactly one entity."""

    def __init__(self, reason: str, message: str, *, candidates: int = 0):
        super().__init__(message)
        self.reason = reason
        self.candidates = candidates


# ---------------------------------------------------------------------------
# STEP I/O
# ---------------------------------------------------------------------------
def load_shape(step_path: str) -> TopoDS_Shape:
    """Read a STEP file into a single TopoDS_Shape."""
    reader = StepReader()
    status = reader.ReadFile(str(step_path))
    if status != IFSelect_RetDone:
        raise OpError(f"STEP read failed: {os.path.basename(str(step_path))} is damaged, or is not a STEP file")
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape.IsNull():
        raise OpError(f"the STEP file {os.path.basename(str(step_path))} has no shape in it")
    return shape


def write_shape(shape: TopoDS_Shape, step_path: str) -> None:
    """Write a TopoDS_Shape to a STEP file (AP214, single solid/compound)."""
    from .step_out import readable

    os.makedirs(os.path.dirname(os.path.abspath(str(step_path))), exist_ok=True)
    writer = STEPControl_Writer()
    writer.Transfer(readable(shape), STEPControl_AsIs)
    status = writer.Write(str(step_path))
    if status != IFSelect_RetDone:
        raise RuntimeError(f"STEP write failed ({status}) for {step_path}")


def solids_in(shape: TopoDS_Shape) -> list[TopoDS_Shape]:
    """Every solid of a shape, in the order the kernel holds them."""
    found, explorer = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        found.append(as_solid(explorer.Current()))
        explorer.Next()
    return found


def connected_solids(shape: TopoDS_Shape) -> list[TopoDS_Shape]:
    """Split `shape` into its independent solids (connected components).

    A boolean fuse of two disjoint bodies (e.g. a plane body dragged apart from
    its ring) comes back as a compound of two solids; a single connected part is
    one solid. Direct-modeling bake uses this to turn an edited part back into
    one baked body per real object. Falls back to `[shape]` if OCCT reports no
    solids (a bare shell/face — rare for our closed geometry)."""
    return solids_in(shape) or [shape]


def bbox(shape: TopoDS_Shape) -> tuple[tuple, tuple]:
    """Axis-aligned bounding box of `shape` as ((xmin,ymin,zmin),(xmax,ymax,zmax))."""
    values = loose(shape)
    return values[:3], values[3:]


# ---------------------------------------------------------------------------
# Face enumeration + metrics
# ---------------------------------------------------------------------------
def _face_metrics(face: TopoDS_Face) -> tuple[str, float, tuple, tuple | None]:
    adaptor = BRepAdaptor_Surface(face)
    stype = _SURFACE_TYPE.get(adaptor.GetType(), "other")

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    area = props.Mass()
    com = props.CentreOfMass()
    center = (com.X(), com.Y(), com.Z())

    normal: tuple | None = None
    if stype == "plane":
        plane = adaptor.Plane()
        ax = plane.Axis().Direction()
        n = [ax.X(), ax.Y(), ax.Z()]
        if (face.Orientation() == TopAbs_REVERSED) == plane.Direct():       # the plane of a mirrored face is left-handed
            n = [-c for c in n]
        normal = (n[0], n[1], n[2])
    return stype, area, center, normal


def enumerate_faces(shape: TopoDS_Shape) -> list[FaceInfo]:
    """All faces in raw explorer order (= manifest ordinal order), 1-based."""
    faces: list[FaceInfo] = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    ordinal = 0
    while explorer.More():
        face = as_face(explorer.Current())
        ordinal += 1
        stype, area, center, normal = _face_metrics(face)
        faces.append(FaceInfo(ordinal, face, stype, area, center, normal))
        explorer.Next()
    return faces


# ---------------------------------------------------------------------------
# Selector / fingerprint resolution
# ---------------------------------------------------------------------------
def parse_face_ordinal(selector: str | None) -> int | None:
    """'o1.f7' / 'f7' -> 7 (1-based). None if unparseable."""
    if not selector:
        return None
    tail = selector.split(".")[-1].strip().lower()
    if tail.startswith("f") and tail[1:].isdigit():
        return int(tail[1:])
    return None


def _fingerprint_distance(fi: FaceInfo, fp: dict) -> float:
    """Lower is a better match. Centroid distance dominates; type mismatch and
    area difference add large penalties."""
    score = 0.0
    fc = fp.get("center")
    if fc and len(fc) == 3:
        score += math.dist(fi.center, tuple(fc))
    ft = fp.get("surfaceType")
    if ft and _SURFACE_NAMED.get(ft, ft) != fi.surface_type:
        score += 1e4
    fa = fp.get("area")
    if isinstance(fa, (int, float)) and fa > 0:
        score += abs(fi.area - fa) / max(fa, 1e-6) * 10.0
    return score


_AXES = ("x", "y", "z")


def _axis_role(
    fi: FaceInfo, source_shape: TopoDS_Shape, *, frozen_source: bool = False
) -> tuple[int, str]:
    """Return the source-local axis and extreme side for a planar face.

    The role is intentionally narrow. An interior plane of a *parametric*
    source has no unambiguous semantic name: change the box's width and the
    plane moves, so a coordinate is not a name. Capture refuses it rather than
    creating another nearest-geometry fallback.

    `frozen_source` lifts that for a source that has no parameters to change --
    an imported or baked solid. Its geometry is fixed by the file it came from,
    so "the plane whose outward normal is +z at z=8.4 in this feature's frame"
    IS a stable name, and refusing it only meant that a model you imported
    could not be pushed, pulled, filleted or chamfered anywhere except its six
    extremes.
    """
    if fi.surface_type != "plane" or fi.normal is None:
        raise TopologyReferenceError(
            "not-found", "stable face references currently require a planar face"
        )
    axis = max(range(3), key=lambda i: abs(fi.normal[i]))
    if abs(fi.normal[axis]) < 1.0 - 1e-6 or any(
        abs(fi.normal[i]) > 1e-6 for i in range(3) if i != axis
    ):
        raise TopologyReferenceError(
            "not-found", "stable face references require an axis-aligned source face"
        )
    lower, upper = bbox(source_shape)
    scale = max(math.dist(lower, upper), 1.0)
    tolerance = scale * 1e-7
    coordinate = fi.center[axis]
    if abs(coordinate - lower[axis]) <= tolerance:
        return axis, "min"
    if abs(coordinate - upper[axis]) <= tolerance:
        return axis, "max"
    if frozen_source:
        # Name it by the plane it lies in, carrying the normal's sign so a face and the one
        # facing it across a slot are different names. Formatted, not raw, so the role is a
        # stable string: the resolver compares it back with a bbox-scaled tolerance anyway.
        sign = "+" if fi.normal[axis] > 0 else "-"
        return axis, f"plane{sign}{coordinate:.6f}"
    raise TopologyReferenceError(
        "not-found", "selected face is not an extremal face of its source feature"
    )


def capture_face_ref(
    shape: TopoDS_Shape,
    face: FaceInfo,
    *,
    source_feature_id: str,
    source_shape: TopoDS_Shape,
    frozen_source: bool = False,
) -> dict:
    """Persist one semantic face role, failing if that role is already ambiguous.

    `frozen_source` is set by the caller when the source feature has no
    parameters that can move its geometry (an import or a bake), which lets an
    interior planar face be named by its plane. See `_axis_role`.
    """
    axis, side = _axis_role(face, source_shape, frozen_source=frozen_source)
    ref = {
        "version": 1,
        "entity": "face",
        "origin": source_feature_id,
        "role": f"axis:{_AXES[axis]}:{side}",
        "surfaceType": face.surface_type,
        "hint": {
            "center": list(face.center),
            "normal": list(face.normal) if face.normal else None,
            "area": face.area,
        },
    }
    resolved = resolve_face_ref(shape, ref, source_shape=source_shape)
    if resolved.ordinal != face.ordinal:
        raise TopologyReferenceError(
            "ambiguous",
            "selected face does not uniquely match its persisted semantic role",
        )
    return ref


def resolve_face_ref(
    shape: TopoDS_Shape,
    topology_ref: dict,
    *,
    source_shape: TopoDS_Shape,
) -> FaceInfo:
    """Resolve a persisted face role to exactly one current face.

    The source feature is rebuilt first, so another feature changing the body's
    global bounds cannot steal an extremal role. Zero candidates means the face
    disappeared. More than one means a split or coplanar result that needs a
    richer lineage record. Both stop replay rather than picking by distance.
    """
    if topology_ref.get("version") != 1 or topology_ref.get("entity") != "face":
        raise TopologyReferenceError("not-found", "unsupported topology reference")
    parts = str(topology_ref.get("role", "")).split(":")
    if len(parts) != 3 or parts[0] != "axis" or parts[1] not in _AXES:
        raise TopologyReferenceError("not-found", "unsupported face role")
    axis = _AXES.index(parts[1])
    side = parts[2]
    source_lower, source_upper = bbox(source_shape)
    scale = max(math.dist(source_lower, source_upper), 1.0)
    tolerance = scale * 1e-6
    if side in {"min", "max"}:
        coordinate = (source_lower if side == "min" else source_upper)[axis]
        sign = -1.0 if side == "min" else 1.0
    else:
        # `plane<sign><coordinate>` -- an interior plane of a frozen source (see _axis_role).
        match = re.fullmatch(r"plane([+-])(-?\d+(?:\.\d+)?)", side)
        if not match:
            raise TopologyReferenceError("not-found", "unsupported face role")
        sign = 1.0 if match.group(1) == "+" else -1.0
        coordinate = float(match.group(2))
    candidates = []
    for fi in enumerate_faces(shape):
        if fi.surface_type != topology_ref.get("surfaceType", "plane") or fi.normal is None:
            continue
        if abs(fi.center[axis] - coordinate) > tolerance:
            continue
        if fi.normal[axis] * sign < 1.0 - 1e-6:
            continue
        if any(abs(fi.normal[i]) > 1e-6 for i in range(3) if i != axis):
            continue
        candidates.append(fi)
    if not candidates:
        raise TopologyReferenceError(
            "deleted",
            f"stable face {topology_ref.get('origin')}:{topology_ref.get('role')} disappeared",
        )
    if len(candidates) != 1:
        raise TopologyReferenceError(
            "ambiguous",
            f"stable face {topology_ref.get('origin')}:{topology_ref.get('role')} has "
            f"{len(candidates)} coplanar candidates",
            candidates=len(candidates),
        )
    return candidates[0]


def resolve_face(
    shape: TopoDS_Shape,
    *,
    selector: str | None = None,
    fingerprint: dict | None = None,
    topology_ref: dict | None = None,
    source_shape: TopoDS_Shape | None = None,
    tolerance: float = 0.5,
) -> FaceInfo:
    """Resolve a clicked face to a FaceInfo.

    Persisted references are authoritative and fail closed. Legacy documents
    without one retain the prior behavior: take the ordinal-th face. If a fingerprint is given,
    verify the ordinal pick matches it within `tolerance` (mm centroid + same
    type); if not, fall back to the globally nearest fingerprint match. Raises
    if nothing resolves.
    """
    if topology_ref is not None:
        if source_shape is None:
            raise TopologyReferenceError(
                "not-found", "persisted face reference has no source feature shape"
            )
        return resolve_face_ref(shape, topology_ref, source_shape=source_shape)

    faces = enumerate_faces(shape)
    if not faces:
        raise OpError("the part has no faces")

    ordinal = parse_face_ordinal(selector)
    by_ordinal = {f.ordinal: f for f in faces}

    if ordinal is not None and ordinal in by_ordinal:
        pick = by_ordinal[ordinal]
        if fingerprint is None:
            return pick
        if _fingerprint_distance(pick, fingerprint) <= tolerance:
            return pick  # ordinal agrees with the fingerprint -> trust it

    if fingerprint is not None:
        best = min(faces, key=lambda f: _fingerprint_distance(f, fingerprint))
        return best

    if ordinal is not None and ordinal in by_ordinal:
        return by_ordinal[ordinal]
    raise InputError(f"there is no face {selector!r} on this part: it has {len(faces)} faces",
                     hint="Read the part again and use an id from its face list.")


def way_out(edge: TopoDS_Edge, face: TopoDS_Face, at: float) -> np.ndarray:
    """The normal of a face at a place along one of its edges, away from the material."""
    line = BRep_Tool.CurveOnSurface_s(edge, face, 0.0, 0.0)
    spot, point, normal = line.Value(at), gp_Pnt(), gp_Vec()
    BRepGProp_Face(face).Normal(spot.X(), spot.Y(), point, normal)
    return np.array(normal.Coord()) / normal.Magnitude()


class Bends:
    """Which way the faces of a body turn where they meet. Less than `smooth` degrees is no edge."""

    def __init__(self, shape: TopoDS_Shape, smooth: float):
        self._turns = BRepOffset_Analyse(shape, math.radians(smooth))
        self._owners = AncestorMap()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, self._owners)

    def at(self, edge: TopoDS_Edge) -> tuple[list, bool, bool]:
        """(the faces beside an edge, whether it stands out, whether it turns in). A curved edge can do both."""
        if BRep_Tool.Degenerated_s(edge) or not self._owners.Contains(edge):
            return [], False, False
        kinds = {part.Type() for part in self._turns.Type(edge)}
        return ([as_face(face) for face in items(self._owners.FindFromKey(edge))],
                ChFiDS_TypeOfConcavity.ChFiDS_Convex in kinds, ChFiDS_TypeOfConcavity.ChFiDS_Concave in kinds)


def enumerate_edges(shape: TopoDS_Shape) -> list[EdgeInfo]:
    """Unique edges (1-based ordinal), with curve type, length and centroid."""
    edge_map = ShapeMap()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, edge_map)
    edges: list[EdgeInfo] = []
    for i in range(1, edge_map.Extent() + 1):
        edge = as_edge(edge_map.FindKey(i))
        try:
            adaptor = _BRepAdaptor_Curve(edge)
            ctype = _CURVE_TYPE.get(adaptor.GetType(), "curve")
            first = adaptor.Value(adaptor.FirstParameter())
            last = adaptor.Value(adaptor.LastParameter())
            endpoints = (
                (first.X(), first.Y(), first.Z()),
                (last.X(), last.Y(), last.Z()),
            )
        except Exception:
            ctype = "curve"
            endpoints = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        props = GProp_GProps()
        BRepGProp.LinearProperties_s(edge, props)
        length = props.Mass()
        com = props.CentreOfMass()
        edges.append(EdgeInfo(
            i,
            edge,
            ctype,
            length,
            (com.X(), com.Y(), com.Z()),
            endpoints,
        ))
    return edges


def _edge_boundary_role(edge: EdgeInfo, source_shape: TopoDS_Shape) -> tuple[list[tuple[int, str]], int]:
    """Name a straight full-span edge by the two source boundary planes it joins.

    This is deliberately narrower than a nearest-geometry fingerprint. An edge
    without an analytic role in the current document is not safe to replay, so
    capture refuses it instead of storing a guess.
    """
    if edge.curve_type != "line":
        raise TopologyReferenceError(
            "not-found", "stable edge references currently require a straight edge"
        )
    lower, upper = bbox(source_shape)
    scale = max(math.dist(lower, upper), 1.0)
    tolerance = scale * 1e-7
    fixed: list[tuple[int, str]] = []
    varying: list[int] = []
    for axis in range(3):
        values = [endpoint[axis] for endpoint in edge.endpoints]
        if all(abs(value - lower[axis]) <= tolerance for value in values):
            fixed.append((axis, "min"))
        elif all(abs(value - upper[axis]) <= tolerance for value in values):
            fixed.append((axis, "max"))
        else:
            varying.append(axis)
    if len(fixed) != 2 or len(varying) != 1:
        raise TopologyReferenceError(
            "not-found", "selected edge is not the intersection of two source boundary planes"
        )
    span_axis = varying[0]
    span_values = sorted(endpoint[span_axis] for endpoint in edge.endpoints)
    if (
        abs(span_values[0] - lower[span_axis]) > tolerance
        or abs(span_values[1] - upper[span_axis]) > tolerance
    ):
        raise TopologyReferenceError(
            "not-found", "selected edge does not span its source feature boundary"
        )
    return sorted(fixed), span_axis


def capture_edge_ref(
    shape: TopoDS_Shape,
    edge: EdgeInfo,
    *,
    source_feature_id: str,
    source_shape: TopoDS_Shape,
) -> dict:
    """Persist one semantic full-span boundary edge, failing on ambiguity."""
    fixed, span_axis = _edge_boundary_role(edge, source_shape)
    fixed_role = ":".join(
        value for axis, side in fixed for value in (_AXES[axis], side)
    )
    ref = {
        "version": 1,
        "entity": "edge",
        "origin": source_feature_id,
        "role": f"boundary:{fixed_role}:span:{_AXES[span_axis]}",
        "curveType": edge.curve_type,
        "hint": {
            "center": list(edge.center),
            "length": edge.length,
            "endpoints": [list(point) for point in edge.endpoints],
        },
    }
    resolved = resolve_edge_ref(shape, ref, source_shape=source_shape)
    if resolved.ordinal != edge.ordinal:
        raise TopologyReferenceError(
            "ambiguous", "selected edge does not uniquely match its persisted semantic role"
        )
    return ref


def resolve_edge_ref(
    shape: TopoDS_Shape,
    topology_ref: dict,
    *,
    source_shape: TopoDS_Shape,
) -> EdgeInfo:
    """Resolve a semantic boundary edge to exactly one current edge."""
    if topology_ref.get("version") != 1 or topology_ref.get("entity") != "edge":
        raise TopologyReferenceError("not-found", "unsupported edge topology reference")
    parts = str(topology_ref.get("role", "")).split(":")
    if (
        len(parts) != 7
        or parts[0] != "boundary"
        or parts[1] not in _AXES
        or parts[2] not in {"min", "max"}
        or parts[3] not in _AXES
        or parts[4] not in {"min", "max"}
        or parts[5] != "span"
        or parts[6] not in _AXES
        or len({parts[1], parts[3], parts[6]}) != 3
    ):
        raise TopologyReferenceError("not-found", "unsupported edge role")

    lower, upper = bbox(source_shape)
    scale = max(math.dist(lower, upper), 1.0)
    tolerance = scale * 1e-6
    fixed = [(_AXES.index(parts[1]), parts[2]), (_AXES.index(parts[3]), parts[4])]
    span_axis = _AXES.index(parts[6])
    candidates: list[EdgeInfo] = []
    for edge in enumerate_edges(shape):
        if edge.curve_type != topology_ref.get("curveType", "line"):
            continue
        if any(
            any(
                abs(endpoint[axis] - (lower if side == "min" else upper)[axis]) > tolerance
                for endpoint in edge.endpoints
            )
            for axis, side in fixed
        ):
            continue
        span_values = sorted(endpoint[span_axis] for endpoint in edge.endpoints)
        if (
            abs(span_values[0] - lower[span_axis]) > tolerance
            or abs(span_values[1] - upper[span_axis]) > tolerance
        ):
            continue
        candidates.append(edge)
    if not candidates:
        raise TopologyReferenceError(
            "deleted",
            f"stable edge {topology_ref.get('origin')}:{topology_ref.get('role')} disappeared",
        )
    if len(candidates) != 1:
        raise TopologyReferenceError(
            "ambiguous",
            f"stable edge {topology_ref.get('origin')}:{topology_ref.get('role')} has "
            f"{len(candidates)} candidates",
            candidates=len(candidates),
        )
    return candidates[0]


def parse_edge_ordinal(selector: str | None) -> int | None:
    if not selector:
        return None
    tail = selector.split(".")[-1].strip().lower()
    if tail.startswith("e") and tail[1:].isdigit():
        return int(tail[1:])
    return None


def _edge_fingerprint_distance(ei: EdgeInfo, fp: dict) -> float:
    score = 0.0
    fc = fp.get("center")
    if fc and len(fc) == 3:
        score += math.dist(ei.center, tuple(fc))
    fl = fp.get("length")
    if isinstance(fl, (int, float)) and fl > 0:
        score += abs(ei.length - fl) / max(fl, 1e-6) * 5.0
    return score


def resolve_edge(
    shape: TopoDS_Shape,
    *,
    selector: str | None = None,
    fingerprint: dict | None = None,
    topology_ref: dict | None = None,
    source_shape: TopoDS_Shape | None = None,
) -> EdgeInfo:
    """Resolve a clicked edge to an EdgeInfo by geometric fingerprint (center +
    length), the frame-robust path. Ordinal is a fallback only."""
    if topology_ref is not None:
        if source_shape is None:
            raise TopologyReferenceError(
                "not-found", "persisted edge reference has no source feature shape"
            )
        return resolve_edge_ref(shape, topology_ref, source_shape=source_shape)

    edges = enumerate_edges(shape)
    if not edges:
        raise OpError("the part has no edges")
    if fingerprint is not None:
        return min(edges, key=lambda e: _edge_fingerprint_distance(e, fingerprint))
    ordinal = parse_edge_ordinal(selector)
    by_ordinal = {e.ordinal: e for e in edges}
    if ordinal is not None and ordinal in by_ordinal:
        return by_ordinal[ordinal]
    raise InputError(f"there is no edge {selector!r} on this part: it has {len(edges)} edges",
                     hint="Read the part again and use an id from its edge list.")


def fingerprint(found: FaceInfo | EdgeInfo) -> dict:
    """What resolve_face and resolve_edge find this face or edge by again."""
    if isinstance(found, EdgeInfo):
        return {"center": list(found.center), "length": found.length}
    return {"center": list(found.center), "surfaceType": found.surface_type, "area": found.area}


def outward_vec(fi: FaceInfo, distance: float) -> gp_Vec:
    """Signed push vector along the face's outward normal."""
    if fi.normal is None:
        raise ValueError("face has no planar normal; push/pull needs a planar face")
    d = gp_Dir(fi.normal[0], fi.normal[1], fi.normal[2])
    return gp_Vec(d).Multiplied(distance)


def distance_point_to_shape(shape: TopoDS_Shape, point) -> float:
    """Minimum distance from a 3D point (mm) to a shape's surface."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    vtx = BRepBuilderAPI_MakeVertex(gp_Pnt(float(point[0]), float(point[1]), float(point[2]))).Vertex()
    calc = BRepExtrema_DistShapeShape(vtx, shape)
    if not calc.IsDone():
        return float("inf")
    return calc.Value()


def shape_bbox_diagonal(shape: TopoDS_Shape) -> float:
    """Rough size for sanity checks / default step sizing."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, True)
    if box.IsVoid():
        return 0.0
    values = limits(box)
    return math.dist(values[:3], values[3:])


# keep gp_Pnt import meaningful for downstream callers/tests
_ = gp_Pnt
