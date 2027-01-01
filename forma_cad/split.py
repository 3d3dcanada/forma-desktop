"""A part in pieces that fit the printer: where the cuts go, and where loose pins line the pieces up again.

A pin is printed by itself, lying down, so it is stronger than a peg that stands on a cut face. Both pieces get the same
hole."""
from __future__ import annotations

import math

import numpy as np

from . import net, ops
from .catalogue import check_keys, is_number, vector
from .errors import InputError
from .follow import _extent
from .net import Net
from .printers import CLEARANCE_MM

MOST = 20                 # pieces in one go
NEAR_MM = 0.2             # a cut this close to an end takes off nothing that anybody means
WALL_MM = 1.2             # what stays around a hole: three lines of a usual nozzle
GAP_MM = 0.4              # so much shorter than its two holes is a pin, and nothing keeps the pieces apart
EDGE_MM = 0.02            # how far the outline of a scan may be off: it has a sixth of the edges then
GRID = 41
TRIES = 24


def frame(normal) -> np.ndarray:
    """Three columns: two ways in the cut, and the way through it."""
    way = np.array(normal, "f8") / np.linalg.norm(normal)
    side = np.cross([0, 0, 1] if abs(way[2]) < 0.9 else [0, 1, 0], way)
    side /= np.linalg.norm(side)
    return np.array([side, np.cross(way, side), way]).T


def levels(shape, args: dict) -> tuple[np.ndarray, list[float]]:
    """(the frame, how far along its way each cut lies), from what a body.split was given."""
    normal = vector(args.get("normal"), "normal") if args.get("normal") is not None else None
    if normal is None or not any(normal):
        raise InputError("body.split needs normal: the way through the cut, such as [0, 0, 1]")
    at, pieces, turn = args.get("at"), args.get("pieces"), frame(normal)
    if at is not None and pieces is not None:
        raise InputError("body.split was given both at and pieces", hint="Give at for places of your own, or pieces for equal ones.")
    if isinstance(shape, Net):
        along = shape.points @ turn[:, 2]
        low, high = float(along.min()), float(along.max())
    else:
        low, high = (float(corner[2]) for corner in _extent(shape, turn, np.zeros(3)))
    if at is None:
        count = 2 if pieces is None else pieces
        if not is_number(count) or count != int(count) or not 2 <= count <= MOST:
            raise InputError(f"pieces must be a whole number from 2 to {MOST}, not {count!r}")
        return turn, [low + (high - low) * n / int(count) for n in range(1, int(count))]
    if not isinstance(at, (list, tuple)) or not at or len(at) >= MOST or not all(map(is_number, at)):
        raise InputError(f"at must be a list of 1 to {MOST - 1} distances in mm, not {at!r}")
    at = sorted(map(float, at))
    ends = [low, *at, high]
    if any(after - before < NEAR_MM for before, after in zip(ends, ends[1:])):
        raise InputError(f"a cut must go through the part, and that goes from {low:.4g} to {high:.4g} mm this way" if len(at) == 1 else
                         f"the cuts must lie between {low:.4g} and {high:.4g} mm, apart from each other")
    return turn, at


# For {"pegs": true}, the thickest first: 5 mm pegs in 5.3 mm holes, 8.5 mm deep. Where they do not fit 3 mm ones do.
PEGS = [{"diameter": 5.0, "gap": 0.15, "depth": 8.5}, {"diameter": 3.0, "gap": 0.15, "depth": 8.5}, {"diameter": 3.0, "gap": 0.15, "depth": 5.0}]


def pin_sizes(given) -> list[dict]:
    """[{diameter, depth, gap}] to try, one after the other, with GaryCAD's own where nothing was said. Empty for no pins."""
    if given is None or given is False:
        return []
    if given == {"pegs": True}:
        return PEGS
    if not isinstance(given, dict):
        raise InputError(f"pins must be an object such as {{\"diameter\": 4}}, not {given!r}")
    check_keys(given, ("diameter", "depth", "gap"), "pins")
    sizes = {"diameter": 4.0, "gap": CLEARANCE_MM, **{key: value for key, value in given.items() if value is not None}}
    for key, low, high in (("diameter", 1, 50), ("depth", 1, 200), ("gap", 0, 2)):
        if key in sizes and (not is_number(sizes[key]) or not low <= sizes[key] <= high):
            raise InputError(f"pins {key} must be {low} to {high} mm, not {sizes[key]!r}")
    return [sizes]


def cut(shape, turn, at: list[float]) -> list:
    """The pieces, from the lowest up."""
    way, pieces, rest = turn[:, 2], [], shape
    for level in at:
        if isinstance(rest, Net):
            upper, lower = (None if side.is_empty() else net.of(side) for side in net.solid(rest).split_by_plane(way.tolist(), level))
        else:
            upper, lower = ops.split_by_plane(rest, way * level, way)
        if upper is None or lower is None:
            raise InputError("there is nothing of the part on one side of a cut", hint="Move the cut.")
        pieces.append(lower)
        rest = upper
    return [*pieces, rest]


def lined_up(pieces: list, shape, turn, at: list[float], number: int, tries: list[dict]) -> tuple[list, float, dict | None]:
    """The first of the sizes that finds room for two pins on this cut, or else for one: (where, how deep, which)."""
    best: tuple = ([], 0.0, None)
    for sizes in tries:
        found, depth = pins(pieces, shape, turn, at, number, sizes)
        if len(found) > len(best[0]):
            best = found, depth, sizes
        if len(found) == 2:
            break
    return best


def pins(pieces: list, shape, turn, at: list[float], number: int, sizes: dict) -> tuple[list, float]:
    """(where pins go on this cut, how deep their holes are): two as far apart as the cut allows, or one, or none. There
    is material all around and behind each hole."""
    radius, level = sizes["diameter"] / 2 + sizes["gap"], at[number]
    # A piece between two cuts has holes from both sides.
    room = min([math.inf, *((abs(at[beside] - level) - WALL_MM) / 2 for beside in (number - 1, number + 1) if 0 <= beside < len(at))])
    best: tuple[list, float] = [], 0.0
    for depth in [sizes["depth"]] if "depth" in sizes else [sizes["diameter"] * times for times in (2, 1.5, 1)]:
        if depth > room:
            continue
        spots, clear = _inside([_outline(shape, turn, level + way * deep) for way in (-1, 1) for deep in (0.01, depth / 2, depth + WALL_MM)], radius + WALL_MM)
        found = _two(spots, clear, radius, lambda spot: all(
            _room(piece, turn, spot, level, way, radius, depth) for piece, way in ((pieces[number], -1), (pieces[number + 1], 1))))
        if len(found) > len(best[0]):
            best = [turn @ [*spot, level] for spot in found], depth
        if len(found) == 2:
            break
    return best


def _outline(shape, turn, level: float) -> np.ndarray:
    """What a plane cuts out of the part, as the straight lines around it: (n, 2 ends, 2)."""
    if isinstance(shape, Net):
        rings = net.solid(shape).transform(np.column_stack([turn.T, np.zeros(3)])).slice(level + 1e-7).simplify(EDGE_MM).to_polygons()
        return np.concatenate([np.stack([ring, np.roll(ring, -1, axis=0)], axis=1) for ring in rings]) if rings else np.zeros((0, 2, 2))
    from build123d import Edge, GeomType
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer

    from .occt import as_edge
    section = BRepAlgoAPI_Section(shape, gp_Pln(gp_Pnt(*map(float, turn[:, 2] * level)), gp_Dir(*map(float, turn[:, 2]))))
    found, lines = TopExp_Explorer(section.Shape(), TopAbs_ShapeEnum.TopAbs_EDGE), []
    while found.More():
        edge = Edge(as_edge(found.Current()))
        places = np.linspace(0, 1, 2 if edge.geom_type == GeomType.LINE else 25)
        points = np.array([[*edge.position_at(place)] for place in places]) @ turn[:, :2]
        lines += zip(points[:-1], points[1:])
        found.Next()
    return np.array(lines).reshape(-1, 2, 2)


def _inside(outlines: list[np.ndarray], need: float) -> tuple[np.ndarray, np.ndarray]:
    """(places that lie inside of every one of the outlines, at least `need` from its edges; how far from them each is)."""
    if not all(map(len, outlines)):
        return np.zeros((0, 2)), np.zeros(0)
    low, high = (pick([end((0, 1)) for end in ends], axis=0) for pick, ends in ((np.max, [one.min for one in outlines]), (np.min, [one.max for one in outlines])))
    spots = np.stack(np.meshgrid(*(np.linspace(a, b, GRID) for a, b in zip(low, high))), -1).reshape(-1, 2)
    for _ in range(3):              # a place too close to an edge goes away from it: a thin wall lies between two rows of the grid
        inside, clear, away = _clear(outlines, spots)
        close = inside & (clear < need)
        spots[close] += away[close] * (need + 0.01 - clear[close])[:, None]
    inside, clear, _ = _clear(outlines, spots)
    good = inside & (clear >= need)
    return spots[good], clear[good]


def _clear(outlines: list[np.ndarray], spots: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(is it inside of all outlines, how far from the nearest edge, the way from there) for each place. One that is
    outside of an outline is not measured against the next."""
    everywhere, all_clear, all_away = np.arange(len(spots)), np.zeros(len(spots)), np.zeros((len(spots), 2))
    inside, clear, away = np.zeros(len(spots), bool), np.full(len(spots), np.inf), np.zeros((len(spots), 2))
    for outline in outlines:
        crossed = np.zeros(len(spots), int)
        for some in range(0, len(outline), 256):          # a scanned part has many edges
            a, d = outline[some:some + 256, 0], outline[some:some + 256, 1] - outline[some:some + 256, 0]
            off = spots[:, None] - a
            part = np.clip((off * d).sum(-1) / np.maximum((d * d).sum(-1), 1e-12), 0, 1)
            gap = off - part[..., None] * d
            far = np.linalg.norm(gap, axis=-1)
            nearest = far.argmin(1)
            far, gap = far[range(len(spots)), nearest], gap[range(len(spots)), nearest]
            nearer = far < clear
            clear[nearer], away[nearer] = far[nearer], gap[nearer] / np.maximum(far[nearer], 1e-12)[:, None]
            up = (a[:, 1] > spots[:, None, 1]) != (a[:, 1] + d[:, 1] > spots[:, None, 1])
            with np.errstate(divide="ignore", invalid="ignore"):
                crossed += (up & (off[..., 0] < off[..., 1] * d[:, 0] / d[:, 1])).sum(1)
        still = crossed % 2 == 1
        everywhere, spots, clear, away = everywhere[still], spots[still], clear[still], away[still]
    inside[everywhere], all_clear[everywhere], all_away[everywhere] = True, clear, away
    return inside, all_clear, all_away


def _two(spots: np.ndarray, clear: np.ndarray, radius: float, fits) -> list:
    """Two of the places that fit, far from each other and well away from the edges. One, when there is no second."""
    kept = np.minimum(clear, 2 * (radius + WALL_MM))
    known: dict = {}
    left = np.ones(len(spots), bool)
    for _ in range(TRIES):
        here = np.flatnonzero(left)
        if not len(here):
            break
        apart = np.linalg.norm(spots[here][:, None] - spots[here][None], axis=-1)
        worth = apart + kept[here][:, None] + kept[here][None]
        worth[apart < 6 * radius] = -1
        a, b = np.unravel_index(worth.argmax(), worth.shape)
        pair = [here[a], here[b]] if worth[a, b] > 0 else [here[clear[here].argmax()]]
        bad = []
        for one in pair:
            if one not in known:
                known[one] = fits(spots[one])
            if not known[one]:
                bad.append(one)
        if not bad:
            return [spots[one] for one in sorted(pair, key=lambda one: tuple(spots[one]))]
        for one in bad:
            left &= np.linalg.norm(spots - spots[one], axis=1) > radius / 2
    return [spots[one] for one, good in known.items() if good][:1]


def _room(piece, turn, spot, level: float, way: int, radius: float, depth: float) -> bool:
    """Is there material all around a hole and behind it."""
    if isinstance(piece, Net):
        import manifold3d as m3
        around, long = radius + 0.75 * WALL_MM, depth + WALL_MM - 0.02
        turned = np.column_stack([turn[:, 0], turn[:, 1] * way, turn[:, 2] * way, turn @ [*spot, level + 0.02 * way]])
        plug = m3.Manifold.cylinder(long, around, circular_segments=48).transform(turned)
        return (net.solid(piece) ^ plug).volume() > (1 - 1e-4) * plug.volume()
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    around, long = radius + 0.75 * WALL_MM, depth + WALL_MM - 0.02
    start = turn @ [*spot, level + 0.02 * way]
    plug = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*map(float, start)), gp_Dir(*map(float, turn[:, 2] * way))), around, long).Shape()
    try:
        inside = ops.volume(ops._exact("common", [piece], [plug]))
    except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
        return False
    return inside > (1 - 1e-4) * math.pi * around ** 2 * long


def turn_to(way) -> dict:
    """The turn of a step whose Z goes this way, in degrees about X, Y and Z."""
    x, y, z = (float(part) for part in way)
    return {"x": 0.0, "y": round(math.degrees(math.acos(max(-1.0, min(1.0, z)))), 9), "z": round(math.degrees(math.atan2(y, x)), 9) + 0.0
            if math.hypot(x, y) > 1e-9 else 0.0}
