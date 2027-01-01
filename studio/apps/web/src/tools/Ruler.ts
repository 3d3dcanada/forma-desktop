// Where the ruler stands: a corner, the middle of a round edge, or a place on the workplane. It is part of the view and
// stays until it is put away; what it says is in ui/ruler.ts.

import { Plane, Vector3 } from "three";
import type { Vec3 } from "@/doc/types";
import { did } from "@/ui/guide";
import { prefs } from "@/ui/prefs";
import { studio, type Pick } from "@/ui/studio";
import type { Hit } from "@/view/picking";
import type { PointerMode } from "@/view/Pointer";
import { Tool, type Key } from "./Tool";

export class Ruler extends Tool {
  readonly id = "ruler";
  readonly title = "Ruler";
  most = 1;
  prompt() { return "Click a corner to measure from, a round edge for its middle, or a place on the workplane"; }
  fields() { return []; }
  op() { return null; }
  takes() { return false; }
  want(hit: Hit): Pick | null {
    if (hit.corner) return { body: hit.view.id, kind: "point", id: hit.corner };
    return hit.edge && hit.view.edge(hit.edge)?.axis ? { body: hit.view.id, kind: "edge", id: hit.edge } : null;
  }
  get mode(): PointerMode { return { edges: true, corners: 28, want: (hit) => this.want(hit), click: (pick, event, hit) => this.put(pick, event, hit) }; }

  private put(pick: Pick | null, event: PointerEvent, hit: Hit | null) {
    const view = pick && studio.views.get(pick.body), { ground } = studio;
    let at: Vector3 | null = null;
    if (view && pick.kind === "point") { const [id, end] = pick.id.split(":"), spot = view.edge(id)?.[end as "start" | "end"]; at = spot ? new Vector3(...spot).applyMatrix4(view.group.matrix) : null; }
    else if (view && pick.kind === "edge") at = new Vector3(...view.edge(pick.id)!.axis!.origin).applyMatrix4(view.group.matrix);
    else if (!hit && studio.stage?.ray(event.clientX, event.clientY).ray.intersectPlane(new Plane(new Vector3(0, 0, 1), 0).applyMatrix4(ground), (at = new Vector3()))) {
      const { grid } = prefs.get(), on = at.applyMatrix4(ground.clone().invert());
      at.set(Math.round(on.x / grid) * grid, Math.round(on.y / grid) * grid, 0).applyMatrix4(ground);
    } else at = null;
    if (!at) return studio.setNudge(this.prompt());
    studio.closeTool();
    studio.ui.set({ ruler: at.toArray().map((value) => Math.round(value * 1e6) / 1e6) as Vec3 });
    did("ruler");
    studio.setNudge("Now click a part, a hole or a side of it. Its three distances can be typed over");
  }
  keys(): Key[] { return studio.ui.get().ruler ? [{ label: "Put It Away", press: () => { studio.closeTool(); studio.ui.set({ ruler: null }); } }] : []; }
}
