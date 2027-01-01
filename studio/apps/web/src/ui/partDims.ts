// The sizes that belong to what is selected, drawn on the part: of a body, of one of its steps, or of a round face.
// Each knows what a new number changes: a step's own size, or the number in the script that made the part.

import { makerId } from "@/doc/makers";
import * as THREE from "three";
import { byScript, featureName } from "@/doc/shapes";
import type { Body, Edge, Face, Feature, Vec3 } from "@/doc/types";
import { distances } from "@/tools/OnFace";
import type { BodyView } from "@/view/BodyView";
import { boxDims, type Dim } from "@/view/Dims";
import { roomOf } from "@/view/letters";
import { flatAt } from "@/view/plane";
import { directionOf, ownBox, paramsFor, sizeOf, withSize } from "@/view/resize";
import { studio } from "./studio";
import { formatLength, parseLength } from "./units";

const v = (at: readonly number[]) => new THREE.Vector3(at[0], at[1], at[2]);
const NAMES = ["Width", "Depth", "Height"] as const;
const WORDS = ["width", "depth", "height"] as const;

/** A typed length, handed on when it is one and larger than nought. */
const typed = (use: (mm: number) => unknown) => (text: string) => {
  const mm = parseLength(text);
  if (mm === null || mm <= 0) return false;
  void use(mm);
  return true;
};

export function bodyDims(view: BodyView, camera: THREE.Vector3, size: Vec3 = view.entry.measured.size): Dim[] {
  const at = boxDims(view.localBox, view.group.matrix, camera), set = studio.sizeSetter(view.id);
  return WORDS.map((id, axis): Dim => ({ id, name: NAMES[axis], ...at[id], text: formatLength(size[axis]), set: set?.(axis as 0 | 1 | 2) }));
}

export function stepDims(view: BodyView, body: Body, feature: Feature, camera: THREE.Vector3): Dim[] {
  const free = !body.locked && studio.session?.snapshot.past === null, name = featureName(feature, studio.parts), matrix = view.group.matrix;
  const change = (key: string, label: string) => (free ? typed((mm) => studio.updateFeature(body.id, feature.id, { params: { [key]: mm } }, `Changed the ${label} of ${name}`)) : undefined);
  const place = directionOf(feature);
  if (feature.type === "hole" || feature.type === "text") {
    const at = new THREE.Vector3().setFromMatrixPosition(place), normal = new THREE.Vector3(0, 0, 1).transformDirection(place), face = flatAt(view, at.toArray() as Vec3, normal);
    const move = (to: THREE.Vector3) => void studio.updateFeature(body.id, feature.id, { transform: { pos: to.toArray().map((value) => Math.round(value * 1e4) / 1e4) as Vec3 } }, `Moved ${name}`);
    return [feature.type === "text" ? letterHeight(feature, place, matrix, change("letter_height", "height")) : across("hole", at, normal, Number(feature.params.diameter) / 2, matrix, camera, false, change("diameter", "diameter")), ...(face ? distances(face, at, free ? move : undefined) : [])];
  }
  const key = { fillet: "size", chamfer: "size", shell: "thickness", pushpull: "distance" }[feature.type], mark = (feature.target?.edges ?? feature.target?.faces)?.[0]?.fingerprint ?? feature.target?.fingerprint;
  if (key && mark) {
    const at = v(mark.center).applyMatrix4(matrix), out = at.clone().sub(view.worldBox().getCenter(new THREE.Vector3())).normalize();
    const value = Number(feature.params[key]), label = { fillet: "Radius", chamfer: "Bevel", shell: "Wall", pushpull: "Distance" }[feature.type]!;
    return [{ id: "step", name: label, from: at, to: at, away: out, text: `${feature.type === "fillet" ? "R " : ""}${formatLength(value)}`, set: feature.type !== "pushpull" ? change(key, label.toLowerCase()) : free ? (text) => {
      const mm = parseLength(text);
      if (!mm) return false;
      void studio.updateFeature(body.id, feature.id, { params: { distance: mm } }, `Changed the distance of ${name}`);
      return true;
    } : undefined }];
  }
  const own = ownBox(feature);
  if (own) {
    const size = sizeOf(feature), at = boxDims(new THREE.Box3(v(own.low), v(own.high)), matrix, camera);
    return WORDS.map((id, axis): Dim => ({ id, name: NAMES[axis], ...at[id], text: formatLength(size[axis]), set: free ? typed((mm) => studio.updateFeature(body.id, feature.id, { params: paramsFor(feature, withSize(feature, axis as 0 | 1 | 2, mm)) }, `Set the ${id} of ${name}`)) : undefined }));
  }
  return bodyDims(view, camera);
}

/** Beside the first line of a text. */
function letterHeight({ params }: Feature, place: THREE.Matrix4, matrix: THREE.Matrix4, set: Dim["set"]): Dim {
  const { width, height } = roomOf(params), high = Number(params.letter_height), spot = (y: number) => new THREE.Vector3(-width / 2, y, 0).applyMatrix4(place).applyMatrix4(matrix);
  const away = new THREE.Vector3(-1, 0, 0).transformDirection(place).transformDirection(matrix);
  return { id: "letters", name: "Letter height", from: spot(height / 2 - high), to: spot(height / 2), away, gap: 12, text: formatLength(high), set };
}

/** The diameter or radius of a round face or edge, and the step or the script's number it comes from. */
export function roundDims(view: BodyView, body: Body, part: Face | Edge, camera: THREE.Vector3): Dim[] {
  const { radius, axis } = part;
  if (!radius || !axis) return [];
  const along = v(axis.dir).normalize(), origin = v(axis.origin), on = (at: readonly number[]) => origin.clone().addScaledVector(along, v(at).sub(origin).dot(along));
  // At the open end that faces the camera, where there is one.
  const eye = camera.clone().applyMatrix4(view.group.matrix.clone().invert());
  const rims = "area" in part ? view.entry.edges.filter((edge) => edge.closed && edge.axis && Math.abs((edge.radius ?? 0) - radius) < 1e-3 && on(edge.axis.origin).distanceTo(v(edge.axis.origin)) < 1e-3).map((edge) => v(edge.axis!.origin)) : [];
  const at = rims.sort((a, b) => a.distanceTo(eye) - b.distanceTo(eye))[0] ?? on(part.center);
  const whole = "area" in part ? rims.length > 0 : Boolean(part.closed), set = source(body, view, radius, origin, along, whole);
  return [across("round", at, along, radius, view.group.matrix, camera, !whole, set, whole ? undefined : v(part.center))];
}

function across(id: string, at: THREE.Vector3, along: THREE.Vector3, radius: number, matrix: THREE.Matrix4, camera: THREE.Vector3, half: boolean, set?: (mm: string) => boolean, towards?: THREE.Vector3): Dim {
  const middle = at.clone().applyMatrix4(matrix), way = along.clone().transformDirection(matrix);
  const out = towards ? towards.clone().applyMatrix4(matrix).sub(middle) : new THREE.Vector3().crossVectors(way, camera.clone().sub(middle));
  out.addScaledVector(way, -out.dot(way)).normalize();
  if (out.lengthSq() < 0.5) out.set(1, 0, 0);
  const away = new THREE.Vector3().crossVectors(way, out);
  if (away.dot(camera.clone().sub(middle)) < 0) away.negate();
  return { id, name: half ? "Radius" : "Diameter", from: half ? middle : middle.clone().addScaledVector(out, -radius), to: middle.clone().addScaledVector(out, radius), away, gap: half ? 0 : 22, text: `${half ? "R" : "Ø"} ${formatLength(half ? radius : radius * 2)}`, set };
}

/** What a new diameter or radius changes: the one step this round shape comes from, or the one number of the script. */
function source(body: Body, view: BodyView, radius: number, origin: THREE.Vector3, along: THREE.Vector3, whole: boolean): Dim["set"] {
  if (body.locked || studio.session?.snapshot.past !== null) return undefined;
  const same = (value: unknown, wanted = radius) => Math.abs(Number(value) - wanted) < 1e-3;
  const numbers = byScript(body) && !makerId(view.entry.script?.code) ? view.entry.script?.dimensions : undefined;
  if (numbers) {
    const across = numbers.filter((one) => same(one.value, radius * 2)), half = numbers.filter((one) => same(one.value)), one = across.length === 1 ? across[0] : !across.length && half.length === 1 ? half[0] : null;
    const from = one ? typed((mm) => studio.op({ op: "script.set", body: body.id, args: { dimension: one.name, value: Math.round((across.length === 1 ? (whole ? mm : mm * 2) : whole ? mm / 2 : mm) * 1e4) / 1e4 }, label: `Set ${one.label} to ${formatLength(mm)}` })) : undefined;
    if (from || !body.features) return from;
  }
  for (const feature of body.features ?? []) {
    if (feature.suppressed) continue;
    const p = feature.params, place = directionOf(feature), way = new THREE.Vector3(0, 0, 1).transformDirection(place);
    const offset = origin.clone().sub(new THREE.Vector3().setFromMatrixPosition(place)), centred = Math.abs(way.dot(along)) > 0.9999 && offset.addScaledVector(along, -offset.dot(along)).length() < 1e-3;
    const key = feature.type === "hole" ? (same(p.diameter, radius * 2) ? "diameter" : p.kind === "counterbore" && same(p.cb_diameter, radius * 2) ? "cb_diameter" : null) : null;
    const save = (params: Record<string, unknown>) => studio.updateFeature(body.id, feature.id, { params }, `Changed the ${whole ? "diameter" : "radius"} of ${featureName(feature, studio.parts)}`);
    if (centred && key) return typed((mm) => save({ [key]: mm }));
    if (centred && feature.type === "cylinder" && same(p.radius)) return typed((mm) => save({ radius: whole ? mm / 2 : mm }));
    if (centred && feature.type === "tube") for (const wall of ["outer_r", "inner_r"]) if (same(p[wall])) return typed((mm) => save({ [wall]: mm / 2 }));
  }
  const fillets = (body.features ?? []).filter((feature) => feature.type === "fillet" && !feature.suppressed && same(feature.params.size));
  return !whole && fillets.length === 1 ? typed((mm) => studio.updateFeature(body.id, fillets[0].id, { params: { size: mm } }, `Changed the radius of ${featureName(fillets[0], studio.parts)}`)) : undefined;
}
