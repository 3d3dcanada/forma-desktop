# GaryCAD maker: clip
# It prints lying on its side: no supports, and the layers run round the cable.
from math import sqrt

from build123d import *

style = "comb"  # Style
cable = 6  # Cable across
count = 5  # How many cables
wide = 12  # Wide
screw = "M3"  # Screws
piece = "clip"

HOLES = {"M3": (3.4, 6.72), "M4": (4.5, 8.96), "M5": (5.5, 11.2)}  # through, and the flat head
hole, head = HOLES[screw]
sink = (head - hole) / 2
WALL = max(2, cable / 8)
base = max(3, sink + 1.2)
r = cable / 2 + 0.2


def soft(plan, out, into):
    """Rounds the corners that stand out, and the hollow ones."""
    return offset(offset(offset(plan, -out), out + into), -into)


def comb():
    """A strip with round beds. The neck is narrower than the cable, so that a cable clicks in."""
    each = cable + 0.4 + 2 * WALL
    ears = head + 5
    long, high = count * each + 2 * ears, base + cable * 0.95 + 1
    plan = Rectangle(long, base, align=(Align.CENTER, Align.MIN)) + Rectangle(count * each, high, align=(Align.CENTER, Align.MIN))
    for i in range(count):
        x = (i - (count - 1) / 2) * each
        neck = 0.84 * cable / 2
        plan -= Pos(x, base + r) * Circle(r)
        plan -= Pos(x, 0) * make_face(Polyline((-neck, base + r), (neck, base + r), (neck, high - 0.6), (neck + 0.8, high + 0.1), (-neck - 0.8, high + 0.1), (-neck, high - 0.6), close=True))
    return soft(plan, 0.55, 0.3), [s * (long / 2 - ears / 2) for s in (-1, 1)]


def saddle():
    """A bridge over the cables, with an ear on each side."""
    inside = count * cable + 0.4
    ear = head + 5
    long = inside + 2 * WALL + 2 * ear
    flat = lambda w, h: Rectangle(w, h, align=(Align.CENTER, Align.MIN))
    over = lambda w, h: flat(w, h - w / 2) + (Pos(0, h - w / 2) * Circle(w / 2) & flat(w, h))
    if count == 1:
        plan = over(inside + 2 * WALL, cable + 0.2 + WALL) + Rectangle(long, base, align=(Align.CENTER, Align.MIN))
        plan = soft(plan, 0.8, 1.5) - over(inside, cable + 0.2)
    else:
        plan = Rectangle(inside + 2 * WALL, cable + 0.2 + WALL, align=(Align.CENTER, Align.MIN)) + Rectangle(long, base, align=(Align.CENTER, Align.MIN))
        plan = soft(plan, min(1.2, base / 2 - 0.1), 1.5)
        plan -= fillet(Rectangle(inside, cable + 0.2, align=(Align.CENTER, Align.MIN)).vertices().sort_by(Axis.Y)[-2:], min(1.5, cable / 3))
    # Its feet stay flat on the wall.
    plan += [Pos(s * (inside / 2 + WALL / 2 + ear / 2), 0) * Rectangle(WALL + ear - 2, base / 2, align=(Align.CENTER, Align.MIN)) for s in (-1, 1)]
    return plan, [s * (long / 2 - ear / 2) for s in (-1, 1)]


def snap():
    """Open rings on one foot: a cable goes in from above and stays."""
    each = cable + 0.4 + 2 * WALL + 1
    ears = head + 5
    long = count * each + 2 * ears
    plan = Rectangle(long, base, align=(Align.CENTER, Align.MIN))
    for i in range(count):
        plan += Pos((i - (count - 1) / 2) * each, base + r) * Circle(r + WALL)
    plan = soft(plan, 0.5, 0.45)
    for i in range(count):
        at = Pos((i - (count - 1) / 2) * each, base + r)
        plan -= at * Circle(r)
        plan -= at * make_face(Polyline((0, 0), (2 * r, 2.6 * r), (-2 * r, 2.6 * r), close=True))
    return soft(plan, 0.5, 0), [s * (long / 2 - ears / 2) for s in (-1, 1)]


def gen_step():
    if wide < head + 3:
        raise ValueError(f"{screw} needs a clip at least {head + 3:.0f} mm wide")
    plan, screws = {"comb": comb, "saddle": saddle, "snap": snap}[style]()
    body = extrude(plan, wide)
    for size in (0.8, 0.5, 0.3):
        try:
            eased = chamfer(body.edges().group_by(Axis.Z)[0] + body.edges().group_by(Axis.Z)[-1], size)
            if eased.is_valid and len(eased.solids()) == 1:
                body = eased
                break
        except Exception:
            continue
    else:
        raise ValueError("These sizes leave no room for round edges. Make it wider")
    drop = Circle(hole / 2) + Rot(0, 0, 45) * Pos(hole / 4, hole / 4) * Rectangle(hole / 2, hole / 2)
    for x in screws:
        at = Pos(x, 0, wide / 2) * Rot(-90, 0, 0) * Rot(0, 0, 180)
        body -= at * extrude(drop, 3 * base, both=True)
        body -= at * Pos(0, 0, base - sink) * Cone(hole / 2, head / 2, sink, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return Rot(0, 0, 180) * body  # with its front to the front
