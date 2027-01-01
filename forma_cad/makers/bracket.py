# GaryCAD maker: bracket
from build123d import *

style = "corner"  # Style
width = 40  # Width
foot = 50  # Length of the foot
height = 60  # Height
thick = 5  # Thickness
rib = True  # Rib in the corner
screw = "M5"  # Screws
holes = "countersunk"  # Holes
piece = "bracket"

SIZES = {  # through the plate, room for the head, the flat head, the hole and the length of an insert
    "M3": (3.4, 5.5, 6.72, 4.0, 5.7), "M4": (4.5, 7, 8.96, 5.6, 8.1), "M5": (5.5, 8.5, 11.2, 6.4, 9.5),
    "M6": (6.6, 10, 13.44, 8.0, 12.7), "M8": (9, 13, 17.92, 9.7, 12.7)}
UP = (Align.CENTER, Align.MIN, Align.MIN)


def broken(body, edges, *sizes):
    """Takes the sharp edge off, by the first size that goes."""
    for size in sizes:
        try:
            soft = chamfer(edges, size)
            if soft.is_valid and len(soft.solids()) == 1:
                return soft
        except Exception:
            pass
    return body


def flat_plate():
    """A strip that joins two things: round corners, and holes along it."""
    through, head, flat, insert, length = SIZES[screw]
    hole, around = {"plain": (through, head), "countersunk": (through, flat), "insert": (insert, insert + 5)}[holes]
    sink = (flat - through) / 2 if holes == "countersunk" else 0
    plate = max(thick, length if holes == "insert" else sink + 1.2)
    if width < around + 5:
        raise ValueError(f"{screw} needs a plate at least {around + 5:.0f} mm wide")
    if height < 2 * around + 12:
        raise ValueError(f"{screw} needs a plate at least {2 * around + 12:.0f} mm high")
    body = extrude(RectangleRounded(width, height, min(8, width / 3)), plate)
    body = chamfer(body.edges().group_by(Axis.Z)[0] + body.edges().group_by(Axis.Z)[-1], 0.8)
    across = [-1, 1] if width >= 2 * around + 14 else [0]
    count = max(2, 2 * int((height + 6) / (2 * (around + 22))) or 2)
    x, first = (width - around) / 2 - 3, (height - around) / 2 - 3
    for a in across:
        for i in range(count):
            at = Pos(a * x, first - 2 * first * i / (count - 1), plate)
            body -= at * Cylinder(hole / 2, 3 * plate)
            if sink:
                body -= at * Pos(0, 0, -sink / 2) * Cone(hole / 2, flat / 2, sink)
    return body


def gen_step():
    if style == "plate":
        return flat_plate()
    through, head, flat, insert, length = SIZES[screw]
    hole, around = {"plain": (through, head), "countersunk": (through, flat), "insert": (insert, insert + 5)}[holes]
    sink = (flat - through) / 2 if holes == "countersunk" else 0
    # The plates are at least as thick as the screw or the insert needs.
    plate = max(thick, length if holes == "insert" else sink + 1.2)
    web = max(3, 0.7 * thick)
    ribbed = rib or style == "shelf"
    if width < around + 3:
        raise ValueError(f"{screw} needs a bracket at least {around + 3:.0f} mm wide")
    if min(foot, height) < plate + around + 8:
        raise ValueError(f"{screw} needs plates at least {plate + around + 8:.0f} mm long")

    pair = width >= web + 2 * (around + 3) or not ribbed and width >= 2 * (around + 6)
    across = [-(width + web) / 4, (width + web) / 4] if pair else [0]
    # Bent from one strip: hollow inside the bend, taken off at 45 degrees outside it, and every edge broken.
    bend, off = min(3, plate / 2), min(3, plate / 2)
    side = Polyline((0, off), (off, 0), (foot, 0), (foot, plate), (plate + bend, plate), (plate, plate + bend), (plate, height), (0, height), close=True)
    body = extrude(Plane.YZ * make_face(side), width / 2, both=True)
    far = body.edges().filter_by(Axis.Z).sort_by(Axis.Y)[-2:] + body.edges().filter_by(Axis.Y).sort_by(Axis.Z)[-2:]
    body = fillet(far, min(6, width / 4))
    inside = lambda one: one.geom_type == GeomType.LINE and abs(one.center().X) < 0.1 and max(one.center().Y, one.center().Z) < plate + bend + 0.1
    body = broken(body, [one for one in body.edges() if not inside(one)
                         and not (one.length < plate + 0.01 and (one.center().Y > plate + bend + 1 or one.center().Z > plate + bend + 1))], 0.8, 0.5)

    def along(size):  # the middle of a hole, from the outer corner
        return (plate + size) / 2 + 1 if pair or not ribbed else size - around / 2 - 2

    if style == "shelf":  # a rib that swings from tip to tip
        y, z = (size - 5 if pair else along(size) - around / 2 - 1 for size in (foot, height))
        if min(y, z) < plate + 8:
            raise ValueError("A shelf bracket needs longer plates, or smaller screws")
        swing = RadiusArc((y, plate + 1.5), (plate + 1.5, z), 1.6 * max(y, z))
        side = Polyline((plate + 1.5, z), (plate - 0.5, z), (plate - 0.5, plate - 0.5), (y, plate - 0.5), (y, plate + 1.5))
        body += extrude(Plane.YZ * make_face(swing + side), web / 2, both=True)
    elif rib:
        y, z = (size - 4 if pair else along(size) - around / 2 - 1 for size in (foot, height))
        body += extrude(Plane.YZ * make_face(Polyline((plate - 0.5, plate - 0.5), (y, plate - 0.5), (y, plate), (plate, z), (plate - 0.5, z), close=True)), web / 2, both=True)
    # A lying hole gets a pointed top, as a round one sags there. The point stays under the head of the screw.
    point = extrude(Rot(0, 0, 45) * Pos(hole / 4, hole / 4) * Rectangle(hole / 2, hole / 2), 1.5 * plate, both=True)
    for x in across:
        for place in (Pos(x, along(foot), plate), Pos(x, plate, along(height)) * Rot(-90, 0, 0)):
            body -= place * Cylinder(hole / 2, 3 * plate)
            if place.position.Z > plate:
                body -= place * Rot(0, 0, 180) * point
            if sink:
                body -= place * Pos(0, 0, -sink / 2) * Cone(hole / 2, flat / 2, sink)
    return Rot(0, 0, 180) * body  # with its inside to the front
