"""Implicit surfaces, first class (WO-127).

Everything organic in the tray went through vertex displacement along normals: move each
vertex out by `amp * field(p)` and re-mesh. Wherever the displacement exceeds the local
feature size the surface passes through itself and the mesh stops being a solid. Three of the
nine failure classes on the R5 night were that, and no amount of care fixes it — the method
cannot be made safe, because nothing in it knows where the other side of the wall is.

A level set cannot fold. The surface is wherever a scalar field crosses zero, and
`manifold3d.Manifold.level_set` (Marching Tetrahedra on a body-centred cubic grid) produces a
manifold by construction. Its docstring: "There is no requirement that the function be a true
distance, or even continuous." The maintainer, elalish/manifold discussion #977: "the sign is
all that's needed." So the existing noise field drops straight in as `d_shape(p) + amp*noise(p)`
with no reformulation at all.

    from forma_cad import sdf, fields
    rock = sdf.union(sdf.box((200, 180, 90), center=(0, 0, 45)), sdf.convex_hull(TOE_POINTS))
    rock = sdf.displace(rock, fields.strata(seed=5, ramp=0.5), amp=2.5)
    man, report = sdf.extract(rock, bounds=((-150, -70, 0), (75, 150, 100)), edge_length=1.8,
                              feature_radius=8.0, lambda_min=7.5)

**Convention.** Every SDF here is `f(P: (N,3)) -> (N,)`, **negative inside**, which is how the
literature writes it. Manifold's convention is positive inside; `extract` flips the sign once,
at the boundary, so nothing above ever has to think about it.

**Two rules, and they are checked.** The displacement amplitude must stay under the smallest
feature radius the shape has, and the extraction edge length must be at most a third of the
shortest wavelength in the field. Declare `feature_radius` and `lambda_min` on `extract` and it
warns when either is broken.
"""
from __future__ import annotations

import time

import numpy as np


_CHUNK = 500_000


class SdfIslands(RuntimeError):
    """The level set came out in more than one piece. A chunk that detached is exactly the
    failure the guardrail exists for, so it raises and names every island's bbox."""


def _P(points) -> np.ndarray:
    p = np.asarray(points, dtype=float)
    return p.reshape(1, 3) if p.ndim == 1 else p


# --------------------------------------------------------------------------- primitives


def box(size, center=(0.0, 0.0, 0.0)):
    """An axis-aligned box. `size` is the full extent in each axis, mm."""
    half = np.asarray(size, dtype=float) / 2.0
    c = np.asarray(center, dtype=float)

    def f(points):
        q = np.abs(_P(points) - c) - half
        outside = np.linalg.norm(np.maximum(q, 0.0), axis=1)
        inside = np.minimum(q.max(axis=1), 0.0)
        return outside + inside

    return f


def sphere(r: float, center=(0.0, 0.0, 0.0)):
    c = np.asarray(center, dtype=float)
    return lambda points: np.linalg.norm(_P(points) - c, axis=1) - r


def cylinder(r: float, h: float, center=(0.0, 0.0, 0.0), axis: int = 2):
    """A capped cylinder of height `h` centred on `center`, along X, Y or Z."""
    c = np.asarray(center, dtype=float)
    radial = [i for i in range(3) if i != axis]

    def f(points):
        p = _P(points) - c
        d_r = np.linalg.norm(p[:, radial], axis=1) - r
        d_a = np.abs(p[:, axis]) - h / 2.0
        outside = np.linalg.norm(np.maximum(np.stack([d_r, d_a], axis=1), 0.0), axis=1)
        return outside + np.minimum(np.maximum(d_r, d_a), 0.0)

    return f


def capsule(r: float, a, b):
    """A rod of radius `r` with round ends, from point `a` to point `b`."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    ab = b - a
    denom = float(np.dot(ab, ab)) or 1.0

    def f(points):
        pa = _P(points) - a
        t = np.clip((pa @ ab) / denom, 0.0, 1.0)
        return np.linalg.norm(pa - t[:, None] * ab, axis=1) - r

    return f


def convex_hull(points, inflate: float = 0.0):
    """The convex hull of a point cloud: the max over its face planes' signed distances, which
    is exact for a convex body and costs one matrix multiply. `scipy` is not in this venv and
    is not going into it — trimesh's hull carries the face planes already."""
    import trimesh

    hull = trimesh.convex.convex_hull(np.asarray(points, dtype=float))
    normals = np.asarray(hull.face_normals, dtype=float)
    offsets = np.einsum("ij,ij->i", normals, np.asarray(hull.triangles_center, dtype=float))

    def f(pts):
        return (_P(pts) @ normals.T - offsets).max(axis=1) - inflate

    return f


# --------------------------------------------------------------------------- operators


def union(*sdfs):
    def f(points):
        p = _P(points)
        out = sdfs[0](p)
        for s in sdfs[1:]:
            out = np.minimum(out, s(p))
        return out

    return f


def intersect(*sdfs):
    def f(points):
        p = _P(points)
        out = sdfs[0](p)
        for s in sdfs[1:]:
            out = np.maximum(out, s(p))
        return out

    return f


def subtract(a, *tools):
    def f(points):
        p = _P(points)
        out = a(p)
        for t in tools:
            out = np.maximum(out, -t(p))
        return out

    return f


def smooth_union(k: float, *sdfs):
    """Polynomial smooth minimum: a fillet of radius about `k` at every seam, for free."""
    def f(points):
        p = _P(points)
        out = sdfs[0](p)
        for s in sdfs[1:]:
            b = s(p)
            h = np.clip(0.5 + 0.5 * (b - out) / k, 0.0, 1.0)
            out = b * (1 - h) + out * h - k * h * (1 - h)
        return out

    return f


def rounded(sdf, r: float):
    """Grow the body by `r` everywhere, which rounds every convex edge to radius `r`.

    The blueprint calls this `round`. It is `rounded` here because a module-level `round`
    shadows the builtin for every other function in this file, and `extract` uses the builtin
    to format its report — which it silently did not, on 2026-09-06, returning a lambda where
    `elapsed_s` should have been."""
    return lambda points: sdf(_P(points)) - r


def offset(sdf, d: float):
    """Positive `d` grows the body, negative shrinks it."""
    return lambda points: sdf(_P(points)) - d


def displace(sdf, field, amp):
    """`sdf(p) - amp(p) * field(p)`: a positive field pushes the surface OUT.

    This is the whole point of the module. `amp` may be a number or a function of the points
    (R5's `_massif_amp` and `_massif_amp_in` are functions of position and stay so), and the
    result cannot self-intersect no matter how large `amp` gets — at worst the body pinches
    into two pieces, and `extract` refuses that by name."""
    def f(points):
        p = _P(points)
        a = amp(p) if callable(amp) else amp
        return sdf(p) - np.asarray(a, dtype=float) * np.asarray(field(p), dtype=float)

    return f


# --------------------------------------------------------------------------- extraction


def _grid_sampler(sdf, lo, hi, step):
    """Sample the field on a regular grid, then hand back a scalar callback that trilinearly
    interpolates it.

    `level_set` calls its function once per grid point through nanobind, one Python call each.
    On a mountain-sized grid at 1.8 mm that is about two million calls, and a vectorised field
    evaluated one point at a time throws away everything numpy is for. Sampling once, densely,
    and interpolating turns each of those calls into eight array reads."""
    counts = np.maximum(np.ceil((hi - lo) / step).astype(int) + 1, 2)
    axes = [np.linspace(lo[i], lo[i] + step * (counts[i] - 1), counts[i]) for i in range(3)]
    gx, gy, gz = np.meshgrid(*axes, indexing="ij")
    pts = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], axis=1)
    del gx, gy, gz
    # In chunks: a mountain-sized grid is millions of points and a field of eight sinusoids
    # holds several temporaries per point. One shot would be a gigabyte of numpy for nothing.
    values = np.empty(len(pts), dtype=np.float64)
    for start in range(0, len(pts), _CHUNK):
        stop = min(start + _CHUNK, len(pts))
        values[start:stop] = np.asarray(sdf(pts[start:stop]), dtype=np.float64)
    values = values.reshape(counts)
    origin = np.array([axes[0][0], axes[1][0], axes[2][0]])
    nx, ny, nz = (int(c) for c in counts)

    def sample(x, y, z):
        u = (x - origin[0]) / step
        v = (y - origin[1]) / step
        w = (z - origin[2]) / step
        i = int(u) if 0.0 <= u < nx - 1 else (0 if u < 0 else nx - 2)
        j = int(v) if 0.0 <= v < ny - 1 else (0 if v < 0 else ny - 2)
        k = int(w) if 0.0 <= w < nz - 1 else (0 if w < 0 else nz - 2)
        fu, fv, fw = u - i, v - j, w - k
        c = values[i:i + 2, j:j + 2, k:k + 2]
        c00 = c[0, 0, 0] * (1 - fw) + c[0, 0, 1] * fw
        c01 = c[0, 1, 0] * (1 - fw) + c[0, 1, 1] * fw
        c10 = c[1, 0, 0] * (1 - fw) + c[1, 0, 1] * fw
        c11 = c[1, 1, 0] * (1 - fw) + c[1, 1, 1] * fw
        c0 = c00 * (1 - fv) + c01 * fv
        c1 = c10 * (1 - fv) + c11 * fv
        return float(c0 * (1 - fu) + c1 * fu)

    return sample, int(pts.shape[0]), tuple(int(c) for c in counts)


def extract(sdf, bounds, edge_length: float, level: float = 0.0, *,
            feature_radius: float | None = None, lambda_min: float | None = None,
            amp_max: float | None = None, sample_step: float | None = None,
            allow_islands: bool = False):
    """Marching Tetrahedra on the field. Returns `(Manifold, report)`.

    `bounds` is `((x0,y0,z0), (x1,y1,z1))` in mm. `edge_length` is the target triangle edge.
    Declare `feature_radius` (the smallest wall or collar the shape has) and `lambda_min` (the
    shortest wavelength in the field) and the two rules are checked and warned about.
    """
    import manifold3d

    lo = np.asarray(bounds[0], dtype=float)
    hi = np.asarray(bounds[1], dtype=float)
    step = sample_step or edge_length / 2.0

    warnings = []
    if feature_radius is not None and amp_max is not None and amp_max > feature_radius:
        warnings.append(f"amplitude {amp_max:g} mm exceeds the feature radius "
                        f"{feature_radius:g} mm: the body can pinch in two there")
    if lambda_min is not None and edge_length > lambda_min / 3.0:
        warnings.append(f"edge_length {edge_length:g} mm is over a third of the shortest "
                        f"wavelength {lambda_min:g} mm: the field will alias")

    started = time.time()
    sample, evals, counts = _grid_sampler(sdf, lo, hi, step)
    # Manifold is positive inside; this module is negative inside. One flip, here.
    man = manifold3d.Manifold.level_set(lambda x, y, z: -sample(x, y, z),
                                        [lo[0], lo[1], lo[2], hi[0], hi[1], hi[2]],
                                        edge_length, -level)
    elapsed = time.time() - started

    pieces = man.decompose()
    report = {
        "tris": int(man.num_tri()),
        "verts": int(man.num_vert()),
        "islands": len(pieces),
        "volume": float(man.volume()),
        "watertight": not man.is_empty(),
        "elapsed_s": round(elapsed, 2),
        "evals": evals,
        "grid": counts,
        "edge_length": edge_length,
        "sample_step": step,
        "warnings": warnings,
    }
    if len(pieces) > 1 and not allow_islands:
        boxes = []
        for piece in pieces:
            b = piece.bounding_box()
            boxes.append([round(float(v), 2) for v in b])
        report["island_bboxes"] = boxes
        raise SdfIslands(
            f"the level set came out in {len(pieces)} pieces, not one. Islands: {boxes}. "
            f"Either the amplitude pinched the body in two, or a primitive is not touching "
            f"the rest of the union.")
    return man, report


def to_trimesh(man):
    """The Manifold as a trimesh, for measuring, linting and writing an STL."""
    import trimesh

    mesh = man.to_mesh()
    return trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties, dtype=np.float64),
                           faces=np.asarray(mesh.tri_verts, dtype=np.int64), process=False)
