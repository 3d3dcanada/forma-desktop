"""Which size goes in which view, and where it stands beside it.

Every place along X, Y and Z is given once, measured from the left or lower edge, in the view where it can be seen
best; every hole, slot, pin, round and bevel gets one note, with how many there are. A Block is one view with all that
belongs to it, in paper millimetres around the view's middle, and knows the room it needs.
"""
from __future__ import annotations

import math
import textwrap
from dataclasses import dataclass, field

import numpy as np

from .features import SAME, Part, number, others
from .projection import edge_points
from .sheet import ARROW, LINE, TEXT, Sheet, width_of

# name: ((axis that runs right, its sign), (axis that runs up, its sign), (axis towards the eye, its sign))
FRAMES = {"front": ((0, 1), (2, 1), (1, -1)), "back": ((0, -1), (2, 1), (1, 1)), "right": ((1, 1), (2, 1), (0, 1)),
          "left": ((1, -1), (2, 1), (0, -1)), "top": ((0, 1), (1, 1), (2, 1)), "bottom": ((0, 1), (1, -1), (2, -1))}
_FIRST = {0: ("front", "top", "bottom", "back"), 1: ("right", "left", "top", "bottom"), 2: ("front", "right", "left", "back")}
NEAR, APART = 8.0, 7.0                   # mm, from the view to its first row of sizes, and from row to row
PITCH = 3.8                              # mm, between the numbers of a row that has many
_CUT = 10.0                              # mm, the room for the ends of a cutting line
MOST = 6                                 # sizes in a chain; more are given from the zero edge


@dataclass
class Place:
    """A place along a view's right or up direction. `reach` is where the thing itself is, across."""
    at: float
    reach: float


@dataclass
class Note:
    words: tuple[str, ...]
    targets: list[tuple[float, float, float]]            # where its arrow may point: middle and radius, 0 for a point


@dataclass
class Wanted:
    """What one view has to say, in model millimetres around its middle."""
    sideways: list[Place] = field(default_factory=list)
    upwards: list[Place] = field(default_factory=list)
    whole: list[str | None] = field(default_factory=lambda: [None, None])        # the full width and height, where given here
    notes: list[Note] = field(default_factory=list)
    marks: list[tuple[float, float, float]] = field(default_factory=list)        # a cross on each round thing
    axes: list[tuple[bool, float, float, float]] = field(default_factory=list)   # a centre line: upright, where, from, to
    drawn: list[list[tuple[float, float]]] = field(default_factory=list)         # lines somebody drew on the part
    cut: tuple[bool, float, int] | None = None           # a section goes through here: upright, where, which way one looks


class Drafting:
    """Shares the features of a part out over the views that were asked for."""
    def __init__(self, part: Part | None, views: dict, *, sizes: bool = True, notes: bool = True):
        self.views, self.wanted = views, {name: Wanted() for name in views}
        self.general: list[str] = []
        self.missed = 0
        self.placed: list = []               # slanted things that have their place on the sheet
        if part is None:
            return
        self.part, self.middle = part, (part.low + part.high) / 2
        self.flat = [name for name in views if name in FRAMES]
        self.lines = {name: _straight_lines(views[name]) for name in self.flat}
        self.outline = next((boss for boss in part.bosses if all(
            abs(2 * boss.radius - (part.high - part.low)[i]) < 1e-3 for i in others(boss.axis))), None)
        self._round_things(notes)
        if sizes:
            for level in part.levels:
                self._level(level)
            self._whole()
        else:
            for wanted in self.wanted.values():
                wanted.sideways, wanted.upwards = [], []
        if notes and (part.unsaid or self.missed):
            self.general.append("SHAPES WITHOUT A SIZE ON THIS SHEET ARE EXACT IN THE STEP FILE.")

    # -- from the part to a view ----------------------------------------------
    def _look(self, axis: int, above: bool | None = None) -> str | None:
        """The view that looks along an axis, if possible from its high end or from its low end."""
        found = [name for name in self.flat if FRAMES[name][2][0] == axis]
        if above is not None:
            found.sort(key=lambda name: (FRAMES[name][2][1] > 0) != above)
        return found[0] if found else None

    def _seen(self, name: str, axis: int, at) -> tuple[float, float]:
        """A place across `axis`, in the view that looks along it."""
        where = np.zeros(3)
        where[list(others(axis))] = at
        return self._to_view(name, where)

    def _to_view(self, name: str, where) -> tuple[float, float]:
        (h, hs), (v, vs), _ = FRAMES[name]
        return hs * (where[h] - self.middle[h]), vs * (where[v] - self.middle[v])

    def _round_things(self, notes: bool) -> None:
        part, said = self.part, {}           # (view, words) -> for each thing, where an arrow can point at it
        for thing in (*part.holes, *part.slots, *part.grooves):
            above = thing.open_high or not thing.open_low
            name = self._look(thing.axis, above)
            if name is None:
                self.missed += 1
                continue
            said.setdefault((name, tuple(thing.words(FRAMES[name][2][1] > 0))), []).append(
                [(*self._seen(name, thing.axis, at), thing.radius) for at in thing.ends])
            self._centre(name, thing.axis, thing.at, thing.radius)
            self._axis_line(thing.axis, thing.at, thing.low, thing.high)
        for slanted in part.slanted:
            self._slanted(slanted, said)
        for boss in part.bosses:
            name = self._look(boss.axis, True)
            if name is None:
                self.missed += boss is not self.outline
                continue
            straight = abs(boss.low_radius - boss.high_radius) < SAME
            if boss is not self.outline or not straight:
                words = f"%%c{number(2 * boss.radius)}" if straight else f"TAPER %%c{number(2 * boss.radius)} TO %%c{number(2 * min(boss.low_radius, boss.high_radius))}"
                target, same = [(*self._seen(name, boss.axis, boss.at), boss.radius)], said.setdefault((name, (words,)), [])
                if target not in same:
                    same.append(target)
            self._centre(name, boss.axis, boss.at, boss.radius)
            self._axis_line(boss.axis, boss.at, boss.low, boss.high)
        self._corners(said)
        for (name, words), things in said.items() if notes else ():
            count = f"{len(things)}X " if len(things) > 1 else ""
            self.wanted[name].notes.append(Note((count + words[0], *words[1:]), [target for thing in things for target in thing]))

    def marked(self, marks: list[dict], middle) -> None:
        """What somebody wrote or drew on the part, each in the view that looks at its side the most."""
        self.middle = middle
        for mark in marks:
            seen = {name: mark["out"][FRAMES[name][2][0]] * FRAMES[name][2][1] for name in self.views if name in FRAMES}
            name, words = max(seen, key=seen.get, default=None), textwrap.wrap(mark.get("text") or "", 34)
            if name is None or seen[name] < 0.1:         # no view looks at it: the words stand below
                side = max(FRAMES, key=lambda one: mark["out"][FRAMES[one][2][0]] * FRAMES[one][2][1]).upper()
                self.general.append(f"NOTE ON THE {side}: {mark['text']}" if words else f"A LINE WAS DRAWN ON THE {side}, WHICH NO VIEW HERE SHOWS.")
                continue
            line = [self._to_view(name, point) for point in mark["points"]]
            if len(line) > 1:
                self.wanted[name].drawn.append(line)
            if words:
                self.wanted[name].notes.append(Note(tuple(words), [(*point, 0.0) for point in line]))

    def _slanted(self, slanted, said) -> None:
        """A slanted hole is noted in the view that looks along it the most."""
        thing, way = slanted.thing, slanted.way
        axis = max((FRAMES[name][2][0] for name in self.flat), key=lambda i: abs(way[i]), default=0)
        above = thing.open_high or not thing.open_low
        name = self._look(axis, above == (way[axis] > 0))
        if name is None or abs(way[axis]) < 0.1:
            self.missed += 1
            return
        above, lean = (FRAMES[name][2][1] > 0) == (way[axis] > 0), float(abs(way[axis]))
        words = thing.words(above)
        words[0] += f" TILTED {number(round(math.degrees(math.acos(min(1.0, lean))), 2))}%%d"
        mouth = slanted.foot + way * (thing.high if thing.open_high and (above or not thing.open_low) else thing.low)
        said.setdefault((name, tuple(words)), []).append([(*self._to_view(name, mouth), thing.radius * lean)])
        if not any(np.allclose((*slanted.foot, *way), (*other.foot, *other.way), atol=2e-3) for other in self.placed):
            self.placed.append(slanted)          # a groove around a hole has its place already
            self._centre(name, axis, tuple(float(mouth[i]) for i in others(axis)), thing.radius * lean)

    def _corners(self, said) -> None:
        """Rounds and bevels: each kind once in a view, or once for the sheet when the whole part has the same."""
        part = self.part
        radii = {round(corner.radius, 3) for corner in part.rounds} | {round(radius, 3) for radius in part.around}
        if len(radii) == 1 and (len({corner.axis for corner in part.rounds}) > 1 or part.around):
            self.general.append(f"ALL ROUND EDGES R{number(radii.pop())}.")
        else:
            for corner in part.rounds:
                self._corner(said, corner.axis, f"R{number(corner.radius)}", (corner.middle, 0.0))
            self.general += [f"{count}X ROUND EDGE R{number(radius)}." for radius, count in sorted(part.around.items())]
        kinds = {bevel.words() for bevel in part.bevels}
        if len(kinds) == 1 and len({bevel.axis for bevel in part.bevels}) > 1:
            self.general.append(f"ALL BEVELS {kinds.pop()}.")
        else:
            for bevel in part.bevels:
                self._corner(said, bevel.axis, bevel.words(), bevel.circle or (bevel.middle, 0.0))

    def _corner(self, said, axis: int, words: str, target) -> None:
        name = self._look(axis, True)
        if name is None:
            self.missed += 1
        else:
            said.setdefault((name, (words,)), []).append([(*self._seen(name, axis, target[0]), target[1])])

    def _centre(self, name: str, axis: int, at, radius: float) -> None:
        """A cross on a round thing, and where it is. What sits on the axis of a turned part needs no place."""
        wanted, (x, y) = self.wanted[name], self._seen(name, axis, at)
        known = next((mark for mark in wanted.marks if math.dist(mark[:2], (x, y)) < 1e-3), None)
        if known:
            wanted.marks[wanted.marks.index(known)] = (x, y, max(known[2], radius))
            return
        wanted.marks.append((x, y, radius))
        if self.outline and self.outline.axis == axis and math.dist(self.outline.at, at) < 1e-3:
            return
        wanted.sideways.append(Place(x, y))
        wanted.upwards.append(Place(y, x))

    def _axis_line(self, axis: int, at, low: float, high: float) -> None:
        where = np.zeros(3)
        where[list(others(axis))] = at
        for name in self.flat:
            (h, hs), (v, vs), (depth, _) = FRAMES[name]
            if depth == axis:
                continue
            upright, sign = (True, vs) if v == axis else (False, hs)
            ends = sorted(sign * (end - self.middle[axis]) for end in (low, high))
            across = self._to_view(name, where)[0 if upright else 1]
            lines = self.wanted[name].axes
            same = next((line for line in lines if line[0] == upright and abs(line[1] - across) < 1e-3), None)
            if same:
                lines.remove(same)
                ends = [min(ends[0], same[2]), max(ends[1], same[3])]
            lines.append((upright, across, *ends))

    def _level(self, level) -> None:
        best = None
        for name in _FIRST[level.axis]:
            if name not in self.flat or level.seen is not None and FRAMES[name][2][0] != level.seen:
                continue
            sideways = FRAMES[name][0][0] == level.axis
            axis, sign = FRAMES[name][0 if sideways else 1]
            at = sign * (level.at - self.middle[axis])
            clear, dashed, reach = 0.0, 0.0, None
            for upright, where, low, high, visible in self.lines[name]:
                if upright == sideways and abs(where - at) < 2e-3:
                    clear, dashed = clear + visible * (high - low), dashed + (not visible) * (high - low)
                    reach = low if reach is None else min(low, reach)
            worth = 2 if clear > SAME else 1 if dashed > SAME else 0
            if best is None or worth > best[0]:
                best = worth, name, sideways, Place(at, 0.0 if reach is None else reach)
        if best is None:
            self.missed += 1
            return
        _, name, sideways, place = best
        (self.wanted[name].sideways if sideways else self.wanted[name].upwards).append(place)

    def cut(self, axis: int, at: float, middle) -> None:
        """Mark where a section goes through, on the first view that shows it from the side."""
        looks = {0: -1, 1: 1, 2: -1}[axis]               # from the right, from the front, from the top
        for name in self.views:
            if name in FRAMES and FRAMES[name][2][0] != axis:
                upright = FRAMES[name][0][0] == axis
                sign = FRAMES[name][0 if upright else 1][1]
                self.wanted[name].cut = upright, sign * (at - middle[axis]), sign * looks
                return

    def whole_only(self, size) -> None:
        """The size of the whole and nothing else, for an assembly."""
        for axis in range(3):
            name = next((name for name in _FIRST[axis] if name in self.views), None)
            if name:
                self.wanted[name].whole[0 if FRAMES[name][0][0] == axis else 1] = number(size[axis])

    def _whole(self) -> None:
        """The size of the whole along X, Y and Z, each in the view that has the most to say along it already."""
        said_round = False
        for axis in range(3):
            views = [name for name in _FIRST[axis] if name in self.flat]
            text = number(float((self.part.high - self.part.low)[axis]))
            if self.outline and axis != self.outline.axis:
                views = [name for name in views if FRAMES[name][2][0] != self.outline.axis] or views
                if said_round:
                    continue
                said_round, text = bool(views), f"%%c{text}"
            if views:
                def busy(name):
                    wanted, sideways = self.wanted[name], FRAMES[name][0][0] == axis
                    return len(wanted.sideways if sideways else wanted.upwards)
                name = max(views, key=busy)
                self.wanted[name].whole[0 if FRAMES[name][0][0] == axis else 1] = text


def _straight_lines(view) -> list[tuple[bool, float, float, float, bool]]:
    """(upright, where, from, to, visible) of the lines of a view that run straight up or sideways."""
    (x0, y0, x1, y1), found = view.bbox_2d, []
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for edges, visible in ((view.visible, True), (view.hidden, False)):
        for edge in edges:
            xs, ys = zip(*edge_points(edge, 8))          # a circle seen from the side is a line too
            if max(xs) - min(xs) < 1e-5:
                found.append((True, xs[0] - cx, min(ys) - cy, max(ys) - cy, visible))
            elif max(ys) - min(ys) < 1e-5:
                found.append((False, ys[0] - cy, min(xs) - cx, max(xs) - cx, visible))
    return found


# -- one view on paper --------------------------------------------------------

@dataclass
class Block:
    """The room a view needs around its middle, and how to draw what stands beside it."""
    left: float
    right: float
    below: float
    above: float
    half: tuple[float, float]            # of the view itself
    marks: list = field(default_factory=list)            # functions of (sheet, x, y of the middle)
    cut_upright: bool | None = None                      # a cutting line sticks out above and below, or left and right
    taken: list = field(default_factory=list)            # the lines of sizes and notes, for what comes after them to keep clear of

    def draw(self, sheet: Sheet, x: float, y: float) -> None:
        for mark in self.marks:
            mark(sheet, x, y)


def block(view, wanted: Wanted, scale: float, title: str) -> Block:
    x0, y0, x1, y1 = view.bbox_2d
    half_w, half_h = (x1 - x0) / 2 * scale, (y1 - y0) / 2 * scale
    made = Block(half_w + 2, half_w + 2, half_h + 2, half_h + 2, (half_w, half_h))
    made.cut_upright = wanted.cut and wanted.cut[0]
    below = _sizes(made, wanted.sideways, wanted.whole[0], half_w, half_h, scale, upright=False)
    _sizes(made, wanted.upwards, wanted.whole[1], half_h, half_w, scale, upright=True, corner_taken=below)
    _notes(made, wanted, half_w, half_h, scale)
    for line in wanted.drawn:
        made.marks.append(lambda sheet, x, y, line=line: sheet.space.add_lwpolyline([(x + a * scale, y + b * scale) for a, b in line], dxfattribs={"layer": "DIMENSION"}))
    if wanted.cut:
        _cutting_line(made, *wanted.cut, scale)
    _centres(made, wanted, scale)
    if title:
        at = made.below + 4.5
        made.marks.append(lambda sheet, x, y: sheet.text((x, y - at), title, 3.0, "center"))
        room = width_of(title, 3.0) / 2 + 1
        made.below, made.left, made.right = at + 3, max(made.left, room), max(made.right, room)
    return made


def _sizes(made: Block, places: list[Place], whole: str | None, half: float, edge: float, scale: float, *, upright: bool,
           corner_taken: bool = False) -> bool:
    """The rows of sizes under a view, or to the left of it when `upright`. True when text went past the view's lower left
    corner, where the other direction then has no room for its own."""
    def put(along, over):
        return (over, along) if upright else (along, over)

    def along_room(text):
        return TEXT if upright else width_of(text)
    spots: list[tuple[float, float, str]] = []           # where, where the thing itself is, how far from the zero edge
    for place in sorted(places, key=lambda place: (place.at, place.reach)):
        at, reach = place.at * scale, max(place.reach * scale, -edge)
        if abs(abs(at) - half) > 1e-3 and (not spots or at - spots[-1][0] > 1e-3 * scale):
            spots.append((at, reach, number(place.at + half / scale)))
    if not spots and whole is None:
        return False
    first = NEAR + (_CUT if made.cut_upright is (not upright) else 0)
    depth, corner = first, False
    if spots:
        starts = [-half, *(at for at, *_ in spots)]
        spans = [b - a for a, b in zip(starts, starts[1:])]
        texts = [number(span / scale) for span in spans]
        fits = [span >= along_room(text) + 2 * ARROW + 3 for span, text in zip(spans, texts)]
        outside = 2 * ARROW + 1.5
        crowded = len(fits) > 1 and any(              # the line of a short one runs on into the next one, up to its text
            not fits[short] and fits[beside] and spans[beside] < along_room(texts[beside]) + 4 * ARROW + 3 for short, beside in ((0, 1), (-1, -2)))
        chain = len(texts) <= MOST and all(fits[1:-1]) and not crowded
        if chain and not fits[0] and corner_taken:
            chain = len(texts) == 1 and starts[1] + outside + along_room(texts[0]) + 2 < half
        if chain and len(fits) > 1 and not fits[-1]:
            chain = starts[-1] + outside + along_room(texts[-1]) + 2 < half
        if chain:
            wide = max(map(width_of, texts)) if upright else TEXT
            row = -edge - depth - (wide / 2 if upright else 0)
            made.taken += [(put(-half, over), put(starts[-1], over)) for over in (row - wide / 2, row + wide / 2)]
            for i, (a, b, text, fit) in enumerate(zip(starts, starts[1:], texts, fits)):
                at = None
                if not fit:
                    before = not i and not corner_taken
                    end = a - outside - along_room(text) / 2 if before else b + outside + along_room(text) / 2
                    at, corner = put(end, row), corner or before
                    made.taken += [(put(end - along_room(text) / 2 - 1, over), put(end + along_room(text) / 2 + 1, over))
                                   for over in (row - wide / 2, row + wide / 2)]
                    if before:
                        _need(made, upright, half + outside + along_room(text) + 1)
                reach = -edge if i == 0 else spots[i - 1][1]
                made.marks.append(_size(put(a, reach), put(b, spots[i][1]), row, upright, text, at))
            depth += (wide + 3 if upright else APART)
        else:
            ends = [(-half, -edge, "0"), *spots]
            if whole is not None:
                ends.append((half, -edge, whole))
                whole = None
            stands = []
            for at, *_ in ends:
                stands.append(max(at, stands[-1] + PITCH) if stands else at)
            knee, end = -edge - first + 5, -edge - first - 2
            made.marks += [_ordinate(put(at, reach), knee, put(stand, end), upright, text) for stand, (at, reach, text) in zip(stands, ends)]
            depth = first + 3 + max(width_of(text) for *_, text in ends)
            made.taken += [(put(stand, knee), put(stand, -edge - depth)) for stand in stands]
            made.taken += [(put(stands[0], over), put(stands[-1], over)) for over in (end, -edge - depth)]
            corner = True
            _need(made, upright, half + TEXT, stands[-1] + TEXT)
    if whole is not None:
        wide = width_of(whole) if upright else TEXT
        row, at = -edge - depth - (wide / 2 if upright else 0), None
        if 2 * half < along_room(whole) + 2 * ARROW + 3:
            end = half + 2 * ARROW + 1.5 + along_room(whole) / 2
            at = put(end, row)
            _need(made, upright, 0, end + along_room(whole) / 2 + 1)
        made.marks.append(_size(put(-half, -edge), put(half, -edge), row, upright, whole, at))
        made.taken.append((put(-half, row), put(half, row)))
        depth += wide + 1 if upright else TEXT
    made.taken += [(put(at, -edge), put(at, -edge - depth)) for at in (-half, half, *(spot[0] for spot in spots))]
    if upright:
        made.left = max(made.left, edge + depth)
    else:
        made.below = max(made.below, edge + depth)
    return corner


def _cutting_line(made: Block, upright: bool, at: float, looks: int, scale: float) -> None:
    """The line, and at both ends an arrow the way one looks, just long enough for its letter to stand clear of everything."""
    half_w, half_h = made.half
    out, at, ends = (half_h if upright else half_w) + 5, at * scale, []

    def place(along, over):
        return (along, over) if upright else (over, along)
    for side in (-out, out):
        def letter(long, side=side):
            return place(at + looks * (long + 3), side)
        ends.append((side, min((3 + step / 2 for step in range(80)), key=lambda long: (_hits(letter(long), made.taken), abs(long - 7)))))

    def mark(sheet, x, y) -> None:
        way = place(looks, 0)
        sheet.line(_move(place(at, -out), x, y), _move(place(at, out), x, y), "SECTION")
        for side, long in ends:
            tip = _move(place(at + looks * long, side), x, y)
            sheet.line(_move(place(at, side), x, y), tip, "DIMENSION")
            sheet.arrow(tip, way)
            sheet.text(_move(place(at + looks * (long + 3), side), x, y), "A", 3.5, "center")
    made.marks.append(mark)
    far = [at + looks * (long + 5) for _, long in ends]
    if upright:
        made.below, made.above = max(made.below, out + 3), max(made.above, out + 3)
        made.left, made.right = max(made.left, -min(far)), max(made.right, *far)
    else:
        made.left, made.right = max(made.left, out + 3), max(made.right, out + 3)
        made.below, made.above = max(made.below, -min(far)), max(made.above, *far)


def _hits(middle, lines) -> int:
    """How many of the lines come near a letter there."""
    (x, y), near = middle, 2.6
    corners = [(x - near, y - near), (x + near, y - near), (x + near, y + near), (x - near, y + near)]
    return sum(max(abs(a[0] - x), abs(a[1] - y)) < near or any(_cross(a, b, c, d) for c, d in zip(corners, corners[1:] + corners[:1]))
               for a, b in lines)


def _size(a, b, row: float, upright: bool, text: str, at):
    return lambda sheet, x, y: sheet.dimension(_move(a, x, y), _move(b, x, y), (x if upright else y) + row, upright, text, at and _move(at, x, y))


def _ordinate(feature, knee: float, end, upright: bool, text: str):
    return lambda sheet, x, y: sheet.ordinate(_move(feature, x, y), (x if upright else y) + knee, _move(end, x, y), upright, text)


def _need(made: Block, upright: bool, low: float, high: float = 0.0) -> None:
    if upright:
        made.below, made.above = max(made.below, low), max(made.above, high)
    else:
        made.left, made.right = max(made.left, low), max(made.right, high)


def _move(point, x: float, y: float) -> tuple[float, float]:
    return point[0] + x, point[1] + y


def _notes(made: Block, wanted: Wanted, half_w: float, half_h: float, scale: float) -> None:
    """The notes stand in a column to the right, in the order of what they point at, so that their lines do not cross."""
    if not wanted.notes:
        return
    column = max(half_w + 9, made.right + 4)
    rings = [tuple(value * scale for value in mark) for mark in wanted.marks]
    chosen = []
    for note in wanted.notes:
        targets = [tuple(value * scale for value in target) for target in note.targets]
        chosen.append([note, targets, max(targets, key=lambda t: (round(t[0], 3), t[1]))])
    for _ in range(3):
        chosen.sort(key=lambda one: (one[2][1] + 0.5 * one[2][2], one[2][2]))
        base, tops = -half_h, []
        for note, _, (_, y, radius) in chosen:                   # from the lowest up
            tall = (len(note.words) - 1) * LINE
            first = max(y + 0.7 * radius, base + tall)
            tops.append(first)
            base = first + LINE + 1.5
        lines = []
        for one, first in zip(chosen, tops):
            elbow = (column, first)
            one[2] = min(one[1], key=lambda target: _cost(_tip(target, elbow), elbow, target, rings, lines))
            lines.append((_tip(one[2], elbow), elbow))
    for (note, _, target), first in zip(chosen, tops):
        elbow = (column, first)
        made.marks.append(lambda sheet, x, y, tip=_tip(target, elbow), elbow=elbow, words=note.words: sheet.note(
            _move(tip, x, y), _move(elbow, x, y), _move((elbow[0] + 3, elbow[1]), x, y), list(words)))
    made.taken += [(_tip(target, (column, first)), (column, first)) for (_, _, target), first in zip(chosen, tops)]
    made.taken += [((column, tops[-1] + 3), (column, -half_h - 9))]          # the notes themselves begin here
    made.right = max(made.right, column + 5 + max(width_of(line) for note in wanted.notes for line in note.words))
    made.above = max(made.above, tops[-1] + TEXT)


def _tip(target, elbow) -> tuple[float, float]:
    x, y, radius = target
    away = math.dist((x, y), elbow)
    return (x + radius * (elbow[0] - x) / away, y + radius * (elbow[1] - y) / away) if away > radius else (x, y)


def _cost(tip, elbow, target, rings, lines) -> float:
    """How much a note's line runs through: other round things, other notes' lines, and its own length."""
    through = sum(math.dist(ring[:2], target[:2]) > 1e-3 and _gap(ring[:2], tip, elbow) < ring[2] for ring in rings)
    crossed = sum(_cross(tip, elbow, a, b) for a, b in lines)
    return 1000 * crossed + 60 * through + math.dist(tip, elbow)


def _gap(point, a, b) -> float:
    p, a, b = np.array(point), np.array(a), np.array(b)
    t = np.clip((p - a) @ (b - a) / max((b - a) @ (b - a), 1e-12), 0, 1)
    return float(np.linalg.norm(a + t * (b - a) - p))


def _cross(a, b, c, d) -> bool:
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def _centres(made: Block, wanted: Wanted, scale: float) -> None:
    def cross(sheet, x, y) -> None:
        for at_x, at_y, radius in wanted.marks:
            cx, cy, long = x + at_x * scale, y + at_y * scale, radius * scale + 2.0
            sheet.line((cx - long, cy), (cx + long, cy), "CENTER")
            sheet.line((cx, cy - long), (cx, cy + long), "CENTER")
        for upright, across, low, high in wanted.axes:
            ends = [(across * scale, end) for end in (low * scale - 2, high * scale + 2)]
            a, b = (_move(end if upright else end[::-1], x, y) for end in ends)
            sheet.line(a, b, "CENTER")
    made.marks.append(cross)
