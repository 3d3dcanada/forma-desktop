// Lines bodies up: left, middle or right along each axis with the first one, or standing on a face of it.

import * as THREE from "three";
import type { Op, Vec3 } from "@/doc/types";
import { small } from "@/ui/small";
import { round, studio, type Pick } from "@/ui/studio";
import type { Param } from "@/doc/shapes";
import type { BodyView } from "@/view/BodyView";
import type { Hit } from "@/view/picking";
import { axes } from "@/view/plane";
import { outline, Tool, type Field } from "./Tool";

type Place = "keep" | "low" | "mid" | "high";
type Span = { low: number; high: number };
/** Three keys, and the one that is on goes off again when it is pressed. A phone's list has a line for that. */
const PLACES = (low: string, high: string) => [...(small.get().on ? [{ value: "keep", label: "As it is" }] : []), { value: "low", label: low }, { value: "mid", label: "Middle" }, { value: "high", label: high }];

export class Align extends Tool {
  readonly id = "align";
  readonly title = "Align";
  private spans = new Map<string, Span>(); // measuring a scan takes time, and it is asked for with every number

  constructor() { super({ x: "keep", y: "keep", z: "keep", rests: true }); }
  takes(pick: Pick) { return pick.kind === "body" || (pick.kind === "face" && studio.views.get(pick.body)?.face(pick.id)?.surfaceType === "plane"); }
  private get face() { const [first] = this.state.get().picks; return first?.kind === "face" ? first : null; }
  want(hit: Hit): Pick | null {
    const { picks } = this.state.get(), body: Pick = { body: hit.view.id, kind: "body" };
    if (!picks.length) return body;
    // A second click on the one that stays takes the face that was hit.
    if (hit.view.id === picks[0].body) { const face: Pick | null = hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : null; return face && this.takes(face) ? face : body; }
    return hit.view.body.locked ? null : body;
  }
  /** On a face the middle is what is meant nearly always. Between bodies nothing moves until it is told where. */
  setPicks(picks: Pick[]) {
    const had = !!this.face, has = picks[0]?.kind === "face";
    if (had !== has) this.state.set({ values: { ...this.state.get().values, x: has ? "mid" : "keep", y: has ? "mid" : "keep" } });
    super.setPicks(picks);
  }
  start() {
    super.start();
    this.setPicks(this.state.get().picks.filter((pick, i) => i === 0 || (pick.kind === "body" && !studio.session?.body(pick.body)?.locked)));
  }
  click(pick: Pick) {
    const { picks } = this.state.get();
    if (picks.length && pick.body === picks[0].body && (pick.kind === "face" || this.face)) return this.setPicks([JSON.stringify(pick) === JSON.stringify(picks[0]) ? { body: pick.body, kind: "body" } : pick, ...picks.slice(1)]);
    super.click(pick);
  }
  prompt() {
    const { picks } = this.state.get(), name = studio.session?.body(picks[0]?.body ?? "")?.name;
    if (!picks.length) return "Click the body that stays where it is";
    if (picks.length === 1) return this.face ? `Click the bodies that should stand on this face of ${name}` : `Click the bodies to line up with ${name}, or a face of it for them to stand on`;
    const others = picks.length === 2 ? studio.session?.body(picks[1].body)?.name : `the other ${picks.length - 1}`;
    return `${name} stays where it is. Choose where ${others} goes`.replace(/(the other \d+) goes$/, "$1 go");
  }
  fields(): Field[] {
    if (this.state.get().picks.length < 2) return [];
    const field = (key: string, label: string, low: string, high: string): Field => ({ key, label, kind: "choice", value: "keep", options: PLACES(low, high) });
    if (this.face) return [{ key: "rests", label: "Stand on the face", kind: "switch", value: 1 }, field("x", "Along the face", "Left", "Right"), field("y", "Up the face", "Bottom", "Top")];
    return [field("x", "Left to right, X", "Left", "Right"), field("y", "Front to back, Y", "Front", "Back"), field("z", "Bottom to top, Z", "Bottom", "Top")];
  }

  note() { const { picks } = this.state.get(), name = studio.session?.body(picks[0]?.body ?? "")?.name; return picks.length > 1 && name && !this.face ? `${name} stays where it is.` : null; }
  setValue(param: Param, value: number | string | boolean) { super.setValue(param, param.kind === "choice" && value === this.value(param) ? "keep" : value); }

  /** From where to where a body reaches along a direction in the world, measured on its shape. */
  private span(view: BodyView, way: THREE.Vector3): Span {
    const key = [view.id, view.entry.rev, ...view.group.matrix.elements.map((value) => value.toFixed(4)), ...way.toArray().map((value) => value.toFixed(5))].join(), known = this.spans.get(key);
    if (known) return known;
    const p = view.data.positions, own = way.clone().transformDirection(view.group.matrix.clone().invert()), shift = new THREE.Vector3().setFromMatrixPosition(view.group.matrix).dot(way), found = { low: Infinity, high: -Infinity };
    for (let i = 0; i < p.length; i += 3) { const far = own.x * p[i] + own.y * p[i + 1] + own.z * p[i + 2] + shift; if (far < found.low) found.low = far; if (far > found.high) found.high = far; }
    this.spans.set(key, found);
    return found;
  }

  private moves(): Array<{ view: BodyView; pos: Vec3 }> {
    const { picks, values } = this.state.get(), { face } = this, still = studio.views.get(picks[0]?.body ?? "");
    if (!still || picks.length < 2) return [];
    const flat = face && still.face(face.id), ways: Array<{ way: THREE.Vector3; at: Place; to: Span }> = [];
    if (face && flat?.normal) {
      const normal = new THREE.Vector3(...flat.normal), corners = outline(face), up = normal.clone().transformDirection(still.group.matrix);
      axes(normal).forEach((own, i) => {
        const way = own.clone().transformDirection(still.group.matrix), far = corners.map((corner) => corner.dot(way));
        ways.push({ way, at: values[i ? "y" : "x"] as Place, to: { low: Math.min(...far), high: Math.max(...far) } });
      });
      const level = new THREE.Vector3(...flat.center).applyMatrix4(still.group.matrix).dot(up);
      ways.push({ way: up, at: values.rests ? "low" : "keep", to: { low: level, high: level } });
    } else for (const [i, key] of ["x", "y", "z"].entries()) { const way = new THREE.Vector3().setComponent(i, 1); ways.push({ way, at: values[key] as Place, to: this.span(still, way) }); }
    return picks.slice(1).flatMap((pick) => {
      const view = studio.views.get(pick.body);
      if (!view) return [];
      const by = new THREE.Vector3();
      for (const { way, at, to } of ways) if (at !== "keep") { const own = this.span(view, way); by.addScaledVector(way, at === "low" ? to.low - own.low : at === "high" ? to.high - own.high : (to.low + to.high - own.low - own.high) / 2); }
      return [{ view, pos: view.body.transform.pos.map((value, i) => round(value + by.getComponent(i))) as Vec3 }];
    });
  }
  protected still() { return this.moves().map(({ view, pos }) => ({ body: { ...view.body, transform: { ...view.body.transform, pos } }, entry: view.entry, mesh: view.data })); }
  op(): Op | null {
    const moves = this.moves().filter(({ view, pos }) => pos.some((value, i) => Math.abs(value - view.body.transform.pos[i]) > 1e-6)), name = studio.session?.body(this.state.get().picks[0]?.body ?? "")?.name;
    if (!moves.length) return null;
    return { op: "batch", args: { ops: moves.map(({ view, pos }) => ({ op: "body.update", body: view.id, args: { transform: { ...view.body.transform, pos } } })) }, label: `Lined up ${moves.length === 1 ? moves[0].view.body.name : `${moves.length} bodies`} with ${name}` };
  }
  near() { return []; }
  /** All of them stay picked: joining them is what often comes next. */
  protected afterwards() { studio.select(this.state.get().picks.map(({ body }) => ({ body, kind: "body" }))); }
  protected get short() { return this.state.get().picks.length < 2; }
}
