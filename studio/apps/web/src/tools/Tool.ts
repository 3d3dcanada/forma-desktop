// What every command that is open has in common: what has been picked, its numbers, a preview that follows them, and
// OK or Cancel. A command says what it needs and which op it would send; this does the rest.

import * as THREE from "three";
import { Refused } from "@/doc/service";
import type { Body, Entry, Feature, MeshData, Op, Vec3 } from "@/doc/types";
import { type Param, readParam, writeParam } from "@/doc/shapes";
import type { BodyView } from "@/view/BodyView";
import { pick, type Hit } from "@/view/picking";
import type { PointerMode } from "@/view/Pointer";
import type { Pull } from "@/view/Arrow";
import type { Dim } from "@/view/Dims";
import type { Mark } from "@/view/Marks";
import type { SheetScene } from "@/view/Sheet";
import { Ghost } from "@/view/Ghost";
import { did } from "@/ui/guide";
import type { IconType } from "@/ui/icons";
import { Store } from "@/ui/store";
import { message, studio, type Pick } from "@/ui/studio";

export type Field = Param & { /** Shown beside the pick, not only in the panel. */ near?: boolean; help?: string };
type ToolState = {
  picks: Pick[];
  values: Record<string, unknown>;
  building: boolean;
  problem: { text: string; hint?: string; use?: { label: string; values: Record<string, unknown> } } | null;
  /** The service said no to these very picks and values, so OK waits for a change. */
  refused?: boolean;
};
/** In how many loose pieces a body is. */
export const inPieces = (entry?: Entry | null) => entry?.mesh?.pieces ?? entry?.stats?.solidCount ?? 1;
/** With `again` it is put on another face or edge: what it was on is gone. */
export type Edit = { body: string; feature: Feature; again?: boolean };
/** One of several things a command holds, for the list in its panel. */
export type Item = { name: string; on: boolean; choose: () => void; drop: () => void };

export type Key = { label: string; press: () => void; /** A picture on it. */ icon?: IconType; /** It is the one that holds now. */ on?: boolean; /** The pointer came onto it, or left it. */ over?: (on: boolean) => void };

const PATIENCE = 250; // ms after which a preview is given up for a newer one

export abstract class Tool {
  abstract readonly id: string;
  abstract readonly title: string;
  readonly state: Store<ToolState>;
  /** Set when an existing step is being changed instead of a new one made. */
  readonly edit: Edit | null;
  private ghost: Ghost | null = null;
  private abort: AbortController | null = null;
  private timer = 0;
  private over = false;
  private begun = 0; // when the preview that is being built was asked for, or 0
  private stale = false;
  /** Begun by pulling the handle of what was touched. It has no panel of its own, and letting go is OK. */
  quick = false;
  /** Of a tool that belongs to what is touched: takes other parts of the body, with this tool still in hand. */
  reselect: ((picks: Pick[]) => void) | null = null;
  /** It is on its way for good, so there is nothing left to cancel. */
  sent = false;
  /** The person chose this kind of it, for the next one that is touched too. */
  chosen: ((kind: string) => void) | null = null;
  /** Fetches what it has to know before its handle can show. */
  fetch() {}
  /** Tools that turn into one another keep one card. */
  get family() { return this.id; }
  /** Whether letting the handle go is OK. */
  protected get letGo() { return this.quick; }

  constructor(values: Record<string, unknown> = {}, edit: Edit | null = null) {
    this.edit = edit;
    this.state = new Store<ToolState>({ picks: [], values: edit ? { ...values, ...edit.feature.params } : values, building: false, problem: null });
  }

  /** Taken from the selection when the command opens. */
  start() {
    const { stage } = studio;
    if (stage) this.ghost = new Ghost(stage, () => studio.views);
    if (!this.edit && !this.quick) this.setPicks(studio.ui.get().selection.filter((pick) => this.takes(pick)));
    if (!this.quick) studio.select([]);
    this.light();
    this.refresh();
  }

  stop() {
    this.unlight();
    this.over = true;
    window.clearTimeout(this.timer);
    this.abort?.abort();
    this.ghost?.clear();
    studio.views.forEach((view) => { view.light("picked", [], []); view.light("offer", [], []); view.selected = false; });
  }

  /** The place of the step that is changed is known, and stays. */
  protected get placed() { return Boolean(this.edit && !this.edit.again); }
  /** Whether a pick on this body can be used: a step stays in its own body. */
  protected mine(hit: Hit) { return !this.edit || hit.view.id === this.edit.body; }

  // ---- what a command says about itself ----

  /** What the next click will do, or what is missing. */
  abstract prompt(): string;
  abstract fields(): Field[];
  /** The change OK would send, or null while something is missing. */
  abstract op(): Op | null;
  abstract takes(pick: Pick): boolean;
  /** Turns what is under the pointer into a pick. */
  abstract want(hit: Hit): Pick | null;
  /** How many picks it holds: a new pick beyond that takes the place of the last. */
  most = Infinity;
  /** True when every number is sent as it is typed, so there is nothing to cancel. */
  readonly live: boolean = false;
  readonly edges: boolean = false;
  /** It cannot go on before something is clicked. */
  protected get short() { return this.most > 0 && !this.placed && !this.state.get().picks.length; }
  /** What it asks for as long as that is so. The parts it could take are lit. */
  get asks() { return this.short ? this.prompt() : null; }
  /** Points on the part that the card stands beside and never covers. */
  near(): THREE.Vector3[] {
    return this.state.get().picks.flatMap((pick) => outline(pick));
  }
  pull(): Pull | null { return null; }
  /** Every handle it has, the most important one first. */
  pulls(): Pull[] { const one = this.pull(); return one ? [one] : []; }
  /** Sizes drawn on the part while the command is open. */
  dims(): Dim[] { return []; }
  marks(): Mark[] { return []; }
  sheet(): SheetScene | null { return null; }
  /** Where a finger hides what is being drawn, in pixels of the view, with what to say about it. */
  lens(): { x: number; y: number; text: string } | null { return null; }
  items(): Item[] { return []; }
  /** Keys of its own, for what is not a number. */
  keys(): Key[] { return []; }
  /** What the person should know about the preview, in a sentence. */
  note(): string | null { return null; }
  /** What the Delete key takes away. */
  drop() {}
  /** Bodies that would be in the way while there is no preview. */
  protected hides(): string[] { return []; }
  /** A key the command uses itself. Gives true when it did. */
  key(_: string): boolean { return false; }
  /** Steps inside the command that undo and redo go through, when it has its own. */
  history(): { undo: boolean; redo: boolean; go: (back: boolean) => void } | null { return null; }
  /** Work that would be lost if another command opened now, said in words. */
  holds(): string | null { return null; }
  /** The number that the handle sets. It stands large on the card. */
  pulled: string | null = null;
  get ended() { return this.over; }
  /** Called when the preview is refused; may find a value that works, and has shown it then. */
  protected async rescue(_: Op, __: Refused, ___: AbortSignal): Promise<boolean> { return false; }

  /** Where a pull stops level with something else. */
  private levelled: BodyView | null = null;
  protected unlight() { this.levelled?.light("hover", [], []); this.levelled = null; }
  /** Level with what the pointer is over: a corner, an edge that lies square to the way of the pull, or a side that looks along it. */
  protected upTo(event: PointerEvent, at: THREE.Vector3, way: THREE.Vector3): number | null {
    this.unlight();
    const { stage } = studio, hit = stage && pick(stage, studio.views.values(), event.clientX, event.clientY, { edges: true });
    if (!stage || !hit) return null;
    const { matrix } = hit.view.group, edge = hit.edge ? hit.view.edge(hit.edge) : undefined, face = hit.face ? hit.view.face(hit.face) : undefined;
    const high = (point: Vec3) => new THREE.Vector3(...point).applyMatrix4(matrix).sub(at).dot(way), rect = stage.host.getBoundingClientRect();
    const corner = edge && [edge.start, edge.end].find((point) => { const spot = point && stage.project(new THREE.Vector3(...point).applyMatrix4(matrix)); return spot && Math.hypot(spot.x + rect.left - event.clientX, spot.y + rect.top - event.clientY) < 10; });
    const along = (dir: Vec3) => Math.abs(new THREE.Vector3(...dir).transformDirection(matrix).dot(way)) > 0.9999;
    const square = edge && (edge.axis ? along(edge.axis.dir) : edge.curveType === "line" && edge.start && edge.end && Math.abs(high(edge.start) - high(edge.end)) < 1e-4);
    const far = corner ? high(corner) : square ? high(edge.center) : !edge && face?.normal && face.surfaceType === "plane" && along(face.normal) ? high(face.center) : null;
    if (far === null || Math.abs(far) < 1e-4) return null;
    this.levelled = hit.view;
    hit.view.light("hover", edge ? [] : [face!.id], edge ? [edge.id] : []);
    stage.invalidate();
    return Math.round(far * 1e4) / 1e4;
  }

  // ---- what it does ----

  get mode(): PointerMode {
    return { edges: this.edges, want: (hit) => this.want(hit), click: (pick) => { if (pick) this.click(pick); } };
  }

  click(pick: Pick) {
    const { picks } = this.state.get(), same = (other: Pick) => JSON.stringify(other) === JSON.stringify(pick);
    this.setPicks(picks.some(same) ? picks.filter((other) => !same(other)) : [...(picks.length >= this.most ? picks.slice(0, this.most - 1) : picks), pick]);
  }

  setPicks(picks: Pick[]) {
    this.state.set({ picks: picks.slice(0, this.most), problem: null, refused: false });
    this.light();
    this.refresh();
  }

  value(param: Param) {
    return readParam(this.state.get().values, param);
  }
  setValue(param: Param, value: number | string | boolean) {
    this.setValues(writeParam(this.state.get().values, param, value));
  }
  setValues(values: Record<string, unknown>) {
    this.state.set({ values: { ...this.state.get().values, ...values }, problem: null, refused: false });
    this.refresh();
  }
  number(key: string) {
    return Number(this.state.get().values[key] ?? 0);
  }

  /** What a click could take now stands out. */
  protected offer() {
    const { picks } = this.state.get(), on = !this.quick && this.asks !== null;
    studio.views.forEach((view, id) => view.light("offer", [], on && !view.body.locked && !picks.some((pick) => pick.body === id) ? view.entry.edges.map((edge) => edge.id) : []));
  }
  light() {
    const { picks } = this.state.get();
    this.offer();
    studio.views.forEach((view, id) => {
      const own = picks.filter((pick) => pick.body === id);
      view.selected = own.some((pick) => pick.kind === "body");
      view.light("picked", own.flatMap((pick) => (pick.kind === "face" ? [pick.id] : [])), own.flatMap((pick) => (pick.kind === "edge" ? [pick.id] : [])));
    });
    studio.stage?.invalidate();
  }

  /** Build the preview again. While one is building the last one stays on screen, and a pull shows every one that is done in time. */
  refresh() {
    this.stale = true;
    if (!this.timer && (!this.begun || performance.now() - this.begun > PATIENCE)) this.timer = window.setTimeout(() => void this.build(), 15);
    studio.toolChanged();
  }

  private async build() {
    this.timer = 0;
    this.abort?.abort();
    this.stale = false;
    const mine = (this.begun = performance.now());
    await this.work();
    if (this.begun !== mine) return; // a later one took over
    this.begun = 0;
    if (this.stale && !this.over) this.refresh();
  }

  private async work() {
    const { session } = studio, op = this.op();
    if (!session || !op || this.over) {
      this.ghost?.show([], this.hides(), studio.edgeColor);
      return this.state.set({ building: false });
    }
    const still = this.still();
    if (still) {
      this.ghost?.show(still, [], studio.edgeColor);
      return this.state.set({ building: false, problem: null, refused: false });
    }
    const abort = (this.abort = new AbortController());
    this.state.set({ building: true });
    try {
      if (!await this.present(op, abort.signal)) return;
      this.state.set({ building: false, problem: null, refused: false });
    } catch (error) {
      if (abort.signal.aborted || this.over) return;
      // The last shape that was right stays while a size that works is looked for.
      const saved = error instanceof Refused && await this.rescue(op, error, abort.signal).catch(() => false);
      if (abort.signal.aborted || this.over) return;
      if (!saved) this.ghost?.clear();
      this.state.set({ building: false, problem: saved ? null : message(error), refused: !saved && error instanceof Refused });
    }
    studio.toolChanged();
  }

  /** Build what an op would make and show it. False when something newer took over, and an error when it is refused. */
  protected async present(op: Op, signal: AbortSignal) {
    const { reply, meshes } = await studio.session!.preview(op, signal);
    if (signal.aborted || this.over) return false;
    const bodies = reply.bodies.flatMap((entry) => {
      const mesh = meshes.get(entry.id), body = reply.doc?.bodies.find(({ id }) => id === entry.id);
      return mesh && body ? [{ body, entry, mesh }] : [];
    });
    this.shown(bodies);
    this.ghost?.show(bodies, reply.removed, studio.edgeColor);
    return true;
  }

  /** The preview, when it is only the same shapes in another place and nobody has to be asked. */
  protected still(): Array<{ body: Body; entry: Entry; mesh: MeshData }> | null { return null; }

  /** The bodies of a preview that has just been drawn. */
  protected shown(_: Array<{ body: Body; entry: Entry; mesh: MeshData }>) {}

  async ok() {
    const op = this.op();
    if (!op) return studio.setNudge(this.prompt());
    if (this.state.get().refused) return; // the card says why
    window.clearTimeout(this.timer);
    this.timer = 0;
    this.stale = false;
    this.begun = 0;
    this.abort?.abort();
    this.state.set({ building: true });
    this.sent = true;
    try {
      const reply = await studio.session?.op(op), { over } = this;
      if (!over) studio.closeTool();
      did(this.id);
      const made = reply?.changed.find((id) => studio.views.has(id));
      if (made && !over) this.afterwards(made); // the next thing is in hand already
    } catch (error) {
      this.sent = false;
      if (this.over) return studio.fail(error); // its card is gone, and nothing else would tell
      const saved = error instanceof Refused && await this.rescue(op, error, (this.abort = new AbortController()).signal).catch(() => false);
      this.state.set({ building: false, problem: saved ? null : message(error), refused: !saved && error instanceof Refused });
      studio.toolChanged();
      if (!saved || !this.letGo) return; // the largest that works is on show now, and waits for a yes
      const note = this.note();
      await this.ok();
      if (note) studio.setNudge(note);
    }
  }
  /** What is selected when the command is done. */
  protected afterwards(made: string) { studio.select([{ body: made, kind: "body" }], this.madeStep(made)); }
  /** The step that goes with it. */
  protected madeStep(body: string): string | null {
    if (this.edit) return this.edit.feature.id;
    const steps = studio.session?.body(body)?.features ?? [];
    return steps.length > 1 ? steps.at(-1)!.id : null; // of a new part the part itself is in hand
  }
}

/** Some points along a pick, in world space. */
export function outline(pick: Pick): THREE.Vector3[] {
  const view = studio.views.get(pick.body);
  if (!view) return [];
  let points: THREE.Vector3[] = [];
  if (pick.kind === "edge") points = view.edgePoints(pick.id);
  if (pick.kind === "face") {
    const part = view.data.faces.find((face) => face.id === pick.id);
    if (part) {
      const step = Math.max(1, Math.floor((part.count * 3) / 120));
      for (let i = part.first * 3; i < (part.first + part.count) * 3; i += step) points.push(new THREE.Vector3().fromArray(view.data.positions, view.data.index[i] * 3));
    }
  }
  if (pick.kind === "body") {
    const { min, max } = view.localBox;
    points = [min.x, max.x].flatMap((x) => [min.y, max.y].flatMap((y) => [min.z, max.z].map((z) => new THREE.Vector3(x, y, z))));
  }
  return points.map((point) => point.applyMatrix4(view.group.matrix));
}
