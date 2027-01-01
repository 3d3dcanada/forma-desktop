// Take hold of a corner, an edge or a whole side and put it somewhere else: the sides beside it go along.

import * as THREE from "three";
import type { Refused } from "@/doc/service";
import type { Param } from "@/doc/shapes";
import type { Op, Vec3 } from "@/doc/types";
import { prefs } from "@/ui/prefs";
import { NO_EDGES, scanned } from "@/ui/scan";
import { studio, type Pick } from "@/ui/studio";
import { formatLength } from "@/ui/units";
import type { Pull } from "@/view/Arrow";
import type { BodyView } from "@/view/BodyView";
import { cornerAt, cornerOf, cornersAround } from "@/view/corner";
import type { Mark } from "@/view/Marks";
import { type Hit, pick as under } from "@/view/picking";
import type { PointerMode } from "@/view/Pointer";
import { Tool, type Edit, type Field } from "./Tool";

const AXES = [["x", "#e5534b"], ["y", "#57a85a"], ["z", "#3f8ae0"]] as const;
const CLOSE = 10; // CSS pixels around a corner that mean it
const v = (at: Vec3) => new THREE.Vector3(...at);
const tidy = (at: THREE.Vector3) => at.toArray().map((value) => Math.round(value * 1e6) / 1e6 + 0) as Vec3;
/** What is held: its corners, in the body's own frame. Of a side also its middle and its two directions. */
type Held = { view: BodyView; corners: Vec3[]; /** Where each corner is now, for a step that is changed. */ to: Vec3[] | null; middle: THREE.Vector3; side: { out: THREE.Vector3; u: THREE.Vector3; w: THREE.Vector3; wide: [number, number] } | null };
type Numbers = { x: number; y: number; z: number; u: number; w: number; turn: number };

export class Reshape extends Tool {
  readonly id = "reshape";
  readonly title = "Move a Corner";
  readonly edges = true;
  private good: Numbers = { x: 0, y: 0, z: 0, u: 1, w: 1, turn: 0 };
  private held: { key: string; held: Held | null } | null = null;
  private stopped = false;
  /** The round that this goes in before, when it cannot take the round along. */
  private before: string | null = null;
  private from: Vec3[] = [];
  private edgesTo: Array<[Vec3, Vec3]> = [];
  constructor(edit: Edit | null = null) {
    super({ x: 0, y: 0, z: 0, u: 1, w: 1, turn: 0 }, edit);
    const by = edit?.feature.params.by as Vec3 | undefined, view = edit && studio.views.get(edit.body);
    if (by && view) { const [x, y, z] = tidy(this.turned(view, v(by))); this.state.set({ values: { ...this.state.get().values, x, y, z } }); }
  }

  // ---- picking ----

  takes(pick: Pick) {
    const view = studio.views.get(pick.body);
    if (!view || scanned(view.body) || pick.kind === "body") return false;
    if (pick.kind === "point") return cornerOf(view, pick.id) !== null;
    if (pick.kind === "edge") { const edge = view.edge(pick.id); return Boolean(edge?.start && edge.end && edge.curveType === "line"); }
    return cornersAround(view, pick.id) !== null;
  }
  want(hit: Hit): Pick | null {
    if (this.placed || !this.mine(hit) || !hit.edge && !hit.face) return null;
    const pick: Pick = hit.corner ? { body: hit.view.id, kind: "point", id: hit.corner } : hit.edge ? { body: hit.view.id, kind: "edge", id: hit.edge } : { body: hit.view.id, kind: "face", id: hit.face! };
    return this.takes(pick) ? pick : null;
  }
  get mode(): PointerMode {
    return { ...super.mode, corners: this.placed ? 0 : CLOSE, click: (pick, event, hit) => {
      if (pick) this.choose(pick, event.shiftKey || event.ctrlKey || event.metaKey);
      else if (hit && scanned(hit.view.body)) studio.setNudge(NO_EDGES);
      else if (hit) studio.setNudge("A round side has no corners. Pull the side itself");
      else if (this.op()) void this.ok();
    } };
  }
  private choose(pick: Pick, more: boolean) {
    const { picks } = this.state.get();
    if (this.op()) this.state.set({ values: { ...this.state.get().values, ...this.rest() } });
    if (more && picks.length && picks[0].body === pick.body && picks[0].kind === pick.kind && pick.kind !== "face") this.click(pick); else this.setPicks([pick]);
  }
  setPicks(picks: Pick[]) { this.good = this.rest(); this.stopped = false; this.before = null; super.setPicks(picks); }
  private rest(): Numbers { return { x: 0, y: 0, z: 0, u: 1, w: 1, turn: 0 }; }

  // ---- what is held ----

  private hold(): Held | null {
    const { picks } = this.state.get(), view = studio.views.get(this.edit?.body ?? picks[0]?.body ?? "");
    if (!view) return null;
    const key = `${view.entry.rev}${JSON.stringify(picks)}`;
    if (this.held?.key !== key) this.held = { key, held: this.placed ? this.placedHold(view) : this.pickedHold(view, picks) };
    return this.held.held;
  }
  private placedHold(view: BodyView): Held | null {
    const { target, params } = this.edit!.feature, corners = target?.corners?.map(({ at }) => at as Vec3);
    return corners?.length ? { view, corners, to: (params.to as Vec3[] | undefined) ?? null, middle: middleOf((params.to as Vec3[] | undefined) ?? corners), side: null } : null;
  }
  private pickedHold(view: BodyView, picks: Pick[]): Held | null {
    const [first] = picks;
    if (first?.kind === "face") {
      const corners = cornersAround(view, first.id), normal = view.face(first.id)?.normal;
      if (!corners || !normal) return null;
      const out = v(normal).normalize(), sides = corners.map((at, i) => v(corners[(i + 1) % corners.length]).sub(v(at))), u = sides.reduce((long, one) => (one.length() > long.length() + 1e-6 ? one : long)).clone().normalize(), w = out.clone().cross(u);
      const span = (way: THREE.Vector3) => { const far = corners.map((at) => v(at).dot(way)); return [Math.min(...far), Math.max(...far)]; }, [[a, b], [c, d]] = [span(u), span(w)];
      const middle = u.clone().multiplyScalar((a + b) / 2).addScaledVector(w, (c + d) / 2).addScaledVector(out, v(corners[0]).dot(out));
      return { view, corners, to: null, middle, side: { out, u, w, wide: [b - a, d - c] } };
    }
    const corners = picks.flatMap((pick): Vec3[] => { if (pick.kind === "point") { const at = cornerOf(view, pick.id); return at ? [at] : []; } const edge = pick.kind === "edge" ? view.edge(pick.id) : undefined; return edge?.start && edge.end ? [edge.start, edge.end] : []; })
      .filter((at, i, all) => all.findIndex((other) => v(other).distanceTo(v(at)) < 1e-4) === i);
    return corners.length ? { view, corners, to: null, middle: middleOf(corners), side: null } : null;
  }
  private get now(): Numbers { const { x, y, z, u, w, turn } = this.state.get().values as Numbers; return { x, y, z, u, w, turn }; }
  /** Along the axes of the workplane, for a way that is known in the body's own frame. */
  private turned(view: BodyView, way: THREE.Vector3, back = false) {
    const turn = new THREE.Matrix3().setFromMatrix4(view.group.matrix);
    return way.applyMatrix3(back ? turn.invert() : turn);
  }
  /** Where a place of what is held goes with these numbers, in the body's own frame. */
  private goes(held: Held, at: THREE.Vector3, { x, y, z, u, w, turn } = this.now) {
    const out = at.clone();
    if (held.side) {
      const off = at.clone().sub(held.middle), a = off.dot(held.side.u) * u, b = off.dot(held.side.w) * w, c = Math.cos((turn * Math.PI) / 180), s = Math.sin((turn * Math.PI) / 180);
      out.copy(held.middle).addScaledVector(held.side.u, a * c - b * s).addScaledVector(held.side.w, a * s + b * c).addScaledVector(held.side.out, off.dot(held.side.out));
    }
    return out.add(this.turned(held.view, new THREE.Vector3(x, y, z), true));
  }
  /** How far it is from where it was, for the number over the handle. */
  get far() { const { x, y, z } = this.now; return Math.round(Math.hypot(x, y, z) * 100) / 100; }
  private moves(now = this.now) { const rest = this.rest(); return (Object.keys(rest) as Array<keyof Numbers>).some((key) => Math.abs(now[key] - rest[key]) > 1e-9); }

  // ---- what it says ----

  prompt() {
    const [pick] = this.state.get().picks;
    if (this.placed || pick?.kind === "point" || pick?.kind === "edge") return "Pull an arrow, or drag the dot. Over another corner it goes there; Alt lets it pass";
    return pick ? "Drag a dot to make this side smaller or larger, the outer ring to turn it" : "Click a corner, an edge or a flat side to take hold of it";
  }
  fields(): Field[] {
    const held = this.hold();
    if (!held) return [];
    if (held.side) return [{ key: "wide", label: "Width", kind: "length", value: 0, min: 0, near: true }, { key: "deep", label: "Depth", kind: "length", value: 0, min: 0, near: true }, { key: "turn", label: "Turn", kind: "angle", value: 0, min: -180, max: 180, near: true }];
    return AXES.map(([key]) => ({ key, label: key.toUpperCase(), kind: "length", value: 0, near: true }));
  }
  /** X, Y and Z are where it is, on the workplane. */
  value(param: Param) {
    const held = this.hold(), now = this.now;
    if (!held) return super.value(param);
    if (held.side && param.key !== "turn") return Math.round((param.key === "wide" ? held.side.wide[0] * now.u : held.side.wide[1] * now.w) * 1e6) / 1e6;
    if (held.side) return now.turn;
    return tidy(held.middle.clone().applyMatrix4(held.view.group.matrix))[AXES.findIndex(([key]) => key === param.key)] + now[param.key as "x"];
  }
  setValue(param: Param, value: number | string | boolean) {
    const held = this.hold(), to = Number(value);
    if (!held) return;
    if (held.side) return this.go(param.key === "turn" ? { turn: to } : param.key === "wide" ? { u: to / held.side.wide[0] } : { w: to / held.side.wide[1] });
    const i = AXES.findIndex(([key]) => key === param.key);
    this.go({ [param.key]: Math.round((to - held.middle.clone().applyMatrix4(held.view.group.matrix).getComponent(i)) * 1e6) / 1e6 });
  }
  note() {
    if (this.stopped) return "It goes no further here";
    const { x, y, z } = this.now, far = Math.hypot(x, y, z);
    return far ? `${formatLength(Math.round(far * 100) / 100)} from where it was` : null;
  }
  op(): Op | null {
    const held = this.hold();
    if (!held) return null;
    const { x, y, z } = this.now, by = tidy(this.turned(held.view, new THREE.Vector3(x, y, z), true));
    if (this.placed) {
      if (!held.to && !this.moves()) return { op: "feature.delete", body: held.view.id, args: { id: this.edit!.feature.id }, label: "Put a corner back" };
      return held.to && !this.moves() ? null : studio.featureOp(held.view.id, this.edit!.feature, { params: held.to ? { to: held.to.map((at) => tidy(v(at).add(v(by)))) } : { by } });
    }
    if (!this.moves()) return null;
    return { op: "feature.add", body: held.view.id, args: { type: "reshape", params: held.side ? { to: held.corners.map((at) => tidy(this.goes(held, v(at)))) } : { by }, target: { corners: held.corners.map((at) => ({ at: tidy(v(at)) })) }, ...(this.before && { before: this.before }) }, label: this.said(held) };
  }
  private said(held: Held) {
    const { u, w, turn } = this.now, kind = this.state.get().picks[0]?.kind;
    if (held.side) return turn && u === 1 && w === 1 ? `Turned a side ${Math.round(turn * 100) / 100}°` : u * w < 1 ? "Made a side smaller" : "Made a side larger";
    return `Moved ${kind === "edge" ? "an edge" : held.corners.length > 1 ? `${held.corners.length} corners` : "a corner"}`;
  }

  // ---- the handles ----

  near() {
    const held = this.hold();
    if (!held) return [];
    return (held.side ? held.corners.map(v) : [held.middle]).map((at) => this.goes(held, at).applyMatrix4(held.view.group.matrix));
  }
  marks(): Mark[] {
    const held = this.hold();
    if (!held || held.side || held.corners.length < 2 || this.placed) return [];
    return held.corners.map((at) => ({ at: this.goes(held, v(at)).applyMatrix4(held.view.group.matrix), way: null, radius: 5, on: true }));
  }
  pull(): Pull | null { return this.pulls()[0] ?? null; }
  pulls(): Pull[] {
    const held = this.hold();
    if (!held || !studio.stage) return [];
    const done = () => { if (this.letGo && this.op()) void this.ok(); else if (this.quick) studio.closeTool(); };
    return (held.side ? this.sidePulls(held, held.side) : this.cornerPulls(held)).map((pull) => ({ ...pull, done }));
  }
  private cornerPulls(held: Held): Pull[] {
    const { stage } = studio, now = this.now, at = held.middle.clone().applyMatrix4(held.view.group.matrix), here = at.clone().add(new THREE.Vector3(now.x, now.y, now.z));
    const arrows = AXES.map(([key, color], i): Pull => {
      const way = new THREE.Vector3().setComponent(i, 1);
      return { key, color, skip: 18, at: here.clone().addScaledVector(way, -now[key]), way, value: now[key], set: (value) => this.go({ [key]: value }), upTo: (event) => { const spot = this.corner(event, held); return spot && Math.round(spot.sub(at).getComponent(i) * 1e4) / 1e4; } };
    });
    if (held.corners.length > 1) return arrows; // the ring of the round stands in the middle of an edge
    const eye = stage!.camera.position.clone().sub(here).normalize(), turn = held.view.group.matrix;
    // The side it lies on that looks at the viewer most.
    const plane = held.view.entry.faces.filter((face) => face.normal && face.surfaceType === "plane" && Math.abs(v(face.normal).dot(held.middle.clone().sub(v(face.center)))) < 1e-3)
      .map((face) => v(face.normal!).transformDirection(turn)).sort((a, b) => b.dot(eye) - a.dot(eye))[0] ?? eye;
    return [{ key: "dot", dot: true, at: here, way: plane, value: 0, set: () => {}, free: (event, start) => {
      const spot = !event.altKey && this.corner(event, held), from = this.on(start, here, plane), to = this.on(event, here, plane);
      if (spot) { const [x, y, z] = tidy(spot.sub(at)); return this.go({ x, y, z }); }
      if (!from || !to) return;
      const grid = event.altKey || !prefs.get().snap ? 0.01 : prefs.get().grid / (event.shiftKey ? 10 : 1), [x, y, z] = to.sub(from).toArray().map((value, i) => Math.round((value + [now.x, now.y, now.z][i]) / grid) * grid);
      this.go({ x, y, z });
    } }, ...arrows];
  }
  private sidePulls(held: Held, side: NonNullable<Held["side"]>): Pull[] {
    const { matrix } = held.view.group, { stage } = studio, now = this.now, world = (at: THREE.Vector3) => this.goes(held, at).applyMatrix4(matrix), plane = side.out.clone().transformDirection(matrix), middle = held.middle.clone().applyMatrix4(matrix);
    const step = (event: PointerEvent) => (event.altKey || !prefs.get().snap ? 0.01 : prefs.get().grid / (event.shiftKey ? 10 : 1));
    /** How much further from the middle the hand is than when it began, along one way or in every one. */
    const dot = (key: string, own: THREE.Vector3, keys: Array<"u" | "w">): Pull => {
      const at = world(own), way = at.clone().sub(middle).normalize(), i = keys[0] === "u" ? 0 : 1;
      return { key, dot: true, at, way: plane, value: 0, set: () => {}, free: (event, start) => {
        const from = this.on(start, middle, plane), to = this.on(event, middle, plane);
        if (!from || !to) return;
        const reach = from.sub(middle).dot(way), size = side.wide[i] * Math.max(0, (to.sub(middle).dot(way) / (reach || 1)) * now[keys[0]]), next = (Math.round(size / step(event)) * step(event)) / side.wide[i];
        this.go(keys.length > 1 ? { u: next, w: (next / now.u) * now.w || next } : { [keys[0]]: next });
      } };
    };
    const corners = held.corners.length > 8 ? [] : held.corners.map((at, i) => dot(`corner${i}`, v(at), ["u", "w"]));
    const sides = held.corners.length !== 4 ? [] : held.corners.flatMap((at, i) => {
      const along = v(held.corners[(i + 1) % 4]).sub(v(at)), own = v(at).addScaledVector(along, 0.5), off = own.clone().sub(held.middle).normalize();
      return Math.abs(off.dot(side.u)) > 0.99 ? [dot(`side${i}`, own, ["u"])] : Math.abs(off.dot(side.w)) > 0.99 ? [dot(`side${i}`, own, ["w"])] : [];
    });
    // The ring that turns stands outside the corner that is furthest to the right.
    const far = held.corners.map((at) => ({ at: world(v(at)), own: v(at) })).sort((a, b) => stage!.project(b.at).x - stage!.project(a.at).x)[0], off = far.at.clone().sub(middle), away = off.length() ? off.clone().normalize() : new THREE.Vector3(1, 0, 0);
    const ring: Pull = { key: "turn", ring: true, color: "#8fd3ff", at: far.at.clone().addScaledVector(away, 34 * stage!.pixelSize(far.at)), way: plane, value: 0, set: () => {}, free: (event, start) => {
      const from = this.on(start, middle, plane)?.sub(middle), to = this.on(event, middle, plane)?.sub(middle);
      if (!from || !to) return;
      const angle = (Math.atan2(from.clone().cross(to).dot(plane), from.dot(to)) * 180) / Math.PI, by = event.altKey ? 0.1 : event.shiftKey ? 1 : 5;
      this.go({ turn: Math.round(((((now.turn + angle + 540) % 360) - 180) / by)) * by });
    } };
    return [...corners, ...sides, ring];
  }
  /** Where the pointer meets a plane. */
  private on(event: PointerEvent, at: THREE.Vector3, plane: THREE.Vector3) {
    return studio.stage!.ray(event.clientX, event.clientY).ray.intersectPlane(new THREE.Plane().setFromNormalAndCoplanarPoint(plane, at), new THREE.Vector3());
  }
  /** Another corner under the pointer: this one can go to the same place. */
  private corner(event: PointerEvent, held: Held) {
    const { stage } = studio, hit = stage && under(stage, studio.views.values(), event.clientX, event.clientY, { edges: true, corners: CLOSE }), at = hit?.corner && cornerOf(hit.view, hit.corner);
    if (!at || hit!.view === held.view && held.corners.some((own) => v(own).distanceTo(v(at)) < 1e-3)) return null;
    return v(at).applyMatrix4(hit!.view.group.matrix);
  }

  // ---- held to what works ----

  private go(next: Partial<Numbers>) {
    const now = this.now;
    if ((Object.keys(next) as Array<keyof Numbers>).every((key) => next[key] === now[key])) return;
    this.stopped = false;
    this.setValues(next);
  }
  setValues(values: Record<string, unknown>) {
    if (this.quick && studio.ui.get().tool !== this) studio.openTool(this);
    super.setValues(values);
    this.light();
  }
  protected async present(op: Op, signal: AbortSignal) {
    const asked = this.now, done = await super.present(op, signal);
    if (done) this.good = asked;
    return done;
  }
  /** The furthest that works on the way from the last shape that did to what was asked for. */
  protected async rescue(_: Op, refusal: Refused, signal: AbortSignal) {
    // A round that cannot come along is made again on the corner where it is now: the move goes in before it.
    if (!this.before && /cannot go with it/.test(refusal.message)) {
      const body = studio.session?.body(this.hold()?.view.id ?? ""), rounds = body?.features?.filter((step, i) => i && !step.suppressed && !step.lost && (step.type === "fillet" || step.type === "chamfer")) ?? [];
      for (const { id } of rounds.reverse()) {
        this.before = id;
        const op = this.op();
        try { return op !== null && await super.present(op, signal); } catch (error) { if (signal.aborted) throw error; this.before = null; }
      }
    }
    const asked = this.now, { good } = this, between = (part: number) => Object.fromEntries((Object.keys(good) as Array<keyof Numbers>).map((key) => [key, Math.round((good[key] + (asked[key] - good[key]) * part) * 1e3) / 1e3])) as Numbers;
    let low = 0, high = 1;
    const show = (now: Numbers) => { this.state.set({ values: { ...this.state.get().values, ...now } }); studio.toolChanged(); };
    for (let i = 0; i < 6; i += 1) {
      const part = (low + high) / 2, now = between(part);
      show(now);
      const op = this.op();
      try { if (!op || (await super.present(op, signal))) low = part; else return false; } catch (error) { if (signal.aborted) throw error; high = part; }
    }
    let last = between(low);
    // Exactly closed, or exactly on the corner below, when that is what it stopped just short of.
    for (const step of [1, 0.1]) {
      const near = Object.fromEntries((Object.keys(last) as Array<keyof Numbers>).map((key) => [key, last[key] === good[key] || key === "turn" ? last[key] : this.level(key, last[key], step)])) as Numbers;
      if (JSON.stringify(near) === JSON.stringify(last)) break;
      show(near);
      const op = this.op();
      try { if (!op || (await super.present(op, signal))) { last = near; break; } else return false; } catch (error) { if (signal.aborted) throw error; }
    }
    show(last);
    this.good = last;
    this.stopped = true;
    if (!this.moves(last)) return false;
    const op = this.op();
    return !op || super.present(op, signal);
  }

  /** The number rounded to a step of so many mm. For a side they are parts of its size. */
  private level(key: keyof Numbers, value: number, step: number) {
    const wide = this.hold()?.side?.wide[key === "w" ? 1 : 0], size = key === "u" || key === "w" ? wide ?? 1 : 1;
    return Math.round((value * size) / step) * step / size;
  }

  // ---- done ----

  light() {
    if (!this.moves()) return super.light();
    studio.views.forEach((view) => view.light("picked", [], [])); // where it was is not where it is
  }

  async ok() {
    const held = this.hold();
    const to = (at: Vec3) => tidy(this.goes(held!, v(at)));
    this.from = held ? held.corners.map(to) : [];
    this.edgesTo = held ? this.state.get().picks.flatMap((pick): Array<[Vec3, Vec3]> => { const edge = pick.kind === "edge" ? held.view.edge(pick.id) : undefined; return edge?.start && edge.end ? [[to(edge.start), to(edge.end)]] : []; }) : [];
    await super.ok();
  }
  protected madeStep(body: string) {
    const made = this.edit ? undefined : studio.session?.body(body)?.features?.filter(({ type }) => type === "reshape").sort((a, b) => a.id.localeCompare(b.id)).at(-1);
    return made?.id ?? super.madeStep(body);
  }
  /** What was moved stays in hand. */
  protected afterwards(made: string) {
    const view = studio.views.get(made), [pick] = this.state.get().picks;
    if (!this.quick || !view || !pick) return super.afterwards(made);
    const same = (a: Vec3, b: Vec3) => v(a).distanceTo(v(b)) < 2e-3, on = (at: Vec3) => this.from.some((spot) => same(spot, at));
    const point = pick.kind === "point" ? cornerAt(view, this.from[0], 4) : null; // of a round corner there is only the end of the round
    const edges = this.edgesTo.flatMap(([a, b]) => view.entry.edges.find((one) => one.start && one.end && one.curveType === "line" && (same(one.start, a) && same(one.end, b) || same(one.start, b) && same(one.end, a))) ?? []);
    const face = pick.kind === "face" ? view.entry.faces.find((one) => { const own = cornersAround(view, one.id); return own && own.length === this.from.length && own.every(on); }) : undefined;
    if (point) studio.select([{ body: made, kind: "point", id: point }]);
    else if (edges.length) studio.select(edges.map(({ id }) => ({ body: made, kind: "edge", id })));
    else if (face) studio.select([{ body: made, kind: "face", id: face.id }]);
    else super.afterwards(made);
  }
}

function middleOf(corners: Vec3[]) { return corners.reduce((sum, at) => sum.add(v(at)), new THREE.Vector3()).divideScalar(corners.length); }
