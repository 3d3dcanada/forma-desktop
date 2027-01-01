# GaryCAD maker: bin
# Gridfinity is Zack Freedman's open standard. Its sizes are from https://gridfinity.xyz/specification/ and, for the
# foot and the edge on top, https://snugfitcad.com/guides/gridfinity-dimensions
from build123d import *

wide = 2  # How many squares wide
deep = 1  # How many squares deep
high = 6  # How high, in steps of 7 mm
rooms = 2  # How many compartments
label = True  # Edge for a label
scoop = True  # Round front, to get small things out
magnets = False  # Holes for magnets, 6 x 2 mm
piece = "bin"

SQUARE, STEP, PLAY, CORNER = 42, 7, 0.5, 3.75
FOOT = [(0, 35.6, 0.8), (0.8, 37.2, 1.6), (2.6, 37.2, 1.6), (4.75, 41.5, CORNER)]  # height, width, corner
JOIN = [(5, SQUARE, 4), (6.7, SQUARE, 0.2)]  # the feet close up to one floor, no flatter than 45 degrees
EDGE = [(0, 2.6), (0.7, 1.9), (2.5, 1.9), (4.4, 0)]  # height, how far in: the foot of the bin on top stands in it
WALL = 1.2


def tower(levels):
    """One solid through rounded rectangles: (height, width, depth, corner)."""
    steps = [loft([Pos(0, 0, low[0]) * RectangleRounded(*low[1:]), Pos(0, 0, up[0]) * RectangleRounded(*up[1:])], ruled=True)
             for low, up in zip(levels, levels[1:])]
    return steps[0] + steps[1:] if len(steps) > 1 else steps[0]


def gen_step():
    width, depth, top = wide * SQUARE - PLAY, deep * SQUARE - PLAY, high * STEP
    floor = STEP if wide * deep == 1 else JOIN[-1][0] + WALL
    squares = [Pos((i - (wide - 1) / 2) * SQUARE, (j - (deep - 1) / 2) * SQUARE) for i in range(wide) for j in range(deep)]
    foot = tower([(z, size, size, corner) for z, size, corner in FOOT + JOIN])
    if magnets:
        foot -= [Pos(x, y) * Cylinder(3.25, 2.4, align=(Align.CENTER, Align.CENTER, Align.MIN)) for x in (-13, 13) for y in (-13, 13)]

    def level(z, inside):
        return z, width - 2 * inside, depth - 2 * inside, max(CORNER - inside, 0.5)

    # The walls go in under the edge at 45 degrees, so that it prints without support.
    under = EDGE[0][1] - WALL
    hollow = tower([level(floor, WALL), level(top - under, WALL), *[level(top + z, inside) for z, inside in EDGE]])
    outline = extrude(RectangleRounded(width, depth, CORNER), top + EDGE[-1][0])
    body = outline - hollow - Box(2 * width, 2 * depth, 2 * JOIN[-1][0])

    # Everything inside ends below the bin that stands on top.
    ceiling, front, back = top - 0.5, -depth / 2 + WALL, depth / 2 - WALL
    room = extrude(Pos(0, 0, floor - 0.5) * RectangleRounded(width - WALL, depth - WALL, CORNER - WALL / 2), ceiling - floor + 0.5)
    inside = []
    if label:
        reach = min(12, ceiling - floor - 2.5, depth / 3)
        inside.append([(back + 1, ceiling), (back - reach, ceiling), (back - reach, ceiling - WALL), (back + 1, ceiling - WALL - reach - 1)])
    fills = [extrude(Plane.YZ * make_face(Polyline(*points, close=True)), width / 2, both=True) for points in inside]
    if scoop:
        reach = min(12, (ceiling - floor) * 0.6, depth / 3)
        corner = Pos(0, front + reach / 2 - 0.5, floor + reach / 2 - 0.5) * Box(width, reach + 1, reach + 1)
        fills.append(corner - Pos(0, front + reach, floor + reach) * Rot(0, 90, 0) * Cylinder(reach, width + 1))
    for i in range(1, rooms):
        fills.append(Pos(-width / 2 + WALL / 2 + i * (width - WALL) / rooms, 0, (floor + ceiling) / 2 - 0.25) * Box(WALL, depth, ceiling - floor + 0.5))
    if fills:
        body += (Part() + fills) & room
    return body + ((Part() + [place * foot for place in squares]) & outline)
