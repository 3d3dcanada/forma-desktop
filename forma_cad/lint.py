"""Geometry lint — the checks that run BEFORE the boolean (WO-126).

Three failures cost builds in R3, R4 and R5 and none of them was a design question:

- **A coincident face is a sliver.** Lesson 34. A boss whose base sits exactly on a plate's
  top, a rebate floor exactly on a lid face: OCCT and Manifold both produce zero-thickness
  garbage there. Nothing in the tree looked for it. `coincident_faces` does.
- **A body below the deck plane.** A carve that ran past z = 0 took a part loose twice.
  `below_floor` is one bbox comparison.
- **A wall thinner than the nozzle can lay.** This existed only as a global p05 inside the
  `_wall_facts_single` of upstream's print tool, with no way to ask
  about one spot. Opus hand-wrote the same ray cast three times in one night. The method is
  copied here (vendored code is not editable) with a region filter, so `min_wall` answers
  "how thick is the rock around this socket" in one call.

Nothing here ever blocks. It returns findings; the caller — usually the model — decides.
"""
from __future__ import annotations

import math
import os

import numpy as np

WALL_MIN_MM = 0.8
EPS_MM = 0.05


# --------------------------------------------------------------------------- loading


def _as_shape(body):
    """A build123d object, a raw TopoDS_Shape, or None if this is not a B-rep."""
    from OCP.TopoDS import TopoDS_Shape

    wrapped = getattr(body, "wrapped", None)
    if isinstance(wrapped, TopoDS_Shape):
        return wrapped
    if isinstance(body, TopoDS_Shape):
        return body
    return None


def _as_mesh(body):
    """A trimesh for anything: a Trimesh passes through, a Manifold and a B-rep are
    tessellated. None if the body is neither."""
    import trimesh

    if isinstance(body, trimesh.Trimesh):
        return body
    if type(body).__module__.startswith("manifold3d"):
        mesh = body.to_mesh()
        return trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties, dtype=np.float64),
                               faces=np.asarray(mesh.tri_verts, dtype=np.int64), process=False)
    shape = _as_shape(body)
    if shape is None:
        return None
    from .mesh_fallback import shape_to_mesh

    verts, tris = shape_to_mesh(shape)
    return trimesh.Trimesh(vertices=np.asarray(verts, dtype=np.float64),
                           faces=np.asarray(tris, dtype=np.int64), process=False)


def load_any(path: str):
    """A STEP or an STL, whichever the caller has. Returns (bodies, mesh).

    A mesh file is split into its islands, because the coincidence check only looks across
    bodies: two tangent boxes exported as one STL are the lesson-34 case exactly, and as one
    body they produced no finding at all (verification, 2026-09-06)."""
    import trimesh

    ext = os.path.splitext(path)[1].lower()
    if ext in (".stl", ".3mf", ".obj", ".ply", ".glb"):
        mesh = trimesh.load(path, force="mesh", process=False)
        islands = _islands(mesh)
        return (islands if len(islands) > 1 else [mesh]), mesh
    from .geometry import connected_solids, load_shape

    shape = load_shape(path)
    solids = connected_solids(shape) or [shape]
    return solids, _as_mesh(shape)


def _islands(mesh) -> list:
    """The connected bodies of a mesh, with the seams of tangent bodies told apart.

    A binary STL shares no vertices between triangles, so vertices are merged by position
    first, or every triangle is its own island. But two tangent bodies in one file share their
    seam vertices too, and after the merge each seam edge carries four faces; trimesh's
    `split()` then fuses or fragments them (measured 2026-09-06: two boxes became six islands),
    and walking only two-face edges strands the tangent faces instead. So faces are paired
    across an edge the way a valid shell is built: around a four-face edge the faces are sorted
    by angle and each face is joined to the neighbour on its MATERIAL side — the wedge whose
    two faces both have their outward normal pointing out of it. Two boxes stacked on each
    other come apart into two bodies; a body with a pinch (the concept mountain's two four-face
    edges) stays one, because it is connected everywhere else."""
    import trimesh

    if len(mesh.faces) == 0:
        return []
    merged = mesh.copy()
    merged.merge_vertices()
    edges = np.asarray(merged.edges_sorted)
    edge_face = np.asarray(merged.edges_face)
    verts = np.asarray(merged.vertices, dtype=float)
    tris = np.asarray(merged.faces)
    normals = np.asarray(merged.face_normals, dtype=float)

    _, counts = np.unique(edges, axis=0, return_counts=True)
    if counts.max() <= 2:
        # Every edge manifold: trimesh's own adjacency is right and three times faster than
        # grouping 300k edges in Python (R5 mountain: 9.3 s -> 6 s for the whole lint).
        components = trimesh.graph.connected_components(
            merged.face_adjacency, nodes=np.arange(len(merged.faces)), min_len=1)
        if len(components) <= 1:
            return [merged]
        return list(merged.submesh(components, only_watertight=False, append=False))

    pairs: list = []
    for group in trimesh.grouping.group_rows(edges, require_count=None):
        if len(group) == 2:
            pairs.append(edge_face[group])
            continue
        if len(group) < 4 or len(group) % 2:
            continue              # a boundary or a broken edge joins nothing
        fids = edge_face[group]
        a, b = edges[group[0]]
        e = verts[b] - verts[a]
        e /= np.linalg.norm(e)
        u = np.cross(e, [1.0, 0.0, 0.0])
        if np.linalg.norm(u) < 1e-6:
            u = np.cross(e, [0.0, 1.0, 0.0])
        u /= np.linalg.norm(u)
        v = np.cross(e, u)
        angle, outward = [], []
        for f in fids:
            c = next(x for x in tris[f] if x != a and x != b)
            w = verts[c] - verts[a]
            w -= e * float(w @ e)
            w /= np.linalg.norm(w)
            angle.append(round(float(np.arctan2(w @ v, w @ u)), 6))
            # > 0: this face's outward normal points toward INCREASING angle
            outward.append(1.0 if float(normals[f] @ np.cross(e, w)) > 0 else -1.0)
        angle, outward = np.asarray(angle), np.asarray(outward)
        # Coplanar tangent faces share an angle: the one that ENDS a material wedge (outward
        # toward increasing angle) sorts before the one that starts the next.
        order = np.lexsort((-outward, angle))
        fids, outward = fids[order], outward[order]
        n = len(fids)
        for i in range(n):
            j = (i + 1) % n
            if outward[i] < 0 and outward[j] > 0:   # the wedge i -> j is material
                pairs.append((fids[i], fids[j]))

    face_pairs = np.asarray(pairs, dtype=int).reshape(-1, 2)
    components = trimesh.graph.connected_components(
        face_pairs, nodes=np.arange(len(merged.faces)), min_len=1)
    if len(components) <= 1:
        return [merged]
    return list(merged.submesh(components, only_watertight=False, append=False))


# --------------------------------------------------------------------------- planes


def _unit_sign_fixed(n) -> tuple[tuple[float, float, float], float]:
    """A unit normal with a canonical sign, and the factor that was applied to it. Two faces
    that share a plane but face opposite ways must land in the same bucket."""
    v = np.asarray(n, dtype=float)
    length = float(np.linalg.norm(v))
    if length < 1e-12:
        return (0.0, 0.0, 0.0), 1.0
    v = v / length
    for c in v:
        if abs(c) > 1e-9:
            sign = 1.0 if c > 0 else -1.0
            break
    else:
        sign = 1.0
    v = v * sign
    return (float(v[0]), float(v[1]), float(v[2])), sign


def _shape_planes(shape, label: str) -> list[dict]:
    """Every planar face as (normal, offset, bbox, area), for the coincidence buckets."""
    from . import occt
    from .geometry import enumerate_faces

    out = []
    for fi in enumerate_faces(shape):
        if fi.surface_type != "plane" or fi.normal is None:
            continue
        n, sign = _unit_sign_fixed(fi.normal)
        d = float(np.dot(np.asarray(n), np.asarray(fi.center)))
        out.append({"body": label, "face": f"f{fi.ordinal}", "n": n, "d": d, "area": fi.area,
                    "bbox": occt.tight(fi.face), "outward_sign": sign, "geom": fi.face})
    return out


MAX_LINT_FACES = 250_000


def _mesh_planes(mesh, label: str) -> list[dict]:
    normals = np.asarray(mesh.face_normals, dtype=float)
    centers = np.asarray(mesh.triangles_center, dtype=float)
    signs = np.ones(len(normals))
    first_nz = np.argmax(np.abs(normals) > 1e-9, axis=1)
    picked = normals[np.arange(len(normals)), first_nz]
    signs[picked < 0] = -1.0
    normals = normals * signs[:, None]
    offsets = np.einsum("ij,ij->i", normals, centers)
    tris = np.asarray(mesh.triangles, dtype=float)
    lo, hi = tris.min(axis=1), tris.max(axis=1)
    areas = np.asarray(mesh.area_faces, dtype=float)
    return [{"body": label, "face": f"t{i}", "n": tuple(normals[i]), "d": float(offsets[i]),
             "area": float(areas[i]),
             "bbox": (lo[i][0], lo[i][1], lo[i][2], hi[i][0], hi[i][1], hi[i][2]),
             "outward_sign": float(signs[i]), "tri": tris[i]}
            for i in range(len(normals))]


def _bbox_overlap(a, b, n, eps: float) -> tuple | None:
    """The shared box of two coplanar faces' bounding boxes, or None if the boxes do not share
    real extent in the plane. The cheap first filter; `_overlap` decides on the faces."""
    lo = [max(a[i], b[i]) for i in range(3)]
    hi = [min(a[i + 3], b[i + 3]) for i in range(3)]
    for i in range(3):
        if lo[i] - hi[i] > eps:
            return None
    in_plane = sorted(range(3), key=lambda i: abs(n[i]))[:2]
    if any(hi[i] - lo[i] <= eps for i in in_plane):
        return None
    return (round(lo[0], 4), round(lo[1], 4), round(lo[2], 4),
            round(hi[0], 4), round(hi[1], 4), round(hi[2], 4))


def _tris_overlap_2d(ta, tb, axes, eps: float) -> bool:
    """Two coplanar triangles, projected onto the plane's two in-plane axes: do they share
    real area? Separating-axis test over the six edge normals; a pair that only touches along
    an edge or at a corner (separated by less than eps) is NOT an overlap."""
    a = np.asarray(ta, dtype=float)[:, axes]
    b = np.asarray(tb, dtype=float)[:, axes]
    for tri in (a, b):
        for i in range(3):
            edge = tri[(i + 1) % 3] - tri[i]
            axis = np.array([-edge[1], edge[0]])
            length = float(np.hypot(axis[0], axis[1]))
            if length < 1e-12:
                continue
            axis /= length
            pa, pb = a @ axis, b @ axis
            if pa.max() <= pb.min() + eps or pb.max() <= pa.min() + eps:
                return False
    return True


def _faces_common_area(fa, fb, eps: float) -> float:
    """The area two B-rep faces share when laid on the same plane: a fuzzy common (so faces
    `eps` apart still count as the same plane) and its surface properties."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from .occt import ShapeList

    args, tools = ShapeList(), ShapeList()
    args.Append(fa)
    tools.Append(fb)
    op = BRepAlgoAPI_Common()
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetFuzzyValue(eps)
    op.Build()
    if not op.IsDone():
        return 0.0
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(op.Shape(), props)
    return float(props.Mass())


def _overlap(a: dict, b: dict, eps: float) -> tuple | None:
    """Real in-plane overlap of two coplanar faces, or None.

    Touching along an edge is not a sliver. Two boxes stacked on top of each other share the
    plane of all four of their sides, but those side faces meet along a line — a boolean there
    is fine, and reporting it would bury the one finding that matters (their z = 0 faces) in
    four that do not. And two faces whose bounding boxes overlap need not: two triangles at
    opposite corners of the same square share a box and no area (verification, 2026-09-06),
    so the box is only the filter and the faces themselves decide."""
    box = _bbox_overlap(a["bbox"], b["bbox"], a["n"], eps)
    if box is None:
        return None
    if "tri" in a and "tri" in b:
        axes = sorted(range(3), key=lambda i: abs(a["n"][i]))[:2]
        return box if _tris_overlap_2d(a["tri"], b["tri"], axes, eps) else None
    if "geom" in a and "geom" in b:
        return box if _faces_common_area(a["geom"], b["geom"], eps) > eps * eps else None
    return box      # a B-rep against a mesh: the box is the best either side can say


def coincident_faces(bodies, eps: float = EPS_MM, labels=None,
                     include_flush: bool = False) -> list[dict]:
    """Planar faces of DIFFERENT bodies that lie on the same plane within `eps`, overlap in
    real area, and face EACH OTHER.

    Facing each other is what makes it a sliver: the two bodies are tangent along that plane,
    one's material stops exactly where the other's begins, and the boolean has a zero-thickness
    region to resolve. Two bodies that interpenetrate share the plane of their flush side walls
    too, and that is not a sliver — it is what lesson 34 tells you to do instead ("overlap them
    by 0.5 mm"), so reporting it would bury the finding that matters under four that do not.
    `include_flush=True` reports those as well, for a caller that wants them.

    A pair 0.5 mm apart is fine and a pair overlapped by 0.5 mm is fine. It is the exact
    coincidence that costs the build."""
    labels = labels or [f"body{i}" for i in range(len(bodies))]
    planes: list[dict] = []
    findings: list[dict] = []
    for body, label in zip(bodies, labels):
        shape = _as_shape(body)
        if shape is not None:
            planes.extend(_shape_planes(shape, label))
            continue
        mesh = _as_mesh(body)
        if mesh is None:
            continue
        if len(mesh.faces) > MAX_LINT_FACES:
            # Never silent: a mesh too big to bucket says so in the findings, so a clean
            # result on a huge part is never mistaken for a checked one.
            findings.append({"kind": "skipped", "check": "coincident", "body": label,
                             "triangles": int(len(mesh.faces)), "limit": MAX_LINT_FACES,
                             "note": f"{label} has {len(mesh.faces)} triangles, over the "
                                     f"{MAX_LINT_FACES} the coincidence check buckets; it was "
                                     f"not checked for coincident faces."})
            continue
        # One mesh, several islands, is several bodies: two tangent boxes in one STL are the
        # lesson-34 case exactly, and as one body they were invisible (verification, 2026-09-06).
        islands = _islands(mesh)
        if len(islands) > 1:
            for k, island in enumerate(islands):
                planes.extend(_mesh_planes(island, f"{label}#{k + 1}"))
        else:
            planes.extend(_mesh_planes(mesh, label))

    buckets: dict[tuple, list[dict]] = {}
    for p in planes:
        buckets.setdefault(tuple(round(c, 6) for c in p["n"]), []).append(p)

    note = ("two faces share a plane; a boolean here makes a zero-thickness sliver. "
            "Overlap them by 0.5 mm or hold them 0.5 mm apart.")
    # Mesh bodies are triangle soups: one tangent face is many triangle pairs, so those are
    # rolled up per (plane, body a, body b) into one finding with the count. B-rep faces
    # stay one finding per face pair, which is what a model can act on.
    rolled: dict[tuple, dict] = {}
    for bucket, group in buckets.items():
        if len({p["body"] for p in group}) < 2:
            continue
        group.sort(key=lambda p: p["d"])
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                gap = b["d"] - a["d"]
                if gap >= eps:
                    break
                if a["body"] == b["body"]:
                    continue
                if not include_flush and a["outward_sign"] == b["outward_sign"]:
                    continue          # both faces point the same way: flush, not tangent
                overlap = _overlap(a, b, eps)
                if overlap is None:
                    continue
                if "tri" in a and "tri" in b:
                    key = (bucket, a["body"], b["body"])
                    hit = rolled.get(key)
                    if hit is None:
                        hit = rolled[key] = {
                            "kind": "coincident", "a": a["body"], "b": b["body"],
                            "gap_mm": round(abs(gap), 4), "overlap_bbox": list(overlap),
                            "triangle_pairs": 0, "note": note}
                        findings.append(hit)
                    hit["triangle_pairs"] += 1
                    hit["overlap_bbox"] = [min(hit["overlap_bbox"][k], overlap[k]) for k in range(3)] + \
                                          [max(hit["overlap_bbox"][k], overlap[k]) for k in range(3, 6)]
                    continue
                findings.append({
                    "kind": "coincident",
                    "a": f"{a['body']}.{a['face']}",
                    "b": f"{b['body']}.{b['face']}",
                    "gap_mm": round(abs(gap), 4),
                    "overlap_bbox": list(overlap),
                    "note": note,
                })
    return findings


def below_floor(bodies, floor: float = 0.0, eps: float = 1e-6, labels=None) -> list[dict]:
    """Any body whose bottom is under the deck plane — the carve that took a part loose."""
    labels = labels or [f"body{i}" for i in range(len(bodies))]
    findings = []
    for body, label in zip(bodies, labels):
        shape = _as_shape(body)
        if shape is not None:
            from . import occt

            # WO-A5: Add_s includes the cached mesh's deflection margin. On the
            # committed light bezel this invented a 0.195 mm floor penetration
            # after tessellation. Measure the analytic body, independent of mesh.
            zmin = occt.tight(shape)[2]
        else:
            mesh = _as_mesh(body)
            if mesh is None:
                continue
            zmin = float(mesh.bounds[0][2])
        if zmin < floor - eps:
            findings.append({"kind": "below_floor", "body": label, "zmin": round(zmin, 4),
                             "floor": floor,
                             "note": f"{label} reaches {floor - zmin:.3f} mm below z = {floor:g}."})
    return findings


# --------------------------------------------------------------------------- walls


def _wall_samples(mesh, samples: int, seed: int, region=None):
    """The ray-cast thickness field of `_wall_facts_single`
    (text-to-cad v0.7.17, dfam_tool.py), with a region filter
    added: sample only faces whose centroid lies inside a sphere, so a socket wall can be
    asked about on its own. Returns (thickness mm, hit origins)."""
    rng = np.random.default_rng(seed)
    areas = np.asarray(mesh.area_faces, dtype=float)
    keep = np.ones(len(areas), dtype=bool)
    if region is not None:
        center, dia = region
        centers = np.asarray(mesh.triangles_center, dtype=float)
        keep = np.linalg.norm(centers - np.asarray(center, dtype=float), axis=1) <= dia / 2.0
    idx_pool = np.flatnonzero(keep & (areas > 0))
    if len(idx_pool) == 0:
        return np.empty(0), np.empty((0, 3))

    weights = areas[idx_pool]
    total = float(weights.sum())
    if not math.isfinite(total) or total <= 0.0:
        return np.empty(0), np.empty((0, 3))
    n = min(samples, len(idx_pool))
    face_idx = rng.choice(idx_pool, size=n, replace=len(idx_pool) < samples, p=weights / total)

    origins = np.asarray(mesh.triangles_center, dtype=float)[face_idx]
    directions = -np.asarray(mesh.face_normals, dtype=float)[face_idx]
    origins = origins + directions * 1e-4
    locations, ray_ids, _ = mesh.ray.intersects_location(
        ray_origins=origins, ray_directions=directions, multiple_hits=False)
    if len(ray_ids) == 0:
        return np.empty(0), np.empty((0, 3))
    thickness = np.linalg.norm(locations - origins[ray_ids], axis=1)
    diag = float(np.linalg.norm(mesh.extents))
    valid = (thickness > 1e-3) & (thickness < diag)
    return thickness[valid], origins[ray_ids][valid]


def min_wall(mesh, around=None, dia: float = 20.0, samples: int = 2000, seed: int = 42) -> dict:
    """Wall thickness at a place. `around` is (x, y, z) and `dia` the sphere to sample in;
    with `around=None` the whole part is sampled. `hit_bbox` says WHERE the minimum was."""
    mesh = _as_mesh(mesh)
    region = (around, dia) if around is not None else None
    thickness, origins = _wall_samples(mesh, samples, seed, region)
    if len(thickness) == 0:
        return {"samples": 0, "min": None, "p05": None, "median": None, "hit_bbox": None,
                "note": "no valid thickness samples in this region"}
    order = np.argsort(thickness)
    worst = origins[order[:8]]
    return {
        "samples": int(len(thickness)),
        "min": round(float(thickness.min()), 3),
        "p05": round(float(np.percentile(thickness, 5)), 3),
        "median": round(float(np.median(thickness)), 3),
        "max": round(float(thickness.max()), 3),
        "hit_bbox": [round(float(v), 2) for v in worst.min(axis=0)]
                    + [round(float(v), 2) for v in worst.max(axis=0)],
    }


def thin_walls(mesh, min_mm: float = WALL_MIN_MM, samples: int = 2000, region=None,
               seed: int = 42) -> list[dict]:
    """One finding when the thinnest measured wall is under `min_mm`."""
    facts = min_wall(mesh, around=region[0] if region else None,
                     dia=region[1] if region else 20.0, samples=samples, seed=seed)
    if facts.get("min") is None or facts["min"] >= min_mm:
        return []
    return [{"kind": "thin_wall", "min_mm": facts["min"], "p05_mm": facts["p05"],
             "limit_mm": min_mm, "samples": facts["samples"], "hit_bbox": facts["hit_bbox"],
             "note": f"the thinnest wall measures {facts['min']:.2f} mm against a "
                     f"{min_mm:g} mm limit."}]


# --------------------------------------------------------------------------- relief


_FACES = {
    "+X": (0, +1), "-X": (0, -1),
    "+Y": (1, +1), "-Y": (1, -1),
    "+Z": (2, +1), "-Z": (2, -1),
}


def relief(body, face: str = "+Y", grid: int = 40, margin: float = 5.0, window=None) -> dict:
    """How much the named face actually stands out, in mm (WO-128).

    R4's mountain looked like a brick because a "5 mm relief" delivered 1.2 mm, and no bounding
    box can see that: the bbox of a brick and the bbox of a cliff are the same. This casts a
    grid of rays at the face from outside and measures how far in the surface is at each one.

    `relief` is p98 - p02 of that depth, not max - min: one ray falling down a socket would
    otherwise report a 40 mm cliff on a flat plate. `sd` is the spread — a face with three
    clean terraces and a face with an even rash of bumps can share a relief, and the sd is what
    separates them.

    `window` is `(u0, u1, v0, v1)` in the two in-plane axes, in axis order (for +Y that is X
    then Z). **Use it on any part whose silhouette is not one face.** Without it the rays that
    miss the feature fall through to the far side of the model and the "relief" comes back as
    the part's DEPTH. Measured on the finished R5 mountain, face +Y (2026-09-06):

        whole silhouette                          125.16 mm, sd 44.60   (the part's depth)
        probe_rock's window, x -130..-40 z 28..70  56.51 mm, sd 20.38   (rays down the openings)
        the massif above the openings,
            window=-120,-50,68,86                   7.24 mm, sd 1.65    (the face)

    All three are correct; only the last is about the face. Pick the window that contains
    the surface you mean and nothing that a ray can fall through.

    The same function serves the gate and the build, which ends the "measured two ways" class.
    """
    face = face.upper().strip()
    if face not in _FACES:
        raise ValueError(f"face must be one of {sorted(_FACES)}, not {face!r}")
    axis, sign = _FACES[face]
    mesh = _as_mesh(body)
    lo, hi = np.asarray(mesh.bounds[0], dtype=float), np.asarray(mesh.bounds[1], dtype=float)

    others = [i for i in range(3) if i != axis]
    u0, u1 = (window[0], window[1]) if window else (lo[others[0]], hi[others[0]])
    v0, v1 = (window[2], window[3]) if window else (lo[others[1]], hi[others[1]])
    us = np.linspace(u0, u1, grid)
    vs = np.linspace(v0, v1, grid)
    uu, vv = np.meshgrid(us, vs, indexing="ij")
    start_plane = (hi[axis] + margin) if sign > 0 else (lo[axis] - margin)

    origins = np.zeros((grid * grid, 3))
    origins[:, others[0]] = uu.ravel()
    origins[:, others[1]] = vv.ravel()
    origins[:, axis] = start_plane
    directions = np.zeros_like(origins)
    directions[:, axis] = -sign

    locations, ray_ids, _ = mesh.ray.intersects_location(
        ray_origins=origins, ray_directions=directions, multiple_hits=False)
    if len(ray_ids) == 0:
        return {"face": face, "hits": 0, "relief": 0.0, "sd": 0.0, "grid": grid,
                "window": list(window) if window else None,
                "note": "no rays hit the face"}

    depth = np.abs(locations[:, axis] - start_plane) - margin
    p02, p98 = float(np.percentile(depth, 2)), float(np.percentile(depth, 98))
    return {
        "face": face,
        "hits": int(len(depth)),
        "grid": grid,
        "window": [round(float(u0), 2), round(float(u1), 2),
                   round(float(v0), 2), round(float(v1), 2)],
        "coverage": round(len(depth) / float(grid * grid), 3),
        "relief": round(p98 - p02, 3),
        "sd": round(float(np.std(depth)), 3),
        "p02": round(p02, 3),
        "p98": round(p98, 3),
        "min": round(float(depth.min()), 3),
        "max": round(float(depth.max()), 3),
    }


# --------------------------------------------------------------------------- before a scene op


def lint_incoming(step_path: str, type_: str, params: dict | None, transform: dict | None,
                  mode: str) -> list | None:
    """WO-126, before the boolean: lint the primitive about to be added against the bodies
    already in the scene. A coincident face is the sliver that cost builds in R3, R4 and R5,
    cheap to see beforehand and expensive to find in a broken STL afterwards.

    One function for both doors (WO-139): the studio's `/forma/scene/add` and the MCP
    `gary_scene_add` call this and attach `lint` to their reply. Until 2026-09-06 it lived in
    the MCP wrapper only, so the model got the warning and the person's screen did not.

    Never blocks and never raises. `None` when the op is not a boolean on a primitive; `[]`
    when the scene is empty; findings otherwise; a `lint_error` finding if the lint itself
    failed."""
    if mode not in ("add", "cut", "intersect"):
        return None
    try:
        from .scene import PRIMITIVES, Feature, _apply_transform, _make_primitive_shape

        if type_ not in PRIMITIVES:
            return None
        from . import catalogue

        params = catalogue.check_params(type_, params)
        transform = catalogue.check_transform(transform)
        feat = Feature(id="_incoming", type=type_, params=params,
                       transform=transform, mode=mode)
        incoming = _apply_transform(_make_primitive_shape(feat), transform)
        if not step_path or not os.path.exists(step_path):
            return []
        from .geometry import connected_solids, load_shape

        solids = list(connected_solids(load_shape(step_path)))
        if not solids:
            return []
        return coincident_faces(solids + [incoming],
                                labels=[f"existing{i + 1}" for i in range(len(solids))]
                                + ["incoming"])
    except Exception as e:  # noqa: BLE001 — a lint failure must never fail a scene op
        return [{"kind": "lint_error", "note": str(e)}]


# --------------------------------------------------------------------------- the whole part


def lint_bodies(bodies, eps: float = EPS_MM, min_wall_mm: float = WALL_MIN_MM,
                floor: float | None = 0.0, labels=None, samples: int = 2000) -> list[dict]:
    findings = coincident_faces(bodies, eps=eps, labels=labels)
    if floor is not None:
        findings += below_floor(bodies, floor=floor, labels=labels)
    if min_wall_mm:
        for body, label in zip(bodies, labels or [f"body{i}" for i in range(len(bodies))]):
            mesh = _as_mesh(body)
            if mesh is None or len(mesh.faces) == 0:
                continue
            for f in thin_walls(mesh, min_mm=min_wall_mm, samples=samples):
                findings.append({**f, "body": label})
    return findings


def lint_file(path: str, eps: float = EPS_MM, min_wall_mm: float = WALL_MIN_MM,
              floor: float | None = 0.0, samples: int = 2000) -> dict:
    bodies, mesh = load_any(path)
    labels = [f"solid{i + 1}" for i in range(len(bodies))]
    findings = lint_bodies(bodies, eps=eps, min_wall_mm=min_wall_mm, floor=floor,
                           labels=labels, samples=samples)
    return {"path": path, "bodies": len(bodies),
            "triangles": int(len(mesh.faces)) if mesh is not None else 0,
            "findings": findings}
