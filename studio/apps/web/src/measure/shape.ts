// A face, an edge or a corner as something to measure: its exact form as the service gives it, bounded by its mesh. The
// mesh only says where on the form a place lies; every number comes from the form itself.

import * as THREE from "three";
import type { Edge, Face } from "@/doc/types";

export type V = THREE.Vector3;
/** The point of a shape that is nearest to a place, and whether it is exact or only as good as the mesh. */
type Near = { at: V; exact: boolean };
export type Shape = {
  kind: "point" | "line" | "circle" | "curve" | "plane" | "cylinder" | "cone" | "sphere" | "torus" | "surface";
  /** What lies in the middle of it: a point, or a point on its axis. */
  middle: V;
  /** The way a flat face looks, a line runs, or an axis points. */
  way: V | null;
  radius: number | null;
  /** Some points of it, to begin a search from. */
  spread: V[];
  nearest: (to: V) => Near;
  ends: [V, V] | null;
  length: number | null;
  area: number | null;
  closed: boolean;
};

const v = (at: readonly number[]) => new THREE.Vector3(at[0], at[1], at[2]);
const along = (from: V, way: V, by: number) => from.clone().addScaledVector(way, by);
/** The part of `at` that stands square to the axis, and how far along the axis it is. */
function about(at: V, origin: V, dir: V) {
  const rel = at.clone().sub(origin), up = rel.dot(dir), out = rel.addScaledVector(dir, -up);
  return { up, out, far: out.length() };
}
const square = (dir: V) => new THREE.Vector3(Math.abs(dir.x) < 0.9 ? 1 : 0, Math.abs(dir.x) < 0.9 ? 0 : 1, 0).cross(dir).normalize();

export function pointShape(at: V): Shape {
  return { kind: "point", middle: at, way: null, radius: null, spread: [at], nearest: () => ({ at: at.clone(), exact: true }), ends: null, length: null, area: null, closed: false };
}

/** `line` is the edge as the mesh draws it. Everything in the frame of the body. */
export function edgeShape(edge: Edge, line: V[]): Shape {
  const start = edge.start ? v(edge.start) : line[0], end = edge.end ? v(edge.end) : line[line.length - 1];
  const base = { spread: thin(line, 12), ends: [start, end] as [V, V], length: edge.length, area: null, closed: Boolean(edge.closed) };
  if (edge.curveType === "line") {
    const way = end.clone().sub(start), long = way.length() || 1;
    way.divideScalar(long);
    return { ...base, kind: "line", middle: along(start, way, long / 2), way, radius: null, nearest: (to) => ({ at: along(start, way, Math.min(long, Math.max(0, to.clone().sub(start).dot(way)))), exact: true }) };
  }
  const onLine = (to: V) => nearestOn(line, to);
  if (edge.radius && edge.axis) {
    const origin = v(edge.axis.origin), dir = v(edge.axis.dir).normalize(), radius = edge.radius;
    // From the start round to a place, the way the edge goes.
    const u = start.clone().sub(origin).normalize(), w = new THREE.Vector3().crossVectors(dir, u), turn = (at: V) => { const rel = at.clone().sub(origin), angle = Math.atan2(rel.dot(w), rel.dot(u)); return angle < 0 ? angle + 2 * Math.PI : angle; };
    const back = !edge.closed && line.length > 2 && turn(line[Math.floor(line.length / 2)]) > turn(end), whole = turn(end);
    return {
      ...base, kind: "circle", middle: origin, way: dir, radius,
      nearest: (to) => {
        const { out, far } = about(to, origin, dir), at = along(origin, far < 1e-9 ? u : out.divideScalar(far), radius);
        if (edge.closed || (back ? turn(at) >= whole : turn(at) <= whole)) return { at, exact: true };
        return { at: (to.distanceToSquared(start) < to.distanceToSquared(end) ? start : end).clone(), exact: true };
      },
    };
  }
  return { ...base, kind: "curve", middle: v(edge.center), way: null, radius: null, nearest: (to) => ({ at: onLine(to), exact: false }) };
}

function nearestOn(line: V[], to: V) {
  let best = line[0], least = Infinity;
  const piece = new THREE.Line3(), at = new THREE.Vector3();
  for (let i = 1; i < line.length; i += 1) {
    piece.set(line[i - 1], line[i]).closestPointToPoint(to, true, at);
    const far = at.distanceToSquared(to);
    if (far < least) { least = far; best = at.clone(); }
  }
  return best.clone();
}

const thin = (points: V[], most: number) => (points.length <= most ? points : Array.from({ length: most }, (_, i) => points[Math.floor((i * points.length) / most)]));

/** The exact form of a face, or null for a free one: the nearest point of the whole form to a place. */
export function formOf(face: Face): ((to: V) => V) | null {
  if (face.surfaceType === "plane" && face.normal) {
    const at = v(face.center), way = v(face.normal);
    return (to) => along(to, way, -to.clone().sub(at).dot(way));
  }
  if (!face.axis || !face.radius) return null;
  const origin = v(face.axis.origin), dir = v(face.axis.dir).normalize(), { radius } = face, aside = square(dir);
  const outward = (to: V) => { const { up, out, far } = about(to, origin, dir); return { up, far, out: far < 1e-9 ? aside.clone() : out.divideScalar(far) }; };
  switch (face.surfaceType) {
    case "cylinder": return (to) => { const { up, out } = outward(to); return along(along(origin, dir, up), out, radius); };
    case "sphere": return (to) => { const way = to.clone().sub(origin), far = way.length(); return along(origin, far < 1e-9 ? aside : way.divideScalar(far), radius); };
    case "torus": return (to) => { const { out } = outward(to), ring = along(origin, out, face.major_radius ?? 0), way = to.clone().sub(ring), far = way.length(); return along(ring, far < 1e-9 ? dir : way.divideScalar(far), radius); };
    case "cone": {
      const lean = THREE.MathUtils.degToRad(face.angle ?? 0);
      // On the slanted line through (radius, 0) that goes out by sin as it goes up by cos.
      return (to) => { const { up, far, out } = outward(to), t = (far - radius) * Math.sin(lean) + up * Math.cos(lean); return along(along(origin, dir, t * Math.cos(lean)), out, radius + t * Math.sin(lean)); };
    }
    default: return null;
  }
}

/** `corners` holds three points for every triangle of the face; `edges` are all edges of the body. */
export function faceShape(face: Face, corners: Float32Array, edges: Shape[]): Shape {
  const count = corners.length / 9, form = formOf(face), names = new Map<string, number>(), at = (i: number) => new THREE.Vector3().fromArray(corners, i * 3);
  const name = (i: number) => { const key = `${Math.round(corners[i * 3] * 1e4)},${Math.round(corners[i * 3 + 1] * 1e4)},${Math.round(corners[i * 3 + 2] * 1e4)}`; let id = names.get(key); if (id === undefined) names.set(key, (id = names.size)); return id; };
  // A side that only one triangle has is on the border. A border side that lies on an edge is that edge.
  const sides = new Map<string, number>(), side = (a: number, b: number) => (a < b ? `${a}/${b}` : `${b}/${a}`), ids = Array.from({ length: count * 3 }, (_, i) => name(i));
  for (let t = 0; t < count; t += 1) for (let k = 0; k < 3; k += 1) { const key = side(ids[t * 3 + k], ids[t * 3 + ((k + 1) % 3)]); sides.set(key, (sides.get(key) ?? 0) + 1); }
  const own = edges.filter((edge) => edge.spread.every((point) => names.has(`${Math.round(point.x * 1e4)},${Math.round(point.y * 1e4)},${Math.round(point.z * 1e4)}`)));
  const rim = new Set([...sides].flatMap(([key, users]) => (users === 1 ? key.split("/").map(Number) : [])));
  const triangle = new THREE.Triangle(), found = new THREE.Vector3(), part = new THREE.Vector3();
  const load = (t: number) => { triangle.a.fromArray(corners, t * 9); triangle.b.fromArray(corners, t * 9 + 3); triangle.c.fromArray(corners, t * 9 + 6); };
  const onMesh = (to: V) => {
    const best = new THREE.Vector3();
    let least = Infinity, which = 0;
    for (let t = 0; t < count; t += 1) {
      load(t);
      triangle.closestPointToPoint(to, found);
      const far = found.distanceToSquared(to);
      if (far < least) { least = far; which = t; best.copy(found); }
    }
    return { best, which, far: Math.sqrt(least) };
  };
  // How far the flat triangles stay off the bent form at most.
  let sag = 1e-4;
  if (form) for (let t = 0; t < count; t += 1) { load(t); for (const at of [triangle.a.clone().add(triangle.b), triangle.b.clone().add(triangle.c), triangle.c.clone().add(triangle.a)]) { at.multiplyScalar(0.5); sag = Math.max(sag, at.distanceTo(form(at)) * 1.1); } }
  const nearest = (to: V): Near => {
    const { best, which } = onMesh(to);
    load(which);
    triangle.getBarycoord(best, part);
    // Weight 0 at a corner means the place is on the side opposite to it, and two of them that it is on the third corner.
    const zero = [part.x, part.y, part.z].map((weight) => weight < 1e-6), corner = (k: number) => ids[which * 3 + (k % 3)];
    const border = [0, 1, 2].some((k) => zero[k] && (zero[(k + 1) % 3] ? rim.has(corner(k + 2)) : sides.get(side(corner(k + 1), corner(k + 2))) === 1));
    const choices: Near[] = own.map((edge) => edge.nearest(to));
    if (!border || !own.length) {
      if (!form) choices.push({ at: best, exact: false });
      else {
        // The whole form can be nearer on a side that this face does not have.
        const on = form(to);
        choices.push({ at: form(best), exact: true });
        if (onMesh(on).far <= sag) choices.push({ at: on, exact: true });
      }
    }
    return choices.reduce((one, two) => (two.at.distanceToSquared(to) < one.at.distanceToSquared(to) ? two : one));
  };
  const kind = (["plane", "cylinder", "cone", "sphere", "torus"] as const).find((one) => one === face.surfaceType && form) ?? "surface";
  return {
    kind, middle: kind === "plane" || !face.axis ? v(face.center) : v(face.axis.origin), way: kind === "plane" ? v(face.normal!) : face.axis && kind !== "sphere" ? v(face.axis.dir).normalize() : null,
    radius: face.radius ?? null, spread: [...thin(Array.from({ length: count * 3 }, (_, i) => at(i)), 14), v(face.center)].map((point) => nearest(point).at), nearest, ends: null, length: null, area: face.area, closed: false,
  };
}

/** The same shape where a body stands. The move has no scaling, so lengths stay. */
export function placed(shape: Shape, matrix: THREE.Matrix4): Shape {
  const back = matrix.clone().invert(), move = (at: V) => at.clone().applyMatrix4(matrix);
  return { ...shape, middle: move(shape.middle), way: shape.way && shape.way.clone().transformDirection(matrix), spread: shape.spread.map(move), ends: shape.ends && [move(shape.ends[0]), move(shape.ends[1])], nearest: (to) => { const near = shape.nearest(to.clone().applyMatrix4(back)); return { at: near.at.applyMatrix4(matrix), exact: near.exact }; } };
}
