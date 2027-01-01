"""What there is to say about a part: its flat faces, holes, slots, round bosses, corners and bevels.

Read from the exact solid, never from projected lines, so a drawing can give depths and positions and say each thing
once. Coordinates are model millimetres. `axis` is 0, 1 or 2 for X, Y or Z; a place across an axis is given by the two
other coordinates in their order.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.Geom import Geom_Line
from OCP.GeomAbs import GeomAbs_CurveType as Curve
from OCP.GeomAbs import GeomAbs_SurfaceType as Surface
from OCP.GeomAPI import GeomAPI_IntCS
from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf
from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED, TopAbs_ShapeEnum
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopLoc import TopLoc_Location

SAME = 1e-4                  # mm; two sizes nearer than this are one
FULL = 2 * math.pi - 0.01
OPEN = 1.05 * math.pi        # an arc longer than this is given by its diameter, a shorter one by its radius


def others(axis: int) -> tuple[int, int]:
    return tuple(i for i in range(3) if i != axis)


def number(value: float) -> str:
    """As it stands on a drawing: three places at the most, and no zeros at the end."""
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


@dataclass
class Level:
    """A place along an axis that needs a size: a flat face, or a corner of a slanted one."""
    axis: int
    at: float
    seen: int | None = None              # look along this axis to see it (a slanted face's corner)


@dataclass
class Step:
    """A stretch of a hole between two places along its axis. A cylinder has the same radius at both."""
    low: float
    high: float
    low_radius: float
    high_radius: float


@dataclass
class Hole:
    axis: int
    at: tuple[float, float]
    steps: list[Step]                    # from low to high
    open_low: bool
    open_high: bool

    @property
    def radii(self) -> list[float]:
        return sorted({round(radius, 6) for step in self.steps for radius in (step.low_radius, step.high_radius) if radius > SAME})

    @property
    def radius(self) -> float:
        return self.radii[-1]

    @property
    def ends(self) -> list[tuple[float, float]]:
        return [self.at]

    @property
    def low(self) -> float:
        return self.steps[0].low

    @property
    def high(self) -> float:
        return self.steps[-1].high

    def words(self, above: bool) -> list[str]:
        """The note for this hole as seen from above (the high end) or from below."""
        if not (self.open_high if above else self.open_low):
            if not (self.open_low if above else self.open_high):
                return [f"%%c{number(2 * self.radii[-1])} INSIDE"]
            return [*self.words(not above)[:-1], self.words(not above)[-1] + " FAR SIDE"]
        steps = [(s.high_radius, s.low_radius, s.high - s.low) for s in reversed(self.steps)] if above else \
                [(s.low_radius, s.high_radius, s.high - s.low) for s in self.steps]
        through = self.open_low and self.open_high
        if not through and steps[-1][1] < SAME < steps[-1][0] - SAME and len(steps) > 1:
            steps.pop()                  # the drill's tip
        narrow = min(max(near, far) for near, far, _ in steps if abs(near - far) < SAME) if any(
            abs(near - far) < SAME for near, far, _ in steps) else min(max(near, far) for near, far, _ in steps)
        core = next(i for i, (near, far, _) in enumerate(steps) if max(near, far) <= narrow + SAME)
        last = max(i for i, (near, far, _) in enumerate(steps) if max(near, far) <= narrow + SAME)
        size = f"%%c{number(2 * narrow)}"
        if through:
            size += " THRU"
        else:
            size += f" X {number(sum(length for *_, length in steps[:last + 1]))} DEEP"
        front, back = _wider(steps[:core]), _wider([(far, near, length) for near, far, length in reversed(steps[last + 1:])])
        if front == back:
            return [size, *(f"{words} BOTH SIDES" for words in front)]
        return [size, *front, *(f"{words} {'FAR SIDE' if through else 'INSIDE'}" for words in back)]


def _wider(steps) -> list[str]:
    """The wider steps in front of a hole's own size, from the face inwards."""
    words, depth = [], 0.0
    for near, far, length in steps:
        depth += length
        if abs(near - far) < SAME:
            words.append(f"CBORE %%c{number(2 * near)} X {number(depth)} DEEP")
        elif near > far:
            words.append(f"CSK %%c{number(2 * near)} X {number(2 * math.degrees(math.atan2(near - far, length)))}%%d")
    return words


@dataclass
class Slot:
    axis: int
    at: tuple[float, float]              # its middle
    along: tuple[float, float]
    length: float
    width: float
    low: float
    high: float
    open_low: bool
    open_high: bool

    @property
    def radius(self) -> float:
        return self.width / 2

    @property
    def ends(self) -> list[tuple[float, float]]:
        """The middles of its two round ends."""
        reach = (self.length - self.width) / 2
        return [tuple(float(at + side * reach * way) for at, way in zip(self.at, self.along)) for side in (-1, 1)]

    def words(self, above: bool) -> list[str]:
        size = f"SLOT {number(self.length)} X {number(self.width)}"
        if self.open_low and self.open_high:
            return [f"{size} THRU"]
        return [f"{size} X {number(self.high - self.low)} DEEP" + ("" if (self.open_high if above else self.open_low) else " FAR SIDE")]


@dataclass
class Groove:
    """A ring cut into a face, for a seal."""
    axis: int
    at: tuple[float, float]
    low: float
    high: float
    inner: float
    radius: float
    open_low: bool
    open_high: bool

    @property
    def radii(self) -> list[float]:
        return [self.radius]

    @property
    def ends(self) -> list[tuple[float, float]]:
        return [self.at]

    def words(self, above: bool) -> list[str]:
        return [f"GROOVE %%c{number(2 * self.inner)} TO %%c{number(2 * self.radius)} X {number(self.high - self.low)} DEEP"
                + ("" if (self.open_high if above else self.open_low) else " FAR SIDE")]


@dataclass
class Slanted:
    """A hole or groove that goes along none of X, Y and Z. It is described along `way`, from `foot`."""
    thing: Hole | Groove
    foot: np.ndarray
    way: np.ndarray


@dataclass
class Boss:
    """A round outside: a shaft, a pin, a stand-off, or a taper when the two radii differ."""
    axis: int
    at: tuple[float, float]
    low: float
    high: float
    low_radius: float
    high_radius: float

    @property
    def radius(self) -> float:
        return max(self.low_radius, self.high_radius)


@dataclass
class Round:
    """The round corner of a wall, seen along its axis."""
    axis: int
    at: tuple[float, float]
    radius: float
    middle: tuple[float, float]          # the middle of the arc


@dataclass
class Bevel:
    """A chamfer. A straight one is seen along its edge; one around a circle along the circle's axis."""
    axis: int
    middle: tuple[float, float]
    legs: tuple[float, float]
    circle: tuple[tuple[float, float], float] | None = None        # centre and larger radius

    def words(self) -> str:
        a, b = sorted(self.legs)
        return f"{number(a)} X 45%%d" if b - a < SAME else f"{number(self.legs[0])} X {number(self.legs[1])} BEVEL"


@dataclass
class Part:
    low: np.ndarray
    high: np.ndarray
    levels: list[Level] = field(default_factory=list)
    holes: list[Hole] = field(default_factory=list)
    slots: list[Slot] = field(default_factory=list)
    grooves: list[Groove] = field(default_factory=list)
    slanted: list[Slanted] = field(default_factory=list)
    bosses: list[Boss] = field(default_factory=list)
    rounds: list[Round] = field(default_factory=list)
    bevels: list[Bevel] = field(default_factory=list)
    around: dict[float, int] = field(default_factory=dict)       # radius of a round edge that runs around a circle -> how many
    unsaid: int = 0                                              # faces of a shape that a drawing's sizes do not give


@dataclass
class _Face:
    face: object
    surface: BRepAdaptor_Surface
    kind: object
    inward: bool                         # the material is outside of the round face: a hole
    span: float = 0.0                    # radians
    middle: float = 0.0
    ends: tuple[float, float] | None = None      # its `v` there, where that is known better than from its edges


def read(shape) -> Part:
    """The features of one solid."""
    from forma_cad.occt import AncestorMap, as_face, tight

    box = tight(shape)
    part = Part(np.array(box[:3]), np.array(box[3:]))
    faces, explorer = [], TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_FACE)
    while explorer.More():
        face = as_face(explorer.Current())
        explorer.Next()
        surface = BRepAdaptor_Surface(face)
        found = _Face(face, surface, surface.GetType(), False)
        if found.kind in (Surface.GeomAbs_Cylinder, Surface.GeomAbs_Cone):
            of = surface.Cylinder() if found.kind == Surface.GeomAbs_Cylinder else surface.Cone()
            found.inward = (face.Orientation() == TopAbs_REVERSED) == of.Position().Direct()
            u0, u1, _, _ = BRepTools.UVBounds_s(face)
            found.span, found.middle = u1 - u0, (u0 + u1) / 2
        faces.append(found)
    solid = BRepClass3d_SolidClassifier(shape)

    def filled(axis, at, along) -> bool:
        where = np.zeros(3)
        where[list(others(axis))], where[axis] = at, along
        solid.Perform(gp_Pnt(*map(float, where)), 1e-7)
        return solid.State() == TopAbs_IN

    lines: dict[tuple, dict] = {}
    aslant: dict[tuple, list] = {}
    for one in faces:
        if one.kind in (Surface.GeomAbs_Cylinder, Surface.GeomAbs_Cone):
            place = _along_an_axis(one)
            if place is None:
                aslant.setdefault(_slanted_line(one), []).append(one)
            else:
                line = lines.setdefault(place, {"in": [], "out": []})
                line["in" if one.inward else "out"].append(one)
    halves: list[tuple] = []
    for (axis, *at), line in lines.items():
        at = tuple(at)
        steps, arcs = _stretches(line["in"], axis)
        around, round_arcs = _stretches(line["out"], axis)
        part.grooves += _grooves(steps, around, axis, at, filled)
        part.holes += _holes(steps, axis, at, filled)
        for one, low, high in arcs:
            if one.kind == Surface.GeomAbs_Cylinder and abs(one.span - math.pi) < 0.02:
                halves.append((axis, at, one.surface.Cylinder().Radius(), low, high, _middle(one, axis)))
            else:
                _add_round(part, one, axis, at)
        for step in around:
            if abs(step.low_radius - step.high_radius) > SAME and _is_bevel(part, abs(step.low_radius - step.high_radius), step.high - step.low):
                radius = max(step.low_radius, step.high_radius)
                part.bevels.append(Bevel(axis, (at[0] + radius, at[1]), (abs(step.low_radius - step.high_radius), step.high - step.low), (at, radius)))
            else:
                part.bosses.append(Boss(axis, at, step.low, step.high, step.low_radius, step.high_radius))
        for one, _, _ in round_arcs:
            _add_round(part, one, axis, at)
    _pair_up(part, halves, filled)
    if aslant:
        beside = AncestorMap()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_ShapeEnum.TopAbs_EDGE, TopAbs_ShapeEnum.TopAbs_FACE, beside)
        for line, round_faces in aslant.items():
            _add_slanted(part, line, round_faces, beside, solid)
    for boss in part.bosses:
        if abs(boss.low_radius - boss.high_radius) > SAME:
            part.levels += [Level(boss.axis, boss.low), Level(boss.axis, boss.high)]
    balls = {round(corner.radius, 4) for corner in part.rounds}
    for one in faces:
        if one.kind == Surface.GeomAbs_Plane:
            _add_flat(part, one)
        elif one.kind == Surface.GeomAbs_Torus:
            radius = round(one.surface.Torus().MinorRadius(), 4)
            part.around[radius] = part.around.get(radius, 0) + 1
        elif one.kind == Surface.GeomAbs_Sphere:
            if round(one.surface.Sphere().Radius(), 4) not in balls:         # else it is where three round edges meet
                part.unsaid += 1
        elif one.kind not in (Surface.GeomAbs_Cylinder, Surface.GeomAbs_Cone):
            part.unsaid += 1
    part.levels = _once(part)
    return part


# -- round faces --------------------------------------------------------------

def _along_an_axis(one: _Face):
    """(axis, the two other coordinates) of the line that a round face goes around, or None when it is slanted."""
    of = one.surface.Cylinder() if one.kind == Surface.GeomAbs_Cylinder else one.surface.Cone()
    way, at = of.Axis().Direction(), of.Axis().Location()
    way, at = (way.X(), way.Y(), way.Z()), (at.X(), at.Y(), at.Z())
    axis = max(range(3), key=lambda i: abs(way[i]))
    if abs(way[axis]) < 1 - 1e-9:
        return None
    a, b = others(axis)
    return axis, round(at[a], 4) + 0.0, round(at[b], 4) + 0.0


def _slanted_line(one: _Face) -> tuple:
    """(its foot, the point next to the origin; its direction) of a slanted line, the same for all faces around it."""
    of = one.surface.Cylinder() if one.kind == Surface.GeomAbs_Cylinder else one.surface.Cone()
    way, at = of.Axis().Direction(), of.Axis().Location()
    way, at = np.array([way.X(), way.Y(), way.Z()]), np.array([at.X(), at.Y(), at.Z()])
    way = way * np.sign(way[np.argmax(np.abs(way) > 1e-6)])
    return tuple(np.round(at - way * (at @ way), 3) + 0.0), tuple(np.round(way, 6) + 0.0)


def _add_slanted(part: Part, line: tuple, faces: list[_Face], beside, solid) -> None:
    """The holes and grooves around a slanted line, read as if the part stood with that line along Z."""
    from forma_cad.occt import as_face

    foot, way = (np.array(values) for values in line)
    upright = gp_Trsf()
    upright.SetTransformation(gp_Ax3(gp_Pnt(*map(float, foot)), gp_Dir(*map(float, way))))
    back = upright.Inverted()

    def filled(_, at, along) -> bool:
        solid.Perform(gp_Pnt(float(at[0]), float(at[1]), float(along)).Transformed(back), 1e-7)
        return solid.State() == TopAbs_IN

    sides = {True: [], False: []}
    for one in faces:
        face = as_face(one.face.Moved(TopLoc_Location(upright)))
        sides[one.inward].append(_Face(face, BRepAdaptor_Surface(face), one.kind, one.inward, one.span, one.middle, _ends(one, beside, foot, way)))
    steps, arcs = _stretches(sides[True], 2)
    around, round_arcs = _stretches(sides[False], 2)
    grooves = _grooves(steps, around, 2, (0.0, 0.0), filled)
    for wide in steps:                           # where the drill comes out beside its sink both reach the face: the wider one counts
        for narrow in steps:
            if max(wide.low_radius, wide.high_radius) > max(narrow.low_radius, narrow.high_radius) + SAME:
                if wide.low - SAME < narrow.low < wide.high < narrow.high:
                    narrow.low = wide.high
                elif narrow.low < wide.low < narrow.high < wide.high + SAME:
                    narrow.high = wide.low
    part.slanted += [Slanted(thing, foot, way) for thing in (*_holes(steps, 2, (0.0, 0.0), filled), *grooves)]
    part.unsaid += len(around) + len(arcs) + len(round_arcs)


def _holes(steps: list[Step], axis: int, at, filled) -> list[Hole]:
    reach = 0.01
    return [Hole(axis, at, stack, not filled(axis, at, stack[0].low - reach), not filled(axis, at, stack[-1].high + reach))
            for stack in _stacks(steps, lambda along: filled(axis, at, along))]


def _grooves(steps: list[Step], around: list[Step], axis: int, at, filled) -> list[Groove]:
    """Takes out of `steps` and `around` each wall outside that stands around a wall inside of the same height."""
    found = []
    for outer in list(steps):
        inner = next((step for step in around if step.high_radius < outer.high_radius - SAME and step.low_radius < outer.low_radius - SAME
                      and abs(step.low - outer.low) < 2e-3 and abs(step.high - outer.high) < 2e-3
                      and abs(step.low_radius - step.high_radius) < SAME and abs(outer.low_radius - outer.high_radius) < SAME), None)
        if inner is None:
            continue
        between = (at[0] + (inner.low_radius + outer.low_radius) / 2, at[1])
        ends = [not filled(axis, between, outer.low - 0.01), not filled(axis, between, outer.high + 0.01)]
        if ends[0] != ends[1]:
            steps.remove(outer)
            around.remove(inner)
            found.append(Groove(axis, at, outer.low, outer.high, inner.low_radius, outer.low_radius, *ends))
    return found


def _ends(one: _Face, beside, foot, way) -> tuple[float, float]:
    """Where a round face ends, as its `v`: on the axis, for an end in a curved face is not equally far all around."""
    from forma_cad.occt import as_edge, as_face, items

    _, _, v0, v1 = BRepTools.UVBounds_s(one.face)

    def height(v: float) -> float:
        point = one.surface.Value(one.middle, v)
        return float((np.array([point.X(), point.Y(), point.Z()]) - foot) @ way)

    slope = (height(v1) - height(v0)) / (v1 - v0)
    axis = Geom_Line(gp_Pnt(*map(float, foot)), gp_Dir(*map(float, way)))
    lines, explorer = [], TopExp_Explorer(one.face, TopAbs_ShapeEnum.TopAbs_EDGE)
    while explorer.More():
        edge = as_edge(explorer.Current())
        explorer.Next()
        curve = BRepAdaptor_Curve2d(edge, one.face)
        points = np.array([(point.X(), point.Y()) for point in map(curve.Value, np.linspace(curve.FirstParameter(), curve.LastParameter(), 33))])
        if np.ptp(points[:, 0]) > 1e-6:          # else it runs along the face
            lines.append((edge, points[np.argsort(points[:, 0])]))
    ends = {False: [], True: []}
    for edge, points in lines:
        (around, v), where = points[16], float(np.mean(points[:, 1]))
        others = [np.interp(around, *line.T) for _, line in lines if line is not points and line[0, 0] <= around <= line[-1, 0]]
        high = any(other < v for other in others) if others else v > (v0 + v1) / 2
        if np.ptp(points[:, 1]) > 1e-6:
            crossed = []
            for face in items(beside.FindFromKey(edge)) if beside.Contains(edge) else ():
                if not face.IsSame(one.face):
                    meeting = GeomAPI_IntCS(axis, BRep_Tool.Surface_s(as_face(face)))
                    crossed += [v0 + (float((np.array([p.X(), p.Y(), p.Z()]) - foot) @ way) - height(v0)) / slope
                                for p in (meeting.Point(i + 1) for i in range(meeting.NbPoints() if meeting.IsDone() else 0))]
            where = min(crossed, key=lambda at: abs(at - where), default=where)
        ends[high].append(where)
    return min(ends[False], default=v0), max(ends[True], default=v1)


def _stretches(faces: list[_Face], axis: int):
    """The faces around one line as full stretches [Step], and the arcs that do not go all the way around."""
    from forma_cad.occt import tight

    pieces = []
    for one in faces:
        v0, v1 = one.ends or BRepTools.UVBounds_s(one.face)[2:]
        ends = []
        for v in (v0, v1):
            point = one.surface.Value(one.middle, v)
            radius = one.surface.Cylinder().Radius() if one.kind == Surface.GeomAbs_Cylinder else _radius_at(one, v)
            ends.append(((point.X(), point.Y(), point.Z())[axis], radius))
        (low, low_radius), (high, high_radius) = sorted(ends)
        if one.kind == Surface.GeomAbs_Cylinder and one.span < FULL and not one.ends:         # its ends may be cut off on a slant
            box = tight(one.face)
            low, high = box[axis], box[axis + 3]
        pieces.append((low, high, low_radius, high_radius, one))
    pieces.sort(key=lambda piece: piece[:4])
    steps, arcs = [], []
    while pieces:
        low, high, low_radius, high_radius, one = pieces.pop(0)
        beside = [piece for piece in pieces if piece[0] < high - SAME and piece[1] > low + SAME
                  and abs(piece[2] - low_radius) < SAME and abs(piece[3] - high_radius) < SAME]
        if sum(piece[4].span for piece in beside) + one.span > OPEN:
            pieces = [piece for piece in pieces if not any(piece is other for other in beside)]
            steps.append(Step(min(low, *(p[0] for p in beside)) if beside else low, max(high, *(p[1] for p in beside)) if beside else high,
                              low_radius, high_radius))
        else:
            arcs.append((one, low, high))
    return steps, arcs


def _radius_at(one: _Face, v: float) -> float:
    cone = one.surface.Cone()
    return abs(cone.RefRadius() + v * math.sin(cone.SemiAngle()))


def _stacks(steps: list[Step], filled) -> list[list[Step]]:
    """Steps that one drill or cutter goes through in one go: with no material between them."""
    stacks: list[list[Step]] = []
    for step in sorted(steps, key=lambda s: (s.low, s.high)):
        if stacks:
            before = stacks[-1][-1]
            if step.low <= before.high + SAME or not filled((before.high + step.low) / 2):
                same = abs(before.high_radius - step.low_radius) < SAME and abs(step.low_radius - step.high_radius) < SAME \
                    and abs(before.low_radius - before.high_radius) < SAME
                if same:
                    before.high = max(before.high, step.high)
                else:
                    if step.low > before.high + SAME:
                        step.low = before.high
                    stacks[-1].append(step)
                continue
        stacks.append([step])
    return stacks


def _middle(one: _Face, axis: int) -> tuple[float, float]:
    """The middle of an arc, across its axis."""
    _, _, v0, v1 = BRepTools.UVBounds_s(one.face)
    point = one.surface.Value(one.middle, (v0 + v1) / 2)
    at = point.X(), point.Y(), point.Z()
    return tuple(at[i] for i in others(axis))


def _add_round(part: Part, one: _Face, axis: int, at) -> None:
    if one.kind == Surface.GeomAbs_Cone:
        part.unsaid += 1
        return
    radius, middle = one.surface.Cylinder().Radius(), _middle(one, axis)
    if not any(r.axis == axis and abs(r.radius - radius) < SAME and math.dist(r.at, at) < 1e-3 for r in part.rounds):       # else another piece of it
        part.rounds.append(Round(axis, at, radius, middle))


def _pair_up(part: Part, halves: list[tuple], filled) -> None:
    """Two half circles that look away from each other are the ends of a slot."""
    while halves:
        axis, at, radius, low, high, middle = halves.pop(0)
        away = np.subtract(middle, at) / radius
        for other in halves:
            apart = np.subtract(at, other[1])
            length = float(np.linalg.norm(apart))
            if other[0] == axis and abs(other[2] - radius) < SAME and abs(other[3] - low) < SAME and abs(other[4] - high) < SAME \
                    and length > SAME and np.dot(apart / length, away) > 1 - 1e-6 \
                    and np.dot(np.subtract(other[5], other[1]) / radius, away) < -1 + 1e-6:
                halves.remove(other)
                centre = tuple(map(float, np.add(at, other[1]) / 2))
                part.slots.append(Slot(axis, centre, tuple(map(float, away)), length + 2 * radius, 2 * radius, low, high,
                                       not filled(axis, centre, low - 0.01), not filled(axis, centre, high + 0.01)))
                break
        else:
            if not any(r.axis == axis and abs(r.radius - radius) < SAME and math.dist(r.at, at) < 1e-3 for r in part.rounds):
                part.rounds.append(Round(axis, at, radius, middle))


# -- flat faces ---------------------------------------------------------------

def _is_bevel(part: Part, *legs: float) -> bool:
    return max(legs) <= min(15.0, 0.2 * float(np.min(part.high - part.low)) + 1.0)


def _add_flat(part: Part, one: _Face) -> None:
    from forma_cad.occt import tight

    way = one.surface.Plane().Axis().Direction()
    way = np.array([way.X(), way.Y(), way.Z()])
    if one.face.Orientation() == TopAbs_REVERSED:
        way = -way
    if not one.surface.Plane().Position().Direct():
        way = -way
    box = np.array(tight(one.face))
    low, high = box[:3], box[3:]
    level = [i for i in range(3) if abs(way[i]) < 1e-9]
    if len(level) < 2 and _circles(one):         # the end of something round, not a slope
        part.unsaid += not any(abs(way @ slanted.way) > 1 - 1e-6 for slanted in part.slanted)
    elif len(level) == 2:
        axis = next(i for i in range(3) if i not in level)
        if not (_is_floor(part, one, axis, low, high) or _is_slot_side(part, axis, low, high)):
            part.levels.append(Level(axis, float(low[axis])))
    elif len(level) == 1:
        along, (a, b) = level[0], others(level[0])
        legs = float(high[a] - low[a]), float(high[b] - low[b])
        if _is_slot_side(part, None, low, high, along):
            return
        if _is_bevel(part, *legs):
            middle = ((low[a] + high[a]) / 2, (low[b] + high[b]) / 2)
            if not any(bevel.axis == along and math.dist(bevel.middle, middle) < 1e-3 for bevel in part.bevels):
                part.bevels.append(Bevel(along, middle, legs))
        else:
            part.levels += [Level(axis, float(at), along) for axis in (a, b) for at in (low[axis], high[axis])]
    else:
        part.unsaid += 1


def _is_floor(part: Part, one: _Face, axis: int, low, high) -> bool:
    """The end of a hole or of a slot: its depth is in the note."""
    a, b = others(axis)
    for slot in part.slots:
        if slot.axis == axis and (abs(low[axis] - slot.low) < SAME or abs(low[axis] - slot.high) < SAME):
            reach = [slot.width / 2 + abs(way) * (slot.length - slot.width) / 2 for way in slot.along]
            if np.allclose([low[a], low[b], high[a], high[b]], [slot.at[0] - reach[0], slot.at[1] - reach[1], slot.at[0] + reach[0], slot.at[1] + reach[1]], atol=1e-3):
                return True
    circles = _circles(one)
    if len(circles) != 1:
        return False
    (*centre, radius), = circles
    return any(hole.axis == axis and math.dist(hole.at, (centre[a], centre[b])) < 2e-3 and any(abs(r - radius) < 2e-3 for r in hole.radii)
               and hole.low - SAME < low[axis] < hole.high + SAME for hole in (*part.holes, *part.grooves))


def _circles(one: _Face) -> set[tuple[float, float, float, float]]:
    """The circles around a flat face: centre and radius. None when anything else is around it."""
    circles, wire = set(), BRepTools_WireExplorer(BRepTools.OuterWire_s(one.face))
    while wire.More():
        curve = BRepAdaptor_Curve(wire.Current())
        wire.Next()
        if curve.GetType() != Curve.GeomAbs_Circle:
            return set()
        centre = curve.Circle().Location()
        circles.add(tuple(round(value, 3) for value in (centre.X(), centre.Y(), centre.Z(), curve.Circle().Radius())))
    return circles


def _is_slot_side(part: Part, axis, low, high, along=None) -> bool:
    """The straight side between a slot's two round ends: its place follows from the slot's width."""
    for slot in part.slots:
        if axis == slot.axis or along is not None and along != slot.axis:
            continue
        a, b = others(slot.axis)
        middle = np.array([(low[a] + high[a]) / 2 - slot.at[0], (low[b] + high[b]) / 2 - slot.at[1]])
        across = np.array([-slot.along[1], slot.along[0]])
        if abs(abs(middle @ across) - slot.width / 2) < 1e-3 and abs(middle @ np.array(slot.along)) < 1e-3 \
                and low[slot.axis] > slot.low - SAME and high[slot.axis] < slot.high + SAME:
            return True
    return False


def _once(part: Part) -> list[Level]:
    """Each place one time, without the outermost: those are the size of the whole. A flat face goes before a corner."""
    kept: list[Level] = []
    for level in sorted(part.levels, key=lambda level: (level.axis, level.seen is not None, level.at)):
        near = [part.low[level.axis], part.high[level.axis], *(other.at for other in kept if other.axis == level.axis)]
        if all(abs(level.at - at) > 1e-3 for at in near):
            kept.append(level)
    return kept
