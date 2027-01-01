// Pulls the bodies apart to look between them. Only on screen: they are back in their places when it closes.

import * as THREE from "three";
import { explode } from "@/view/explode";
import { studio, type Pick } from "@/ui/studio";
import { Tool, type Field } from "./Tool";

export class Explode extends Tool {
  readonly id = "explode";
  readonly title = "Explode";
  readonly live = true;
  most = 0;
  private moves = new Map<string, THREE.Vector3>();

  constructor() { super({ far: 100 }); }

  start() {
    super.start();
    const views = [...studio.views.values()].filter((view) => view.group.visible), moves = explode(views.map((view) => view.worldBox()));
    views.forEach((view, i) => this.moves.set(view.id, moves[i]));
    this.show();
  }
  stop() {
    super.stop();
    studio.views.forEach((view) => view.shift(new THREE.Vector3()));
    const { stage } = studio;
    if (stage && !stage.inView(stage.contentBox())) stage.frame(stage.contentBox());
  }

  prompt() { return "Slide to pull the bodies apart. They go back when you press Done"; }
  fields(): Field[] { return [{ key: "far", label: "How far apart", kind: "slider", value: 100, min: 0, max: 200, step: 1, unit: "%" }]; }
  op() { return null; }
  takes(_: Pick) { return false; }
  want() { return null; }
  setValues(values: Record<string, unknown>) {
    super.setValues(values);
    this.show();
  }
  private show() {
    const { stage } = studio;
    for (const [id, move] of this.moves) studio.views.get(id)?.shift(move.clone().multiplyScalar(this.number("far") / 100));
    if (stage && !stage.inView(stage.contentBox())) stage.frame(stage.contentBox());
    stage?.invalidate();
  }

  async ok() { studio.closeTool(); }
}
