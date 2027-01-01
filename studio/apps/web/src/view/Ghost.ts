// Shows what a command would make, over the real bodies. The real body stays in place unseen, so that picking more
// of its faces and edges still finds the ones the document knows.

import * as THREE from "three";
import type { Body, Entry, MeshData } from "@/doc/types";
import { BodyView } from "./BodyView";
import type { Stage } from "./Stage";

export class Ghost {
  private shown = new Map<string, BodyView>();
  private hidden = new Set<BodyView>();

  constructor(private stage: Stage, private views: () => Map<string, BodyView>) {}

  show(bodies: Array<{ body: Body; entry: Entry; mesh: MeshData }>, removed: string[], edges: THREE.Color) {
    const keep = new Set(bodies.map(({ body }) => body.id));
    for (const [id, view] of this.shown) if (!keep.has(id)) { view.dispose(); this.shown.delete(id); }
    for (const { body, entry, mesh } of bodies) {
      let view = this.shown.get(body.id);
      if (!view) {
        view = new BodyView(body.id);
        this.shown.set(body.id, view);
        this.stage.helpers.add(view.group);
      }
      view.update(body, entry, mesh, edges);
    }
    const hide = new Set([...keep, ...removed].flatMap((id) => this.views().get(id) ?? []));
    this.hidden.forEach((view) => { if (!hide.has(view)) view.unseen = false; });
    hide.forEach((view) => { view.unseen = true; });
    this.hidden = hide;
    this.stage.invalidate();
  }

  clear() {
    this.shown.forEach((view) => view.dispose());
    this.shown.clear();
    this.hidden.forEach((view) => { view.unseen = false; });
    this.hidden.clear();
    this.stage.invalidate();
  }
}
