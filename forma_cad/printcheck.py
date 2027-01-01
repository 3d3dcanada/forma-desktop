"""Can this body be printed as it stands? Answered from its triangles, at once.

`walls` finds walls thinner than a nozzle prints well, `overhang` finds undersides that hang in the air, and
`room` tells whether the body fits the printer. Only `slice` runs a slicer, which takes seconds.

Each answer is {verdict, summary, places}, with a place as `at` in the body's own frame. The body stands
on its lowest point, turned the way the document has it: every body is printed by itself.

The measuring is `cad.trimesh._printing`, which reads one wall from both its sides, leaves out the sliver at a
sharp edge, and tells a bridge or the crown of a hole from an underside with nothing beneath it. A scanned shape has
its walls read by `scan_walls`: every crease of one is a sharp edge to that measuring. The limits are
GaryCAD's own, from domains/marine/data/print-guidelines.json."""
from __future__ import annotations

import math
import os
import subprocess
import tempfile

import numpy as np

from . import slicers, stop

OVERHANG_MAX_DEG = 45.0     # from upright: 90 is a flat underside
BRIDGE_MAX_MM = 15.0
WALL_MIN_MM = 1.2
BED_EXEMPT_MM = 2.0
STAND_MIN_MM2 = 20.0        # less than this on the bed holds nothing that is 20 mm high
EDGE_MIN_DEG = 20.0         # two faces that lean towards each other by this much end in an edge, not in a thin wall
SAMPLES = 2000              # rays into the material, spread over the surface
RAYS_A_FACE = 16            # and from every face, however small
REFINED_MAX = 24
EXACT_A_FACE = 30           # triangles of a curved face that are looked up on the CAD shape
SCAN_RAYS = 14000           # into a scanned shape, spread evenly over it
SCAN_AGAIN, SCAN_ROUND = 200, 16    # its thinnest places looked at closer, and how many rays round each
SCAN_LEAN = 0.8             # two sides of a scan are a wall where they are within 37 degrees of parallel
SCAN_FLAT = 0.95            # and within 18 degrees where it is looked at closer
SCAN_EDGE_DEG = 5
SKIN_MM = 0.05              # thinner than this is a leftover of the program that made it, and no wall
NOZZLE_MM = 0.4
PLACES_MAX = 20             # of one kind on one body, worst first
SLICE_TIMEOUT_S = 180


# -- from the triangles -------------------------------------------------------

def solid_mesh(positions, triangles, turn=None, faces=None, sewn=False):
    """The body as one closed mesh, turned the way it will stand on the bed. `faces` is the number of the CAD
    face each triangle belongs to. `sewn` triangles share their corners already, and stay as they are."""
    import trimesh
    mesh = trimesh.Trimesh(np.asarray(positions, "f8"), np.asarray(triangles), process=not sewn)
    whole = np.ones(len(mesh.faces), bool) if sewn else mesh.nondegenerate_faces()
    mesh.update_faces(whole)
    mesh.remove_unreferenced_vertices()
    if not len(mesh.faces):
        raise ValueError("it has no surface")
    if turn is not None:
        mesh.apply_transform(np.block([[np.asarray(turn, "f8"), np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    mesh.metadata["faces"] = None if faces is None else np.asarray(faces)[whole]
    return mesh


def walls(mesh, limit: float = WALL_MIN_MM, exact=None) -> dict:
    """Walls thinner than `limit`. `exact(point)` measures the wall behind a point on the CAD shape itself, or
    returns None; without it a round wall is read from its triangles, up to 0.08 mm too thin."""
    if not mesh.is_watertight:
        return _unknown("The surface has gaps, so its walls cannot be measured.")
    found = _walls(mesh, limit)
    if not found:
        return _unknown("The walls could not be measured: no ray went through the material.")
    read = []
    for number, item in enumerate(found):
        thick, chord = item["thickness_mm"], item["chord_mm"]
        true = exact(item["xyz"]) if exact and chord > 1e-6 and number < PLACES_MAX else None
        near = true is not None and abs(true - thick) < 2 * chord + 0.02
        read.append((true if near else thick, 0.0 if near else chord, item))
    read.sort(key=lambda one: one[0])
    # Without the exact shape, a wall that is under the limit by no more than its triangles cut off is at it.
    thin = [(thick, item) for thick, chord, item in read if thick + chord < limit - 1e-3 and not _beside_edge(mesh, item)]
    if not thin:
        return _passed(f"Every wall is at least {limit:g} mm. The thinnest is {_mm(read[0][0])} mm.")
    return _failed(f"{_count(len(thin), 'wall is', 'walls are')} thinner than {limit:g} mm. "
                   f"The thinnest is {_mm(thin[0][0])} mm.",
                   [{"at": item["xyz"], "value": round(thick, 3), "note": f"{_mm(thick)} mm thick"} for thick, item in thin])


def scan_walls(net, turn=None, limit: float = WALL_MIN_MM) -> dict:
    """The same of a scanned shape (net.Net). It has no faces to go by, and every crease of it reads as a knife, so this
    goes by even points: straight in from each, and a wall is where the far side looks the other way."""
    if not net.closed:
        return _unknown("The surface has gaps, so its walls cannot be measured.")
    thick, middle, kind = _scanned(net, limit)
    if turn is not None:
        middle = middle @ np.asarray(turn, "f8").T
    least = 0.95 * limit                                             # a scan hollowed at 1.2 reads 1.16 in places, and prints as 1.2
    found: dict[str, list[dict]] = {}
    for name in ("wall", "edge", "skin"):
        order = np.flatnonzero((kind == name) & (thick < least))
        order = order[np.argsort(thick[order], kind="stable")]
        found[name] = [{"at": middle[at].tolist(), "value": round(float(thick[at]), 3)} for at in order[_heaps(middle[order], 3 * limit)]]
    thin, edges, skins = found.values()
    if not (thin or edges or skins):
        walls = thick[kind == "wall"]
        return _passed(f"Every wall is at least {limit:g} mm." + (f" The thinnest is {_mm(walls.min())} mm." if len(walls) else ""))
    said = []
    if thin:
        said.append(f"{_count(len(thin), 'place is', 'places are')} thinner than {limit:g} mm. The thinnest is {_mm(thin[0]['value'])} mm.")
    if edges:
        said.append(f"{_count(len(edges), 'edge runs', 'edges run')} out to nothing. The printer cannot make the last bit.")
    if skins:
        said.append(f"{_count(len(skins), 'skin has', 'skins have')} no thickness, so {'it does' if len(skins) == 1 else 'they do'} not print.")
    return _failed(" ".join(said), [{**one, "note": f"{_mm(one['value'])} mm thick"} for one in thin]
                   + [{**one, "note": "An edge that runs out to nothing"} for one in edges] + [{**one, "note": "A skin without thickness"} for one in skins])


def _scanned(net, limit: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(how thick, the middle of the material there, "wall", "edge" or "skin") for what is up to 3 x `limit` thick."""
    import trimesh
    from cad.trimesh import _printing
    points, triangles = net.points, net.triangles
    across = np.cross(points[triangles[:, 1]] - points[triangles[:, 0]], points[triangles[:, 2]] - points[triangles[:, 0]])
    twice = np.linalg.norm(across, axis=1)
    out, mesh = across / np.maximum(twice, 1e-30)[:, None], trimesh.Trimesh(points, triangles, process=False)

    def through(start, way, least):
        """From points in the material both ways: (is there a wall round it, how thick, its middle, its two sides)."""
        good, ends, sides = np.ones(len(start), bool), [], []
        for along in (way, -way):
            stop.check()
            landed, ray, hit = _printing._first_hits(mesh, start, along, 3 * limit)
            end, side = np.zeros_like(start), np.zeros_like(start)
            end[ray], side[ray] = landed, out[hit]
            good &= np.einsum("ij,ij->i", side, along) > least
            ends.append(end)
            sides.append(side)
        return good, np.linalg.norm(ends[0] - ends[1], axis=1), (ends[0] + ends[1]) / 2, sides[0], sides[1]

    # Half of the rays by area, so that no large wall is missed, and half by triangles: what is small and fine has many.
    total, dice, half = np.cumsum(twice), np.random.default_rng(1), (np.arange(SCAN_RAYS // 2) + 0.5) / (SCAN_RAYS // 2)
    chosen = np.concatenate([np.searchsorted(total, half * total[-1]), (half * len(triangles)).astype(int)])
    chosen = chosen[twice[chosen] > 0]
    u = dice.random((len(chosen), 2))
    u[u.sum(axis=1) > 1] = 1 - u[u.sum(axis=1) > 1]
    corner = points[triangles[chosen]]
    at = corner[:, 0] + (corner[:, 1] - corner[:, 0]) * u[:, :1] + (corner[:, 2] - corner[:, 0]) * u[:, 1:]
    landed, ray, hit = _printing._first_hits(mesh, at - out[chosen] * _printing.NUDGE, -out[chosen], 3 * limit)
    near, far = out[chosen[ray]], out[hit]
    good = np.einsum("ij,ij->i", far, near) < -SCAN_LEAN
    found = [part[good] for part in (np.linalg.norm(landed - at[ray], axis=1), (landed + at[ray]) / 2, near, far)]
    # An even spread misses what is small: closer, round the thinnest places, and once more round what that finds.
    reach = math.sqrt(float(total[-1]) / SCAN_RAYS)
    for places in (SCAN_AGAIN, SCAN_AGAIN // 4):
        thick, middle, near, _ = found
        order = np.argsort(thick, kind="stable")
        _, first = np.unique(np.floor(middle[order] / (2 * reach)).astype("i8"), axis=0, return_index=True)
        some = np.repeat(order[np.sort(first)[:places]], SCAN_ROUND)     # one from each neighbourhood
        aside = dice.normal(size=(len(some), 3)) * reach
        aside -= np.einsum("ij,ij->i", aside, near[some])[:, None] * near[some]
        good, *more = through(middle[some] + aside, near[some], SCAN_FLAT)   # beside its middle a round pin is thinner, and is no wall
        found = [np.concatenate([had, new[good]]) for had, new in zip(found, more)]
        reach /= 4
    thick, middle, near, far = found
    kind = np.where(thick < SKIN_MM, "skin", "wall")
    # Two sides that lean towards each other end in an edge. Where the material is thinner than the nozzle is wide, is
    # there more than a nozzle's width of it? Along an edge there is. At the tip of an ear there is not, and that is no fault.
    lean = np.arccos(np.clip(-np.einsum("ij,ij->i", near, far), -1, 1))
    some = np.flatnonzero((thick < limit) & (lean > math.radians(SCAN_EDGE_DEG)))
    aside, thin = near[some], 0.75 * NOZZLE_MM
    along = np.cross(aside, far[some])
    along /= np.maximum(np.linalg.norm(along, axis=1), 1e-30)[:, None]
    ahead = np.cross(along, aside)                                   # up the near side, to where the two meet
    there = middle[some] + aside * ((thick[some] - thin) / 2)[:, None] + ahead * ((thick[some] - thin) / np.tan(lean[some]))[:, None]
    on, left, right = (through(there + along * shift * NOZZLE_MM, aside, 0.2) for shift in (0, 0.6, -0.6))
    ends, long = on[0] & (on[1] < NOZZLE_MM), left[0] & right[0]
    kind[some[ends & long]] = "edge"
    kept = np.ones(len(thick), bool)
    kept[some[ends & ~long]] = False
    return thick[kept], middle[kept], kind[kept]


def _heaps(spots, reach: float) -> np.ndarray:
    """Of points in order the first of each heap: points nearer than `reach` to each other are one heap."""
    if not len(spots):
        return np.zeros(0, "i8")
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    # One point for each box of a quarter of `reach`: of a part that is thin all over every point is near every other one.
    ones = np.sort(np.unique(np.floor(spots / (reach / 4)), axis=0, return_index=True)[1])
    pairs = cKDTree(spots[ones]).query_pairs(1.25 * reach, output_type="ndarray")
    _, heap = connected_components(coo_matrix((np.ones(len(pairs), "i1"), pairs.T), shape=(len(ones),) * 2), directed=False)
    return ones[np.sort(np.unique(heap, return_index=True)[1])]


def _beside_edge(mesh, item: dict) -> bool:
    """Is this the material beside a sharp edge, thin only because two faces that lean towards each other end there?
    The library leaves that out along the edge itself, but not where only the corner of a rounded pocket touches it.
    Under the point of a blind hole there is no such edge: that is a wall."""
    pair, faces = item.get("faces"), mesh.metadata.get("faces")
    if pair is None or pair[0] == pair[1] or item["lean_deg"] < EDGE_MIN_DEG:
        return False
    sides = faces[mesh.face_adjacency]
    sharp = mesh.face_adjacency_edges[mesh.face_adjacency_convex & (mesh.face_adjacency_angles > math.radians(EDGE_MIN_DEG))
                                      & (sides[:, 0] != sides[:, 1]) & np.isin(sides, pair).any(axis=1)]
    if not len(sharp):
        return False
    start, along = mesh.vertices[sharp[:, 0]], mesh.vertices[sharp[:, 1]] - mesh.vertices[sharp[:, 0]]
    away = np.asarray(item["xyz"]) - start
    on = np.clip(np.einsum("ij,ij->i", away, along) / np.maximum(np.einsum("ij,ij->i", along, along), 1e-12), 0, 1)
    nearest = float(np.linalg.norm(away - along * on[:, None], axis=1).min())
    return nearest * math.tan(math.radians(EDGE_MIN_DEG)) <= item["thickness_mm"] + 1e-3


def _walls(mesh, limit: float) -> list[dict]:
    """The thinnest place of every wall, thinnest first: {xyz, thickness_mm, chord_mm}. Rays go into the
    material from SAMPLES points spread over the surface and from RAYS_A_FACE of the triangles of every CAD
    face, so that a small face is never missed."""
    from cad.trimesh import _printing
    zones, faces = _printing._knife_chains(mesh, limit), mesh.metadata.get("faces")
    if faces is None or len(_printing._bodies(mesh)[0]) > 1:
        return _printing._wall_facts(mesh, SAMPLES, zones=zones, judged_below=limit).get("items", [])
    spread = _printing._wall_facts_single(mesh, SAMPLES, zones=zones)
    order = np.argsort(faces, kind="stable")
    first = np.r_[True, np.diff(faces[order]) > 0]
    start = np.flatnonzero(first)
    size = np.diff(np.r_[start, len(faces)])
    rank = np.arange(len(faces)) - np.repeat(start, size)
    every = np.repeat(np.maximum(size / RAYS_A_FACE, 1.0), size)
    chosen = order[np.floor(rank / every) != np.floor((rank - 1) / every)]
    into = -mesh.face_normals[chosen]
    origins = mesh.triangles_center[chosen] + into * _printing.NUDGE
    landed, rays, hits = _printing._first_hits(mesh, origins, into)
    thick = np.linalg.norm(landed - origins[rays], axis=1) + _printing.NUDGE
    good = (thick > 1e-3) & _printing._facing(mesh, chosen[rays], hits, origins[rays], landed)
    if zones:
        good &= _printing._outside_knives(origins[rays], -into[rays], zones, mesh.face_normals[hits])
    fields = [thick[good], origins[rays][good], chosen[rays][good], hits[good]]
    if "_thickness" in spread:
        fields = [np.concatenate([a, spread[name]]) for a, name in
                  zip(fields, ("_thickness", "_origins", "_faces", "_hits"))]
    return _thinnest(mesh, limit, zones, faces, *fields)


def _thinnest(mesh, limit, zones, faces, thick, origins, started, landed) -> list[dict]:
    """The thinnest ray between every two faces. Where they are not parallel the wall goes on getting thinner
    beside the ray, so the REFINED_MAX thinnest of those are followed to their least."""
    from cad.trimesh import _printing
    if not len(thick):
        return []
    pair = np.sort(np.stack([faces[started], faces[landed]], axis=1), axis=1)
    order = np.lexsort((thick, pair[:, 1], pair[:, 0]))
    first = np.r_[True, np.any(np.diff(pair[order], axis=0) != 0, axis=1)]
    best = order[first]
    best = best[np.argsort(thick[best], kind="stable")]
    step, refined, found = math.sqrt(float(mesh.area) / len(thick)), 0, []
    for i in best:
        value, at, near, far = float(thick[i]), origins[i], int(started[i]), int(landed[i])
        slanted = np.dot(mesh.face_normals[near], mesh.face_normals[far]) > -1 + 1e-9
        if slanted and value < 2 * limit and refined < REFINED_MAX:
            refined += 1
            least = _printing._least_wall(mesh, at + mesh.face_normals[near] * _printing.NUDGE, near, value, step, zones)
            if least is not None:
                value, at, near, far = float(least[0]), least[1], int(least[2]), int(least[3])
        found.append((value, at, near, far))
    at, near, far = (np.array([one[k] for one in found]) for k in (1, 2, 3))
    across = at - mesh.face_normals[near] * np.array([one[0] for one in found])[:, None]
    chords = np.abs(_printing._surface_offset(mesh, near, at) + _printing._surface_offset(mesh, far, across))
    lean = np.degrees(np.arccos(np.clip(-np.einsum("ij,ij->i", mesh.face_normals[near], mesh.face_normals[far]), -1, 1)))
    items = [{"xyz": [float(v) for v in one[1]], "thickness_mm": one[0], "chord_mm": float(chord),
              "faces": (int(faces[one[2]]), int(faces[one[3]])), "lean_deg": float(leans)}
             for one, chord, leans in zip(found, chords, lean)]
    return sorted(items, key=lambda item: item["thickness_mm"])


def overhang(mesh, limit: float = OVERHANG_MAX_DEG, exact=None) -> dict:
    """Undersides that need support. A bridge is held on both sides and prints up to BRIDGE_MAX_MM.
    `exact(points, face)` gives how far that face of the CAD shape points down there, from 0 to 1. Without it the
    45 degrees of a countersink that lies on its side read as up to 49, as flat as its worst triangle."""
    from cad.trimesh import _printing
    near, faces = _printing._at_limit(mesh, 90.0 - limit), mesh.metadata.get("faces")
    if exact and faces is not None:
        steep = math.sin(math.radians(limit)) + 1e-4
        under = np.flatnonzero(~near & (mesh.face_normals[:, 2] < -steep) & (mesh.triangles_center[:, 2] > mesh.bounds[0][2] + 0.1))
        for face in np.unique(faces[under]):
            mine = under[faces[under] == face]
            some = mine[np.linspace(0, len(mine) - 1, min(len(mine), EXACT_A_FACE)).astype(int)]
            fine = exact(mesh.triangles_center[some], face) <= steep
            near[mine if fine.all() else some[fine]] = True
    facts = _printing._overhang_facts(mesh, 90.0 - limit, near=near)
    found, longest = [], 0.0
    for item in facts["items"]:
        if not item["counted"]:
            continue
        lean, span = 90.0 - item["angle_deg"], item["length_mm"]
        if item["kind"] == "bridge":
            longest = max(longest, span or 0.0)
            if span is not None and span <= BRIDGE_MAX_MM:
                continue
            note, value = f"A bridge of {_mm(span)} mm", round(span or 0.0, 2)
        elif item["kind"] == "slope":
            note, value = f"{lean:.0f}° overhang", round(lean, 1)
        else:
            reach = item["reach_mm"]
            note, value = "Flat underside in the air" + (f", {_mm(reach)} mm out" if reach else ""), round(lean, 1)
        found.append((item["area_mm2"], {"at": item["xyz"], "value": value, "note": note}))
    if not found:
        return _passed(f"It prints without support. The longest bridge is {_mm(longest)} mm." if longest
                       else "It prints without support.")
    found.sort(key=lambda one: -one[0])
    area = sum(size for size, _place in found)
    return _failed(f"{_count(len(found), 'underside needs', 'undersides need')} support, {area:.0f} mm² in all.",
                   [place for _size, place in found])


def room(mesh, printer: dict) -> dict:
    """Does it fit the printer, standing as it does? It may turn on the bed."""
    size, (width, depth, height) = mesh.extents, printer["size"]
    where = f"{printer['name']}, {width:g} x {depth:g} x {height:g} mm"
    said = " x ".join(_mm(v) for v in size)
    top = mesh.vertices[int(np.argmax(mesh.vertices[:, 2]))]
    if size[2] > height + 1e-6:
        return _failed(f"It is {_mm(size[2])} mm high and the printer reaches {height:g} mm ({where}).",
                       [{"at": top.tolist(), "value": round(float(size[2] - height), 3),
                         "note": f"{_mm(size[2] - height)} mm too high"}])
    from scipy.spatial import ConvexHull
    flat = mesh.vertices[:, :2]
    outline = flat[ConvexHull(flat).vertices]
    over = []
    for turn in (0.0, math.pi / 2, *_turns(outline)):
        c, s = math.cos(turn), math.sin(turn)
        turned = outline @ np.array([[c, s], [-s, c]])
        over.append(max(float(np.ptp(turned[:, 0])) - width, float(np.ptp(turned[:, 1])) - depth))
    if min(over) <= 1e-6:
        return _passed(f"It fits. The body is {said} mm; the printer is a {where}." if over[0] <= 1e-6 else
                       f"It fits when it is turned on the bed. The body is {said} mm; the printer is a {where}.")
    far = mesh.vertices[int(np.argmax(np.abs(flat - flat.mean(axis=0)).max(axis=1)))]
    return _failed(f"It is {said} mm and does not fit the bed of a {where}.",
                   [{"at": far.tolist(), "value": round(min(over), 3), "note": f"{_mm(min(over))} mm too wide"}])


def stand(mesh) -> dict:
    """Does it stand on the bed as it is turned now: on something wide enough, with its weight above it?"""
    from scipy.spatial import ConvexHull, QhullError
    corners = mesh.triangles
    low = float(mesh.bounds[0][2])
    down = (corners[:, :, 2] < low + 0.05).all(axis=1)
    touched = corners[down][:, :, :2].reshape(-1, 2)
    area = float(np.abs(mesh.area_faces[down] * mesh.face_normals[down][:, 2]).sum())
    under = mesh.vertices[int(np.argmin(mesh.vertices[:, 2]))]
    try:
        hull = ConvexHull(touched) if len(touched) > 2 else None
    except QhullError:                           # it touches along one line
        hull = None
    height = float(mesh.extents[2])
    if hull is None or area < STAND_MIN_MM2 * min(1.0, (height / 20) ** 2):
        return _failed("It stands on one point.", [{"at": under.tolist(), "value": round(area, 2), "note": f"Only {area:.1f} mm² on the bed"}])
    middle = mesh.center_mass[:2] if mesh.is_volume else mesh.bounds[:, :2].mean(axis=0)
    if (hull.equations[:, :2] @ middle + hull.equations[:, 2] > 0.01).any():
        return _failed("Its weight is beside what it stands on, so it tips over.", [{"at": [*middle.tolist(), low], "value": round(area, 2), "note": "Its weight is here"}])
    return _passed(f"It stands on {area:.0f} mm².")


def _turns(outline):
    """Every degree, and each edge of the outline laid along the bed."""
    steps = np.diff(np.vstack([outline, outline[:1]]), axis=0)
    along = np.arctan2(steps[:, 1], steps[:, 0])
    return [*np.radians(np.arange(1, 180)), *along[:360], *(along[:360] + math.pi / 2)]


def overhang_report(verts, tris, *, max_deg: float = OVERHANG_MAX_DEG, bed_exempt: float = BED_EXEMPT_MM) -> dict:
    """Overhang added up over single triangles, for the figures of the agents' report (dfm.py)."""
    verts, tris = np.asarray(verts, dtype=float), np.asarray(tris)
    if len(tris) == 0:
        return {"pass": True, "needsSupport": False, "worstOverhangDeg": 0.0, "overhangAreaMm2": 0.0,
                "overhangPct": 0.0, "unsupportedFacets": 0, "totalFacets": 0, "maxAngleDeg": max_deg,
                "bedExemptMm": bed_exempt}
    corners = verts[tris]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    areas, valid = 0.5 * lengths, lengths > 1e-12
    down = np.zeros(len(tris))
    down[valid] = normals[valid, 2] / lengths[valid]
    near_bed = corners[:, :, 2].mean(axis=1) - float(verts[:, 2].min()) <= bed_exempt
    unsupported = (down < -1e-6) & (np.abs(down) > math.sin(math.radians(max_deg))) & ~near_bed
    lean = np.degrees(np.arcsin(np.clip(np.abs(down), 0.0, 1.0)))
    total, over = float(areas.sum()), float(areas[unsupported].sum())
    return {
        "pass": not bool(unsupported.any()),
        "needsSupport": bool(unsupported.any()),
        "worstOverhangDeg": round(float(lean[unsupported].max()), 1) if unsupported.any() else 0.0,
        "overhangAreaMm2": round(over, 1),
        "overhangPct": round(100.0 * over / total, 2) if total else 0.0,
        "unsupportedFacets": int(unsupported.sum()),
        "totalFacets": int(len(tris)),
        "maxAngleDeg": max_deg,
        "bedExemptMm": bed_exempt,
    }


# -- with a slicer ------------------------------------------------------------

def sliced(mesh, printer: dict, slicer: dict) -> dict:
    """Slice the body in the middle of the printer's bed, and read from the G-code whether support was
    laid, where, and how much filament it takes."""
    width, depth, height = printer["size"]
    with tempfile.TemporaryDirectory(prefix="garycad-slice-") as folder:
        part, gcode = os.path.join(folder, "part.stl"), os.path.join(folder, "part.gcode")
        mesh.export(part)
        command = [*slicers.command(slicer, folder), "--export-gcode", part, "--output", gcode, "--center", f"{width / 2:g},{depth / 2:g}",
                   "--bed-shape", f"0x0,{width:g}x0,{width:g}x{depth:g},0x{depth:g}", "--max-print-height", f"{height:g}",
                   "--support-material", "--support-material-auto", "--support-material-threshold",
                   str(int(90 - OVERHANG_MAX_DEG)), "--nozzle-diameter", "0.4", "--filament-diameter", "1.75",
                   "--filament-density", "1.24", "--layer-height", "0.2", "--gcode-comments", "--skirts", "0"]
        try:
            run = subprocess.run(command, capture_output=True, text=True, timeout=SLICE_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return _unknown(f"The slicer did not finish in {SLICE_TIMEOUT_S} seconds.")
        except OSError as exc:
            return _unknown(f"The slicer did not start: {exc.strerror or exc}.")
        if run.returncode or not os.path.exists(gcode):
            said = [line.strip() for line in (run.stderr + "\n" + run.stdout).splitlines() if line.strip()]
            return _unknown(f"The slicer could not slice it: {said[-1][-300:] if said else 'it gave no reason'}")
        with open(gcode, encoding="utf-8", errors="replace") as f:
            read = _read_gcode(f)
    # Its time is left out: without the maker's own profile the slicer assumes a much slower printer.
    cost = f" It takes about {read['grams']:.0f} g of PLA." if read["grams"] else ""
    if not read["support"]:
        return _passed(f"The slicer lays no support.{cost}")
    # From the bed to the mesh: the slicer put the middle of the part in the middle of the bed.
    low, high = mesh.bounds
    x, y, z = read["highest"]
    at = [x - width / 2 + (low[0] + high[0]) / 2, y - depth / 2 + (low[1] + high[1]) / 2, z + low[2]]
    return _failed(f"The slicer lays support on {_count(read['support'], 'layer', 'layers')}.{cost}",
                   [{"at": [float(v) for v in at], "value": read["support"], "note": "Support reaches up to here"}])


def _read_gcode(lines) -> dict:
    """Layers with support, the highest point support reaches, and the weight."""
    layers, highest, kind = set(), None, ""
    x = y = z = 0.0
    grams = None
    for line in lines:
        if line.startswith(";TYPE:"):
            kind = line[6:].strip()
        elif line.startswith("; filament used [g]"):
            grams = float(line.split("=")[1].split(",")[0])
        elif line.startswith(("G0 ", "G1 ")):
            words = {word[0]: word[1:] for word in line.split(";")[0].split()[1:] if len(word) > 1}
            x, y, z = (float(words.get(axis, now)) for axis, now in (("X", x), ("Y", y), ("Z", z)))
            if kind.startswith("Support") and "E" in words and ("X" in words or "Y" in words):
                layers.add(round(z, 3))
                if highest is None or z > highest[2]:
                    highest = (x, y, z)
    return {"support": len(layers), "highest": highest, "grams": grams}


# -- words --------------------------------------------------------------------

def _mm(value) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") if value is not None else "?"


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _passed(summary: str) -> dict:
    return {"verdict": "pass", "summary": summary, "places": []}


def _failed(summary: str, places: list[dict]) -> dict:
    return {"verdict": "fail", "summary": summary, "places": places[:PLACES_MAX]}


def _unknown(summary: str) -> dict:
    return {"verdict": "unknown", "summary": summary, "places": []}
