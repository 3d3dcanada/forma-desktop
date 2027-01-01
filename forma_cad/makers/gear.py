# GaryCAD maker: gear
# Two gears with the same module run together. Their middles lie module x (teeth + teeth) / 2 apart.
from math import cos, pi, radians, sin

from build123d import *
from domains.mechanisms.involute import gear_blank

style = "solid"  # Style
module = 2  # Module
teeth = 24  # Teeth
thick = 8  # Thickness
hub = 6  # The hub stands out
hold = "round"  # The hole
shaft = 6  # Shaft
flat = 0.5  # Flat side, how much is cut away
room = 0.15  # Room round the shaft
play = 0.15  # Room between the teeth
piece = "gear"

UP = (Align.CENTER, Align.CENTER, Align.MIN)
shift = max(0, (17 - teeth) / 17)  # so that few teeth keep their feet
R = module * (teeth / 2 + 1 + shift)
root = module * (teeth / 2 - 1.25 + shift)
r = shaft / 2 + room if hold != "hex" else (shaft / 2 + room) / cos(pi / 6)
boss = max(r + 3, min(0.42 * root, r + 6))  # radius of the hub


def gen_step():
    if root < r + 2:
        raise ValueError(f"A hole of {shaft:g} mm needs more teeth or a larger module")
    if hold == "d" and flat > 0.6 * shaft:
        raise ValueError(f"The flat side takes too much of the shaft: at most {0.6 * shaft:.1f} mm")
    face, _ = gear_blank(teeth, module, radians(20), shift, R, root, play / 2, 0.3 * module)
    body = extrude(face, thick)
    # A cone at both ends takes the sharp ends of the teeth away.
    cap = min(0.4 * module, thick / 5)
    body &= revolve(Plane.XZ * make_face(Polyline((0, 0), (R - cap, 0), (R + 0.02, 1.1 * cap), (R + 0.02, thick - 1.1 * cap), (R - cap, thick), (0, thick), close=True)), Axis.Z)
    out = root - max(2.4, 0.9 * module)  # radius inside the ring that carries the teeth
    if hub and boss < root - 0.5:
        body += Pos(0, 0, thick - 0.5) * chamfer(Cylinder(boss, hub + 0.5, align=UP).edges().group_by(Axis.Z)[-1], min(0.8, hub / 2))
    elif hub:
        body += Pos(0, 0, thick - 0.5) * chamfer(Cylinder(root - 0.5, hub + 0.5, align=UP).edges().group_by(Axis.Z)[-1], min(0.6, hub / 2))
    if style != "solid":
        free = out - boss - 1
        if free < 5:
            raise ValueError("This gear is too small to take anything out. Take the solid one")
        if style == "holes":
            mid, size = (out + boss + 1) / 2, free / 2
            count = max(4, min(8, int(2 * pi * mid / (2 * size + 4))))
            size = min(size, mid * sin(pi / count) - max(2, size / 6))
            tool = extrude(Circle(size), thick)
            tools = [Rot(0, 0, 360 * i / count) * Pos(mid, 0) * tool for i in range(count)]
        else:  # spokes with round corners
            count, bar = 5 if teeth * module > 60 else 4, max(3, 0.12 * out)
            ring = Circle(out) - Circle(boss + 1)
            gaps = ring - [Rot(0, 0, 360 * i / count) * Rectangle(2 * out, bar, align=(Align.MIN, Align.CENTER)) for i in range(count)]
            tools = [extrude(offset(offset(gap, -min(2, free / 5)), min(2, free / 5)), thick) for gap in gaps.faces()]
        body -= tools
        rims = [edge for edge in body.edges().group_by(Axis.Z)[0] + [e for e in body.edges() if abs(e.bounding_box().min.Z - thick) < 1e-3 and abs(e.bounding_box().max.Z - thick) < 1e-3]
                if boss + 0.5 < (edge.center().X ** 2 + edge.center().Y ** 2) ** 0.5 < out + 0.01]
        try:
            eased = chamfer(rims, 0.6)
            body = eased if eased.is_valid and len(eased.solids()) == 1 else body
        except Exception:
            pass
    high = thick + hub
    plan = RegularPolygon(shaft / 2 + room, 6, major_radius=False) if hold == "hex" else Circle(r)
    mouth = RegularPolygon(shaft / 2 + room + 0.5, 6, major_radius=False) if hold == "hex" else Circle(r + 0.5)
    if hold == "d":
        keep = Pos(0, r - flat - room) * Rectangle(4 * r, 4 * r, align=(Align.CENTER, Align.MAX))
        plan, mouth = plan & keep, mouth & Pos(0, 0.5) * keep
    body -= extrude(plan, high) + extrude(mouth, 0.5, taper=44.9)
    return body
