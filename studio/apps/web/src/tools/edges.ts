// Round and Bevel: one tool with a switch. It takes exactly the edges that are lit, and more only when asked.

import * as THREE from "three";
import type { Refused } from "@/doc/service";
import type { Param } from "@/doc/shapes";
import { edgeTarget } from "@/doc/target";
import type { Op, Vec3 } from "@/doc/types";
import { editFeature } from "@/ui/edit";
import { AllEdgesIcon, AroundIcon, OneEdgeIcon, RunsOnIcon, TakeOffIcon } from "@/ui/icons";
import { scanned } from "@/ui/scan";
import { studio, type Pick } from "@/ui/studio";
import { formatLength } from "@/ui/units";
import type { Pull } from "@/view/Arrow";
import { BodyView } from "@/view/BodyView";
import type { PointerMode } from "@/view/Pointer";
import type { Hit } from "@/view/picking";
import { chain, edgesOf, nearestOf, seat, sharp } from "@/view/plane";
import { SolidTool } from "./solid";
import type { Edit, Field, Key } from "./Tool";

export type Kind = "fillet" | "chamfer";
type Reach = "one" | "on" | "side" | "all";
type Way = "same" | "two" | "angle";
const DOUBLE = 400; // ms

/** The step that made this side, when it is a round or a bevel of the body's own. */
export function roundOf(pick: Pick) {
  const made = pick.kind === "face" ? studio.entry(pick.body)?.by?.[pick.id] : undefined, feature = made && studio.session?.body(pick.body)?.features?.find(({ id }) => id === made.step);
  return made && feature ? { ...made, feature } : null;
}
const far = (a: Vec3, b: Vec3) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

export class EdgeTool extends SolidTool {
  readonly edges = true;
  most = Infinity;
  /** The body as it was before the step that is changed: the edge is still on it. */
  private before: BodyView | null = null;
  private quit = new AbortController();
  /** The edges that were clicked themselves; the picks are those and what goes with them. */
  private own: string[] | null = null;
  private reach: Reach = "one";
  /** The side the pointer was on. */
  private under: string | null = null;
  private last = { id: "", at: 0 };
  private way: Way;
  /** How many times the size the other side of a bevel is. */
  private ratio = 1;
  /** The size of a bevel is measured on the side that looks most this way. */
  private side: Vec3;
  /** The edge that has no room for more. */
  private tight: string | null = null;
  /** Which of its edges was touched, of a step that is changed. */
  private touched: { edge: number; at: Vec3 } | null;
  constructor(public kind: Kind, edit: Edit | null = null, touched: Pick | null = null) {
    super(kind, edit, "size");
    const { size, size2, angle, side } = edit?.feature.params ?? {};
    this.touched = touched && roundOf(touched);
    this.way = size2 ? "two" : angle ? "angle" : "same";
    if (size2) this.ratio = Number(size2) / Number(size);
    this.side = (side as Vec3 | undefined) ?? [0, 0, 1];
  }
  get id() { return this.kind; }
  get type() { return this.kind; }
  get family() { return "edge"; }
  get title() { return this.kind === "fillet" ? "Round an Edge" : "Bevel an Edge"; }

  // ---- which edges ----

  takes(pick: Pick) { return pick.kind === "edge" || (this.edit !== null && pick.kind === "face"); }
  want(hit: Hit): Pick | null {
    const { picks } = this.state.get(), body = hit.view.id;
    if (this.placed || !this.mine(hit) || scanned(hit.view.body) || (picks[0] && picks[0].body !== body)) return null; // one step belongs to one body
    if (hit.edge && sharp(hit.view).has(hit.edge)) return { body, kind: "edge", id: hit.edge };
    if (!hit.face) return null;
    if (!picks.length && !this.edit && roundOf({ body, kind: "face", id: hit.face })) return { body, kind: "face", id: hit.face }; // to be changed
    const near = nearestOf(hit.view, hit.face, hit.point.clone().applyMatrix4(hit.view.group.matrix.clone().invert()));
    return near ? { body, kind: "edge", id: near } : null;
  }
  get mode(): PointerMode {
    const { mode } = this.plain();
    return { ...mode, click: (pick, event, hit) => { this.under = hit?.face ?? null; mode.click(pick, event, hit); } };
  }
  private plain() { return { mode: super.mode }; }
  click(pick: Pick) {
    const view = studio.views.get(pick.body);
    if (!view || pick.kind === "body" || pick.kind === "point") return;
    if (pick.kind === "face") {
      const made = !this.edit && roundOf(pick), body = made && studio.session?.body(pick.body);
      if (made && body) return editFeature(body, made.feature);
      this.under = pick.id; // it stands for the edges around it
      this.own = [...sharp(view)].filter(([, { sides }]) => sides.includes(pick.id)).slice(0, 1).map(([id]) => id);
      return this.spread("side", pick.body);
    }
    if (this.again(pick)) return;
    const { picks } = this.state.get(), others = picks.filter((one) => one.kind !== "edge" || one.id !== pick.id), had = others.length < picks.length, own = this.seeds().filter((id) => id !== pick.id);
    this.own = had ? own : [...own, pick.id];
    this.reach = "one";
    this.setPicks(had ? others : [...picks, pick]);
  }
  /** Two clicks on one edge, one soon after the other: it is taken with all that go on from it. */
  again(pick: Pick): boolean {
    const now = performance.now(), twice = pick.kind === "edge" && this.last.id === pick.id && now - this.last.at < DOUBLE;
    this.last = { id: pick.kind === "edge" && !twice ? pick.id : "", at: now };
    if (twice) this.spread("on");
    return twice;
  }
  private seeds() { return this.own ?? this.state.get().picks.flatMap((pick) => (pick.kind === "edge" ? [pick.id] : [])); }
  /** The edges that go with the clicked ones. */
  private with(reach: Reach, body: string): string[] {
    const view = studio.views.get(body), own = this.seeds();
    if (!view || reach === "one") return own;
    const corners = sharp(view);
    // Those that stand out. An inner corner is not filled in along with them, only when there is nothing else.
    const outer = (ids: string[]) => { const some = ids.filter((id) => corners.has(id)), out = some.filter((id) => corners.get(id)!.stands); return out.length ? out : some; };
    if (reach === "all") return outer([...corners.keys()]);
    return [...new Set(own.flatMap((id) => {
      if (reach === "on") return chain(view, id).filter((one) => corners.has(one));
      const sides = corners.get(id)?.sides ?? [], side = sides.find((one) => one === this.under) ?? sides[0];
      return side ? outer(edgesOf(view, side)) : [id];
    }))];
  }
  private spread(reach: Reach, body = this.state.get().picks[0]?.body) {
    if (!body) return;
    const own = this.seeds(), picks = this.with(reach, body).map((id): Pick => ({ body, kind: "edge", id }));
    this.own = own;
    this.reach = reach;
    if (this.quick && this.reselect && studio.ui.get().tool !== this) this.reselect(picks); else this.setPicks(picks);
  }
  /** What a key would take, while the pointer is on it. */
  private show(reach: Reach | null) {
    const body = this.state.get().picks[0]?.body, view = body && studio.views.get(body);
    if (!view) return;
    view.light("hover", [], reach ? this.with(reach, body) : []);
    studio.stage?.invalidate();
  }
  setPicks(picks: Pick[]) {
    this.tight = null;
    super.setPicks(picks);
  }
  protected target() {
    const { picks } = this.state.get(), entry = picks[0] && studio.entry(picks[0].body);
    return entry ? edgeTarget(entry, picks.flatMap((pick) => (pick.kind === "edge" ? [pick.id] : []))) : null;
  }

  // ---- the card ----

  keys(): Key[] {
    if (this.placed) return [{ label: this.touched && (this.edit!.feature.target?.edges?.length ?? 1) > 1 ? "Take This One Off" : "Take It Off", icon: TakeOffIcon, press: () => void this.off() }];
    if (!this.state.get().picks.length) return [];
    const key = (label: string, reach: Reach, icon: Key["icon"]): Key => ({ label, icon, on: this.reach === reach, over: (on) => this.show(on ? reach : null), press: () => this.spread(reach) });
    return [key("This Edge", "one", OneEdgeIcon), key("Runs On", "on", RunsOnIcon), key("Around This Side", "side", AroundIcon), key("All Sharp Edges", "all", AllEdgesIcon)];
  }
  fields(): Field[] {
    const [size, size2, angle] = STEP_FIELDS, bevel = this.kind === "chamfer", uneven = bevel && this.way !== "same";
    return [{ ...size, label: bevel ? "Size" : "Radius" }, { key: "kind", label: "Make it", kind: "choice", value: "fillet", near: true, options: [{ value: "fillet", label: "Round" }, { value: "chamfer", label: "Bevel" }] },
      ...(bevel ? [{ key: "way", label: "Its sides", kind: "choice", value: "same", near: true, options: [{ value: "same", label: "Alike" }, { value: "two", label: "Two sizes" }, { value: "angle", label: "Angle" }] } as Field] : []),
      ...(uneven ? [this.way === "two" ? size2 : angle, { key: "swap", label: "Other way round", kind: "switch", value: 0, near: true } as Field] : [])];
  }
  value(param: Param) {
    const { kind, way } = this;
    return param.key === "kind" ? kind : param.key === "way" ? way : param.key === "swap" ? Number(this.swapped) : param.key === "size2" ? this.other(this.number("size")) : super.value(param);
  }
  private swapped = false;
  setValue(param: Param, value: number | string | boolean) {
    const size = this.number("size");
    if (param.key === "kind" || param.key === "way") {
      if (param.key === "kind") { this.kind = value as Kind; this.chosen?.(value as Kind); }
      else {
        this.way = value as Way;
        this.ratio = 1;
        if (value !== "same" && !this.edit?.feature.params.side) this.side = this.facing();
      }
      this.setPicks(this.state.get().picks); // what fits is another matter now
      if (param.key === "kind" && this.quick && this.placed) void this.ok(); // a round that was touched is a bevel at once
      return;
    }
    if (param.key === "swap") {
      this.swapped = Boolean(value);
      this.side = this.side.map((one) => -one) as Vec3;
      return this.setPicks(this.state.get().picks);
    }
    if (param.key === "size2") {
      if (!size) return super.setValue(STEP_FIELDS[0], value); // the first number that is typed is both
      this.ratio = Number(value) / size;
      return this.setPicks(this.state.get().picks);
    }
    if (param.key === "size" && this.way === "two" && size && Number(value)) this.ratio = this.other(size) / Number(value); // one is typed, and the other stays
    super.setValue(param, value);
  }
  /** The way the side under the pointer looks, or else up. */
  private facing(): Vec3 {
    const held = this.held(), side = held && sharp(held.view).get(held.id)?.sides.find((one) => one === this.under), normal = side ? held.view.face(side)?.normal : null;
    return normal ? [...normal] : [0, 0, 1];
  }
  private other(size: number) { return Math.round(size * this.ratio * 1e4) / 1e4; }
  protected sized(size: number): Record<string, unknown> { return { size, ...(this.kind === "chamfer" && this.way === "two" && { size2: this.other(size) }) }; }
  op(): Op | null {
    const size = this.number("size"), was = this.edit?.feature.params ?? {}, uneven = this.kind === "chamfer" && this.way !== "same";
    if (this.placed && !size) return { op: "feature.delete", body: this.edit!.body, args: { id: this.edit!.feature.id }, label: `Took a ${this.edit!.feature.type === "fillet" ? "round" : "bevel"} off` };
    const target = this.placed ? null : this.target(), params: Record<string, unknown> = {
      ...this.sized(size), ...(uneven && { side: this.side }), ...(uneven && this.way === "angle" && { angle: Number(super.value(STEP_FIELDS[2])) }),
      ...(this.edit ? was.only !== undefined && { only: was.only } : { only: true }),
    };
    if (!this.edit) return target && size > 0 ? { op: "feature.add", body: this.state.get().picks[0].body, args: { type: this.kind, params, target }, label: this.said() } : null;
    if (!this.placed && !target) return null;
    const { id, type } = this.edit.feature, other = type !== this.kind;
    const gone = other ? {} : Object.fromEntries(["size2", "angle", "side"].filter((key) => was[key] !== undefined && !(key in params)).map((key) => [key, null])); // back to a plain one
    return { op: "feature.update", body: this.edit.body, args: { id, ...(other && { type: this.kind }), params: { ...params, ...gone }, ...(target && { target }) }, label: other ? `Made the ${type === "fillet" ? "round a bevel" : "bevel a round"}` : undefined };
  }
  prompt() {
    if (this.placed || this.state.get().picks.length) return `Pull the ring into the part, or type a size${this.placed ? "" : ". Click more edges to add them"}`;
    return `Click an edge to ${this.kind === "fillet" ? "round" : "bevel"} it, or a round that is there to change it`;
  }
  said() {
    const count = this.state.get().picks.length, size = this.number("size"), plain = this.kind === "fillet" || this.way === "same";
    return `${this.kind === "fillet" ? "Rounded" : "Bevelled"} ${count === 1 ? "an edge" : `${count} edges`} by ${formatLength(size)}${plain ? "" : this.way === "two" ? ` and ${formatLength(this.other(size))}` : ` at ${super.value(STEP_FIELDS[2])}°`}`;
  }
  note() {
    const said = super.note(), many = this.placed ? this.edit!.feature.target?.edges?.length ?? 1 : 1;
    return said ? `${said}${this.tight ? ". The lit edge has no room for more" : ""}` : many > 1 ? `A size changes all ${many} edges of this step` : null;
  }
  protected async rescue(op: Op, refusal: Refused, signal: AbortSignal) {
    const at = /edge around \(([-\d.]+), ([-\d.]+), ([-\d.]+)\)/.exec(refusal.hint ?? "")?.slice(1).map(Number) as Vec3 | undefined, { picks } = this.state.get(), entry = at && picks[0] && studio.entry(picks[0].body);
    if (entry) this.tight = entry.edges.filter(({ id }) => picks.some((pick) => pick.kind === "edge" && pick.id === id)).sort((a, b) => far(a.center, at) - far(b.center, at))[0]?.id ?? null;
    const saved = await super.rescue(op, refusal, signal);
    this.light();
    return saved;
  }

  // ---- a round that is there ----

  start() {
    super.start();
    this.fetch();
  }
  fetch() { if (this.placed && !this.before) void this.goBack().catch(() => {}); } // without it the size is typed
  stop() {
    this.quit.abort();
    super.stop();
    this.before?.dispose();
    this.before = null;
  }
  private async goBack() {
    const { body, feature } = this.edit!, steps = studio.session?.body(body)?.features ?? [], last = steps[steps.findIndex(({ id }) => id === feature.id) - 1];
    if (!last) return;
    const { reply, meshes } = await studio.session!.preview({ op: "body.update", body, args: { rollback: last.id } }, this.quit.signal), entry = reply.bodies.find(({ id }) => id === body), mesh = meshes.get(body), own = reply.doc?.bodies.find(({ id }) => id === body);
    if (this.ended || this.before || !entry || !mesh || !own) return;
    this.before = new BodyView(body);
    this.before.update(own, entry, mesh, studio.edgeColor);
    studio.toolChanged();
  }
  /** Without the round that was touched. When it was the only one, the step goes. */
  private async off() {
    const { body, feature } = this.edit!, { touched } = this, marks = feature.target?.edges ?? [], word = feature.type === "fillet" ? "round" : "bevel";
    if (studio.ui.get().tool === this) studio.closeTool();
    const one: Op = touched && marks.length > 1 ? { op: "feature.update", body, args: { id: feature.id, target: { edges: marks.filter((_, i) => i !== touched.edge) }, params: { ...feature.params, only: true } }, label: `Took one ${word} off` } : { op: "feature.delete", body, args: { id: feature.id }, label: `Took a ${word} off` };
    if (await studio.op(one)) studio.select([{ body, kind: "body" }]);
  }
  /** The round that was made or changed stays in hand. */
  protected afterwards(made: string) {
    const step = this.madeStep(made), faces = Object.entries(studio.entry(made)?.by ?? {}).filter(([, one]) => one.step === step), at = this.touched?.at;
    if (at) faces.sort(([, a], [, b]) => far(a.at, at) - far(b.at, at));
    if (this.letGo && faces[0]) studio.select([{ body: made, kind: "face", id: faces[0][0] }]); else super.afterwards(made);
  }

  // ---- the ring ----

  /** The edge the ring sits on: the one that was clicked last. */
  private held() {
    if (!this.placed) {
      const { picks } = this.state.get(), pick = picks.find((one) => one.kind === "edge" && one.id === this.own?.at(-1)) ?? picks.at(-1), view = pick && studio.views.get(pick.body);
      return view && pick.kind === "edge" ? { view, id: pick.id } : null;
    }
    const target = this.edit!.feature.target, at = this.touched?.at ?? ((target?.edges?.[0]?.fingerprint ?? target?.fingerprint)?.center as Vec3 | undefined);
    const edge = at && [...(this.before?.entry.edges ?? [])].sort((a, b) => far(a.center, at) - far(b.center, at))[0];
    return edge ? { view: this.before!, id: edge.id } : null;
  }
  pull(): Pull | null {
    const held = this.held(), place = held && seat(held.view, held.id);
    if (!place) return null;
    const { matrix } = held.view.group, { way, reach } = this.middle(place);
    return this.hand({ at: place.at.applyMatrix4(matrix), way: way.transformDirection(matrix), value: this.number("size"), reach: Math.max(0.05, reach), ring: true, set: () => {} });
  }
  /** From the edge to the middle of what it makes, the arc or the flat: which way, and how far for each millimetre. */
  private middle({ way, angle, outs, into }: NonNullable<ReturnType<typeof seat>>) {
    if (this.kind === "fillet") return { way, reach: 1 / Math.sin(angle / 2) - 1 };
    if (this.way === "same") return { way, reach: Math.cos(angle / 2) };
    const side = new THREE.Vector3(...this.side), first = outs[0].dot(side) >= outs[1].dot(side) ? 0 : 1, lean = THREE.MathUtils.degToRad(Number(super.value(STEP_FIELDS[2])));
    const mid = into[first].clone().addScaledVector(into[1 - first], this.way === "two" ? this.ratio : Math.sin(lean) / Math.max(0.05, Math.sin(lean + angle))).multiplyScalar(0.5);
    return { way: mid.clone().normalize(), reach: mid.length() };
  }
  protected take(size: number) { super.take(Math.max(0, size)); this.light(); }
  /** Once it is round the old edge is in the air, and what is made shows the place. Only the one without room for more stays lit. */
  light() {
    super.light();
    if (this.number("size") > 0) studio.views.forEach((view, id) => view.light("picked", [], this.tight && this.state.get().picks[0]?.body === id ? [this.tight] : []));
  }
}

const STEP_FIELDS: Field[] = [
  { key: "size", label: "Size", kind: "length", value: 1, min: 0.01, near: true },
  { key: "size2", label: "Other side", kind: "length", value: 1, min: 0.01, near: true },
  { key: "angle", label: "Angle", kind: "angle", value: 45, min: 1, max: 89, near: true },
];
