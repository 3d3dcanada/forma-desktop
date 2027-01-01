// Places on a flat face: where they are, how far from its edges, and what they catch on. In the body's own frame.

import * as THREE from "three";
import type { Vec3 } from "@/doc/types";
import type { BodyView } from "./BodyView";
import { amongLetters } from "./letters";

/** A straight line a distance is measured from: an edge of the face, or a line through its middle when it has too few. */
export type Line = { at: THREE.Vector3; along: THREE.Vector3; edge: string | null; /** Of an edge. */ long?: number };
export type Flat = { view: BodyView; id: string; centre: THREE.Vector3; normal: THREE.Vector3; lines: Line[]; centres: THREE.Vector3[]; /** A place on a scanned shape that is not flat there: the plane that lies on it. */ round?: true };

const v = (at: Vec3) => new THREE.Vector3(...at);

export function flat(view: BodyView, id: string): Flat | null {
  const face = view.face(id);
  if (!face?.normal || face.surfaceType !== "plane") return null;
  const letter = amongLetters(view.body); // nobody measures from the foot of an A
  const centre = v(face.center), normal = v(face.normal).normalize(), edges = edgesOf(view, id).flatMap((edge) => view.edge(edge) ?? []).filter((edge) => !letter(v(edge.center)));
  const lines: Line[] = edges.flatMap((edge) => (edge.curveType === "line" && edge.start && edge.end ? [{ at: v(edge.start), along: v(edge.end).sub(v(edge.start)).normalize(), edge: edge.id, long: v(edge.start).distanceTo(v(edge.end)) }] : []));
  const centres = edges.flatMap((edge) => (edge.axis && edge.radius && Math.abs(v(edge.axis.dir).normalize().dot(normal)) > 0.9999 ? [onPlane(v(edge.axis.origin), centre, normal)] : []));
  return { view, id, centre, normal, lines, centres: [centre, ...centres] };
}

const caster = new THREE.Raycaster();
/** Where the surface is, straight below or above a point of a plane: how far along the normal, or null beside the part. */
function height(view: BodyView, at: THREE.Vector3, normal: THREE.Vector3, reach: number) {
  const { matrix } = view.group, way = normal.clone().transformDirection(matrix).negate();
  caster.set(at.clone().addScaledVector(normal, reach).applyMatrix4(matrix), way);
  const hit = view.raycast(caster);
  return hit && hit.distance < 2 * reach ? reach - hit.distance : null;
}

/** The plane that lies on a round place as a coin of this radius would. */
export function tangent(view: BodyView, id: string, point: THREE.Vector3, normal: THREE.Vector3, radius: number): Flat {
  let way = normal.clone().normalize();
  for (let turn = 0; turn < 2; turn += 1) {
    const [u, w] = axes(way), around = Array.from({ length: 12 }, (_, i) => {
      const a = (i * Math.PI) / 6, off = u.clone().multiplyScalar(Math.cos(a) * radius).addScaledVector(w, Math.sin(a) * radius), far = height(view, point.clone().add(off), way, radius);
      return far === null ? null : off.addScaledVector(way, far);
    });
    const sum = around.reduce<THREE.Vector3>((all, one, i) => { const next = around[(i + 1) % 12]; return one && next ? all.add(one.clone().cross(next)) : all; }, new THREE.Vector3());
    if (sum.lengthSq() < 1e-12) break;
    way = sum.normalize();
  }
  return { view, id, centre: point.clone(), normal: way, lines: [], centres: [], round: true };
}

/** How far the surface rises above that plane and falls below it under a rectangle, and how much of it lies beside the part, 0 to 1. */
export function lie(face: Flat, spot: THREE.Vector3, [u, w]: [THREE.Vector3, THREE.Vector3], [a, b]: [number, number]) {
  let rise = 0, drop = 0, off = 0;
  const across = 8, up = 4, reach = Math.max(a, b, 1);
  for (let i = 0; i <= across; i += 1) for (let j = 0; j <= up; j += 1) {
    const far = height(face.view, spot.clone().addScaledVector(u, a * ((2 * i) / across - 1)).addScaledVector(w, b * ((2 * j) / up - 1)), face.normal, reach);
    if (far === null) off += 1;
    else { rise = Math.max(rise, far); drop = Math.max(drop, -far); }
  }
  return { rise, drop, off: off / ((across + 1) * (up + 1)) };
}

/** The flat face a point lies on, looking the way it faces. For a hole that is there already. */
export function flatAt(view: BodyView, at: Vec3, normal: THREE.Vector3): Flat | null {
  const point = v(at);
  const faces = view.entry.faces.filter((face) => face.surfaceType === "plane" && face.normal && v(face.normal).dot(normal) > 0.9999 && Math.abs(point.clone().sub(v(face.center)).dot(normal)) < 0.01);
  const best = faces.sort((a, b) => b.area - a.area)[0]; // the bottom of a counterbore is never at the hole's own height
  return best ? flat(view, best.id) : null;
}

const onPlane = (point: THREE.Vector3, centre: THREE.Vector3, normal: THREE.Vector3) => point.addScaledVector(normal, centre.clone().sub(point).dot(normal));

/** The two directions of a face: along the body's X where the face allows it, and square to that. */
export function axes(normal: THREE.Vector3): [THREE.Vector3, THREE.Vector3] {
  const x = Math.abs(normal.x) < 0.9 ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 1, 0);
  const u = x.addScaledVector(normal, -x.dot(normal)).normalize();
  return [u, new THREE.Vector3().crossVectors(normal, u)];
}

/** The two directions of a face as letters on it are read, to the right and up, for a body that stands as it does now. */
export function reading({ normal, view }: Flat): [THREE.Vector3, THREE.Vector3] {
  const back = view.group.matrix.clone().invert(), own = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z).transformDirection(back);
  const along = (way: THREE.Vector3) => way.addScaledVector(normal, -way.dot(normal)).normalize(), up = own(0, 0, 1);
  if (Math.abs(up.dot(normal)) < 0.97) { along(up); return [up.clone().cross(normal), up]; }
  const right = along(own(1, 0, 0)); // on top and below: from left to right as it stands
  return [right, normal.clone().cross(right)];
}

/** How far a face reaches along a direction. */
export function spanOf({ view, id }: Flat, way: THREE.Vector3) {
  const part = view.data.faces.find((item) => item.id === id), at = new THREE.Vector3();
  let low = Infinity, high = -Infinity;
  if (part) for (let i = part.first * 3; i < (part.first + part.count) * 3; i += 1) { const far = at.fromArray(view.data.positions, view.data.index[i] * 3).dot(way); low = Math.min(low, far); high = Math.max(high, far); }
  return Math.max(0, high - low);
}

/** Square to a line, in the plane of the face. */
const square = (face: Flat, line: Line) => new THREE.Vector3().crossVectors(face.normal, line.along);
export const away = (face: Flat, line: Line, point: THREE.Vector3) => point.clone().sub(line.at).dot(square(face, line));
export const foot = (face: Flat, line: Line, point: THREE.Vector3) => point.clone().addScaledVector(square(face, line), -away(face, line, point));

/** How far a point is from the edge itself. The line it lies on goes on past its ends, where nobody sees anything to measure from. */
const apart = (face: Flat, line: Line, point: THREE.Vector3) => { const on = point.clone().sub(line.at).dot(line.along); return Math.hypot(away(face, line, point), Math.max(0, -on, on - (line.long ?? Infinity))); };

/** The nearest edge and the nearest one that runs another way. */
export function guides(face: Flat, point: THREE.Vector3): [Line, Line] {
  const near = [...face.lines].sort((a, b) => apart(face, a, point) - apart(face, b, point));
  const [u, w] = axes(face.normal), middle = [u, w].map((along): Line => ({ at: face.centre, along, edge: null }));
  const first = near[0] ?? middle[0], other = (line: Line) => Math.abs(line.along.dot(first.along)) < 0.97;
  return [first, near.find(other) ?? middle.find(other)!];
}

/** The point that lies at these distances from two lines. */
export function meet(face: Flat, [a, b]: [Line, Line], [da, db]: [number, number]) {
  const p = square(face, a), q = square(face, b), c = p.dot(q), ra = da + a.at.dot(p), rb = db + b.at.dot(q), k = 1 - c * c;
  const height = face.centre.dot(face.normal);
  return p.multiplyScalar((ra - c * rb) / k).addScaledVector(q, (rb - c * ra) / k).addScaledVector(face.normal, height);
}

/** A point under the pointer, moved to a middle that is close by, or else to whole steps from the edges. */
export function snapped(face: Flat, point: THREE.Vector3, step: number, reach: number) {
  if (face.round) return point;
  const close = face.centres.map((at) => ({ at, far: at.distanceTo(point) })).sort((a, b) => a.far - b.far)[0];
  if (close.far < reach) return close.at.clone();
  if (!step) return point;
  const by = guides(face, point), round = (line: Line) => Math.round(away(face, line, point) / step) * step;
  return meet(face, by, [round(by[0]), round(by[1])]);
}

/** The edges around a face: those whose every point is a corner of its triangles. */
export function edgesOf(view: BodyView, face: string) {
  const part = view.data.faces.find((item) => item.id === face);
  if (!part) return [];
  const key = (list: Float32Array, at: number) => `${list[at].toFixed(3)},${list[at + 1].toFixed(3)},${list[at + 2].toFixed(3)}`.replaceAll("-0.000", "0.000");
  const own = new Set<string>();
  for (let i = part.first * 3; i < (part.first + part.count) * 3; i += 1) own.add(key(view.data.positions, view.data.index[i] * 3));
  return view.data.edges.filter((edge) => Array.from({ length: edge.count }, (_, i) => key(view.data.edgePoints, (edge.first + i) * 3)).every((point) => own.has(point))).map((edge) => edge.id);
}

/** An edge and every edge that goes on from it without a corner. */
export function chain(view: BodyView, id: string): string[] {
  const ends = view.data.edges.flatMap((edge) => {
    const about = view.edge(edge.id);
    if (!about || about.closed || edge.count < 2) return [];
    const at = (i: number) => new THREE.Vector3().fromArray(view.data.edgePoints, (edge.first + i) * 3), last = edge.count - 1;
    const way = (end: number, next: number) => {
      if (about.axis && about.radius) { // exact, where the drawn line has corners of its own
        const turn = v(about.axis.dir).cross(at(end).sub(v(about.axis.origin))).normalize();
        return turn.dot(at(next).sub(at(end))) < 0 ? turn.negate() : turn;
      }
      return at(next).sub(at(end)).normalize();
    };
    return [{ id: edge.id, at: at(0), way: way(0, 1) }, { id: edge.id, at: at(last), way: way(last, last - 1) }];
  });
  const found = new Set([id]), open = [id];
  while (open.length) {
    const now = open.pop()!;
    for (const end of ends) if (end.id === now) for (const other of ends) {
      if (found.has(other.id) || other.at.distanceTo(end.at) > 1e-3 || other.way.dot(end.way) > -0.996) continue; // within 5 degrees
      found.add(other.id);
      open.push(other.id);
    }
  }
  return [...found];
}

/** The two sides that meet at an edge, at its middle: where that is, the way in which a round or a bevel eats into the corner between them, and the angle there. */
export function seat(view: BodyView, id: string) {
  const line = view.edgePoints(id), { index, positions, normals } = view.data;
  if (line.length < 2) return null;
  const k = Math.floor((line.length - 1) / 2), [p, q] = [line[k], line[k + 1]], at = line.length === 2 ? p.clone().lerp(q, 0.5) : p.clone(), corner = (i: number) => new THREE.Vector3().fromArray(positions, index[i] * 3), near = 1e-3 + p.distanceTo(q) * 1e-3;
  const sides: Array<{ out: THREE.Vector3; third: THREE.Vector3 }> = [];
  for (let i = 0; i < index.length && sides.length < 2; i += 3) {
    const three = [corner(i), corner(i + 1), corner(i + 2)], a = three.findIndex((one) => one.distanceTo(p) < near), b = three.findIndex((one) => one.distanceTo(q) < near);
    if (a < 0 || b < 0 || a === b) continue;
    sides.push({ out: new THREE.Vector3().fromArray(normals, index[i + a] * 3).normalize(), third: three[3 - a - b] });
  }
  if (sides.length < 2) return null;
  const [one, two] = sides, stands = one.out.dot(two.third.clone().sub(at)) < 0, way = one.out.clone().add(two.out);
  if (way.lengthSq() < 1e-6) return null; // a knife's edge
  if (stands) way.negate();
  // Over each side, away from the edge.
  const along = q.clone().sub(p).normalize(), into = sides.map(({ out, third }) => { const off = along.clone().cross(out).normalize(); return off.dot(third.clone().sub(at)) < 0 ? off.negate() : off; });
  return { at, way: way.normalize(), angle: Math.PI - one.out.angleTo(two.out), stands, outs: [one.out, two.out], into };
}

export type Sharp = Map<string, { /** Whether it stands out, or is an inner corner. */ stands: boolean; /** The sides that meet there. */ sides: string[] }>;
const known = new WeakMap<object, Sharp>();
/** The edges that have a corner to them. Where one side runs smoothly into the next there is nothing to round. */
export function sharp(view: BodyView): Sharp {
  const { data } = view, had = known.get(data);
  if (had) return had;
  const { index, positions, normals, edgePoints } = data, key = (list: Float32Array, i: number) => `${Math.round(list[i * 3] * 1e3)},${Math.round(list[i * 3 + 1] * 1e3)},${Math.round(list[i * 3 + 2] * 1e3)}`;
  const spots = new Map<string, number>(), wanted = new Map<string, string>(), spot = (name: string) => spots.get(name) ?? spots.set(name, spots.size).get(name)!;
  for (const edge of data.edges) {
    const k = edge.first + Math.floor((edge.count - 1) / 2);
    if (edge.count < 2) continue;
    const a = spot(key(edgePoints, k)), b = spot(key(edgePoints, k + 1));
    wanted.set(a < b ? `${a}/${b}` : `${b}/${a}`, edge.id);
  }
  const at = Array.from({ length: positions.length / 3 }, (_, i) => spots.get(key(positions, i)) ?? -1), met = new Map<string, Array<{ side: string; out: THREE.Vector3; p: THREE.Vector3; third: THREE.Vector3 }>>();
  for (const face of data.faces) for (let i = face.first * 3; i < (face.first + face.count) * 3; i += 3) for (let n = 0; n < 3; n += 1) {
    const [i0, i1, i2] = [index[i + n], index[i + ((n + 1) % 3)], index[i + ((n + 2) % 3)]], a = at[i0], b = at[i1], id = a < 0 || b < 0 ? undefined : wanted.get(a < b ? `${a}/${b}` : `${b}/${a}`);
    if (!id) continue;
    const point = (j: number) => new THREE.Vector3().fromArray(positions, j * 3), out = new THREE.Vector3().fromArray(normals, i0 * 3).add(new THREE.Vector3().fromArray(normals, i1 * 3)).normalize();
    met.set(id, [...(met.get(id) ?? []), { side: face.id, out, p: point(i0), third: point(i2) }]);
  }
  const found: Sharp = new Map();
  for (const [id, sides] of met) if (sides.length === 2 && sides[0].out.angleTo(sides[1].out) > 0.03) found.set(id, { stands: sides[0].out.dot(sides[1].third.clone().sub(sides[1].p)) < 0, sides: sides.map(({ side }) => side) });
  known.set(data, found);
  return found;
}

/** The edge of a side that is nearest to a point, among those with a corner. In the body's own frame. */
export function nearestOf(view: BodyView, side: string, point: THREE.Vector3): string | null {
  const line = new THREE.Line3(), foot = new THREE.Vector3();
  let best: string | null = null, near = Infinity;
  for (const [id, { sides }] of sharp(view)) if (sides.includes(side)) {
    const points = view.edgePoints(id);
    for (let i = 1; i < points.length; i += 1) {
      const far = line.set(points[i - 1], points[i]).closestPointToPoint(point, true, foot).distanceTo(point);
      if (far < near) { near = far; best = id; }
    }
  }
  return best;
}

export type SideSeat = { at: THREE.Vector3; way: THREE.Vector3; /** Of a cylinder: `out` is 1 for a post and -1 for a hole, and `whole` when it goes all the way round. */ round: { radius: number; out: number; whole: boolean } | null };
/** Where the arrow of a side stands and which way it goes: in the middle of a flat one, and on a curved one at the place that is seen best. In the body's own frame. */
export function sideSeat(view: BodyView, id: string, camera: THREE.Camera): SideSeat | null {
  const face = view.face(id), part = view.data.faces.find((one) => one.id === id), { index, positions, normals } = view.data;
  if (!face || !part) return null;
  const middle = v(face.center);
  if (face.normal && face.surfaceType === "plane") return { at: middle, way: v(face.normal).normalize(), round: null };
  const back = view.group.matrix.clone().invert(), right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0).transformDirection(back), eye = camera.position.clone().applyMatrix4(back);
  const along = face.axis ? v(face.axis.dir).normalize() : null, sum = new THREE.Vector3();
  let all = 0, best: { at: THREE.Vector3; way: THREE.Vector3; score: number } | null = null;
  for (let i = part.first * 3; i < (part.first + part.count) * 3; i += 3) {
    const [a, b, c] = [0, 1, 2].map((n) => new THREE.Vector3().fromArray(positions, index[i + n] * 3)), way = [0, 1, 2].reduce((add, n) => add.add(new THREE.Vector3().fromArray(normals, index[i + n] * 3)), new THREE.Vector3()).normalize();
    const at = a.clone().add(b).add(c).divideScalar(3), area = b.sub(a).cross(c.sub(a)).length() / 2;
    sum.addScaledVector(way, area);
    all += area;
    const score = way.dot(right) * 0.7 + way.dot(eye.clone().sub(at).normalize()) * 0.7 - (along ? 0 : at.distanceTo(middle) / Math.sqrt(face.area)) * 0.2;
    if (!best || score > best.score) best = { at, way, score };
  }
  if (!best) return null;
  if (face.surfaceType !== "cylinder" || !along || !face.radius) return { at: best.at, way: best.way, round: null };
  const origin = v(face.axis!.origin), foot = (point: THREE.Vector3) => origin.clone().addScaledVector(along, point.clone().sub(origin).dot(along));
  const off = best.at.clone().sub(foot(best.at)).normalize();
  return { at: foot(middle).addScaledVector(off, face.radius), way: best.way.addScaledVector(along, -best.way.dot(along)).normalize(), round: { radius: face.radius, out: off.dot(best.way) > 0 ? 1 : -1, whole: sum.length() < 0.05 * all } };
}
