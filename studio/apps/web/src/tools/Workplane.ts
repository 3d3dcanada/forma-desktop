// The workplane goes to a side that is clicked, and back to the ground with a click beside the part. New shapes, drawings
// and the arrows follow it. It is part of the view and changes nothing in the project.

import { Vector3 } from "three";
import { planeAt, planeOn } from "@/sketch/place";
import { did } from "@/ui/guide";
import { studio, type Pick } from "@/ui/studio";
import { faceName } from "@/ui/touched";
import type { BodyView } from "@/view/BodyView";
import type { Hit } from "@/view/picking";
import type { PointerMode } from "@/view/Pointer";
import { Tool, type Key } from "./Tool";

/** On a flat side, or touching any other one at the place that was hit. */
function lay(view: BodyView, face: string | null, hit?: { point: Vector3; normal: Vector3 }) {
  const plane = (face && planeOn(view, face)) || (hit && planeAt(view, face, hit.point.clone().applyMatrix4(view.group.matrix.clone().invert()), hit.normal));
  if (!plane) return false;
  studio.closeTool();
  studio.select([]);
  studio.layPlane({ body: view.id, plane, words: `${face ? faceName(view, face) : "side"} of ${view.body.name}` });
  did("workplane");
  return true;
}

export class Workplane extends Tool {
  readonly id = "workplane";
  readonly title = "Workplane";
  most = 1;

  /** A side that is selected takes it at once. */
  static open() {
    const [pick, more] = studio.ui.get().selection, view = pick?.kind === "face" && !more ? studio.views.get(pick.body) : undefined;
    if (!view || pick.kind !== "face" || !lay(view, pick.id)) studio.openTool(new Workplane());
  }

  prompt() { return studio.ui.get().plane ? "Click another side, or beside the part to put it back" : "Click the side it should lie on"; }
  fields() { return []; }
  op() { return null; }
  takes() { return false; }
  want(hit: Hit): Pick { return hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : { body: hit.view.id, kind: "body" }; }
  get mode(): PointerMode { return { edges: false, want: (hit) => this.want(hit), click: (_, __, hit) => { if (hit) lay(hit.view, hit.face, hit); else this.away(); } }; }
  keys(): Key[] { return studio.ui.get().plane ? [{ label: "Put It Back", press: () => this.away() }] : []; }
  private away() { studio.closeTool(); studio.layPlane(null); }
}
