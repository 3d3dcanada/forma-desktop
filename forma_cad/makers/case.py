# GaryCAD maker: case
from build123d import *

style = "desk"  # Style
board = 65  # Board, long side
across = 40  # Board, short side
holes = 58  # Between the board's holes, long side
between = 33  # Between the board's holes, short side
screw = "M2.5"  # Screws of the board
under = 5  # Room under the board
over = 18  # Room above the board
wall = 2.4  # Wall thickness
corner = 6  # Corner radius
cable = 8  # Cable hole
second = 0  # Cable hole on the other side
slots = True  # Air slots in the lid
words = ""  # Words on the lid
piece = "case"

UP = (Align.CENTER, Align.CENTER, Align.MIN)
PILOT = {"M2": 1.6, "M2.5": 2.1, "M3": 2.5}[screw]  # the screw cuts its own thread
THICK = 1.6  # of the board
POST, LID, LIP = 3.5, 3, 4  # the posts for the M3 screws of the lid, the lid, and how far its rim comes down
SIDE = 2 * POST + 1.5  # room beside the board for those posts
long, wide = board + 2 * (SIDE + wall), across + 2 * (1.5 + wall)
floor = max(wall, 2)
height = floor + under + THICK + over
foot = PILOT / 2 + 1.6


def corners(x, y):
    return [Pos(a * x / 2, b * y / 2) for a in (-1, 1) for b in (-1, 1)]


def posts():
    return corners(long - 2 * wall - 2 * POST + 1, wide - 2 * wall - 2 * POST + 1)


def ears(high):
    """Two flat ears at the ends, with a hole each for a flat head screw."""
    ear = extrude(RectangleRounded(long + 32, min(24, wide - 4), 8), high)
    ear = chamfer(ear.edges().group_by(Axis.Z)[0] + ear.edges().group_by(Axis.Z)[-1], 0.8)
    return ear - [Pos(x * (long / 2 + 8), 0, 0) * (Cylinder(2.25, 3 * high) + Pos(0, 0, high - 2.24) * Cone(2.25, 4.5, 2.25, align=UP)) for x in (-1, 1)]


def hole(size, at):
    """Through the short side, round below and pointed on top, so that it prints without support."""
    if size > min(over + under - 4, wide - 2 * corner - 4, 40):
        raise ValueError(f"A cable hole of {size:g} mm is too large for this case. Take more room above the board")
    middle = max(floor + under + THICK + size / 2 + 1, floor + size / 2 + 2)
    middle = min(middle, height - LIP - size * 0.72 - 1.5) if style != "tray" else middle
    if middle - size / 2 < floor + 0.8:
        raise ValueError(f"A cable hole of {size:g} mm needs more room above the board")
    plan = Circle(size / 2) + Rot(0, 0, 45) * Pos(size / 4, size / 4) * Rectangle(size / 2, size / 2)
    mouth = extrude(Plane.YZ * plan, 4 * wall, both=True)
    return Pos(at * (long / 2 - wall / 2), 0, middle) * mouth


def case():
    if holes > board - 4 or between > across - 4:
        raise ValueError("The holes of the board must lie at least 2 mm inside its edge")
    high = floor + under + THICK + 3 if style == "tray" else height
    round_ = min(corner, wide / 4)
    body = extrude(RectangleRounded(long, wide, round_), high)
    body = chamfer(body.edges().group_by(Axis.Z)[0], min(1.4, 0.6 * wall))
    if style != "desk":
        body += ears(max(floor, 4))
    body -= Pos(0, 0, floor) * extrude(RectangleRounded(long - 2 * wall, wide - 2 * wall, max(round_ - wall, 0.8)), high)
    body = chamfer(body.edges().group_by(Axis.Z)[-1], 0.4)
    body += [at * Pos(0, 0, floor - 0.5) * Cylinder(foot + 0.4, under + 0.5, align=UP) for at in corners(holes, between)]
    if style != "tray":
        within = extrude(RectangleRounded(long - wall, wide - wall, max(round_ - wall / 2, 0.8)), high)
        for at in posts():
            body += at * Cylinder(POST, high, align=UP) & within
        body -= [at * Pos(0, 0, high) * Cylinder(1.25, 2 * min(high - floor - 0.8, 12)) for at in posts()]
    body -= [at * Pos(0, 0, 1.2) * Cylinder(PILOT / 2, under + floor, align=UP) for at in corners(holes, between)]
    if style != "tray":
        body -= [hole(size, at) for size, at in ((cable, 1), (second, -1)) if size]
    return body


def letters(size):
    from forma_cad.lettering import solid
    return Compound(solid({"text": words, "letter_height": size, "depth": 0.6}, cut=True))


def cover():
    """The lid as it prints: on its top, with the rim up."""
    round_ = min(corner, wide / 4)
    body = extrude(RectangleRounded(long, wide, round_), LID)
    body = chamfer(body.edges().group_by(Axis.Z)[0], 1.4)
    body = chamfer(body.edges().group_by(Axis.Z)[-1], 0.4)
    # The rim lies between the posts.
    free, inside = long - 2 * wall - 4 * POST - 2, wide - 2 * wall - 0.4
    for side in (-1, 1):
        body += Pos(0, side * (inside / 2 - 0.8), LID - 0.5) * Box(free, 1.6, LIP + 0.5, align=UP)
    if words:
        size = letters(10).bounding_box().size
        high = min((free - 4) / size.X, (wide * (0.35 if slots else 0.7)) / size.Y, 1.6) * 10
        if high < 4:
            raise ValueError("The words are too long for this lid. Take fewer letters")
        body -= [Pos(0, -wide * 0.22 if slots else 0) * Rot(180, 0, 0) * one for one in letters(high).solids()]
    if slots:
        count, tall = int((free - 6) / 5), wide * 0.36 if words else wide - 2 * wall - 14
        if tall < 6 or count < 2:
            raise ValueError("The case is too small for air slots")
        body -= [Pos((i - (count - 1) / 2) * 5, wide * 0.2 if words else 0) * extrude(SlotOverall(tall, 2.2, rotation=90), 3 * LID, both=True) for i in range(count)]
    for at in posts():
        body -= at * Cylinder(1.7, 3 * LID)
        body -= at * Cone(6.72 / 2, 1.7, 1.66, align=UP)
    return body


def gen_step():
    return cover() if piece == "lid" else case()
