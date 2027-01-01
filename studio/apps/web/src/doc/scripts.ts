// Shapes the kernel has no feature for, as short scripts. Their sizes are the numbers at the top, so they can be
// changed in the tree like those of any other script.

const ROOF = `from build123d import *

width = 30  # Width
depth = 40  # Depth
height = 15  # Height


def gen_step():
    with BuildPart() as roof:
        with BuildSketch(Plane.XZ.offset(-depth / 2)):
            Ellipse(width / 2, height)
            with Locations((0, -height)):
                Rectangle(width * 2, height * 2, mode=Mode.SUBTRACT)
        extrude(amount=depth)
    return roof.part
`;

const GEAR = `from math import acos, cos, pi, radians, sin, tan

from build123d import *

teeth = 24  # Teeth
module = 1.5  # Module
thickness = 8  # Thickness
bore = 5  # Bore diameter
pressure_angle = 20  # Pressure angle
backlash = 0.1  # Play between the teeth


def gen_step():
    pitch = module * teeth / 2
    base = pitch * cos(radians(pressure_angle))
    tip, root = pitch + module, pitch - 1.25 * module

    def involute(angle):
        return tan(angle) - angle

    # Half of the angle a tooth covers on the pitch circle, then at any other radius.
    half = pi / (2 * teeth) - backlash / (4 * pitch) + involute(radians(pressure_angle))

    def flank(radius, side, middle):
        turn = half - (involute(acos(base / radius)) if radius > base else 0)
        return Vector(radius * cos(middle + side * turn), radius * sin(middle + side * turn))

    start = max(base, root)
    radii = [start + (tip - start) * (i / 8) ** 2 for i in range(9)]
    with BuildPart() as gear:
        with BuildSketch():
            Circle(root)
            for tooth in range(teeth):
                middle = 2 * pi * tooth / teeth
                right = [flank(r, -1, middle) for r in radii]
                left = [flank(r, 1, middle) for r in reversed(radii)]
                inside = root * 0.98  # a little into the disc, so the two join cleanly
                foot = [Vector(inside * cos(middle + side * half), inside * sin(middle + side * half)) for side in (1, -1)]
                with BuildLine():
                    Spline(*right)
                    ThreePointArc(right[-1], Vector(tip * cos(middle), tip * sin(middle)), left[0])
                    Spline(*left)
                    Polyline(left[-1], foot[0], foot[1], right[0])
                make_face()
            if bore > 0:
                Circle(bore / 2, mode=Mode.SUBTRACT)
        extrude(amount=thickness)
    return gear.part
`;

export const SCRIPTS = { gear: GEAR, round_roof: ROOF };

/** What a size in a script is measured in. Everything is mm unless its name says otherwise. */
export function sizeKind(name: string): "length" | "angle" | "count" | "number" {
  if (/(^|_)(angle|degrees|deg|twist|tilt)(_|$)/.test(name)) return "angle";
  if (/(^|_)(count|teeth|sides|number|copies|rows|columns|holes|turns)$|^(n|num|n_\w+|num_\w+)$/.test(name)) return "count";
  return /(^|_)(ratio|factor|fraction|percent|pct|scale)(_|$)/.test(name) ? "number" : "length";
}

type Wording = { name: string; label: string; value: string };
const WORDING = /^(\w+) = "((?:[^"\\]|\\.)*)"(?:[ \t]+#[ \t]*(.*))?$/gm;

/** Texts at the top of a script, like `words = "GaryCAD"  # Text`. */
export function wordings(code: string): Wording[] {
  const top = code.split(/^(?:@|def |class )/m)[0];
  return [...top.matchAll(WORDING)].map(([, name, value, label]) => ({ name, label: label || name.replaceAll("_", " "), value: value.replace(/\\(.)/g, (_, sign: string) => (sign === "n" ? "\n" : sign)) }));
}

export function setWording(code: string, name: string, value: string) {
  const text = value.replace(/[\\"]/g, "\\$&").replace(/\r?\n/g, "\\n");
  return code.replace(new RegExp(`^(${name} = )"(?:[^"\\\\]|\\\\.)*"`, "m"), (_, start: string) => `${start}"${text}"`);
}
