# GaryCAD maker: jar
from math import acos, atan2, cos, pi, sin

from build123d import *
from domains.mechanisms.threads import ridge

style = "smooth"  # Style
opening = 50  # Width of the opening
height = 60  # Height of the jar
wall = 2.4  # Wall thickness
gap = 0.3  # Room in the thread
piece = "jar"

# The thread: one ridge on the jar and one in the lid, with flanks a little steeper than 45 degrees, so that both print without support.
PITCH, TURNS, DEPTH, CREST, FLANK = 4, 1.5, 1, 0.8, 1.1
NECK, LID = 10, 2.4  # how high the thread goes, and the top of the lid
root = opening / 2 + wall  # radius of the neck
outside = root + DEPTH + gap + 2.6  # radius of jar and lid


def turned(*points):
    return revolve(Plane.XZ * make_face(Polyline(*points, close=True)), Axis.Z)


def ribbed(n, r, soft=0.8):
    """`n` round ribs of radius `r` that stand on the outside, with soft corners between them. Drawn arc by arc: rounding a hundred corners afterwards takes many seconds."""
    away = outside + soft  # from the axis to the middle of a soft corner
    turn = acos((away**2 + outside**2 - (r + soft) ** 2) / (2 * away * outside))
    middle = Vector(away * cos(turn), away * sin(turn))
    rib = Vector(outside, 0)
    low = Vector(outside * cos(turn), outside * sin(turn))  # where the corner leaves the round
    up = rib + (middle - rib).normalized() * r  # and where it meets the rib
    between = middle + ((low + up) / 2 - middle).normalized() * soft
    half = [low, between, up]
    way = [Vector(p.X, -p.Y) for p in half] + [Vector(outside + r, 0)] + half[::-1] + [Vector(outside * cos(pi / n), outside * sin(pi / n))]
    way = [p.rotate(Axis.Z, 360 * i / n) for i in range(n) for p in way]
    return make_face([ThreePointArc(*(way + way[:1])[i:i + 3]) for i in range(0, len(way), 2)])


def sewn(faces):
    """One body of faces that meet edge to edge. Joining bodies instead tries every rib against the thread, and takes a minute."""
    body = Solid(Shell(faces))
    return Part() + (body if body.volume > 0 else Solid(body.wrapped.Reversed())).clean()


def level(face, z):
    return face.geom_type == GeomType.PLANE and abs(face.bounding_box().min.Z - z) < 1e-4 and abs(face.bounding_box().max.Z - z) < 1e-4


def around(high):
    """The outside, up to `high`: turned, with round grooves, or with flat sides. Its edges are soft, and the wall stays whole."""
    if style == "smooth":
        return turned((0, 0), (outside - 1.2, 0), (outside, 1.2), (outside, high - 1), (outside - 1, high), (0, high))
    if style == "sides":  # the flats lie on the round one
        n = 8 if outside < 45 else 12
        plan = fillet(RegularPolygon(outside, n, major_radius=False).vertices(), 2)
        body = extrude(plan, high)
        return chamfer(body.edges().group_by(Axis.Z)[0] + body.edges().group_by(Axis.Z)[-1], 0.8)
    n = max(12, round(2 * outside * pi / 9))  # waves that go outwards
    plan = ribbed(n, 2 * outside * pi / n / 3.4)
    low, up = Pos(0, 0, 0.8) * plan, Pos(0, 0, high - 0.8) * plan
    parts = extrude(low, -0.8, taper=45), extrude(low, high - 1.6), extrude(up, 0.8, taper=45)
    return sewn([face for part in parts for face in part.faces() if not level(face, 0.8) and not level(face, high - 0.8)])


def filled(shell, core, high, inside):
    """The outside with its plain round inside, which goes from z = 1 to `high` with the radius `core`: the surfaces where they meet are left out."""
    hollow = shell - turned((0, 1), (core, 1), (core, high + 1), (0, high + 1))
    def met(face):
        return level(face, 1) or face.geom_type == GeomType.CYLINDER and abs((face.radius or 0) - core) < 1e-4 and abs(face.bounding_box().max.Z - high) < 1e-4 and abs(face.bounding_box().min.Z - 1) < 1e-4
    return sewn([face for part in (hollow, inside) for face in part.faces() if not met(face)])


def jar():
    shoulder, hole, room = height - NECK, opening / 2, outside - wall
    core = room + 0.4  # inside the soft edge of the thinnest wall
    body = turned((0, 1), (core, 1), (core, shoulder), (root, shoulder), (root, height - 0.6), (root - 0.6, height), (0, height))
    body += Pos(0, 0, shoulder + 2) * ridge(root - 0.3, CREST + 2 * (DEPTH + 0.3) * FLANK, root + DEPTH, CREST, PITCH, TURNS)
    # Wide inside, and in to the neck at 45 degrees.
    body -= turned((0, wall), (room, wall), (room, shoulder - wall - (room - hole)), (hole, shoulder - wall), (hole, height + 1), (0, height + 1))
    return filled(around(shoulder), core, shoulder, body)


def lid():
    """The lid as it prints: on its top. It closes on the rim of the jar, before it reaches the shoulder."""
    top, inner = LID + NECK - 0.5, root + DEPTH + gap
    core = inner + 0.8
    shell = around(top)
    if style == "smooth":
        grips = round(2 * outside * pi / 9)
        shell -= [Pos(cos(2 * pi * i / grips) * (outside + 1), sin(2 * pi * i / grips) * (outside + 1)) * Cylinder(2, 60) for i in range(grips)]
    # What the ridge of the jar leaves free, less the room all round it.
    wide = PITCH - CREST
    body = turned((0, 1), (core, 1), (core, top), (inner, top), (inner, LID), (0, LID))
    body += Pos(0, 0, LID + 1.8) * ridge(inner + 0.3, wide + 0.6 * FLANK, root + gap, wide - 2 * DEPTH * FLANK, PITCH, TURNS)
    return filled(shell, core, top, body)


def gen_step():
    return lid() if piece == "lid" else jar()
