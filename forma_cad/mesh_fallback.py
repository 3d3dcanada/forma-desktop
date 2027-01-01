"""Manifold mesh-boolean fallback.

When an OCCT B-rep boolean fails (the documented weak spot on coincident/tangent
geometry), we fall back to the Manifold kernel, which is far more robust on mesh
booleans. The result is a *tessellated* solid (it loses analytic faces and
downgrades a STEP export to a faceted body) — so it's an explicit, labeled escape
hatch, never the default. ops.boolean() calls this only after OCCT gives up.
"""
from __future__ import annotations

import numpy as np

from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_Copy,
    BRepBuilderAPI_MakeEdge,
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_MakeSolid,
    BRepBuilderAPI_MakeVertex,
    BRepBuilderAPI_Sewing,
)
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepGProp import BRepGProp
from OCP.BRepLib import BRepLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_SHELL, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Compound, TopoDS_Iterator, TopoDS_Shape, TopoDS_Shell, TopoDS_Wire

from .errors import OpError
from .occt import as_face, as_shell
from .tessellate import net_of


def _weld(verts: np.ndarray, tris: np.ndarray, tol: float = 1e-4):
    """Merge coincident vertices so the triangle soup is watertight (Manifold
    requires shared vertices; per-face OCC tessellation doesn't share them)."""
    keys = np.round(verts / tol).astype(np.int64)
    _, index, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    new_verts = verts[index]
    new_tris = inverse[tris.reshape(-1)].reshape(-1, 3).astype(np.uint32)
    # drop degenerate triangles created by welding
    good = (new_tris[:, 0] != new_tris[:, 1]) & (new_tris[:, 1] != new_tris[:, 2]) & (new_tris[:, 0] != new_tris[:, 2])
    return new_verts.astype(np.float32), new_tris[good]


def shape_to_mesh(shape: TopoDS_Shape, tol: float = 0.2):
    """Tessellate an OCCT shape into welded (verts Nx3 float32, tris Mx3 uint32)."""
    BRepMesh_IncrementalMesh(shape, tol, False, 0.5, True)
    return _mesh_of(shape)


def _mesh_of(shape: TopoDS_Shape):
    """The triangles that a shape has already."""
    verts, tris, count = [np.empty((0, 3))], [np.empty((0, 3), "u4")], 0
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        laid = net_of(as_face(exp.Current()))
        exp.Next()
        if laid is not None:
            verts.append(laid[0])
            tris.append(laid[1] + count)
            count += len(laid[0])
    return _weld(np.concatenate(verts).astype(np.float32), np.concatenate(tris).astype(np.uint32))


def mesh_to_shape(verts, tris) -> TopoDS_Shape:
    """Sew triangles back into faceted OCCT solids: every closed piece becomes one, and a piece that is the
    inside of a hollow becomes a cavity of the solid around it."""
    verts, tris = np.asarray(verts, dtype=float), np.asarray(tris, dtype=np.int64)
    pieces = _pieces(tris, len(verts))
    if len(pieces) > 1:
        # Of a crumb only a face or two survive, and to the kernel a body like that is as large as space itself.
        pieces = [piece for piece in pieces if not _is_crumb(verts, piece)] or pieces
        tris = np.concatenate(pieces)
    if len(pieces) > 1 and all(_is_closed(piece) for piece in pieces):
        return _solids([(_sew(verts, piece), _volume(verts, piece)) for piece in pieces])
    shell = _sew(verts, tris)
    if shell.ShapeType() == TopAbs_SHELL:
        try:
            return BRepBuilderAPI_MakeSolid(as_shell(shell)).Solid()
        except Exception:
            pass
    return shell


def _pieces(tris, count: int) -> list[np.ndarray]:
    """The triangles of each part that touches no other."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    links = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]]])
    _, label = connected_components(coo_matrix((np.ones(len(links)), links.T), shape=(count, count)), directed=False)
    owner = label[tris[:, 0]]
    return [tris[owner == piece] for piece in np.unique(owner)]


def _is_closed(tris) -> bool:
    edges = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    return bool((np.unique(edges, axis=0, return_counts=True)[1] == 2).all())


def _is_crumb(verts, tris) -> bool:
    """Closed, and on the whole thinner than what `_weld` takes for one point."""
    across = np.cross(verts[tris[:, 1]] - verts[tris[:, 0]], verts[tris[:, 2]] - verts[tris[:, 0]])
    return _is_closed(tris) and abs(_volume(verts, tris)) <= 1e-4 * np.linalg.norm(across, axis=1).sum() / 2


def _volume(verts, tris) -> float:
    a, b, c = (verts[tris[:, k]] for k in range(3))
    return float(np.einsum("ij,ij->", a, np.cross(b, c)) / 6)


def _joined(verts, tris) -> TopoDS_Shape | None:
    """One shell, out of triangles that share their corners and close, all looking the same way. None otherwise."""
    ways = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    if not _is_closed(tris) or len(np.unique(ways, axis=0)) != len(ways):
        return None
    across = np.cross(verts[tris[:, 1]] - verts[tris[:, 0]], verts[tris[:, 2]] - verts[tris[:, 0]])
    size = np.linalg.norm(across, axis=1)
    if size.min() < 1e-10:
        return None
    builder, shell, edges = BRep_Builder(), TopoDS_Shell(), {}
    builder.MakeShell(shell)
    points = [gp_Pnt(*map(float, vert)) for vert in verts]
    corners = [BRepBuilderAPI_MakeVertex(point).Vertex() for point in points]
    for three, normal in zip(tris.tolist(), across / size[:, None]):
        wire = TopoDS_Wire()
        builder.MakeWire(wire)
        for a, b in zip(three, three[1:] + three[:1]):
            ends = (min(a, b), max(a, b))
            if ends not in edges:
                edges[ends] = BRepBuilderAPI_MakeEdge(corners[ends[0]], corners[ends[1]]).Edge()
            builder.Add(wire, edges[ends] if a < b else edges[ends].Reversed())
        wire.Closed(True)
        plane = gp_Pln(points[three[0]], gp_Dir(*map(float, normal)))
        builder.Add(shell, BRepBuilderAPI_MakeFace(plane, wire, True).Face())
    shell.Closed(True)
    return shell


def _sew(verts, tris) -> TopoDS_Shape:
    """One shell where the triangles close, else whatever they make."""
    shell = _joined(verts, tris)
    if shell is not None:
        return shell
    sew = BRepBuilderAPI_Sewing(1e-3)
    for a, b, c in tris:
        poly = BRepBuilderAPI_MakePolygon(gp_Pnt(*map(float, verts[a])), gp_Pnt(*map(float, verts[b])),
                                          gp_Pnt(*map(float, verts[c])), True)
        if not poly.IsDone():
            continue
        face = BRepBuilderAPI_MakeFace(poly.Wire())
        if face.IsDone():
            sew.Add(face.Face())
    sew.Perform()
    sewn = sew.SewedShape()
    found = TopExp_Explorer(sewn, TopAbs_SHELL)
    if not found.More():
        return sewn
    shell = found.Current()
    found.Next()
    return sewn if found.More() else shell


def _solids(pieces: list[tuple[TopoDS_Shape, float]]) -> TopoDS_Shape:
    """Closed shells as solids, each with the shells that hollow it out. A shell whose triangles look inward
    is a hollow of the smallest solid it lies in."""
    solids = []
    for shell, volume in sorted(pieces, key=lambda piece: -abs(piece[1])):
        if shell.ShapeType() != TopAbs_SHELL:
            raise OpError("the triangles do not close into a solid")
        inside = [entry for entry in solids if _holds(entry["solid"], shell)] if volume < 0 else []
        if inside:
            inside[-1]["shells"].append(shell)
            continue
        solid = BRepBuilderAPI_MakeSolid(as_shell(shell)).Solid()
        BRepLib.OrientClosedSolid_s(solid)
        solids.append({"solid": solid, "shells": []})
    made = []
    for entry in solids:
        solid = entry["solid"]
        if entry["shells"]:
            maker = BRepBuilderAPI_MakeSolid(solid)
            for shell in entry["shells"]:
                maker.Add(as_shell(_facing_in(shell)))
            solid = maker.Solid()
        made.append(solid)
    if len(made) == 1:
        return made[0]
    whole, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(whole)
    for solid in made:
        builder.Add(whole, solid)
    return whole


def _facing_in(shell) -> TopoDS_Shape:
    """The shell turned so that what it encloses is empty."""
    solid = BRepBuilderAPI_MakeSolid(as_shell(shell)).Solid()
    measured = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid, measured)
    return shell if measured.Mass() < 0 else shell.Reversed()


def _holds(solid, shell) -> bool:
    corner = TopExp_Explorer(shell, TopAbs_VERTEX).Current()
    return BRepClass3d_SolidClassifier(solid, BRep_Tool.Pnt_s(TopoDS.Vertex(corner)), 1e-6).State() == TopAbs_IN


_recent: list = []                        # (shape, its mesh) of the last few: what one step makes, the next one works on


def manifolds(shapes: list) -> list:
    """The shapes on the mesh kernel; one is empty when its mesh is not closed. The shapes themselves get no mesh from
    this. All are meshed in one go, on every core, and a face that two of them share only once."""
    import manifold3d as m3

    known = [next((pair for pair in _recent if pair[0].IsEqual(shape)), None) for shape in shapes]
    builder, together = BRep_Builder(), TopoDS_Compound()
    builder.MakeCompound(together)
    for shape, pair in zip(shapes, known):
        if pair is None:
            builder.Add(together, shape)
    copies = BRepBuilderAPI_Copy(together, False, False).Shape()
    BRepMesh_IncrementalMesh(copies, 0.2, False, 0.5, True)
    each = TopoDS_Iterator(copies)
    for i, pair in enumerate(known):
        if pair is None:
            verts, tris = _mesh_of(each.Value())
            each.Next()
            known[i] = shapes[i], m3.Manifold(m3.Mesh(vert_properties=verts, tri_verts=tris))
    _recent[:] = [*known, *(pair for pair in _recent if not any(pair is one for one in known))][:8]
    return [mesh for _, mesh in known]


def boolean_mesh(body: TopoDS_Shape, tool: TopoDS_Shape, mode: str) -> tuple[TopoDS_Shape, float]:
    """Mesh-kernel boolean fallback. mode in {fuse, cut, common}. The shape, and the volume it must have."""
    a, b = manifolds([body, tool])
    if a.is_empty() or b.is_empty():
        raise OpError("the shape is not closed, so nothing can be cut from it or joined to it")
    if mode == "fuse":
        r = a + b
    elif mode == "cut":
        r = a - b
    elif mode == "common":
        r = a ^ b
    else:
        raise ValueError(f"unknown boolean mode {mode!r}")
    mesh = r.to_mesh()
    verts = np.asarray(mesh.vert_properties, dtype=np.float32).reshape(-1, 3)[:, :3]
    tris = np.asarray(mesh.tri_verts, dtype=np.uint32).reshape(-1, 3)
    return mesh_to_shape(verts, tris), r.volume()
