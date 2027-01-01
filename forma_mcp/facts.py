"""What a part measures, in the words an agent and a spec use: size, volume, solids, holes, walls.

Runs in the warm CAD process on the kernel's own shape.
"""
from __future__ import annotations

import math

import numpy as np

FULL_TURN = 2 * math.pi


def raw(shape):
    return getattr(shape, "wrapped", shape)


def round_list(values, digits=2):
    return [round(float(v), digits) + 0.0 for v in values]


def holes(shape) -> list[dict]:
    """Round holes: full turns of a cylinder whose material is outside it. Pieces of one wall that
    share an axis, a radius and an end are one hole. `face` is the id an edit takes."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_REVERSED
    from forma_cad.geometry import enumerate_faces
    pieces = []
    for info in enumerate_faces(raw(shape)):
        if info.surface_type != "cylinder":
            continue
        surface = BRepAdaptor_Surface(info.face)
        cylinder = surface.Cylinder()
        # A cylinder's own normal points away from its axis; a reversed face points at it. A
        # left-handed frame turns that round.
        concave = (info.face.Orientation() == TopAbs_REVERSED) == cylinder.Position().Direct()
        if not concave:
            continue
        axis = cylinder.Axis()
        d = np.array([axis.Direction().X(), axis.Direction().Y(), axis.Direction().Z()])
        p = np.array([axis.Location().X(), axis.Location().Y(), axis.Location().Z()])
        low, high = sorted((surface.FirstVParameter(), surface.LastVParameter()))
        if tuple(np.round(d, 6)) < tuple(np.round(-d, 6)):          # one direction per line
            d, low, high = -d, -high, -low
        foot = p - d * float(p @ d)
        shift = float(p @ d)
        pieces.append({"face": f"f{info.ordinal}", "radius": cylinder.Radius(), "dir": d, "foot": foot,
                       "low": low + shift, "high": high + shift,
                       "turn": abs(surface.LastUParameter() - surface.FirstUParameter())})
    groups: list[list[dict]] = []
    for piece in sorted(pieces, key=lambda q: q["low"]):
        for group in groups:
            one = group[0]
            if (abs(one["radius"] - piece["radius"]) < 1e-4 and np.allclose(one["dir"], piece["dir"], atol=1e-5)
                    and np.linalg.norm(one["foot"] - piece["foot"]) < 1e-3
                    and piece["low"] <= max(q["high"] for q in group) + 1e-3):
                group.append(piece)
                break
        else:
            groups.append([piece])
    found = []
    for group in groups:
        low, high = min(q["low"] for q in group), max(q["high"] for q in group)
        # The wall has to close somewhere: half a turn is a slot end or an inside corner.
        middle = [q["turn"] for q in group if q["low"] - 1e-6 <= (group[0]["low"] + group[0]["high"]) / 2 <= q["high"] + 1e-6]
        if sum(middle) < FULL_TURN * 0.98:
            continue
        d = group[0]["dir"]
        found.append({"face": group[0]["face"], "diameter": round(2 * group[0]["radius"], 3),
                      "depth": round(high - low, 3), "at": round_list(group[0]["foot"] + d * (low + high) / 2),
                      "axis": round_list(d, 3)})
    return found


def hole_groups(found: list[dict]) -> list[dict]:
    """[{diameter, count}], smallest first."""
    counts: dict[float, int] = {}
    for hole in found:
        counts[hole["diameter"]] = counts.get(hole["diameter"], 0) + 1
    return [{"diameter": d, "count": n} for d, n in sorted(counts.items())]


def valid(shape) -> bool:
    from OCP.BRepCheck import BRepCheck_Analyzer
    return bool(BRepCheck_Analyzer(raw(shape)).IsValid())


def solids(shape) -> int:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    explorer, count = TopExp_Explorer(raw(shape), TopAbs_SOLID), 0
    while explorer.More():
        count += 1
        explorer.Next()
    return count


def facts(shape) -> dict:
    """The measurements every reply carries."""
    from forma_cad import net
    if isinstance(shape, net.Net):
        made = net.describe(shape)
        return {"size": made["measured"]["size"], "min": made["measured"]["bbox_min"], "volume": made["measured"]["volume"] or 0.0,
                "solids": made["mesh"]["pieces"], "faces": len(made["faces"]), "edges": 0, "valid": made["mesh"]["closed"], "holes": [], "scan": made["mesh"]}
    from forma_cad.contract import measure_shape
    from forma_cad.geometry import enumerate_edges, enumerate_faces
    measured = measure_shape(raw(shape))
    found = holes(shape)
    return {"size": measured["size"], "min": measured["bbox_min"], "volume": measured["volume"],
            "solids": solids(shape), "faces": len(enumerate_faces(raw(shape))),
            "edges": len(enumerate_edges(raw(shape))), "valid": valid(shape), "holes": hole_groups(found)}


# ------------------------------------------------------------------------------ walls
def walls(mesh, samples: int = 1500, seed: int = 7) -> dict | None:
    """The thinnest place between two faces that look away from each other.

    From points spread over the surface a ray goes straight into the material; where it comes out
    of a face pointing the opposite way (within 60 degrees) the distance is a wall. A sharp corner
    is not a wall, so it does not count. `mesh` is a forma_mcp.picture.Mesh."""
    tri = mesh.points
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    double = np.linalg.norm(cross, axis=1)
    keep = double > 1e-9
    tri, cross, double, face = tri[keep], cross[keep], double[keep], mesh.face[keep]
    if not len(tri):
        return None
    normal = cross / double[:, None]
    rng = np.random.default_rng(seed)
    # Every face gets some points, however small it is; the rest go by area.
    each = np.array([np.flatnonzero(face == f)[k % (face == f).sum()] for f in np.unique(face) for k in range(3)])[:samples]
    more = rng.choice(len(tri), size=max(0, samples - len(each)), p=double / double.sum())
    index = np.concatenate([each, more]).astype(int)
    a, b = np.sqrt(rng.random(len(index))), rng.random(len(index))
    origin = ((1 - a)[:, None] * tri[index, 0] + (a * (1 - b))[:, None] * tri[index, 1] + (a * b)[:, None] * tri[index, 2])
    direction = -normal[index]
    distance, hit = _first_hits(origin, direction, tri)
    ok = np.isfinite(distance) & (hit >= 0)
    ok[ok] = np.einsum("ij,ij->i", normal[hit[ok]], direction[ok]) > 0.5
    if not ok.any():
        return None
    best = int(np.argmin(np.where(ok, distance, np.inf)))
    return {"min": round(float(distance[best]), 3), "at": round_list(origin[best] + direction[best] * distance[best] / 2),
            "faces": [f"f{face[index[best]]}", f"f{face[hit[best]]}"], "samples": int(ok.sum())}


def _first_hits(origin, direction, tri, near=1e-4):
    """Nearest triangle along each ray: (distance or inf, triangle index or -1)."""
    distance, hit = np.full(len(origin), np.inf), np.full(len(origin), -1, dtype=int)
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    chunk = max(1, int(3_000_000 / max(1, len(tri))))
    for start in range(0, len(origin), chunk):
        o, d = origin[start:start + chunk, None, :], direction[start:start + chunk, None, :]
        p = np.cross(d, e2[None])
        det = np.einsum("tj,rtj->rt", e1, p)
        with np.errstate(divide="ignore", invalid="ignore"):
            inverse = np.where(np.abs(det) < 1e-12, np.nan, 1 / det)
            s = o - tri[None, :, 0]
            u = np.einsum("rtj,rtj->rt", s, p) * inverse
            q = np.cross(s, e1[None])
            v = np.einsum("rtj,rtj->rt", np.broadcast_to(d, q.shape), q) * inverse
            t = np.einsum("tj,rtj->rt", e2, q) * inverse
            good = (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1 + 1e-7) & (t > near)
        t = np.where(good, t, np.inf)
        first = t.argmin(axis=1)
        rows = np.arange(len(first))
        distance[start:start + chunk] = t[rows, first]
        hit[start:start + chunk] = np.where(np.isfinite(t[rows, first]), first, -1)
    return distance, hit
