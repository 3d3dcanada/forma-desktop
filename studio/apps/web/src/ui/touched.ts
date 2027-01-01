// What is selected, as a person would call it and as the AI is told: "top face of Lid". The names are those of
// forma_cad/hands.py.

import { featureName } from "@/doc/shapes";
import type { Touched } from "@/doc/talk";
import type { BodyView } from "@/view/BodyView";
import * as THREE from "three";
import { studio, type Pick } from "./studio";

const SIDES: Array<[THREE.Vector3, string]> = ([[0, 0, 1, "top"], [0, 0, -1, "bottom"], [0, -1, 0, "front"], [0, 1, 0, "back"], [-1, 0, 0, "left"], [1, 0, 0, "right"]] as Array<[number, number, number, string]>).map(([x, y, z, name]) => [new THREE.Vector3(x, y, z), name]);

export function faceName(view: BodyView, id: string) {
  const face = view.face(id), { matrix } = view.group;
  if (!face) return "face";
  if (face.surfaceType !== "plane" || !face.normal) return "round face";
  const looks = (normal: number[]) => { const way = new THREE.Vector3(...(normal as [number, number, number])).transformDirection(matrix); return SIDES.find(([axis]) => axis.dot(way) > 0.985); }, side = looks(face.normal);
  if (!side) return "slanted face";
  const far = (center: number[]) => new THREE.Vector3(...(center as [number, number, number])).applyMatrix4(matrix).dot(side[0]);
  // The outermost one that looks that way has the name of the side.
  const further = view.entry.faces.some((one) => one.surfaceType === "plane" && one.normal && looks(one.normal) === side && (far(one.center) > far(face.center) + 1e-3 || (Math.abs(far(one.center) - far(face.center)) <= 1e-3 && one.area > face.area)));
  return further ? `flat face looking ${side[1]}` : `${side[1]} face`;
}

/** What a request is about, with its words, or null when nothing is selected. */
export function touched(selection: Pick[], step: string | null): (Touched & { words: string }) | null {
  const [first] = selection, body = first && studio.session?.body(first.body);
  if (!body) return null;
  const feature = step ? body.features?.find((one) => one.id === step) : null, view = studio.views.get(body.id);
  if (feature) return { body: body.id, kind: "feature", id: feature.id, words: `${featureName(feature, studio.parts)} of ${body.name}` };
  if (selection.length > 1 && selection.some((one) => one.body !== body.id)) return null;
  if (first.kind === "face" && view) return { body: body.id, kind: "face", id: first.id, words: `${faceName(view, first.id)} of ${body.name}` };
  if (first.kind === "point") return { body: body.id, kind: "point", id: first.id, words: `corner of ${body.name}` };
  if (first.kind === "edge") return { body: body.id, kind: "edge", id: first.id, words: `edge of ${body.name}` };
  return { body: body.id, kind: "body", words: body.name };
}
