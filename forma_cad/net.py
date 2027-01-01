"""A body that is triangles: a figure, a scan, a file somebody else made. Every triangle is kept.

    net, note = net.mended(points, triangles)      # what a file holds, closed where that is honest
    net.describe(net), net.drawn(net, "fine")      # its entry in the document, and what the screen gets

The work on it is done by Manifold (net_steps.py). An open net can be looked at, measured by its box and made lighter; it
has no inside, so nothing can be cut from it."""
from __future__ import annotations

import io
import math
import threading
from collections import OrderedDict

import numpy as np

from .errors import InputError, OpError

WORK_MAX = 2_000_000          # triangles of one file. A heavier one comes in as a copy with LIGHT
LIGHT = 1_000_000
SCREEN_MAX = 500_000          # triangles the screen gets at most. The work is always done on all of them
DRAFT_MAX = 100_000
FLATS_MAX = 60                # flat sides that can be picked, the largest first
SOLIDS_MAX = 3_000_000        # triangles held ready in Manifold, all bodies together: 250 bytes each
SMALL_HOLE = 0.25             # of the longest side: an opening up to this is closed, and so is any that is flat
HOLES_MAX = 5000
PIECES_MAX = 50               # of one file that become bodies of their own
CRUMB = 0.02                  # of the longest side: a piece smaller than this is no part
CROSS_AT = 24                 # heights at which it is looked whether the shape runs through itself
CROSS_PART = 2e-3
SHARP_DEG = 40
CLEAR_MM = 0.002              # how far two surfaces that touch are drawn apart in a file


ENDING = ".npz"               # of the file that holds one


class Net:
    """points (n, 3) in mm, triangles (m, 3) seen from outside turning left, and whether they close."""

    def __init__(self, points, triangles, closed: bool):
        self.points, self.triangles, self.closed = np.asarray(points, "f8"), np.asarray(triangles, "i4"), closed

    @property
    def weight(self) -> int:
        return len(self.triangles)

    @property
    def box(self) -> tuple[np.ndarray, np.ndarray]:
        return self.points.min(axis=0), self.points.max(axis=0)

    @property
    def longest(self) -> float:
        low, high = self.box
        return float((high - low).max())


class Budget(OrderedDict):
    """The things used last: `count` at most, as many as have `most` triangles together, and always the last one."""

    def __init__(self, most: int, count: int):
        super().__init__()
        self.most, self.count, self.lock = most, count, threading.RLock()

    def take(self, key):
        with self.lock:
            if key not in self:
                return None
            self.move_to_end(key)
            return self[key][0]

    def put(self, key, value, weight: int) -> None:
        with self.lock:
            self[key] = value, weight
            self.move_to_end(key)
            while len(self) > self.count or len(self) > 1 and sum(one[1] for one in self.values()) > self.most:
                self.popitem(last=False)


_solids = Budget(SOLIDS_MAX, 6)


def solid(net: Net):
    """The net in Manifold."""
    import manifold3d as m3
    found = _solids.take(net)
    if found is None:
        if not net.closed:
            raise InputError("this shape has openings, so it has no inside to work on",
                             hint="Press Fix to close them. Until then it can be looked at, sized and turned.")
        found = _manifold(net.points, net.triangles)
        if found.status() != m3.Error.NoError or found.is_empty():
            raise OpError("the triangles of this shape do not close", hint="Press Fix, or export it again as a solid.")
        _solids.put(net, found, net.weight)
    return found


def _manifold(points, triangles):
    import manifold3d as m3
    return m3.Manifold(m3.Mesh64(np.array(points, "f8", order="C"), np.array(triangles, "u8", order="C")))


def of(found) -> Net:
    """What Manifold made, as a net."""
    if found.is_empty():
        raise OpError("nothing would be left of it", hint="Move or resize what you cut away, so that a part of it remains.")
    laid = found.to_mesh64()
    made = Net(np.asarray(laid.vert_properties)[:, :3], np.asarray(laid.tri_verts), True)
    _solids.put(made, found, made.weight)
    return made


# -- on disk ------------------------------------------------------------------

def packed(net: Net) -> bytes:
    """The same net is the same bytes. Corners that came as 32-bit numbers go back as such."""
    short, out = net.points.astype("f4"), io.BytesIO()
    np.savez(out, points=short if np.array_equal(short, net.points) else net.points, triangles=net.triangles, closed=np.array(net.closed))
    return out.getvalue()


def unpacked(data: bytes) -> Net:
    try:
        with np.load(io.BytesIO(data), allow_pickle=False) as held:
            return Net(held["points"], held["triangles"], bool(held["closed"]))
    except (OSError, ValueError, KeyError) as exc:
        raise InputError("the file of this shape is damaged", hint="Bring the shape in again.") from exc


# -- what a file holds ----------------------------------------------------------

def welded(points, triangles) -> tuple[np.ndarray, np.ndarray]:
    """One corner where several have the very same place, in the order they come. An STL gives every triangle its own."""
    spots = np.ascontiguousarray(points, "f8") + 0.0            # -0.0 is 0.0
    bits = spots.view("u8").reshape(-1, 3)
    bits = bits ^ (bits >> np.uint64(32))                       # a number that came in 32 bits has nothing in its lower half
    with np.errstate(over="ignore"):
        mark = (bits[:, 0] * np.uint64(0x9E3779B97F4A7C15)) ^ (bits[:, 1] * np.uint64(0xC2B2AE3D27D4EB4F)) + (bits[:, 2] * np.uint64(0x165667B19E3779F9))
        mark ^= mark >> np.uint64(29)
    first, where = _alike(mark)
    if not np.array_equal(spots[first][where], spots):         # two places with one mark: as good as never
        _, first, where = np.unique(spots, axis=0, return_index=True, return_inverse=True)
    order = np.argsort(first)
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    return spots[first[order]], rank[where.reshape(-1)][triangles]


def _alike(marks) -> tuple[np.ndarray, np.ndarray]:
    """np.unique's first places and inverse, in a third of its time."""
    order = np.argsort(marks)
    in_order = marks[order]
    new = np.r_[True, in_order[1:] != in_order[:-1]]
    where = np.empty(len(marks), "i8")
    where[order] = np.cumsum(new) - 1
    return np.minimum.reduceat(order, np.flatnonzero(new)), where


def _real(t: np.ndarray) -> np.ndarray:
    """Without the triangles that have a corner twice."""
    return t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]


def _once(t: np.ndarray, count: int) -> np.ndarray:
    """Without the triangles that are there already: the same three corners, turning the same way. A shape that a file
    holds twice weighs twice as much, and nothing shows it."""
    t = t.astype("i8")
    first = t.argmin(axis=1)
    a, b, c = (t[np.arange(len(t)), (first + k) % 3] for k in range(3))
    side = a * count + b
    order = np.argsort(side)
    same = side[order][1:] == side[order][:-1]
    if not same.any():
        return t
    some = np.sort(order[np.r_[same, False] | np.r_[False, same]])
    _, kept = np.unique(np.stack([side[some], c[some]]), axis=1, return_index=True)
    keep = np.ones(len(t), bool)
    keep[some] = False
    keep[some[kept]] = True
    return t[keep]


def _sides(t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return t.reshape(-1), t[:, [1, 2, 0]].reshape(-1)


def _unmatched(t: np.ndarray, count: int) -> np.ndarray:
    """The sides (number of the triangle x 3 + which) that no other triangle runs along the other way."""
    a, b = _sides(t.astype("i8"))
    there, back = a * count + b, b * count + a
    if np.array_equal(np.sort(there), np.sort(back)):
        return np.empty(0, "i8")
    order = np.argsort(there, kind="stable")
    sorted_there = there[order]
    # The n-th side one way goes with the n-th the other way: four triangles may meet at one edge.
    turn = np.arange(len(there)) - np.searchsorted(sorted_there, sorted_there)
    left, right = np.searchsorted(sorted_there, back[order]), np.searchsorted(sorted_there, back[order], "right")
    return np.sort(order[turn >= right - left])


def _parts(t: np.ndarray, count: int) -> tuple[int, np.ndarray]:
    """(how many pieces that touch no other, the piece of each triangle)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    links = np.concatenate([t[:, [0, 1]], t[:, [1, 2]]])
    _, label = connected_components(coo_matrix((np.ones(len(links), "i1"), links.T), shape=(count, count)), directed=False)
    _, owner = np.unique(label[t[:, 0]], return_inverse=True)
    return int(owner.max()) + 1 if len(owner) else 0, owner


def _volumes(points, t) -> np.ndarray:
    """What each triangle adds to the volume."""
    a, b, c = (points[t[:, k]] - points.mean(axis=0) for k in range(3))
    return np.einsum("ij,ij->i", a, np.cross(b, c)) / 6


def _across(points, t) -> np.ndarray:
    return np.cross(points[t[:, 1]] - points[t[:, 0]], points[t[:, 2]] - points[t[:, 0]])


def mended(points, triangles, force: bool = False) -> tuple[Net, str | None]:
    """The net of a file, and in one line what had to be done to it. A sound one keeps every triangle as it was. What
    cannot be closed honestly stays open; `force` closes that too."""
    if not len(triangles):
        raise InputError("the file has no shape in it", hint="Export it again as a solid part.")
    points, t = welded(points, triangles)
    t, done = _real(t), []
    if not len(t):
        raise InputError("the file has no shape in it", hint="Export it again as a solid part.")
    single = _once(t, len(points))
    if len(single) < len(t):
        done.append(f"took out {_many(len(t) - len(single), 'triangle')} that {'was' if len(t) - len(single) == 1 else 'were'} there twice")
        t = single
    if len(_unmatched(t, len(points))):
        points, t, more = _closed(points, t, force)
        done += more
        if len(_unmatched(t, len(points))):
            return Net(*_tidy(points, t), False), "It has openings that could not be closed without guessing, so it can only be looked at. Fix closes them anyway"
    t, turned = _outward(points, t)
    if turned:
        done.append("turned it right side out")
    net = Net(*_tidy(points, t), True)
    try:
        solid(net)
    except OpError:
        net.closed = False
        return net, "Its triangles do not fit together, so it can only be looked at"
    if abs(float(_volumes(net.points, net.triangles).sum())) < 1e-9 * max(net.longest, 1e-9) ** 3:
        net.closed = False
        return net, "It is a surface without any thickness, so it can only be looked at"
    words = ", ".join(done)
    return net, words[:1].upper() + words[1:] or None


def clear(net: Net) -> Net:
    """For a file: where two surfaces of a closed net touch along an edge, each is drawn back into itself by CLEAR_MM.
    An STL knows places only, so four triangles at one edge read back as a shape that does not close."""
    if not net.closed or not _crowded(net).any():
        return net
    laid = solid(net).to_mesh64()                                # there each surface has corners of its own
    net = Net(np.asarray(laid.vert_properties)[:, :3], np.asarray(laid.tri_verts), True)
    crowded, (a, b), made = _crowded(net), _sides(net.triangles), net.points.copy()
    for corner in np.unique(np.concatenate([a[crowded], b[crowded]])):
        way = net.points[b[a == corner]].mean(axis=0) - net.points[corner]
        made[corner] += way * min(0.25, CLEAR_MM / max(float(np.linalg.norm(way)), 1e-9))
    return Net(made, net.triangles, True)


def _crowded(net: Net) -> np.ndarray:
    """The sides at whose place more than two triangles meet, by the places a file can hold."""
    points, triangles = welded(net.points.astype("f4"), net.triangles)
    a, b = _sides(triangles.astype("i8"))
    edge = np.minimum(a, b) * len(points) + np.maximum(a, b)
    in_order = np.sort(edge)
    return np.isin(edge, in_order[2:][in_order[2:] == in_order[:-2]])


def apart(net: Net) -> list[Net]:
    """An STL has no parts of its own, so pieces that stand clear of each other are bodies, in the order of the file. What
    another one's box reaches stays with it, and so do crumbs. More than PIECES_MAX is one body."""
    count, owner = _parts(net.triangles, len(net.points))
    if not net.closed or not 1 < count <= 20 * PIECES_MAX:
        return [net]
    corners, low, high = net.points[net.triangles], np.full((count, 3), np.inf), np.full((count, 3), -np.inf)
    np.minimum.at(low, owner, corners.min(axis=1))
    np.maximum.at(high, owner, corners.max(axis=1))
    from scipy.sparse.csgraph import connected_components
    meet = ((low[:, None] <= high[None]) & (high[:, None] >= low[None])).all(axis=2)
    groups, group = connected_components(meet, directed=False)
    size = np.array([np.ptp([low[group == one].min(axis=0), high[group == one].max(axis=0)], axis=0).max() for one in range(groups)])
    group[np.isin(group, np.flatnonzero(size < CRUMB * net.longest))] = size.argmax()
    if not 1 < len(np.unique(group)) <= PIECES_MAX:
        return [net]
    seen = np.full(count, len(net.triangles))
    np.minimum.at(seen, owner, np.arange(len(net.triangles)))
    order = sorted(np.unique(group), key=lambda one: seen[group == one].min())
    return [Net(*_tidy(net.points, net.triangles[group[owner] == one]), True) for one in order]


def _tidy(points, t):
    used, t = np.unique(t, return_inverse=True)
    return points[used], t.reshape(-1, 3)


def _closed(points, t, force: bool) -> tuple[np.ndarray, np.ndarray, list[str]]:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    done, long = [], float(np.ptp(points[t.reshape(-1)], axis=0).max())
    # Corners along the openings that a rounding wrote apart.
    apart = _unmatched(t, len(points))
    edge = np.unique(np.concatenate([side[apart] for side in _sides(t)]))
    pairs = edge[cKDTree(points[edge]).query_pairs(max(1e-5 * long, 1e-4), output_type="ndarray")]
    if len(pairs):
        count, label = connected_components(coo_matrix((np.ones(len(pairs), "i1"), pairs.T), shape=(len(points),) * 2), directed=False)
        first = np.full(count, len(points))
        np.minimum.at(first, label, np.arange(len(points)))
        t = _real(first[label][t])
        done.append("joined its seams")
    # The same triangle twice is one, and two that look opposite ways are nothing.
    one, two, three = np.sort(t, axis=1).astype("i8").T
    kinds, same = _alike(_alike(one * len(points) + two)[1] * len(points) + three)
    if len(kinds) < len(t):
        way = _way(t)
        total = np.bincount(same, weights=way)
        keep = np.zeros(len(t), bool)
        for sign in (1, -1):
            chosen = np.flatnonzero((way == sign) & (np.sign(total[same]) == sign))
            _, at = np.unique(same[chosen], return_index=True)
            keep[chosen[at]] = True
        done.append(f"took away {_many(int((~keep).sum()), 'double triangle')}")
        t = t[keep]
    if len(_unmatched(t, len(points))):
        flipped = _one_way(t, len(points))
        if flipped.any():
            t = np.where(flipped[:, None], t[:, ::-1], t)
            done.append(f"turned over {_many(int(flipped.sum()), 'triangle')} that looked the wrong way")
    points, t, holes = _filled(points, t, long, force)
    if holes:
        done.append(f"closed {_many(holes, 'hole')}")
    return points, t, done


def _many(count: int, what: str) -> str:
    return f"{count:,} {what}{'s' * (count != 1)}"


def _way(t: np.ndarray) -> np.ndarray:
    """1 or -1: whether the corners of a triangle run up in number, or down."""
    a, b, c = t.T
    return np.where(((a < b) & (b < c)) | ((b < c) & (c < a)) | ((c < a) & (a < b)), 1, -1)


def _one_way(t: np.ndarray, count: int) -> np.ndarray:
    """Which triangles have to be turned over for neighbours to look the same way. Of each piece the fewer ones are turned."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    a, b = _sides(t.astype("i8"))
    edge, up = np.minimum(a, b) * count + np.maximum(a, b), a < b
    order = np.argsort(edge, kind="stable")
    sorted_edge = edge[order]
    new = np.flatnonzero(np.r_[True, sorted_edge[1:] != sorted_edge[:-1]])
    pairs = new[np.diff(np.r_[new, len(edge)]) == 2]
    one, two = order[pairs], order[pairs + 1]
    against, size = up[one] == up[two], len(t)
    one, two = one // 3, two // 3
    # Every triangle stands here twice, as it is and turned over. What can be reached from it belongs to it.
    start = np.concatenate([one, one + size])
    end = np.concatenate([two + size * against, two + size * ~against])
    _, label = connected_components(coo_matrix((np.ones(len(start), "i1"), (start, end)), shape=(2 * size, 2 * size)), directed=False)
    plain, turned = label[:size], label[size:]
    piece = np.minimum(plain, turned)
    flip = plain != piece
    share = np.bincount(piece, weights=flip) / np.maximum(np.bincount(piece), 1)
    return flip ^ (share[piece] > 0.5)


def _filled(points, t, long: float, force: bool) -> tuple[np.ndarray, np.ndarray, int]:
    """The openings covered: small ones and flat ones, or all when forced."""
    import manifold3d as m3
    open_sides = _unmatched(t, len(points))
    a, b = (side[open_sides] for side in _sides(t))
    if not len(a) or len(a) > 200 * HOLES_MAX:
        return points, t, 0
    follows: dict[int, list[int]] = {}
    for start, end in zip(b.tolist(), a.tolist()):              # the cover runs the other way
        follows.setdefault(start, []).append(end)
    loops = []
    while follows and len(loops) < HOLES_MAX:
        first = next(iter(follows))
        path, seen = [first], {first: 0}
        while True:
            ways = follows.get(path[-1])
            if not ways:
                break                                           # it leads nowhere: no loop
            to = ways.pop()
            if not ways:
                del follows[path[-1]]
            if to in seen:
                loops.append(path[seen[to]:])
                for gone in path[seen[to] + 1:]:
                    del seen[gone]
                path = path[:seen[to] + 1]
                if not path or path[-1] not in follows:
                    break
                continue
            seen[to] = len(path)
            path.append(to)
    flat: dict[tuple, list] = {}
    new_points, new, holes = [], [], 0
    for loop in loops:
        if len(loop) < 3:
            continue
        ring = points[loop]
        middle, after = ring.mean(axis=0), np.roll(ring, -1, axis=0)
        normal = np.cross(ring - middle, after - middle).sum(axis=0)
        size, area = float(np.ptp(ring, axis=0).max()), float(np.linalg.norm(normal))
        normal = normal / area if area > 1e-12 else np.array([0, 0, 1.0])
        level = area > 1e-12 and np.abs((ring - middle) @ normal).max() <= 0.01 * size
        if level:
            face = normal if tuple(np.round(normal, 3) + 0.0) > (0, 0, 0) else -normal
            flat.setdefault((*(np.round(face, 2) + 0.0), round(float(face @ middle) / max(0.01 * long, 1e-6))), []).append((loop, face))
        elif force or size <= SMALL_HOLE * long:
            new += [(loop[i], loop[(i + 1) % len(loop)], len(points) + len(new_points)) for i in range(len(loop))]
            new_points.append(middle)
            holes += 1
    for together in flat.values():
        face = together[0][1]
        side = np.cross([0, 0, 1] if abs(face[2]) < 0.9 else [0, 1, 0], face)
        side /= np.linalg.norm(side)
        turn = np.array([side, np.cross(face, side)]).T
        names = np.concatenate([loop for loop, _ in together])
        rings = [points[loop] @ turn for loop, _ in together]
        around = sum(float((ring[:, 0] * np.roll(ring[:, 1], -1) - ring[:, 1] * np.roll(ring[:, 0], -1)).sum()) for ring in rings)
        if around < 0:                      # seen from behind: turn the picture over, and the covers look out again
            rings = [ring * (1, -1) for ring in rings]
        laid = np.asarray(m3.triangulate(rings))
        new += names[laid].tolist()
        holes += len(together)
    if new_points:
        points = np.concatenate([points, new_points])
    return points, _real(np.concatenate([t, np.array(new, t.dtype)])) if new else t, holes


def _outward(points, t) -> tuple[np.ndarray, bool]:
    """Every piece looking out, but for the hollows inside another."""
    count, owner = _parts(t, len(points))
    volume = np.bincount(owner, weights=_volumes(points, t), minlength=count)
    wrong = np.flatnonzero(volume < 0)
    if not len(wrong):
        return t, False
    corners = points[t]
    low, high = np.full((count, 3), np.inf), np.full((count, 3), -np.inf)
    np.minimum.at(low, owner, corners.min(axis=1))
    np.maximum.at(high, owner, corners.max(axis=1))
    whole = np.flatnonzero(volume > 0)
    # A file that is inside out as a whole has its hollows looking out: the outermost one tells.
    largest = int(np.abs(volume).argmax())
    if volume[largest] < 0:
        return t[:, ::-1], True
    flip = [one for one in wrong if not ((low[whole] <= low[one]) & (high[whole] >= high[one])).all(axis=1).any()]
    if not flip:
        return t, False
    turn = np.isin(owner, flip)
    return np.where(turn[:, None], t[:, ::-1], t), True


def lighter(net: Net, triangles: int) -> Net:
    """The same shape with about this many triangles."""
    import fast_simplification
    if net.weight <= triangles:
        return net
    points, t = fast_simplification.simplify(net.points.astype("f4"), net.triangles, target_count=int(triangles))
    points, t = welded(points, t)
    t = _real(t)
    if not net.closed:
        return Net(*_tidy(points, t), False)
    made = Net(*_tidy(points, t), True)
    try:
        if len(_unmatched(made.triangles, len(made.points))):
            raise OpError("open")
        return of(solid(made))
    except OpError:                       # it tore: Manifold moves less at a time and never does
        kept, reach = solid(net), net.longest * 1e-5
        for _ in range(24):
            found = kept.simplify(reach)
            if found.num_tri() <= triangles:
                break
            reach *= 1.6
        return of(found)


# -- what is told about it ------------------------------------------------------

def crosses(net: Net) -> bool:
    """Does it run through itself? Where it does, its outline at some height covers more than the material there."""
    if not net.closed:
        return False
    found, (low, high) = solid(net), net.box
    height = [net.points[net.triangles[:, k], 2] for k in range(3)]
    reach = np.minimum.reduce(height), np.maximum.reduce(height)
    counted = held = 0.0
    for part in (np.arange(CROSS_AT) + 0.5) / CROSS_AT:
        level = low[2] + (high[2] - low[2]) * part + 1e-7
        line = _line(net.points, net.triangles, level, reach)
        counted += abs(float((line[:, 0, 0] * line[:, 1, 1] - line[:, 0, 1] * line[:, 1, 0]).sum())) / 2
        held += found.slice(level).area()
    return counted - held > CROSS_PART * max(counted, 1e-9)


def _line(points, triangles, level: float, reach=None) -> np.ndarray:
    """What the plane at this height cuts, as straight lines that run around the material: (n, 2 ends, 2)."""
    if reach is None:
        height = [points[triangles[:, k], 2] for k in range(3)]
        reach = np.minimum.reduce(height), np.maximum.reduce(height)
    cut = points[triangles[(reach[0] < level) & (reach[1] > level)]]
    side = cut[..., 2] > level
    turn = np.where(side.sum(axis=1) == 1, side.argmax(axis=1), (~side).argmax(axis=1))       # the corner that is alone
    row = np.arange(len(cut))
    lone, one, two = (cut[row, (turn + k) % 3] for k in range(3))
    ends = np.stack([lone[:, :2] + (other[:, :2] - lone[:, :2]) * ((level - lone[:, 2]) / (other[:, 2] - lone[:, 2]))[:, None] for other in (one, two)], axis=1)
    return np.where(side[row, turn][:, None, None], ends, ends[:, ::-1])


def flats(net: Net) -> list[dict]:
    """Its flat sides, the largest first."""
    across = _across(net.points, net.triangles)
    twice = np.linalg.norm(across, axis=1)
    normal = across / np.maximum(twice, 1e-30)[:, None]
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    count = len(net.points)
    a, b = _sides(net.triangles.astype("i8"))
    edge = np.minimum(a, b) * count + np.maximum(a, b)
    order = np.argsort(edge)
    edge = edge[order]
    beside = np.flatnonzero(edge[1:] == edge[:-1])
    one, two = order[beside] // 3, order[beside + 1] // 3
    level = np.einsum("ij,ij->i", normal[one], normal[two]) > math.cos(math.radians(0.3))
    size = net.weight
    _, label = connected_components(coo_matrix((np.ones(int(level.sum()), "i1"), (one[level], two[level])), shape=(size, size)), directed=False)
    areas = np.bincount(label, weights=twice / 2)
    least, off = max(3.0 if net.longest > 20 else 0.0, 0.002 * areas.sum()), max(0.01, 1e-4 * net.longest)
    found = []
    for name in np.argsort(-np.round(areas, 3), kind="stable")[:3 * FLATS_MAX]:  # equal ones keep the order of the file
        if areas[name] < least or len(found) == FLATS_MAX:
            break
        mine = np.flatnonzero(label == name)
        way = across[mine].sum(axis=0)
        way /= np.linalg.norm(way)
        corners = net.points[net.triangles[mine]]
        centre = np.average(corners.mean(axis=1), axis=0, weights=twice[mine] + 1e-30)
        spots = corners.reshape(-1, 3)
        if np.abs((spots - centre) @ way).max() > off:
            continue                      # a gentle curve, not a flat side
        found.append({"normal": way, "center": centre, "area": float(areas[name]), "low": spots.min(axis=0), "high": spots.max(axis=0)})
    return found


def describe(net: Net) -> dict:
    """The entry of the document: face 1 is the shape itself, the others are its flat sides."""
    low, high = net.box
    pieces, owner = _parts(net.triangles, len(net.points))
    volume = np.bincount(owner, weights=_volumes(net.points, net.triangles))
    around, empty = float(volume[volume > 0].sum()), abs(float(volume[volume < 0].sum()))
    area = float(np.linalg.norm(_across(net.points, net.triangles), axis=1).sum() / 2)
    sides = flats(net)
    faces = [{"id": "o1.f1", "ordinal": 1, "surfaceType": "scan", "area": round(area - sum(flat["area"] for flat in sides), 4),
              "center": [round(float(v), 4) for v in (low + high) / 2], "normal": None}]
    faces += [{"id": f"o1.f{number}", "ordinal": number, "surfaceType": "plane", "area": flat["area"], "center": flat["center"].tolist(),
               "normal": flat["normal"].tolist(), "low": flat["low"].tolist(), "high": flat["high"].tolist()} for number, flat in enumerate(sides, 2)]
    measured = {"size": [round(float(v), 4) for v in high - low], "bbox_min": [round(float(v), 4) for v in low],
                "bbox_max": [round(float(v), 4) for v in high], "volume": round(float(volume.sum()), 3) if net.closed else None,
                "units": "mm", "volume_units": "mm3"}
    return {"measured": measured, "faces": faces, "edges": [],
            "stats": {"faceCount": len(faces), "edgeCount": 0, "vertexCount": len(net.points)},
            "mesh": {"triangles": net.weight, "closed": net.closed, "pieces": int((volume > 0).sum()) if net.closed else pieces,
                     "empty": round(empty / around, 4) if net.closed and around else 0, "crosses": crosses(net)}}


def drawn(net: Net, faces: list[dict], quality: str) -> bytes:
    """What the screen gets, in the document's binary form: with at most SCREEN_MAX triangles, soft where it is round and
    sharp at an edge, and grouped by the flat sides of `faces`."""
    from .bodies import pack
    shown = lighter(net, DRAFT_MAX if quality == "draft" else SCREEN_MAX)
    if shown.closed:
        points, normals, t = _soft(shown.points, shown.triangles.astype("i8"))
    else:
        points, t = shown.points[shown.triangles].reshape(-1, 3), np.arange(3 * shown.weight).reshape(-1, 3)
        across = _across(shown.points, shown.triangles)
        normals = np.repeat(across / np.maximum(np.linalg.norm(across, axis=1), 1e-30)[:, None], 3, axis=0)
    label = _on_flats(points, t, faces, net.longest)
    order = np.argsort(label, kind="stable")
    counts = np.bincount(label, minlength=len(faces))
    firsts = np.cumsum(counts) - counts
    listed = [{"id": face["id"], "first": int(first), "count": int(count)} for face, first, count in zip(faces, firsts, counts)]
    return pack([points], [normals], [t[order]], [], listed, [])


def _soft(points, t) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Corners with a normal, and the triangles between them: one normal where the sides that meet bend less than
    SHARP_DEG, one each where they bend more. Manifold's own takes 28 s on a real part with creases and slivers."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    across, count = _across(points, t), len(points)
    unit = across / np.maximum(np.linalg.norm(across, axis=1), 1e-30)[:, None]
    # In a closed net every edge runs up in one triangle and down in another: sorted, the two lists are the same.
    a, b = _sides(t)
    up, down = np.flatnonzero(a < b), np.flatnonzero(a > b)
    up, down = up[np.argsort(a[up] * count + b[up])], down[np.argsort(b[down] * count + a[down])]
    soft = np.einsum("ij,ij->i", unit[up // 3], unit[down // 3]) > math.cos(math.radians(SHARP_DEG))
    up, down = up[soft], down[soft]
    after = lambda side: side + np.where(side % 3 == 2, -2, 1)
    one, two = np.concatenate([up, after(up)]), np.concatenate([after(down), down])
    number, label = connected_components(coo_matrix((np.ones(len(one), "i1"), (one, two)), shape=(len(a),) * 2), directed=False)
    # Each triangle counts by how wide it is at the corner, so it does not matter how a flat side was cut up. A sliver
    # counts for little: where it faces is mostly rounding, and it left dark specks inside a hollow figure.
    corners = points[t]
    along = np.roll(corners, -1, axis=1) - corners
    length = np.linalg.norm(along, axis=2)
    along /= np.maximum(length, 1e-30)[:, :, None]
    height = np.linalg.norm(across, axis=1) / np.maximum(length.max(axis=1), 1e-30)
    wide = np.arccos(np.clip(-np.einsum("ijk,ijk->ij", along, np.roll(along, 1, axis=1)), -1, 1))
    wide = (wide * np.clip(height / max(np.median(height) / 3, 1e-30), 1e-6, 1)[:, None]).reshape(-1)
    normals = np.stack([np.bincount(label, np.repeat(unit[:, k], 3) * wide, number) for k in range(3)], axis=1)
    normals /= np.maximum(np.linalg.norm(normals, axis=1), 1e-30)[:, None]
    place = np.empty(number, "i8")
    place[label] = a
    return points[place], normals, label.reshape(-1, 3)


def picture(nets: list[Net], size=(420, 320)) -> bytes:
    """What they look like, as a PNG."""
    from forma_mcp import picture as draw
    corners = np.concatenate([one.points[one.triangles] for one in nets])
    across = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals = across / np.maximum(np.linalg.norm(across, axis=1), 1e-30)[:, None]
    seen = draw.draw(draw.Mesh(corners, np.repeat(normals[:, None], 3, axis=1), np.ones(len(corners), "i8")), size=size)
    out = io.BytesIO()
    draw.finished(seen).save(out, "PNG")
    return out.getvalue()


def _on_flats(points, t, faces: list[dict], long: float) -> np.ndarray:
    """The place in `faces` of the flat side each triangle lies on, and 0 for the rest."""
    across, label = _across(points, t), np.zeros(len(t), "i8")
    normal, centre = across / np.maximum(np.linalg.norm(across, axis=1), 1e-30)[:, None], points[t].mean(axis=1)
    off, height = max(0.02, 3e-4 * long), np.empty(len(t))
    for number, face in enumerate(faces):
        if "low" not in face:
            continue
        np.einsum("ij,j->i", centre, face["normal"], out=height)
        height -= np.dot(face["center"], face["normal"])
        some = np.flatnonzero(np.abs(height, out=height) < off)
        some = some[(label[some] == 0) & (normal[some] @ face["normal"] > math.cos(math.radians(1)))]
        spots = centre[some]
        on = ((spots >= np.subtract(face["low"], off)) & (spots <= np.add(face["high"], off))).all(axis=1)
        label[some[on]] = number
    return label


def placed(net: Net, transform: dict) -> Net:
    """The net where the document has the body."""
    from .document import rotation
    if not any(transform["rot"]) and not any(transform["pos"]):
        return net
    return Net(net.points @ np.array(rotation(transform["rot"])).T + transform["pos"], net.triangles, net.closed)
