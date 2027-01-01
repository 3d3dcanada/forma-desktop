"""Bring an external STL/STEP into a GaryCAD project as scene geometry.

STL path: trimesh loads + repairs the mesh (merge vertices, drop degenerate/
duplicate faces, fix winding), simplifies it to a triangle budget with
manifold3d (falls back to trimesh vertex clustering if manifold3d rejects the
mesh as non-manifold), then sews the result into an OCC solid via the
existing mesh_fallback.mesh_to_shape — the same mesh->B-Rep bridge ops.boolean
already uses for its Manifold fallback path.

STEP path: step_in.load directly (already a B-Rep, nothing to repair
or simplify).

Sewing is O(triangle count) at the Python level (one BRepBuilderAPI call per
triangle), so the triangle budget matters for anything beyond a few thousand
faces; the default of 6000 takes a few seconds.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import os

from OCP.TopoDS import TopoDS_Shape

from . import mesh_fallback, step_in, stop
from .errors import OpError

DEFAULT_REMESH_TRIS = 6000

# Bounded cache: re-sewing an unchanged import on every scene replay would be
# wasteful (and the sew alone can take seconds at a few thousand triangles).
# Keyed by (source, hash, remesh_tris) — content-addressed, so a stale entry
# can never serve the wrong geometry.
_SHAPE_CACHE: dict[tuple[str, int], tuple[TopoDS_Shape, bool]] = {}
_CACHE_MAX = 64
_SIMPLIFIED: dict[str, tuple[int, int]] = {}      # file -> its triangles, and how many were kept


class ImportError_(OpError):
    """Raised for any import failure (bad file, unsupported format, sewing
    produced a degenerate result). Named to avoid shadowing the builtin."""


def _simplify_mesh(mesh, target_tris: int):
    """Reduce to ~target_tris faces. manifold3d first (fast, exact geometric
    tolerance, but silently returns an empty manifold on non-oriented/
    non-manifold input rather than raising — checked explicitly below);
    quadric decimation as the fallback, which tolerates messier meshes but
    tears open anything it cannot cleanly collapse.

    The manifold3d path was dead for two years' worth of imports. `mesh.vertices`
    is a trimesh TrackedArray (an ndarray SUBCLASS); manifold3d's nanobind
    signature wants float32 and will happily convert a plain float64 ndarray, but
    it refuses that conversion for the subclass — so `.astype("float64")` raised
    TypeError on every call, the bare `except` swallowed it, and EVERY import over
    the triangle budget silently fell through to the decimator. np.asarray drops
    the subclass and the dtype in one step. The failures are logged now: a
    degraded import must never look like a clean one (WO-71).
    """
    if len(mesh.faces) <= target_tris:
        return mesh

    import numpy as np

    try:
        import manifold3d as m3

        mm = m3.Mesh(
            vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
            tri_verts=np.asarray(mesh.faces, dtype=np.uint32),
        )
        manifold = m3.Manifold(mm)
        if manifold.is_empty():
            print("[garycad] mesh import: manifold3d rejected the mesh as non-manifold; "
                  "falling back to quadric decimation (the result may be less clean)")
        else:
            # simplify takes a tolerance, not a face count directly — step it
            # up until we're at or under budget, bounded iteration count.
            tol = max(mesh.scale * 1e-4, 1e-4)
            for _ in range(10):
                out = manifold.simplify(tol).to_mesh()
                if len(out.tri_verts) <= target_tris:
                    import trimesh
                    return trimesh.Trimesh(
                        vertices=np.asarray(out.vert_properties, dtype=np.float64)[:, :3],
                        faces=np.asarray(out.tri_verts, dtype=np.int64),
                        process=False,
                    )
                tol *= 1.8
            print(f"[garycad] mesh import: manifold3d could not reach {target_tris} triangles "
                  f"within tolerance; falling back to quadric decimation")
    except Exception as exc:  # noqa: BLE001 - never fail an import over simplification
        print(f"[garycad] mesh import: manifold3d simplify unavailable ({exc.__class__.__name__}: {exc}); "
              f"falling back to quadric decimation")

    try:
        return mesh.simplify_quadric_decimation(face_count=target_tris)
    except Exception as exc:  # noqa: BLE001
        print(f"[garycad] mesh import: decimation failed too ({exc.__class__.__name__}: {exc}); "
              f"importing all {len(mesh.faces)} triangles un-simplified — this will be slow")
    return mesh


def load_stl_shape(path: str, remesh_tris: int | None = None) -> tuple[TopoDS_Shape, bool]:
    """Returns (shape, watertight). Repairs first, then simplifies to budget."""
    import trimesh

    mesh = trimesh.load(path, force="mesh", process=True)
    if not hasattr(mesh, "faces") or len(mesh.faces) == 0:
        raise ImportError_(f"no triangles found in {path!r}")

    mesh.merge_vertices()
    mesh.remove_infinite_values()
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.update_faces(mesh.unique_faces())
    if not (mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0):
        # It turns every piece outward, a hollow too, so a sound mesh is left alone.
        trimesh.repair.fix_normals(mesh)

    budget = remesh_tris or DEFAULT_REMESH_TRIS
    count = len(mesh.faces)
    if count > budget:
        mesh = _simplify_mesh(mesh, budget)
        _SIMPLIFIED[os.path.realpath(path)] = (count, len(mesh.faces))

    shape = mesh_fallback.mesh_to_shape(mesh.vertices, mesh.faces)
    if shape is None or shape.IsNull():
        raise ImportError_(f"sewing produced no solid for {path!r}")
    return shape, bool(mesh.is_watertight)


def simplified(features) -> str | None:
    """What to tell the person when a file of these features was read with fewer triangles than it has."""
    from .paths import DATA_ROOT
    for feature in features:
        source = feature.params.get("source") if feature.type == "import" else None
        had, kept = _SIMPLIFIED.get(os.path.realpath(os.path.join(DATA_ROOT, source)), (0, 0)) if source else (0, 0)
        if kept < had:
            return f"The file has {had:,} triangles. GaryCAD works with a simpler copy of {kept:,}, so small details are gone."
    return None


def read_ahead(forma_root: str, features) -> None:
    """Read the STEP files of these features side by side, each in a process of its own. What is wrong with one is said
    when its step is built."""
    files = {(f.params["source"], f.params.get("remesh_tris")) for f in features
             if f.type == "import" and str(f.params.get("source")).lower().endswith((".step", ".stp"))}
    files = [(source, tris) for source, tris in files if (source, tris or DEFAULT_REMESH_TRIS) not in _SHAPE_CACHE]
    if len(files) < 2:
        return
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as readers:
        for job in [readers.submit(copy_context().run, load_import_shape, forma_root, *file) for file in files]:
            job.exception()
    stop.check()


def load_import_shape(forma_root: str, source: str, remesh_tris: int | None = None) -> tuple[TopoDS_Shape, bool]:
    """`source` is a path relative to forma_root. Returns (shape, watertight).
    Uploaded filenames are content-addressed (hash suffix, see service.py), so
    `source` alone already disambiguates content — cache key just adds the
    remesh budget, since re-importing at a different budget is a real change.

    Re-validates that `source` resolves under projects/ even though the
    upload/insert-part handlers already constrain it — this is the actual
    load path a hand-edited scene.json also goes through on every replay, so
    it's the one place a traversal attempt can't be skipped."""
    key = (source, remesh_tris or DEFAULT_REMESH_TRIS)
    cached = _SHAPE_CACHE.get(key)
    if cached is not None:
        return cached

    projects_root = os.path.realpath(os.path.join(forma_root, "projects"))
    path = os.path.realpath(os.path.join(forma_root, source))
    if not path.startswith(projects_root + os.sep):
        raise ImportError_(f"import source escapes projects/: {source!r}")
    if not os.path.isfile(path):
        raise ImportError_(f"import source not found: {source!r}")
    ext = os.path.splitext(path)[1].lower()
    if ext in (".step", ".stp"):
        result = (step_in.load(path), True)
    elif ext in (".stl", ".glb", ".gltf"):
        result = load_stl_shape(path, remesh_tris)
    else:
        raise ImportError_(f"unsupported import format {ext!r} (use .stl, .glb, or .step)")

    if len(_SHAPE_CACHE) >= _CACHE_MAX:
        _SHAPE_CACHE.clear()
    _SHAPE_CACHE[key] = result
    return result
