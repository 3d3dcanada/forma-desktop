// Commands that work on whole bodies: combine, move, pattern and mirror.

import * as THREE from "three";
import { featureName, makesShape } from "@/doc/shapes";
import type { Body, Entry, Feature, Op, Vec3 } from "@/doc/types";
import { round, studio, type Pick } from "@/ui/studio";
import type { Hit } from "@/view/picking";
import { inPieces, Tool, type Field } from "./Tool";

const body = (hit: Hit): Pick => ({ body: hit.view.id, kind: "body" });
const named = (id: string | undefined) => (id && studio.session?.body(id)?.name) ?? "the body";
const WAYS = [{ value: "x", label: "X, sideways" }, { value: "y", label: "Y, back" }, { value: "z", label: "Z, up" }];
const unit = (way: unknown): Vec3 => (way === "y" ? [0, 1, 0] : way === "z" ? [0, 0, 1] : [1, 0, 0]);

export class Combine extends Tool {
  readonly id = "combine";
  get title() { return { add: "Join", cut: "Cut", intersect: "Overlap" }[String(this.state.get().values.mode)] ?? "Join"; }
  private pieces = 0;
  constructor(mode: "add" | "intersect" = "add") { super({ mode, keep: false }); }
  protected get short() { return this.state.get().picks.length < 2; }
  protected shown(made: Array<{ entry: Entry }>) { this.pieces = made[0] ? inPieces(made[0].entry) : 0; studio.toolChanged(); }
  note() {
    const { picks, values } = this.state.get(), before = picks.reduce((sum, pick) => sum + inPieces(studio.entry(pick.body)), 0);
    return values.mode === "add" && picks.length > 1 && this.pieces >= before ? "They do not touch, so they stay loose pieces. Move one until they run into each other." : null;
  }
  takes(pick: Pick) { return pick.kind === "body"; }
  want(hit: Hit) { return body(hit); }
  prompt() {
    const { picks, values } = this.state.get();
    if (!picks.length) return "Click the body to keep";
    if (picks.length === 1) return `Click the body to ${values.mode === "add" ? `join to ${named(picks[0].body)}` : values.mode === "cut" ? `cut out of ${named(picks[0].body)}` : `overlap with ${named(picks[0].body)}`}`;
    return "Click more bodies to add them, or press OK";
  }
  fields(): Field[] {
    return [
      { key: "mode", label: "How", kind: "choice", value: "add", options: [{ value: "add", label: "Join" }, { value: "cut", label: "Cut" }, { value: "intersect", label: "Overlap" }], help: { add: "Makes them one body.", cut: "Takes the others out of the first one.", intersect: "Keeps only what they share." }[String(this.state.get().values.mode)] },
      { key: "keep", label: "Keep the other bodies too", kind: "switch", value: 0 },
    ];
  }
  op(): Op | null {
    const [first, ...others] = this.state.get().picks, { mode, keep } = this.state.get().values;
    if (!first || !others.length) return null;
    const label = `${mode === "add" ? "Joined" : mode === "cut" ? "Cut" : "Kept the overlap of"} ${named(first.body)} ${mode === "cut" ? "with" : "and"} ${others.length === 1 ? named(others[0].body) : `${others.length} bodies`}`;
    return { op: "body.combine", body: first.body, args: { with: others.map((pick) => pick.body), mode, keep: Boolean(keep) }, label };
  }
  protected madeStep() { return null; } // what comes next is about the whole part, not about how it was joined
  near() { return []; }
}

export class Pattern extends Tool {
  readonly id = "pattern";
  readonly title = "Pattern";
  most = 1;
  constructor(step: string | null = null) { super({ what: step ?? "body", kind: "row", way: "x", count: 3, spacing: 20, count2: 1, spacing2: 20, angle: 360, x: 0, y: 0 }); }
  takes(pick: Pick) { return pick.kind === "body"; }
  want(hit: Hit) { return body(hit); }
  private get body(): Body | undefined { return studio.session?.body(this.state.get().picks[0]?.body ?? ""); }
  private get steps() { return this.body?.features?.filter(makesShape) ?? []; }
  start() {
    super.start();
    this.space();
  }
  click(pick: Pick) { super.click(pick); this.setValues({ what: "body" }); this.space(); }
  /** A first distance at which the copies do not run into each other. */
  private space() {
    const view = studio.views.get(this.body?.id ?? "");
    if (!view || this.state.get().values.what !== "body") return;
    const size = view.localBox.getSize(new THREE.Vector3()), way = this.state.get().values.way;
    this.setValues({ spacing: Math.ceil((way === "y" ? size.y : way === "z" ? size.z : size.x) * 1.25), spacing2: Math.ceil(size.y * 1.25) });
  }
  setValues(values: Record<string, unknown>) {
    super.setValues(values);
    if ("way" in values) this.space();
  }
  prompt() { return this.body ? "Set how many and how far apart" : "Click the body to repeat"; }
  fields(): Field[] {
    if (!this.body) return [];
    const { kind, what } = this.state.get().values, steps = this.steps;
    const round = kind === "round", first: Field[] = steps.length > 1 ? [{ key: "what", label: "Repeat", kind: "choice", value: "body", options: [{ value: "body", label: "Whole body" }, ...steps.map((step) => ({ value: step.id, label: featureName(step, studio.parts) }))] }] : [];
    return [
      ...first,
      { key: "kind", label: "Shape", kind: "choice", value: "row", options: [{ value: "row", label: what === "body" ? "Row" : "Rows" }, { value: "round", label: "Circle" }] },
      ...(round ? [] : [{ key: "way", label: "Direction", kind: "choice", value: "x", options: WAYS } as Field]),
      { key: "count", label: "How many", kind: "count", value: 3, min: 2, max: 100 },
      ...(round
        ? [{ key: "angle", label: "Over", kind: "angle", value: 360, min: 1, max: 360 } as Field, { key: "x", label: "Centre X", kind: "length", value: 0 } as Field, { key: "y", label: "Centre Y", kind: "length", value: 0 } as Field]
        : [{ key: "spacing", label: "Apart", kind: "length", value: 20 } as Field]),
      ...(!round && what !== "body" ? [{ key: "count2", label: "Rows", kind: "count", value: 1, min: 1, max: 100 } as Field, { key: "spacing2", label: "Rows apart", kind: "length", value: 20 } as Field] : []),
    ];
  }
  op(): Op | null {
    const { body } = this, { what, kind, way, count, spacing, count2, spacing2, angle, x, y } = this.state.get().values as Record<string, number & string>;
    if (!body) return null;
    if (what === "body") {
      return kind === "round"
        ? { op: "feature.add", body: body.id, args: { type: "circular_pattern", params: { count, angle, origin: [x, y, 0], axis: [0, 0, 1] } }, label: `Repeated ${body.name} ${count} times in a circle` }
        : { op: "feature.add", body: body.id, args: { type: "linear_pattern", params: { count, spacing, direction: unit(way) } }, label: `Repeated ${body.name} ${count} times` };
    }
    const step = this.steps.find((item) => item.id === what);
    if (!step) return null;
    const at = (step.transform?.pos ?? [0, 0, 0]) as Vec3, turn = rotation(step.transform?.rot), ops: Op[] = [];
    const add = (pos: Vec3, rot: Vec3) => ops.push({ op: "feature.add", body: body.id, args: { type: step.type, params: step.params, mode: step.mode ?? "add", ...(step.name ? { name: step.name } : {}), transform: { ...step.transform, pos: pos.map((v) => round(v)) as Vec3, rot: { x: rot[0], y: rot[1], z: round(rot[2]) } } } });
    if (kind === "round") {
      const gap = angle >= 360 ? 360 / count : angle / (count - 1);
      for (let i = 1; i < count; i += 1) {
        const a = (gap * i * Math.PI) / 180, dx = at[0] - x, dy = at[1] - y;
        add([x + dx * Math.cos(a) - dy * Math.sin(a), y + dx * Math.sin(a) + dy * Math.cos(a), at[2]], [turn[0], turn[1], turn[2] + gap * i]);
      }
    } else {
      const u = unit(way), v = unit(way === "y" ? "x" : "y");
      for (let j = 0; j < count2; j += 1) for (let i = 0; i < count; i += 1) if (i || j) add(at.map((value, k) => value + u[k] * spacing * i + v[k] * spacing2 * j) as Vec3, turn);
    }
    return { op: "batch", args: { ops }, label: `Repeated ${featureName(step, studio.parts)} ${ops.length + 1} times` };
  }
  near() { return []; }
}

const rotation = (rot: NonNullable<Feature["transform"]>["rot"]): Vec3 => (Array.isArray(rot) ? (rot as Vec3) : [(rot as { x?: number })?.x ?? 0, (rot as { y?: number })?.y ?? 0, (rot as { z?: number })?.z ?? 0]);

export class Mirror extends Tool {
  readonly id = "mirror";
  readonly title = "Mirror";
  most = 1;
  constructor() { super({ across: "x", combine: true }); }
  takes(pick: Pick) { return pick.kind === "body" || (pick.kind === "face" && studio.views.get(pick.body)?.face(pick.id)?.surfaceType === "plane"); }
  want(hit: Hit): Pick | null {
    const face: Pick | null = hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : null;
    return this.state.get().picks.length && face && this.takes(face) ? face : body(hit);
  }
  prompt() { const pick = this.state.get().picks[0]; return !pick ? "Click the body to mirror" : pick.kind === "face" ? "Mirrors across this face. Press OK" : "Click a flat face to mirror across it, or choose a direction"; }
  fields(): Field[] {
    const pick = this.state.get().picks[0];
    if (!pick) return [];
    return [
      ...(pick.kind === "body" ? [{ key: "across", label: "Turn over", kind: "choice", value: "x", options: WAYS, help: "Across the middle of the workplane." } as Field] : []),
      { key: "combine", label: "Keep the original", kind: "switch", value: 1 },
    ];
  }
  op(): Op | null {
    const pick = this.state.get().picks[0], view = pick && studio.views.get(pick.body);
    if (!view) return null;
    const { across, combine } = this.state.get().values, face = pick.kind === "face" ? view.face(pick.id) : undefined;
    let origin: Vec3, normal: Vec3;
    if (face?.normal) { origin = face.center; normal = face.normal; }
    else {
      // The middle of the workplane, seen from inside the body.
      const back = view.group.matrix.clone().invert();
      origin = new THREE.Vector3().applyMatrix4(back).toArray().map((v) => round(v)) as Vec3;
      normal = new THREE.Vector3(...unit(across)).transformDirection(back).toArray().map((v) => round(v)) as Vec3;
    }
    return { op: "feature.add", body: pick.body, args: { type: "mirror", params: { origin, normal, combine: Boolean(combine) } }, label: `Mirrored ${named(pick.body)}` };
  }
}

/** Typing where a body stands and how it is turned. Its arrows and rings work as they do outside the command. */
export class Move extends Tool {
  readonly id = "move";
  readonly title = "Move";
  readonly live = true;
  most = 1;
  takes(pick: Pick) { return pick.kind === "body" && !studio.session?.body(pick.body)?.locked; }
  want(hit: Hit) { const pick = body(hit); return this.takes(pick) ? pick : null; }
  start() {
    super.start();
    this.read();
  }
  click(pick: Pick) { this.setPicks([pick]); this.read(); }
  /** Take the numbers from the document, after a drag as well. */
  read() {
    const now = studio.session?.body(this.state.get().picks[0]?.body ?? "")?.transform;
    if (now) this.state.set({ values: { pos: now.pos, rot: now.rot } });
  }
  light() { this.offer(); studio.stage?.invalidate(); }
  prompt() { return this.state.get().picks.length ? "Pull an arrow, a square or a ring, or type a number" : "Click the body to move"; }
  fields(): Field[] {
    if (!this.state.get().picks.length) return [];
    const names = ["X", "Y", "Z"];
    return [...names.map((name, i): Field => ({ key: `pos.${i}`, label: name, kind: "length", value: 0 })), ...names.map((name, i): Field => ({ key: `rot.${i}`, label: `Turn about ${name}`, kind: "angle", value: 0 }))];
  }
  /** Every number is one change of its own, so there is nothing left for OK to send. */
  setValues(values: Record<string, unknown>) {
    const pick = this.state.get().picks[0], now = studio.session?.body(pick?.body ?? "");
    if (now) void studio.moveBody(now.id, { ...now.transform, ...values }, `Moved ${now.name}`).then(() => this.read());
  }
  op() { return null; }
  async ok() { const pick = this.state.get().picks[0]; studio.closeTool(); if (pick) studio.select([pick]); }
  near() { return []; }
}


