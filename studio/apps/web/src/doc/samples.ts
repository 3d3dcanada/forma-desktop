// Three parts to begin with. Each is a short script with its sizes at the top, so they can be changed in the tree, and
// takes holes, fillets and all the other commands like any part.

import type { Op, Vec3 } from "./types";

const STAND = `from math import cos, radians, sin

from build123d import *

width = 72  # Width
back = 95  # Back length
lean = 22  # Lean
shelf = 17  # Phone room
lip = 14  # Lip height
wall = 4.5  # Thickness
cable = 16  # Cable slot


def gen_step():
    # The side of the stand is one bent strip: lip, shelf, back and rear leg.
    up = Vector(sin(radians(lean)), cos(radians(lean)))
    out = Vector(-cos(radians(lean)), sin(radians(lean)))
    heel = Vector(0, 0)
    front, top = heel + out * shelf, heel + up * back
    foot = Vector(top.X + 26, 0)
    with BuildPart() as stand:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                FilletPolyline(front + up * lip, front, heel, top, foot, radius=wall)
            trace(line_width=wall)
        extrude(amount=width / 2, both=True)
        # Flat where it stands.
        split(bisect_by=Plane.XY)
        fillet(stand.faces().filter_by(Axis.Y).edges().filter_by(Axis.Z, reverse=True), 0.8)
        with BuildSketch(Plane.XY):
            with Locations((front.X, 0)):
                SlotOverall(shelf * 2.6, cable)
        extrude(amount=back, mode=Mode.SUBTRACT)
    return stand.part
`;

const BOX = `from build123d import *

width = 80  # Width
depth = 55  # Depth
height = 32  # Height
wall = 2.4  # Wall thickness
corner = 8  # Corner radius


def gen_step():
    with BuildPart() as box:
        with BuildSketch():
            RectangleRounded(width, depth, corner)
        extrude(amount=height)
        chamfer(box.faces().sort_by(Axis.Z)[0].edges(), 1.2)
        offset(amount=-wall, openings=box.faces().sort_by(Axis.Z)[-1])
    return box.part
`;

const LID = `from build123d import *

width = 80  # Width
depth = 55  # Depth
wall = 2.4  # Wall thickness
corner = 8  # Corner radius
gap = 0.2  # Gap
rim = 5  # Rim depth


def gen_step():
    inside = wall + gap
    with BuildPart() as lid:
        with BuildSketch():
            RectangleRounded(width, depth, corner)
        extrude(amount=3)
        fillet(lid.faces().sort_by(Axis.Z)[-1].edges(), 1.6)
        with BuildSketch():
            RectangleRounded(width - 2 * inside, depth - 2 * inside, corner - inside)
            offset(amount=-2, mode=Mode.SUBTRACT)
        extrude(amount=-rim)
    return lid.part
`;

const HOOK = `from build123d import *

width = 28  # Width
height = 78  # Height
plate = 6  # Thickness
reach = 40  # Arm reach
arm = 12  # Arm thickness
rise = 18  # Tip height
screw = 4.5  # Screw hole


def gen_step():
    with BuildPart() as hook:
        with BuildSketch(Plane.XZ):
            SlotOverall(height, width, rotation=90)
        extrude(amount=plate)
        front = hook.faces().sort_by(Axis.Y)[0]
        with BuildLine() as path:
            FilletPolyline((0, -plate, -6), (0, -reach, -6), (0, -reach - rise * 0.4, rise - 6), radius=arm * 0.8)
        with BuildSketch(path.line ^ 0):
            Circle(arm / 2)
        sweep()
        with Locations(path.line @ 1):
            Sphere(arm / 2)
        fillet(hook.faces().filter_by(Axis.Y).sort_by(Axis.Y)[0].edges(), 1.5)
        with Locations(Plane((0, -plate, height / 2 - width / 2), z_dir=(0, -1, 0)), Plane((0, -plate, width / 2 - height / 2), z_dir=(0, -1, 0))):
            CounterSinkHole(screw / 2, screw)
    return hook.part
`;

const body = (name: string, script: string, color: string, pos: Vec3 = [0, 0, 0], rot: Vec3 = [0, 0, 0]): Op => ({ op: "body.add", args: { name, script, color, transform: { pos, rot } } });

export type Sample = { id: string; label: string; about: string; bodies: Op[] };
export const SAMPLES: Sample[] = [
  { id: "phone-stand", label: "Phone stand", about: "Change the lean or the width and watch it follow", bodies: [body("Phone stand", STAND, "#2f7fd6", [0, -23, 0], [0, 0, 90])] },
  { id: "box-with-lid", label: "Box with a lid", about: "Two bodies that fit, to cut open and pull apart", bodies: [body("Box", BOX, "#17a398"), body("Lid", LID, "#e0a020", [0, 0, 32])] },
  { id: "coat-hook", label: "Coat hook", about: "Two screw holes and an arm that is swept", bodies: [body("Coat hook", HOOK, "#d9622b", [0, 0, 39])] },
];

/** Files to try the workshop for scanned shapes with. They are made by studio/scripts/make-scans.py. */
export type Scan = { id: string; label: string; about: string; file: string };
export const SCANS: Scan[] = [
  { id: "scan-figure", label: "Figure", about: "Cut it, hollow it, put a name under it", file: "figure.stl" },
  { id: "scan-bracket", label: "Bracket", about: "Change its size, add holes", file: "bracket.stl" },
  { id: "scan-broken", label: "Broken Vase", about: "Holes and loose bits, to fix", file: "broken.stl" },
];
