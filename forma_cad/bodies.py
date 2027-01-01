"""One body of a document, in the kernel: build it, describe its faces and edges, mesh it.

Everything here is in the body's own frame, before the document's `transform`. Faces and edges carry
the ids `o1.f7` and `o1.e3`, numbered the way `geometry.enumerate_faces` and `enumerate_edges` count
them, so an id from here resolves to the same face in an op."""
from __future__ import annotations

import json
import math
import struct
import threading

import numpy as np
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_CurveType, GeomAbs_SurfaceType
from OCP.gp import gp_Trsf
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Compound

from . import geometry, net, tessellate
from .contract import measure_shape
from .occt import AncestorMap, ShapeMap, as_edge, as_face, items

# The kernel keeps the triangles on the faces themselves, and bodies made from one import share faces.
KERNEL = threading.RLock()

# Length and angle a mesh may stray from the true surface. `draft` is for the moment of dragging.
QUALITY = {"draft": (0.5, 0.8), "fine": (0.08, 0.35)}

_CURVES = {GeomAbs_CurveType.GeomAbs_Line: "line", GeomAbs_CurveType.GeomAbs_Circle: "circle",
           GeomAbs_CurveType.GeomAbs_Ellipse: "ellipse", GeomAbs_CurveType.GeomAbs_BezierCurve: "bezier",
           GeomAbs_CurveType.GeomAbs_BSplineCurve: "bspline"}


def _xyz(point) -> list[float]:
    return [point.X(), point.Y(), point.Z()]


def _axis(axis) -> dict:
    return {"origin": _xyz(axis.Location()), "dir": _xyz(axis.Direction())}


def _round_surface(adaptor: BRepAdaptor_Surface) -> dict:
    """The exact radius and axis of a cylinder, cone, sphere or torus."""
    kind = adaptor.GetType()
    if kind == GeomAbs_SurfaceType.GeomAbs_Cylinder:
        surface = adaptor.Cylinder()
        return {"radius": surface.Radius(), "axis": _axis(surface.Axis())}
    if kind == GeomAbs_SurfaceType.GeomAbs_Cone:
        surface = adaptor.Cone()
        return {"radius": surface.RefRadius(), "angle": math.degrees(surface.SemiAngle()), "axis": _axis(surface.Axis())}
    if kind == GeomAbs_SurfaceType.GeomAbs_Sphere:
        surface = adaptor.Sphere()
        return {"radius": surface.Radius(), "axis": _axis(surface.Position().Axis())}
    if kind == GeomAbs_SurfaceType.GeomAbs_Torus:
        surface = adaptor.Torus()
        return {"radius": surface.MinorRadius(), "major_radius": surface.MajorRadius(), "axis": _axis(surface.Axis())}
    return {}


def edge_map(shape) -> ShapeMap:
    found = ShapeMap()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, found)
    return found


def _is_drawn(edge, faces) -> bool:
    """False for an edge that is not an edge to a person: a cone's tip, or the seam where a round face
    closes on itself."""
    if BRep_Tool.Degenerated_s(edge):
        return False
    return not any(BRep_Tool.IsClosed_s(edge, as_face(face)) for face in faces)


def describe(shape) -> dict:
    """{measured, faces, edges, stats}: an entry of the document as the client reads it."""
    with KERNEL:
        measured = measure_shape(shape)
        faces = []
        for info in geometry.enumerate_faces(shape):
            faces.append({"id": f"o1.f{info.ordinal}", "ordinal": info.ordinal, "surfaceType": info.surface_type,
                          "area": info.area, "center": list(info.center),
                          "normal": list(info.normal) if info.normal else None,
                          **_round_surface(BRepAdaptor_Surface(info.face))})
        owners = AncestorMap()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, owners)
        edges = []
        for info in geometry.enumerate_edges(shape):
            around = items(owners.FindFromKey(info.edge)) if owners.Contains(info.edge) else []
            if not _is_drawn(info.edge, around):
                continue
            adaptor = BRepAdaptor_Curve(info.edge)
            entry = {"id": f"o1.e{info.ordinal}", "ordinal": info.ordinal,
                     "curveType": _CURVES.get(adaptor.GetType(), "curve"), "length": info.length,
                     "center": list(info.center), "start": list(info.endpoints[0]), "end": list(info.endpoints[1])}
            if entry["curveType"] == "circle":
                circle = adaptor.Circle()
                entry.update(radius=circle.Radius(), axis=_axis(circle.Axis()),
                             closed=math.dist(*info.endpoints) < 1e-7)
            edges.append(entry)
        vertices = ShapeMap()
        TopExp.MapShapes_s(shape, TopAbs_VERTEX, vertices)
    return {"measured": measured, "faces": faces, "edges": edges,
            "stats": {"faceCount": len(faces), "edgeCount": len(edges), "vertexCount": vertices.Extent(), "solidCount": len(geometry.connected_solids(shape))}}


def mesh(shape, quality: str | tuple[float, float] = "fine") -> bytes:
    """The body as CONTRACT.md's binary mesh, at a named quality or a (length, angle) of one's own. Triangles stay grouped by face, and an edge's line runs
    through the very corners of the triangles beside it."""
    linear, angular = QUALITY[quality] if isinstance(quality, str) else quality
    with KERNEL:
        BRepTools.Clean_s(shape)      # a finer mesh from before would be kept instead of ours
        BRepMesh_IncrementalMesh(shape, linear, False, angular, True).Perform()
        positions, normals, index, points = [], [], [], []
        faces, edges, drawn = [], [], set()
        numbers = edge_map(shape)
        owners = AncestorMap()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, owners)
        base = first = at = 0
        explorer, ordinal = TopExp_Explorer(shape, TopAbs_FACE), 0
        while explorer.More():
            face = as_face(explorer.Current())
            explorer.Next()
            ordinal += 1
            net, count = tessellate.triangles_of(face), 0
            if net is not None:
                corners, away, triangles, triangulation, place = net
                count = len(triangles)
                positions.append(corners)
                normals.append(away)
                index.append(triangles + base)
                base += len(corners)
                around = TopExp_Explorer(face, TopAbs_EDGE)
                while around.More():
                    edge = as_edge(around.Current())
                    around.Next()
                    number = numbers.FindIndex(edge)
                    if number in drawn:
                        continue
                    drawn.add(number)
                    line = BRep_Tool.PolygonOnTriangulation_s(edge, triangulation, place)
                    if line is None or not _is_drawn(edge, items(owners.FindFromKey(edge))):
                        continue
                    points.append(corners[[line.Node(i) - 1 for i in range(1, line.NbNodes() + 1)]])
                    edges.append({"id": f"o1.e{number}", "first": at, "count": line.NbNodes()})
                    at += line.NbNodes()
            faces.append({"id": f"o1.f{ordinal}", "first": first, "count": count})
            first += count
    return pack(positions, normals, index, points, faces, sorted(edges, key=lambda e: e["first"]))


def place(shape, transform: dict):
    """The body where the document has it: turned about the fixed X, Y and Z axes, then moved."""
    if isinstance(shape, net.Net):
        return net.placed(shape, transform)
    from .document import rotation
    (a, b, c), (x, y, z) = rotation(transform["rot"]), transform["pos"]
    move = gp_Trsf()
    move.SetValues(*a, x, *b, y, *c, z)
    return shape.Moved(TopLoc_Location(move))


def box(shape) -> list[float]:
    """Its lowest corner and its highest one."""
    from .occt import tight
    return [*map(float, np.concatenate(shape.box))] if isinstance(shape, net.Net) else list(tight(shape))


def together(shapes: list):
    """Several bodies as one shape, each still a solid of its own."""
    if len(shapes) == 1:
        return shapes[0]
    whole, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(whole)
    for shape in shapes:
        builder.Add(whole, shape)
    return whole


def count(shape) -> int:
    """How many faces it has."""
    found = ShapeMap()
    TopExp.MapShapes_s(shape, TopAbs_FACE, found)
    return found.Extent()


def pack(positions, normals, index, points, faces: list[dict], edges: list[dict]) -> bytes:
    def joined(parts, kind):
        return (np.concatenate(parts) if parts else np.empty((0, 3))).astype(kind)
    positions, normals = joined(positions, "<f4"), joined(normals, "<f4")
    index, points = joined(index, "<u4"), joined(points, "<f4")
    header = json.dumps({"vertices": len(positions), "triangles": len(index), "edgePoints": len(points),
                         "faces": faces, "edges": edges}, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    return b"".join([struct.pack("<I", len(header)), header, positions.tobytes(), normals.tobytes(),
                     index.tobytes(), points.tobytes()])


def unpack(data: bytes) -> dict:
    """The arrays of a packed mesh, for the exporters, the checks and the tests."""
    (size,) = struct.unpack_from("<I", data)
    header, at = json.loads(data[4:4 + size]), 4 + size
    out = {"header": header}
    for name, count, kind in (("positions", header["vertices"], "<f4"), ("normals", header["vertices"], "<f4"),
                              ("index", header["triangles"], "<u4"), ("edgePoints", header["edgePoints"], "<f4")):
        out[name] = np.frombuffer(data, kind, count * 3, at).reshape(-1, 3)
        at += count * 12
    if at != len(data):
        raise ValueError(f"mesh is {len(data)} bytes, its header says {at}")
    return out
