// The cut through the part: across an axis or along a flat face, moved by its arrow. It changes nothing in the document
// and stays on after the command is closed, until somebody takes it away.

import * as THREE from "three";
import type { Hit } from "@/view/picking";
import type { Pull } from "@/view/Arrow";
import { studio, type Cut, type Pick } from "@/ui/studio";
import { Tool, type Field } from "./Tool";

const AXES = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] } as const;

const HAIR = 0.002; // mm. A cut exactly along a face would show the face and the filling at once, in stripes.
/** What the cut goes through at first: the selected body, or else the biggest one. */
function subject() {
  const views = [...studio.views.values()].filter((view) => view.group.visible), chosen = new Set(studio.ui.get().selection.map((pick) => pick.body)), some = views.filter((view) => chosen.has(view.id));
  const boxes = (some.length ? some : views).map((view) => view.worldBox()), size = (one: THREE.Box3) => one.getSize(new THREE.Vector3()).length();
  return boxes.sort((a, b) => size(b) - size(a))[0] ?? new THREE.Box3(new THREE.Vector3(), new THREE.Vector3());
}

/** What stays is on the side the normal points to. */
export const planeOf = ({ normal, at, flip }: Cut) => { const way = new THREE.Vector3(...normal); return flip ? new THREE.Plane(way, -at - HAIR) : new THREE.Plane(way.negate(), at - HAIR); };

export class SectionTool extends Tool {
  readonly id = "section";
  readonly title = "Section";
  readonly live = true;
  readonly keeps = "Whole part again";
  most = 1;
  protected get short() { return false; } // it cuts at once
  private before = studio.ui.get().cut;
  private kept = false;
  private middle: THREE.Vector3;

  constructor() {
    const { cut } = studio.ui.get(), box = subject(), middle = box.getCenter(new THREE.Vector3());
    // Across the axis that points most at the viewer, so that the open side is the one in sight.
    const eye = studio.stage?.camera.position.clone().sub(middle) ?? new THREE.Vector3(0, -1, 0), axis = Math.abs(eye.y) >= Math.abs(eye.x) ? "y" : "x";
    super(cut ? { ...cut } : { axis, normal: AXES[axis], at: Math.round(middle[axis] * 10) / 10, flip: eye[axis] < 0 });
    this.middle = middle;
  }

  start() {
    super.start();
    this.show();
  }
  stop() {
    super.stop();
    if (!this.kept) studio.ui.set({ cut: this.before });
  }

  prompt() { return "Pull the arrow to move the cut, or click a flat face to cut along it"; }
  fields(): Field[] {
    return [
      { key: "axis", label: "Across", kind: "choice", value: "y", near: true, options: [{ value: "x", label: "X" }, { value: "y", label: "Y" }, { value: "z", label: "Z" }, ...(this.value({ key: "axis" } as Field) === "face" ? [{ value: "face", label: "Face" }] : [])] },
      { key: "at", label: "Where", kind: "length", value: 0, near: true },
      { key: "flip", label: "Other side", kind: "switch", value: 0, near: true },
    ];
  }
  op() { return null; }
  takes(pick: Pick) { return pick.kind === "face" && studio.views.get(pick.body)?.face(pick.id)?.surfaceType === "plane"; }
  want(hit: Hit): Pick | null {
    const pick: Pick | null = hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : null;
    return pick && this.takes(pick) ? pick : null;
  }
  setPicks(picks: Pick[]) {
    super.setPicks(picks);
    const [pick] = picks, view = pick && studio.views.get(pick.body), face = pick?.kind === "face" ? view?.face(pick.id) : undefined;
    if (!view || !face?.normal) return;
    const normal = new THREE.Vector3(...face.normal).transformDirection(view.group.matrix), on = new THREE.Vector3(...face.center).applyMatrix4(view.group.matrix);
    // A little inside, so that there is something to see at once.
    this.setValues({ axis: "face", normal: normal.toArray(), at: on.dot(normal) - 1, flip: false });
    super.setPicks([]);
  }
  setValues(values: Record<string, unknown>) {
    const axis = values.axis as string | undefined;
    if (axis && axis !== "face") {
      const eye = studio.stage?.camera.position ?? this.middle, key = axis as keyof typeof AXES;
      values = { normal: AXES[key], at: Math.round(this.middle[key] * 10) / 10, flip: eye[key] < this.middle[key], ...values };
    }
    super.setValues(values);
    this.show();
  }
  private show() {
    const { axis, normal, at, flip } = this.state.get().values as Cut;
    studio.ui.set({ cut: { axis, normal, at, flip } });
  }

  near() {
    const { normal, at } = this.state.get().values as Cut, box = studio.stage?.contentBox(), way = new THREE.Vector3(...normal);
    if (!box || box.isEmpty()) return [];
    return [this.foot(way, at)];
  }
  private foot(way: THREE.Vector3, at: number) { return this.middle.clone().addScaledVector(way, at - this.middle.dot(way)); }
  pull(): Pull | null {
    const { normal, at } = this.state.get().values as Cut, way = new THREE.Vector3(...normal);
    return { at: this.foot(way, 0), way, value: at, set: (value) => this.setValues({ at: value }) };
  }

  async ok() { this.kept = true; studio.closeTool(); }
  /** The second button: the cut goes, and the command with it. */
  away() { this.before = null; studio.closeTool(); }
}
