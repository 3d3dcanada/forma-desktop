"""Tessellation that remembers which B-rep face every triangle came from.

This is the seam between GaryCAD's kernel and the studio viewport. The studio
raycasts a mesh and three.js hands it `intersection.faceIndex` — a TRIANGLE index.
To turn a click into an exact CAD operation we need to get from that triangle back
to a real B-rep face, which is what `faces[i].triangleStart/triangleCount` below is
for: find the face whose triangle range contains the hit, and you have its ordinal,
its exact plane normal, and the fingerprint `geometry.resolve_face()` resolves against.

Faces are walked in `TopExp_Explorer(TopAbs_FACE)` order — the SAME order as
`geometry.enumerate_faces()` — so ordinal N here IS ordinal N there. The mesh and the
face table are produced in one pass precisely so they cannot drift apart.

Coordinates are GaryCAD's own (CAD, Z-up). The studio is Y-up and rotates −90° about X
on the way in (see studio `lib/stepImport.ts`). Face `center`/`normal` are returned
UNCONVERTED so the client can hand them straight back as a fingerprint — the round
trip never leaves GaryCAD's frame, which is the whole point.

Output is a NON-INDEXED triangle soup (9 floats per triangle), because that is exactly
what the studio's `importedMesh.positions` already is — no conversion on arrival.
"""
from __future__ import annotations

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepLib import BRepLib_ToolTriangulatedShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape

from . import geometry
from .occt import as_face

# Matches the viewer's "fine" deflection closely enough for smooth shading without
# making the payload huge. Linear tolerance is relative to the shape's bbox.
LINEAR_TOL = 0.08
ANGULAR_TOL = 0.35


def tessellate_with_faces(
    shape: TopoDS_Shape,
    *,
    linear_tol: float = LINEAR_TOL,
    angular_tol: float = ANGULAR_TOL,
) -> dict:
    """Mesh `shape` and return the soup plus the face each triangle belongs to.

    {
      "positions": [x,y,z, ...],   # 9 floats per triangle, GaryCAD (Z-up) frame
      "normals":   [x,y,z, ...],   # per-vertex, same length
      "triangleCount": int,
      "faces": [{ordinal, id, surfaceType, area, center, normal,
                 triangleStart, triangleCount}, ...],
    }
    """
    BRepMesh_IncrementalMesh(shape, linear_tol, False, angular_tol, True).Perform()
    positions, normals, faces, first = [], [], [], 0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = as_face(explorer.Current())
        explorer.Next()
        surface_type, area, center, normal = geometry._face_metrics(face)
        net, count = triangles_of(face), 0
        if net is not None:
            corners, away, index = net[:3]
            count = len(index)
            positions.append(corners[index].ravel())
            normals.append(away[index].ravel())
        ordinal = len(faces) + 1
        faces.append({
            "ordinal": ordinal,
            "id": f"f{ordinal}",
            "surfaceType": surface_type,
            "area": area,
            "center": list(center),
            "normal": list(normal) if normal is not None else None,
            "triangleStart": first,
            "triangleCount": count,
        })
        first += count
    return {
        "positions": np.concatenate(positions).tolist() if positions else [],
        "normals": np.concatenate(normals).tolist() if normals else [],
        "triangleCount": first,
        "faces": faces,
    }


def net_of(face):
    """What the kernel laid on a face: (corners, three corner numbers for each triangle, the turn of its place or None,
    the kernel's own triangulation, its place). None for a face without any."""
    place = TopLoc_Location()
    net = BRep_Tool.Triangulation_s(face, place)
    if net is None:
        return None
    corners = np.array([net.Node(i).Coord() for i in range(1, net.NbNodes() + 1)], "f8")
    index = np.array([net.Triangle(i).Get() for i in range(1, net.NbTriangles() + 1)], "u4") - 1
    turn = None
    if not place.IsIdentity():
        move = place.Transformation()
        matrix = np.array([[move.Value(row, column) for column in range(1, 5)] for row in range(1, 4)])
        turn = matrix[:, :3].T
        corners = corners @ turn + matrix[:, 3]
    if face.Orientation() == TopAbs_REVERSED:
        index = index[:, [0, 2, 1]]
    return corners, index, turn, net, place


def triangles_of(face):
    """The triangles that the kernel laid on a face: (corners, the way out at each, three corner numbers for each
    triangle, the kernel's own triangulation, its place). None for a face without any."""
    laid = net_of(face)
    if laid is None:
        return None
    corners, index, turn, net, place = laid
    if not net.HasNormals():
        BRepLib_ToolTriangulatedShape.ComputeNormals_s(face, net)
    away = np.array([net.Normal(i).Coord() for i in range(1, net.NbNodes() + 1)], "f8")
    if turn is not None:
        away = away @ turn
    # The triangles follow the side that is outside; the normals may follow the surface instead.
    across = np.cross(corners[index[:, 1]] - corners[index[:, 0]], corners[index[:, 2]] - corners[index[:, 0]])
    if np.einsum("ij,ij->", across, away[index[:, 0]]) < 0:
        away = -away
    return corners, away, index, net, place
