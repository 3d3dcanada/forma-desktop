// Pull, round, bevel, hollow and lean: commands that change the body where it was picked.

import * as THREE from "three";
import { Refused } from "@/doc/service";
import { readParam, STEPS, type Param } from "@/doc/shapes";
import { facesTarget, faceTarget } from "@/doc/target";
import type { Face, Op, Vec3 } from "@/doc/types";
import { NO_EDGES, scanned } from "@/ui/scan";
import { studio, type Pick } from "@/ui/studio";
import { formatLength } from "@/ui/units";
import type { Pull } from "@/view/Arrow";
import type { PointerMode } from "@/view/Pointer";
import { pick, type Hit } from "@/view/picking";
import { sideSeat, type SideSeat } from "@/view/plane";
import { Tool, type Edit, type Field } from "./Tool";

const near = (type: string): Field[] => STEPS[type].params.map((param) => ({ ...param, near: true }));

/** The place and direction of a face or an edge a step was made on, in world space. */
function placeOf(edit: Edit | null, picks: Pick[]) {
  const pick = picks[0], view = studio.views.get(edit?.body ?? pick?.body ?? "");
  if (!view) return null;
  if (edit) {
    const target = edit.feature.target, mark = (target?.edges ?? target?.faces)?.[0]?.fingerprint ?? target?.fingerprint;
    return mark ? { view, at: new THREE.Vector3(...(mark.center as [number, number, number])).applyMatrix4(view.group.matrix) } : null;
  }
  if (pick.kind === "body") return null;
  const part = pick.kind === "face" ? view.face(pick.id) : view.edge(pick.id);
  return part ? { view, at: new THREE.Vector3(...part.center).applyMatrix4(view.group.matrix) } : null;
}

type Fit = { good: number; bad: number };

export abstract class SolidTool extends Tool {
  abstract readonly type: string;
  most = 1;
  /** For each way of the pull: the largest number that is known to work, and the smallest that does not. */
  private fits: [Fit, Fit] = [{ good: 0, bad: Infinity }, { good: 0, bad: Infinity }];
  private wish = 0;
  constructor(public kind: string, edit: Edit | null, pulled: string | null = null) {
    super(Object.fromEntries(STEPS[kind].params.map((param) => [param.key, param.key === pulled ? 0 : param.value])), edit); // nothing changes before the hand moves
    this.pulled = pulled;
  }
  fields() { return near(this.kind); }
  get mode(): PointerMode {
    return { ...super.mode, click: (pick, _, hit) => {
      if (pick) this.click(pick);
      else if (hit && scanned(hit.view.body)) studio.setNudge(this.kind === "shell" ? "Click a flat side of it" : NO_EDGES);
      else if (!hit && this.op()) void this.ok(); // beside the part
    } };
  }
  protected target(): Record<string, unknown> | null {
    const { picks } = this.state.get(), entry = picks[0] && studio.entry(picks[0].body), pick = picks[0];
    return entry && pick.kind === "face" ? faceTarget(entry, pick.id) : null;
  }
  op(): Op | null {
    const params = Object.fromEntries(STEPS[this.kind].params.map((param) => [param.key, param.kind === "choice" ? readParam(this.state.get().values, param) : this.number(param.key)]));
    const target = this.placed ? null : this.target();
    if (this.placed && this.pulled && !this.number(this.pulled)) return { op: "feature.delete", body: this.edit!.body, args: { id: this.edit!.feature.id }, label: `Took a ${STEPS[this.kind].label.toLowerCase()} off` };
    if (this.edit) return this.placed || target ? studio.featureOp(this.edit.body, this.edit.feature, { params, ...(target && { target }) }) : null;
    const body = this.state.get().picks[0]?.body;
    return target && this.usable(params) ? { op: "feature.add", body, args: { type: this.kind, params, target }, label: this.said() } : null;
  }
  protected usable(params: Record<string, unknown>) { return Object.values(params).every((value) => Number(value) > 0); }
  abstract said(): string;
  near() {
    if (!this.placed) return super.near();
    const place = placeOf(this.edit, []);
    return place ? [place.at] : [];
  }

  // ---- the number that is pulled, held to what works ----

  setPicks(picks: Pick[]) {
    this.fits = [{ good: 0, bad: Infinity }, { good: 0, bad: Infinity }];
    super.setPicks(picks);
  }
  setValue(param: Param, value: number | string | boolean) {
    if (param.key === this.pulled) this.take(Number(value)); else super.setValue(param, value);
  }
  setValues(values: Record<string, unknown>) {
    if (this.pulled && this.pulled in values) this.wish = Number(values[this.pulled]);
    if (this.quick && studio.ui.get().tool !== this) studio.openTool(this);
    super.setValues(values);
  }
  private fit(value: number) { return this.fits[value < 0 ? 1 : 0]; }
  /** The numbers that go with a size of the handle. */
  protected sized(size: number): Record<string, unknown> { return { [this.pulled!]: size }; }
  /** As far as the hand wants, and no further than what works. */
  protected take(value: number) {
    const { good, bad } = this.fit(value), held = Math.abs(value) >= bad ? Math.sign(value) * good : value;
    if (held !== this.number(this.pulled!)) this.setValues(this.sized(held));
    this.wish = value;
    studio.toolChanged();
  }
  protected hand(pull: Pull): Pull {
    return { ...pull, set: (value) => this.take(value), done: () => { pull.done?.(); if (this.letGo && this.op()) void this.ok(); else if (this.quick) studio.closeTool(); } };
  }
  /** Too much was asked for. The largest that works is looked for, and each one that does work is shown on the way there. */
  protected async rescue(op: Op, refusal: Refused, signal: AbortSignal) {
    const key = this.pulled;
    if (!key) return false;
    const asked = Number((op.args?.params as Record<string, unknown> | undefined)?.[key] ?? 0), sign = asked < 0 ? -1 : 1, fit = this.fit(asked);
    if (!asked) return this.number(key) !== 0; // the hand has gone on since, and what it holds now is built next
    const at = (size: number): Op => ({ ...op, args: { ...op.args, params: { ...(op.args?.params as object), ...this.sized(sign * size) } } });
    const show = (size: number) => { this.state.set({ values: { ...this.state.get().values, ...this.sized(sign * size) } }); studio.toolChanged(); };
    fit.bad = Math.min(fit.bad, Math.abs(asked));
    if (this.number(key) * sign < Math.abs(asked)) return true;
    if (fit.good >= fit.bad) fit.good = 0;
    show(fit.good);
    const told = Number(/Use ([\d.]+) mm/.exec(refusal.hint ?? "")?.[1]);
    const fine = async (size: number) => {
      try { if (!await this.present(at(size), signal)) throw new DOMException("", "AbortError"); } catch (error) { if (!(error instanceof Refused)) throw error; fit.bad = size; return; }
      fit.good = size;
      show(size);
    };
    if (told > fit.good && told < fit.bad) await fine(told);
    while (fit.bad - fit.good > 0.05) await fine(Math.round(((fit.good + fit.bad) / 2) * 100) / 100);
    const round = Math.floor(fit.good * 10 + 1e-6) / 10;
    if (round > 0 && round < fit.good) await fine(round);
    fit.bad = fit.good + 1e-6;
    return fit.good > 0;
  }
  /** Set when more was asked for than there is room for. */
  get limit() {
    const { good, bad } = this.fit(this.wish);
    return this.pulled && good > 0 && bad - good < 1e-3 && Math.abs(this.wish) > good ? good : null;
  }
  note() { return this.limit === null ? null : `${this.wish < 0 ? "Deepest" : "Largest"} here: ${formatLength(this.limit)}`; }
}

type Left = { type: string; out: THREE.Vector3 | null; at: THREE.Vector3 };

export class PushPull extends SolidTool {
  readonly id = "pushpull";
  readonly type = "pushpull";
  readonly title = "Pull a Side";
  most = Infinity;
  /** Begun by a press on the part: letting go is OK, and Pull stays on for the next side. */
  private swift = false;
  /** The body that was picked when the tool opened stays lit until a side of it is. */
  private body: string | null = null;
  private left: Left[] = [];
  private then: { x: number; y: number } | null = null;
  private stands: SideSeat | null = null;
  constructor(edit: Edit | null = null) {
    super("pushpull", edit, "distance");
    if (!edit) this.state.set({ values: { ...this.state.get().values, how: "follow" } });
  }
  protected get letGo() { return this.quick || this.swift; }
  takes(pick: Pick) { const view = studio.views.get(pick.body); return pick.kind === "face" && !scanned(view?.body) && Boolean(view?.face(pick.id)); }
  want(hit: Hit) { const pick: Pick | null = hit.face && !this.placed && this.mine(hit) ? { body: hit.view.id, kind: "face", id: hit.face } : null; return pick && this.takes(pick) ? pick : null; }
  prompt() {
    if (this.placed || this.state.get().picks.length) return "Pull the arrow, or type a number. Over another side or corner it stops level with it; Alt lets it pass";
    return this.body ? "Drag any side of it" : "Press any side and drag it";
  }
  start() {
    const [pick, more] = studio.ui.get().selection;
    this.body = pick?.kind === "body" && !more ? pick.body : null;
    super.start();
  }
  light() {
    super.light();
    const view = this.body && !this.state.get().picks.length && studio.views.get(this.body);
    if (view) view.selected = true;
  }

  // ---- picking ----

  get mode(): PointerMode {
    const { click } = super.mode;
    return { ...super.mode, click: (pick, event, hit) => (pick && !(event.shiftKey || event.ctrlKey || event.metaKey) ? this.only(pick, event) : click(pick, event, hit)), pulls: (hit, event) => this.pressed(hit, event) };
  }
  private has(pick: Pick) { return this.state.get().picks.some((one) => one.body === pick.body && one.kind === "face" && pick.kind === "face" && one.id === pick.id); }
  click(pick: Pick) {
    const { picks } = this.state.get();
    if (picks.length && picks[0].body !== pick.body) return this.setPicks([pick]); // one step belongs to one body
    super.click(pick);
  }
  /** A click takes this side alone. What was pulled before it is kept. */
  private only(pick: Pick, event: PointerEvent) {
    if (this.has(pick) && this.op()) return;
    if (this.state.get().refused) this.state.set({ values: { ...this.state.get().values, distance: 0 } });
    if (!this.op()) return this.setPicks([pick]);
    this.then = { x: event.clientX, y: event.clientY };
    void this.ok();
  }
  /** A press on a side that goes on as a drag. Gives true when the arrow is to follow the hand. */
  private pressed(hit: Hit, event: PointerEvent) {
    const pick = this.want(hit);
    if (!pick) return false;
    if (this.has(pick)) return true;
    if (this.op()) { this.only(pick, event); return false; }
    this.setPicks([pick]);
    this.swift = true;
    return true;
  }

  // ---- the numbers ----

  private side(): SideSeat | null {
    if (!studio.stage) return null;
    if (this.placed) return placedSide(this.edit!, studio.stage.camera);
    const pick = this.state.get().picks.at(-1), view = pick && studio.views.get(pick.body);
    if (!view || pick.kind !== "face") return null;
    if (!this.stands || !this.number("distance")) this.stands = sideSeat(view, pick.id, studio.stage.camera); // it stays where it is while it is pulled
    return this.stands;
  }
  /** How wide a round side is once it has gone this far. */
  private wide(round: NonNullable<SideSeat["round"]>, distance: number) { return Math.round((round.radius + round.out * distance) * (round.whole ? 2 : 1) * 1e6) / 1e6; }
  fields(): Field[] {
    const side = this.side(), round = side?.round;
    return [{ key: "distance", label: round ? (round.whole ? "Diameter" : "Radius") : "Distance", kind: "length", value: 0, near: true, ...(round && { min: 0 }) },
      ...(side && !round ? [{ key: "how", label: "Straight up", kind: "switch", value: "straight", near: true } as Field] : [])];
  }
  value(param: Param) {
    if (param.key === "how") return super.value(param) === "straight" ? 1 : 0;
    const round = this.side()?.round;
    return round ? this.wide(round, this.number("distance")) : super.value(param);
  }
  setValue(param: Param, value: number | string | boolean) {
    if (param.key === "how") return this.setValues({ how: value ? "straight" : "follow" });
    const round = this.side()?.round;
    this.take(round ? Math.round(((Number(value) / (round.whole ? 2 : 1) - round.radius) / round.out) * 1e6) / 1e6 : Number(value));
  }
  note() {
    const round = this.side()?.round, { limit } = this;
    if (limit === null || !round) return super.note();
    const now = this.wide(round, this.number("distance"));
    return `${now < this.wide(round, 0) ? "Smallest" : "Largest"} here: ${formatLength(now)}`;
  }
  protected usable(params: Record<string, unknown>) { return params.distance !== 0; }
  protected target() {
    const { picks } = this.state.get(), entry = picks[0] && studio.entry(picks[0].body), ids = picks.flatMap((pick) => (pick.kind === "face" ? [pick.id] : []));
    return !entry ? null : ids.length === 1 ? faceTarget(entry, ids[0]) : facesTarget(entry, ids);
  }
  said() {
    const far = this.number("distance"), round = this.side()?.round, count = this.state.get().picks.length;
    if (round) return `Made a round side ${formatLength(this.wide(round, far))} ${round.whole ? "wide" : "in radius"}`;
    return `${far < 0 ? "Pushed" : "Pulled"} ${count > 1 ? `${count} sides` : "a side"} ${formatLength(Math.abs(far))}`;
  }

  // ---- the arrow ----

  pull(): Pull | null {
    const side = this.side(), view = studio.views.get(this.edit?.body ?? this.state.get().picks[0]?.body ?? "");
    if (!side || !view) return null;
    const at = side.at.clone().applyMatrix4(view.group.matrix), way = side.way.clone().transformDirection(view.group.matrix);
    return this.hand({ at, way, value: this.number("distance"), set: () => {}, ...(!side.round && { upTo: (event: PointerEvent) => this.upTo(event, at, way) }), done: () => this.unlight() });
  }
  // ---- done ----

  async ok() {
    const far = this.number("distance");
    this.left = !this.letGo && !this.then ? [] : this.state.get().picks.flatMap((pick): Left[] => {
      const face = pick.kind === "face" ? studio.views.get(pick.body)?.face(pick.id) : undefined, out = face?.normal && face.surfaceType === "plane" ? new THREE.Vector3(...face.normal) : null;
      return face ? [{ type: face.surfaceType, out, at: new THREE.Vector3(...face.center).addScaledVector(out ?? new THREE.Vector3(), far) }] : [];
    });
    await super.ok();
  }
  /** The sides that were pulled stay in hand, to be pulled again; or the one that was pressed meanwhile. */
  protected afterwards(made: string) {
    const { stage } = studio, { then } = this, hit = then && stage && pick(stage, studio.views.values(), then.x, then.y, { edges: false });
    const faces = studio.views.get(made)?.entry.faces ?? [], own = this.left.flatMap(({ type, out, at }) => {
      const like = faces.filter((face) => face.surfaceType === type && (!out || (face.normal && new THREE.Vector3(...face.normal).dot(out) > 0.9999 && Math.abs(new THREE.Vector3(...face.center).sub(at).dot(out)) < 1e-3)));
      const best = like.sort((a, b) => at.distanceTo(new THREE.Vector3(...a.center)) - at.distanceTo(new THREE.Vector3(...b.center)))[0];
      return best ? [{ body: made, kind: "face" as const, id: best.id }] : [];
    });
    const next: Pick[] = hit?.face ? [{ body: hit.view.id, kind: "face", id: hit.face }] : own;
    if (next.length) studio.select(next); else super.afterwards(made);
    if (this.swift || then) studio.openTool(new PushPull());
  }
}

/** The side a finished pull ended on, where it was before it. */
function placedSide(edit: Edit, camera: THREE.Camera): SideSeat | null {
  const view = studio.views.get(edit.body), { target, params } = edit.feature, mark = (target?.faces?.[0] ?? target)?.fingerprint, far = Number(params.distance);
  if (!view || !mark) return null;
  const middle = new THREE.Vector3(...(mark.center as Vec3)), near = (face: Face) => middle.distanceTo(new THREE.Vector3(...face.center));
  const flat = view.entry.faces.find((face) => {
    if (!face.normal || face.surfaceType !== "plane") return false;
    const way = new THREE.Vector3(...face.normal), moved = new THREE.Vector3(...face.center).sub(middle);
    return Math.abs(moved.dot(way) - far) < 0.01 && moved.addScaledVector(way, -far).length() < Math.sqrt(face.area);
  });
  if (flat && (mark.surfaceType ?? "plane") === "plane") return { at: middle, way: new THREE.Vector3(...flat.normal!).normalize(), round: null };
  const now = view.entry.faces.filter((face) => face.surfaceType === mark.surfaceType && face.surfaceType !== "plane").sort((a, b) => near(a) - near(b))[0], seat = now && sideSeat(view, now.id, camera);
  return seat && { ...seat, at: seat.at.addScaledVector(seat.way, -far), round: seat.round && { ...seat.round, radius: seat.round.radius - seat.round.out * far } };
}

export class Shell extends SolidTool {
  readonly id = "shell";
  readonly type = "shell";
  readonly title = "Hollow Out";
  constructor(edit: Edit | null = null) { super("shell", edit); }
  takes(pick: Pick) { return pick.kind === "face"; }
  want(hit: Hit): Pick | null { return hit.face && !this.placed && this.mine(hit) ? { body: hit.view.id, kind: "face", id: hit.face } : null; }
  prompt() { return this.placed || this.state.get().picks.length ? "Type how thick the walls should be" : "Click the face to leave open"; }
  said() { return `Hollowed out with ${formatLength(this.number("thickness"))} walls`; }
}

/** Sides that lean, so that a part comes out of a mould, or stands without support. */
export class Draft extends SolidTool {
  readonly id = "draft";
  readonly type = "draft";
  readonly title = "Lean Sides";
  most = Infinity;
  constructor(edit: Edit | null = null) {
    super("draft", edit);
    if (!edit) this.state.set({ values: { ...this.state.get().values, way: "z", stays: "low" } });
  }
  takes(pick: Pick) { return pick.kind === "face" && !scanned(studio.session?.body(pick.body)); }
  want(hit: Hit): Pick | null {
    const first = this.state.get().picks[0];
    return hit.face && !this.placed && this.mine(hit) && !scanned(hit.view.body) && (!first || first.body === hit.view.id) ? { body: hit.view.id, kind: "face", id: hit.face } : null;
  }
  fields(): Field[] {
    return [...near("draft"), ...(this.placed ? [] : [
      { key: "stays", label: "Stays as it is", kind: "choice", value: "low", options: [{ value: "low", label: "Bottom" }, { value: "mid", label: "Middle" }, { value: "high", label: "Top" }], near: true } as Field,
      { key: "way", label: "Leans along", kind: "choice", value: "z", options: [{ value: "x", label: "X, sideways" }, { value: "y", label: "Y, back" }, { value: "z", label: "Z, up" }] } as Field])];
  }
  prompt() { return this.placed || this.state.get().picks.length ? `Type how far the sides lean. A minus sign leans them outwards${this.placed ? "" : ". Click more sides to add them"}` : "Click the sides that should lean"; }
  protected target() {
    const { picks } = this.state.get(), entry = picks[0] && studio.entry(picks[0].body);
    return entry ? facesTarget(entry, picks.flatMap((pick) => (pick.kind === "face" ? [pick.id] : []))) : null;
  }
  op(): Op | null {
    const op = super.op(), { picks, values } = this.state.get(), view = studio.views.get(this.edit?.body ?? picks[0]?.body ?? "");
    if (!op || !view || this.placed || !this.number("angle")) return this.number("angle") ? op : null;
    // The place that keeps its size lies across the way it leans, at one end of the body or in its middle.
    const back = view.group.matrix.clone().invert(), box = view.worldBox(), at = box.getCenter(new THREE.Vector3()), axis = values.way as "x" | "y" | "z", way = new THREE.Vector3();
    way[axis] = 1;
    if (values.stays !== "mid") at[axis] = box[values.stays === "high" ? "max" : "min"][axis];
    const tidy = (v: THREE.Vector3) => v.toArray().map((value) => Math.round(value * 1e6) / 1e6 + 0), pull = tidy(way.transformDirection(back));
    return { ...op, args: { ...op.args, params: { ...(op.args?.params as object), pull_dir: pull, neutral_origin: tidy(at.applyMatrix4(back)), neutral_normal: pull } } };
  }
  protected usable(params: Record<string, unknown>) { return params.angle !== 0; }
  said() { const count = this.state.get().picks.length; return `Leaned ${count === 1 ? "a side" : `${count} sides`} by ${this.number("angle")}°`; }
}
