// What to build for each shape of an old project, and where it goes. The old studio had Y up, placed a shape by the
// middle of its foot, and turned and scaled it about the middle of its box. GaryCAD has Z up.

import * as THREE from "three";
import { SCRIPTS } from "../scripts";
import type { Vec3 } from "../types";
import type { OldFile, OldShape, OldSketch } from "./read";

export type Make =
  | { kind: "adopt"; project: string; features: Array<Record<string, unknown>> }
  | { kind: "feature"; type: string; params: Record<string, unknown>; round?: number }
  | { kind: "text"; params: { text: string; depth: number }; fit: { width: number; depth: number } }
  | { kind: "script"; code: string }
  | { kind: "file"; file: OldFile };

export type Piece = {
  name: string; color: string; hidden: boolean; locked: boolean; hole: boolean; picture: boolean;
  /** Where it stands: how to move a shape of the right size whose middle is at the origin. Z up. */
  at: THREE.Matrix4;
  size: Vec3;
  /** Middle and size of the shape as it is built, in its own frame. Measured after building when not given. */
  centre?: Vec3;
  base?: Vec3;
  make: Make | null;
  /** Its triangles, Z up and about the middle, for when it cannot be built exactly. */
  mesh: (() => Float32Array | Promise<Float32Array>) | null;
};

const Z_UP = new THREE.Matrix4().makeRotationX(Math.PI / 2), Y_UP = Z_UP.clone().invert();
const radians = THREE.MathUtils.degToRad;

/** Where the middle of a shape's box goes, and how it is turned and mirrored. Y up. */
function stand(shape: OldShape) {
  const turn = new THREE.Quaternion().setFromEuler(new THREE.Euler(radians(shape.rotationX ?? 0), radians(shape.rotation ?? 0), radians(shape.rotationZ ?? 0), "XYZ"));
  const flip = (on?: boolean) => (on ? -1 : 1);
  return new THREE.Matrix4().compose(new THREE.Vector3(shape.x, (shape.elevation ?? 0) + shape.height / 2, shape.z), turn, new THREE.Vector3(flip(shape.mirrorX), flip(shape.mirrorY), flip(shape.mirrorZ)));
}

export function piecesOf(shapes: OldShape[]): Piece[] {
  return shapes.flatMap((shape) => pieces(sized(shape), new THREE.Matrix4(), {}));
}

const sized = (shape: OldShape): OldShape => ({ ...shape, width: shape.width ?? shape.size ?? 20, depth: shape.depth ?? shape.size ?? 20, height: shape.height ?? 20 });

function pieces(shape: OldShape, parent: THREE.Matrix4, from: { hidden?: boolean; locked?: boolean; hole?: boolean }): Piece[] {
  const placed = parent.clone().multiply(stand(shape));
  const mine = { hidden: from.hidden || shape.hidden, locked: from.locked || shape.locked, hole: from.hole || shape.hole };
  if (shape.groupedShapes?.length && !shape.importedMesh && !shape.formaBody) {
    // A group that was never made into one body: its members stand in the group's own box, on its floor.
    const members = shape.groupedShapes.map(sized), box = new THREE.Box3();
    for (const member of members) box.union(new THREE.Box3(new THREE.Vector3(-member.width / 2, -member.height / 2, -member.depth / 2), new THREE.Vector3(member.width / 2, member.height / 2, member.depth / 2)).applyMatrix4(stand(member)));
    const size = box.getSize(new THREE.Vector3());
    const inside = new THREE.Matrix4().makeTranslation(0, -shape.height / 2, 0).scale(new THREE.Vector3(shape.width / (shape.groupedBaseWidth ?? size.x), shape.height / (shape.groupedBaseHeight ?? size.y), shape.depth / (shape.groupedBaseDepth ?? size.z)));
    return members.flatMap((member) => pieces(member, placed.clone().multiply(inside), mine));
  }
  const { make, centre, base, mesh } = plan(shape);
  return [{
    name: shape.name || "Body", color: /^#[0-9a-f]{6}$/i.test(shape.color) ? shape.color : "#8a9099", picture: Boolean(shape.imagePlate),
    hidden: Boolean(mine.hidden), locked: Boolean(mine.locked), hole: Boolean(mine.hole),
    at: Z_UP.clone().multiply(placed).multiply(Y_UP), size: [shape.width, shape.depth, shape.height], centre, base, make, mesh,
  }];
}

type Plan = Pick<Piece, "make" | "centre" | "base" | "mesh">;

function plan(shape: OldShape): Plan {
  const { width: w, depth: d, height: h } = shape, mesh = shape.importedMesh;
  const triangles = mesh ? (mesh.positions.length ? () => centred(mesh.positions, mesh.baseHeight) : shape.file ? () => readTriangles(shape.file as OldFile, mesh) : null) : null;
  const base: Vec3 = mesh ? [mesh.baseWidth, mesh.baseDepth, mesh.baseHeight] : [w, d, h];
  if (shape.formaBody) {
    const [x, y, z] = shape.formaBody.offset;
    return { make: { kind: "adopt", project: shape.formaBody.project, features: shape.formaBody.features }, centre: [-x, z, base[2] / 2 - y], base, mesh: triangles };
  }
  if (mesh) {
    if (shape.sketchProfile && shape.sketchOperation !== "revolve") {
      const loops = loopsOf(shape.sketchProfile);
      if (loops) return { make: { kind: "feature", type: "sketch", params: { profiles: loops, amount: base[2] } }, base, mesh: triangles };
    }
    const exact = shape.file && /^(ste?p|brep)$/.test(shape.file.format) ? shape.file : mesh.brepStep ? { name: `${shape.name}.step`, format: "step", bytes: new TextEncoder().encode(mesh.brepStep) } : null;
    return { make: exact ? { kind: "file", file: { ...exact, name: /\.(ste?p|brep)$/i.test(exact.name) ? exact.name : `${exact.name}.${exact.format}` } } : null, base, mesh: triangles };
  }
  if (shape.formaPart) return { make: { kind: "feature", type: shape.formaPart.type, params: shape.formaPart.params }, base, mesh: null };
  return { ...native(shape), mesh: null };
}

/** A shape that was only drawn from its sizes. */
function native(shape: OldShape): Omit<Plan, "mesh"> {
  const { width: w, depth: d, height: h } = shape, r = w / 2;
  const feature = (type: string, params: Record<string, unknown>, base: Vec3 = [w, d, h], round?: number) => ({ make: { kind: "feature" as const, type, params, round }, base });
  const script = (code: string, base: Vec3 = [w, d, h]) => ({ make: { kind: "script" as const, code }, base });
  const polygon = (sides: number) => ({ ...script(withNumbers(BAR, { sides, diameter: w, height: h }), [w, w, h]), centre: [0, 0, h / 2] as Vec3 });
  switch (shape.kind) {
    case "cylinder": return shape.sides && shape.sides < 24 ? polygon(shape.sides) : feature("cylinder", { radius: r, height: h }, [w, w, h]);
    case "polygon": return polygon(6);
    case "sphere": return feature("sphere", { radius: r }, [w, w, w]);
    case "halfSphere": return feature("half_sphere", { radius: r }, [w, w, r]);
    case "cone": return feature("cone", { radius1: shape.baseRadius ?? r, radius2: shape.topRadius ?? 0, height: h }, [w, w, h]); // the radii count, not the box
    case "pyramid": return !shape.sides || shape.sides === 4 ? feature("pyramid", { size: [w, d, h], sides: 4 }) : { ...script(withNumbers(SPIRE, { sides: shape.sides, diameter: w, height: h })), base: undefined };
    case "wedge": return script(withNumbers(RAMP, { width: w, depth: d, height: h }));
    case "roof": return script(withNumbers(GABLE, { width: w, depth: d, height: h }));
    case "roundRoof": return script(withNumbers(SCRIPTS.round_roof, { width: w, depth: d, height: h }));
    case "torus": return feature("torus", { major_r: Math.max(0.2, w / 2 - h / 2), minor_r: h / 2 }, [w, w, h]);
    case "tube": case "ring": return feature("tube", { outer_r: r, inner_r: Math.max(0.1, r - Math.min(Math.max(shape.bevel ?? 4, 0.1), Math.max(0.1, r - 0.1))), height: h }, [w, w, h]);
    case "gear": return script(gear(shape));
    case "text": return { make: { kind: "text", params: { text: (shape.text ?? "TEXT").trim() || "TEXT", depth: h }, fit: { width: w, depth: d } }, base: [w, d, h] };
    case "mounting_hole": return feature("mounting_hole", { radius: r, height: h, clearance: 0.2, cb_radius: w * 0.9, cb_depth: h * 0.3 });
    case "flap": return feature("flap", { length: w, width: d, height: h, hole_d: Math.min(w, d) * 0.35, clearance: 0.2, fillet_r: 3 });
    case "connector": return feature("connector", { width: w, depth: d, height: h, clearance: 0.2, fillet_r: 1.5, socket: false });
    case "grommet": return feature("grommet", { id: w * 0.5, od: w, od_inner: w * 0.9, gd: w * 0.75, gw: h * 0.6, flange_thickness: h * 0.2 });
    case "box": return feature("box", { size: [w, d, h] }, [w, d, h], shape.radius || undefined);
    default: return { make: null };
  }
}

export function withNumbers(code: string, values: Record<string, number>) {
  return Object.entries(values).reduce((text, [name, value]) => text.replace(new RegExp(`^${name} = \\S+`, "m"), `${name} = ${Math.round(value * 1e4) / 1e4}`), code);
}

const BAR = `from build123d import *

sides = 6  # Sides
diameter = 20  # Diameter over corners
height = 20  # Height


def gen_step():
    with BuildPart() as bar:
        with BuildSketch():
            RegularPolygon(diameter / 2, sides, rotation=-90)
        extrude(amount=height)
    return bar.part
`;
const SPIRE = `from build123d import *

sides = 6  # Sides
diameter = 20  # Diameter over corners
height = 20  # Height


def gen_step():
    foot = RegularPolygon(diameter / 2, sides, rotation=-90)
    return loft([foot.faces()[0], Vertex(0, 0, height)])
`;
const RAMP = `from build123d import *

width = 20  # Width
depth = 20  # Depth
height = 20  # Height


def gen_step():
    with BuildPart() as ramp:
        with BuildSketch(Plane.XZ):
            Polygon((0, 0), (width, 0), (width, height), align=None)
        extrude(amount=depth)
    return ramp.part
`;
const GABLE = `from build123d import *

width = 20  # Width
depth = 20  # Depth
height = 20  # Height


def gen_step():
    with BuildPart() as roof:
        with BuildSketch(Plane.XZ):
            Polygon((0, 0), (width, 0), (width / 2, height), align=None)
        extrude(amount=depth)
    return roof.part
`;
const GEAR = `from math import cos, pi, radians, sin

from build123d import *

teeth = 12  # Teeth
width = 30  # Width
depth = 30  # Depth
height = 6  # Height
tooth_height = 2.5  # Tooth height
tooth_share = 0.54  # Part of the pitch a tooth fills
bore = 6  # Bore diameter
twist_angle = 0  # Twist from bottom to top
top_scale = 1  # Size of the top against the bottom


def gen_step():
    def outline(turn, scale):
        points = []
        for tooth in range(teeth):
            for phase, out in ((0.05, 0), ((1 - tooth_share) / 2, 1), ((1 + tooth_share) / 2, 1), (0.95, 0)):
                angle = 2 * pi * (tooth + phase) / teeth + turn
                x = max(width * 0.17, width / 2 - (0 if out else tooth_height))
                y = max(depth * 0.17, depth / 2 - (0 if out else tooth_height))
                points.append((x * cos(angle), -y * sin(angle)))
        # The teeth seldom point straight along X and Y: grow it to the width and depth asked for.
        grow = [size / (max(p[i] for p in points) - min(p[i] for p in points)) * scale for i, size in ((0, width), (1, depth))]
        return [(x * grow[0], y * grow[1]) for x, y in points]

    steps = 8 if twist_angle else 1
    with BuildPart() as gear:
        for i in range(steps + 1):
            part = i / steps
            with BuildSketch(Plane.XY.offset(height * part)):
                Polygon(*outline(radians(twist_angle) * part, 1 + (top_scale - 1) * part), align=None)
        loft(ruled=True)
        if bore > 0:
            with BuildSketch():
                Circle(bore / 2)
            extrude(amount=height, mode=Mode.SUBTRACT)
    return gear.part
`;

function gear(shape: OldShape) {
  const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));
  const across = Math.min(shape.width, shape.depth), teeth = Math.round(clamp(shape.teeth ?? 12, 6, 80)), pitch = Math.PI * across / teeth;
  const tooth = clamp(shape.toothSize ?? 2.5, 0.2, Math.max(0.2, across * 0.22));
  return withNumbers(GEAR, {
    teeth, width: shape.width, depth: shape.depth, height: shape.height, tooth_height: tooth, tooth_share: clamp(shape.toothWidth ?? pitch * 0.54, pitch * 0.12, pitch * 0.82) / pitch,
    bore: shape.centerHoleSize ?? 6, twist_angle: shape.gearType === "helical" ? shape.helixAngle ?? 22.5 : 0, top_scale: shape.gearType === "bevel" ? 0.68 : 1,
  });
}

// ---- sketches ----

type Loop = Array<[number, number] | ["L", number, number] | ["A", number, number, number, number]>;

/** The closed outlines of an old sketch. Its z ran towards the front, so it is turned over for Y. Null when one is open or none is there. */
export function loopsOf(sketch: OldSketch): Loop[] | null {
  const points = new Map(sketch.points.map((point) => [point.id, point])), loops: Loop[] = [];
  const lines = sketch.segments.filter((line) => !line.construction && points.has(line.startId) && points.has(line.endId) && line.startId !== line.endId), left = new Set(lines);
  while (left.size) {
    const [first] = left, loop: Loop = [], start = first.startId;
    let at = start;
    do {
      const line = [...left].find((one) => one.startId === at || one.endId === at);
      if (!line) return null;
      left.delete(line);
      const ahead = line.startId === at, from = points.get(at)!, to = points.get(ahead ? line.endId : line.startId)!;
      if (!loop.length) loop.push(["L", from.x, -from.z]);
      const a = ahead ? from.handleOut : from.handleIn, b = ahead ? to.handleIn : to.handleOut;
      if (line.kind !== "line" && a && b) {
        const curve = new THREE.CubicBezierCurve(new THREE.Vector2(from.x, from.z), new THREE.Vector2(a.x, a.z), new THREE.Vector2(b.x, b.z), new THREE.Vector2(to.x, to.z));
        for (let i = 1; i <= 16; i++) { const p = curve.getPoint(i / 16); loop.push(["L", p.x, -p.y]); }
      } else loop.push(["L", to.x, -to.z]);
      at = to.id;
    } while (at !== start);
    loops.push(loop);
  }
  for (const circle of sketch.circles ?? []) {
    const middle = points.get(circle.centerId), r = circle.radius;
    if (circle.construction || !middle || r <= 0) continue;
    const x = middle.x, y = -middle.z;
    loops.push([["L", x - r, y], ["A", x, y + r, x + r, y], ["A", x, y - r, x - r, y]]);
  }
  return loops.length ? loops : null;
}

// ---- triangles ----

/** From standing on the floor with Y up to about the middle with Z up. */
function centred(positions: ArrayLike<number>, height: number): Float32Array {
  const out = new Float32Array(positions.length);
  for (let i = 0; i + 2 < positions.length; i += 3) { out[i] = positions[i]; out[i + 1] = -positions[i + 2]; out[i + 2] = positions[i + 1] - height / 2; }
  return out;
}

/** The triangles of an imported file, about the middle and with Z up. */
async function readTriangles({ format, bytes }: OldFile, base: { baseWidth: number; baseDepth: number; baseHeight: number }): Promise<Float32Array> {
  const buffer = bytes.slice().buffer as ArrayBuffer;
  let object: THREE.Object3D, up: "y" | "z" = "z";
  if (format === "stl") {
    const { STLLoader } = await import("three/examples/jsm/loaders/STLLoader.js");
    object = new THREE.Mesh(new STLLoader().parse(buffer));
    const { min } = new THREE.Box3().setFromObject(object), size = new THREE.Box3().setFromObject(object).getSize(new THREE.Vector3());
    // An STL does not say which way is up. The old studio took the one whose size it kept.
    if (Math.abs(size.y - base.baseHeight) < Math.abs(size.z - base.baseHeight) - 1e-3 || (Math.abs(size.y - size.z) < 1e-3 && min.y > -1e-3)) up = "y";
  } else if (format === "obj") {
    const { OBJLoader } = await import("three/examples/jsm/loaders/OBJLoader.js");
    object = new OBJLoader().parse(new TextDecoder().decode(bytes));
    up = "y";
  } else if (format === "3mf") {
    const { ThreeMFLoader } = await import("three/examples/jsm/loaders/3MFLoader.js");
    object = new ThreeMFLoader().parse(buffer);
  } else if (format === "svg") {
    const { SVGLoader } = await import("three/examples/jsm/loaders/SVGLoader.js");
    const shapes = new SVGLoader().parse(new TextDecoder().decode(bytes)).paths.flatMap((path) => SVGLoader.createShapes(path));
    object = new THREE.Mesh(new THREE.ExtrudeGeometry(shapes, { depth: 4, bevelEnabled: false, curveSegments: 16 }));
    object.rotation.x = Math.PI; // a picture's y runs down
  } else throw new Error(`A .${format} file cannot be read.`);
  object.updateMatrixWorld(true);
  const parts: Float32Array[] = [];
  object.traverse((part) => {
    if (!(part instanceof THREE.Mesh)) return;
    const geometry = (part.geometry.index ? part.geometry.toNonIndexed() : part.geometry.clone()).applyMatrix4(part.matrixWorld) as THREE.BufferGeometry;
    if (up === "y") geometry.applyMatrix4(Z_UP);
    parts.push(new Float32Array(geometry.getAttribute("position").array));
  });
  const all = new Float32Array(parts.reduce((sum, part) => sum + part.length, 0));
  parts.reduce((at, part) => { all.set(part, at); return at + part.length; }, 0);
  const middle = new THREE.Box3().setFromArray(all).getCenter(new THREE.Vector3());
  for (let i = 0; i < all.length; i += 3) { all[i] -= middle.x; all[i + 1] -= middle.y; all[i + 2] -= middle.z; }
  return all;
}
