# GaryCAD maker: knob
from math import cos, pi, radians, sin, sqrt, tan

from build123d import *

shape = "grips"  # Style
across = 36  # Across
height = 18  # Tall
count = 10  # How many grips
top = "flat"  # Top
pointer = "line"  # Pointer
two = False  # Pointer in a second colour
words = ""  # Words or a sign on top
numbers = 10  # Numbers up to
hold = "d"  # What it goes on
shaft = 6  # Shaft
flat = 1.5  # Flat side, how much is cut away
teeth = 18  # Teeth of the shaft
deep = 12  # How deep the shaft goes in
screw = "M5"  # Screw
side = "none"  # Screw from the side
turn = 0  # Turn the pointer
piece = "knob"

NUTS = {"M3": (3.4, 5.5, 2.4), "M4": (4.5, 7, 3.2), "M5": (5.5, 8, 4.7), "M6": (6.6, 10, 5.2), "M8": (9, 13, 6.8)}  # hole, across the flats, height
INSERTS = {"M3": (4.0, 5.7), "M4": (5.6, 8.1), "M5": (6.4, 9.5), "M6": (8.0, 12.7), "M8": (9.7, 12.7)}  # hole, length
SIDE = 2.5  # an M3 screw from the side cuts its own thread in this
ROOM, MARK = 0.15, 1.2  # round a shaft for a firm push, and how deep a pointer lies
UP = (Align.CENTER, Align.CENTER, Align.MIN)

R, on_shaft = across / 2, hold in ("round", "d", "square", "spline", "through")
hole, flats, nut = NUTS[screw]
insert, length = INSERTS[screw]
# The radius of what is taken out of the middle.
middle = {"nut": (flats + 0.3) / sqrt(3), "insert": insert / 2, "square": (shaft / 2 + ROOM) * sqrt(2)}.get(hold, shaft / 2 + ROOM)
what = {"nut": f"A nut for {screw}", "insert": f"An insert for {screw}"}.get(hold, f"A shaft of {shaft:g} mm")
dish, dome = min(1.6, height / 8), min(0.16 * R, height / 5)
crown = height - (dish if top == "dished" else 0)  # the middle of the top


def lobed(n, tip, valley, radius):
    """n round tips and n round valleys that run into each other. The first tip points to the back."""
    out = radius - tip
    away = out * cos(pi / n) + sqrt((tip + valley) ** 2 - (out * sin(pi / n)) ** 2)
    at = lambda far, turn: Vector(far * cos(turn), far * sin(turn))
    edges = []
    for i in range(n):
        a = pi / 2 + 2 * pi * i / n
        one, low, next_ = at(out, a), at(away, a + pi / n), at(out, a + 2 * pi / n)
        before = at(away, a - pi / n)
        edges.append(ThreePointArc(one + (before - one).normalized() * tip, at(radius, a), one + (low - one).normalized() * tip))
        edges.append(ThreePointArc(one + (low - one).normalized() * tip, at(away - valley, a + pi / n), next_ + (low - next_).normalized() * tip))
    return make_face(edges), away - valley


def fluted(radius, n, bite):
    """A circle with round grooves, and soft corners where a groove begins."""
    r = min(0.27 * 2 * pi * radius / n, 6)
    bite = min(bite, 1.2 * r)  # deeper than wide, a groove is a hole
    face = Circle(radius) - [Rot(0, 0, 90 + 360 * (i + 0.5) / n) * Pos(radius + r - bite, 0) * Circle(r) for i in range(n)]
    return fillet(face.vertices(), min(0.8, bite / 2)), radius - bite


def knurled(radius):
    n = max(24, round(2 * pi * radius / 2.4))
    low = radius - 0.8
    points = [((radius if i % 2 == 0 else low) * cos(pi * i / n + pi / 2), (radius if i % 2 == 0 else low) * sin(pi * i / n + pi / 2)) for i in range(2 * n)]
    return make_face(Polyline(*points, close=True)), low


def eased(body, edges, *sizes, by=fillet):
    """Rounds these edges by the first size that goes."""
    for size in sizes:
        try:
            soft = by(edges(body), size)
            if soft.is_valid and len(soft.solids()) == 1:
                return soft
        except Exception:
            pass
    raise ValueError("These sizes leave no room for round edges. Make it wider or taller")


def under(lift=0.0):
    """Everything below the top, wider than the knob: `lift` moves it up or down."""
    if top == "domed":
        ball = (R * R + dome * dome) / (2 * dome)
        return Pos(0, 0, height - ball + lift) * Rot(90, 0, 0) * Sphere(ball)  # on its side: its poles and seam stay out of the top
    return Pos(0, 0, lift - 1) * Cylinder(2 * across, crown + 1, align=UP)


def rim(body):
    return [edge for edge in body.edges() if edge.bounding_box().min.Z > height - (dome + 0.2 if top == "domed" else 0.2)]


def grip(face, radius, low=0.0, most=2.4):
    """An outline pulled up to the top and rounded there."""
    body = extrude(Pos(0, 0, low) * face, height - low)
    if top == "domed":
        body = body & under()
    curve = min(most, height / 6, radius / 6)
    return eased(body, rim, curve, 0.7 * curve, 0.5 * curve, 0.4)


def foot(body):
    return eased(body, lambda one: one.edges().group_by(Axis.Z)[0], 0.6, 0.4, by=chamfer)


def gen_body():
    """The knob without its hole, how much room there is round the middle, and how far a pointer may go out."""
    least, most = {"grips": (6, 24), "star": (4, 12), "wheel": (12, 40)}.get(shape, (0, 99))
    if not least <= count <= most:
        raise ValueError(f"This style takes {least} to {most} grips")
    if shape == "grips":
        face, inner = fluted(R, count, R / 7)
    elif shape == "knurl":
        face, inner = knurled(R)
    elif shape == "star":
        tip = min(0.2 * across, 0.75 * R * sin(pi / count))
        face, inner = lobed(count, tip, 0.9 * tip, R)
    elif shape == "lobes":
        face, inner = lobed(3, 0.36 * R, 0.95 * R, R)
    elif shape == "wheel":
        tip = 0.5 * R * sin(pi / count)
        face, inner = lobed(count, 1.05 * tip, 1.05 * tip, R)
    elif shape == "skirt":
        inner = 0.6 * R
        if across < 30:
            raise ValueError("Numbers need a knob at least 30 mm across")
        plate = 3 + height / 20
        body = grip(fluted(inner, max(8, round(inner / 1.5)), min(1.6, inner / 8))[0], inner, plate - 0.5, 0.7)
        ring = extrude(Circle(R), plate)
        ring = foot(fillet(ring.edges().group_by(Axis.Z)[-1], 1))
        return ring + body, inner - min(1.6, inner / 8) - 0.6, inner
    elif shape == "bar":
        wide = max(0.3 * across, 2 * middle + 4)
        if wide > 0.62 * across:
            raise ValueError(f"{what} needs a bar knob at least {wide / 0.62:.0f} mm across")
        base = 0.3 * height
        disc = extrude(Circle(R), base)
        disc = foot(eased(disc, lambda one: one.edges().group_by(Axis.Z)[-1], min(2, 0.4 * base), 0.4))
        # Round behind, and narrower to the front, so that a hand feels where it points.
        nose = 0.62 * wide / 2
        plan = make_hull(Pos(0, -(R - wide / 2 - 1)) * Circle(wide / 2).edges() + Pos(0, R - nose - 0.6) * Circle(nose).edges())
        return disc + grip(plan, wide, base - 0.5), wide / 2, R - 1
    else:  # turned, a little narrower at the top
        slim, high = R - height * tan(radians(4)), height - (dome if top == "domed" else 0)
        side = Polyline((0, 0), (R - 0.6, 0), (R, 0.6), (slim, high))
        over = RadiusArc((slim, high), (0, height), -(slim ** 2 + dome ** 2) / (2 * dome)) if top == "domed" else Line((slim, high), (0, height))
        plan = make_face(side + over + Line((0, height), (0, 0)))
        plan = fillet(plan.vertices().sort_by(lambda one: abs(one.X - slim) + abs(one.Y - high))[0], min(3, height / 5, R / 5))
        return revolve(Plane.XZ * plan, Axis.Z), slim, slim
    if shape == "knurl":  # a cone takes the ends of the ridges away
        body = extrude(face, height)
        if top == "domed":
            body = body & under()
        cap = 1.4
        turned = Polyline((0, 0), (R - cap + 0.2, 0), (R + 0.01, cap), (R + 0.01, height - cap - (dome if top == "domed" else 0)), (R - cap - 1, height - (dome if top == "domed" else 0) + 1), (R - cap - 1, 2 * height), (0, 2 * height), close=True)
        body = body & revolve(Plane.XZ * make_face(turned), Axis.Z)
    else:
        body = foot(grip(face, inner, most=max(1.3, R / 14) if shape == "grips" else tip if shape == "wheel" else max(2.4, R / 8)))  # no rounder than a tooth
    return body, inner, inner + 0.5 if shape == "wheel" else R  # the pointer of a wheel ends before the valleys


def bore():
    """What is taken out for the shaft, from below, with a wider mouth to start in."""
    r, high = shaft / 2 + ROOM, 3 * height if hold == "through" else deep
    if hold == "square":
        plan, mouth = Rectangle(2 * r, 2 * r), Rectangle(2 * r + 1, 2 * r + 1)
    elif hold == "spline":  # grooves of 90 degrees, as the usual knurl has
        low = r - 0.42 * pi * r / teeth * 1.05
        plan = make_face(Polyline(*[((r if i % 2 else low) * cos(pi * i / teeth), (r if i % 2 else low) * sin(pi * i / teeth)) for i in range(2 * teeth)], close=True))
        mouth = Circle(r + 0.5)
    else:
        plan, mouth = Circle(r), Circle(r + 0.5)
        if hold == "d":
            keep = Pos(0, r - flat - ROOM) * Rectangle(4 * r, 4 * r, align=(Align.CENTER, Align.MAX))
            plan, mouth = plan & keep, mouth & Pos(0, 0.5) * keep
    return extrude(plan, high) + extrude(mouth, 0.5, taper=44.9)


def marks(cut=False):
    """The pointer, as a solid that stands in the top. To cut with, it goes on above it: two faces on one another do not cut."""
    outer = plain - 0.4 if top == "dished" else gone[1] - min(max(2.4, R / 8), height / 6, gone[1] / 6) - 0.6
    start = max(middle + 1.5 if hold in ("nut", "through") else 0.12 * R, 0.6 * plain + 0.8 if words else 0)
    if outer - start < 2.5:
        raise ValueError("There is no room for a pointer. Take it away, or make the knob wider")
    if pointer == "dot":
        r = min(max(1.6, 0.09 * R), (outer - start) / 2)
        plan = Pos(0, outer - r) * Circle(r)
    elif pointer == "arrow":
        long = min(outer - start, 0.3 * R + 2)
        plan = Pos(0, outer - long) * fillet(make_face(Polyline((-0.45 * long, 0), (0.45 * long, 0), (0, long), close=True)).vertices(), 0.4)
    else:
        plan = Pos(0, (start + outer) / 2) * SlotOverall(outer - start, max(1.5, 0.09 * R), rotation=90)
    tall = extrude(plan, 2 * height)
    if cut:
        return tall - under(-MARK)
    return tall & (under(0.8) - under(-0.5)) if pointer == "arrow" else tall & (under() - under(-MARK))


def letters(text, size, down=0.6):
    from forma_cad.lettering import solid
    return Compound(solid({"text": text, "letter_height": size, "depth": down}, cut=True))


def gen_step():
    global gone, plain
    body, room, out = gen_body()
    plain = room - (3.4 if top == "dished" else 1.8) - (dish if top == "dished" else 0)  # radius of the even part of the top
    if top == "dished":  # a shallow floor inside a round rim, with a slope down to it
        if shape in ("bar", "lobes"):
            raise ValueError("This style has no room for a dished top. Take a flat or a domed one")
        low = plain + dish
        if plain < 3:
            raise ValueError("A dished top needs a wider knob")
        cut = Pos(0, 0, crown) * Cone(low - dish, low + 0.01, dish + 0.01, align=UP)
        body -= cut
    gone = room, out
    over = crown - (MARK if pointer in ("line", "dot") else 0)
    if hold == "nut" and height < nut + 3.4 + (height - crown):
        raise ValueError(f"{what} needs a knob at least {nut + 3.4 + height - crown:.0f} mm tall")
    if hold == "insert" and crown < length + 3:
        raise ValueError(f"{what} needs a knob at least {length + 3 + height - crown:.0f} mm tall")
    if on_shaft and hold != "through" and crown < deep + 2:
        raise ValueError(f"A shaft that goes {deep:g} mm in needs a knob at least {deep + 2 + height - crown:.0f} mm tall")
    if hold == "d" and flat > 0.6 * shaft:
        raise ValueError(f"The flat side takes too much of the shaft: at most {0.6 * shaft:.1f} mm")
    if room - middle < 1.6:
        raise ValueError(f"{what} needs a wider knob")

    around = Rot(0, 0, -turn)
    mark = around * marks(cut=piece != "mark" and pointer != "arrow") if pointer != "none" else None
    if piece == "mark":
        return mark
    if shape == "skirt":
        size, ring = min(0.23 * R, 7), 0.8 * R
        body -= [around * Rot(0, 0, 150 - 300 * i / numbers) * Pos(0, ring, 3 + height / 20) * one
                 for i in range(numbers + 1) for one in letters(str(i), size).solids()]
    if words and top != "domed" and hold not in ("nut", "through"):
        size = letters(words, 10).bounding_box().size
        size = min(20 * plain * (0.6 if mark else 0.95) / sqrt(size.X ** 2 + size.Y ** 2), 12)
        if size < 2.5:
            raise ValueError("The words are too long for this knob. Take fewer letters, or make it wider")
        body -= [around * Pos(0, 0, crown) * one for one in letters(words, size).solids()]
    if mark is not None:
        body = body + mark if pointer == "arrow" else body - mark
    if hold == "nut":  # the screw comes from below and pulls the nut into the knob
        body -= Cylinder(hole / 2, 3 * height)
        body -= Pos(0, 0, crown - nut - 0.4) * extrude(RegularPolygon((flats + 0.3) / 2, 6, major_radius=False), height)
    elif hold == "insert":  # goes in from below
        body -= Cylinder(insert / 2, length + 1, align=UP) + Cone(insert / 2 + 0.5, insert / 2, 0.5, align=UP)
    else:
        body -= bore()
        if side == "M3" and hold != "through":  # pointed on top, as a lying round hole sags there
            drop = Circle(SIDE / 2) + Rot(0, 0, 45) * Pos(SIDE / 4, SIDE / 4) * Rectangle(SIDE / 2, SIDE / 2)
            body -= Pos(0, 0, deep / 2) * Rot(-90, 0, 0) * Rot(0, 0, 180) * extrude(drop, across)
    return body
