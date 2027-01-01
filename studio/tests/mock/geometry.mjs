// Geometry for the mock GaryCAD service. Solids come from manifold-3d; every primitive triangle carries the
// surface it lies on, so faces and edges survive booleans the way the real kernel's do. Round surfaces are
// facets here: sizes are right, volumes of round parts are close, not exact.
import Module from "manifold-3d";

const wasm = await Module();
wasm.setup();
const { Manifold, Mesh, CrossSection } = wasm;
/** How many degrees one facet of a round is. 5 keeps volumes close; the real kernel draws a small hole with 10. */
export const facets = (degrees) => wasm.setMinCircularAngle(degrees);
facets(5);
wasm.setMinCircularEdgeLength(0.2);

export class GeometryError extends Error {
  constructor(message, hint) { super(message); this.hint = hint; }
}

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const add = (a, b, s = 1) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const len = (a) => Math.hypot(...a);
const unit = (a) => { const l = len(a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };

// Degrees about the fixed X, then Y, then Z axis: the order forma_cad/ops.py transform_shape uses.
export function rotationMatrix(rot) {
  const [x, y, z] = (Array.isArray(rot) ? rot : [rot?.x ?? 0, rot?.y ?? 0, rot?.z ?? 0]).map((d) => (d * Math.PI) / 180);
  const [cx, sx, cy, sy, cz, sz] = [Math.cos(x), Math.sin(x), Math.cos(y), Math.sin(y), Math.cos(z), Math.sin(z)];
  return [
    [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
    [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
    [-sy, cy * sx, cy * cx],
  ];
}
const spin = (m, v) => m.map((row) => dot(row, v));

/** surfaces: originalID -> [{type, radius?, axis?}] indexed by faceID */
const surfaces = new Map();

function tag(manifold, classify, place) {
  const m = rotationMatrix(place.rot ?? [0, 0, 0]);
  const pos = place.pos ?? [0, 0, 0];
  const mesh = manifold.getMesh();
  const V = [];
  for (let i = 0; i < mesh.numVert; i++) V.push([...mesh.position(i)]);
  const keys = new Map(); const defs = []; const faceID = new Uint32Array(mesh.numTri);
  for (let t = 0; t < mesh.numTri; t++) {
    const [a, b, c] = [...mesh.verts(t)].map((i) => V[i]);
    const n = unit(cross(sub(b, a), sub(c, a)));
    const def = classify(n, [(a[0] + b[0] + c[0]) / 3, (a[1] + b[1] + c[1]) / 3, (a[2] + b[2] + c[2]) / 3]);
    const key = def.key ?? `p${n.map((v) => Math.round(v * 1e4)).join()}:${Math.round(dot(n, a) * 1e4)}`;
    if (!keys.has(key)) {
      keys.set(key, defs.length);
      defs.push({ type: def.type ?? "plane", radius: def.radius, axis: def.axis && { origin: add(spin(m, def.axis.origin), pos), dir: spin(m, def.axis.dir) } });
    }
    faceID[t] = keys.get(key);
  }
  const vertProperties = new Float32Array(V.flatMap((v) => add(spin(m, v), pos)));
  const id = Manifold.reserveIDs(1);
  surfaces.set(id, defs);
  const out = new Mesh({ numProp: 3, vertProperties, triVerts: mesh.triVerts, faceID, runOriginalID: new Uint32Array([id]), runIndex: new Uint32Array([0, mesh.numTri * 3]) });
  return new Manifold(out);
}

const FLAT = () => ({});
const Z = { origin: [0, 0, 0], dir: [0, 0, 1] };
const round = (radius, axis = Z, type = "cylinder") => (n) => (Math.abs(dot(n, axis.dir)) > 0.999 ? {} : { key: "round", type, radius, axis });

function polygon(points, height) {
  return new CrossSection([points], "NonZero").extrude(height);
}

function arcPoints(from, mid, to, step = 5) {
  const [ax, ay] = from, [bx, by] = mid, [cx, cy] = to;
  const d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by));
  if (Math.abs(d) < 1e-9) return [to];
  const ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d;
  const uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d;
  const r = Math.hypot(ax - ux, ay - uy);
  const a0 = Math.atan2(ay - uy, ax - ux); let am = Math.atan2(by - uy, bx - ux) - a0, a1 = Math.atan2(cy - uy, cx - ux) - a0;
  const T = Math.PI * 2; am = ((am % T) + T) % T; a1 = ((a1 % T) + T) % T;
  const sweep = am <= a1 ? a1 : a1 - T;
  const n = Math.max(2, Math.ceil(Math.abs(sweep) / ((step * Math.PI) / 180)));
  return Array.from({ length: n }, (_, i) => { const a = a0 + (sweep * (i + 1)) / n; return [ux + r * Math.cos(a), uy + r * Math.sin(a)]; });
}

/** ["L", x, y] / ["A", xm, ym, x, y] / [x, y] items, as forma_cad/templates.py reads them. */
export function loopPoints(items) {
  const pts = [];
  for (const item of items) {
    const [t, ...c] = typeof item[0] === "string" ? item : ["L", ...item];
    if (t === "A") pts.push(...arcPoints(pts[pts.length - 1], [c[0], c[1]], [c[2], c[3]])); else pts.push([c[0], c[1]]);
  }
  if (pts.length > 2 && Math.hypot(pts[0][0] - pts.at(-1)[0], pts[0][1] - pts.at(-1)[1]) < 0.05) pts.pop();
  return pts;
}

function planeRotation(plane) {
  if (!plane || plane === "XY") return { origin: [0, 0, 0], x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
  if (plane === "XZ") return { origin: [0, 0, 0], x: [1, 0, 0], y: [0, 0, 1], z: [0, -1, 0] };
  if (plane === "YZ") return { origin: [0, 0, 0], x: [0, 1, 0], y: [0, 0, 1], z: [1, 0, 0] };
  const z = unit(plane.normal ?? [0, 0, 1]);
  const x = unit(plane.xdir ?? (Math.abs(z[2]) > 0.999 ? [1, 0, 0] : cross([0, 0, 1], z)));
  return { origin: plane.origin ?? [0, 0, 0], x, y: cross(z, x), z };
}

/** type -> {defaults, build(params, place)}. A params key that is not in defaults is refused. */
const PRIMITIVES = {
  mesh: { d: { source: "" }, b: (_, at) => tag(Manifold.cube([30, 20, 15], true), FLAT, at) }, // the triangles of a file: a block here
  box: { d: { size: [20, 20, 20] }, b: (p, at) => tag(Manifold.cube(p.size, true), FLAT, at) },
  cylinder: { d: { radius: 10, height: 20 }, b: (p, at) => tag(Manifold.cylinder(p.height, p.radius, p.radius, 0, true), round(p.radius), at) },
  sphere: { d: { radius: 10 }, b: (p, at) => tag(Manifold.sphere(p.radius), () => ({ key: "s", type: "sphere", radius: p.radius, axis: Z }), at) },
  half_sphere: { d: { radius: 10 }, b: (p, at) => tag(Manifold.sphere(p.radius).trimByPlane([0, 0, 1], 0), (n, c) => (n[2] < -0.999 && c[2] < 1e-3 ? {} : { key: "s", type: "sphere", radius: p.radius, axis: Z }), at) },
  cone: { d: { radius1: 10, radius2: 0, height: 20 }, b: (p, at) => tag(Manifold.cylinder(p.height, p.radius1, p.radius2, 0, true), (n) => (Math.abs(n[2]) > 0.999 ? {} : { key: "c", type: "cone", axis: Z }), at) },
  tube: { d: { outer_r: 10, inner_r: 7.5, height: 20 }, b: (p, at) => tag(Manifold.cylinder(p.height, p.outer_r).subtract(Manifold.cylinder(p.height * 3, p.inner_r).translate([0, 0, -p.height])), (n, c) => (Math.abs(n[2]) > 0.999 ? {} : { key: n[0] * c[0] + n[1] * c[1] > 0 ? "o" : "i", type: "cylinder", radius: n[0] * c[0] + n[1] * c[1] > 0 ? p.outer_r : p.inner_r, axis: Z }), at) },
  torus: { d: { major_r: 10, minor_r: 3 }, b: (p, at) => tag(CrossSection.circle(p.minor_r).translate([p.major_r, 0]).revolve(), () => ({ key: "t", type: "torus", radius: p.minor_r, axis: Z }), at) },
  prism: { d: { sides: 6, radius: 10, height: 10 }, b: (p, at) => tag(Manifold.cylinder(p.height, p.radius, p.radius, p.sides), FLAT, at) },
  pyramid: { d: { size: [20, 20, 20], sides: 4 }, b: (p, at) => tag(Manifold.cylinder(p.size[2], 1, 0, p.sides).rotate([0, 0, 180 / p.sides]).scale([p.size[0] / Math.SQRT2, p.size[1] / Math.SQRT2, 1]), FLAT, at) },
  wedge: { d: { size: [20, 20, 12] }, b: (p, at) => tag(polygon([[0, 0], [p.size[0], 0], [0, p.size[2]]], p.size[1]).rotate([90, 0, 0]), FLAT, at) },
  slot: { d: { length: 24, width: 10, height: 8 }, b: (p, at) => { const r = p.width / 2, x = p.length / 2 - r; return tag(polygon(loopPoints([[-x, -r], [x, -r], ["A", x + r, 0, x, r], [-x, r], ["A", -x - r, 0, -x, -r]]), p.height), (n, c) => (Math.abs(n[2]) > 0.999 || Math.abs(n[0]) < 1e-3 ? {} : { key: c[0] > 0 ? "r" : "l", type: "cylinder", radius: r, axis: { origin: [c[0] > 0 ? x : -x, 0, 0], dir: [0, 0, 1] } }), at); } },
  rounded_box: { d: { size: [20, 20, 10], radius: 3 }, b: (p, at) => { const [x, y] = [p.size[0] / 2, p.size[1] / 2], r = Math.min(p.radius, x - 0.05, y - 0.05), k = r * (1 - Math.SQRT1_2); return tag(polygon(loopPoints([[-x + r, -y], [x - r, -y], ["A", x - k, -y + k, x, -y + r], [x, y - r], ["A", x - k, y - k, x - r, y], [-x + r, y], ["A", -x + k, y - k, -x, y - r], [-x, -y + r], ["A", -x + k, -y + k, -x + r, -y]]), p.size[2]), (n, c) => (n.filter((v) => Math.abs(v) < 1e-3).length === 2 ? {} : { key: `${c[0] > 0}${c[1] > 0}`, type: "cylinder", radius: r, axis: { origin: [Math.sign(c[0]) * (x - r), Math.sign(c[1]) * (y - r), 0], dir: [0, 0, 1] } }), at); } },
  mounting_hole: { d: { radius: 2.2, height: 10, clearance: 0.2, cb_radius: 4.5, cb_depth: 0 }, b: (p, at) => hole({ diameter: 2 * (p.radius + p.clearance), depth: p.height, cb_diameter: p.cb_radius * 2, cb_depth: p.cb_depth, kind: p.cb_depth > 0 ? "counterbore" : "plain" }, { ...at, pos: at.pos ?? [0, 0, 0] }, p.height / 2) },
  hole: { d: { kind: "plain", diameter: 3.4, depth: 0, cb_diameter: 0, cb_depth: 0, cs_diameter: 0, cs_angle: 90, size: "" }, b: (p, at) => hole(p, at, 0) },
  revolve: { d: { points: [[3, 0], [8, 0], [8, 4], [3, 4]], angle: 360 }, b: (p, at) => tag(new CrossSection([p.points], "NonZero").revolve(0, p.angle), revolved, at) },
  text: { d: { text: "", letter_height: 8, depth: 0.6, font: "plain", align: "center" }, b: letters },
  sketch: { d: { plane: "XY", profile: null, profiles: null, op: "extrude", amount: 10, angle: 360, until: null }, b: sketch },
  loft: { d: { sections: [[[-10, -10, 0], [10, -10, 0], [10, 10, 0], [-10, 10, 0]], [[-5, -5, 20], [5, -5, 20], [5, 5, 20], [-5, 5, 20]]], ruled: false }, b: loft },
  sweep: { d: { profile: [[-2, -2, 0], [2, -2, 0], [2, 2, 0], [-2, 2, 0]], path: [[0, 0, 0], [0, 0, 15], [10, 0, 25]], corner: "sharp" }, b: along },
};

/** Points in space, or {plane, profile} as a sketch has them. */
function inSpace(given) {
  if (Array.isArray(given)) return given;
  const f = planeRotation(given.plane), loops = given.profiles ?? [given.profile];
  if (loops.length > 1 && !given.path) throw new GeometryError("a loft goes from one outline to the next, without holes", "Take the inner outlines away.");
  return loopPoints(loops[0]).map(([x, y]) => add(add(f.origin, f.x, x), f.y, y));
}
/** The skin around all the outlines: right as long as none of them has a dent. */
function loft(p, at) {
  if (p.sections.length < 2) throw new GeometryError("loft requires at least 2 profile sections", "Draw a second outline.");
  return tag(Manifold.hull(p.sections.flatMap(inSpace)), FLAT, at);
}
/** A bar as thick as the outline is here, straight from one point of the path to the next. */
function along(p, at) {
  if (Array.isArray(p.profile) !== Array.isArray(p.path)) throw new GeometryError("sweep takes profile and path in the same form", "Give both as points, or both as {plane, profile}.");
  const outline = inSpace(Array.isArray(p.profile) ? p.profile : { ...p.profile, path: true }), way = inSpace(p.path);
  if (p.path.closed) way.push(way[0]);
  const middle = outline.reduce((sum, v) => add(sum, v, 1 / outline.length), [0, 0, 0]), r = outline.reduce((sum, v) => sum + len(sub(v, middle)) / outline.length, 0), ball = Manifold.sphere(r, 8);
  return tag(Manifold.union(way.slice(1).map((end, i) => Manifold.hull([ball.translate(way[i]), ball.translate(end)]))), FLAT, at);
}

/** Every letter is a plain block here, as high as the letter would be. */
function letters(p, at, mode) {
  const lines = p.text.replace(/^\n+|\n+$/g, "").split("\n").map((line) => line.trim()), strange = [...p.text].find((letter) => letter > "\u024f" && !"“”…€".includes(letter)), h = p.letter_height;
  if (!lines.some(Boolean)) throw new GeometryError("text needs at least one letter", "");
  if (strange && p.font !== "mono") throw new GeometryError(`the ${p.font} letters have no '${strange}'`, "The mono letters have it.");
  const wide = Math.max(...lines.map((line) => line.length)), blocks = lines.flatMap((line, row) => [...line].flatMap((letter, i) => {
    const left = { left: 0, center: (wide - line.length) / 2, right: wide - line.length }[p.align];
    return letter === " " ? [] : [Manifold.cube([0.5 * h, h, p.depth], true).translate([(left + i - (wide - 1) / 2) * 0.6 * h, ((lines.length - 1) / 2 - row) * 1.6 * h, mode === "cut" ? -p.depth / 2 : p.depth / 2])];
  }));
  return tag(Manifold.union(blocks), FLAT, at);
}

const revolved = (n, c) => (Math.abs(n[2]) > 0.999 ? {} : { key: `r${Math.round(Math.hypot(c[0], c[1]) * 20)}${n[0] * c[0] + n[1] * c[1] > 0}`, type: Math.abs(n[2]) < 1e-3 ? "cylinder" : "cone", radius: Math.hypot(c[0], c[1]), axis: Z });

function hole(p, at, top) {
  const r = p.diameter / 2, depth = p.depth > 0 ? p.depth : 1000, over = p.depth > 0 && top ? 0 : 0;
  const stack = [[0, top - depth], [r, top - depth]];
  if (p.kind === "counterbore" && p.cb_depth > 0) { const R = p.cb_diameter / 2; stack.push([r, top - p.cb_depth], [R, top - p.cb_depth], [R, top + over], [0, top + over]); }
  else if (p.kind === "countersink" && p.cs_diameter > p.diameter) { const R = p.cs_diameter / 2; stack.push([r, top - (R - r) / Math.tan((p.cs_angle * Math.PI) / 360)], [R, top], [0, top]); }
  else stack.push([r, top], [0, top]);
  return tag(new CrossSection([stack], "NonZero").revolve(), (n, c) => {
    const rr = Math.hypot(c[0], c[1]);
    if (Math.abs(n[2]) > 0.999) return {};
    const big = p.kind === "counterbore" && Math.abs(rr - p.cb_diameter / 2) < Math.abs(rr - r);
    return Math.abs(n[2]) > 1e-3 ? { key: "cone", type: "cone", axis: Z } : { key: big ? "cb" : "bore", type: "cylinder", radius: big ? p.cb_diameter / 2 : r, axis: Z };
  }, at);
}

function sketch(p, at) {
  const loops = (p.profiles ?? [p.profile]).map(loopPoints);
  if (loops.some((l) => l.length < 3)) throw new GeometryError("a sketch loop is open", "Close the outline so it goes all the way round.");
  const section = new CrossSection(loops, "EvenOdd");
  if (p.op === "revolve") return tag(section.revolve(0, p.angle), revolved, at);
  const f = planeRotation(p.plane);
  let solid = section.extrude(Math.abs(p.amount));
  if (p.amount < 0) solid = solid.translate([0, 0, p.amount]);
  const M = [...f.x, 0, ...f.y, 0, ...f.z, 0, ...f.origin, 1], end = p.until && unit(p.until.normal), whole = solid.transform(M);
  return tag(end ? whole.trimByPlane(end, dot(end, p.until.origin)) : whole, (n, c) => {
    if (end && Math.abs(dot(n, end)) > 0.999) return {};
    const nl = [dot(n, f.x), dot(n, f.y), dot(n, f.z)];
    if (Math.abs(nl[2]) > 0.999) return {};
    // a wall belongs to an arc when its facet is one of the short steps loopPoints made
    const q = sub(c, f.origin), at2 = [dot(q, f.x), dot(q, f.y)];
    for (const [i, items] of (p.profiles ?? [p.profile]).entries()) {
      let prev = null;
      for (const [k, item] of items.entries()) {
        const [t, ...v] = typeof item[0] === "string" ? item : ["L", ...item];
        const end = v.slice(-2);
        if (t === "A" && prev) {
          const arc = circleThrough(prev, [v[0], v[1]], end);
          if (arc && Math.abs(Math.hypot(at2[0] - arc.c[0], at2[1] - arc.c[1]) - arc.r) < arc.r * 0.004 + 0.002)
            return { key: `a${i}.${k}`, type: "cylinder", radius: arc.r, axis: { origin: add(add(f.origin, f.x, arc.c[0]), f.y, arc.c[1]), dir: f.z } };
        }
        prev = end;
      }
    }
    return {};
  }, at);
}

function circleThrough([ax, ay], [bx, by], [cx, cy]) {
  const d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by));
  if (Math.abs(d) < 1e-9) return null;
  const x = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d;
  const y = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d;
  return { c: [x, y], r: Math.hypot(ax - x, ay - y) };
}

export const MODIFIERS = { mend: { crumbs: 0 }, resize: { factor: [1, 1, 1], origin: [0, 0, 0] }, pushpull: { distance: 0, how: "straight" }, draft: { angle: 3, pull_dir: [0, 0, 1], neutral_origin: [0, 0, 0], neutral_normal: [0, 0, 1] }, fillet: { size: 1, only: false }, chamfer: { size: 1, size2: null, angle: null, side: [0, 0, 1], only: false }, without: { whole: false }, shell: { thickness: 2 }, linear_pattern: { count: 2, spacing: 20, direction: [1, 0, 0] }, mirror: { origin: [0, 0, 0], normal: [1, 0, 0], combine: true }, trim: { origin: [0, 0, 0], normal: [0, 0, 1] }, reshape: { by: null, to: null } };

/** The service's ready-made parts: a plain block here, with the names of their sizes. */
export function standIns(templates) {
  for (const { type, params } of templates) PRIMITIVES[type] ??= { d: Object.fromEntries(params.map((p) => [p.key, p.default])), b: (_, at) => tag(Manifold.cube([30, 20, 10], true), FLAT, at) };
}

export function checkParams(type, params) {
  const allowed = PRIMITIVES[type]?.d ?? MODIFIERS[type] ?? (type === "group" ? { _children: [] } : null);
  if (!allowed) throw new GeometryError(`unknown feature type "${type}"`, `Use one of ${[...Object.keys(PRIMITIVES), ...Object.keys(MODIFIERS)].join(", ")}.`);
  for (const key of Object.keys(params)) if (!key.startsWith("_") && !(key in allowed) && !(key === "center" && PRIMITIVES[type])) throw new GeometryError(`"${key}" is not a size of ${type}`, `Allowed: ${Object.keys(allowed).join(", ")}.`);
  for (const [key, value] of Object.entries(params)) {
    const sizes = ["size", "radius", "height", "diameter", "length", "width", "outer_r", "major_r", "minor_r", "thickness"].includes(key) ? [value].flat() : [];
    if (sizes.some((v) => typeof v === "number" && !(v > 0))) throw new GeometryError(`${key} must be more than 0`, `Give ${key} a size in millimetres.`);
  }
}

/** Replay features to one solid. */
export function evaluate(features) {
  let body = null;
  for (const f of features) {
    if (f.suppressed) continue;
    if (PRIMITIVES[f.type] || f.type === "group") {
      let piece;
      if (f.type === "group") {
        piece = evaluate(f.params._children);
        if (piece) piece = move(piece, f.transform);
      } else {
        const at = { pos: f.transform?.pos, rot: f.transform?.rot };
        if (f.params.center) at.pos = add(at.pos ?? [0, 0, 0], spin(rotationMatrix(at.rot ?? [0, 0, 0]), f.params.center));
        piece = PRIMITIVES[f.type].b({ ...PRIMITIVES[f.type].d, ...f.params }, at, f.mode);
      }
      if (!piece) continue;
      if (!body && f.mode !== "add") throw new GeometryError(`"${f.mode}" needs a solid to act on`, "Add a shape first, then cut from it.");
      body = !body ? piece : f.mode === "cut" ? body.subtract(piece) : f.mode === "intersect" ? body.intersect(piece) : body.add(piece);
    } else {
      if (!body) throw new GeometryError(`${f.type} needs a solid to act on`, "Add a shape first.");
      body = modify(body, f);
    }
    if (body.isEmpty()) throw new GeometryError(`${f.name ?? f.type} leaves nothing of the body`, "Make the cut smaller or move it.");
  }
  return body;
}

/** Moves holes, texts and sketches along with the face they stand on, after step `changed` took another size. `before` is the list as it was. */
export function follow(before, features, changed) {
  const from = features.findIndex((f) => f.id === changed) + 1;
  // How far along `way` the flat faces lie that look that way, the largest first.
  const flats = (steps, way) => { const body = evaluate(steps); return body ? topology(body).faces.filter((face) => face.normal && dot(face.normal, way) > 0.9999).sort((a, b) => b.area - a.area).map((face) => dot(face.center, way)) : []; };
  for (let i = from; i < features.length; i += 1) {
    const f = features[i], plane = f.type === "sketch" && typeof f.params.plane === "object" ? f.params.plane : null;
    if (f.type !== "hole" && f.type !== "text" && !plane) continue;
    const turn = rotationMatrix(f.transform?.rot ?? [0, 0, 0]), at = add(f.transform?.pos ?? [0, 0, 0], spin(turn, plane?.origin ?? [0, 0, 0])), way = spin(turn, unit(plane?.normal ?? [0, 0, 1])), far = dot(at, way);
    const same = (value) => Math.abs(value - far) < 1e-3, then = flats(before.slice(0, i), way), now = flats(features.slice(0, i), way);
    if (!then.some(same) || now.some(same) || !now.length) continue;
    f.transform = { ...f.transform, pos: add(f.transform?.pos ?? [0, 0, 0], way, now[0] - far) };
  }
}

function move(manifold, transform) {
  const m = rotationMatrix(transform?.rot ?? [0, 0, 0]), p = transform?.pos ?? [0, 0, 0];
  return manifold.transform([m[0][0], m[1][0], m[2][0], 0, m[0][1], m[1][1], m[2][1], 0, m[0][2], m[1][2], m[2][2], 0, ...p, 1]);
}

function modify(body, f) {
  const p = { ...MODIFIERS[f.type], ...f.params };
  if (f.type === "mend") return body;
  if (f.type === "resize") return body.translate(p.origin.map((v) => -v)).scale(p.factor).translate(p.origin);
  if (f.type === "linear_pattern") {
    const d = unit(p.direction); let out = body;
    for (let i = 1; i < p.count; i++) out = out.add(body.translate(add([0, 0, 0], d, i * p.spacing)));
    return out;
  }
  if (f.type === "mirror") {
    const n = unit(p.normal), k = 2 * dot(n, p.origin);
    const image = body.mirror(n).translate([n[0] * k, n[1] * k, n[2] * k]);
    return p.combine ? body.add(image) : image;
  }
  if (f.type === "trim") return body.trimByPlane(unit(p.normal), dot(unit(p.normal), p.origin));
  const topo = topology(body);
  if (f.type === "reshape") { // a side that bends stays one side here
    const at = f.target.corners.map((one) => one.at), to = p.to ?? at.map((one) => add(one, p.by)), found = new Set();
    const out = body.warp((v) => { const i = at.findIndex((one) => len(sub(one, v)) < 1e-3); if (i >= 0) { found.add(i); v[0] = to[i][0]; v[1] = to[i][1]; v[2] = to[i][2]; } });
    if (!(out.volume() > 1e-3)) throw new GeometryError("the part would run through itself", "Move it less far.");
    if (found.size < at.length) throw new GeometryError("the corner that was moved is not there any more", "Move another one.");
    return out;
  }
  if (f.type === "draft") { // the whole part leans here, around its middle
    const box = body.boundingBox(), up = unit(p.pull_dir), k = Math.tan((p.angle * Math.PI) / 180), middle = add(box.min, sub(box.max, box.min), 0.5), half = Math.max(1, ...sub(box.max, box.min)) / 2;
    return body.warp((v) => { const far = dot(sub(v, p.neutral_origin), up), by = 1 - (k * far) / half, out = sub(v, middle), high = dot(out, up); for (let i = 0; i < 3; i++) v[i] = middle[i] + up[i] * high + (out[i] - up[i] * high) * by; });
  }
  if (f.type === "pushpull") {
    let out = body;
    for (const target of f.target?.faces ?? [f.target]) {
      const face = findFace(topo, target);
      if (face.surfaceType !== "plane" && (p.how !== "follow" || face.surfaceType !== "cylinder")) throw new GeometryError("only a flat face can be pushed or pulled", "Pick a flat face.");
      if (p.how === "follow" && topo.faces.some((other) => other !== face && other.normal && face.normal && ![0, 1].includes(Math.round(Math.abs(dot(other.normal, face.normal)) * 1e4) / 1e4))) throw new GeometryError("the mock service does not let slopes go on", "Use the real service for this one.");
      const tool = face.normal ? prismFrom(topo, face, p.distance) : ringFrom(topo, face, p.distance);
      out = p.distance > 0 ? out.add(tool) : out.subtract(tool);
    }
    return out;
  }
  if (f.type === "without") { // a hole or a post that is one round side; the real service takes every kind
    let out = body;
    for (const target of f.target?.faces ?? [f.target]) {
      const face = findFace(topo, target);
      if (face.surfaceType !== "cylinder") throw new GeometryError("the part cannot close over it: the sides around it do not meet", "Take what is beside it away with it, or first.");
      const post = looksOut(topo, face), tool = ringFrom(topo, face, post ? -face.radius : face.radius);
      out = post ? out.subtract(tool) : out.add(tool);
    }
    return out;
  }
  if (f.type === "shell") {
    const open = findFace(topo, f.target); let core = body;
    for (const face of topo.faces) {
      if (face.surfaceType !== "plane") throw new GeometryError("the mock service can only shell a body with flat faces", "Use the real service for this one.");
      if (face !== open) core = core.trimByPlane(face.normal.map((v) => -v), -(dot(face.normal, face.center) - p.thickness));
    }
    if (core.isEmpty() || core.volume() < 1e-3) throw new GeometryError(`a ${p.thickness} mm wall leaves no room inside`, "Use a thinner wall.");
    return body.subtract(core);
  }
  let out = body;
  for (const target of f.target?.edges ?? []) out = treatEdge(out, topo, findEdge(topo, target), f.type, p.size, p);
  return out;
}

/** Whether a round side is a post, and not the wall of a hole. */
function looksOut(topo, face) {
  const { origin, dir } = face.axis, way = unit(dir), three = [0, 1, 2].map((k) => topo.vertex(topo.tri[face.triangleStart * 3 + k])), off = sub(three[0], origin);
  return dot(cross(sub(three[1], three[0]), sub(three[2], three[0])), sub(off, way.map((v) => v * dot(off, way)))) > 0;
}

/** What a round side gains or loses when it goes `distance` out of the material. */
function ringFrom(topo, face, distance) {
  const { origin, dir } = face.axis, way = unit(dir), f = planeRotation({ origin, normal: way });
  const out = looksOut(topo, face) ? 1 : -1;
  let low = Infinity, high = -Infinity;
  for (let i = face.triangleStart * 3; i < (face.triangleStart + face.triangleCount) * 3; i++) { const h = dot(sub(topo.vertex(topo.tri[i]), origin), way); low = Math.min(low, h); high = Math.max(high, h); }
  const [small, large] = [face.radius, face.radius + out * distance].sort((a, b) => a - b);
  if (small < 0) throw new GeometryError("this side cannot go that far", "Pull it less far.");
  const circle = (r) => CrossSection.circle(r, 256), lap = face.radius === small ? [small * 0.5, large] : [small, large * 1.02], ring = (small < 1e-6 ? circle(lap[1]) : circle(lap[1]).subtract(circle(lap[0]))).extrude(high - low).translate([0, 0, low]);
  return tag(ring.transform([...f.x, 0, ...f.y, 0, ...f.z, 0, ...f.origin, 1]), (normal) => (Math.abs(dot(normal, way)) > 0.999 ? {} : { key: "pull", type: "cylinder", radius: face.radius + out * distance, axis: { origin, dir: way } }), {});
}

function prismFrom(topo, face, distance) {
  const n = face.normal, f = planeRotation({ origin: face.center, normal: n });
  const tris = [];
  for (let i = face.triangleStart; i < face.triangleStart + face.triangleCount; i++) {
    const t = [0, 1, 2].map((k) => { const q = sub(topo.vertex(topo.tri[i * 3 + k]), face.center); return [dot(q, f.x), dot(q, f.y)]; });
    tris.push(new CrossSection([t], "Positive"));
  }
  let solid = CrossSection.union(tris).extrude(Math.abs(distance));
  if (distance < 0) solid = solid.translate([0, 0, distance]);
  return tag(solid.transform([...f.x, 0, ...f.y, 0, ...f.z, 0, ...f.origin, 1]), FLAT, {});
}

function treatEdge(body, topo, edge, kind, size, { size2, angle, side = [0, 0, 1] } = {}) {
  if (kind === "chamfer" && edge.curveType === "circle") return bevelArc(body, topo, edge, size);
  if (edge.curveType !== "line") throw new GeometryError("the mock service can only treat straight edges", "Use the real service for round edges.");
  const [fa, fb] = edge.between.map((i) => topo.faces[i]);
  const dir = unit(sub(edge.end, edge.start)), l = len(sub(edge.end, edge.start));
  const inward = (face, other) => { let v = unit(cross(face.normal, dir)); if (dot(v, other.normal) > 0) v = v.map((x) => -x); return v; };
  const u = inward(fa, fb), v = inward(fb, fa);
  const room = Math.min(faceDepth(topo, fa, edge.start, u), faceDepth(topo, fb, edge.start, v));
  if (size >= room) throw new GeometryError(`${size} mm is too big for this edge`, `The largest that fits is just under ${room.toFixed(1)} mm. The trouble is at the edge around (${edge.center.map((one) => one.toFixed(2)).join(", ")}).`);
  const at = (a, b) => [a, b];
  const e = 0.01;
  let section;
  if (kind === "chamfer") {
    // u lies in the first side and v in the second. The size is on the one that looks most along `side`.
    const other = size2 || (angle ? size * Math.tan((angle * Math.PI) / 180) : size), [a, b] = dot(fa.normal, side) >= dot(fb.normal, side) ? [size, other] : [other, size];
    section = [at(-e, -e), at(a + e, -e), at(-e, b + e)];
  }
  else section = [at(-e, -e), at(size, -e), ...Array.from({ length: 19 }, (_, i) => { const a = -Math.PI / 2 - (i / 18) * (Math.PI / 2); return at(size + size * Math.cos(a), size + size * Math.sin(a)); }), at(-e, size)];
  // u, v, dir span the corner; swap so the frame stays right handed
  const right = dot(cross(u, v), dir) > 0; const [x, y] = right ? [u, v] : [v, u];
  const tool = new CrossSection([section], "NonZero").extrude(l + 2 * e).translate([0, 0, -e]);
  const placed = tag(tool.transform([...x, 0, ...y, 0, ...dir, 0, ...edge.start, 1]), (n, c) => {
    if (Math.abs(dot(n, dir)) > 0.999 || dot(n, u) < -0.999 || dot(n, v) < -0.999) return {};
    return kind === "chamfer" ? {} : { key: "f", type: "cylinder", radius: size, axis: { origin: add(add(edge.start, u, size), v, size), dir } };
  }, {});
  return body.subtract(placed);
}

/** A bevel along the outer edge of a flat face where that edge is an arc: a triangle turned about the arc's axis. */
function bevelArc(body, topo, edge, size) {
  const flat = edge.between.map((i) => topo.faces[i]).find((face) => face.normal), line = topo.lines[topo.edges.indexOf(edge)];
  const { origin, dir } = edge.axis, up = flat.normal, r = edge.radius, e = 0.01, out = (p) => unit(sub(p, origin));
  if (Math.abs(dot(up, dir)) < 0.999) throw new GeometryError("the mock service cannot bevel this edge", "Use the real service for this one.");
  const from = dot(cross(sub(line[0], origin), sub(line[1], origin)), up) > 0 ? line[0] : line.at(-1);
  const x = out(from), y = cross(up, x), sweep = edge.closed ? 360 : (edge.length / r) * (180 / Math.PI);
  const ring = new CrossSection([[[r - size - e, e], [r + e, -size - e], [r + e, e]]], "NonZero").revolve(0, sweep);
  return body.subtract(tag(ring.transform([...x, 0, ...y, 0, ...up, 0, ...origin, 1]), (n) => (Math.abs(dot(n, up)) > 0.999 || Math.abs(dot(n, up)) < 1e-3 ? {} : { key: "bevel", type: "cone", axis: { origin, dir } }), {}));
}

function faceDepth(topo, face, from, dir) {
  let depth = 0;
  for (let i = face.triangleStart * 3; i < (face.triangleStart + face.triangleCount) * 3; i++) depth = Math.max(depth, dot(sub(topo.vertex(topo.tri[i]), from), dir));
  return depth;
}

function pick(list, target, size, what) {
  const fp = target?.fingerprint, id = target?.id ?? target?.selector;
  if (fp?.center) {
    let best = null, score = Infinity;
    for (const item of list) { const s = len(sub(item.center, fp.center)) + Math.abs(item[size] - (fp[size] ?? item[size])) * 0.01; if (s < score) { score = s; best = item; } }
    if (best && score < 5) return best;
  }
  const found = id && list.find((item) => item.id === id || item.id.endsWith(`.${id}`));
  if (!found) throw new GeometryError(`that ${what} is not on the body any more`, `Pick the ${what} again.`);
  return found;
}
const findFace = (topo, target) => pick(topo.faces, target, "area", "face");
const findEdge = (topo, target) => pick(topo.edges, target, "length", "edge");

/** Faces, edges and triangles in the shape today's manifest has them, plus the exact extras from CONTRACT.md. */
/** A body.split: where the cuts lie along `normal`, and a place for a pin on each side of the middle where there is material all around. */
export function divide(manifold, { normal, at, pieces = 2, pins }) {
  const way = unit(normal), frame = planeRotation({ origin: [0, 0, 0], normal: way }), { min, max } = manifold.transform([frame.x[0], frame.y[0], way[0], 0, frame.x[1], frame.y[1], way[1], 0, frame.x[2], frame.y[2], way[2], 0, 0, 0, 0, 1]).boundingBox();
  const cuts = at ?? Array.from({ length: pieces - 1 }, (_, i) => min[2] + ((max[2] - min[2]) * (i + 1)) / pieces);
  if (cuts.some((cut) => cut <= min[2] || cut >= max[2])) throw new GeometryError("a cut must go through the part", "Move the cut.");
  const sizes = pins && { depth: 2 * pins.diameter, hole: pins.diameter + 2 * (pins.gap ?? 0.2) }, wide = max[0] - min[0] > max[1] - min[1] ? 0 : 1, places = [];
  for (const cut of pins ? cuts : []) for (const side of [0.2, 0.8]) {
    const spot = [0, 1].map((i) => min[i] + (max[i] - min[i]) * (i === wide ? side : 0.5)), place = add(add(add([0, 0, 0], frame.x, spot[0]), frame.y, spot[1]), way, cut);
    const plug = Manifold.cylinder(2 * sizes.depth + 2, sizes.hole / 2 + 1, sizes.hole / 2 + 1, 24, true).transform([...frame.x, 0, ...frame.y, 0, ...way, 0, ...place, 1]);
    if (plug.subtract(manifold).volume() < 1e-3) places.push({ cut, place });
  }
  return { way, cuts, sizes, places };
}

export function topology(manifold) {
  const mesh = manifold.getMesh();
  const P = mesh.vertProperties, np = mesh.numProp, T = mesh.triVerts;
  const weld = new Map(); const node = new Int32Array(P.length / np);
  for (let i = 0; i < node.length; i++) { const k = `${Math.round(P[i * np] * 1e4)},${Math.round(P[i * np + 1] * 1e4)},${Math.round(P[i * np + 2] * 1e4)}`; if (!weld.has(k)) weld.set(k, i); node[i] = weld.get(k); }
  const vertex = (i) => [P[i * np], P[i * np + 1], P[i * np + 2]];
  const nt = T.length / 3; const label = new Array(nt);
  for (let r = 0; r < mesh.runOriginalID.length; r++) for (let t = mesh.runIndex[r] / 3; t < mesh.runIndex[r + 1] / 3; t++) label[t] = `${mesh.runOriginalID[r]}:${mesh.faceID[t]}`;
  const sides = new Map();
  for (let t = 0; t < nt; t++) for (let k = 0; k < 3; k++) {
    const a = node[T[t * 3 + k]], b = node[T[t * 3 + ((k + 1) % 3)]]; const key = a < b ? `${a},${b}` : `${b},${a}`;
    if (!sides.has(key)) sides.set(key, []); sides.get(key).push(t);
  }
  const face = new Int32Array(nt).fill(-1); const near = Array.from({ length: nt }, () => []);
  for (const list of sides.values()) for (const a of list) for (const b of list) if (a !== b && label[a] === label[b]) near[a].push(b);
  let count = 0;
  for (let t = 0; t < nt; t++) { if (face[t] >= 0) continue; const stack = [t]; face[t] = count; while (stack.length) for (const n of near[stack.pop()]) if (face[n] < 0) { face[n] = count; stack.push(n); } count++; }
  const order = [...Array(nt).keys()].sort((a, b) => face[a] - face[b]);
  const tri = new Uint32Array(nt * 3); order.forEach((t, i) => tri.set([node[T[t * 3]], node[T[t * 3 + 1]], node[T[t * 3 + 2]]], i * 3));
  const faces = [];
  for (let i = 0; i < nt; ) {
    const id = face[order[i]]; const start = i; while (i < nt && face[order[i]] === id) i++;
    const [run, fid] = label[order[start]].split(":").map(Number); const def = surfaces.get(run)?.[fid] ?? { type: "plane" };
    let area = 0, c = [0, 0, 0], n = [0, 0, 0];
    for (let t = start; t < i; t++) { const [a, b, d] = [0, 1, 2].map((k) => vertex(tri[t * 3 + k])); const x = cross(sub(b, a), sub(d, a)), w = len(x) / 2; area += w; n = add(n, x, 0.5); c = add(c, [(a[0] + b[0] + d[0]) / 3, (a[1] + b[1] + d[1]) / 3, (a[2] + b[2] + d[2]) / 3], w); }
    faces.push({ id: `o1.f${id + 1}`, ordinal: id + 1, surfaceType: def.type, area, center: c.map((v) => v / area), normal: def.type === "plane" ? unit(n) : null, triangleStart: start, triangleCount: i - start, ...(def.radius ? { radius: def.radius } : {}), ...(def.axis ? { axis: def.axis } : {}) });
  }
  const chains = new Map();
  for (const [key, list] of sides) { const fs = [...new Set(list.map((t) => face[t]))]; if (fs.length === 2) { const k = fs.sort((a, b) => a - b).join(); if (!chains.has(k)) chains.set(k, []); chains.get(k).push(key.split(",").map(Number)); } }
  const edges = [], lines = [];
  for (const [pair, segments] of chains) for (const line of chain(segments)) {
    const pts = line.map(vertex); const n = edges.length + 1; let length = 0; for (let i = 1; i < pts.length; i++) length += len(sub(pts[i], pts[i - 1]));
    const closed = line[0] === line.at(-1); const straight = !closed && Math.abs(len(sub(pts.at(-1), pts[0])) - length) < 1e-3;
    const shape = straight ? null : circleOf(pts);
    edges.push({ id: `o1.e${n}`, ordinal: n, curveType: straight ? "line" : shape ? "circle" : "bspline", length: shape?.closed ? 2 * Math.PI * shape.radius : length, center: shape?.closed ? shape.axis.origin : pts.length === 2 ? add(pts[0], sub(pts[1], pts[0]), 0.5) : pts[pts.length >> 1], start: pts[0], end: pts.at(-1), between: pair.split(",").map(Number), ...(shape ?? {}) });
    lines.push(pts);
  }
  return { faces, edges, lines, tri, vertex };
}

function circleOf(pts) {
  const closed = len(sub(pts[0], pts.at(-1))) < 1e-6; const n3 = Math.floor(pts.length / 3) || 1; const [a, b, c] = [pts[0], pts[n3], pts[Math.min(2 * n3, pts.length - 1)]];
  const ab = sub(b, a), ac = sub(c, a), n = cross(ab, ac), nn = dot(n, n); if (nn < 1e-12) return null;
  const o = add(a, add(cross(n, ab).map((v) => v * dot(ac, ac)), cross(ac, n), dot(ab, ab)), 1 / (2 * nn)); const radius = len(sub(a, o));
  if (pts.some((p) => Math.abs(len(sub(p, o)) - radius) > 0.01)) return null;
  return { radius, axis: { origin: o, dir: unit(n) }, closed };
}

function chain(segments) {
  const at = new Map(); segments.forEach(([a, b], i) => { for (const n of [a, b]) { if (!at.has(n)) at.set(n, []); at.get(n).push(i); } });
  const used = new Set(), out = [];
  const walk = (start) => { const line = [start]; for (;;) { const i = at.get(line.at(-1)).find((s) => !used.has(s)); if (i === undefined) return line; used.add(i); line.push(segments[i][0] === line.at(-1) ? segments[i][1] : segments[i][0]); } };
  for (const [n, list] of at) if (list.length !== 2) while (list.some((s) => !used.has(s))) out.push(walk(n));
  segments.forEach(([a], i) => { if (!used.has(i)) out.push(walk(a)); });
  return out;
}

export function measure(manifold) {
  const b = manifold.boundingBox();
  return { size: sub(b.max, b.min).map((v) => +v.toFixed(4)), volume: +manifold.volume().toFixed(3), bbox_min: [...b.min], bbox_max: [...b.max], units: "mm", volume_units: "mm3" };
}

/** The binary mesh from CONTRACT.md. */
export function encodeMesh(topo) {
  const positions = [], normals = [], index = [], points = [], faces = [], edges = [];
  for (const f of topo.faces) {
    const local = new Map(), sums = [], first = index.length / 3, base = positions.length / 3;
    for (let t = f.triangleStart; t < f.triangleStart + f.triangleCount; t++) {
      const ids = [0, 1, 2].map((k) => topo.tri[t * 3 + k]); const [a, b, c] = ids.map(topo.vertex); const n = cross(sub(b, a), sub(c, a));
      for (const [k, id] of ids.entries()) { if (!local.has(id)) { local.set(id, sums.length); sums.push([0, 0, 0]); positions.push(...[a, b, c][k]); } sums[local.get(id)] = add(sums[local.get(id)], n); index.push(base + local.get(id)); }
    }
    normals.push(...sums.flatMap(unit)); faces.push({ id: f.id, first, count: f.triangleCount });
  }
  topo.lines.forEach((line, i) => { edges.push({ id: topo.edges[i].id, first: points.length / 3, count: line.length }); points.push(...line.flat()); });
  let head = JSON.stringify({ vertices: positions.length / 3, triangles: index.length / 3, edgePoints: points.length / 3, faces, edges }); head = head.padEnd(Math.ceil(head.length / 4) * 4, " ");
  const size = Buffer.alloc(4); size.writeUInt32LE(head.length);
  return Buffer.concat([size, Buffer.from(head), ...[new Float32Array(positions), new Float32Array(normals), new Uint32Array(index), new Float32Array(points)].map((a) => Buffer.from(a.buffer))]);
}

export { Manifold, move };
