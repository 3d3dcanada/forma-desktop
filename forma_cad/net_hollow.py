"""Hollow a body of triangles out: the outside keeps every triangle, and the inside gets a surface of its own that is
everywhere `wall` mm away from it.

The distance to the outside is measured on a grid, exactly where the new surface will run, and the surface is taken from it
by marching tetrahedra, which always closes."""
from __future__ import annotations

import itertools
import math

import numpy as np

from . import net, stop
from .errors import InputError
from .net import Net

CELLS_MAX = 5_000_000
EXACT_MM = 0.02               # how much too near a sampled surface may read
CRUMB = 0.005                 # a hollow smaller than this part of the largest is left full: nothing could run out of it


def hollow(body: Net, wall: float, *, drain: float = 0, opened: dict | None = None) -> Net:
    """`opened` is a flat side of net.flats that is left out. `drain` is the width of a hole down out of every hollow."""
    from .split import frame
    made = net.solid(body)
    turn = frame(opened["normal"]) if opened else np.eye(3)
    low, high = (corner @ np.eye(3) for corner in ((body.points @ turn).min(axis=0), (body.points @ turn).max(axis=0)))
    step = max(wall / 3, float(np.prod(high - low + 2 * wall) / CELLS_MAX) ** (1 / 3))
    start = low - step * np.array([1.5123, 1.4871, 1.5037])          # so that no line of the grid runs along an edge
    count = np.ceil((high - start) / step).astype(int) + 3
    inside = _inside(body.points @ turn, body.triangles, start, step, count)
    stop.check()
    top = high[2]
    if opened:                                                      # the inside goes on, out through the open side
        level = int((top - start[2]) / step)
        inside[:, :, level + 1:] = _under(body, opened, turn, start, step, count) & inside[:, :, level - 1:level]
    field = _depth(body, inside, turn, start, step, wall, opened) - wall
    if field.max() <= 0:
        raise InputError(f"walls of {wall:g} mm leave no room inside: its thickest place is {2 * (field.max() + wall):.1f} mm",
                         hint="Take a thinner wall.")
    field[[0, -1]] = field[:, [0, -1]] = field[:, :, [0, -1]] = -step
    points, triangles = _surface(field)
    room = net._manifold((points * step + start) @ turn.T, triangles)
    pieces = sorted(room.decompose(), key=lambda piece: -piece.volume())
    # A hollow smaller than a ball as wide as its hole stays full: the hole would only cut its walls thin.
    least = max(CRUMB * pieces[0].volume(), 0 if opened else math.pi / 6 * drain ** 3)
    pieces = [piece.simplify(0.02) for piece in pieces if piece.volume() > least]
    if not pieces:
        raise InputError(f"walls of {wall:g} mm leave too little room inside for a drain hole of {drain:g} mm", hint="Take a thinner wall or a smaller hole.")
    for piece in pieces:
        stop.check()
        made -= piece
    for piece in pieces if drain and not opened else []:
        made -= _drain(piece, field, start, step, float(low[2]), drain)
    return net.of(made)


def _inside(points, triangles, start, step, count) -> np.ndarray:
    """Which places of the grid are in the material: straight lines up, and what they go in and out through."""
    corners = (points[triangles] - start) / step
    flat, up = corners[..., :2], corners[..., 2]
    a, b, c = flat[:, 0], flat[:, 1], flat[:, 2]
    twice = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    first, last = np.ceil(flat.min(axis=1)).astype(int), np.floor(flat.max(axis=1)).astype(int)
    wide = np.maximum(last - first + 1, 0)
    some = np.flatnonzero((wide.prod(axis=1) > 0) & (np.abs(twice) > 1e-14))
    turns = np.zeros(count, "i4")
    size = wide[some].prod(axis=1)
    for part in np.array_split(np.arange(len(some)), max(1, int(size.sum() // 4_000_000) + 1)):
        mine, many = some[part], size[part]
        which = np.repeat(mine, many)
        number = np.arange(len(which)) - np.repeat(np.cumsum(many) - many, many)
        x = first[which, 0] + number // wide[which, 1]
        y = first[which, 1] + number % wide[which, 1]
        at, area = np.column_stack([x, y]).astype("f8"), twice[which]
        def side(p, q):
            return ((q[which, 0] - p[which, 0]) * (at[:, 1] - p[which, 1]) - (q[which, 1] - p[which, 1]) * (at[:, 0] - p[which, 0])) / area
        wa, wb = side(b, c), side(c, a)
        wc = 1 - wa - wb
        hit = (wa >= 0) & (wb >= 0) & (wc >= 0)
        height = (wa * up[which, 0] + wb * up[which, 1] + wc * up[which, 2])[hit]
        np.add.at(turns, (x[hit], y[hit], np.clip(np.ceil(height).astype(int), 0, count[2] - 1)), np.where(area[hit] > 0, -1, 1))
    return np.cumsum(turns, axis=2) > 0


def _under(body, opened, turn, start, step, count) -> np.ndarray:
    """The columns of the grid that come out through the open side."""
    low, high = ((np.asarray(opened[end]) if end in opened else 0) for end in ("low", "high"))
    corners = np.array(list(itertools.product(*zip(low, high)))) @ turn
    x, y = (start[k] + step * np.arange(count[k]) for k in (0, 1))
    return ((x >= corners[:, 0].min())[:, None] & (x <= corners[:, 0].max())[:, None]
            & (y >= corners[:, 1].min()) & (y <= corners[:, 1].max()))[:, :, None]


def _depth(body, inside, turn, start, step, wall, opened) -> np.ndarray:
    """How deep each place lies under the surface: exact near `wall`, and near enough elsewhere."""
    from scipy.ndimage import distance_transform_edt
    from scipy.spatial import cKDTree
    deep = distance_transform_edt(inside).astype("f4") * step
    # The middle of a place outside is up to 1.7 steps beyond the surface, so what reads less than `wall` is less.
    close = inside & (deep > wall - step) & (deep < wall + 2 * step)
    fine = _spread(body.points, body.triangles, math.sqrt(8 * wall * EXACT_MM))
    if opened:
        off = np.abs((fine - opened["center"]) @ opened["normal"]) < 1e-4 * max(body.longest, 1)
        fine = fine[~(off & (fine >= opened["low"] - 1e-3).all(axis=1) & (fine <= opened["high"] + 1e-3).all(axis=1))]
    spots = (np.argwhere(close) * step + start) @ turn.T
    stop.check()
    deep = np.where(deep > wall, deep, np.minimum(deep, wall - 0.01 * step))
    deep[close] = cKDTree(fine, balanced_tree=False, compact_nodes=False).query(spots, workers=2)[0]
    deep[~inside] = -step / 2
    return deep


def _spread(points, t, length: float) -> np.ndarray:
    """The corners of a closed net and places between them, so that none on its surface is far from one."""
    a, b = net._sides(t)
    one, two = points[a[a < b]], points[b[a < b]]               # every side once
    many = np.ceil(np.linalg.norm(two - one, axis=1) / length).astype(int)
    which = np.repeat(np.arange(len(many)), np.maximum(many - 1, 0))
    part = (np.arange(len(which)) - np.searchsorted(which, which) + 1) / many[which]
    out = [points, one[which] + (two[which] - one[which]) * part[:, None]]
    corners = points[t]
    many = np.ceil(np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2).max(axis=1) / length).astype(int)
    for count in np.unique(many[many > 2]):
        i, j = np.nonzero(np.add.outer(np.arange(count), np.arange(count)) < count)
        i, j = i[(i > 0) & (j > 0)], j[(i > 0) & (j > 0)]
        shares = np.column_stack([i, j, count - i - j]) / count
        out.append(np.einsum("ij,njk->nik", shares, corners[many == count]).reshape(-1, 3))
    return np.concatenate(out)


# -- the surface ----------------------------------------------------------------

def _cases() -> tuple[np.ndarray, list]:
    """The six tetrahedra of a cube, and for every way their corners can lie in or out the triangles between."""
    tetrahedra = []
    for order in itertools.permutations(range(3)):
        steps = [0]
        for axis in order:
            steps.append(steps[-1] | 1 << axis)
        spots = np.array([[corner >> axis & 1 for axis in range(3)] for corner in steps])
        tetrahedra.append(steps if np.linalg.det(spots[1:] - spots[0]) > 0 else [steps[0], steps[2], steps[1], steps[3]])

    def even(order) -> bool:
        return sum(order[i] > order[j] for i in range(4) for j in range(i + 1, 4)) % 2 == 0
    cases = []
    for mask in range(16):
        into = [i for i in range(4) if mask >> i & 1]
        out = [i for i in range(4) if i not in into]
        if len(into) == 1 or len(out) == 1:
            order = into + out if len(into) == 1 else out + into
            a, b, c, d = order
            three = [((a, b), (a, c), (a, d))]
            cases.append([t if even(order) == (len(into) == 1) else t[::-1] for t in three])
        elif len(into) == 2:
            a, b, c, d = into + out
            two = [((a, c), (a, d), (b, d)), ((a, c), (b, d), (b, c))]
            cases.append([t if even((a, b, c, d)) else t[::-1] for t in two])
        else:
            cases.append([])
    return np.array(tetrahedra), cases


_TETRAHEDRA, _CASES = _cases()


def _surface(field) -> tuple[np.ndarray, np.ndarray]:
    """(points in steps of the grid, triangles) of the surface where the field goes through 0, looking out of what is above it."""
    shape = np.array(field.shape)
    into = field > 0
    alike = np.zeros(shape - 1, "i1")
    corner = [np.array([n >> axis & 1 for axis in range(3)]) for n in range(8)]
    for x, y, z in corner:
        alike += into[x:shape[0] - 1 + x, y:shape[1] - 1 + y, z:shape[2] - 1 + z]
    cubes = np.argwhere((alike > 0) & (alike < 8))
    stride = np.array([shape[1] * shape[2], shape[2], 1])
    nodes = cubes @ stride
    shift = np.array([one @ stride for one in corner])
    into, values, total = into.reshape(-1), field.reshape(-1).astype("f8"), int(np.prod(shape))
    ends = []
    for tetrahedron in _TETRAHEDRA:
        four = nodes[:, None] + shift[tetrahedron]
        mask = into[four] @ np.array([1, 2, 4, 8])
        for case, triangles in enumerate(_CASES):
            mine = four[mask == case] if triangles else four[:0]
            ends += [np.stack([mine[:, list(edge)] for edge in triangle], axis=1) for triangle in triangles]
    pairs = np.sort(np.concatenate(ends).reshape(-1, 2), axis=1)
    first, where = net._alike(pairs[:, 0].astype("i8") * total + pairs[:, 1])
    one, two = pairs[first].T
    part = np.clip(values[one] / (values[one] - values[two]), 0.02, 0.98)[:, None]
    places = [np.column_stack(np.unravel_index(end, shape)).astype("f8") for end in (one, two)]
    return places[0] + (places[1] - places[0]) * part, where.reshape(-1, 3)


def _drain(room, field, start, step, bottom: float, width: float):
    """A round hole from below into this hollow, where it lies low and is wide."""
    import manifold3d as m3
    from scipy.ndimage import distance_transform_edt
    box = room.bounding_box()
    low = max(int((box[2] - start[2]) / step), 0)
    mine = np.zeros(field.shape, bool)
    a, b = (np.clip(((np.array(box[k:k + 3]) - start) / step).astype(int) + (0 if k == 0 else 2), 0, field.shape) for k in (0, 3))
    mine[a[0]:b[0], a[1]:b[1], a[2]:b[2]] = field[a[0]:b[0], a[1]:b[1], a[2]:b[2]] > 0
    for reach in (1, 2, 4, 8, 16, field.shape[2]):
        over = mine[:, :, low:low + reach + 1].any(axis=2)
        wide = distance_transform_edt(over)
        if wide.max() * step >= width / 2 or reach == field.shape[2]:
            break
    i, j = np.unravel_index(wide.argmax(), wide.shape)
    level = start[2] + step * (int(np.flatnonzero(mine[i, j])[0]) + 1)
    pipe = m3.Manifold.cylinder(level - bottom + 1, width / 2, width / 2, 48)
    return pipe.translate((float(start[0] + i * step), float(start[1] + j * step), bottom - 1))
