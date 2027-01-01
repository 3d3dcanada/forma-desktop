// Where a sheet lies: on a face of a body or on the workplane, which way up it is, and the edges of the part on it.

import * as THREE from "three";
import type { Feature, Vec3 } from "@/doc/types";
import { transformOf, type BodyView } from "@/view/BodyView";
import { edgesOf } from "@/view/plane";
import { directionOf } from "@/view/resize";
import { addCurve, addPoint, along, apart, blank, isAxis, cross, endsOf, minus, nearestOn, newId, pieces, pointsOf, unit, wayOf, type Drawing, type Line, type XY } from "./model";

/** As the service takes it. */
export type PlaneSpec = { origin: Vec3; normal: Vec3; xdir: Vec3 };
const GROUND: PlaneSpec = { origin: [0, 0, 0], normal: [0, 0, 1], xdir: [1, 0, 0] };
export const tidy = (at: THREE.Vector3) => at.toArray().map((value) => { const r = Math.round(value * 1e7) / 1e7; return Object.is(r, -0) ? 0 : r; }) as Vec3;

/** From the sheet to the frame its plane is given in. */
export function frameOf(plane: PlaneSpec) {
  const z = new THREE.Vector3(...plane.normal).normalize(), x = new THREE.Vector3(...plane.xdir);
  x.addScaledVector(z, -x.dot(z)).normalize();
  return new THREE.Matrix4().makeBasis(x, new THREE.Vector3().crossVectors(z, x), z).setPosition(...plane.origin);
}

export const specOf = (frame: THREE.Matrix4): PlaneSpec => { const x = new THREE.Vector3(), z = new THREE.Vector3(); frame.extractBasis(x, new THREE.Vector3(), z); return { origin: tidy(new THREE.Vector3().setFromMatrixPosition(frame)), normal: tidy(z), xdir: tidy(x) }; };

/** The plane a step was made on. A plane with only a normal gets the first direction the kernel gives it. */
export function planeOf(feature: Feature): PlaneSpec {
  const kept = (feature.params._drawing as { plane?: PlaneSpec } | undefined)?.plane, plane = kept ?? (feature.params.plane as string | Partial<PlaneSpec> | undefined) ?? "XY";
  if (feature.params.op === "revolve" && !kept) return planeOf({ ...feature, params: { plane: "XZ" } }); // it always turns round Z, whatever plane it names
  // These are build123d's names, and its XZ looks towards -Y.
  if (typeof plane === "string") return plane.toUpperCase() === "XZ" ? { origin: [0, 0, 0], normal: [0, -1, 0], xdir: [1, 0, 0] } : plane.toUpperCase() === "YZ" ? { origin: [0, 0, 0], normal: [1, 0, 0], xdir: [0, 1, 0] } : GROUND;
  const normal = new THREE.Vector3(...(plane.normal ?? [0, 0, 1])).normalize();
  return { origin: plane.origin ?? [0, 0, 0], normal: tidy(normal), xdir: plane.xdir ?? tidy(firstWay(normal)) };
}
/** The X direction OCCT's gp_Ax3 picks for a normal. */
function firstWay({ x: a, y: b, z: c }: THREE.Vector3) {
  const [p, q, r] = [Math.abs(a), Math.abs(b), Math.abs(c)];
  if (q <= p && q <= r) return p > r ? new THREE.Vector3(-c, 0, a) : new THREE.Vector3(c, 0, -a);
  if (p <= q && p <= r) return q > r ? new THREE.Vector3(0, -c, b) : new THREE.Vector3(0, c, -b);
  return p > q ? new THREE.Vector3(-b, a, 0) : new THREE.Vector3(b, -a, 0);
}
/** From the sheet of a finished step to its body, with the step's own move. */
export const placeOf = (feature: Feature) => {
  const move = (feature.params._drawing as { plane?: PlaneSpec } | undefined)?.plane && feature.params.op === "revolve" ? new THREE.Matrix4() : directionOf(feature); // the move of a turned sketch only brings it to its line
  return move.multiply(frameOf(planeOf(feature)));
};

/** The way to the right on a side, for somebody who looks at it with the head up. In the body's own frame. */
function rightOn(view: BodyView, normal: THREE.Vector3) {
  const world = normal.clone().transformDirection(view.group.matrix), right = Math.abs(world.z) > 0.999 ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 0, 1).cross(world).normalize();
  const own = right.transformDirection(view.group.matrix.clone().invert());
  return own.addScaledVector(normal, -own.dot(normal)).normalize();
}

/** A sheet on a flat face, with its middle in the middle of the face and the right way up for somebody who looks at it. */
export function planeOn(view: BodyView, id: string): PlaneSpec | null {
  const face = view.face(id);
  if (!face?.normal || face.surfaceType !== "plane") return null;
  const normal = new THREE.Vector3(...face.normal).normalize(), xdir = rightOn(view, normal);
  const plane: PlaneSpec = { origin: face.center, normal: tidy(normal), xdir: tidy(xdir) }, frame = frameOf(plane), back = frame.clone().invert(), box = new THREE.Box2();
  for (const edge of edgesOf(view, id)) for (const point of view.edgePoints(edge)) { const { x, y } = point.applyMatrix4(back); box.expandByPoint(new THREE.Vector2(x, y)); }
  if (box.isEmpty()) return plane;
  const { x, y } = box.getCenter(new THREE.Vector2());
  return { ...plane, origin: tidy(new THREE.Vector3(x, y, 0).applyMatrix4(frame)) };
}

/** The sheet that touches a round side at a place on it. On a plain cylinder it is exact.
 *  shortcut: on other round sides it lies along the triangle that was hit; ask the service when that is too coarse. */
export function planeAt(view: BodyView, id: string | null, point: THREE.Vector3, hit: THREE.Vector3): PlaneSpec {
  const face = id ? view.face(id) : undefined, at = point.clone(), normal = hit.clone().normalize();
  if (face?.surfaceType === "cylinder" && face.axis && face.radius) {
    const along = new THREE.Vector3(...face.axis.dir).normalize(), base = new THREE.Vector3(...face.axis.origin), on = base.addScaledVector(along, at.clone().sub(base).dot(along)), out = at.clone().sub(on).normalize();
    at.copy(on).addScaledVector(out, face.radius);
    normal.copy(out).multiplyScalar(out.dot(hit) < 0 ? -1 : 1);
  }
  return { origin: tidy(at), normal: tidy(normal), xdir: tidy(rightOn(view, normal)) };
}

/** A sheet that lies on a flat face goes along when that face is pulled in or out. */
export function follow(view: BodyView, plane: PlaneSpec): PlaneSpec {
  const back = frameOf(plane).invert(), normal = new THREE.Vector3(...plane.normal);
  const like = view.entry.faces.filter((face) => face.surfaceType === "plane" && face.normal && normal.dot(new THREE.Vector3(...face.normal)) > 1 - 1e-9);
  if (like.some((face) => Math.abs(new THREE.Vector3(...face.center).applyMatrix4(back).z) < 1e-4)) return plane;
  const moved = like.flatMap((face) => { const now = planeOn(view, face.id), off = now && new THREE.Vector3(...now.origin).applyMatrix4(back); return now && off && Math.hypot(off.x, off.y) < 0.01 ? [{ now, far: Math.abs(off.z) }] : []; });
  return moved.sort((a, b) => a.far - b.far)[0]?.now ?? plane;
}

/** The flat face a finished step was drawn on, if it is still there. */
export function faceAt(view: BodyView, frame: THREE.Matrix4) {
  const at = new THREE.Vector3().setFromMatrixPosition(frame), normal = new THREE.Vector3(0, 0, 1).transformDirection(frame);
  return view.entry.faces.filter((face) => face.surfaceType === "plane" && face.normal && Math.abs(new THREE.Vector3(...face.normal).dot(normal)) > 0.9999 && Math.abs(new THREE.Vector3(...face.center).sub(at).dot(normal)) < 1e-3).sort((a, b) => b.area - a.area)[0]?.id ?? null;
}

/** Add the edges of a face to a drawing, as things to catch on. Edges it leans on already are left as they are. */
export function addEdges(drawing: Drawing, view: BodyView, face: string, frame: THREE.Matrix4) {
  const back = frame.clone().invert(), flat = (at: Vec3): XY => { const { x, y } = new THREE.Vector3(...at).applyMatrix4(back); return { x, y }; };
  const spot = (at: XY) => { const known = Object.entries(drawing.points).find(([id, point]) => point.fixed && id !== "o" && id !== "ox" && id !== "oy" && apart(point, at) < 1e-4); if (known) return known[0]; const id = newId(drawing, "p"); drawing.points[id] = { ...at, fixed: true }; return id; };
  const known = (curve: Drawing["curves"][string]) => Object.values(drawing.curves).some((other) => other.fixed && other.kind === curve.kind && pointsOf(other).join() === pointsOf(curve).join() && (other.kind !== "circle" || curve.kind !== "circle" || Math.abs(other.r - curve.r) < 1e-4));
  // The edges a step made itself are its own drawing, seen again.
  const mine = Object.values(drawing.curves).filter((curve) => !curve.fixed && !curve.helper).flatMap((curve) => pieces(drawing, curve));
  const made = (curve: Drawing["curves"][string]) => { const [piece] = pieces(drawing, curve); return [0.2, 0.5, 0.8].every((t) => mine.some((own) => apart(along(own, nearestOn(own, along(piece, t))), along(piece, t)) < 0.005)); };
  const add = (curve: Drawing["curves"][string]) => { if (!known(curve) && !made(curve)) drawing.curves[newId(drawing, "c")] = curve; };
  for (const id of edgesOf(view, face)) {
    const edge = view.edge(id);
    if (edge?.curveType === "line" && edge.start && edge.end) add({ kind: "line", a: spot(flat(edge.start)), b: spot(flat(edge.end)), fixed: true });
    else if (edge?.axis && edge.radius) {
      const line = view.edgePoints(id), c = flat(edge.axis.origin);
      if (edge.closed || !edge.start || !edge.end || line.length < 3) { add({ kind: "circle", c: spot(c), r: edge.radius, fixed: true }); continue; }
      const a = flat(edge.start), b = flat(edge.end), middle = flat(line[Math.floor(line.length / 2)].toArray() as Vec3), around = cross(minus(b, a), minus(middle, a)) < 0;
      add({ kind: "arc", a: spot(around ? a : b), b: spot(around ? b : a), c: spot(c), fixed: true });
    }
  }
}

/** A drawing whose sheet has nothing on it but the edges of the face it lies on. */
export function clean(view: BodyView | null, face: string | null, frame: THREE.Matrix4) {
  const drawing = blank();
  if (view && face) addEdges(drawing, view, face, frame);
  return drawing;
}

/** The curves of one drawing on the sheet of another one that lies right above or below it, to draw by. */
export function lay(under: Drawing, drawing: Drawing) {
  const twins = new Map<string, string>(), twin = (id: string) => { const known = twins.get(id) ?? addPoint(drawing, under.points[id]); drawing.points[known].fixed = true; twins.set(id, known); return known; };
  for (const [id, curve] of Object.entries(under.curves)) {
    if (isAxis(id) || curve.fixed || curve.helper) continue;
    addCurve(drawing, curve.kind === "spline" ? { ...curve, through: curve.through.map(twin), fixed: true } : curve.kind === "circle" ? { ...curve, c: twin(curve.c), fixed: true } : curve.kind === "line" || curve.kind === "traced" ? { ...curve, a: twin(curve.a), b: twin(curve.b), fixed: true } : { ...curve, a: twin(curve.a), b: twin(curve.b), c: twin(curve.c), fixed: true });
  }
  return drawing;
}

/** How a sheet turns round one of its lines: the outline as distance from the line and height along it, and the move that brings it back. */
export function turned(drawing: Drawing, axis: string, frame: THREE.Matrix4) {
  const line = drawing.curves[axis] as Line, base = drawing.points[line.a], up = unit(wayOf(drawing, line));
  const mine = Object.values(drawing.curves).filter((curve) => !curve.fixed && !curve.helper), sample = mine.flatMap((curve) => endsOf(curve) ?? pointsOf(curve)).map((id) => cross(up, minus(drawing.points[id], base)));
  const side = sample.reduce((sum, far) => sum + far, 0) > 0 ? 1 : -1, out: XY = { x: -up.y * side, y: up.x * side };
  const local = (at: XY): XY => { const d = minus(at, base); return { x: d.x * out.x + d.y * out.y, y: d.x * up.x + d.y * up.y }; };
  const z = new THREE.Vector3(up.x, up.y, 0), x = new THREE.Vector3(out.x, out.y, 0), matrix = new THREE.Matrix4().makeBasis(x, new THREE.Vector3().crossVectors(z, x), z).setPosition(base.x, base.y, 0);
  const { pos, rot: [rx, ry, rz] } = transformOf(frame.clone().multiply(matrix));
  return { local, transform: { pos, rot: { x: rx, y: ry, z: rz } } };
}
