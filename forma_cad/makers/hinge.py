# GaryCAD maker: hinge
# Printed in one piece, both leaves lie flat with the pin already in: they turn when they come off the bed. Or the pin is a part of its own.
from math import cos, pi

from build123d import *

style = "straight"  # Style
made = "one"  # How it is made
width = 50  # Width
leaf = 28  # Length of a leaf
thick = 3  # Thickness
screw = "M4"  # Screws
gap = 0.35  # Room around the pin
piece = "pin"

HOLES = {"M3": (3.4, 6.72), "M4": (4.5, 8.96), "M5": (5.5, 11.2)}  # through the leaf, and the flat head
hole, head = HOLES[screw]
sink = (head - hole) / 2
plate = max(thick, sink + 1.2)  # at least what the head of the screw needs
pin = min(plate + 1.5, 5)
barrel = max(pin / 2 + gap + 2, (plate + 0.3) / cos(pi / 8))  # radius; its middle is above the leaves, so that they fold flat
axis = barrel * cos(pi / 8)  # height
UP = (Align.MIN, Align.CENTER, Align.MIN)


def lying(radius, length, y=0.0):
    return Pos(0, y, axis) * Rot(90, 0, 0) * Cylinder(radius, length)


def knuckle(length, y):
    """Round on top and eight-sided underneath, so that it stands flat on the bed and leans out no more than 45 degrees."""
    below = extrude(Plane.XZ * Pos(0, axis) * Rot(0, 0, 22.5) * RegularPolygon(barrel, 8), length / 2, both=True)
    above = Pos(0, 0, axis) * Box(2 * barrel * cos(pi / 8), length, 2 * barrel, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return Pos(0, y, 0) * (below + (Pos(0, 0, axis) * Rot(90, 0, 0) * Cylinder(barrel, length) & above))


def outline():
    """The leaf from above, with its free end to the right."""
    if style == "round":
        r = min(width / 2 - 0.01, leaf - barrel - 4, 16)
        return fillet(Rectangle(leaf, width, align=(Align.MIN, Align.CENTER)).vertices().sort_by(Axis.X)[-2:], r)
    if style == "strap":  # narrower towards the end, as on a gate
        tip = max(0.42 * width, head + 5)
        if tip > width - 2:
            raise ValueError(f"A strap needs a hinge at least {(head + 5) + 2:.0f} mm wide")
        plan = make_face(Polyline((0, -width / 2), (barrel + 3, -width / 2), (leaf, -tip / 2), (leaf, tip / 2), (barrel + 3, width / 2), (0, width / 2), close=True))
        return fillet(plan.vertices().sort_by(Axis.X)[-2:], 0.42 * tip)
    return fillet(Rectangle(leaf, width, align=(Align.MIN, Align.CENTER)).vertices().sort_by(Axis.X)[-2:], 3)


def rod():
    """The pin by itself, lying: flat below, with a head, and a soft end to push in."""
    long = width + 2.2
    body = Rot(0, 90, 0) * (Cylinder(pin / 2, long, align=(Align.CENTER, Align.CENTER, Align.MIN)) + Cylinder(pin / 2 + 1.4, 2, align=(Align.CENTER, Align.CENTER, Align.MIN)))
    body = chamfer(body.edges().filter_by(GeomType.CIRCLE).sort_by(Axis.X)[-1], 0.6)
    low = 0.36 * pin
    return Pos(-long / 2, -width / 2 - pin - 6, low) * (body & Box(4 * long, 4 * pin, 2 * low))  # beside the leaves


def gen_step():
    if piece == "rod":
        return rod()
    count = max(3, 2 * round(width / 24) + 1)
    each, side = width / count, -1 if piece == "pin" else 1
    middle = [(i - (count - 1) / 2) * each for i in range(count)]
    mine, other = (middle[::2], middle[1::2]) if piece == "pin" else (middle[1::2], middle[::2])
    flat = extrude(outline(), plate)
    free = [one for one in flat.edges().group_by(Axis.Z)[0] + flat.edges().group_by(Axis.Z)[-1] if one.bounding_box().max.X > 0.01]
    flat = chamfer(free, 0.6)
    if side < 0:
        flat = mirror(flat, Plane.YZ)
    flat -= [lying(barrel + gap, each + gap, y) for y in other]
    body = flat + [knuckle(each - gap, y) for y in mine]
    if piece == "pin" and made == "one":
        body += lying(pin / 2, width - gap)
    else:
        hollow = pin / 2 + (gap if piece == "leaf" else 0.1)  # firm in its own leaf; with a small flat roof, as a round one sags
        roof = Rot(45, 0, 0) * Box(width + 1, 2 * hollow, 2 * hollow) & Pos(0, 0, 0.854 * hollow + 0.3) * Box(width + 1, 2 * hollow, 0.293 * hollow + 0.6)
        body -= lying(hollow, width + 1) + Pos(0, 0, axis) * Rot(0, 0, 90) * roof
    if style == "strap":  # one behind the other
        first, last = barrel + gap + head / 2 + 2, leaf - 0.21 * width - 1 if leaf - 0.21 * width - 1 > barrel + head else leaf - head / 2 - 3
        for far in (first, last) if last - first > head + 2 else ((first + last) / 2,):
            at = Pos(side * far, 0, plate)
            body -= at * Cylinder(hole / 2, 4 * plate)
            body -= at * Pos(0, 0, -sink / 2) * Cone(hole / 2, head / 2, sink)
        return body
    places = 1 + int((width - 16) // 25)
    x = side * (barrel + gap + leaf) / 2
    for i in range(places):
        at = Pos(x, (i - (places - 1) / 2) * width / places, plate)
        body -= at * Cylinder(hole / 2, 4 * plate)
        body -= at * Pos(0, 0, -sink / 2) * Cone(hole / 2, head / 2, sink)
    return body
