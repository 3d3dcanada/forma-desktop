# GaryCAD maker: box
from math import sqrt

from build123d import *

width = 80  # Width
depth = 55  # Depth
height = 32  # Height of the box
wall = 2.4  # Wall thickness
corner = 8  # Corner radius
lid = "snaps"  # The lid
gap = 0.2  # Room between box and lid
rooms = 1  # Rooms side by side
rows = 1  # Rooms from front to back
slots = False  # Air slots in the sides
words = ""  # Words on the lid
piece = "box"

UP = (Align.CENTER, Align.CENTER, Align.MIN)
RIM = 1.2  # thickness of the rim under the lid
SNAP, REACH = 0.4, 9  # how far a snap catches and how long its tongue is: it bends 3 x 1.2 x 0.4 / (2 x 9 x 9) = 0.9 %
POST, SCREW = 3.5, 2.5  # posts for M3 screws, which cut their own thread
LINE, INSIDE = 0.5, 1.6  # the line between box and lid, and the walls between the rooms
BELOW = {"snaps": REACH + 2, "screws": 6, "loose": 6}  # how far the lid comes down into the box


def screws():
    """The middle of each post, in the corners."""
    inner = corner - wall
    into = corner - (inner - 3) / sqrt(2) if inner > 3 else wall + 3
    return [Pos(x * (width / 2 - into), y * (depth / 2 - into)) for x in (-1, 1) for y in (-1, 1)], into


def bar(length, size):
    """A bar along X with a square section that stands on its corner, so that both its sides slope at 45 degrees."""
    return Rot(45, 0, 0) * Box(length, size * sqrt(2), size * sqrt(2))


def tongues():
    """The straight pieces of the rim: (where, how long, turned)."""
    free = max(corner, wall + 0.5) + 1 if lid == "snaps" else screws()[1] + POST + 1
    return [(turn, across / 2 - wall - gap, along - 2 * free) for turn, across, along in
            ((0, depth, width), (180, depth, width), (90, width, depth), (270, width, depth)) if along - 2 * free >= 5]


def dividers():
    """Walls between the rooms, up to where the lid comes."""
    across, along, high = width - 2 * wall, depth - 2 * wall, height - wall - BELOW[lid]
    if (rooms > 1 or rows > 1) and (min((across - (rooms - 1) * INSIDE) / rooms, (along - (rows - 1) * INSIDE) / rows) < 8 or high < 5):
        raise ValueError("The rooms would be too small. Take fewer, or make the box larger")
    walls = [Pos(wall - width / 2 + i * across / rooms, 0, wall - 0.5) * Box(INSIDE, along + 0.5, high + 0.5, align=UP) for i in range(1, rooms)]
    return walls + [Pos(0, wall - depth / 2 + i * along / rows, wall - 0.5) * Box(across + 0.5, INSIDE, high + 0.5, align=UP) for i in range(1, rows)]


def box():
    body = extrude(RectangleRounded(width, depth, corner), height)
    body = chamfer(body.faces().sort_by(Axis.Z)[0].edges(), min(1.6, corner * 0.8, 0.6 * wall))
    body = chamfer(body.faces().sort_by(Axis.Z)[-1].edges(), LINE)
    body -= Pos(0, 0, wall) * extrude(RectangleRounded(width - 2 * wall, depth - 2 * wall, max(corner - wall, 0.5)), height)
    if lid == "snaps":
        for turn, out, long in tongues():
            body -= Rot(0, 0, turn) * Pos(0, -out - gap, height - REACH + 1.5) * bar(long + 1, SNAP + gap)
    body += dividers()
    if slots:  # upright slots with a pointed top, in the two short sides, clear of the lid and of the posts
        far = max(corner, wall + 0.5, screws()[1] + POST if lid == "screws" else 0) + 2
        low, high, count = wall + 4, height - BELOW[lid] - 3, int((depth - 2 * far) / 5) + 1
        if high - low < 5 or count < 1:
            raise ValueError("The box is too small for air slots. Make it taller or deeper")
        for i in range(count):
            y = (i - (count - 1) / 2) * 5
            if rows == 1 or min(abs(y + depth / 2 - wall - k * (depth - 2 * wall) / rows) for k in range(1, rows)) > INSIDE / 2 + 1.6:
                slot = extrude(Plane.YZ * make_face(Polyline((-1.2, low), (1.2, low), (1.2, high - 1.2), (0, high), (-1.2, high - 1.2), close=True)), wall, both=True)
                body -= [Pos(x * (width / 2 - wall / 2), y, 0) * slot for x in (-1, 1)]
    if lid == "screws":
        within = extrude(RectangleRounded(width - wall, depth - wall, max(corner - wall / 2, 0.5)), height)
        for place in screws()[0]:
            body += (place * Cylinder(POST, height, align=UP)) & within
        for place in screws()[0]:
            body -= place * Pos(0, 0, height) * Cylinder(SCREW / 2, 2 * min(height - wall - 0.8, 12))
    return body


def letters(size):
    from forma_cad.lettering import solid
    return Compound(solid({"text": words, "letter_height": size, "depth": 0.6}, cut=True))


def cover():
    """The lid as it prints: on its top, with the rim up."""
    thick = 3 if lid == "screws" else max(wall, 2)
    body = extrude(RectangleRounded(width, depth, corner), thick)
    body = chamfer(body.faces().sort_by(Axis.Z)[0].edges(), min(1.6, corner * 0.8, thick - 1))
    body = chamfer(body.faces().sort_by(Axis.Z)[-1].edges(), LINE)
    if words:  # sunk into its top, which lies on the bed: read from outside
        size = letters(10).bounding_box().size
        high = min((width - 16) / size.X, (depth - 16) / size.Y, 2) * 10
        if high < 4:
            raise ValueError("The words are too long for this lid. Take fewer letters, or make the box wider")
        body -= [Rot(180, 0, 0) * one for one in letters(high).solids()]
    if lid == "loose":
        inside = wall + gap
        ring = RectangleRounded(width - 2 * inside, depth - 2 * inside, max(corner - inside, 0.5))
        ring -= RectangleRounded(width - 2 * inside - 2 * RIM, depth - 2 * inside - 2 * RIM, max(corner - inside - RIM, 0.2))
        return body + extrude(Pos(0, 0, thick) * ring, 5)
    reach = REACH if lid == "snaps" else 5
    for turn, out, long in tongues():
        tongue = Pos(0, -out + RIM / 2, thick - 0.5) * Box(long, RIM, reach + 0.5, align=UP)
        if lid == "snaps":
            tongue += (Pos(0, -out, thick + REACH - 1.5) * bar(long, SNAP + gap)) & (Pos(0, -out, thick) * Box(long, 2 * RIM, 2 * REACH, align=UP))
        body += Rot(0, 0, turn) * tongue
    if lid == "screws":
        for place in screws()[0]:
            body -= place * Cylinder(1.7, 3 * thick)
            body -= place * Cone(6.72 / 2, 1.7, (6.72 - 3.4) / 2, align=UP)
    return body


def gen_step():
    return cover() if piece == "lid" else box()
