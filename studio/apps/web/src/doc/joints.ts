// Two halves that go together: one stands on a part, and the other is a hole that is cut into the part it meets. The sizes follow
// the working rules for printed joints: a sliding fit has 0.2 mm of room, a pin that only locates 0.1, and the arm of a clip is as
// long as it has to be to bend no further than its plastic allows, e = 1.5 t y / L², when it is printed lying on its side. Worked out, and not yet printed as a test.

import type { Shape } from "./shapes";

const START = "from math import sqrt\n\nfrom build123d import *\n\n";
const UP = "UP = (Align.CENTER, Align.CENTER, Align.MIN)\n";

const PIN = `${START}width = 6  # Diameter
length = 16  # Length
room = 0.1  # Room in the hole
half = "pin"

${UP}

def gen_step():
    if half == "hole":  # half of the pin goes in, and half a millimetre is left under it
        return Cylinder((width + room) / 2, length / 2 + 0.5, align=UP)
    return chamfer(Cylinder(width / 2, length, align=UP).edges().filter_by(GeomType.CIRCLE), min(0.6, width / 5))
`;

const DOVETAIL = `${START}width = 12  # Width at the widest
neck = 8  # Width at the neck
height = 5  # Height
depth = 25  # Length
room = 0.2  # Room to slide
half = "tail"


def gen_step():
    if neck >= width:
        raise ValueError("The neck has to be narrower than the widest place")
    lean = (width - neck) / 2 / height
    grow, high = (room / 2 * sqrt(1 + lean * lean), height + room / 2) if half == "slot" else (0, height)
    a, b = neck / 2 + grow, neck / 2 + lean * high + grow
    plan = Polyline((-a, 0), (a, 0), (b, high), (-b, high), close=True)
    return Pos(0, depth / 2, 0) * extrude(Plane.XZ * make_face(plan), depth)
`;

const SNAP = `${START}width = 8  # Width of the arm
thickness = 1.6  # Thickness of the arm
hook = 1.4  # How far the hook stands out
bend_percent = 0.9  # Bend the plastic allows in percent: PLA 0.9, PETG 1.6
wall = 3  # Wall it clicks through
room = 0.3  # Room round the hook
half = "arm"


def gen_step():
    if not 0 < bend_percent <= 6 or hook <= room:
        raise ValueError("The hook has to stand out further than its room, and the plastic bends between 0 and 6 percent")
    free = sqrt(1.5 * thickness * hook / (bend_percent / 100))  # from the root to the hook
    high = 2.4 * hook  # the hook, and the slope that brings it in
    if half == "window":  # goes through the wall, as high as the hook and its room
        return Box(width + 2 * room, wall + 2, high + 2 * room, align=(Align.CENTER, Align.CENTER, Align.MIN))
    t = thickness
    way = [(0, 0), (t, 0), (t, free), (t + hook, free), (t + hook, free + 0.4 * hook), (t, free + high), (0, free + high)]
    plan = make_face(Polyline(*way, close=True)) + Pos(-t, -t) * Rectangle(3 * t, t, align=(Align.MIN, Align.MIN))
    plan = fillet([v for v in plan.vertices() if abs(v.Y) < 1e-6 and (abs(v.X) < 1e-6 or abs(v.X - t) < 1e-6)], t / 2)  # a sharp corner is where a clip breaks
    return Pos(-width / 2, 0, t) * extrude(Plane.YZ * plan, width)
`;

const BOSS = `${START}height = 12  # Height
hole = 2.5  # Hole: 2.5 for an M3 screw into plastic, 4 for an insert
wall = 2.4  # Wall
ribs_count = 4  # Ribs

${UP}

def gen_step():
    outside = hole / 2 + wall
    post = Cylinder(outside, height, align=UP)
    rib = extrude(Plane.XZ * make_face(Polyline((0, 0), (outside + height * 0.4, 0), (outside + height * 0.4, 0.8), (outside, height * 0.75), (0, height * 0.75), close=True)), 0.8, both=True)
    for i in range(ribs_count):
        post += Rot(0, 0, 360 * i / ribs_count) * rib
    return post - Pos(0, 0, 1) * Cylinder(hole / 2, height, align=UP)
`;

/** `half` says which one a script makes. */
const other = (code: string, half: string) => code.replace(/half = "\w+"/, `half = "${half}"`);
const joint = (type: string, label: string, about: string, words: string, script: string, mate?: { half: string; name: string }): Shape => ({ type, label, about, words, picture: `joints/${type}`, params: [], script, ...(mate && { mate: { script: other(script, mate.half), name: mate.name } }) });
export const JOINTS: Shape[] = [
  joint("snap", "Snap joint", "An arm that clicks through a wall, and the window for it. Print the arm lying on its side", "clip click hook latch", SNAP, { half: "window", name: "Window for the hook" }),
  joint("pin", "Pin and hole", "A pin, and a hole for half of it. Copy the hole for the second part", "dowel peg locate", PIN, { half: "hole", name: "Hole for the pin" }),
  joint("dovetail", "Dovetail", "Slides in from the end and cannot be lifted out", "slide rail wedge", DOVETAIL, { half: "slot", name: "Slot for the dovetail" }),
  joint("boss", "Screw boss", "A post with ribs for a screw or an insert", "post standoff mount pillar", BOSS),
];
